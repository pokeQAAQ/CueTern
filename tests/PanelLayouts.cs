// The normal PanelApp is compiled into this offline test with a different
// entry point. No window is shown and Loaded never starts the worker.
using System;
using System.Collections.Generic;
using System.IO;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;

static class PanelLayouts {
    [STAThread] public static int Main(string[] args){
        try{
            var app=new Application();
            GlassTheme.Load(args[0]=="dark");
            PanelApp.ValidatePalette();
            if(args.Length==4){
                foreach(string item in new[]{"bar","panel"}){
                    if(args[2]!="all" && args[2]!=item)continue;
                    PanelApp.RenderReel(Path.Combine(args[3],args[0]+"-"+item),item=="bar");
                    Console.WriteLine("{0} {1} sequence rendered",args[0],item);
                }
            }
            int count=0;
            foreach(int scale in new[]{100,125,150,200}){
                string slug=args[0]+"-"+scale;
                PanelApp.MotionChecks(scale/100.0,slug);
                count+=PanelApp.LayoutSuite(scale/100.0,slug,args.Length==2?Path.Combine(args[1],slug):null);
            }
            Console.WriteLine("{0} layout checks: {1} states at 100%, 125%, 150%, 200%",args[0],count);
            GC.KeepAlive(app);
            return 0;
        }catch(Exception e){Console.Error.WriteLine(e);return 2;}
    }
}

