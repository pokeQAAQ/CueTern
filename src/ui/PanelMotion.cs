using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Input;
using IconPath = System.Windows.Shapes.Path;

sealed partial class PanelApp {
    // A single render subscription, attached only for the life of a transition.
    // A replacement animation starts from the visible position, even mid-flight.
    sealed class Track {
        public double start,duration;
        public Action<double> draw;
        public Action complete;
    }
    readonly Dictionary<object,Track> tracks=new Dictionary<object,Track>();
    readonly Stopwatch clock=Stopwatch.StartNew();
    bool listening, sampling=false;
    double sampleTime=0;
    bool Animated { get { return sampling || (!test && w.IsLoaded && !closing && GlassTheme.Animations); } }
    double Now { get { return sampling?sampleTime:clock.Elapsed.TotalMilliseconds; } }
    static double Clamp(double t){return Math.Max(0,Math.Min(1,t));}
    static double Ease(double t){return 1-Math.Pow(1-Clamp(t),3);}
    static double Ramp(double a,double b,double value){
        double t=Clamp((value-a)/(b-a));
        return t*t*(3-2*t);
    }
    static double Glide(double t){
        double f=Clamp(t);
        return 1-Math.Exp(-7*f)*(Math.Cos(7*f)+Math.Sin(7*f))*(1-f*f);
    }
    static double Mix(double a,double b,double t){return a+(b-a)*t;}
    void Transition(object key,double ms,Action<double> draw,Action complete=null){
        tracks.Remove(key);
        if(!Animated){draw(1);if(complete!=null)complete();return;}
        tracks[key]=new Track{start=Now,duration=ms,draw=draw,complete=complete};
        draw(0);
        if(!listening && !sampling){
            listening=true;
            CompositionTarget.Rendering+=TickMotion;
        }
    }
    void TickMotion(object sender,EventArgs args){
        double now=Now;
        foreach(var pair in new List<KeyValuePair<object,Track>>(tracks)){
            Track item;
            if(!tracks.TryGetValue(pair.Key,out item) || pair.Value!=item)continue;
            double value=Animated?Clamp((now-item.start)/item.duration):1;
            if(value>=1)tracks.Remove(pair.Key);
            item.draw(value);
            if(value>=1 && item.complete!=null)item.complete();
        }
        if(tracks.Count==0 && listening){
            CompositionTarget.Rendering-=TickMotion;listening=false;
        }
    }
    void Enter(FrameworkElement el,double x,double y,double ms){
        if(!Animated || el.Visibility!=Visibility.Visible)return;
        var offset=new TranslateTransform();
        el.RenderTransform=offset;
        Transition(el,ms,delegate(double t){
            el.Opacity=Ramp(0,.72,t);
            double f=1-Glide(t);
            offset.X=f*x;offset.Y=f*y;
        });
    }
    void Pop(FrameworkElement el){
        if(!Animated || el.Visibility!=Visibility.Visible)return;
        // A button keeps its full hit area throughout the appearance.
        var button=el as Button;
        if(button!=null && button.Content is FrameworkElement)el=(FrameworkElement)button.Content;
        var scale=new ScaleTransform();
        el.RenderTransformOrigin=new Point(.5,.5);el.RenderTransform=scale;
        Transition(el,275,delegate(double t){scale.ScaleX=scale.ScaleY=.74+.26*Glide(t);});
    }

