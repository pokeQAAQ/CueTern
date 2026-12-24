// Private, read-only per-session helper.  No file or network access.
using System;
using System.Collections.Generic;
using System.Text;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Automation;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.WindowsRuntime;
using Windows.Globalization;
using Windows.Graphics.Imaging;
using Windows.Media.Ocr;
using Dict=System.Collections.Generic.Dictionary<string,object>;

class Locate {
    [DllImport("user32.dll")] static extern bool SetProcessDpiAwarenessContext(IntPtr value);
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    static readonly JavaScriptSerializer json=new JavaScriptSerializer{MaxJsonLength=4194304};
    static readonly Dictionary<string,OcrEngine> engines=new Dictionary<string,OcrEngine>();
    static string RuntimeKey(AutomationElement node){
        try{return String.Join(".",node.GetRuntimeId());}
        catch(Exception){return "";}
    }
    static bool SearchRole(AutomationElement node){
        try{
            var role=AutomationProperty.LookupById(30101); // UIA_AriaRolePropertyId
            if(role!=null && String.Equals(node.GetCurrentPropertyValue(role) as string,"searchbox",
                                          StringComparison.OrdinalIgnoreCase))return true;
            var type=node.Current.LocalizedControlType;
            return type=="搜索框" || type=="搜索栏" || type=="search box";
        }catch(Exception){return false;}
    }
    static bool BelongsTo(AutomationElement node,IntPtr h){
        var root=AutomationElement.FromHandle(h);
        for(int i=0;i<45 && node!=null;i++){
            if(Automation.Compare(node,root))return true;
            node=TreeWalker.ControlViewWalker.GetParent(node);
        }
        return false;
    }
    static bool InBrowserToolbar(AutomationElement node,IntPtr h){
        if(h==IntPtr.Zero || GetForegroundWindow()!=h)return false;
        var root=AutomationElement.FromHandle(h);
        if(root.Current.ClassName!="Chrome_WidgetWin_1" || node.Current.ProcessId!=root.Current.ProcessId)return false;
        bool toolbar=false;
        for(int i=0;i<22 && node!=null;i++){
            if(Automation.Compare(node,root))return toolbar;
            var type=node.Current.ControlType;
            if(type==ControlType.Document)return false;
            if(type==ControlType.ToolBar)toolbar=true;
            node=TreeWalker.ControlViewWalker.GetParent(node);
        }
        return false;
    }
    // Only expose discrete switch/selection state for a control already
    // matched by name or under the pointer. Never read its value or text.
    static string Mark(AutomationElement node,ControlType type){
        try{
            if(type==ControlType.CheckBox || type==ControlType.Button || type==ControlType.MenuItem){
                var toggle=node.GetCurrentPropertyValue(TogglePattern.ToggleStateProperty,true);
                if(toggle is ToggleState){
                    var value=(ToggleState)toggle;
                    return value==ToggleState.On?"on":value==ToggleState.Off?"off":"mixed";
                }
            }
            if(type==ControlType.RadioButton || type==ControlType.TabItem || type==ControlType.ListItem){
                var selected=node.GetCurrentPropertyValue(SelectionItemPattern.IsSelectedProperty,true);
                if(selected is bool)return (bool)selected?"selected":"unselected";
            }
        }catch(ElementNotAvailableException){}catch(InvalidOperationException){}catch(COMException){}
        return "";
    }
    static List<object> Probe(int x,int y,bool focus){
        var items=new List<object>();
        var node=focus?AutomationElement.FocusedElement:AutomationElement.FromPoint(new Point(x,y));
        for(int n=0;n<4 && node!=null;n++){
            var el=node.Current;
            if(el.IsOffscreen)break;
            var type=el.ControlType.ProgrammaticName.Replace("ControlType.","");
            if(type=="Window" || type=="Pane" || type=="Document")break;
            var rect=el.BoundingRectangle;
            if(!rect.IsEmpty && rect.Width>=3 && rect.Height>=3 && rect.Width<2000 && rect.Height<1200){
                var secure=el.IsPassword;
                var label=secure?"":el.Name??"";
                if(label.Length>96)label="";
                bool edit=!secure && (type=="Edit" || type=="ComboBox");
                bool toolbar=edit && InBrowserToolbar(node,GetForegroundWindow());
                items.Add(new{role=type,name=label,aid=secure?"":el.AutomationId,enabled=el.IsEnabled,secure=secure,toolbar=toolbar,pid=el.ProcessId,
                              runtime=!secure && (!focus || el.HasKeyboardFocus)?RuntimeKey(node):"",
                              searchRole=edit && SearchRole(node),state=secure?"":Mark(node,el.ControlType),
                              x=rect.X,y=rect.Y,w=rect.Width,h=rect.Height});
                if(focus || secure)break;
            }
            node=TreeWalker.ControlViewWalker.GetParent(node);
        }
        return items;
    }
    // Look up matching controls in the intended foreground window only.
    // Never request ValuePattern, private text or other applications' trees.
    static List<object> Find(Dict r){
        var result=new List<object>();
        var h=new IntPtr(Convert.ToInt64(r["hwnd"]));
        if(h==IntPtr.Zero || h!=GetForegroundWindow())return result;
        var root=AutomationElement.FromHandle(h);
        var rules=new List<Condition>();
        if((bool)r["edit"]){
            rules.Add(new PropertyCondition(AutomationElement.ControlTypeProperty,ControlType.Edit));
            rules.Add(new PropertyCondition(AutomationElement.ControlTypeProperty,ControlType.ComboBox));
        }else{
            foreach(object label in (System.Collections.IEnumerable)r["names"]){
                string s=Convert.ToString(label);
                if(s.Length>=1 && s.Length<=60 && rules.Count<8)
                    rules.Add(new PropertyCondition(AutomationElement.NameProperty,s,PropertyConditionFlags.IgnoreCase));
            }
        }
        if(rules.Count==0 || root==null)return result;
        var bounds=root.Current.BoundingRectangle;
        var byName=rules.Count==1?rules[0]:(Condition)new OrCondition(rules.ToArray());
        var nodes=root.FindAll(TreeScope.Descendants,new AndCondition(byName,
            new PropertyCondition(AutomationElement.IsOffscreenProperty,false),
            new PropertyCondition(AutomationElement.IsPasswordProperty,false)));
        if(h!=GetForegroundWindow())return result;
        foreach(AutomationElement n in nodes){
            if(result.Count>=48)break;
            try{
                var e=n.Current;
                if(e.IsPassword || e.IsOffscreen)continue;
                var rect=e.BoundingRectangle;
                bool field=r.ContainsKey("fields") && (bool)r["fields"] && e.ControlType==ControlType.Edit;
                if(rect.IsEmpty || rect.Width<4 || rect.Height<4 || rect.Width>3600 || rect.Height>(field?640:180))continue;
                if(field && e.ProcessId!=root.Current.ProcessId)continue;
                // Some WPF ScrollViewers return IsOffscreen=false even for a
                // row many screens below their clip. Require the physical
                // center to be in this window and within its scroll parents.
                var center=new Point(rect.X+rect.Width*.5,rect.Y+rect.Height*.5);
                if(!bounds.Contains(center))continue;
                var ancestor=n;
                bool clipped=false;
                bool proof=r.ContainsKey("proof") && (bool)r["proof"];
                bool topLevel=false;
                bool history=false;
                bool body=proof && r.ContainsKey("body") && e.Name==Convert.ToString(r["body"]);
                for(int level=0;level<24;level++){
                    ancestor=TreeWalker.ControlViewWalker.GetParent(ancestor);
                    if(ancestor==null)break;
                    if(Automation.Compare(root,ancestor)){topLevel=true;break;}
                    if(proof){
                        var kind=ancestor.Current.ControlType;
                        if(body && (kind==ControlType.List || kind==ControlType.ListItem || kind==ControlType.DataItem)){
                            history=true;
                        }else if(kind==ControlType.List || kind==ControlType.ListItem || kind==ControlType.DataItem ||
                           kind==ControlType.Tree || kind==ControlType.TreeItem || kind==ControlType.Edit ||
                           kind==ControlType.Document || kind==ControlType.Menu || kind==ControlType.MenuItem ||
                           kind==ControlType.Button || kind==ControlType.ComboBox){clipped=true;break;}
                    }
                    if(!(bool)ancestor.GetCurrentPropertyValue(AutomationElement.IsScrollPatternAvailableProperty))continue;
                    var box=ancestor.Current.BoundingRectangle;
                    if(!box.IsEmpty && !box.Contains(center)){clipped=true;break;}
                }
                if(clipped || (proof && (!topLevel || e.ProcessId!=root.Current.ProcessId)))continue;
                var name=e.Name??"";
                var aid=e.AutomationId??"";
                result.Add(new{role=e.ControlType.ProgrammaticName.Replace("ControlType.",""),
                    pid=e.ProcessId,runtime=RuntimeKey(n),state=Mark(n,e.ControlType),
                    toolbar=field && InBrowserToolbar(n,h),searchRole=field && SearchRole(n),
                    name=name.Length<=96?name:"",aid=aid.Length<=96?aid:"",secure=false,
                    proof=proof && topLevel && !history,history=history && topLevel,
                    enabled=e.IsEnabled,x=rect.X,y=rect.Y,w=rect.Width,h=rect.Height});
            }catch(ElementNotAvailableException){}
        }
        return h==GetForegroundWindow()?result:new List<object>();
    }
    // Only observe the scrolling ancestors at a visible point. Never invoke a
    // pattern here. The worker posts the wheel through its usual input guard.
    static List<object> ScrollInfo(Dict r){
        var result=new List<object>();
        var hwnd=new IntPtr(Convert.ToInt64(r["hwnd"]));
        if(hwnd==IntPtr.Zero || hwnd!=GetForegroundWindow())return result;
        var root=AutomationElement.FromHandle(hwnd);
        var pt=new Point(Convert.ToInt32(r["x"]),Convert.ToInt32(r["y"]));
        var node=AutomationElement.FromPoint(pt);
        for(int i=0;node!=null && i<35;i++,node=TreeWalker.ControlViewWalker.GetParent(node)){
            if(hwnd!=GetForegroundWindow())break;
            var e=node.Current;
            if(e.IsPassword || e.ControlType==ControlType.Spinner || e.ControlType==ControlType.Slider ||
               e.ControlType==ControlType.ComboBox)
                return new List<object>{new{blocked=true}};
            object pattern;
            if(e.IsEnabled && !e.IsOffscreen && node.TryGetCurrentPattern(ScrollPattern.Pattern,out pattern)){
                var scroll=((ScrollPattern)pattern).Current;
                var rect=e.BoundingRectangle;
                if(scroll.VerticallyScrollable && rect.Contains(pt) && rect.Height>=70 && rect.Width>=100 &&
                   scroll.VerticalScrollPercent>=0 && scroll.VerticalScrollPercent<=100){
                    result.Add(new{runtime=RuntimeKey(node),percent=scroll.VerticalScrollPercent,
                        view=scroll.VerticalViewSize,x=rect.X,y=rect.Y,w=rect.Width,h=rect.Height});
                }
            }
            if(Automation.Compare(node,root) && hwnd==GetForegroundWindow())return result;
        }
        return new List<object>();
    }
    // Only report equality for a search query we have just typed. Never return
    // field text, and decline protected fields, different windows and addresses.
    static List<object> SameQuery(Dict r){
        var h=new IntPtr(Convert.ToInt64(r["hwnd"]));
        var result=new List<object>();
        string query=(string)r["query"];
        if(h==IntPtr.Zero || h!=GetForegroundWindow() || query.Length<1 || query.Length>90)return result;
        var node=AutomationElement.FocusedElement;
        if(node==null)return result;
        var e=node.Current;
        if(!e.IsEnabled || e.IsOffscreen || e.IsPassword || !e.HasKeyboardFocus ||
             (e.ControlType!=ControlType.Edit && e.ControlType!=ControlType.ComboBox))return result;
        string desc=(e.Name+" "+e.AutomationId).Replace(" ","").ToLowerInvariant();
        bool toolbar=(string)r["op"]=="sameQuery";
        if(toolbar){
            if(!InBrowserToolbar(node,h))return result;
            if(!(desc.Contains("地址栏") || desc.Contains("地址和搜索") || desc.Contains("输入网址") ||
                desc.Contains("addressandsearch") || desc.Contains("addressbar") || desc.Contains("omnibox")))return result;
        }else{
            string expected=(string)r["runtime"];
            if(String.IsNullOrWhiteSpace(expected) || expected!=RuntimeKey(node) || !BelongsTo(node,h))return result;
            if(!(desc.Contains("搜索") || desc.Contains("查找") || desc.Contains("search") ||
                 desc.Contains("findbox") || desc.Contains("findtext") || desc.Contains("findinpage")))return result;
        }
        object pattern;
        if(node.TryGetCurrentPattern(ValuePattern.Pattern,out pattern)){
            string val=((ValuePattern)pattern).Current.Value.Trim();
            if(toolbar && val.StartsWith("?"))val=val.Substring(1).TrimStart();
            if(h==GetForegroundWindow() && val==query && Automation.Compare(node,AutomationElement.FocusedElement))
                result.Add(true);
        }
        return result;
    }
    // A short-lived reference to one foreground editor. No Name, Value,
    // document contents or selection crosses the pipe in the response.
    sealed class Editor {
        public IntPtr Hwnd;
        public int Pid;
        public string Runtime;
        public AutomationElement Node;
        public readonly string Token=Guid.NewGuid().ToString("N");
        public readonly System.Diagnostics.Stopwatch Age=System.Diagnostics.Stopwatch.StartNew();
    }
    static Editor editor;
    static bool SameEditor(Editor field,AutomationElement node){
        if(node==null || field.Age.ElapsedMilliseconds>=30000 || GetForegroundWindow()!=field.Hwnd)return false;
        var e=node.Current;
        var type=e.ControlType;
        if(type!=ControlType.Edit && type!=ControlType.ComboBox && type!=ControlType.Document)return false;
        object password=node.GetCurrentPropertyValue(AutomationElement.IsPasswordProperty,true);
        if(!(password is bool) || (bool)password || !e.IsEnabled || e.IsOffscreen ||
           !e.HasKeyboardFocus || !e.IsKeyboardFocusable || e.ProcessId!=field.Pid ||
           !Automation.Compare(node,field.Node) || RuntimeKey(node)!=field.Runtime)return false;
        return BelongsTo(node,field.Hwnd) && GetForegroundWindow()==field.Hwnd;
    }
    static List<object> FieldProof(Dict r,bool compare){
        var result=new List<object>();
        Editor field=editor;
        // Any error, focus loss or stale request invalidates this binding.
        // Only a successful observation may keep it for another read.
        editor=null;
        try{
            var hwnd=new IntPtr(Convert.ToInt64(r["hwnd"]));
            if(hwnd==IntPtr.Zero || hwnd!=GetForegroundWindow())return result;
            var node=AutomationElement.FocusedElement;
            if(node==null)return result;
            string expected=null;
            if(compare){
                if(field==null || field.Hwnd!=hwnd || (string)r["token"]!=field.Token ||
                   (string)r["runtime"]!=field.Runtime || Convert.ToInt32(r["pid"])!=field.Pid)return result;
                expected=r["expected"] as string;
                if(expected==null || expected.Length>4000 || expected.IndexOf('\0')>=0)return result;
            }else{
                field=new Editor{Hwnd=hwnd,Node=node,Runtime=RuntimeKey(node),Pid=node.Current.ProcessId};
                if(String.IsNullOrEmpty(field.Runtime) || field.Pid<=0)return result;
            }
            if(!SameEditor(field,node))return result;
            object pattern;
            string value=null;
            if(node.TryGetCurrentPattern(ValuePattern.Pattern,out pattern)){
                var current=((ValuePattern)pattern).Current;
                if(current.IsReadOnly)return result;
                if(compare)value=current.Value;
            }else if(node.TryGetCurrentPattern(TextPattern.Pattern,out pattern)){
                // Rich editors may expose TextPattern alone. A web document
                // without affirmative evidence of editability is not a field.
                var range=((TextPattern)pattern).DocumentRange;
                object readOnly=range.GetAttributeValue(TextPattern.IsReadOnlyAttribute);
                if(!(readOnly is bool) || (bool)readOnly)return result;
                if(compare)value=range.GetText(expected.Length+1);
            }else return result;
            if(!SameEditor(field,AutomationElement.FocusedElement))return result;
            if(compare){
                if(value==null)return result;
                result.Add(String.Equals(value,expected,StringComparison.Ordinal));
            }else result.Add(new{pid=field.Pid,runtime=field.Runtime,token=field.Token});
            editor=field;
        }catch(Exception){return new List<object>();}
        return result;
    }
    static List<object> Read(Dict req){
        var lines=new List<object>();
        var lang=(string)req["lang"];
        if(!engines.ContainsKey(lang))engines[lang]=OcrEngine.TryCreateFromLanguage(new Language(lang));
        var engine=engines[lang];
        if(engine==null)return lines;
        int w=Convert.ToInt32(req["w"]),h=Convert.ToInt32(req["h"]);
        byte[] bytes=Convert.FromBase64String((string)req["raw"]);
        if(w<=0 || h<=0 || w>1200 || h>850 || bytes.Length!=w*h*4)return lines;
        using(var image=SoftwareBitmap.CreateCopyFromBuffer(bytes.AsBuffer(),BitmapPixelFormat.Bgra8,w,h,BitmapAlphaMode.Ignore)){
            var result=engine.RecognizeAsync(image).AsTask().GetAwaiter().GetResult();
            // WinRT returns deskewed word boxes. Map each line's endpoints
            // clockwise about the image center, keeping the unrotated gaps
            // for word grouping. A full window and a crop can differ here.
            double angle=(result.TextAngle??0.0)*Math.PI/180.0;
            double cos=Math.Cos(angle),sin=Math.Sin(angle);
            double cx=w*.5,cy=h*.5;
            foreach(var line in result.Lines){
                var words=new List<object>();
                foreach(var word in line.Words){
                    var r=word.BoundingRect;
                    double dx=r.X-cx,dy=r.Y+r.Height*.5-cy;
                    double lx=cx+cos*dx-sin*dy,ly=cy+sin*dx+cos*dy;
                    words.Add(new{label=word.Text,x=r.X,y=r.Y,w=r.Width,h=r.Height,
                                  lx=lx,ly=ly,rx=lx+r.Width*cos,ry=ly+r.Width*sin});
                }
                lines.Add(words);
            }
        }
        return lines;
    }
    [MTAThread] static void Main(){
        SetProcessDpiAwarenessContext(new IntPtr(-4));
        Console.InputEncoding=new UTF8Encoding(false);
        Console.OutputEncoding=new UTF8Encoding(false);
        string line;
        while((line=Console.ReadLine())!=null){
            try{
                var r=json.Deserialize<Dict>(line);
                string op=(string)r["op"];
                object response=op=="fieldFocus" || op=="sameField"?FieldProof(r,op=="sameField"):
                    op=="ocr"?Read(r):op=="find"?Find(r):op=="scrollInfo"?ScrollInfo(r):op=="sameQuery" || op=="sameSearch"?SameQuery(r):
                    Probe((int)r["x"],(int)r["y"],op=="focus");
                Console.WriteLine(json.Serialize(response));
            }catch(Exception e){Console.WriteLine(json.Serialize(new{error=e.GetType().Name}));}
        }
    }
}
