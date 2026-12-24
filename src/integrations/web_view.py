"""Observe and move within one owned document, including nested scrolling lists.

All scripts are constants in a separate JS world. Requests contain data only.
Element identities are scoped to one document and revalidated before use.
"""
import asyncio
from dataclasses import dataclass
import re
from urllib.parse import unquote,urlsplit

from web_session import PageChanged, WebError, public_url
from motion import Motion


# Keep identities in a WeakMap, without changing the site's DOM. Do not read
# field values, hidden nodes, the clipboard, storage, or embedded documents.
_VIEW=r"""function(req) {
 if(document.visibilityState!=='visible' || !document.body) return null;
 const url=location.href;
 if(url.length>2048 || (req.url && req.url!==url)) return null;
 const memory=globalThis.__cueView || (globalThis.__cueView={nodes:new WeakMap(),serial:0});
 const id=e=>{
   if(!memory.nodes.has(e)) memory.nodes.set(e,++memory.serial);
   return memory.nodes.get(e);
 };
 const norm=t=>(t||'').replace(/\s+/g,' ').trim();
 const compact=t=>norm(t).toLowerCase().replace(/\s+/g,'');
 const viewport=el=>{
   const r=el.getBoundingClientRect();
   const x=Math.max(r.left,0),y=Math.max(r.top,0);
   return {x,y,w:Math.min(innerWidth,r.right)-x,h:Math.min(innerHeight,r.bottom)-y};
 };
 const visible=(el,r)=>{
   const l=Math.max(0,r.left),t=Math.max(0,r.top),w=Math.min(r.right,innerWidth)-l,h=Math.min(r.bottom,innerHeight)-t;
   if(w<1 || h<1) return null;
   const p=getComputedStyle(el);
   if(p.visibility!=='visible' || p.opacity==='0' || !el.getClientRects().length) return null;
   for(const frac of [.5,.22,.78]){
     const x=Math.floor(l+w*frac), y=Math.floor(t+h*.5), top=document.elementFromPoint(x,y);
     if(top && (el===top || el.contains(top))) return [x,y];
   }
   return null;
 };
 const main=document.scrollingElement;
 function regions(){
   const options=[];
   const seen=new Set();
   const include=el=>{
     if(!el || seen.has(el) || el===document.body && main!==el) return;
     seen.add(el);
     if(el===main){
       const room=el.scrollHeight-el.clientHeight;
       if(room>2) options.push([el,innerWidth*innerHeight*.39]);
       return;
     }
     if(el.clientHeight<68 || el.clientWidth<110 || el.scrollHeight<=el.clientHeight+2 ||
         el.closest('form,[contenteditable=true],textarea,select,input,[aria-hidden=true]')) return;
     const r=viewport(el);
     if(r.w<100 || r.h<56 || !/^(auto|scroll|overlay)$/.test(getComputedStyle(el).overflowY) ||
         !visible(el,el.getBoundingClientRect())) return;
     const center=(r.x<innerWidth*.5 && r.x+r.w>innerWidth*.5)?1.65:1;
     options.push([el,r.w*r.h*center]);
   };
   include(main);
   for(const x of [.5,.28,.72,.12,.88]) for(const y of [.5,.3,.7,.86]){
     let node=document.elementFromPoint(x*innerWidth,y*innerHeight);
     for(let i=0;node&&i<22;i++,node=node.parentElement) include(node);
   }
   const special=document.querySelectorAll('main,[role=main],[role=feed],[role=list],[role=grid],[role=listbox],section,article,dialog[open]');
   for(let i=0;i<Math.min(special.length,160);i++) include(special[i]);
   return options.sort((a,b)=>b[1]-a[1]).slice(0,5).map(([e])=>[id(e),e]);
 }
 const state=([key,e])=>[key,Math.round(e.scrollTop),Math.round(e.scrollHeight-e.clientHeight),e.clientHeight];
 if(req.op==='scroll'){
   const roots=regions();
   const pair=req.root?roots.find(([k])=>k===req.root):roots[0];
   if(!pair) return {missing:true};
   const [key,e]=pair, before=state(pair);
   const distance=Math.max(30,Math.round(before[3]*(req.small?.24:.72)));
   const y={up:before[1]-distance,down:before[1]+distance,start:0,end:before[2],restore:req.offset}[req.dir];
   if(!Number.isFinite(y)) return null;
   e.scrollTo({top:y,behavior:'instant'});
   return {before,after:state(pair)};
 }
 const hidden='script,style,noscript,template,select,textarea,input,[contenteditable]:not([contenteditable=false]),[aria-hidden=true],[hidden],[inert]';
 const interactive='a[href],button,[role=button],[role=tab],summary,[role=link]';
 const label=el=>norm(el.innerText || el.getAttribute('aria-label') || el.title ||
                      el.querySelector('img[alt]')?.alt);
 const control=el=>{
   if(el.closest(hidden+',form,[disabled],[aria-disabled=true],[download],.b_ad,[data-ad-slot]') ||
       el.hasAttribute('form') || el.hasAttribute('formaction') || el.hasAttribute('ping') || el.form) return null;
   const name=label(el), href=el.tagName==='A'?el.href:'';
   if(!name || name.length>150 || typeof href!=='string' || href.length>2048) return null;
   const kind=href?'link':el.tagName==='SUMMARY'?'summary':el.getAttribute('role')==='tab'?'tab':'button';
   return {id:id(el),label:name,href,kind};
 };
 function hit(el){
   for(const r of el.getClientRects()){
     const xy=visible(el,r);
     if(xy) return xy;
   }
   return null;
 }
 function show(el){
   if(!hit(el)) el.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'});
   return hit(el);
 }
 const controls=document.querySelectorAll(interactive);
 const isBing=/^(cn\.|www\.)?bing\.com$/.test(location.hostname) && location.pathname==='/search';
 const eligible=e=>!isBing || e.matches('#b_results li.b_algo h2 a[href]');
 if(req.op==='locate' || req.op==='verify' || req.op==='press'){
   const items=new Map();
   for(let i=0;i<Math.min(controls.length,6500);i++){
     const el=controls[i];
     if(!eligible(el) || (req.id && id(el)!==req.id) || !el.getClientRects().length) continue;
     const c=control(el);
     if(!c || (req.href && c.href!==req.href) ||
         (req.label && compact(c.label)!==compact(req.label)) || (req.kind && c.kind!==req.kind)) continue;
     if(getComputedStyle(el).visibility!=='visible' || getComputedStyle(el).opacity==='0') continue;
     const k=c.href || c.id;
     if(!items.has(k) || hit(el)) items.set(k,[c,el]);
     if(items.size>1) return {ambiguous:true};
   }
   if(!items.size) return {missing:true};
   const [c,el]=[...items.values()][0];
   const xy=req.op==='locate'?show(el):hit(el);
   if(!xy || !el.isConnected) return {missing:true};
   // Click in the same JS task that verified the *same* connected element.
   // An intervening render cannot retarget a coordinate to a different node.
   if(req.op==='press'){
     if(c.href || !req.id || req.label!==c.label || req.kind!==c.kind || !(el instanceof HTMLElement)) return null;
     el.click();
   }
   return c;
 }
 const lines=[],actions=[];
 if(req.op==='view'){
   for(let i=0;i<Math.min(controls.length,6500) && actions.length<55;i++){
     const el=controls[i];
     if(!eligible(el) || !hit(el)) continue;
     const c=control(el);
     if(c) actions.push(c);
   }
 }
 const find=req.op==='find';
 const scope=(find && document.querySelector('#search-results')) || document.querySelector('main,[role=main],article') || document.body;
 const needle=(req.term||'').toLowerCase();
 let size=0;
 for(const root of new Set([scope,document.body])){
   const walk=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);
   for(let n=walk.nextNode(),i=0;n && i<(find?45000:18000);n=walk.nextNode(),i++){
     const e=n.parentElement;
     if(!e || !n.data.trim() || n.data.length>80000 || e.closest(hidden+',form')) continue;
     if(root!==scope && scope.contains(e)) continue;
     const index=find?n.data.toLowerCase().indexOf(needle):0;
     if(index<0 || !e.getClientRects().length || getComputedStyle(e).visibility!=='visible') continue;
     const range=new Range();
     if(find){
       range.setStart(n,index);
       range.setEnd(n,Math.min(n.data.length,index+needle.length));
       if(range.toString().toLowerCase()!==needle || !range.getClientRects().length) continue;
       if(!visible(e,range.getBoundingClientRect())){
         e.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'});
         const r=range.getBoundingClientRect();
         if(!visible(e,r)){
           const pair=regions().find(([,el])=>el.contains(e));
           if(pair){
             const el=pair[1], top=el===main?0:el.getBoundingClientRect().top;
             el.scrollBy({top:r.top-top-el.clientHeight*.42,behavior:'instant'});
           }
         }
       }
       if(!visible(e,range.getBoundingClientRect())) continue;
       const sel=window.getSelection();
       if(!sel) return {found:false};
       sel.removeAllRanges();
       sel.addRange(range);
       return {found:sel.toString().toLowerCase()===needle};
     }
     if(size>=2200 || lines.length>=65) break;
     const box=viewport(e);
     if(box.h<1 || box.w<1 || e.closest(interactive)) continue;
     range.selectNodeContents(n);
     const r=range.getBoundingClientRect();
     if(!visible(e,r)) continue;
     // A long paragraph can span multiple screens. Only include the part
     // with a displayed rectangle, never the entire document's text.
     let line='';
     if(r.top>=0 && r.bottom<=innerHeight && n.length<=300 && visible(e,r)) line=norm(n.data);
     else {
       for(let j=0;j<Math.min(n.length,7000) && line.length<270;j+=32){
         range.setStart(n,j);
         range.setEnd(n,Math.min(j+32,n.length));
         if(visible(e,range.getBoundingClientRect())) line+=n.data.slice(j,j+32);
       }
       line=norm(line);
     }
     if(line && !lines.includes(line)) { lines.push(line); size+=line.length; }
   }
 }
 if(find) return {found:false};
 return {url,title:norm(document.title).slice(0,120),lines,actions,roots:regions().map(state),
         canvas:[...document.querySelectorAll('canvas')].some(e=>hit(e) && e.clientWidth>180 && e.clientHeight>120),
         privateField:[...document.querySelectorAll('input[type=password],input[type=file],input[autocomplete=one-time-code]')].some(e=>!!hit(e))};
}"""