    Backdrop glass;
    Rect pane;
    double rounding;
    RadialGradientBrush glint;
    void Light(string element,string color,Point center,double x,double y){
        var layer=Get<Border>(element);
        var source=Paint(color) as RadialGradientBrush;
        if(source==null)return;
        var light=source.Clone();
        light.Center=light.GradientOrigin=center;light.RadiusX=x;light.RadiusY=y;
        layer.Background=light;
    }
    void WireMotion(){
        Light("NorthLight","Sky",new Point(.82,.17),.73,.46);
        Light("SouthLight","Indigo",new Point(.07,.78),.8,.63);
        Light("Shine","Reflection",new Point(.02,0),.53,.38);
        var shine=Paint("Reflection") as RadialGradientBrush;
        if(shine!=null){
            glint=shine.Clone();glint.MappingMode=BrushMappingMode.Absolute;
            glint.RadiusX=94;glint.RadiusY=90;
            var lip=Get<Border>("Glint");
            lip.Opacity=0;lip.BorderBrush=glint;
            w.MouseMove+=delegate(object sender,System.Windows.Input.MouseEventArgs args){
                if(!Animated)return;
                glint.Center=glint.GradientOrigin=args.GetPosition(lip);
                lip.Opacity=1;
            };
            w.MouseLeave+=delegate{lip.Opacity=0;};
        }
        WireSegments();
        w.IsVisibleChanged+=delegate{AlignGlass();};
        w.StateChanged+=delegate{AlignGlass();};
    }
    void OpenGlass(){
        try { glass=new Backdrop(handle,Get<Border>("Base"));AlignGlass(); }
        catch { Get<Border>("Base").Visibility=Visibility.Visible; }
        Enter(Get<FrameworkElement>(mini?"Mini":"Full"),0,mini?3:9,300);
    }
    void RefreshMaterial(){
        if(closing || glass==null)return;
        glass.Configure();AlignGlass();
    }
    void AlignGlass(){
        if(glass!=null && !arranging && !opening)glass.Place(pane,rounding,w.IsVisible && w.WindowState!=WindowState.Minimized && !closing);
    }
    void CloseGlass(){
        if(listening)CompositionTarget.Rendering-=TickMotion;
        listening=false;tracks.Clear();
        if(glass!=null){glass.Dispose();glass=null;}
    }
    void SetFrame(){
        pane=new Rect(10,10,Math.Max(0,w.Width-20),Math.Max(0,w.Height-20));
        rounding=mini?(receipt?24:28):32;
        FrameSkin();
    }
    void FrameSkin(){
        var skin=Get<Grid>("Skin");
        skin.Margin=new Thickness(pane.Left,pane.Top,w.Width-pane.Right,w.Height-pane.Bottom);
        foreach(Border b in skin.Children)b.CornerRadius=new CornerRadius(Math.Max(0,rounding-b.Margin.Left));
        Get<Border>("Surface").CornerRadius=new CornerRadius(rounding);
        AlignGlass();
    }
    // Keep the outer HWND fixed during the reveal. Only its rounded clip,
    // glass backdrop and the two live layouts move. No captured textures.
    bool folding,arranging,opening;
    double openness;
    void ClearFold(){
        folding=false;
        var bar=Get<Grid>("Mini");
        bar.Margin=new Thickness(8,0,8,0);bar.Opacity=1;bar.IsHitTestVisible=true;
        var full=Get<Grid>("Full");
        full.Opacity=1;full.IsHitTestVisible=true;full.RenderTransform=Transform.Identity;
        Get<Border>("Surface").Clip=null;
        Show("Mini",mini);Show("Full",!mini);
        SetFrame();
    }
    void CancelFold(){
        if(!folding)return;
        tracks.Remove("fold");ClearFold();
    }
    void ChangeDock(bool fold){
        if(!Animated || receipt || pointing || settings && firstVisit || (fold==mini && !folding)){
            Dock(fold);return;
        }
        double from=folding?openness:mini?0:1;
        if(mini){
            opening=true;
            try{Dock(false);}finally{opening=false;}
        }
        if(mini || w.Height<CompactHeight){Dock(fold);return;}
        EndDrops();
        folding=true;
        var area=SystemParameters.WorkArea;
        double width=Math.Min(CompactWidth(),w.Width);
        double x=left?0:w.Width-width;
        double y=DockY(area,CompactHeight,0)-DockY(area,w.Height,(w.Height-CompactHeight)*.5);
        y=Math.Max(0,Math.Min(w.Height-CompactHeight,y));
        var compact=new Rect(x+10,y+10,width-20,CompactHeight-20);
        var bar=Get<Grid>("Mini");var full=Get<Grid>("Full");
        tracks.Remove(bar);tracks.Remove(full);
        bar.RenderTransform=full.RenderTransform=Transform.Identity;
        Show("Mini",true);Show("Full",true);
        bar.Margin=new Thickness(x+8,y,w.Width-x-width+8,w.Height-y-CompactHeight);
        var clip=new RectangleGeometry();
        Get<Border>("Surface").Clip=clip;
        var shrink=new ScaleTransform();
        var shift=new TranslateTransform();
        var pose=new TransformGroup();
        pose.Children.Add(shrink);pose.Children.Add(shift);
        full.RenderTransformOrigin=new Point(.5,.5);
        full.RenderTransform=pose;
        Transition("fold",fold?305:385,delegate(double t){
            double action=fold?Ramp(0,1,t):1-Math.Pow(1-t,2.85)*(1+1.55*t);
            double p=openness=Mix(from,fold?0:1,action);
            double horizontal=1-Math.Pow(1-p,1.75);
            pane=new Rect(Mix(compact.Left,10,horizontal),Mix(compact.Top,10,p),
                Mix(compact.Width,w.Width-20,horizontal),Mix(compact.Height,w.Height-20,p));
            rounding=Mix(28,32,p)+12*Math.Sin(Math.PI*p);
            clip.Rect=new Rect(pane.X-10,pane.Y-10,pane.Width,pane.Height);
            clip.RadiusX=clip.RadiusY=rounding;
            // Reflowing text every frame would be both slow and distracting.
            // Scale the live layout uniformly and crossfade it into the bar.
            shrink.ScaleX=shrink.ScaleY=pane.Height/(w.Height-20);
            shift.X=pane.Left+(pane.Width-w.Width)*.5;
            shift.Y=pane.Top+(pane.Height-w.Height)*.5;
            full.Opacity=Ramp(.20,.83,p);bar.Opacity=1-Ramp(.17,.62,p);
            bar.IsHitTestVisible=p<.43;full.IsHitTestVisible=p>=.43;
            FrameSkin();
        },delegate{
            ClearFold();if(fold)Dock(true);
        });
    }

