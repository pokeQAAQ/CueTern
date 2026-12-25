using System;
using System.Reflection;
using System.Windows;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using Microsoft.Win32;

// Shared by both executables. Load before parsing a window so that XAML, the
// message history and the live audio controls all resolve the same brushes.
static class Fluent {
    static bool DarkApps(){
        try{
            const string key=@"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize";
            return Object.Equals(Registry.GetValue(key,"AppsUseLightTheme",1),0);
        }catch(System.Security.SecurityException){return false;}
         catch(UnauthorizedAccessException){return false;}
         catch(System.IO.IOException){return false;}
    }

    public static void Load(bool? dark=null){
        bool night=dark??DarkApps();
        bool contrast=dark==null && SystemParameters.HighContrast;
        var app=Application.Current;
        Action<string,string,string,Brush> add=delegate(string name,string light,string deep,Brush system){
            Brush brush=contrast?system:(Brush)new BrushConverter().ConvertFromString(night?deep:light);
            if(!brush.IsFrozen && brush.CanFreeze)brush.Freeze();
            app.Resources.Add(name,brush);
        };
        Brush text=SystemColors.WindowTextBrush, baseColor=SystemColors.WindowBrush;
        Brush highlight=SystemColors.HighlightBrush, selected=SystemColors.HighlightTextBrush;
        add("Canvas",   "#F4F7F8","#161F23",baseColor);
        add("Panel",    "#FFFFFF","#202B30",baseColor);
        add("Layer",    "#E8EEF0","#2B383E",baseColor);
        add("Edge",     "#B9C9CD","#516168",text);
        add("Divider",  "#DCE5E7","#354349",text);
        add("Ink",      "#152D36","#F1F7F7",text);
        add("Secondary","#435E67","#C2D3D8",text);
        add("Quiet",    "#526C76","#AEC2C9",text);
        add("Hover",    "#0F003C40","#16EBFFFE",Brushes.Transparent);
        add("Pressed",  "#1A003C40","#24EBFFFE",Brushes.Transparent);
        add("Accent",   "#006D70","#68E0D0",highlight);
        add("OnAccent", "#FFFFFF","#042B2C",selected);
        add("AccentInk","#005F64","#88E9DC",text);
        add("Tint",     "#DBF3EE","#173F41",baseColor);
        add("SoftLine", "#A8D9D1","#35706D",text);
        add("Wave",     "#00938D","#36CABD",text);
        add("Aqua",     "#44C9B9","#5CE6CC",text);
        add("Ocean",    "#11628C","#5FBBDE",text);
        add("Positive", "#0D855F","#5AD5A7",text);
        add("Amber",    "#AA6000","#FFCC75",text);
        add("Danger",   "#C3313C","#FF8790",highlight);
        add("OnDanger", "#FFFFFF","#3E080D",selected);
        add("DangerInk","#A42630","#FFB0AF",text);
        add("Rose",     "#FCE7E8","#4C282D",baseColor);
        using(var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream("Fluent.xaml"))
            app.Resources.MergedDictionaries.Add((ResourceDictionary)XamlReader.Load(stream));
    }

    public static BitmapImage Brand(int size){
        var mark=new BitmapImage();
        using(var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream("cuetern.png")){
            mark.BeginInit();mark.CacheOption=BitmapCacheOption.OnLoad;mark.DecodePixelWidth=size;
            mark.StreamSource=stream;mark.EndInit();mark.Freeze();
        }
        return mark;
    }
}