@dataclass(frozen=True)
class Control:
    id:int
    label:str
    href:str
    kind:str

    def key(self):
        return self.href or (self.kind,self.label)


@dataclass(frozen=True)
class View:
    url:str
    document:str
    title:str
    lines:tuple
    controls:tuple
    roots:tuple
    canvas:bool=False
    private:bool=False

    @property
    def host(self):
        return urlsplit(self.url).hostname

    @property
    def signature(self):
        return (self.url,self.lines[:14],tuple(c.key() for c in self.controls[:20]),self.roots)

    def room(self,direction="down"):
        return [k for k,y,limit,h in self.roots if (y<limit-1 if direction=="down" else y>1)]


class Stale(WebError):
    """No action was sent. Read the current view and choose again."""


class Ambiguous(WebError):
    pass


# Additional checks for *model-selected* destinations. A provider never gets
# to return an URL or select a form, account action or system command.
_FORBIDDEN=re.compile(
    r"付款|充值|支付|下单|购买|结算|删除|清空|移除|提交|发送|分享|转账|订阅|登[录入]|注册|"
    r"授权|许可协议|隐私政策|同意|接受|允许|验证|密码|卸载|安装|下载|上传|导入|抽奖|抽卡|广告|"
    r"多人|匹配对战|排行榜|在线对战|对战平台|战网|博彩|赌博|绑定|报[名到]|开通|更新软件|"
    r"\b(?:order now|subscribe|buy|purchase|checkout|delete|pay|login|logout|sign[ -]?(?:in|out|up)|"
    r"register|accept|agree|upload|download|install|consent|authorize|multiplayer|leaderboard|casino)\b",re.I)