    bool draggingSegment,trackingSegment;
    void WireSegments(){
        var strip=Get<StackPanel>("Segments");
        Point start=new Point();
        strip.PreviewMouseLeftButtonDown+=delegate(object sender,MouseButtonEventArgs e){
            trackingSegment=!stopping;
            start=e.GetPosition(strip);
        };
        strip.PreviewMouseMove+=delegate(object sender,MouseEventArgs e){
            if(!trackingSegment)return;
            if(e.LeftButton!=MouseButtonState.Pressed){FinishDrag(false);return;}
            var pt=e.GetPosition(strip);
            if(!draggingSegment){
                if(Math.Abs(pt.X-start.X)<SystemParameters.MinimumHorizontalDragDistance)return;
                if(!strip.CaptureMouse()){trackingSegment=false;return;}
                draggingSegment=true;
            }
            e.Handled=true;
            Scrub(pt.X/Math.Max(strip.ActualWidth,1));
        };
        strip.PreviewMouseLeftButtonUp+=delegate(object sender,MouseButtonEventArgs e){
            if(!draggingSegment){trackingSegment=false;return;}
            var pt=e.GetPosition(strip);
            bool valid=new Rect(strip.RenderSize).Contains(pt);
            e.Handled=true;
            if(valid)Scrub(pt.X/Math.Max(strip.ActualWidth,1));
            FinishDrag(valid);
        };
        strip.LostMouseCapture+=delegate(object sender,MouseEventArgs e){
            if(e.OriginalSource==strip)FinishDrag(false);
        };
        w.PreviewKeyDown+=delegate(object sender,KeyEventArgs e){
            if(draggingSegment && e.Key==Key.Escape){
                FinishDrag(false);e.Handled=true;
            }
        };
    }
    void Scrub(double fraction){
        tracks.Remove("mode");
        double value=Clamp(2*fraction-.5);
        Lens(value,GlassTheme.Animations?.65*Math.Sin(value*Math.PI):0);
    }
    void FinishDrag(bool apply){
        trackingSegment=false;
        if(!draggingSegment)return;
        draggingSegment=false;
        var strip=Get<StackPanel>("Segments");
        if(strip.IsMouseCaptured)strip.ReleaseMouseCapture();
        bool choice=apply && !stopping?position>=.5:live;
        if(choice!=live)Mode(choice);
        else SettleSegment(Animated);
    }
    bool? displayedMode;
    double position;
    void UpdateSegment(){
        if(displayedMode==live)return;
        bool animate=displayedMode!=null && !mini && !settings && Animated;
        if(draggingSegment)FinishDrag(false);
        displayedMode=live;
        SettleSegment(animate);
    }
    void SettleSegment(bool animate){
        double from=position,to=live?1:0;
        if(!animate){tracks.Remove("mode");Lens(to,0);return;}
        Transition("mode",355,delegate(double t){
            Lens(Mix(from,to,Glide(t)),Math.Sin(Math.PI*Ramp(0,.48,t))*Math.Abs(from-to));
        });
    }
    void Lens(double at,double stretch){
        var lens=Get<Border>("ModeLens");
        position=at;
        double extra=12*stretch;
        lens.Width=70+extra;lens.Height=30-2*stretch;
        Canvas.SetLeft(lens,Math.Max(-2,Math.Min(72-extra,70*at-extra/2)));
        Canvas.SetTop(lens,stretch);
    }

