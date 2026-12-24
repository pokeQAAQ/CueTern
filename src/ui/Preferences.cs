using System;
using System.IO;
using System.Text;
using System.Reflection;
using System.Security.Cryptography;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media.Imaging;

sealed partial class PanelApp {
    static readonly string UserData=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"CueTern");
    static readonly string KeyFile=Path.Combine(UserData,"key.dpapi");
    static readonly string Onboarded=Path.Combine(UserData,"welcome-seen");
    static readonly string InstallDirectory=LocateInstall();
    static bool Installed(string path){
        return File.Exists(Path.Combine(path,"panel","worker.py")) &&
            File.Exists(Path.Combine(path,"panel","Locate.exe")) &&
            File.Exists(Path.Combine(path,"python","python.exe")) &&
            File.Exists(Path.Combine(path,"scripts","assets.lock.json"));
    }
    static string LocateInstall(){
        string home=AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
        string desktop=Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
        if(!String.Equals(home,desktop,StringComparison.OrdinalIgnoreCase) && Installed(home))return home;
        string link=Path.Combine(UserData,"location.txt");
        if(File.Exists(link)){
            string p=File.ReadAllText(link,Encoding.UTF8).Trim();
            if(p.Length>3 && p[1]==':' && p[2]=='\\' && Installed(p))
                return Path.GetFullPath(p).TrimEnd('\\');
        }
        return null;
    }

    bool hasKey,firstVisit,removePending,reconnecting,keyEditing;
    string lastVoiceHint="";
    static string Tail(string s,int length){
        if(s.Length<=length)return s;
        int start=s.Length-length;
        if(Char.IsLowSurrogate(s[start]))start++;
        return "…"+s.Substring(start);
    }
    void ConnectSettings(){
        var mark=new BitmapImage();
        using(var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream("cuetern.png")){
            mark.BeginInit();mark.CacheOption=BitmapCacheOption.OnLoad;mark.DecodePixelWidth=112;
            mark.StreamSource=stream;mark.EndInit();mark.Freeze();
        }
        Get<Image>("MiniMark").Source=Get<Image>("SettingsMark").Source=Get<Image>("HeroMark").Source=mark;
        w.Icon=mark;
        On("KeyEdit",delegate{
            keyEditing=!keyEditing;removePending=false;Get<PasswordBox>("KeyEntry").Clear();
            KeyStatus();if(keyEditing)Get<PasswordBox>("KeyEntry").Focus();
        });
        On("KeySkip",DismissKey);On("KeySave",SaveKey);On("KeyRemove",ForgetKey);
        Get<PasswordBox>("KeyEntry").PreviewKeyDown+=delegate(object o,KeyEventArgs e){
            if(e.Key==Key.Return){e.Handled=true;SaveKey();}
        };
    }
    void KeyStatus(string message=null){
        bool enabled=ready && !active && !stopping && !inCall && !test;
        Get<PasswordBox>("KeyEntry").IsEnabled=enabled;
        Btn("KeySave").IsEnabled=Btn("KeyRemove").IsEnabled=enabled;
        Btn("KeySkip").Content=hasKey?"返回助手":"先用本机功能";
        Show("KeyEdit",!firstVisit);
        Show("FirstSteps",firstVisit);
        Show("MoreSettings",!firstVisit);
        Btn("KeyEdit").Content=keyEditing?"收起":"管理";
        Show("KeyDetails",firstVisit || keyEditing);
        Btn("KeyRemove").Content=removePending?"再点一次，移除密钥":"移除本机密钥";
        Show("KeyRemove",hasKey);
        Label("SettingsTitle").Text=firstVisit?"欢迎使用":"设置";
        Label("KeyState").Text=hasKey?"DeepSeek 密钥已保存":"当前仅用本机功能";
        Label("KeyHint").Text=message??(inCall?"请先挂断再修改密钥。":hasKey?"密钥已加密。填写新密钥可替换。":"密钥仅在本机加密保存。可稍后在设置中填写。");
    }
    void DismissKey(){
        Get<PasswordBox>("KeyEntry").Clear();
        removePending=false;
        if(!test && firstVisit){
            try{Directory.CreateDirectory(UserData);File.WriteAllText(Onboarded,"1");}
            catch(IOException){}catch(UnauthorizedAccessException){}
        }
        firstVisit=keyEditing=false;settings=false;Update();
    }
    void SaveKey(){
        if(!Btn("KeySave").IsEnabled || test)return;
        var field=Get<PasswordBox>("KeyEntry");
        string value=field.Password.Trim();
        if(!System.Text.RegularExpressions.Regex.IsMatch(value,@"^sk-[A-Za-z0-9_-]{16,240}$")){
            KeyStatus("请粘贴完整的 DeepSeek 密钥，以 sk- 开头。");
            return;
        }
        byte[] plain=Encoding.UTF8.GetBytes(value);
        string temp=KeyFile+"."+Guid.NewGuid().ToString("N")+".tmp";
        try{
            Directory.CreateDirectory(UserData);
            var encrypted=ProtectedData.Protect(plain,null,DataProtectionScope.CurrentUser);
            File.WriteAllBytes(temp,encrypted);
            if(File.Exists(KeyFile))File.Replace(temp,KeyFile,null);else File.Move(temp,KeyFile);
            hasKey=true;DismissKey();Progress("已加密保存，下次任务生效");
        }catch(Exception){KeyStatus("保存失败，请检查本机用户目录的写入权限。");}
        finally{Array.Clear(plain,0,plain.Length);field.Clear();try{File.Delete(temp);}catch{}}
    }
    void ForgetKey(){
        if(test || !hasKey || !Btn("KeyRemove").IsEnabled)return;
        if(!removePending){removePending=true;KeyStatus("移除后继续使用本机功能。不会注销你的云端账户。");return;}
        try{
            File.Delete(KeyFile);hasKey=false;removePending=false;
            Get<PasswordBox>("KeyEntry").Clear();KeyStatus("本机密钥已移除。");
        }catch(Exception){KeyStatus("没有移除成功，请检查用户目录权限。");}
    }
}