_SENSITIVE_PATH=re.compile(
    r"(?:^|[/?.&=_#-])(?:delete|remove|save|sign[-_]?out|logout|login|register|signup|oauth|auth|authorize|"
    r"unsubscribe|subscribe|download|checkout|buy|purchase|pay|payment|transfer|install|send|submit|"
    r"token|secret|sessionid|api[-_]?key|password|callback|redirect|aclick)(?:$|[/?.&=_#-])",re.I)
_BUTTON=re.compile(
    r"(?:展开|显示|查看|加载|阅读|了解|浏览|查看更多|更多|其他|下一页|上一页|下一步|继续阅读|下一个|上一个|目录|"
    r"详细信息|详情|返回|跳过介绍|筛选|排序|下一屏|下一张|下一条|菜单|开始阅读|继续浏览)(?:全部|内容|介绍|详情|说明|信息|数据|更多|选项|结果|记录|文章|文本|列表|目录|页面|[ ·…>›»▼→.]+)*|"
    r"(?:show|read|load|learn|view|see|explore|expand)(?: more| all| details| data| results| information| options| list| menu)*|"
    r"more|continue reading|details|overview|next(?: page)?|previous(?: page)?|menu|contents|back|[›»→]+",re.I)
_PLAY=re.compile(r"(?:开始|进入|继续|启动|新建|新|单人|单机|人机|立即|直接|在线)*(?:游戏|游玩|试玩|开局|玩一局|开始|遭遇战)|"
                 r"(?:start|play|launch|new game|single[ -]?player|skirmish)(?: now| beta| game| offline| single player)?[! ]*",re.I)