    // Morph one rounded capsule into two. The two neck curves share
    // horizontal tangents at the midpoint. At pinch-off each is replaced
    // by the exact circular arc of the final button.
    static Geometry DropletGeometry(double a,double b,double c,double d,double y,double r,double split){
        if(split>=1){
            var pair=new GeometryGroup{FillRule=FillRule.Nonzero};
            pair.Children.Add(new RectangleGeometry(new Rect(a-r,y-r,b-a+2*r,2*r),r,r));
            pair.Children.Add(new RectangleGeometry(new Rect(c-r,y-r,d-c+2*r,2*r),r,r));
            pair.Freeze();return pair;
        }
        double mid=(b+c)*.5;
        double neck=r*(1-split);
        double span=Math.Min((c-b)*.39,r*.84),tip=span*(1-split*.78);
        var geo=new StreamGeometry();
        using(var pen=geo.Open()){
            pen.BeginFigure(new Point(a,y-r),true,true);
            pen.LineTo(new Point(b,y-r),true,true);
            pen.BezierTo(new Point(b+span,y-r),new Point(mid-tip,y-neck),new Point(mid,y-neck),true,true);
            pen.BezierTo(new Point(mid+tip,y-neck),new Point(c-span,y-r),new Point(c,y-r),true,true);
            pen.LineTo(new Point(d,y-r),true,true);
            pen.ArcTo(new Point(d,y+r),new Size(r,r),0,false,SweepDirection.Clockwise,true,true);
            pen.LineTo(new Point(c,y+r),true,true);
            pen.BezierTo(new Point(c-span,y+r),new Point(mid+tip,y+neck),new Point(mid,y+neck),true,true);
            pen.BezierTo(new Point(mid-tip,y+neck),new Point(b+span,y+r),new Point(b,y+r),true,true);
            pen.LineTo(new Point(a,y+r),true,true);
            pen.ArcTo(new Point(a,y-r),new Size(r,r),0,false,SweepDirection.Clockwise,true,true);
        }
        geo.Freeze();return geo;
    }
    static Color Blend(string first,string second,double t){
        Color a=((SolidColorBrush)Paint(first)).Color,b=((SolidColorBrush)Paint(second)).Color;
        return Color.FromRgb((byte)Mix(a.R,b.R,t),(byte)Mix(a.G,b.G,t),(byte)Mix(a.B,b.B,t));
    }
    static void Locate(FrameworkElement item,double x,double y){
        Canvas.SetLeft(item,x-10);Canvas.SetTop(item,y-10);
    }
    Rect single,muteKey,endKey;
    bool hasSource,compactDrops;
    double separation;
    Rect ButtonRect(string name){
        var button=Btn(name);
        if(button.Visibility!=Visibility.Visible || button.ActualWidth<25)return Rect.Empty;
        var origin=(Visual)Get<Border>("Surface").Child;
        return button.TransformToAncestor(origin).TransformBounds(new Rect(button.RenderSize));
    }
    bool MeasureDropKeys(bool call){
        if(call){
            muteKey=ButtonRect(compactDrops?"MiniMute":"Mute");
            endKey=ButtonRect(compactDrops?"MiniEnd":"Hangup");
            return !muteKey.IsEmpty && !endKey.IsEmpty;
        }
        single=ButtonRect(compactDrops?"MiniMic":"Mic");
        return !single.IsEmpty;
    }
    void CaptureCallChange(){
        if(!presented || shownCall==inCall || !Animated || settings || pointing || folding)return;
        compactDrops=mini;
        hasSource=MeasureDropKeys(!inCall);
    }
    void EndDrops(){
        tracks.Remove("drops");
        Show("Drops",false);
        foreach(var name in new[]{"MiniMic","MiniMute","MiniEnd","Mic","Mute","Hangup"})
            Btn(name).ClearValue(UIElement.OpacityProperty);
        hasSource=false;
    }
    void StartDrops(){
        if(!hasSource || compactDrops!=mini || !Animated || GlassTheme.Contrast){EndDrops();return;}
        if(sampling){
            var stage=Get<Grid>("Stage");
            var size=new Size(w.Width,w.Height);
            stage.Width=size.Width;stage.Height=size.Height;
            stage.Measure(size);stage.Arrange(new Rect(size));stage.UpdateLayout();
        }else w.UpdateLayout();
        if(!MeasureDropKeys(inCall)){EndDrops();return;}
        double from=tracks.ContainsKey("drops")?separation:inCall?0:1,to=inCall?1:0;
        EndDrops();
        Show("Drops",true);
        // Leave the actual controls enabled and in place underneath the
        // unclickable visual. An immediate hang-up never waits on animation.
        foreach(string name in compactDrops?new[]{"MiniMic","MiniMute","MiniEnd"}:new[]{"Mic","Mute","Hangup"})
            Btn(name).Opacity=0;
        Transition("drops",compactDrops?425:465,delegate(double t){
            DrawDrops(Mix(from,to,t));
        },EndDrops);
    }
    void DrawDrops(double t){
        separation=t;
        double move=Ramp(0,.77,t),mix=Ramp(.12,.76,t);
        double neck=Ramp(.06,.68,t);
        double spring=Math.Sin(Math.PI*Ramp(.56,1,t));
        double radius=Mix(single.Height/2,18,move)-2.9*Math.Sin(Math.PI*Ramp(.02,.66,t))+.7*spring;
        double y=Mix(single.Y+single.Height/2,muteKey.Y+muteKey.Height/2,move)-2*spring;
        double left=single.Left+single.Height/2,right=Math.Max(left,single.Right-single.Height/2);
        double centre=muteKey.Left+muteKey.Width/2;
        double a=Mix(left,centre,move)-spring*1.75,b=a;
        double c=Mix(right,endKey.Left+endKey.Height/2,move)+spring*1.35;
        double d=Math.Max(c,Mix(right,endKey.Right-endKey.Height/2,move)+spring*1.35);
        c=Math.Max(c,b);d=Math.Max(d,c);
        var path=Get<IconPath>("DropBridge");
        path.Data=DropletGeometry(a,b,c,d,y,radius,neck);
        double seam=Clamp(((b+c)*.5-a+radius)/(d-a+2*radius));
        var liquid=new LinearGradientBrush{StartPoint=new Point(0,.41),EndPoint=new Point(1,.59)};
        liquid.GradientStops.Add(new GradientStop(Blend("Wave","Panel",mix),0));
        liquid.GradientStops.Add(new GradientStop(Blend("Accent","Tint",mix),Math.Max(0,seam-.065)));
        liquid.GradientStops.Add(new GradientStop(Blend("Accent","Danger",mix),Math.Min(1,seam+.065)));
        liquid.GradientStops.Add(new GradientStop(Blend("Accent","Danger",mix),1));
        liquid.Freeze();path.Fill=liquid;
        var mic=Get<IconPath>("DropMic");
        mic.Stroke=new SolidColorBrush(Blend("OnAccent","AccentInk",mix));Locate(mic,a,y);
        var end=Get<IconPath>("DropEnd");Locate(end,c+(!compactDrops?2:0),y);
        end.Opacity=Ramp(.31,.65,t);
        var label=Label("DropLabel");
        bool before=t<.42;
        label.Text=before?(single.Width<60?"":compactDrops?"通话":"开始通话"):compactDrops?"":"挂断";
        label.Opacity=before?1-Ramp(0,.26,t):Ramp(.69,.95,t);
        label.Foreground=Paint(before?"OnAccent":"OnDanger");
        Canvas.SetLeft(label,before?a+15:c+16);Canvas.SetTop(label,y-9);
    }

