// Offline showcase. The background is synthetic. Controls, motion and timing
// all come from the production panel. No desktop capture, real voice or API.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;

sealed partial class PanelApp {
    static Color Hex(string value){return (Color)ColorConverter.ConvertFromString(value);}
    static void Wash(DrawingContext dc,Rect bounds,string color,double x,double y,double rx,double ry){
        var fill=new RadialGradientBrush{GradientOrigin=new Point(x,y),Center=new Point(x,y),RadiusX=rx,RadiusY=ry};
        var c=Hex(color);
        fill.GradientStops.Add(new GradientStop(c,0));
        c.A=0;
        fill.GradientStops.Add(new GradientStop(c,1));
        dc.DrawRectangle(fill,null,bounds);
    }
    void Frame(string output,int number,bool closeup){
        var night=GlassTheme.Night;
        var size=closeup?new Size(358,108):new Size(448,684);
        var bounds=new Rect(size);
        var frame=new DrawingVisual();
        using(var dc=frame.RenderOpen()){
            var wash=new LinearGradientBrush(Hex(night?"#141432":"#E3EBFF"),Hex(night?"#2F4472":"#93B9F0"),68);
            dc.DrawRectangle(wash,null,bounds);
            Wash(dc,bounds,night?"#684DB9":"#B5A2F8",.07,.08,.65,.8);
            Wash(dc,bounds,night?"#084AA7":"#75BBF4",1,.35,.69,.9);
            Wash(dc,bounds,night?"#376B99":"#A8E0F8",.06,.88,.85,.56);
            Wash(dc,bounds,night?"#211C4B":"#FFEAE8",.89,1,.7,.58);
            // Keep the outside edge anchored like the actual dock.
            double x=closeup?(size.Width-w.Width)/2:size.Width-w.Width-24;
            double y=(size.Height-w.Height)/2;
            var brush=new VisualBrush(visual){AutoLayoutContent=false,ViewboxUnits=BrushMappingMode.Absolute,Viewbox=new Rect(0,0,w.Width,w.Height),
                AlignmentX=AlignmentX.Left,AlignmentY=AlignmentY.Top,Stretch=Stretch.Fill};
            dc.DrawRectangle(brush,null,new Rect(x,y,w.Width,w.Height));
        }
        var bmp=new RenderTargetBitmap((int)size.Width*2,(int)size.Height*2,192,192,PixelFormats.Pbgra32);
        bmp.Render(frame);
        var writer=new PngBitmapEncoder();writer.Frames.Add(BitmapFrame.Create(bmp));
        string name=number.ToString("D4",CultureInfo.InvariantCulture)+".png";
        using(var stream=File.Create(Path.Combine(output,name)))writer.Save(stream);
    }
    public static void RenderReel(string output,bool closeup){
        Directory.CreateDirectory(output);
        var p=MotionPanel(2,"motion");
        p.Get<Border>("Base").Visibility=Visibility.Hidden;
        if(closeup)p.Dock(true);
        p.LayoutFrame();
        int total=closeup?108:348;
        for(int i=0;i<total;i++){
            if(closeup)p.ShortReel(i);else p.LongReel(i);
            p.At(i==0?0:1000d/30);
            p.Frame(output,i,closeup);
        }
        p.Rest();
    }
    void ShortReel(int i){
        switch(i){
        case 12: FixtureCall(true);break;
        case 29: speaking=true;Transcript("打开日历");CallStatus();break;
        case 54: speaking=false;IdleTranscript();CallStatus();Label("MiniCallTime").Text="00:01";break;
        case 76: FixtureCall(false);break;
        }
        if(speaking)SampleLevel(i);
    }
    void SampleLevel(int i){
        double a=(.12+.56*Math.Pow(Math.Sin(i*.12),2))*(.62+.38*Math.Cos(i*.75));
        DrawLevel(a);
        if(!mini && messages.Children.Count==0)DrawSignal(a,i*.24);
    }
    void LongReel(int i){
        switch(i){
        case 19: draggingSegment=true;Scrub(.72);break;
        case 20: Scrub(.60);break;
        case 21: Scrub(.48);break;
        case 22: Scrub(.40);FinishDrag(true);break;
        case 40: Mode(true);break;
        case 60: OpenSettings();break;
        case 92: DismissKey();break;
        case 110: ChangeDock(true);break;
        case 130: FixtureCall(true);break;
        case 155: ChangeDock(false);break;
        case 162: Label("CallTime").Text="00:01";break;
        case 181: speaking=true;Transcript("整理");CallStatus();break;
        case 186: Transcript("整理这周的");break;
        case 190: Label("CallTime").Text="00:02";break;
        case 193: Transcript("整理这周的会议记录");break;
        case 202: Transcript("整理这周的会议记录，按日期归类");break;
        case 220:
            speaking=false;fresh=false;active=true;
            Label("CallTime").Text="00:03";State("实操中","Accent");
            const string goal="整理这周的会议记录，按日期归类。";
            Add(goal,true,false,null,true);
            Plan(new Dictionary<string,object>{{"title","整理本周会议记录"},{"goal",goal},{"extended",true},
                {"steps",new[]{"查找会议记录","核对文件日期","按日期归类"}},{"done",1}});
            Progress("正在核对日期",true);IdleTranscript();Update();break;
        case 241: Label("Clock").Text="00:01";break;
        case 246: details=true;Update();break;
        case 250: Label("CallTime").Text="00:04";break;
        case 270: Label("Clock").Text="00:02";break;
        case 277: details=false;Update();break;
        case 280: Label("CallTime").Text="00:05";break;
        case 284: active=false;Add("已按日期整理好本周的会议记录。");Progress("已完成");State("完成","Positive");
            Label("PlanCount").Text="3/3 已完成";IdleTranscript();Update();break;
        case 310: FixtureCall(false);Progress("已完成");break;
        case 324: input.Text="打开文件夹";break;
        }
        if(speaking)SampleLevel(i);
    }
}