def safe_link(url):
    from web_pages import navigable
    if not navigable(url):
        return False
    p=urlsplit(url)
    dest=unquote(unquote(p.path+"?"+p.query+"#"+p.fragment))
    return not (_SENSITIVE_PATH.search(dest) or _FORBIDDEN.search(dest)
                or re.search(r"\.(?:pdf|msix|docx?|pptx?|xlsx?|mp[34]|wav|ogg|mkv|avi|torrent|tgz|gz|tar|cab)(?:[?#]|$)",dest,re.I))


def allowed(item,*,play=False,explicit=""):
    if not item.label or _FORBIDDEN.search(item.label) or len(item.label)>150:
        return False
    if item.href:
        return item.kind=="link" and safe_link(item.href)
    if item.kind not in ("tab","summary","button") or not item.id:
        return False
    if _PLAY.fullmatch(item.label):
        return play
    return bool(item.kind in ("tab","summary") or _BUTTON.fullmatch(item.label)
                or (explicit and item.label.casefold()==explicit.casefold()))


async def request(browser,check,op,**fields):
    check()
    data=await browser.read(_VIEW,argument={"op":op,**fields})
    check()
    if data is None:
        raise PageChanged("页面已切换，正在丢弃旧的页面位置。")
    return data


async def observe(browser,check):
    data=await request(browser,check,"view")
    if not public_url(data["url"]):
        raise PageChanged("网页地址已变化。")
    return View(data["url"],browser.document,data["title"],tuple(data["lines"]),
                tuple(Control(**row) for row in data["actions"]),tuple(map(tuple,data["roots"])),
                bool(data["canvas"]),bool(data["privateField"]))


async def locate(browser,check,url,label="",href=""):
    item=await request(browser,check,"locate",url=url,label=label,href=href)
    if item.get("ambiguous"):
        raise Ambiguous("页面上有多个不同的「"+label[:26]+"」。")
    return None if item.get("missing") else Control(**item)


async def activate(browser,check,view,item,*,play=False,explicit=""):
    """Only a verified, visible control in the original document is actionable."""
    if not allowed(item,play=play,explicit=explicit):
        raise Stale("这个位置没有可用的普通导航操作。")
    if browser.document!=view.document:
        raise PageChanged("原页面已经切换。")
    data=await request(browser,check,"verify" if item.href else "press",url=view.url,**vars(item))
    if data!=vars(item):
        raise Stale("页面已重新排版，原控件没有执行。")
    if item.href:
        check()
        await browser.navigate(item.href)


async def slide(browser,check,url,direction,*,root=0,small=False,offset=None):
    data=await request(browser,check,"scroll",url=url,dir=direction,root=root,small=small,offset=offset)
    if data.get("missing"):
        return None
    key,old,limit,h=data["before"]
    if direction in ("start","up","restore"):
        sign=-1
    else:
        sign=1
    # Let virtualized lists recycle their rows before inspecting the next view.
    await asyncio.sleep(.12)
    check()
    view=await observe(browser,check)
    if view.url!=url:
        raise PageChanged("滚动时页面已切换。")
    current=next((r for r in view.roots if r[0]==key),data["after"])
    moved=(current[1]-old)*sign>0
    return moved,current


