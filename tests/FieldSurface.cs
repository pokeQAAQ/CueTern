// Optional integration test of the built application helper. The only window
// identifier accepted here is that of this fixture. No injected keyboard,
// mouse, clipboard, network, screen capture, or external UI actions.
using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Interop;
using Row = System.Collections.Generic.Dictionary<string,object>;

class FieldSurface : Window {
    const string Person="春日小组", Body="晚安";
    readonly TextBox search=new TextBox();
    readonly TextBox composer=new TextBox();
    readonly ListBox history=new ListBox();
    readonly Button send=new Button { Content="发送",IsEnabled=false };
    readonly Canvas area=new Canvas();
    readonly JavaScriptSerializer json=new JavaScriptSerializer();
    int checks;
    long handle;
    Process helper;
    bool started;
    int result=1;
    [System.Runtime.InteropServices.DllImport("user32.dll")]
    static extern IntPtr GetForegroundWindow();

    T Place<T>(T el,int x,int y,int width,int height,string name="",string id="") where T:FrameworkElement {
        Canvas.SetLeft(el,x);
        Canvas.SetTop(el,y);
        el.Width=width;
        el.Height=height;
        if(name.Length>0) AutomationProperties.SetName(el,name);
        if(id.Length>0) AutomationProperties.SetAutomationId(el,id);
        area.Children.Add(el);
        return el;
    }

    FieldSurface() {
        Title="CueTern · 本机定位自检（虚构数据）";
        Width=730;
        Height=508;
        FontSize=16;
        WindowStartupLocation=WindowStartupLocation.CenterScreen;
        Content=area;
        Place(search,18,18,190,35,"搜索","sidebar.Search_Edit");
        var results=Place(new ListBox(),18,71,190,220);
        results.Items.Add(new ListBoxItem { Content=Person });
        Place(new TextBlock { Text=Person },245,18,180,35);
        Place(history,245,60,440,110);
        Place(composer,245,187,440,186,"","msgEdit");
        Place(send,583,393,102,40,"发送","sendButton");
        Place(new PasswordBox(),18,335,190,36,"受保护","private");
        FocusManager.SetFocusedElement(this,search);
        ContentRendered+=Check;
    }

    void Require(bool value,string hint) {
        if(!value) throw new InvalidOperationException(hint);
        checks++;
    }

    Row[] Read(string op,params object[] pairs) {
        var r=new Row { {"op",op},{"hwnd",handle} };
        for(int i=0;i<pairs.Length;i+=2)r.Add((string)pairs[i],pairs[i+1]);
        var bytes=Encoding.UTF8.GetBytes(json.Serialize(r)+"\n");
        helper.StandardInput.BaseStream.Write(bytes,0,bytes.Length);
        helper.StandardInput.BaseStream.Flush();
        var reply=helper.StandardOutput.ReadLineAsync();
        if(!reply.Wait(4000) || reply.Result==null)throw new TimeoutException(op);
        if(op=="sameField"){
            Require(reply.Result=="[true]","focus readback");
            return new Row[0];
        }
        return json.Deserialize<Row[]>(reply.Result);
    }

    Row[] Evidence() {
        return Read("find","edit",false,"proof",true,"body",Body,"names",new[]{Person,Body});
    }

    void Verify() {
        var fields=Read("find","edit",true,"fields",true);
        Require(fields.Length==2 && fields.All(x=>(string)x["role"]=="Edit" &&
                (string)x["runtime"]!="" && !(bool)x["secure"] && !(bool)x["toolbar"]),"ordinary edits");
        var bar=fields.Single(x=>(string)x["name"]=="搜索");
        Require((string)bar["aid"]=="sidebar.Search_Edit","qualified ID");
        Require(fields.Any(x=>(string)x["aid"]=="msgEdit" && Convert.ToDouble(x["h"])>180),"tall editor");
        var title=Evidence();
        Require(title.Count(x=>(bool)x["proof"] && (string)x["name"]==Person)==1,"unique heading");
        Require(!title.Any(x=>(string)x["name"]==Body),"absent before action");
        Require(Read("find","edit",false,"names",new[]{Person}).Any(x=>(string)x["role"]=="ListItem"),
                "accessible result");
        var ticket=Read("fieldFocus").Single();
        Require(Equals(ticket["runtime"],bar["runtime"]) && Equals(ticket["pid"],bar["pid"]),"focus");
        Read("sameField","runtime",ticket["runtime"],"pid",ticket["pid"],"token",ticket["token"],"expected","");
        // Renderer changes only its own sample values. The button has no handler.
        Dispatcher.Invoke(new Action(delegate {
            if(!IsActive)throw new InvalidOperationException("lost foreground");
            search.Text=Person;
            history.Items.Add(new ListBoxItem { Content=Body });
            send.IsEnabled=true;
            area.UpdateLayout();
        }));
        Read("sameField","runtime",ticket["runtime"],"pid",ticket["pid"],"token",ticket["token"],"expected",Person);
        var after=Evidence();
        Require(after.Any(x=>(string)x["name"]==Body && (bool)x["history"] && !(bool)x["proof"]),"history");
        Require(Read("find","edit",false,"names",new[]{"发送"}).Any(x=>(string)x["role"]=="Button" &&
            (string)x["aid"]=="sendButton" && (bool)x["enabled"]),"button");
    }

    async void Check(object sender,EventArgs args) {
        if(started)return;
        started=true;
        try {
            handle=new WindowInteropHelper(this).Handle.ToInt64();
            // A detached build console may not have activation rights. Wait
            // for the fixture to be foreground, never seize focus.
            var timeout=Stopwatch.StartNew();
            while(GetForegroundWindow().ToInt64()!=handle && timeout.ElapsedMilliseconds<45000)
                await Task.Delay(65);
            if(!IsActive || GetForegroundWindow().ToInt64()!=handle)
                throw new InvalidOperationException("fixture not active");
            await Task.Delay(180);
            var path=Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"bin","Locate.exe");
            using(helper=Process.Start(new ProcessStartInfo(path) {
                UseShellExecute=false,RedirectStandardInput=true,RedirectStandardOutput=true,
                StandardOutputEncoding=Encoding.UTF8,CreateNoWindow=true
            })){
                try { await Task.Run((Action)Verify); }
                finally { helper.StandardInput.Close(); }
            }
            Console.WriteLine("FieldSurface OK ({0} checks)",checks);
            result=0;
        }catch(Exception e){
            Console.Error.WriteLine("Check {0}: {1}",checks+1,e.Message);
        }finally{Close();}
    }
    [STAThread] static int Main() {
        var app=new Application();
        var panel=new FieldSurface();
        app.Run(panel);
        return panel.result;
    }
}
