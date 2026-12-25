using System;
using System.Reflection;
using System.Windows;
using System.Windows.Markup;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media.Animation;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using Microsoft.Win32;

// Shared by both executables. Load before parsing a window so that XAML, the
// message history and the live audio controls all resolve the same brushes.
static class GlassTheme {
    public static bool Contrast { get; private set; }
    public static bool Night { get; private set; }
    public static bool Animations {
        get { return !SystemParameters.HighContrast && SystemParameters.ClientAreaAnimation; }
    }

    static Color ColorOf(string hex){return (Color)ColorConverter.ConvertFromString(hex);}
    static void Material(string name,string fallback,string day,string night,bool radial=false){
        var resources=Application.Current.Resources;
        if(Contrast){resources.Add(name,resources[fallback]);return;}
        var stops=(Night?night:day).Split(' ');
        GradientBrush brush=radial?(GradientBrush)new RadialGradientBrush():
            new LinearGradientBrush{StartPoint=new Point(.36,0),EndPoint=new Point(.64,1)};
        for(int i=0;i<stops.Length;i++)
            brush.GradientStops.Add(new GradientStop(ColorOf(stops[i]),(double)i/(stops.Length-1)));
        brush.Freeze();resources.Add(name,brush);
    }
    // The hit box never moves. Only the painted content responds to pressure.
    static void Press(object sender,RoutedEventArgs args){
        var b=(Button)sender;
        if(!b.IsLoaded || !b.IsEnabled || !Animations || b.Template==null)return;
        var face=b.Template.FindName("Motion",b) as Grid;
        if(face==null)return;
        var transform=face.RenderTransform as ScaleTransform;
        if(transform==null || transform.IsFrozen)face.RenderTransform=transform=new ScaleTransform();
        bool down=b.IsPressed;
        double goal=down?.935:b.IsMouseOver && b.ActualWidth<155?1.032:1;
        var pulse=new DoubleAnimation(goal,TimeSpan.FromMilliseconds(down?84:235)){
            EasingFunction=down?(IEasingFunction)new CubicEase{EasingMode=EasingMode.EaseOut}:
                new BackEase{Amplitude=.42,EasingMode=EasingMode.EaseOut}
        };
        transform.BeginAnimation(ScaleTransform.ScaleXProperty,pulse);
        transform.BeginAnimation(ScaleTransform.ScaleYProperty,pulse);
    }
    static void Toggle(object sender,RoutedEventArgs args){
        var b=(CheckBox)sender;
        if(!b.IsLoaded || !b.IsVisible || !Animations || b.Template==null)return;
        var thumb=b.Template.FindName("thumb",b) as Border;
        var track=b.Template.FindName("track",b) as Border;
        if(thumb==null || track==null)return;
        var transforms=(TransformGroup)thumb.RenderTransform;
        if(transforms.IsFrozen)thumb.RenderTransform=transforms=transforms.Clone();
        var offset=(TranslateTransform)transforms.Children[1];
        var stretch=(ScaleTransform)transforms.Children[0];
        bool on=b.IsChecked==true;
        var shift=new DoubleAnimation(offset.X+(on?-17:17),0,TimeSpan.FromMilliseconds(280)){
            EasingFunction=new BackEase{Amplitude=.44,EasingMode=EasingMode.EaseOut},FillBehavior=FillBehavior.Stop
        };
        offset.BeginAnimation(TranslateTransform.XProperty,shift);
        stretch.BeginAnimation(ScaleTransform.ScaleXProperty,new DoubleAnimation(1,1.21,TimeSpan.FromMilliseconds(100)){
            AutoReverse=true,FillBehavior=FillBehavior.Stop});
        track.BeginAnimation(UIElement.OpacityProperty,new DoubleAnimation(on?0:1,on?1:0,TimeSpan.FromMilliseconds(154)){
            FillBehavior=FillBehavior.Stop});
    }
    static void RegisterFeedback(){
        var type=typeof(Button);
        EventManager.RegisterClassHandler(type,Mouse.MouseEnterEvent,new MouseEventHandler(Press),true);
        EventManager.RegisterClassHandler(type,Mouse.MouseLeaveEvent,new MouseEventHandler(Press),true);
        EventManager.RegisterClassHandler(type,Mouse.MouseDownEvent,new MouseButtonEventHandler(Press),true);
        EventManager.RegisterClassHandler(type,Mouse.MouseUpEvent,new MouseButtonEventHandler(Press),true);
        EventManager.RegisterClassHandler(type,Mouse.LostMouseCaptureEvent,new MouseEventHandler(Press),true);
        EventManager.RegisterClassHandler(typeof(CheckBox),CheckBox.CheckedEvent,new RoutedEventHandler(Toggle));
        EventManager.RegisterClassHandler(typeof(CheckBox),CheckBox.UncheckedEvent,new RoutedEventHandler(Toggle));
    }
    static bool DarkApps(){
        try{
            const string key=@"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize";
            return Object.Equals(Registry.GetValue(key,"AppsUseLightTheme",1),0);
        }catch(System.Security.SecurityException){return false;}
         catch(UnauthorizedAccessException){return false;}
         catch(System.IO.IOException){return false;}
    }