async def scroll(browser,check,url,value,progress=None):
    spec=Motion.decode(value)
    root=0
    count=0
    direction=spec.direction
    up=direction in ("up","start")
    boundary=False
    jumps=direction in ("start","end")
    # Some feeds append a batch only after reaching the old end. Keep going
    # while the same region makes progress. Put a ceiling on infinite feeds.
    previous_limit=-1
    for _ in range(40 if jumps else spec.count):
        check()
        result=await slide(browser,check,url,direction,root=root,small=spec.small)
        if not result:
            if not count:
                return "当前页面没有可滚动的内容。"
            break
        moved,(root,y,limit,h)=result
        count+=int(moved)
        boundary=y<=1 if up else y>=limit-1
        if boundary and direction=="end":
            await asyncio.sleep(.32)
            view=await observe(browser,check)
            if view.url!=url:
                raise PageChanged("滚动时页面已切换。")
            updated=next((r for r in view.roots if r[0]==root),None)
            if not updated:
                raise WebError("列表已更新，未能核实页尾。")
            _,y,limit,h=updated
            boundary=y>=limit-1
        if direction=="end" and not boundary and not moved and limit>previous_limit:
            # Content can arrive before slide's first sample, including when
            # the request started at the previous end of the list.
            previous_limit=limit
            continue
        previous_limit=limit
        if boundary or not moved:
            break
        if progress:
            progress("向"+("上" if up else "下")+"滚动 · "+str(count))
    if boundary:
        return "已到页首。" if up else "已到页尾。"
    if jumps:
        raise WebError("页面仍在变化，未能核实"+("页首。" if up else "页尾。"))
    if count:
        return "已向"+("上" if up else "下")+"滚动"+("一小段" if spec.small else str(count)+" 次")+"。"
    raise WebError("这个区域没有继续滚动。")


async def seek(browser,check,url,term,*,click=False,direction="",progress=None,max_moves=None,
               restore_on_miss=False):
    """Try a rendered match, then search virtual rows over overlapping viewports.

    A single quiet frame at a lazy-loading boundary isn't proof of the end.
    Every turn is bounded and can be interrupted by speech or double Escape.
    """
    tried=set()
    origin={}
    touched=[]
    returning=set()
    # Derive the search distance from actual content. Keep a separate ceiling
    # for a feed that keeps adding unrelated material forever.
    budget=max_moves if max_moves is not None else 16
    moves=0
    quiet=0
    while True:
        if click:
            result=await locate(browser,check,url,term)
            if result:
                return result
        elif (await request(browser,check,"find",url=url,term=term))["found"]:
            return True
        view=await observe(browser,check)
        if view.url!=url:
            raise PageChanged("查找时网页已切换。")
        if max_moves is None:
            screens=sum(int(limit/max(1,h*.72))+3 for _,y,limit,h in view.roots)
            budget=min(140,max(budget,screens))
        for k,y,_,_ in view.roots:
            origin.setdefault(k,y)
        positions={k:y for k,y,_,_ in view.roots}
        options=[(d,r) for d in ([direction] if direction else ["down","up"])
                 for r in view.room(d) if (d,r,positions[r]) not in tried and
                 (d=="up" and origin[r]>1 or d=="down" and r not in returning)]
        if not options or moves>=budget:
            if quiet>=2 or moves>=budget:
                # A speculative scan should not strand the planner at the
                # bottom of a failed route. Only undo our own movements, on
                # this same document. Stop or cancellation never rolls back.
                if restore_on_miss:
                    for root in reversed(touched):
                        check()
                        if positions.get(root)==origin[root]:
                            continue
                        await slide(browser,check,url,"restore",root=root,offset=origin[root])
                return None
            await asyncio.sleep((.28,.52)[quiet])
            quiet+=1
            continue
        d,root=options[0]
        if d=="up" and root not in returning:
            returning.add(root)
            if positions[root]>origin[root]+1:
                await slide(browser,check,url,"restore",root=root,offset=origin[root])
                continue
        tried.add((d,root,positions[root]))
        if progress:
            progress("正在向"+("下" if d=="down" else "上")+"查找「"+term[:24]+"」 · "+str(moves+1))
        result=await slide(browser,check,url,d,root=root)
        if result and result[0] and root not in touched:
            touched.append(root)
        moves+=1
        quiet=0
        if result and d=="down" and result[1][1]>=result[1][2]-1:
            await asyncio.sleep(.3)
