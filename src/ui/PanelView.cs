using System;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using IconPath = System.Windows.Shapes.Path;

sealed partial class PanelApp {
    const double CompactHeight=76, PanelWidth=400, PanelHeight=636;

    static Brush Paint(string name){return (Brush)Application.Current.FindResource(name);}
    static Geometry Symbol(string name){return (Geometry)Application.Current.FindResource(name);}
    static void Named(Button button,string name){AutomationProperties.SetName(button,name);}
    void Chosen(string name,bool selected){
        var b=Btn(name);
        b.Tag=selected?"chosen":null;
        AutomationProperties.SetItemStatus(b,selected?"已选中":"");
    }
    void MoveBar(){
        if(!mini || pointing || Mouse.LeftButton!=MouseButtonState.Pressed)return;
        w.DragMove();
        var area=SystemParameters.WorkArea;
        left=w.Left+w.Width/2 < area.Left+area.Width/2;
        top=w.Top+w.Height-CompactHeight;
        Dock(true);
    }
    void WireCompactDrag(){
        Label("MiniMode").MouseLeftButtonDown+=delegate{MoveBar();};
        var mark=Btn("Expand");
        Point down=new Point();
        mark.PreviewMouseLeftButtonDown+=delegate(object sender,MouseButtonEventArgs e){down=e.GetPosition(w);};
        mark.PreviewMouseMove+=delegate(object sender,MouseEventArgs e){
            if(pointing || !mark.IsMouseCaptured || e.LeftButton!=MouseButtonState.Pressed)return;
            Vector delta=e.GetPosition(w)-down;
            if(Math.Abs(delta.X)<SystemParameters.MinimumHorizontalDragDistance &&
               Math.Abs(delta.Y)<SystemParameters.MinimumVerticalDragDistance)return;
            // Release the button first to avoid opening the panel on mouse up.
            e.Handled=true;mark.ReleaseMouseCapture();MoveBar();
        };
    }
    void RefreshButtons(bool typing){
        Chosen("LiveMode",live);Chosen("PreviewMode",!live);
        var mic=Btn("Mic");
        mic.Background=Paint(typing?"IceLens":"BlueLens");
        mic.Foreground=Paint(typing?"AccentInk":"OnAccent");
        mic.Padding=new Thickness(typing?8:12,0,typing?8:12,0);
        Show("MicLabel",!typing);
        Label("PauseLabel").Text=paused?"继续":"暂停";
        Named(Btn("Pause"),Label("PauseLabel").Text);
        Get<IconPath>("PauseIcon").Data=Symbol(paused?"PlayShape":"PauseShape");
        Get<IconPath>("PauseIcon").Fill=paused?Paint("Ink"):Brushes.Transparent;
        Get<IconPath>("PauseIcon").StrokeThickness=paused?1:2.5;
        Named(Btn("Send"),Label("SendLabel").Text);
        Named(Btn("Tier"),"屏幕识别 · "+Label("TierName").Text);
        string plan=Label("PlanTitle").Text;
        if(Label("PlanCount").Text.Length>0)plan+=" · "+Label("PlanCount").Text;
        Named(Btn("PlanBar"),(details?"收起步骤 · ":"查看步骤 · ")+plan);
        Btn("PlanBar").ToolTip=details?"返回对话":plan+" · 展开步骤";
        UpdateSegment();
    }
    void ArrangeComposer(){
        // An empty call needs only one row. A typed draft gets its own line
        // immediately, before a Send button could cover any of the text.
        bool inline=inCall && input.Text.Length==0;
        input.Height=inCall?(inline?28:48):56;
        var buttons=Get<DockPanel>("ComposeButtons");
        Grid.SetColumnSpan(Get<Grid>("TextArea"),inline?1:2);
        Grid.SetColumnSpan(buttons,inline?1:2);
        Grid.SetRow(buttons,inline?0:1);
        Grid.SetColumn(buttons,inline?1:0);
        buttons.Margin=new Thickness(0,inline?0:6,0,0);
    }
    bool shortPanel, choiceHint;
    void RefreshInfo(){
        Show("TaskInfo",!settings && !(shortPanel && choiceHint && waiting && !details) &&
            (Label("Progress").Text.Length>0 || Label("Clock").Text.Length>0));
    }
    void FitHeight(double height){
        bool tight=height<580;
        if(tight!=shortPanel){
            shortPanel=tight;
            var full=Get<Grid>("Full");
            full.Margin=tight?new Thickness(16,8,16,4):new Thickness(16,12,16,8);
            full.RowDefinitions[0].Height=new GridLength(tight?32:38);
            full.RowDefinitions[1].Height=new GridLength(tight?44:52);
            full.RowDefinitions[6].Height=new GridLength(tight?32:36);
            Btn("PlanBar").Height=tight?34:40;
            Btn("PlanBar").Margin=new Thickness(0,0,0,tight?4:8);
        }
        // The window already says "等你回答". Keep the actual prompt, actions
        // and any spoken transcript, even if the user has a small work area.
        if(pendingQuestion!=null)pendingQuestion.Children[0].Visibility=
            tight && waiting && !assisting?Visibility.Collapsed:Visibility.Visible;
        RefreshInfo();
    }
    void ScrollLatest(){
        var scroll=Get<ScrollViewer>("Scroll");
        if(pendingQuestion==null || pendingQuestion.Parent==null){
            scroll.ScrollToEnd();
            return;
        }
        // For long questions, show the prompt and the first option first.
        // WPF clamps to the bottom when the whole question fits.
        var bubble=(FrameworkElement)pendingQuestion.Parent;
        scroll.ScrollToVerticalOffset(Math.Max(0,bubble.TranslatePoint(new Point(),messages).Y));
    }
    void QueueLatest(){
        w.Dispatcher.BeginInvoke(System.Windows.Threading.DispatcherPriority.Background,new Action(ScrollLatest));
    }
    void RefreshLayers(){
        // Take covered controls out of the keyboard tab order. Keep the call
        // controls reachable even when the settings sheet is open.
        Show("History",!settings);Show("Toolbar",!settings);
        if(!mini)FitHeight(w.Height);
        Show("Footer",!settings);Show("Composer",!settings || inCall);
        bool returning=Get<ScrollViewer>("Scroll").Visibility!=Visibility.Visible;
        Show("Scroll",!settings && messages.Children.Count>0 && !(details && !fresh));
        if(returning && !settings && !details && pendingQuestion!=null)QueueLatest();
        Show("ActionsTitle",Label("Actions").Text.Length>0);
        Grid.SetRowSpan(Get<Border>("Settings"),inCall?4:6);
        if(!inCall)SignalLevel(0);
    }
    void RefreshCall(){
        string name=muted?"解除静音":"静音";
        var icon=Symbol(muted?"MicOff":"Microphone");
        Get<IconPath>("MuteIcon").Data=Get<IconPath>("MiniMuteIcon").Data=icon;
        Named(Btn("Mute"),name);Named(Btn("MiniMute"),name);
        Btn("Mute").IsEnabled=Btn("MiniMute").IsEnabled=connected || muted;
        Btn("Mute").ToolTip=Btn("MiniMute").ToolTip=muted?"解除静音 · Ctrl + M":"静音，保留当前任务 · Ctrl + M";
        Btn("Mute").Foreground=Btn("MiniMute").Foreground=Paint(muted?"DangerInk":"AccentInk");
        Btn("MiniMute").Background=Paint(muted?"Rose":"IceLens");
        Get<Border>("CallCard").Background=Paint(muted?"Tray":"IceLens");
        Label("CallTitle").Foreground=Paint(muted?"Secondary":"AccentInk");
    }