    bool presented,shownCall,shownSheet,shownDetails,shownType,shownPaused,shownMuted;
    void PresentChanges(bool typing){
        bool info=details && !fresh;
        var arrow=Get<IconPath>("PlanArrow");
        if(!presented || shownDetails!=info){
            var turn=arrow.RenderTransform as RotateTransform;
            if(turn==null)arrow.RenderTransform=turn=new RotateTransform();
            double old=turn.Angle,goal=info?180:0;
            if(!presented || mini || settings)turn.Angle=goal;
            else {
                Transition("plan",280,delegate(double t){turn.Angle=Mix(old,goal,Glide(t));});
                Enter(Get<FrameworkElement>(info?"Details":"Scroll"),0,info?-12:9,245);
            }
        }
        if(presented){
            if(shownCall!=inCall){
                StartDrops();
                if(!mini){
                    Enter(Get<FrameworkElement>("Hero"),0,inCall?8:-8,330);
                    Enter(Label("Greeting"),0,8,320);
                    Enter(Label("Intro"),0,6,345);
                    Enter(Get<FrameworkElement>(inCall?"CallCard":"Suggestions"),0,9,300);
                }
            }
            if(shownSheet!=settings && !mini){
                Enter(Get<FrameworkElement>(settings?"Settings":"History"),settings?22:-16,0,320);
                Enter(Get<FrameworkElement>(settings?"SheetTitle":"Identity"),settings?14:-12,0,245);
                if(!settings)Enter(Get<FrameworkElement>("Toolbar"),-10,0,245);
            }
            if(shownType!=typing && shownCall==inCall){
                if(typing)Pop(Btn(mini?"MiniSend":"Send"));
                else if(!inCall)Pop(Btn(mini?"MiniMic":"Mic"));
            }
            if(shownPaused!=paused && !mini)Pop(Get<IconPath>("PauseIcon"));
            if(shownMuted!=muted && inCall)Pop(Get<IconPath>(mini?"MiniMuteIcon":"MuteIcon"));
        }
        shownCall=inCall;shownSheet=settings;shownDetails=info;shownType=typing;
        shownPaused=paused;shownMuted=muted;presented=true;
    }
}