sealed partial class PanelApp {
    static double Channel(byte b){
        double c=b/255.0;
        return c<=.04045?c/12.92:Math.Pow((c+.055)/1.055,2.4);
    }
    static double Luminance(string name){
        var c=((SolidColorBrush)Paint(name)).Color;
        return .2126*Channel(c.R)+.7152*Channel(c.G)+.0722*Channel(c.B);
    }
    static void Contrast(string foreground,string background){
        double a=Luminance(foreground),b=Luminance(background);
        double ratio=(Math.Max(a,b)+.05)/(Math.Min(a,b)+.05);
        if(ratio<4.5)throw new Exception(String.Format("Low contrast {0} on {1}: {2:F2}",foreground,background,ratio));
    }
    public static void ValidatePalette(){
        foreach(string bg in new[]{"Canvas","Panel","Layer","Tint"})
            foreach(string fg in new[]{"Ink","Secondary","Quiet","AccentInk"})Contrast(fg,bg);
        Contrast("OnAccent","Accent");Contrast("OnDanger","Danger");Contrast("DangerInk","Rose");
    }
    string scene, directory, group;
    int count;
    double scale;
    FrameworkElement visual;
    void Check(bool ok,string detail){
        if(!ok)throw new Exception(group+"/"+scene+" — "+detail);
    }
    bool InTree(FrameworkElement el){
        DependencyObject current=el;
        while(current!=null){
            var item=current as UIElement;
            if(item!=null && item.Visibility!=Visibility.Visible)return false;
            if(current==visual)return true;
            current=VisualTreeHelper.GetParent(current);
        }
        return false;
    }
    Rect Bounds(FrameworkElement element){
        return element.TransformToAncestor(visual).TransformBounds(new Rect(element.RenderSize));
    }
    void Inspect(string name,params string[] controls){
        scene=name;count++;
        // Layout the default and short panels independently of the host display.
        var size=new Size(w.Width,mini?w.Height:name=="short-panel"?488:PanelHeight);
        if(!mini)FitHeight(size.Height);
        visual.Measure(size);visual.Arrange(new Rect(size));visual.UpdateLayout();
        ScrollLatest();visual.UpdateLayout();
        Check(VisualTreeHelper.GetDpi(visual).DpiScaleX==scale,"DPI was not applied");
        var panel=Bounds(Get<Border>("Surface"));
        panel.Inflate(1,1);
        var hits=new Dictionary<string,Rect>();
        foreach(string key in controls){
            var el=Get<FrameworkElement>(key);
            Check(InTree(el),key+" missing");
            var box=Bounds(el);
            Check(box.Width>=12 && box.Height>=10,key+" collapsed "+box);
            Check(panel.Contains(box),key+" outside panel "+box);
            if(el is Button){
                Check(box.Width>=29 && box.Height>=29,key+" hit box "+box);
                Check(!String.IsNullOrEmpty(AutomationProperties.GetName(el)) || el is ContentControl && ((ContentControl)el).Content is string,key+" needs an accessible name");
            }
            foreach(var previous in hits){
                Rect overlap=Rect.Intersect(previous.Value,box);
                Check(overlap.IsEmpty || overlap.Width<=1 || overlap.Height<=1,key+" overlaps "+previous.Key);
            }
            hits.Add(key,box);
        }
        if(directory==null)return;
        Directory.CreateDirectory(directory);
        var bmp=new RenderTargetBitmap((int)Math.Ceiling(size.Width*scale),(int)Math.Ceiling(size.Height*scale),
            96*scale,96*scale,PixelFormats.Pbgra32);
        bmp.Render(visual);
        var enc=new PngBitmapEncoder();enc.Frames.Add(BitmapFrame.Create(bmp));
        using(var stream=File.Create(Path.Combine(directory,scene+".png")))enc.Save(stream);
    }
    public static int LayoutSuite(double scale,string group,string directory){
        var panel=new PanelApp(true,false);
        panel.scale=scale;panel.group=group;panel.directory=directory;
        panel.visual=(FrameworkElement)panel.w.Content;
        VisualTreeHelper.SetRootDpi(panel.visual,new DpiScale(scale,scale));
        panel.Exercise();
        return panel.count;
    }
    void Exercise(){
        ready=true;hasKey=true;live=true;Help();State("就绪","Positive");Update();
        Inspect("start","Input","Mic","Pin","PreviewMode","LiveMode","NewChat","Side","Exit","Fold","Tier","HelpButton");
        Show("Restore",true);Inspect("restore","Restore","Input","Mic");
        Show("Restore",false);Dock(true);
        Inspect("compact-ready","MiniInput","Expand","MiniMic","MiniMode");
        input.Text="整理今天的日程";
        Inspect("compact-type","MiniInput","MiniSend","Expand","MiniMic");
        input.Clear();inCall=connected=true;Help();IdleTranscript();Label("CallTime").Text=Label("MiniCallTime").Text="01:32";Update();
        Inspect("compact-call","MiniLabel","MiniLevels","MiniCallTime","Expand","MiniMute","MiniEnd");
        Dock(false);
        Inspect("calling","CallTitle","CallTime","Mute","Hangup","Input","Pin");
        var signal=Get<Canvas>("Signal");
        var peak=(System.Windows.Shapes.Path)signal.Children[0];
        double idleHeight=peak.Data.Bounds.Height;
        speaking=true;Transcript("整理一下这周的会议");CallStatus();SetMeter(.36);
        Inspect("listening","Signal","CallTitle","Transcript","Input","Mute","Hangup");
        Check(peak.Data.Bounds.Height>idleHeight,"level did not reach voice indicator");
        speaking=false;muted=true;IdleTranscript();Update();
        Inspect("muted","Mute","Hangup","Input","Pin");
        Check(peak.Data.Bounds.Height<=1,"muted signal still active");
        Check(AutomationProperties.GetName(Btn("Mute"))=="解除静音","incorrect mute action");
        muted=false;fresh=false;active=true;
        State("实操中","Accent");Progress("正在查看屏幕",true);
        string request="找出本周的会议记录，核对日期后按时间归类。";
        Add(request,true,false,null,true);
        Plan(new Dictionary<string,object>{{"title","整理本周会议记录"},{"goal",request},{"extended",true},
            {"steps",new[]{"查找会议记录","核对每份记录的日期","按时间归类"}},{"done",1}});
        IdleTranscript();Update();
        Inspect("running","PlanBar","Input","Pause","Stop","Pin","Mute","Hangup");
        details=true;Update();Inspect("plan","PlanBar","Steps","Input","Pause","Stop","Pin","Mute","Hangup");
        details=false;Update();Dock(true);
        Inspect("compact-progress","MiniTaskTitle","MiniTaskClock","MiniTaskStep","MiniStop","MiniMute","MiniEnd");
        taskCaption=new string('长',120);Label("PlanTitle").Text=taskCaption;Progress(new string('步',150),true);
        Inspect("long-title","MiniTaskTitle","MiniTaskStep","MiniTaskClock","MiniStop","MiniMute","MiniEnd");
        input.Text="先按部门分类，再按时间排序";
        Inspect("compact-edit","MiniInput","MiniSend","MiniStop","MiniMute","MiniEnd");
        Dock(false);Update();Inspect("edit","PlanTitle","PlanCount","Input","Send","Pin","Pause","Stop","Mute","Hangup");
        inCall=connected=false;Update();
        Inspect("edit-offline","Input","Send","Pin","Pause","Stop","Mic");
        active=false;paused=true;State("已暂停","Amber");Update();
        Inspect("paused","Input","Send","Pin","Pause","Stop","Mic");
        paused=false;input.Clear();waiting=true;inCall=connected=true;
        taskCaption=Label("PlanTitle").Text="整理本周会议记录";
        State("等你回答","Amber");Progress("等你选择，也可以直接说新要求",prompt:true);
        var choices=new[]{"周一的项目例会","周三的设计评审","周五的产品会议"};
        string question="先看哪一份记录？";
        Add(question);
        int before=messages.Children.Count;
        Add(question,false,true,choices);IdleTranscript();Update();
        Check(before==messages.Children.Count,"duplicate final question");
        Inspect("choice","PlanBar","Input","Pin","Stop","Mute","Hangup");
        Inspect("short-panel","PlanBar","Input","Pin","Stop","Mute","Hangup");
        var viewport=Bounds(Get<ScrollViewer>("Scroll"));
        Check(Bounds((TextBlock)pendingQuestion.Children[1]).Top>=viewport.Top-1,"question hidden");
        Check(Bounds((Button)pendingQuestion.Children[4]).Bottom<=viewport.Bottom+1,"short list clipped");
        Dock(true);Inspect("compact-choice","MiniNote","MiniChoices","MiniInput","MiniStop","MiniMute","MiniEnd");
        // The worker can stream its question first and supply choices later.
        // Replacing a receipt at the same width must not reuse its old height.
        Receipt(question,false);Inspect("compact-interim","MiniNote","MiniInput","MiniMute","MiniEnd");
        double initialHeight=w.Height;
        Receipt(question,true,choices);Inspect("compact-reply","MiniNote","MiniChoices","MiniInput","MiniMute","MiniEnd");
        var answerArea=Get<ScrollViewer>("ReceiptScroll");
        Check(w.Height>initialHeight,"compact question kept the old height");
        Check(answerArea.ScrollableHeight<1,"short choices require scrolling");
        foreach(Button pick in Get<WrapPanel>("MiniChoices").Children)
            Check(Bounds(pick).Bottom<=Bounds(answerArea).Bottom+1,"compact choice clipped");
        Receipt(new string('文',800),true,new[]{new string('项',100),"第二项"});
        Inspect("long-choice","MiniInput","MiniStop","MiniMute","MiniEnd");
        Check(w.Height<=SystemParameters.WorkArea.Height && w.Height<=CompactHeight+280,"receipt overflow");
        Check(Get<ScrollViewer>("ReceiptScroll").ScrollableHeight>0,"long answer cannot scroll");
        Dock(false);
        var oldCard=pendingQuestion;
        var oldAction=(Button)oldCard.Children[2];
        Add("另一个问题",false,true,new[]{"选项一","选项二"});
        Check(!InTree(oldAction) && oldCard.Children.Count==2 && ((TextBlock)oldCard.Children[1]).Text.Contains(choices[2]),"stale or lost choices");
        Check(activeChoices.Count==2 && activeChoices[0]=="选项一","choice order not refreshed");
        settings=true;KeyStatus();Update();
        Inspect("call-settings","CloseSettings","Input","Mute","Hangup");
        Check(!InTree(Btn("LiveMode")) && !InTree(Btn("NewChat")),"covered controls still reachable");
        waiting=inCall=connected=false;KeyStatus();Update();
        Inspect("settings","CloseSettings","KeyEdit","Auto","Eco","Fine");
        firstVisit=true;hasKey=false;KeyStatus();Update();
        Inspect("welcome","KeyEntry","KeySave","KeySkip","CloseSettings");
        Check(!InTree(input),"covered composer still reachable");
        Check(worker==null && !hotkey,"fixture touched live services");
    }
}