    // The large waveform has three translucent, phase-offset ribbons. Its
    // amplitude is set by the same audio level as both five-bar meters.
    void MakeMeters(){
        var signal=Get<Canvas>("Signal");
        for(int i=0;i<3;i++){
            var gradient=new LinearGradientBrush{StartPoint=new Point(0,.6),EndPoint=new Point(1,.4)};
            string[] colors=i==0?new[]{"Ocean","Accent","Aqua"}:
                i==1?new[]{"Aqua","Wave","Ocean"}:new[]{"Wave","Aqua","Ocean"};
            for(int j=0;j<3;j++)gradient.GradientStops.Add(
                new GradientStop(((SolidColorBrush)Paint(colors[j])).Color,j*.5));
            gradient.Freeze();
            signal.Children.Add(new IconPath{Fill=gradient,Stroke=gradient,StrokeThickness=1,Opacity=.5+.12*i});
        }
        foreach(string name in new[]{"Levels","MiniLevels"})for(int i=0;i<5;i++)
            Get<StackPanel>(name).Children.Add(new Border{
                Width=3,Height=4,CornerRadius=new CornerRadius(1.5),Margin=new Thickness(1,0,1,0),
                VerticalAlignment=VerticalAlignment.Center,Background=Paint("Accent")
            });
    }
    void SignalLevel(double value){
        if(mini || !inCall || settings || messages.Children.Count>0)return;
        double strength=muted?0:Math.Min(1,Math.Max(0,value)*1.8);
        double phase=strength>0 && GlassTheme.Animations?callClock.Elapsed.TotalSeconds*6:0;
        DrawSignal(strength,phase);
    }
    void DrawSignal(double strength,double phase){
        var waves=Get<Canvas>("Signal").Children;
        for(int j=0;j<waves.Count;j++){
            var shape=new StreamGeometry();
            using(var path=shape.Open()){
                path.BeginFigure(new Point(2,44),true,true);
                for(int sign=1;sign>=-1;sign-=2)for(int i=0;i<=84;i++){
                    double x=sign>0?i/84d:1-i/84d;
                    double envelope=Math.Pow(Math.Sin(Math.PI*x),1.35);
                    double angle=x*9.7+phase+j*2.19;
                    double offset=Math.Sin(angle)*.58+Math.Cos(angle*1.9+j)*.13;
                    double amplitude=muted?0:envelope*(23+strength*16);
                    double radius=.45+amplitude*(.17+.14*Math.Sin(angle-.5));
                    path.LineTo(new Point(2+x*248,44+offset*amplitude+sign*radius),true,true);
                }
            }
            shape.Freeze();
            ((IconPath)waves[j]).Data=shape;
        }
    }