    public static void Load(bool? dark=null){
        bool night=Night=dark??DarkApps();
        bool contrast=Contrast=dark==null && SystemParameters.HighContrast;
        var app=Application.Current;
        RegisterFeedback();
        Action<string,string,string,Brush> add=delegate(string name,string light,string deep,Brush system){
            Brush brush=contrast?system:(Brush)new BrushConverter().ConvertFromString(night?deep:light);
            if(!brush.IsFrozen && brush.CanFreeze)brush.Freeze();
            app.Resources.Add(name,brush);
        };
        Brush text=SystemColors.WindowTextBrush, baseColor=SystemColors.WindowBrush;
        Brush highlight=SystemColors.HighlightBrush, selected=SystemColors.HighlightTextBrush;
        add("Canvas",   "#E7ECF6","#151925",baseColor);
        add("Panel",    "#FFFFFF","#232836",baseColor);
        add("Layer",    "#E3E9F4","#303747",baseColor);
        add("Edge",     "#BDC9DF","#515D77",text);
        add("Divider",  "#D9DFEB","#3B4356",text);
        add("Ink",      "#111722","#F7F8FE",text);
        add("Secondary","#363F53","#D4DCEC",text);
        add("Quiet",    "#4B566B","#B9C5DC",text);
        add("Hover",    "#100E255A","#20F3FAFF",Brushes.Transparent);
        add("Pressed",  "#20132F64","#31F3FAFF",Brushes.Transparent);
        add("Accent",   "#045EE3","#86BEFF",highlight);
        add("OnAccent", "#FFFFFF","#071C40",selected);
        add("AccentInk","#054FC1","#A0CAFF",text);
        add("Tint",     "#E2EDFF","#223B5C",baseColor);
        add("SoftLine", "#B4D1FE","#5477B1",text);
        add("Wave",     "#1773EC","#64C2FF",text);
        add("Aqua",     "#16B1E6","#67EAFF",text);
        add("Ocean",    "#3747DE","#8998FF",text);
        add("Positive", "#098654","#50E4AC",text);
        add("Amber",    "#995609","#FFCC77",text);
        add("Danger",   "#CD2537","#FF999E",highlight);
        add("OnDanger", "#FFFFFF","#390B18",selected);
        add("DangerInk","#AB192C","#FFB2BC",text);
        add("Rose",     "#FFE5E9","#4C2837",baseColor);
        add("ShadowInk","#28263556","#66101626",Brushes.Transparent);
        add("Outline",  "#25112A60","#7546516B",text);
        add("Sheen",    "#68FFFFFF","#33D0E4FF",Brushes.Transparent);
        add("Hairline", "#26203E6F","#38E6F1FF",text);
        add("Tray",     "#1A1D3969","#6F0B1221",baseColor);
        add("Clear",    "#00000000","#00000000",Brushes.Transparent);
        add("Pearl",    "#DFFFFFFF","#EB555D70",highlight);
        add("SelectionInk","#111722","#F7F8FE",selected);
        add("SwitchOff","#7F8796AD","#AE515C71",text);
        add("Snow",     "#FEFFFF","#FEFFFF",baseColor);
        // Only the outer pane uses a desktop backdrop. Internal controls
        // refract a small amount of its colour with translucent tints.
        Material("Frost","Canvas","#E9FCFDFF #B3EDF4FF #BEE9EDFA #CCE8F0FF #DDFAFCFF",
            "#DE272E41 #C3111826 #CA141A2B #D81F2537 #EA252A39");
        Material("Rim","Edge","#FFFFFFFF #7EFFFFFF #49F6F9FF #DBFFFFFF",
            "#A5FAFFFF #20859ACC #347F96CE #7FA2BEE4");
        Material("Sheet","Panel","#CBFFFFFF #91F9FCFF #AFFFFFFF",
            "#B7424A60 #8E2F374A #AE313849");
        Material("Entry","Panel","#FCFFFFFF #D6FFFFFF #B4FDFEFF",
            "#CF3C4357 #DB242D41 #B72E374A");
        Material("BlueLens","Accent","#0870F2 #055EED #064BD6 #0D64E4",
            "#BBE0FF #99CCFF #72ACFE #82B9FF");
        Material("RedLens","Danger","#EC3547 #D71932 #C81833",
            "#FFC0C9 #FF9BA4 #FE838F");
        Material("IceLens","Tint","#FCFFFFFF #BED4E8FF #F2F1F8FF",
            "#CB4E6185 #DB253859 #DF394F74");
        Material("Indigo","Clear","#459B8FFF #1A8B9DFF #007D99FF",
            "#655752DD #224255E5 #000E3CB3",true);
        Material("Sky","Clear","#4B79C9FF #1A63C2FF #004DACFF",
            "#794C97DE #242978E0 #002F66C4",true);
        Material("Halo","Clear","#669EE2FF #295795FF #003688FF",
            "#8741B3FF #373695FF #002552EE",true);
        Material("Reflection","Clear","#C6FFFFFF #42FFFFFF #00FFFFFF",
            "#76DFEEFF #19B9C4FF #00BAE2FF",true);
        using(var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream("Glass.xaml"))
            app.Resources.MergedDictionaries.Add((ResourceDictionary)XamlReader.Load(stream));
    }

    public static BitmapImage Brand(int size,string resource="cuetern.png"){
        var mark=new BitmapImage();
        using(var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream(resource)){
            mark.BeginInit();mark.CacheOption=BitmapCacheOption.OnLoad;mark.DecodePixelWidth=size;
            mark.StreamSource=stream;mark.EndInit();mark.Freeze();
        }
        return mark;
    }
}
