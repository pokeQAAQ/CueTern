using System;
using System.IO;
using System.Text;
using System.Reflection;
using System.Threading;
using System.Diagnostics;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using Dict = System.Collections.Generic.Dictionary<string,object>;

sealed partial class PanelApp {
    static string Root { get {return InstallDirectory;} }
    const int Hotkey = 15628;
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h,out uint process);
    readonly int owner=Process.GetCurrentProcess().Id;
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] static extern bool ShowWindowAsync(IntPtr h,int cmd);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] static extern bool RegisterHotKey(IntPtr h,int id,uint mods,uint key);
    [DllImport("user32.dll")] static extern bool UnregisterHotKey(IntPtr h,int id);
    [DllImport("user32.dll")] static extern bool PostMessage(IntPtr h,int msg,IntPtr a,IntPtr b);
    readonly Window w;
    readonly TextBox input;
    readonly StackPanel messages;
    readonly JavaScriptSerializer json = new JavaScriptSerializer();
    readonly Stopwatch elapsed = new Stopwatch();
    readonly bool test;
    readonly DispatcherTimer timer = new DispatcherTimer();
    IntPtr handle, target;
    Process worker;
    bool ready, active, paused, live, fresh=true, mini, left, closing, hotkey, waiting, stopping;
    int id, phase, unknown, calls, zooms, thoughts, searches, fetches;
    long tokens, inTok, outTok, reasoning;
    bool replay, details, settings, stopRequested;
    bool assisting, watching;
    string taskCaption="", taskStage="", stepCount="";
    readonly Stopwatch stageAge=new Stopwatch();
    bool receipt;
    readonly List<string> activeChoices=new List<string>();
    StackPanel pendingQuestion;
    readonly Stopwatch resultAge=new Stopwatch();
    int voiceSeq=100000, checkId, callId, callTurn, ignoredTurn;
    bool inCall, connected, muted, speaking, reading, readInTest, audioTest, interruptedWork, resumeMuted;
    bool resumeAfterBrief;
    int echoJob=-1;
    bool unfinished;
    int partialCount;
    Dict deferred;
    readonly Stopwatch callClock=new Stopwatch();
    int narration;
    bool pinned,pointing;
    readonly Stopwatch pinTime=new Stopwatch();
    string tier="auto";
    readonly List<string> actions = new List<string>();
    string last="", error="";
    double top;
    T Get<T>(string name) where T : class {return (T)w.FindName(name);}
    Button Btn(string name){return Get<Button>(name);}
    TextBlock Label(string name){return Get<TextBlock>(name);}
    void Show(string name,bool yes){Get<FrameworkElement>(name).Visibility=yes?Visibility.Visible:Visibility.Collapsed;}
    void On(string name,Action fn){Btn(name).Click+=delegate{fn();};}
    void State(string text,string color){
        Label("State").Text=text;
        Get<System.Windows.Shapes.Ellipse>("Dot").Fill=Paint(color);
        MiniStatus();
    }
    void Progress(string text,bool step=false,bool prompt=false){
        choiceHint=prompt;
        string line=step?stepCount+text:text;
        bool changed=Label("Progress").Text!=line;
        Label("Progress").Text=line; Label("Progress").ToolTip=line;
        if(changed && line.Length>0 && active)Enter(Label(mini?"MiniTaskStep":"Progress"),0,4,190);
        RefreshInfo();
        if(active){
            if(taskStage!=text){taskStage=text;stageAge.Restart();}
            MiniStatus();
        }
    }
    bool Briefing(){return reading && resumeAfterBrief && paused && !stopRequested;}
    void ContinueAfterBrief(){
        // Send the voice turn too, so the worker can reject a newer interruption
        // that has already reached the microphone but not the UI.
        if(ready && !closing && inCall && connected && !muted && !speaking &&
           paused && !fresh && !active && !stopping && !waiting && !stopRequested &&
           !pointing && !pinned && !settings && input.Text.Length==0)Submit(true,"");
    }
    static string Duration(TimeSpan time){
        return time.TotalHours>=1?((int)time.TotalHours)+time.ToString(@"\:mm\:ss"):time.ToString(@"mm\:ss");
    }
    void ActivityClock(){
        Label("Clock").Text=Label("MiniTaskClock").Text=Duration(elapsed.Elapsed);
        string line=Briefing()?"播报后继续":String.IsNullOrWhiteSpace(taskStage)?"正在准备任务":taskStage;
        // A slow local lookup need not involve the model. Keep the actual
        // current action visible instead of guessing what it is waiting for.
        if(active && stageAge.Elapsed.TotalSeconds>=6 && !stopping)
            line+=" · "+(int)stageAge.Elapsed.TotalSeconds+" 秒";
        Label("MiniTaskStep").Text=stepCount+line;
    }
    void MiniStatus(){
        if(input==null)return;
        var field=Get<TextBox>("MiniInput");
        bool hasText=input.Text.Length>0;
        bool activity=(active || Briefing()) && !stopping && !speaking && !pointing && !hasText && !field.IsKeyboardFocused;
        bool entering=activity && Get<Grid>("MiniActivity").Visibility!=Visibility.Visible;
        Show("MiniActivity",activity);
        if(entering && mini)Enter(Get<Grid>("MiniActivity"),-6,0,215);
        Show("MiniLabel",!activity && !hasText && (!field.IsKeyboardFocused || pointing));
        bool callLine=inCall && connected && !activity && !hasText && !pointing && !field.IsKeyboardFocused;
        Show("MiniLevels",callLine && !muted);
        Show("MiniCallTime",callLine && !speaking && !reading && !waiting && !paused && lastVoiceHint.Length==0);
        if(activity){
            Label("MiniTaskTitle").Text=(live?"":"预演 · ")+(taskCaption.Length>0?taskCaption:"正在处理任务");
            ActivityClock();
        }
        bool idle=!inCall && !hasText && !pointing && !active && !waiting && !paused;
        Show("MiniMode",idle);
        Show("MiniMicLabel",idle);
        Btn("MiniMic").Width=idle?76:36;
        Show("MiniSend",hasText && !pointing);
        Btn("MiniSend").IsEnabled=ready && !stopping && input.Text.Trim().Length>0;
        Label("MiniMode").Text=live?"实操":"预演";
        if(pointing)return;
        string s="";
        if(!ready)s=Label("State").Text;
        else if(stopping)s=stopRequested?"停止中…":"暂停中…";
        else if(speaking)s=Tail(Label("Transcript").Text,10);
        else if(reading)s="可以直接插话";
        else if(inCall && !connected && !muted)s=reconnecting?"正在重连麦克风…":"正在连接…";
        else if(inCall && !muted && !active && lastVoiceHint.Length>0)s=lastVoiceHint;
        else if(waiting)s=assisting?"我在等这一步":inCall && !muted?"直接说出选择":"输入回答";
        else if(paused)s=inCall && !muted?"已暂停，直接说继续":"已暂停";
        else if(active)s=taskStage.Length>0?taskStage:"正在执行…";
        else if(inCall)s=muted?"已静音，可打字":"通话中";
        else s=fresh?"输入指令":"继续输入";
        Label("MiniLabel").Text=s;
        Label("MiniLabel").Foreground=Paint(inCall && !muted || active || waiting?"Ink":"Quiet");
        field.ToolTip=activity?taskCaption+"\n"+Label("MiniTaskStep").Text:
            inCall && !muted?"正在本机听写，随时打断。也可以打字。":(live?"实操":"预演")+" · 输入后按 Enter。需要看屏时，画面和任务会发给 DeepSeek。";
    }
    void HideReceipt(){
        resultAge.Reset();receipt=false;
        Show("MiniReceipt",false);
        Get<WrapPanel>("MiniChoices").Children.Clear();
        if(mini)Dock(true);
    }
    void Receipt(string text,bool hold,System.Collections.IEnumerable options=null){
        if(!mini || String.IsNullOrWhiteSpace(text))return;
        resultAge.Reset();receipt=true;
        Label("ReceiptHeading").Text=pendingQuestion==null?Label("State").Text:assisting?"一起操作":"等你回答";
        var note=Label("MiniNote");
        note.Text=text.Replace("\r","").Trim();note.ToolTip=text;
        if(!hold)resultAge.Restart();
        var list=Get<WrapPanel>("MiniChoices");list.Children.Clear();
        var currentQuestion=pendingQuestion;
        int request=id,n=0;
        if(options!=null)foreach(object item in options){
            string label=item.ToString();int pick=++n;
            var b=AnswerButton(pick,label,true);
            b.Click+=delegate{
                if(!waiting || id!=request || currentQuestion!=pendingQuestion)return;
                if(label=="我先手动操作"){Manual();return;}
                Submit(false,null,assisting && (label=="换个办法" || label=="我点好了，继续")?label:"我选第"+pick+"项");
            };
            list.Children.Add(b);
        }
        Show("MiniReceipt",true);Dock(true);Get<ScrollViewer>("ReceiptScroll").ScrollToTop();
        Enter(Get<StackPanel>("ReceiptBody"),0,6,185);
    }
    void Update(){
        CaptureCallChange();
        if(checkId!=0 && !settings)CancelCheck();
        bool hasText=input.Text.Trim().Length>0;
        bool busy=active || paused || waiting;
        bool canReplay=replay && !live && !hasText && !busy;
        Show("Empty",messages.Children.Count==0);
        Show("Suggestions",!inCall);Show("Signal",inCall);Show("FlightMark",!inCall);
        Show("CallExample",inCall && !muted);
        Show("Hint",input.Text.Length==0);
        Label("Hint").Text=inCall?(waiting?"也可以打字回答":busy?"输入新的要求":"也可以打字，按 Enter 发送"):
            assisting?"告诉我下一步，或说「你自己处理」":waiting?"输入回答，或点选上面的选项":fresh?"输入任务，按 Enter 发送":"补充要求，或直接说新任务";
        Label("Greeting").Text=inCall?(muted?"麦克风已静音":connected?"我在听":"正在接通…"):"想让我做什么？";
        Label("Intro").Text=inCall?(muted?"可以打字，解除静音后接着说":!connected?"正在连接本机麦克风":live?"说完就开始，随时插话就能改":"随时插话改要求，预演不会操作电脑"):live?"点通话直接说，随时插话改要求":"预演只看屏幕，不操作鼠标和键盘";
        ArrangeComposer();
        Show("CallCard",inCall);
        Show("Mic",!inCall);
        Show("MiniMic",!inCall && !pointing);
        Show("Shortcut",!inCall && !busy && !canReplay && !hasText && !shortPanel);
        Show("Stop",busy);
        Show("MiniStop",busy && !pointing);
        Show("MiniMute",inCall);
        Show("MiniEnd",inCall);
        Show("MiniArmed",inCall && !muted && connected);
        Show("Pause",(active || paused) && !stopping);
        Show("Replay",canReplay);
        Btn("Expand").ToolTip=pointing?"取消标记":"点击展开声燕，拖动可停靠左右两侧";
        Named(Btn("Expand"),pointing?"取消标记":"展开声燕");
        Btn("Pin").IsEnabled=ready && !stopping;
        Btn("Pin").Foreground=Paint(pinned || pointing?"AccentInk":"Secondary");
        Btn("Pin").Background=pinned || pointing?Paint("Tint"):Brushes.Transparent;
        Btn("Pin").ToolTip=pinned?"已标记，下条指令生效。再点取消。":pointing?"取消标记":"指位置 · 3 秒后标记鼠标所在位置，不会点击";
        Btn("Mic").IsEnabled=Btn("MiniMic").IsEnabled=ready && !stopping;
        Btn("MiniMic").ToolTip=live?"接通后直接说，电脑会自动执行":"接通后直接说，只预演";
        Btn("Mic").ToolTip=live?"开始通话。直接说，电脑会自动执行。语音在本机识别。":"开始通话。只预演，不操作电脑。";
        Btn("Restore").IsEnabled=!inCall && !active;
        Get<CheckBox>("LongMode").IsEnabled=!active && !stopping;
        Show("PlanBar",!fresh);
        Show("Details",details && !fresh);
        Show("Settings",settings);Show("SheetTitle",settings);Show("Identity",!settings);
        if(!settings){Get<PasswordBox>("KeyEntry").Clear();removePending=false;}
        else if(active || inCall || stopping)KeyStatus();
        RefreshLayers();
        Btn("MicCheck").IsEnabled=ready && !active && !stopping && !inCall;
        Btn("Pause").IsEnabled=!paused || !hasText;
        Btn("Pause").ToolTip=paused && hasText?"先发送修改或清空输入框":"";
        Show("Send",hasText);
        Btn("Send").IsEnabled=ready && hasText && !stopping && !pointing;
        Label("SendLabel").Text=inCall?"发送":waiting?"回答":active || paused?"调整":live?"执行":"预演";
        RefreshButtons(hasText);
        Label("Privacy").Text=inCall?(muted?"已静音 · 可打字":"本机识别 · 双按 Esc 挂断"):!hasKey?"仅本机 · 不上传画面":live?"实操 · 看屏 → DeepSeek":"预演 · 看屏 → DeepSeek";
        Btn("Stop").IsEnabled=!stopping; Btn("MiniStop").IsEnabled=!stopping;
        if(inCall)CallStatus();
        MiniStatus();
        if(mini && Math.Abs(w.Width-CompactWidth())>.75)Dock(true);
        PresentChanges(hasText);
    }
    void Add(string text,bool user=false,bool question=false,System.Collections.IEnumerable choices=null,bool spoken=false){
        if(String.IsNullOrWhiteSpace(text))return;
        // A streamed reply can become a question at the end of a turn.
        // Upgrade that reply in place without merging separate user turns.
        if(question && last==text && messages.Children.Count>0){
            int index=messages.Children.Count-1;
            var previous=(Border)messages.Children[index];
            if(Object.Equals(previous.Tag,id))messages.Children.RemoveAt(index);
        }
        last=text;
        var body=new StackPanel();
        if(question){
            DisableChoices();
            pendingQuestion=body;
            body.Children.Add(new TextBlock{Text=assisting?"一起操作":"等你回答",FontSize=12,
                Foreground=Paint("AccentInk"),FontWeight=FontWeights.Medium,Margin=new Thickness(0,0,0,4)});
        }
        var t=new TextBlock{Text=text,Foreground=Paint(user?"OnAccent":"Ink"),FontSize=14,TextWrapping=TextWrapping.Wrap,LineHeight=21};
        var menu=new ContextMenu();
        var copy=new MenuItem{Header="复制内容",Style=(Style)w.FindResource("CopyItem")};
        copy.Click+=delegate{try{Clipboard.SetText(text);}catch{Progress("剪贴板暂不可用");}};
        menu.Items.Add(copy);t.ContextMenu=menu;
        if(user && spoken){
            var line=new DockPanel();
            line.Children.Add(new System.Windows.Shapes.Path{Style=(Style)w.FindResource("GlyphSmall"),
                Data=Symbol("WaveShape"),Stroke=Paint("OnAccent"),StrokeThickness=2,
                VerticalAlignment=VerticalAlignment.Top,Margin=new Thickness(0,3,8,0)});
            AutomationProperties.SetName(t,"语音 · "+text);
            line.Children.Add(t);body.Children.Add(line);
        }else body.Children.Add(t);
        if(choices!=null){
            int request=id, index=0;
            foreach(object val in choices){
                string choice=val.ToString();
                activeChoices.Add(choice);
                int ordinal=++index;
                var b=AnswerButton(ordinal,choice,false);
                b.Click+=delegate{
                    if(waiting && request==id && pendingQuestion==body){
                        if(choice=="我先手动操作"){Manual();}
                        else if(assisting && (choice=="换个办法" || choice=="我点好了，继续"))Submit(false,null,choice);
                        else Submit(false,null,"我选第"+ordinal+"项");
                    }
                };
                body.Children.Add(b);
            }
        }
        var bubble=new Border{Background=Paint(user?"BlueLens":"Sheet"),
            CornerRadius=user?new CornerRadius(18,18,6,18):new CornerRadius(18,18,18,6),
            BorderBrush=Paint("Rim"),BorderThickness=new Thickness(1),
            Padding=new Thickness(12,10,12,10),MaxWidth=question?340:304,
            Margin=new Thickness(0,0,0,10),HorizontalAlignment=question?HorizontalAlignment.Stretch:user?HorizontalAlignment.Right:HorizontalAlignment.Left,Child=body};
        if(!user && !question)bubble.Tag=id;
        messages.Children.Add(bubble);
        if(!mini && !settings && !details)Enter(bubble,user?9:-7,9,240);
        if(messages.Children.Count>60)messages.Children.RemoveAt(0);
        Show("Empty",false);Show("Scroll",!settings && !(details && !fresh));
        QueueLatest();
    }
    void DisableChoices(){
        // A restored history may contain several questions with one request
        // id. Only its current question may expose actionable choices.
        if(pendingQuestion!=null){
            var rows=pendingQuestion.Children;
            rows.RemoveAt(0);
            while(rows.Count>1)rows.RemoveAt(1);
            if(activeChoices.Count>0){
                var lines=new List<string>();
                for(int i=0;i<activeChoices.Count;i++)lines.Add((i+1)+"  "+activeChoices[i]);
                rows.Add(new TextBlock{Text=String.Join("   ·   ",lines),TextWrapping=TextWrapping.Wrap,
                    Margin=new Thickness(0,6,0,0),Foreground=Paint("Quiet"),FontSize=12,LineHeight=18});
            }
            pendingQuestion=null;
        }
        activeChoices.Clear();
    }
    double CompactWidth(){return pointing?(inCall?268:196):(active || Briefing())?(inCall?PanelWidth:364):receipt?368:inCall && (paused || waiting || input.Text.Length>0)?360:324;}
    double DockY(Rect area,double height,double offset){
        return Math.Max(area.Top,Math.Min(area.Bottom-height,top-offset));
    }
    void Dock(bool fold){
        var area=SystemParameters.WorkArea;
        bool changed=fold!=mini;
        CancelFold();
        if(changed)EndDrops();
        mini=fold;Show("Full",!fold);Show("Mini",fold);
        if(!fold && receipt)HideReceipt();
        double width=fold?CompactWidth():PanelWidth;
        double extra=0;
        if(fold && receipt){
            var card=Get<Border>("MiniReceipt");
            card.MaxHeight=Math.Min(264,Math.Max(64,area.Height-CompactHeight-16));
            // A spoken question may fill the same receipt twice in one
            // dispatcher turn. Measure the changed content directly, before
            // the ScrollViewer caches its old viewport at the same width.
            var content=Get<StackPanel>("ReceiptBody");
            var margin=card.Margin;var inset=card.Padding;var edge=card.BorderThickness;
            double room=width-38-margin.Left-margin.Right-inset.Left-inset.Right-edge.Left-edge.Right;
            content.InvalidateMeasure();
            content.Measure(new Size(Math.Max(1,room),Double.PositiveInfinity));
            double desired=content.DesiredSize.Height+inset.Top+inset.Bottom+edge.Top+edge.Bottom;
            extra=Math.Ceiling(Math.Min(card.MaxHeight,desired+2)+margin.Top+margin.Bottom);
        }
        double height=fold?CompactHeight+extra:Math.Min(area.Height-12,PanelHeight);
        double x=left?area.Left+4:area.Right-width-4;
        double y=DockY(area,height,fold?extra:(height-CompactHeight)*.5);
        if(test)x=y=-20000;
        arranging=true;
        try{
            if(test || !w.IsVisible || !Backdrop.MovePanel(handle,new Rect(x,y,width,height)) ||
                Math.Abs(w.Width-width)>.75 || Math.Abs(w.Height-height)>.75){
                w.Width=width;w.Height=height;w.Left=x;w.Top=y;
            }
        }finally{arranging=false;}
        SetFrame();
        if(!fold){FitHeight(w.Height);if(changed){SignalLevel(0);QueueLatest();}}
        if(fold && changed && waiting && !receipt && last!=""){
            Receipt(last,true,activeChoices);
        }
        MiniStatus();
    }
    void Remember(IntPtr h){
        uint pid;
        if(h==IntPtr.Zero || h==handle || !IsWindowVisible(h) || IsIconic(h) || test)return;
        GetWindowThreadProcessId(h,out pid);
        if(pid!=owner && pid!=0)target=h;
    }
    void BackTo(IntPtr h){
        if(test || h==IntPtr.Zero || h==handle || !IsWindowVisible(h))return;
        uint pid;
        GetWindowThreadProcessId(h,out pid);
        if(pid==owner || pid==0)return;
        if(IsIconic(h))ShowWindowAsync(h,9);
        SetForegroundWindow(h);
    }
    void Wake(){
        CancelReading();DiscardPhrase();
        settings=details=false;Update();w.Activate();
        {
            Pause();var field=mini?Get<TextBox>("MiniInput"):input;
            field.Focus();field.CaretIndex=field.Text.Length;
        }
    }
    IntPtr Hook(IntPtr h,int msg,IntPtr a,IntPtr b,ref bool handled){
        if(glass!=null){
            if(msg==0x0047 || msg==0x0006 || msg==0x02E0)AlignGlass();
            if(msg==0x001A || msg==0x031E)w.Dispatcher.BeginInvoke(new Action(RefreshMaterial));
        }
        if(msg==0x0006 && (a.ToInt64()&65535)!=0)Remember(b);
        if((msg==0x0312 && a.ToInt32()==Hotkey) || msg==0x8041){
            handled=true;w.Dispatcher.BeginInvoke(new Action(Wake));
        }
        return IntPtr.Zero;
    }
    void Init(){
        handle=new WindowInteropHelper(w).Handle;
        HwndSource.FromHwnd(handle).AddHook(Hook);
        if(test)return;
        hotkey=RegisterHotKey(handle,Hotkey,0x4003,0x20);
    }
    void Start(){
        var start=new ProcessStartInfo(Path.Combine(Root,"python","python.exe"),
            "-E -s -B -X utf8 -u panel\\worker.py --panel "+handle.ToInt64()+(test?" --fixture":""));
        start.WorkingDirectory=Root;
        start.UseShellExecute=false;start.CreateNoWindow=true;
        start.EnvironmentVariables.Remove("DEEPSEEK_API_KEY");
        start.EnvironmentVariables.Remove("OPENAI_API_KEY");
        start.EnvironmentVariables["LOCALAPPDATA"]=Path.GetDirectoryName(UserData);
        start.RedirectStandardInput=start.RedirectStandardOutput=start.RedirectStandardError=true;
        start.StandardOutputEncoding=start.StandardErrorEncoding=new UTF8Encoding(false);
        worker=new Process{StartInfo=start};
        worker.OutputDataReceived+=delegate(object s,DataReceivedEventArgs e){
            if(closing)return;
            w.Dispatcher.BeginInvoke(new Action(delegate{
                if(closing)return;
                if(e.Data==null){Failed("助手已断开，请重新启动 CueTern。");return;}
                try{Receive(json.Deserialize<Dict>(e.Data));}
                catch(Exception ex){Failed("无法读取任务状态。"+ex.Message);}
            }));
        };
        worker.ErrorDataReceived+=delegate(object s,DataReceivedEventArgs e){if(test && e.Data!=null)error+=e.Data+"\n";};
        worker.Start();worker.BeginOutputReadLine();worker.BeginErrorReadLine();
    }
    void Failed(string message){
        ready=false;checkId=0;
        ClearCall();
        active=paused=stopping=waiting=assisting=watching=false;
        State("已断开","Danger"); Add(message); Update();
        try{worker.StandardInput.Close();}catch{}
        if(test)FinishTest(message);
    }
    bool Write(object command){
        try{
            // .NET Framework's redirected stdin uses the system code page, so write UTF-8 bytes directly.
            var buf=Encoding.UTF8.GetBytes(json.Serialize(command)+"\n");
            var pipe=worker.StandardInput.BaseStream;pipe.Write(buf,0,buf.Length);pipe.Flush();return true;
        }catch{if(!closing)Failed("通信中断，请重新启动。");return false;}
    }
    void Fill(string s){input.Text=s;input.Focus();input.CaretIndex=input.Text.Length;}
    void Mode(bool enable){
        if(live==enable || stopping)return;
        CancelReading();
        DiscardPhrase();
        Pause();
        live=enable;
        if(inCall)Write(new{op="call_mode",call=callId,live=live});
        if(fresh && !inCall)Help();else Progress(enable?"已开启实操，将控制鼠标和键盘":"仅预演，不会操作鼠标或键盘");
        Update();
    }
    void Manual(){
        CancelReading();
        Progress(watching?"点好这一步，画面变化后我会接着做":"完成后说「我点好了」或打字告诉我");
        if(inCall)Transcript(watching?"我在等这一步，也可以直接说新要求":"好了就说「我点好了」");
        if(GetForegroundWindow()==handle)BackTo(target);
    }
    void Submit(bool resume,string spoken=null,string selection=null,string handback=null){
        string text=resume?"":spoken??selection??input.Text.Trim();
        if(!ready || stopping || pointing || (!resume && text.Length==0) || (resume && !paused))return;
        if(spoken!=null && (!inCall || muted || speaking || active))return;
        if(System.Text.RegularExpressions.Regex.IsMatch(text,@"(?i)sk-[a-z0-9_-]{16,}|gh[pousr]_[a-z0-9]{30,}|github_pat_[a-z0-9_]{40,}")){
            input.Clear();
            if(mini)Dock(false);
            if(!settings)OpenSettings();
            keyEditing=true;
            KeyStatus(inCall?"未发送疑似密钥。请先挂断，再填写密钥。":"未发送疑似密钥。请在此处单独填写。");
            return;
        }
        if(assisting && (text=="我来点" || text=="我自己点" || text=="我先手动操作")){
            if(spoken==null && selection==null)input.Clear();
            Manual();return;
        }
        CancelReading();
        if(spoken==null)DiscardPhrase();
        if(!fresh && !resume && (text=="停止" || text=="取消任务" || text=="暂停" || text=="停一下")){
            if(spoken==null)input.Clear();
            if(text=="停止" || text=="取消任务")Stop();else Pause();
            return;
        }
        DisableChoices();
        HideReceipt();taskStage=stepCount="";
        if(!resume)taskCaption="";
        if(fresh){Label("Goal").Text=text;Label("Actions").Text="";Label("PlanTitle").Text="正在准备任务";Label("PlanCount").Text="";Get<StackPanel>("Steps").Children.Clear();}
        bool pin=pinned;pinned=false;
        bool reset=fresh;
        fresh=replay=details=settings=false;
        if(handback!=null)Add("看到你操作了这一步，我先核对结果。");
        else if(!resume)Add(text,true,false,null,spoken!=null);
        active=true;paused=waiting=stopRequested=assisting=watching=unfinished=false;
        int request=++id;
        if(spoken==null && selection==null)input.Clear();
        Keyboard.ClearFocus();
        if(GetForegroundWindow()==handle)BackTo(target);
        if(resume)elapsed.Start();else elapsed.Restart();
        Label("Clock").Text=Duration(elapsed.Elapsed);
        State(live?"实操中":"预演中","Accent");Progress(resume?"正在重新查看屏幕":"正在接收指令…");
        Update();
        Write(new {op="run",id=request,text=text,live=live,fresh=reset,@long=Get<CheckBox>("LongMode").IsChecked==true,
            profile=tier,pin=pin,spoken=spoken!=null,call=inCall?callId:0,turn=callTurn,
            previous=request-1,handback=handback});
    }
    void Pause(){
        echoJob=-1;
        if(assisting && !active){
            watching=false;Write(new{op="assist_pause",id=id});State("已暂停","Amber");
            Progress("不再自动继续。说「继续」或补充新要求。");Update();return;
        }
        if(!active || stopping)return;
        stopping=true;State("暂停中","Amber");Update();
        Write(new{op="pause",id=id});
    }
    void Stop(){
        resumeMuted=unfinished=false;
        HideReceipt();
        CancelReading();
        if(pointing || pinned)TogglePin();
        DiscardPhrase();
        if(stopping && stopRequested)return;
        if(active){
            stopRequested=stopping=true;State("停止中","Danger");
            Write(new{op="stop",id=id});
        }else{
            DisableChoices();
            if(ready && (waiting || paused))Write(new{op="stop",id=id});
            waiting=paused=assisting=watching=false;State("已停止","Quiet"); Progress("已停止，可以继续对话或新建任务。");
        }
        IdleTranscript();Update();
    }
    void Reset(){
        resumeMuted=unfinished=false;
        HideReceipt();
        CancelReading();
        DiscardPhrase();
        pinTime.Reset();pinned=pointing=false;
        id++;active=paused=waiting=stopping=stopRequested=assisting=watching=false;
        if(ready)Write(new{op="clear",id=id});
        fresh=true;details=replay=settings=false;last="";messages.Children.Clear();actions.Clear();activeChoices.Clear();pendingQuestion=null;
        taskCaption=taskStage=stepCount="";
        Get<CheckBox>("LongMode").IsChecked=false;Show("Restore",false);Label("Actions").Text="";
        unknown=calls=zooms=thoughts=searches=fetches=0;tokens=inTok=outTok=reasoning=0;Usage();elapsed.Reset();Label("Clock").Text="";
        input.Clear();if(!inCall)input.Focus();State(ready?"就绪":"正在启动","Positive");Help();IdleTranscript();Update();
    }
    void Help(){
        Progress("");
        Btn("HelpButton").ToolTip=(hotkey || test?"Ctrl + Alt + 空格唤起，":"")+"双按 Esc 停止。查看设置与隐私";
    }
    void Receive(Dict e){
        string kind=(string)e["event"];
        if(kind=="mic_check"){
            if(checkId==0 || Convert.ToInt32(e["id"])!=checkId)return;
            string stage=e["stage"].ToString();
            if(stage!="ready"){checkId=0;Btn("MicCheck").Content="重新测试";}
            Label("MicCheckState").Text=e["text"].ToString();
            Label("MicCheckState").Foreground=Paint(stage=="passed"?"Positive":"Amber");
            if(test)TestStep("check_"+stage,"");
            return;
        }
        if(kind=="call"){CallEvent(e);return;}
        if(kind=="warning"){Add(e["text"].ToString());return;}
        if(kind=="ready"){
            Show("Restore",Convert.ToBoolean(e["saved"]));Usage();
            ready=true;State("就绪","Positive");Help();Update();
            hasKey=e.ContainsKey("configured") && Convert.ToBoolean(e["configured"]);
            firstVisit=!test && !hasKey && !File.Exists(Onboarded);
            if(firstVisit){Dock(false);settings=true;Update();}
            KeyStatus();Update();
            if(test)TestStep("ready","");
            return;
        }
        if(Convert.ToInt32(e["id"])!=id)return;
        if(kind=="assist_stop"){if(assisting)Stop();return;}
        if(kind=="assist_expired"){
            if(watching && assisting){watching=false;Progress("说「我点好了」或直接告诉我下一步");IdleTranscript();Update();}
            return;
        }
        if(kind=="handback"){
            if(ready && watching && assisting && waiting && !active && !stopping && !closing &&
                    !pointing && !pinned && !speaking && !settings && deferred==null &&
                    input.Text.Trim().Length==0 && (live || test)){
                Submit(false,null,"我点好了，继续",(string)e["nonce"]);
            }
            return;
        }
        if(kind=="point" && pointing){
            pinned=(bool)e["ok"];pointing=false;Dock(false);
            Progress(pinned?"已标记，可说「就是这个」。再点图标取消。":"位置无效，请移到目标上再试。");
            Update();if(!test){w.Activate();input.Focus();}
            if(test)TestStep("point","");
            return;
        }
        if(kind=="restored"){
            fresh=false;live=false;
            Label("Goal").Text=e["goal"].ToString();
            var history=(System.Collections.IEnumerable)e["recent"];
            foreach(System.Collections.IList entry in history){
                string body=entry[1].ToString();
                if(entry[0].ToString()=="question"){
                    var parts=body.Split('｜','|');
                    if(parts.Length>=2 && parts.Length<=4)Add(parts[0],false,true,new ArraySegment<string>(parts,1,parts.Length-1));
                    else Add(body,false,true);
                }else Add(body,entry[0].ToString()=="user");
            }
            var usage=(Dict)e["usage"];tier=(string)usage["profile"];Usage(usage);Plan(e);
            waiting=(string)e["status"]=="asked";paused=!waiting && (string)e["status"]!="done" && (string)e["status"]!="partial";
            if(!waiting)DisableChoices();
            State("已恢复","Wave");
            Progress((bool)e["wasLive"]?"上次为实操，恢复后默认预演。":"已恢复内容，未开始操作。");Update();return;
        }
        if(kind=="usage"){Usage(e);return;}
        if(kind=="plan"){Plan(e);return;}
        if(!active || (stopping && kind!="end"))return;
        string text=e.ContainsKey("text")?(string)e["text"]:"";
        switch(kind){
            case "started": Progress("正在准备任务…");break;
            case "uncover":
                if(!pointing && !speaking && !stopping){
                    left=!left;Dock(mini);Progress("侧栏已让开，正在重新定位目标");
                }
                break;
            case "focus":
                var dest=new IntPtr(Convert.ToInt64(e["target"]));
                BackTo(dest==IntPtr.Zero?target:dest);
                break;
            case "progress":
                Progress(text,true);
                if(e.ContainsKey("record") && (bool)e["record"]){
                    actions.Insert(0,Duration(elapsed.Elapsed)+"  "+text);
                    if(actions.Count>10)actions.RemoveAt(10);
                    Label("Actions").Text=String.Join("\n",actions);Show("ActionsTitle",actions.Count>0);
                }
                break;
            case "say": if(text!=last){Add(text);Receipt(text,false);}break;
            case "end":
                elapsed.Stop();active=stopping=false;
                Label("Clock").Text=Duration(elapsed.Elapsed);
                string status=(string)e["status"];
                if(stopRequested && status!="error"){status="stopped";text="已停止。";}
                stopRequested=false;
                waiting=status=="asked";paused=status=="paused";
                unfinished=status=="partial" || status=="unverified";
                assisting=waiting && e.ContainsKey("assist") && (bool)e["assist"];
                watching=assisting && e.ContainsKey("watching") && (bool)e["watching"];
                replay=!live && (status=="done" || status=="unverified");
                bool trouble=status=="error" || status=="unverified";
                if(waiting){
                    settings=details=false;State(assisting?"一起操作":"等你回答",assisting?"Positive":"Amber");
                    Add(text==""?"下一步需要我做什么？":text,false,true,(System.Collections.IEnumerable)e["options"]);
                    Receipt(last,true,(System.Collections.IEnumerable)e["options"]);
                    Progress(watching?"点好这一步，画面变化后我会继续":assisting?"可以说「你自己处理」或「我点好了」":"等你选择，也可以直接说新要求",prompt:!assisting && !watching);
                }else if(paused){
                    State("已暂停","Amber");Progress(text);
                    if((text.StartsWith("无法") || text.Contains("目标") || text.Contains("密码") || text.Contains("画面")))Add(text);
                    if(!speaking && deferred==null && !text.Contains("听到说话"))Receipt(text,true);
                }else if(status=="partial"){
                    State("未完成","Amber");Progress(text);
                    if(text!="" && text!=last)Add(text);
                    if(!speaking && deferred==null && text!="")Receipt(text,false);
                    else HideReceipt();
                }else if(status=="stopped"){
                    State("已停止","Quiet");Progress(text);
                }else{
                    string state=trouble?(status=="error"?"出错了":"待核实"):live?"已完成":"预演结束";
                    State(state,trouble?"Danger":"Positive");
                    if(text!=last && text!="done")Add(text);
                    if(text!="done")Receipt(text,trouble);
                    Progress(trouble?(String.IsNullOrWhiteSpace(text)?"暂时无法核实结果":text):!live?"预演结束，未操作键鼠":"本次操作已结束");
                }
                Update();
                if(resumeMuted){
                    resumeMuted=false;
                    if(inCall && muted && paused)Submit(true,null,"");
                }else if(deferred!=null){
                    var next=deferred;deferred=null;
                    ApplyVoice(next);
                }else if(waiting && inCall && !speaking && !muted && connected && !pointing){
                    AskThenListen();
                }else if(status=="done" && e.ContainsKey("sayback") && (bool)e["sayback"] && inCall &&
                        !speaking && !muted && connected && !pointing && !reading &&
                        Get<CheckBox>("ReadQuestions").IsChecked==true){
                    reading=true;narration++;
                    Write(new{op="call_result",call=callId,job=id,serial=narration,turn=callTurn});
                    IdleTranscript();CallStatus();
                }else if(inCall && !speaking && !muted && connected)IdleTranscript();
                break;
        }
        if(test)TestStep(kind,text);
    }

    void Usage(Dict e=null){
        if(e!=null){
            inTok=Convert.ToInt64(e["inputs"]);outTok=Convert.ToInt64(e["outputs"]);tokens=inTok+outTok;
            unknown=Convert.ToInt32(e["unknown"]);calls=Convert.ToInt32(e["calls"]);
            zooms=Convert.ToInt32(e["zooms"]);
            thoughts=e.ContainsKey("thoughts")?Convert.ToInt32(e["thoughts"]):0;
            searches=e.ContainsKey("searches")?Convert.ToInt32(e["searches"]):0;
            fetches=e.ContainsKey("fetches")?Convert.ToInt32(e["fetches"]):0;
            reasoning=e.ContainsKey("reasoning")?Convert.ToInt64(e["reasoning"]):0;
        }
        Label("TierName").Text=tier=="eco"?"省量":tier=="fine"?"精细":"均衡";
        string note=String.Format("已知输入 {0:N0}   ·   输出 {1:N0}\n请求 {2} 次，局部复核 {3} 次\n累计 {4:N0} tokens",inTok,outTok,calls,zooms,tokens);
        if(thoughts>0)note+=String.Format("\n思考 {0} 次，输出中含 {1:N0} 个推理 token",thoughts,reasoning);
        if(searches+fetches>0)note+=String.Format("\n模型联网搜索 {0} 次，读取网页 {1} 次",searches,fetches);
        if(unknown>0)note+="\n另有 "+unknown+" 次请求未返回用量。";
        Label("Totals").Text=note;
        Label("Usage").ToolTip=note;
        Label("Usage").Text=tokens==0 && unknown==0?"":tokens.ToString("N0")+(unknown>0?"+":"")+" tokens";
        Chosen("Eco",tier=="eco");Chosen("Auto",tier=="auto");Chosen("Fine",tier=="fine");
        Label("Tips").Text=(hotkey?"Ctrl + Alt + 空格   唤起并暂停\n":"")+"Enter   发送      Shift + Enter   换行\nCtrl + M   接通或静音      Ctrl + Shift + M   挂断\n双按 Esc   停止并挂断\n点准星，3 秒内把鼠标移到目标上，下一条指令就能用「这里」。\n拖动标题栏或浮条上的燕子可停靠。双击标题栏收起，点步骤栏查看进度。";
    }
    void Pick(string value){
        tier=value;settings=false;Usage();Update();
        Progress("下次请求使用"+Label("TierName").Text+"档");
    }
    void OpenSettings(){
        CancelReading();
        DiscardPhrase();
        if(!settings && active)Pause();
        if(settings){DismissKey();return;}
        settings=true;keyEditing=!hasKey;Usage();Update();KeyStatus();
        Get<ScrollViewer>("SettingsScroll").ScrollToTop();
    }
    void CancelCheck(){
        if(checkId==0)return;
        checkId=0;Write(new{op="cancel_check"});
        Btn("MicCheck").Content="测试麦克风";
        Label("MicCheckState").Text="测试已取消，未上传音频。";
        Label("MicCheckState").Foreground=Paint("Quiet");
    }
    void TestMic(){
        if(checkId!=0){CancelCheck();return;}
        if(!ready || active || stopping || inCall || !settings)return;
        checkId=++voiceSeq;
        Btn("MicCheck").Content="取消测试";
        Label("MicCheckState").Text="正在准备麦克风…";
        Label("MicCheckState").Foreground=Paint("Amber");
        Write(new{op="mic_check",id=checkId});
    }
    void Plan(Dict e){
        if(e.ContainsKey("goal") && !String.IsNullOrWhiteSpace(e["goal"].ToString()))Label("Goal").Text=e["goal"].ToString();
        Get<CheckBox>("LongMode").IsChecked=Convert.ToBoolean(e["extended"]);
        var steps=new List<string>();
        foreach(object step in (System.Collections.IEnumerable)e["steps"])steps.Add(step.ToString());
        int done=Convert.ToInt32(e["done"]);
        taskCaption=e.ContainsKey("title")?e["title"].ToString():"";
        stepCount=steps.Count>1 && done<steps.Count?String.Format("{0}/{1}  ·  ",done+1,steps.Count):"";
        string head=taskCaption.Length>0?taskCaption:"任务详情";
        Label("PlanTitle").Text=head;
        Label("PlanCount").Text=steps.Count==0?"":String.Format("{0}/{1} 已完成",done,steps.Count);
        if(active)MiniStatus();
        RenderSteps(steps,done);
        RefreshButtons(input.Text.Trim().Length>0);
    }
    void Resume(){
        if(!paused){Pause();return;}
        Submit(input.Text.Trim().Length==0);
    }
    void TogglePin(){
        CancelReading();
        DiscardPhrase();
        if(pointing || pinned){
            pinTime.Reset();pointing=pinned=false;Write(new{op="unpoint"});
            Dock(false);Progress("已取消标记");Update();return;
        }
        if(active)Pause();
        pointing=true;pinTime.Restart();
        Update();Dock(true);BackTo(target);Label("MiniLabel").Text="指位置  3";
    }
    double meterValue;
    void SetMeter(double value){
        if(muted || !connected || Double.IsNaN(value))value=0;
        value=Math.Max(0,Math.Min(1,value));
        if(!Animated || value==0 && (meterValue==0 || muted || !connected)){
            tracks.Remove("level");DrawLevel(value);return;
        }
        double from=meterValue;
        Transition("level",value>from?72:118,delegate(double t){
            DrawLevel(Mix(from,value,Ease(t)));
        });
    }
    void DrawLevel(double value){
        meterValue=value;
        SignalLevel(value);
        int i=0;
        foreach(Border bar in Get<StackPanel>("Levels").Children){
            double gain=.42+.55*Math.Abs(Math.Sin((i+1)*1.3+callClock.Elapsed.TotalSeconds*8));
            bar.Height=3+(value>0?19*Math.Min(1,value*1.5)*gain:(i%2==1?3:0));
            bar.Opacity=muted || !connected ? .40:1;
            var small=(Border)Get<StackPanel>("MiniLevels").Children[i];
            small.Height=value>0?bar.Height:3+(i==2?12:i==0 || i==4?3:7);
            small.Opacity=bar.Opacity;
            i++;
        }
    }
    void CallStatus(){
        if(!inCall)return;
        string title=muted?"已静音":!connected?"连接中":reading?(waiting?"正在提问":"正在回应"):speaking?"正在听":"通话中";
        Label("CallTitle").Text=title;
        RefreshCall();
        if(!speaking)SetMeter(0);
        MiniStatus();
    }
    void Transcript(string text){
        var caption=Label("Transcript");
        caption.ToolTip=text;
        caption.Text=Tail(text,22);
        MiniStatus();
    }
    void IdleTranscript(){
        if(!inCall || speaking)return;
        Transcript(muted?"已关麦，仍可用文字调整任务":!connected?"正在连接本机麦克风…":
            reading?"可以随时插话":assisting?"说「换个办法」或「我点好了」":waiting?"说出选项名称或「第几个」":
            active?"正在执行，想改什么直接说":paused?"可以补充新要求，或说「继续」":
            fresh?(live?"直接说出任务，说完自动执行":"预演中，直接说出任务"):"可以接着说，不用再点通话");
    }
    void Microphone(){
        if(inCall){ToggleMute();return;}
        if(!ready || stopping)return;
        CancelCheck();
        if(pointing)TogglePin();
        settings=details=false;
        callId=++voiceSeq;callTurn=ignoredTurn=0;
        inCall=true;muted=connected=speaking=false;
        deferred=null;callClock.Reset();
        Label("MiniCallTime").Text=Label("CallTime").Text="00:00";
        Dock(mini);IdleTranscript();Update();
        if(!active && !waiting && !paused)Help();
        if(Write(new{op="call_start",call=callId,live=live,testAudio=test && audioTest}) && GetForegroundWindow()==handle)BackTo(target);
    }
    void DiscardPhrase(){
        echoJob=-1;
        if(!inCall || (!speaking && deferred==null))return;
        ignoredTurn=callTurn;speaking=false;deferred=null;
        Write(new{op="call_discard",call=callId});
        IdleTranscript();CallStatus();
    }
    void ToggleMute(){
        if(!inCall || !connected && !muted)return;
        CancelReading();
        muted=!muted;
        if(!muted && !test)connected=false;
        speaking=false;ignoredTurn=callTurn;deferred=null;
        Write(new{op="call_mute",call=callId,muted=muted});
        IdleTranscript();Update();
        if(active && GetForegroundWindow()==handle)BackTo(target);
    }
    void ClearCall(){
        reconnecting=false;lastVoiceHint="";
        inCall=connected=speaking=muted=interruptedWork=resumeMuted=resumeAfterBrief=false;
        callId=callTurn=ignoredTurn=0;
        tracks.Remove("level");meterValue=0;
        deferred=null;
        CancelReading();callClock.Reset();
        if(mini)Dock(true);
    }
    void Hangup(){
        if(!inCall)return;
        int old=callId;
        ClearCall();
        if(!Write(new{op="call_end",call=old}))return;
        if(active || waiting || paused)Stop();
        else State(fresh?"就绪":"已挂断","Positive");
        Progress("通话已结束，麦克风已关闭。");Update();
    }
    void CancelReading(){
        echoJob=-1;
        resumeAfterBrief=false;
        if(!reading)return;
        reading=false;narration++;
        if(inCall && ready && !closing){
            Write(new{op="call_silence",call=callId});
            IdleTranscript();CallStatus();
        }
    }
    void AskThenListen(bool requested=false){
        if(!inCall || !connected || muted || speaking || reading)return;
        IdleTranscript();
        if(!requested && Get<CheckBox>("ReadQuestions").IsChecked!=true)return;
        reading=true;narration++;
        if(!Write(new{op="call_say",call=callId,serial=narration,turn=callTurn}))return;
        CallStatus();IdleTranscript();
    }
    void ApplyVoice(Dict e){
        if(!inCall || muted || speaking || Convert.ToInt32(e["turn"])!=callTurn || callTurn<=ignoredTurn)return;
        string action=(string)e["action"];
        string text=(string)e["text"];
        if(action=="hangup"){Hangup();return;}
        if(action=="ignore"){IdleTranscript();return;}
        if(action=="brief"){
            if(active || stopping){deferred=e;return;}
            resumeAfterBrief=interruptedWork && paused && !waiting && !stopRequested && !fresh;
            reading=true;narration++;
            Write(new{op="call_brief",call=callId,turn=callTurn,serial=narration,topic=text,continuing=resumeAfterBrief});
            IdleTranscript();CallStatus();return;
        }
        if(action=="repeat" && waiting){AskThenListen(true);return;}
        if(action=="manual"){Manual();return;}
        if(action=="clear"){Reset();Transcript("新任务，直接说就好");return;}
        if(action=="fold" || action=="expand" || action=="left" || action=="right"){
            if(action=="left" || action=="right")left=action=="left";
            if(pointing)TogglePin();
            ChangeDock(action=="fold" || (mini && action!="expand"));Update();
            if(interruptedWork && !waiting && !stopRequested){
                if(active || stopping){e["action"]="resume";deferred=e;}
                else if(paused)Submit(true,null,"");
            }
            return;
        }
        if(action=="mute"){
            ToggleMute();
            // The detector paused the task before it could distinguish "mute".
            if(inCall && interruptedWork && !waiting && !stopRequested){
                if(active)resumeMuted=true;
                else if(paused)Submit(true,null,"");
            }
            return;
        }
        if(action=="stop"){Stop();IdleTranscript();return;}
        if(action=="wait" || action=="pause"){
            if(active || assisting)Pause();
            Transcript("我在听，准备好后接着说。");Update();return;
        }
        if(action=="ask"){
            string question=(string)e["question"];
            settings=details=false;
            var answers=waiting && activeChoices.Count>0?activeChoices.ToArray():null;
            if(last!=question)Add(question,false,true,answers);
            Receipt(question,true,answers);
            AskThenListen();Transcript("直接回答就好");Update();return;
        }
        if(active || stopping){deferred=e;Transcript("已听到，正在切换任务…");return;}
        if(pointing)TogglePin();
        if(action=="resume" && unfinished && !paused && !fresh && !waiting && !stopRequested){
            Submit(false,"继续");
            IdleTranscript();return;
        }
        if(action=="resume" && (!paused || fresh || waiting)){
            Transcript(waiting?"请先说出你的选择":"需要我接着做什么？");return;
        }
        if(action=="submit" || action=="resume"){
            Submit(action=="resume",text);
            IdleTranscript();
        }
    }
    void CallEvent(Dict e){
        if(!inCall || Convert.ToInt32(e["id"])!=callId)return;
        string stage=(string)e["stage"];
        int turn=Convert.ToInt32(e["turn"]);
        string text=e.ContainsKey("text")?(string)e["text"]:"";
        if(stage=="error" || stage=="escape"){
            ClearCall();
            if(stage=="error"){
                Dock(false);Add(text);Progress("通话中断，可以用文字继续。");
            }else{
                if(!active)Stop();
                Progress("已紧急停止并挂断。");
            }
            Update();return;
        }
        if(stage=="brief"){
            if(!reading || Convert.ToInt32(e["serial"])!=narration || turn!=callTurn || muted || speaking)return;
            if(!waiting)Receipt(text,false);
            Progress(text);Transcript(text);
            if(test)TestStep("brief",text);
            return;
        }
        if(stage=="read_done"){
            if(!reading || turn!=callTurn || Convert.ToInt32(e["serial"])!=narration)return;
            reading=false;
            bool go=resumeAfterBrief;
            resumeAfterBrief=false;
            if(test && (bool)e["ok"])readInTest=true;
            IdleTranscript();CallStatus();
            if(go)ContinueAfterBrief();
            if(test)TestStep("read_done","");
            return;
        }
        if(stage=="reconnecting"){
            echoJob=-1;
            connected=speaking=reading=resumeAfterBrief=false;reconnecting=true;lastVoiceHint="";
            deferred=null;Transcript(text);CallStatus();Update();return;
        }
        if(stage=="ready"){
            if(reconnecting){Progress("麦克风已重连，请重新说出要求");lastVoiceHint="请重新说出要求";}
            reconnecting=false;
            connected=true;
            bool first=!callClock.IsRunning;
            if(first)callClock.Start();
            IdleTranscript();Update();
            if(first && waiting)AskThenListen();
        }else if(stage=="mute"){
            if((bool)e["muted"]!=muted)return;
            IdleTranscript();Update();
        }else{
            if(muted || !connected || turn<=ignoredTurn || turn<callTurn)return;
            if(stage=="start"){
                lastVoiceHint="";
                if(turn==callTurn)return;
                // A follow-up can arrive while the first progress answer is
                // being read. Both asides belong to the same running task.
                // The microphone stops playback before it can classify an echo.
                // Only this turn interrupting a progress report can resume it.
                echoJob=Briefing()?id:-1;
                interruptedWork=(active && !stopping) || echoJob==id;
                if(reading){reading=resumeAfterBrief=false;narration++;}
                callTurn=turn;speaking=true;deferred=null;
                if(active)Progress("正在听你说，已请求暂停上一步");
                Transcript("正在听…");Update();
            }else if(turn!=callTurn || !speaking)return;
            else if(stage=="level"){
                SetMeter(Convert.ToDouble(e["level"]));return;
            }else if(stage=="partial"){
                if(test && audioTest)partialCount++;
                if(e.ContainsKey("level"))SetMeter(Convert.ToDouble(e["level"]));
                Transcript(text);
            }else if(stage=="lead"){
                Progress("正在打开"+e["name"]+"，可以继续说");
                if(e.ContainsKey("target"))BackTo(new IntPtr(Convert.ToInt64(e["target"])));
            }else if(stage=="echo"){
                bool go=echoJob==id;
                echoJob=-1;
                speaking=false;IdleTranscript();Update();
                if(go)ContinueAfterBrief();
            }else if(stage=="final" || stage=="unclear"){
                echoJob=-1;
                speaking=false;
                if(stage=="final")ApplyVoice(e);
                else {lastVoiceHint="没听清，请再说一次";Transcript(text);}
                Update();
            }
        }
        if(test)TestStep("call_"+stage,text);
    }
    void Wire(){
        ConnectSettings();
        MakeMeters();WireMotion();
        Get<CheckBox>("ReadQuestions").IsChecked=!test;
        Get<CheckBox>("ReadQuestions").Unchecked+=delegate{CancelReading();};
        On("MicCheck",TestMic);
        On("Pin",TogglePin);
        On("Mic",Microphone);On("MiniMic",Microphone);
        On("Mute",ToggleMute);On("MiniMute",ToggleMute);
        On("Hangup",Hangup);On("MiniEnd",Hangup);
        w.PreviewKeyDown+=delegate(object s,KeyEventArgs e){
            if(e.Key==Key.Escape && (settings || pointing || reading || echoJob==id)){
                e.Handled=true;if(reading || echoJob==id)CancelReading();else if(pointing)TogglePin();else OpenSettings();
            }else if(e.Key==Key.M && !e.IsRepeat){
                if(Keyboard.Modifiers==ModifierKeys.Control){e.Handled=true;Microphone();}
                else if(Keyboard.Modifiers==(ModifierKeys.Control|ModifierKeys.Shift)){e.Handled=true;Hangup();}
            }
        };
        On("Fold",delegate{ChangeDock(true);BackTo(target);});
        On("Expand",delegate{if(pointing)TogglePin();else {ChangeDock(false);BackTo(target);}});
        On("Side",delegate{left=!left;Dock(false);Enter(Get<Border>("Surface"),left?-10:10,0,230);BackTo(target);});
        On("Exit",w.Close);
        On("PreviewMode",delegate{Mode(false);});
        On("LiveMode",delegate{Mode(true);});
        On("NewChat",Reset);
        On("Stop",Stop);On("MiniStop",Stop);
        On("Pause",Resume);
        On("PlanBar",delegate{details=!details;Update();if(active)BackTo(target);});
        On("HelpButton",OpenSettings);On("Tier",OpenSettings);
        On("CloseSettings",DismissKey);
        On("Eco",delegate{Pick("eco");});On("Auto",delegate{Pick("auto");});On("Fine",delegate{Pick("fine");});
        On("Restore",delegate{if(ready && fresh){Show("Restore",false);Write(new{op="restore",id=++id});}});
        On("Replay",delegate{Mode(true);if(live){paused=true;Submit(true);}});
        On("Send",delegate{Submit(false);});
        On("MiniSend",delegate{Submit(false);});
        On("Example1",delegate{Fill(Label("Ex1").Text);});
        On("Example2",delegate{Fill(Label("Ex2").Text);});
        var compactInput=Get<TextBox>("MiniInput");
        compactInput.PreviewMouseLeftButtonDown+=delegate{CancelReading();if(active)Pause();};
        compactInput.GotKeyboardFocus+=delegate{Get<Border>("Surface").BorderBrush=Paint("Accent");MiniStatus();if(active && !test)Pause();};
        compactInput.LostKeyboardFocus+=delegate{Get<Border>("Surface").BorderBrush=Brushes.Transparent;MiniStatus();};
        compactInput.PreviewKeyDown+=delegate(object s,KeyEventArgs e){
            if(e.Key==Key.Escape){Keyboard.ClearFocus();BackTo(target);e.Handled=true;}
            if(e.Key!=Key.Return)return;
            e.Handled=true;if(e.IsRepeat)return;
            if(Keyboard.Modifiers==ModifierKeys.Shift){
                Dock(false);input.Focus();input.CaretIndex=input.Text.Length;return;
            }
            if(paused && input.Text.Trim().Length==0)Resume();
            else Submit(false);
        };
        WireCompactDrag();
        input.TextChanged+=delegate{
            if((reading || echoJob==id) && input.Text.Length>0)CancelReading();
            if(active && input.Text.Length>0 && !test)Pause();
            Update();
        };
        input.PreviewMouseLeftButtonDown+=delegate{CancelReading();Pause();};
        input.GotKeyboardFocus+=delegate{
            if(active && Keyboard.IsKeyDown(Key.Tab) && !test)Pause();
        };
        input.PreviewKeyDown+=delegate(object s,KeyEventArgs e){
            if(e.Key==Key.Return && Keyboard.Modifiers!=ModifierKeys.Shift){
                e.Handled=true;
                if(!e.IsRepeat)Submit(false);
            }
        };
        Get<DockPanel>("Header").MouseLeftButtonDown+=delegate(object s,MouseButtonEventArgs e){
            if(e.ButtonState!=MouseButtonState.Pressed)return;
            if(e.ClickCount==2){ChangeDock(true);BackTo(target);return;}
            if(active)Pause();
            w.DragMove();
            var work=SystemParameters.WorkArea;
            left=w.Left+w.Width/2 < work.Left+work.Width/2;top=w.Top+(w.Height-CompactHeight)*.5;Dock(false);
        };
        timer.Interval=TimeSpan.FromMilliseconds(200);
        timer.Tick+=delegate{
            if(resultAge.IsRunning && resultAge.Elapsed.TotalSeconds>7 && !waiting)HideReceipt();
            if(inCall && callClock.IsRunning)
                Label("MiniCallTime").Text=Label("CallTime").Text=Duration(callClock.Elapsed);
            if(pinTime.IsRunning){
                int remaining=3-(int)pinTime.Elapsed.TotalSeconds;
                if(remaining<=0){pinTime.Reset();Write(new{op="point",id=id});}
                else Label("MiniLabel").Text="指位置  "+remaining;
            }
            var front=GetForegroundWindow();
            Remember(front);
            if(active)ActivityClock();
        };
        w.SourceInitialized+=delegate{Init();};
        w.Loaded+=delegate{
            if(!test)OpenGlass();
            timer.Start();
            if(test){
                var timeout=new DispatcherTimer{Interval=TimeSpan.FromSeconds(45)};
                timeout.Tick+=delegate{timeout.Stop();FinishTest("timeout");};
                timeout.Start();
            }
            try{Start();}catch(Exception e){Failed(e.Message);}
        };
        w.Closing+=delegate{
            closing=true;timer.Stop();CloseGlass();CancelReading();
            if(hotkey)UnregisterHotKey(handle,Hotkey);
            if(worker!=null){
                try{
                    Write(new{op="quit"});
                    worker.StandardInput.Close();
                    worker.WaitForExit(3000);
                    worker.Dispose();
                }catch{}
            }
        };
    }
    PanelApp(bool check,bool compact){
        test=check;
        live=!test;
        using(var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream("Panel.xaml"))
            w=(Window)XamlReader.Load(stream);
        Remember(GetForegroundWindow());
        top=SystemParameters.WorkArea.Top+(SystemParameters.WorkArea.Height-CompactHeight)/2;
        input=Get<TextBox>("Input");
        messages=Get<StackPanel>("Messages");
        if(compact)w.ShowActivated=false;
        Dock(compact);Wire();Update();Usage();
        if(test){
            w.ShowActivated=false;w.ShowInTaskbar=false;w.Topmost=false;
            w.Left=-20000;w.Top=-20000;
        }
    }
    static string QA { get {return Root+@"\panel\qa\";} }
    void Snapshot(string name){
        w.UpdateLayout();
        ScrollLatest();
        w.UpdateLayout();
        var bmp=new RenderTargetBitmap((int)w.Width,(int)w.Height,96,96,PixelFormats.Pbgra32);
        bmp.Render((Visual)w.Content);
        var enc=new PngBitmapEncoder();enc.Frames.Add(BitmapFrame.Create(bmp));
        using(var f=File.Create(QA+name+".png"))enc.Save(f);
    }
    void FinishTest(string failure){
        if(closing)return;
        File.WriteAllText(QA+"result.txt",phase+" "+failure+"\n"+(failure=="ok"?"":String.Format("state {0} active {1} paused {2} turn {3} call {4} speaking {5} last {6}\n",Label("State").Text,active,paused,callTurn,inCall,speaking,last))+error);
        Environment.ExitCode=failure=="ok"?0:2;
        w.Close();
    }
    void TestStep(string kind,string text){
        if(phase==0 && kind=="ready"){
            bool oldKey=hasKey;
            hasKey=false;firstVisit=settings=true;KeyStatus();Update();
            Snapshot("welcome");
            if(!Get<PasswordBox>("KeyEntry").IsVisible || !Btn("KeySkip").IsVisible)
                throw new Exception("first run settings");
            hasKey=oldKey;firstVisit=settings=false;KeyStatus();Update();
            Snapshot("start");phase++;
            Fill("检查中文 & 任务");Submit(false);
        }else if(phase==1 && kind=="fixture"){
            if(!text.Contains("检查中文 & 任务"))throw new Exception("encoding");
            phase++;Pause();
        }else if(phase==2 && paused){
            Snapshot("pause");phase++;Fill("修改：第二项");Submit(false);
        }else if(phase==3 && kind=="fixture"){
            if(!text.Contains("检查中文 & 任务") || !text.Contains("第二项"))throw new Exception("context");
            phase++;Dock(true);Snapshot("mini");Stop();
        }else if(phase==4 && !active){
            phase++;Dock(false);Reset();Fill("测试分支");Submit(false);
        }else if(phase==5 && waiting){
            Snapshot("question");phase++;
            var body=(StackPanel)((Border)messages.Children[messages.Children.Count-1]).Child;
            ((Button)body.Children[3]).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            if(!active || input.Text!="")throw new Exception("choice");
        }else if(phase==6 && kind=="fixture"){
            if(!text.Contains("草稿二") || !text.Contains("打开哪个文件") || text.Contains("检查中文"))
                throw new Exception("lost choice");
            phase++;
        }else if(phase==7 && kind=="end"){
            phase++;Reset();Get<CheckBox>("LongMode").IsChecked=true;Fill("找到季度报告，核对名称后打开");Submit(false);
        }else if(phase==8 && waiting){
            if(Label("PlanCount").Text!="1/3 已完成" || taskCaption.Length==0 || Label("PlanTitle").Text!=taskCaption)throw new Exception("plan");
            details=true;Update();Snapshot("plan");details=false;OpenSettings();Snapshot("settings");
            phase++;Reset();Microphone();
        }else if(phase==9 && kind=="call_ready"){
            if(!inCall || !connected || muted || active)throw new Exception("connection");
            Snapshot("calling");phase++;Sample("在这里测试语音打断","在这里测试");
        }else if(phase==10 && kind=="call_partial"){
            if(!speaking || active || input.Text!="" || Label("Transcript").Text!="在这里测试")throw new Exception("captions");
            Snapshot("hearing");phase++;
        }else if(phase==11 && kind=="fixture"){
            if(!inCall || !active || input.Text!="" || !text.Contains("在这里测试语音打断"))throw new Exception("first spoken task");
            Snapshot("running");phase++;Dock(true);Snapshot("mini-voice");Sample("请改成蓝色。");
        }else if(phase==12 && kind=="fixture"){
            if(!inCall || !active || !mini || !text.Contains("蓝色") || !text.Contains("在这里测试语音打断"))
                throw new Exception("in-call correction");
            Dock(false);Snapshot("adjust");phase++;Sample("等一下。");
        }else if(phase==13 && !active && paused && !speaking && callTurn==3){
            Snapshot("wait");phase++;Sample("打开悠悠模拟器。");
        }else if(phase==14 && waiting && kind=="end"){
            if(!inCall || !last.Contains("哪个应用"))throw new Exception("local ambiguity");
            Snapshot("app-choice");phase++;Sample("第一个。");
        }else if(phase==15 && kind=="fixture"){
            if(!text.Contains("打开MuMu模拟器"))throw new Exception("resolved app");
            phase++;Sample("草稿二");
        }else if(phase==16 && kind=="end" && !paused && !active){
            if(!inCall || active || !connected)throw new Exception("task ended call");
            phase++;Sample("继续添加一句");
        }else if(phase==17 && kind=="fixture"){
            if(!text.Contains("继续添加一句") || !active || !inCall)throw new Exception("second task");
            phase++;ToggleMute();
        }else if(phase==18 && kind=="call_mute"){
            if(!active || !muted || !inCall)throw new Exception("mute cancels task");
            Snapshot("muted");phase++;Sample("静音时的旧命令");ToggleMute();
        }else if(phase==19 && kind=="call_mute"){
            if(!active || muted || callTurn!=7)throw new Exception("unmute");
            phase++;Sample("不是这个。");
        }else if(phase==20 && !active && paused && !speaking && last.Contains("想让")){
            Snapshot("clarify");phase++;Sample("我要打开的是 FGO。");
        }else if(phase==21 && kind=="fixture"){
            if(!text.Contains("FGO") || !active)throw new Exception("clarification answer");
            phase++;Stop();
        }else if(phase==22 && kind=="end"){
            if(!inCall || active)throw new Exception("manual stop ended call");
            phase++;Reset();Fill("保留我的文字草稿");Sample("测试分支");
        }else if(phase==23 && waiting && kind=="end"){
            if(input.Text!="保留我的文字草稿" || !inCall)throw new Exception("typed draft");
            Snapshot("reply");phase++;Sample("选第二个。");
        }else if(phase==24 && kind=="fixture"){
            if(!text.Contains("第2项") || !text.Contains("打开哪个文件") || !text.Contains("草稿二") || !active)
                throw new Exception("spoken choice");
            if(input.Text!="保留我的文字草稿")throw new Exception("draft lost");
            phase++;Submit(false);
        }else if(phase==25 && kind=="fixture"){
            if(!text.Contains("保留我的文字草稿") || !inCall || !active)throw new Exception("typed while connected");
            phase++;Sample("挂断。");
        }else if(phase==26 && !inCall && !active){
            int old=voiceSeq;
            CallEvent(new Dict{{"id",old},{"turn",999},{"stage","final"},{"action","submit"},{"text","旧的语音"}});
            if(inCall || active || input.Text!="")throw new Exception("late event");
            phase++;Reset();TogglePin();pinTime.Reset();Write(new{op="point",id=id});
        }else if(phase==27 && kind=="point"){
            if(!pinned || mini)throw new Exception("point failed");
            phase++;Fill("就是这个");Snapshot("point");Submit(false);
        }else if(phase==28 && kind=="fixture"){
            if(!text.Contains("标记点") || pinned)throw new Exception("point lost");
            phase++;Stop();
        }else if(phase==29 && kind=="end"){
            phase++;OpenSettings();TestMic();
        }else if(phase==30 && kind=="check_passed"){
            if(checkId!=0 || inCall)throw new Exception("mic check");
            Snapshot("mic-test");phase++;Reset();Get<CheckBox>("ReadQuestions").IsChecked=true;Microphone();
        }else if(phase==31 && kind=="call_ready"){
            phase++;Sample("测试分支");
        }else if(phase==32 && kind=="read_done"){
            if(reading || !readInTest || !waiting || !inCall)throw new Exception("question readback");
            phase++;Sample("选第一个");
        }else if(phase==33 && kind=="fixture"){
            if(!text.Contains("我选第1项") || !active || !inCall)throw new Exception("answer after readback");
            phase++;Hangup();
        }else if(phase==34 && kind=="end"){
            if(active || inCall || callClock.IsRunning)throw new Exception("hangup");
            phase++;Reset();Get<CheckBox>("ReadQuestions").IsChecked=false;
            audioTest=File.Exists(QA+"simulation.wav") && File.Exists(QA+"callqa.wav") && File.Exists(QA+"gg.wav") && File.Exists(QA+"testzh.wav");Microphone();
        }else if(phase==35 && kind=="call_ready"){
            phase++;PlaySample("simulation");
        }else if(phase==36 && kind=="end"){
            if(!waiting || !inCall || (audioTest && partialCount<2) || !last.Contains("哪个应用"))throw new Exception("audio app choice");
            Snapshot("spoken-choice");phase++;PlaySample("callqa");
        }else if(phase==37 && kind=="fixture"){
            if(!text.Contains("打开UU加速器") || !active || !inCall || callTurn!=2)throw new Exception("audio ordinal");
            phase++;PlaySample("gg");
        }else if(phase==38 && kind=="call_partial" && text.Contains("模拟器")){
            Snapshot("spoken-transcript");phase++;
        }else if(phase==39 && kind=="fixture"){
            if(!text.Contains("打开MuMu模拟器") || !text.Contains("FGO") || !inCall || callTurn!=3)
                throw new Exception("audio reroute");
            Snapshot("spoken-correction");phase++;PlaySample("testzh");
        }else if(phase==40 && paused && !active && !speaking && callTurn==4){
            phase++;Sample("继续。");
        }else if(phase==41 && kind=="fixture"){
            if(!active || !inCall || callTurn!=5 || !text.Contains("FGO"))throw new Exception("audio resume");
            phase++;Sample("停止。");
        }else if(phase==42 && !active && !speaking && callTurn==6){
            if(!inCall || !connected)throw new Exception("stop should retain call");
            phase++;Hangup();
            if(active || inCall)throw new Exception("final exit");
            Reset();Dock(true);audioTest=false;Update();Snapshot("compact-idle");
            Btn("MiniMic").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        }else if(phase==43 && kind=="call_ready"){
            if(!mini || !inCall || !connected || Btn("MiniMic").Visibility==Visibility.Visible)
                throw new Exception("compact call");
            Snapshot("compact-call");phase++;Sample("在小条里开始");
        }else if(phase==44 && kind=="fixture"){
            if(!mini || !active || !text.Contains("在小条里开始"))throw new Exception("compact first submission");
            phase++;Btn("MiniEnd").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        }else if(phase==45 && kind=="end"){
            if(inCall || !mini || active || Btn("MiniMic").Visibility!=Visibility.Visible)
                throw new Exception("compact shutdown");
            phase++;Reset();Dock(false);Get<CheckBox>("ReadQuestions").IsChecked=false;Microphone();
        }else if(phase==46 && kind=="call_ready"){
            phase++;Sample("协作测试");
        }else if(phase==47 && kind=="end"){
            if(!waiting || !assisting || !watching || !inCall)throw new Exception("handoff unavailable");
            phase++;Snapshot("handoff");Sample("我来点");
        }else if(phase==48 && kind=="call_final"){
            if(!waiting || !assisting || !watching || active)throw new Exception("manual turn");
            phase++;Write(new{op="fixture_handback",id=id});
        }else if(phase==49 && kind=="fixture"){
            if(!text.Contains("协作测试") || !text.Contains("已手动处理") || !active || !inCall || watching)
                throw new Exception("automatic handback");
            phase++;Sample("停止");
        }else if(phase==50 && !active && !speaking && callTurn==3){
            phase++;Reset();Sample("协作测试");
        }else if(phase==51 && kind=="end"){
            if(!watching || !assisting)throw new Exception("spoken handback unavailable");
            phase++;Sample("我已经点好了，你继续。");
        }else if(phase==52 && kind=="fixture"){
            if(!text.Contains("已手动处理") || !active || !inCall || waiting)throw new Exception("spoken handback");
            phase++;Sample("停止");
        }else if(phase==53 && !active && !speaking && callTurn==6){
            phase++;Reset();Sample("协作测试");
        }else if(phase==54 && kind=="end"){
            phase++;Sample("你自己处理");
        }else if(phase==55 && kind=="end"){
            if(!waiting || !assisting || !inCall || Label("Goal").Text!="协作测试")throw new Exception("keep goal");
            phase++;Sample("收起侧栏");
        }else if(phase==56 && kind=="call_final"){
            if(!inCall || !mini || !waiting)throw new Exception("fold by voice");
            Snapshot("compact-help");phase++;Sample("展开侧栏");
        }else if(phase==57 && kind=="call_final"){
            if(!inCall || mini || !waiting)throw new Exception("expand by voice");
            phase++;Sample("挂断");
        }else if(phase==58 && !inCall && !active && !waiting){
            phase++;Reset();Dock(true);
            var field=Get<TextBox>("MiniInput");field.AppendText("测试分支");
            if(input.Text!="测试分支" || !Btn("MiniSend").IsEnabled)throw new Exception("draft sync");
            Snapshot("compact-type");Btn("MiniSend").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        }else if(phase==59 && kind=="end"){
            if(!mini || !waiting || !receipt || Get<WrapPanel>("MiniChoices").Children.Count!=2 ||
                    Get<TextBox>("MiniInput").Text.Length!=0)throw new Exception("compact question");
            Snapshot("compact-choose");phase++;
            if(Get<ScrollViewer>("ReceiptScroll").ScrollableHeight>1)
                throw new Exception("compact choices hidden below fold");
            ((Button)Get<WrapPanel>("MiniChoices").Children[1]).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        }else if(phase==60 && kind=="fixture"){
            if(!mini || !active || waiting || receipt || !text.Contains("我选第2项"))throw new Exception("compact selection");
            if(Get<Grid>("MiniActivity").Visibility!=Visibility.Visible || String.IsNullOrWhiteSpace(Label("MiniTaskTitle").Text)
               || String.IsNullOrWhiteSpace(Label("MiniTaskStep").Text))throw new Exception("compact task title");
            phase++;Snapshot("compact-doing");Stop();
        }else if(phase==61 && kind=="end"){
            phase++;Reset();Dock(true);Microphone();
        }else if(phase==62 && kind=="call_ready"){
            phase++;Sample("在小条里连续说");
        }else if(phase==63 && kind=="fixture"){
            if(!mini || !active || !inCall)throw new Exception("compact continuous call");
            Snapshot("compact-live");phase++;Sample("等一下，改成只读预览");
        }else if(phase==64 && kind=="fixture"){
            if(!mini || !active || !inCall || !text.Contains("改成只读预览"))throw new Exception("compact correction");
            phase++;Hangup();
        }else if(phase==65 && kind=="end"){
            if(!mini || inCall || active)throw new Exception("compact exit");
            Reset();Dock(true);live=true;Update();Snapshot("compact-ready");live=false;Update();
            readInTest=false;Get<CheckBox>("ReadQuestions").IsChecked=true;
            phase++;Microphone();
        }else if(phase==66 && kind=="call_ready"){
            phase++;Sample("本机播报测试");
        }else if(phase==67 && kind=="end"){
            if(!reading || !inCall || active || !receipt || !last.Contains("已开机"))throw new Exception("local result");
            phase++;
        }else if(phase==68 && kind=="read_done"){
            if(reading || !readInTest || !inCall || !mini)throw new Exception("spoken result");
            phase++;Sample("播报完接着做");
        }else if(phase==69 && kind=="fixture"){
            if(!text.Contains("播报完接着做") || !inCall || !active || reading)throw new Exception("continuous after readback");
            phase++;Hangup();
        }else if(phase==70 && kind=="end"){
            if(!mini || inCall || active)throw new Exception("end after readback");
            Reset();Dock(true);Get<CheckBox>("ReadQuestions").IsChecked=false;
            readInTest=false;phase++;Microphone();
        }else if(phase==71 && kind=="call_ready"){
            phase++;Sample("测试分支");
        }else if(phase==72 && kind=="end"){
            if(!waiting || reading)throw new Exception("manual readback");
            phase++;Sample("把选项再说一遍");
        }else if(phase==73 && kind=="read_done"){
            if(!readInTest || !waiting || active || !mini || !inCall)throw new Exception("repeat prompt");
            phase++;Sample("我说的是第二个");
        }else if(phase==74 && kind=="fixture"){
            if(!active || !inCall || !text.Contains("我选第2项"))throw new Exception("choice after repeat");
            phase++;Hangup();
        }else if(phase==75 && kind=="end"){
            if(inCall || active || waiting)throw new Exception("end after repeat");
            Reset();Dock(true);phase++;Microphone();
        }else if(phase==76 && kind=="call_ready"){
            phase++;Sample("分步测试");
        }else if(phase==77 && kind=="end"){
            if(!waiting || !mini || activeChoices.Count!=2)throw new Exception("step options");
            phase++;Sample("做到哪一步了");
        }else if(phase==78 && kind=="brief"){
            if(!text.Contains("3步") || !text.Contains("完成1步") || !waiting)throw new Exception("status readback");
            phase++;Sample("显卡温度是多少");
        }else if(phase==79 && kind=="brief"){
            if(!text.Contains("42") || !waiting || !receipt || activeChoices.Count!=2 ||
                    Get<WrapPanel>("MiniChoices").Children.Count!=2)throw new Exception("preserve choices");
            phase++;Sample("第二个");
        }else if(phase==80 && kind=="fixture"){
            if(!text.Contains("我选第2项") || !text.Contains("分步测试") || !active)throw new Exception("aside lost task");
            phase++;Hangup();
        }else if(phase==81 && kind=="end"){
            if(inCall || active)throw new Exception("end after aside");
            Reset();Dock(true);Get<CheckBox>("ReadQuestions").IsChecked=true;
            phase++;Microphone();
        }else if(phase==82 && kind=="call_ready"){
            phase++;Sample("关闭游戏公告");
        }else if(phase==83 && kind=="fixture"){
            if(!mini || !active || !inCall || waiting || reading)throw new Exception("dismiss not active");
            phase++;
        }else if(phase==84 && kind=="end"){
            if(!mini || active || !inCall || waiting || paused || reading || !text.Contains("已收起公告"))
                throw new Exception("voice dismiss");
            Snapshot("compact-dismissed");phase++;Sample("返回游戏主界面");
        }else if(phase==85 && kind=="fixture"){
            if(!active || !inCall || waiting || reading)throw new Exception("follow-up not active");
            phase++;
        }else if(phase==86 && kind=="end"){
            if(active || !mini || !inCall || waiting || paused || reading || !text.Contains("已回到主界面"))
                throw new Exception("continuous voice");
            phase++;Sample("执行其他任务");
        }else if(phase==87 && kind=="fixture"){
            if(!active || !inCall || !text.Contains("执行其他任务"))throw new Exception("second task");
            phase++;Sample("关闭左上角的关闭按钮");
        }else if(phase==88 && kind=="fixture" && text.Contains("关闭左上角的关闭按钮")){
            if(!active || waiting || !inCall)throw new Exception("interrupt dismiss");
            phase++;
        }else if(phase==89 && kind=="end"){
            if(active || waiting || !inCall || !text.Contains("已收起公告"))throw new Exception("interrupt result");
            Hangup();Reset();Dock(true);phase++;Fill("关闭游戏公告");Submit(false);
        }else if(phase==90 && kind=="fixture"){
            if(inCall || !active || waiting || !text.Contains("关闭游戏公告"))throw new Exception("typed request");
            phase++;
        }else if(phase==91 && kind=="fixture"){
            if(inCall || !active || waiting || reading)throw new Exception("text request");
            phase++;
        }else if(phase==92 && kind=="end"){
            if(active || waiting || paused || !text.Contains("已收起公告"))throw new Exception("text dismiss");
            Reset();Dock(true);phase++;Microphone();
        }else if(phase==93 && kind=="call_ready"){
            phase++;Sample("搜索 Python 文档，然后告诉我版本号");
        }else if(phase==94 && kind=="fixture"){
            if(!active || !mini || !taskCaption.Contains("Python"))throw new Exception("missing task caption");
            Snapshot("compact-progress");phase++;Sample("现在做到哪一步了");
        }else if(phase==95 && kind=="brief"){
            if(!paused || !resumeAfterBrief || !text.Contains("接着做"))throw new Exception("progress interrupted");
            if(Get<Grid>("MiniActivity").Visibility!=Visibility.Visible || !Label("MiniTaskTitle").Text.Contains("Python")
                || !Label("MiniTaskStep").Text.Contains("播报后继续"))throw new Exception("progress title lost");
            if(Duration(TimeSpan.FromHours(25))!="25:00:00")throw new Exception("task clock rollover");
            phase++;
        }else if(phase==96 && kind=="fixture"){
            if(!active || !mini || !inCall || !taskCaption.Contains("Python") || text.Contains("做到哪一步"))
                throw new Exception("progress did not resume goal");
            phase++;Sample("现在做到哪一步了");
        }else if(phase==97 && kind=="brief"){
            if(!Briefing())throw new Exception("missing second progress report");
            // Replace the fixture's normal completion with a cancellation that
            // arrives just before the interrupt. Keep the real worker turn.
            phase++;narration++;
            CallEvent(new Dict{{"id",callId},{"stage","read_done"},{"turn",callTurn+1},{"serial",narration},{"ok",false}});
            Sample("播报回声");
        }else if(phase==98 && kind=="call_start"){
            phase++;
            CallEvent(new Dict{{"id",callId},{"stage","echo"},{"turn",callTurn}});
            if(!active || paused || speaking)throw new Exception("echo stalled progress");
        }else if(phase==99 && kind=="fixture"){
            if(!active || !inCall || !text.Contains("Python") || text.Contains("播报回声"))
                throw new Exception("echo replaced task");
            phase++;Sample("现在做到哪一步了");
        }else if(phase==100 && kind=="brief"){
            if(!Briefing())throw new Exception("missing progress before editing");
            CallEvent(new Dict{{"id",callId},{"stage","start"},{"turn",callTurn+1}});
            input.Text="修改要求";input.Clear();
            CallEvent(new Dict{{"id",callId},{"stage","echo"},{"turn",callTurn}});
            if(active || !paused || speaking)throw new Exception("echo resumed after editing");
            Hangup();
            if(active || waiting || paused || inCall)throw new Exception("unexpected resume");
            FinishTest("ok");
        }
    }
    void PlaySample(string name){
        if(test && inCall && audioTest)Write(new{op="call_audio",call=callId,name=name});
        else if(test && inCall){
            if(name=="simulation")Sample("打开悠悠模拟器","打开悠悠");
            if(name=="callqa")Sample("第二个","第二");
            if(name=="gg")Sample("打开MuMu模拟器，启动 FGO","打开MuMu模拟器");
            if(name=="testzh")Sample("暂停");
        }
    }
    void Sample(string text,string partial=null){
        if(test && inCall)Write(new{op="call_sample",call=callId,text=text,partial=partial});
    }
    [STAThread] static void Main(string[] args){
        bool test=args.Length>0 && args[0]=="--check";
        try{
            if(Root==null){
                if(!test)MessageBox.Show("找不到完整的安装目录，请重新运行 CueTern 安装器。","CueTern");
                Environment.ExitCode=2;return;
            }
            if(test)Directory.CreateDirectory(QA);
            bool first;
            using(var single=new Mutex(true,test?null:@"Local\CueTern.CueTernPanel",out first)){
                if(!first && !test){
                    foreach(var p in Process.GetProcessesByName(Process.GetCurrentProcess().ProcessName)){
                        if(p.Id!=Process.GetCurrentProcess().Id && p.MainWindowTitle=="CueTern · 侧边助手")
                            PostMessage(p.MainWindowHandle,0x8041,IntPtr.Zero,IntPtr.Zero);
                    }
                    return;
                }
                var app=new Application();
                GlassTheme.Load(test?(bool?)(Array.IndexOf(args,"--dark")>=0):null);
                var panel=new PanelApp(test,!test && Array.IndexOf(args,"--full")<0);
                app.Run(panel.w);
                GC.KeepAlive(single);
            }
        }catch(Exception ex){
            if(test && Root!=null)File.WriteAllText(QA+"result.txt",ex.ToString());
            else MessageBox.Show("启动失败，请检查 CueTern 安装目录。\n"+ex.Message,"CueTern");
            Environment.ExitCode=3;
        }
    }
}
