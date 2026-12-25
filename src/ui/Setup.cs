using System;
using System.IO;
using System.IO.Compression;
using System.Diagnostics;
using System.Collections.Generic;
using System.Net;
using System.Net.Http;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Markup;
using System.Windows.Media.Animation;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using Dictionary=System.Collections.Generic.Dictionary<string,object>;

sealed class Setup {
    static readonly string Version=Assembly.GetExecutingAssembly().GetName().Version.ToString(3);
    static readonly string Profile=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"CueTern");
    static Stream Resource(string name){return Assembly.GetExecutingAssembly().GetManifestResourceStream(name);}
    static string TextResource(string name){using(var s=new StreamReader(Resource(name),Encoding.UTF8))return s.ReadToEnd();}
    static readonly JavaScriptSerializer Json=new JavaScriptSerializer();
    static readonly Dictionary Python=(Dictionary)Json.Deserialize<Dictionary>(TextResource("assets.lock.json"))["python"];
    static string Sha256(string path){
        using(var f=File.OpenRead(path))
        using(var hash=SHA256.Create())return BitConverter.ToString(hash.ComputeHash(f)).Replace("-","").ToLowerInvariant();
    }

    readonly Window w;
    readonly bool test;
    bool busy;
    string root,ready,problem;
    T Element<T>(string name) where T:FrameworkElement {return (T)w.FindName(name);}
    Setup(bool verification) {
        test=verification;
        if(test)return;
        using(var s=Resource("Setup.xaml"))w=(Window)XamlReader.Load(s);
        Element<TextBlock>("Version").Text=Version+"  ·  Windows x64";
        var image=GlassTheme.Brand(168);
        Element<Image>("Mark").Source=image;w.Icon=image;
        SelectFolder(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"Programs","CueTern"));
        Element<Button>("Browse").Click+=delegate{
            using(var pick=new System.Windows.Forms.FolderBrowserDialog()){
                pick.Description="选择存放 CueTern 的上级文件夹";
                if(pick.ShowDialog()==System.Windows.Forms.DialogResult.OK)
                    SelectFolder(Path.Combine(pick.SelectedPath,"CueTern"));
            }
        };
        Element<Button>("Continue").Click+=async delegate{
            if(busy)return;
            if(ready!=null){
                Process.Start(new ProcessStartInfo(Path.Combine(ready,"CueTern.exe")){WorkingDirectory=ready,UseShellExecute=false});
                w.Close();return;
            }
            busy=true;
            Element<Button>("Continue").Content="正在安装";
            Element<Button>("Browse").IsEnabled=Element<Button>("Continue").IsEnabled=false;
            try{
                var home=root;
                await Task.Run(delegate{ready=Install(home);});
                Report(100,"安装完成，已在桌面放好 CueTern。");
            }catch(Exception ex){
                Report(-1,Message(ex));
                Element<Button>("Browse").IsEnabled=true;
            }
            busy=false;Element<Button>("Continue").IsEnabled=true;
            Element<Button>("Continue").Content=ready==null?"重试":"启动声燕";
        };
        w.Closing+=delegate(object sender,System.ComponentModel.CancelEventArgs e){
            if(busy){e.Cancel=true;Report(-1,"正在写入文件，完成当前安装后即可关闭。");}
        };
    }

    void SelectFolder(string path){
        root=path;
        Element<TextBlock>("Folder").Text=path;
        Element<TextBlock>("Folder").ToolTip=path;
    }
    static string Message(Exception ex){
        if(ex is UnauthorizedAccessException)return "没有写入权限，请更换为当前用户的文件夹。";
        if(ex is HttpRequestException || ex is TaskCanceledException)return "无法下载 Python，请检查与 GitHub 的连接后重试。";
        if(ex is InvalidDataException || ex is InvalidOperationException)return ex.Message;
        return "安装未完成。请检查空间和目录权限。("+ex.GetType().Name+")";
    }
    void Report(int number,string text){
        if(number<0)problem=text;
        if(test)return;
        w.Dispatcher.Invoke(new Action(delegate{
            if(number>=0){
                var bar=Element<ProgressBar>("Bar");
                double from=bar.Value;
                bar.Value=number;
                if(GlassTheme.Animations && number>from)bar.BeginAnimation(ProgressBar.ValueProperty,
                    new DoubleAnimation(from,number,TimeSpan.FromMilliseconds(210)){
                        EasingFunction=new CubicEase{EasingMode=EasingMode.EaseOut},FillBehavior=FillBehavior.Stop
                    });
            }
            var label=Element<TextBlock>("Status");
            label.Foreground=(Brush)w.FindResource(number<0?"DangerInk":"Secondary");
            label.Text=text;label.ToolTip=text;
        }));
    }

    static void Extract(string root){
        string home=Path.GetFullPath(root).TrimEnd('\\')+"\\";
        using(var stream=Resource("payload.zip"))
        using(var zip=new ZipArchive(stream,ZipArchiveMode.Read)){
            foreach(var entry in zip.Entries){
                string path=Path.GetFullPath(Path.Combine(home,entry.FullName));
                if(!path.StartsWith(home,StringComparison.OrdinalIgnoreCase) || entry.FullName.IndexOf(':')>=0)
                    throw new InvalidDataException("安装包内的路径无效。");
                Directory.CreateDirectory(Path.GetDirectoryName(path));
                entry.ExtractToFile(path);
            }
        }
        var files=Json.Deserialize<Dictionary<string,string>>(File.ReadAllText(Path.Combine(root,"manifest.json")));
        foreach(var pair in files){
            string path=Path.GetFullPath(Path.Combine(home,pair.Key));
            if(!path.StartsWith(home,StringComparison.OrdinalIgnoreCase) || Sha256(path)!=pair.Value)
                throw new InvalidDataException("安装包文件校验失败，请重新下载。");
        }
    }

    void FetchPython(string path){
        string expected=(string)Python["sha256"];
        long length=Convert.ToInt64(Python["size"]);
        if(File.Exists(path) && Sha256(path)==expected)return;
        string url=(string)Python["url"];
        string temporary=path+".part";
        ServicePointManager.SecurityProtocol=SecurityProtocolType.Tls12;
        using(var client=new HttpClient()){
            client.Timeout=TimeSpan.FromSeconds(125);
            using(var result=client.GetAsync(url,HttpCompletionOption.ResponseHeadersRead).GetAwaiter().GetResult()){
                result.EnsureSuccessStatusCode();
                if(result.RequestMessage.RequestUri.Scheme!="https")throw new InvalidDataException("下载连接无效。");
                using(var s=result.Content.ReadAsStreamAsync().GetAwaiter().GetResult())
                using(var f=File.Create(temporary)){
                    if(s.CanTimeout)s.ReadTimeout=65000;
                    var data=new byte[128*1024];
                    int read,last=0;
                    while((read=s.Read(data,0,data.Length))>0){
                        f.Write(data,0,read);
                        if(f.Length>length)throw new InvalidDataException("Python 文件大小异常。");
                        int step=(int)(f.Length*10/length);
                        if(step>last){last=step;Report(2+step,"正在下载独立的 Python 运行环境");}
                    }
                    if(f.Length!=length)throw new InvalidDataException("下载不完整，请重试。");
                }
            }
        }
        if(Sha256(temporary)!=expected)throw new InvalidDataException("Python 文件校验失败，已停止安装。");
        if(File.Exists(path))File.Replace(temporary,path,null);else File.Move(temporary,path);
    }

    void Execute(string file,string args,string cwd,bool bootstrap){
        var info=new ProcessStartInfo(file,args){
            WorkingDirectory=cwd,UseShellExecute=false,CreateNoWindow=true,
            RedirectStandardOutput=true,RedirectStandardError=true,RedirectStandardInput=true,
            StandardOutputEncoding=new UTF8Encoding(false),StandardErrorEncoding=new UTF8Encoding(false)};
        using(var p=new Process{StartInfo=info}){
            p.OutputDataReceived+=delegate(object sender,DataReceivedEventArgs e){
                if(e.Data==null || !bootstrap)return;
                string[] parts=e.Data.Split(new[]{'|'},2);int number;
                if(parts.Length==2 && int.TryParse(parts[0],out number))Report(number,parts[1]);
            };
            p.ErrorDataReceived+=delegate{};
            p.Start();p.StandardInput.Close();p.BeginOutputReadLine();p.BeginErrorReadLine();
            if(!p.WaitForExit(bootstrap?1500000:150000)){
                try{p.Kill();}catch{}
                throw new InvalidOperationException("安装超时，请检查网络后重试。");
            }
            p.WaitForExit();
            if(p.ExitCode!=0)
                throw new InvalidOperationException(problem??(bootstrap?"组件安装失败，请检查磁盘可用空间。":"解包失败，请检查系统 tar.exe。"));
        }
    }

    static void WritePointer(string target,string text){
        string tmp=target+"."+Guid.NewGuid().ToString("N")+".tmp";
        File.WriteAllText(tmp,text,new UTF8Encoding(false));
        if(File.Exists(target))File.Replace(tmp,target,null);else File.Move(tmp,target);
    }
    static void Register(string path){
        Directory.CreateDirectory(Profile);
        string desktop=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),"CueTern.exe");
        string local=Path.Combine(path,"CueTern.exe");
        string pointer=Path.Combine(Profile,"location.txt");
        if(File.Exists(desktop)){
            string prior=File.Exists(pointer)?File.ReadAllText(pointer,Encoding.UTF8).Trim():"";
            string previous=Path.Combine(prior,"CueTern.exe");
            if(Sha256(desktop)!=Sha256(local) &&
                (String.IsNullOrEmpty(prior) || !File.Exists(previous) || Sha256(previous)!=Sha256(desktop)))
                throw new InvalidOperationException("桌面已有其他同名文件，请先另存或改名。");
        }
        if(!File.Exists(desktop) || Sha256(local)!=Sha256(desktop)){
            string temp=desktop+"."+Guid.NewGuid().ToString("N")+".tmp";
            File.Copy(local,temp);
            try{
                if(File.Exists(desktop))File.Replace(temp,desktop,null);else File.Move(temp,desktop);
            }catch(IOException){throw new InvalidOperationException("请退出正在运行的 CueTern 后重试。");}
            finally{if(File.Exists(temp))File.Delete(temp);}
        }
        WritePointer(pointer,path);
    }

    static void ClearDownloads(string cache,string app){
        // Only the cache entries explicitly named by this version of the lockfiles.
        var names=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        names.Add("python.tar.gz");
        var wheels=Json.Deserialize<Dictionary[]>(File.ReadAllText(Path.Combine(app,"scripts","wheels.lock.json")));
        foreach(var wheel in wheels){
            names.Add((string)wheel["filename"]);
            names.Add("install-"+wheel["group"]+".txt");
        }
        var assets=Json.Deserialize<Dictionary>(TextResource("assets.lock.json"));
        names.Add((string)((Dictionary)assets["xasr"])["name"]);
        foreach(Dictionary entry in (System.Collections.IEnumerable)assets["files"])names.Add((string)entry["name"]);
        foreach(string file in names){
            if(Path.GetFileName(file)!=file)continue;
            try{File.Delete(Path.Combine(cache,file));}catch{}
        }
        try{Directory.Delete(cache,false);}catch{}
    }

    string Install(string home,bool register=false){
        problem=null;
        string full=Path.GetFullPath(home).TrimEnd('\\');
        if(full.Length<4 || full[1]!=':' || full[2]!='\\' || full.Length>105)
            throw new InvalidOperationException("请使用较短的本地文件夹路径。");
        if(new DriveInfo(Path.GetPathRoot(full)).AvailableFreeSpace<2000000000L)
            throw new InvalidOperationException("安装需要至少 2 GB 可用空间。");
        Directory.CreateDirectory(full);
        string cache=Path.Combine(full,".cuetern-cache");
        Directory.CreateDirectory(cache);
        if((File.GetAttributes(cache)&FileAttributes.ReparsePoint)!=0)
            throw new InvalidOperationException("请使用本地安装目录。");
        string archive=Path.Combine(cache,"python.tar.gz");
        Report(1,"准备安装文件");
        FetchPython(archive);
        string stage=Path.Combine(full,"app-"+Version+"-"+Guid.NewGuid().ToString("N").Substring(0,8));
        if(Directory.Exists(stage))throw new IOException();
        Directory.CreateDirectory(stage);
        Report(13,"正在解包本机运行环境");
        Extract(stage);
        Execute(Path.Combine(Environment.SystemDirectory,"tar.exe"),"-xzf \""+archive+"\"",stage,false);
        Execute(Path.Combine(stage,"python","python.exe"),
                "-I -B -X utf8 -u scripts\\bootstrap.py --cache \""+cache+"\"",stage,true);
        if(!test || register){
            Register(stage);
            ClearDownloads(cache,stage);
        }
        return stage;
    }

    [STAThread] static int Main(string[] args){
        if(args.Length==2 && (args[0]=="--verify-install" || args[0]=="--install")){
            // Only --install registers an app and creates the desktop entry.
            bool register=args[0]=="--install";
            try{
                var setup=new Setup(true);
                string app=setup.Install(args[1],register);
                if(!register)WritePointer(Path.Combine(args[1],"verified.txt"),Path.GetFileName(app));
                return 0;
            }catch(Exception ex){
                try{if(!register && Directory.Exists(args[1]))WritePointer(Path.Combine(args[1],"setup-error.txt"),Message(ex));}catch{}
                return 1;
            }
        }
        bool preview=args.Length==2 && (args[0]=="--preview" || args[0]=="--preview-dark");
        if(args.Length!=0 && !preview)return 2;
        try{
            var app=new Application();
            GlassTheme.Load(preview?(bool?)(args[0]=="--preview-dark"):null);
            var setup=new Setup(false);
            if(preview){
                setup.w.ShowActivated=false;setup.w.ShowInTaskbar=false;
                setup.SelectFolder(@"%LOCALAPPDATA%\Programs\CueTern");
                setup.w.WindowStartupLocation=WindowStartupLocation.Manual;
                setup.w.Top=setup.w.Left=-20000;
                setup.w.ContentRendered+=delegate{
                    var element=(FrameworkElement)setup.w.Content;
                    var image=new RenderTargetBitmap((int)Math.Ceiling(element.ActualWidth),(int)Math.Ceiling(element.ActualHeight),96,96,PixelFormats.Pbgra32);
                    image.Render(element);
                    var encoder=new PngBitmapEncoder();encoder.Frames.Add(BitmapFrame.Create(image));
                    using(var f=new FileStream(args[1],FileMode.CreateNew))encoder.Save(f);
                    setup.w.Close();
                };
            }
            app.Run(setup.w);return 0;
        }catch(Exception ex){
            if(args.Length==0)MessageBox.Show(Message(ex),"CueTern");
            return 2;
        }
    }
}