    static Button AnswerButton(int number,string text,bool compact){
        var content=new DockPanel();
        var ordinal=new Border{
            Width=22,Height=22,CornerRadius=new CornerRadius(11),Background=Paint("Tint"),
            Margin=new Thickness(0,0,8,0),VerticalAlignment=VerticalAlignment.Center,
            Child=new TextBlock{Text=number.ToString(),FontWeight=FontWeights.Medium,FontSize=12,
                Foreground=Paint("AccentInk"),HorizontalAlignment=HorizontalAlignment.Center,VerticalAlignment=VerticalAlignment.Center}
        };
        content.Children.Add(ordinal);
        if(!compact){
            var arrow=new IconPath{Style=(Style)Application.Current.FindResource("GlyphSmall"),
                Data=Symbol("NextShape"),Stroke=Paint("Quiet"),Margin=new Thickness(8,0,0,0)};
            DockPanel.SetDock(arrow,System.Windows.Controls.Dock.Right);
            content.Children.Add(arrow);
        }
        content.Children.Add(new TextBlock{Text=text,TextWrapping=TextWrapping.Wrap,VerticalAlignment=VerticalAlignment.Center});
        var button=new Button{
            Style=(Style)Application.Current.FindResource("Option"),Content=content,FontSize=13,MinHeight=34,
            Margin=new Thickness(0,6,compact?6:0,0),Padding=new Thickness(8,5,10,5),
            MaxWidth=compact?284:306,ToolTip=text
        };
        Named(button,"第"+number+"项，"+text);
        return button;
    }
    void RenderSteps(System.Collections.Generic.List<string> steps,int done){
        var body=Get<StackPanel>("Steps");
        body.Children.Clear();
        if(steps.Count==0){
            body.Children.Add(new TextBlock{Text="有多个步骤时，计划会显示在这里。",Foreground=Paint("Quiet"),FontSize=13});
            return;
        }
        for(int i=0;i<steps.Count;i++){
            bool finished=i<done, current=i==done;
            var row=new DockPanel{Margin=new Thickness(0,4,4,6)};
            var badge=new Border{Width=22,Height=22,CornerRadius=new CornerRadius(11),
                Margin=new Thickness(0,0,10,0),VerticalAlignment=VerticalAlignment.Top,
                Background=Paint(finished?"Tint":current?"Accent":"Layer")};
            if(finished)badge.Child=new IconPath{Style=(Style)Application.Current.FindResource("GlyphSmall"),
                Data=Symbol("CheckShape"),Stroke=Paint("AccentInk"),StrokeThickness=2};
            else badge.Child=new TextBlock{Text=(i+1).ToString(),FontSize=12,Foreground=Paint(current?"OnAccent":"Quiet"),
                HorizontalAlignment=HorizontalAlignment.Center,VerticalAlignment=VerticalAlignment.Center};
            row.Children.Add(badge);
            var title=new TextBlock{Text=steps[i],LineHeight=22,TextWrapping=TextWrapping.Wrap,
                FontWeight=current?FontWeights.Medium:FontWeights.Normal,Foreground=Paint(current?"AccentInk":finished?"Secondary":"Quiet")};
            AutomationProperties.SetName(title,(finished?"已完成":current?"当前步骤":"待办")+" · "+steps[i]);
            row.Children.Add(title);
            body.Children.Add(row);
        }
    }
}
