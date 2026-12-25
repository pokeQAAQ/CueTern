// Deterministic WPF frames. Never opens the microphone or starts a worker.
using System;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;

sealed partial class PanelApp {
    void LayoutFrame(){
        var size=new Size(w.Width,w.Height);
        // Detached roots have no HwndSource to enforce their host bounds.
        // WPF otherwise re-arranges to DesiredSize after an animated child changes.
        visual.Width=size.Width;visual.Height=size.Height;
        visual.Measure(size);visual.Arrange(new Rect(size));visual.UpdateLayout();
    }
    void At(double milliseconds){
        sampleTime+=milliseconds;
        TickMotion(this,EventArgs.Empty);LayoutFrame();
        Check(Math.Abs(visual.ActualWidth-w.Width)<1 && Math.Abs(visual.ActualHeight-w.Height)<1,"frame lost host size");
        if(InTree(Get<Canvas>("Drops"))){
            var bounds=Get<System.Windows.Shapes.Path>("DropBridge").Data.Bounds;
            Check(bounds.Left>=-1 && bounds.Right<=w.Width-21 && bounds.Top>=-1 && bounds.Bottom<=w.Height-21,"drop outside glass");
        }
        if(folding)Check(Get<Grid>("Mini").Opacity+Get<Grid>("Full").Opacity>.53,"empty dock frame");
        foreach(var key in new[]{"MiniMic","MiniMute","MiniEnd","Mic","Mute","Hangup"}){
            var button=Btn(key);
            if(folding && key.StartsWith("Mini")!=(openness<.43))continue;
            if(InTree(button))Check(button.IsHitTestVisible,key+" not interactive");
        }
    }
    void Rest(){
        At(600);
        Check(tracks.Count==0 && !listening && !folding,"transition not settled");
        Check(!InTree(Get<Canvas>("Drops")) && Get<Border>("Surface").Clip==null,"visual layer leaked");
        foreach(var key in new[]{"MiniMic","MiniMute","MiniEnd","Mic","Mute","Hangup"})
            Check(Btn(key).Opacity==1 && Btn(key).IsHitTestVisible,key+" did not recover");
        Check(pane.Width==w.Width-20 && pane.Height==w.Height-20,"glass rect not restored");
    }
    static PanelApp MotionPanel(double dpi,string slug){
        var panel=new PanelApp(true,false);
        panel.group=slug;
        panel.scene="motion";
        panel.visual=(FrameworkElement)panel.w.Content;
        VisualTreeHelper.SetRootDpi(panel.visual,new DpiScale(dpi,dpi));
        panel.ready=panel.hasKey=panel.live=true;
        panel.Help();panel.State("就绪","Positive");panel.Update();
        panel.LayoutFrame();panel.sampling=true;panel.sampleTime=0;
        return panel;
    }
    void FixtureCall(bool on){
        inCall=connected=on;
        speaking=muted=false;
        Help();IdleTranscript();Update();
        Label("CallTime").Text=Label("MiniCallTime").Text="00:00";
    }
    void VerifyPinch(){
        var overlay=Get<Canvas>("Drops");
        var shape=Get<System.Windows.Shapes.Path>("DropBridge");
        Check(InTree(overlay) && !overlay.IsHitTestVisible,"drop did not start");
        At(151);
        Check(shape.Data is StreamGeometry && shape.Data.Bounds.Height>28,"no liquid bridge");
        At(184);
        var pair=shape.Data as GeometryGroup;
        Check(pair!=null && pair.Children.Count==2,"button did not split");
        Check(!pair.Children[0].Bounds.IntersectsWith(pair.Children[1].Bounds),"drops still touching");
    }
    public static void MotionChecks(double dpi,string slug){
        var p=MotionPanel(dpi,slug);
        p.Mode(false);p.At(40);
        double pos=p.position;
        p.Check(pos>0 && pos<1,"segment jumped");
        p.Mode(true);p.Check(Math.Abs(pos-p.position)<.00001,"reversal skipped frames");p.Rest();
        p.Check(p.position==1 && p.live,"mode did not settle");
        p.draggingSegment=true;p.Scrub(.37);
        p.Check(p.position>0 && p.position<.5 && p.live,"drag changed mode before release");
        p.FinishDrag(false);p.Rest();p.Check(p.position==1 && p.live,"cancelled drag changed mode");
        p.draggingSegment=true;p.Scrub(.1);p.FinishDrag(true);p.Rest();
        p.Check(!p.live && p.position==0,"drag did not commit on release");
        p.Mode(true);p.Rest();
        var preview=p.Bounds(p.Btn("PreviewMode"));
        p.OpenSettings();p.At(310);
        p.Check(!preview.IntersectsWith(p.Bounds(p.Btn("CloseSettings"))),"back button overlaps mode");
        p.DismissKey();p.Rest();p.Check(p.live,"changed mode in settings");
        p.FixtureCall(true);p.VerifyPinch();p.Rest();
        p.FixtureCall(false);p.At(222);p.FixtureCall(true);p.At(90);p.FixtureCall(false);p.Rest();
        p.ChangeDock(true);p.At(115);
        p.Check(p.folding && p.pane.Height<PanelHeight-20 && p.pane.Height>CompactHeight,"no moving clip");
        p.Check(Math.Abs(p.pane.Top+p.pane.Height*.5-p.w.Height*.5)<1,"center moved during fold");
        p.ChangeDock(false);p.Rest();p.Check(!p.mini,"reversal failed");
        var area=SystemParameters.WorkArea;
        p.top=area.Top-40;p.left=true;p.ChangeDock(true);p.At(201);
        p.Check(Math.Abs(p.pane.Top-10)<1 && p.pane.Left==10,"upper left anchor");
        p.Rest();p.top=area.Bottom;p.left=false;p.ChangeDock(false);p.At(129);
        p.Check(Math.Abs(p.pane.Bottom-p.w.Height+10)<1 && Math.Abs(p.pane.Right-p.w.Width+10)<1,"lower right anchor");
        p.Rest();p.top=area.Top+(area.Height-CompactHeight)/2;
        p.ChangeDock(true);
        for(int frame=0;frame<20;frame++)p.At(16);
        p.Rest();p.Check(p.mini,"fold failed");
        p.FixtureCall(true);p.VerifyPinch();p.Rest();
        p.FixtureCall(false);p.At(210);p.Check(p.separation>0 && p.separation<1,"merge skipped");p.Rest();
        p.input.Text="明天的天气";p.At(50);p.input.Clear();p.Rest();
        p.ChangeDock(false);p.At(45);p.Dock(true);p.Rest();p.Check(p.mini,"immediate dock failed");
        p.sampling=false;p.FixtureCall(true);p.Dock(false);p.FixtureCall(false);p.Mode(false);
        p.Check(p.tracks.Count==0 && p.position==0 && !p.listening,"reduced animation failed");
        p.Check(p.worker==null && !p.hotkey,"test must stay offline");
    }
}
