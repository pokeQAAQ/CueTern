using System;
using System.Numerics;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Interop;
using Windows.UI.Composition;
using Windows.UI.Composition.Desktop;
using Microsoft.Win32;

// HostBackdrop is behind a layered WPF window on its own input-transparent
// visual. DWM owns the pixels. No screen reads, bitmap copies or polling.
sealed class Backdrop : IDisposable {
    [StructLayout(LayoutKind.Sequential)] struct QueueOptions { public int Size,Thread,Apartment; }
    [StructLayout(LayoutKind.Sequential)] struct Bounds { public int Left,Top,Right,Bottom; }
    [DllImport("CoreMessaging.dll")] static extern int CreateDispatcherQueueController(QueueOptions options,out IntPtr controller);
    [DllImport("dwmapi.dll")] static extern int DwmSetWindowAttribute(IntPtr hwnd,int key,ref int value,int size);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern IntPtr CreateWindowEx(int ex,string cls,string name,uint style,int x,int y,int width,int height,IntPtr parent,IntPtr menu,IntPtr inst,IntPtr data);
    [DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr hwnd,IntPtr behind,int x,int y,int width,int height,int flags);
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr hwnd,out Bounds rect);
    [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr hwnd,int cmd);
    [DllImport("user32.dll")] static extern bool DestroyWindow(IntPtr hwnd);
    [ComImport,InterfaceType(ComInterfaceType.InterfaceIsIUnknown),Guid("29E691FA-4567-4DCA-B319-D0F207EB6807")]
    interface DesktopInterop {
        void CreateDesktopWindowTarget(IntPtr hwnd,[MarshalAs(UnmanagedType.Bool)] bool onTop,out IntPtr target);
    }

    readonly IntPtr owner;
    readonly FrameworkElement fallback;
    IntPtr layer,controller;
    Compositor compositor;
    DesktopWindowTarget target;
    SpriteVisual plane;
    CompositionRoundedRectangleGeometry shape;
    bool busy;
    public Backdrop(IntPtr owner,FrameworkElement fallback) {
        this.owner=owner;
        this.fallback=fallback;
        Configure();
    }
    public void Configure() {
        try {
            const string key=@"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize";
            bool enabled=!SystemParameters.HighContrast && !SystemParameters.IsRemoteSession &&
                Convert.ToInt32(Registry.GetValue(key,"EnableTransparency",1))==1;
            if(!enabled)ReleasePlane();
            else if(layer==IntPtr.Zero)CreatePlane();
        } catch { ReleasePlane(); }
    }
    void CreatePlane() {
        // NOACTIVATE | NOREDIRECTIONBITMAP | TOOLWINDOW | TOPMOST | TRANSPARENT
        // POPUP | DISABLED. The foreground window remains the sole input surface.
        layer=CreateWindowEx(0x082000A8,"STATIC","",0x88000000,0,0,1,1,
            IntPtr.Zero,IntPtr.Zero,IntPtr.Zero,IntPtr.Zero);
        if(layer==IntPtr.Zero)return;
        int on=1;
        Marshal.ThrowExceptionForHR(DwmSetWindowAttribute(layer,17,ref on,4));
        if(compositor==null) {
            if(controller==IntPtr.Zero && Windows.System.DispatcherQueue.GetForCurrentThread()==null) {
                var options=new QueueOptions{Size=Marshal.SizeOf(typeof(QueueOptions)),Thread=2,Apartment=2};
                Marshal.ThrowExceptionForHR(CreateDispatcherQueueController(options,out controller));
            }
            compositor=new Compositor();
        }
        IntPtr result;
        ((DesktopInterop)(object)compositor).CreateDesktopWindowTarget(layer,true,out result);
        try { target=(DesktopWindowTarget)Marshal.GetObjectForIUnknown(result); }
        finally { Marshal.Release(result); }
        plane=compositor.CreateSpriteVisual();
        shape=compositor.CreateRoundedRectangleGeometry();
        plane.Clip=compositor.CreateGeometricClip(shape);
        plane.Brush=compositor.CreateHostBackdropBrush();
        target.Root=plane;
    }
    // WPF updates each size or position property with a synchronous HWND
    // resize. For a visible layered window, batch the four changes instead.
    public static bool MovePanel(IntPtr hwnd,Rect bounds) {
        if(hwnd==IntPtr.Zero)return false;
        var source=HwndSource.FromHwnd(hwnd);
        if(source==null || source.CompositionTarget==null)return false;
        var matrix=source.CompositionTarget.TransformToDevice;
        var xy=matrix.Transform(bounds.TopLeft);
        var size=matrix.Transform(new System.Windows.Vector(bounds.Width,bounds.Height));
        return SetWindowPos(hwnd,IntPtr.Zero,(int)Math.Round(xy.X),(int)Math.Round(xy.Y),
            (int)Math.Round(size.X),(int)Math.Round(size.Y),0x0214);
    }
    public void Place(Rect rect,double radius,bool visible) {
        if(busy || layer==IntPtr.Zero || plane==null)return;
        busy=true;
        try {
            Bounds b;
            if(!visible || rect.IsEmpty || !GetWindowRect(owner,out b)) {
                ShowWindow(layer,0);
                return;
            }
            var source=HwndSource.FromHwnd(owner);
            if(source==null || source.CompositionTarget==null)return;
            double scale=source.CompositionTarget.TransformToDevice.M11;
            int x=(int)Math.Round(rect.Left*scale), y=(int)Math.Round(rect.Top*scale);
            int width=(int)Math.Round(rect.Right*scale)-x,height=(int)Math.Round(rect.Bottom*scale)-y;
            if(width<=0 || height<=0)return;
            shape.Size=plane.Size=new Vector2(width,height);
            shape.CornerRadius=new Vector2((float)Math.Min(radius*scale,Math.Min(width,height)*.5));
            if(!SetWindowPos(layer,owner,b.Left+x,b.Top+y,width,height,0x0050))ReleasePlane();
            else fallback.Visibility=Visibility.Hidden;
        } catch { ReleasePlane(); }
        finally { busy=false; }
    }
    void ReleasePlane() {
        fallback.Visibility=Visibility.Visible;
        var hwnd=layer;
        layer=IntPtr.Zero;
        if(hwnd!=IntPtr.Zero)DestroyWindow(hwnd);
        try { if(target!=null){target.Root=null;target.Dispose();} } catch {}
        plane=null;shape=null;target=null;
    }
    public void Dispose() {
        ReleasePlane();
        try { if(compositor!=null)compositor.Dispose(); } catch {}
        if(controller!=IntPtr.Zero)Marshal.Release(controller);
        compositor=null;controller=IntPtr.Zero;
    }
}
