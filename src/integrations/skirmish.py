"""Navigate a supported web client from a real search into a private AI skirmish.

The client exposes a documented, player-limited interface. This adapter never
attaches to a user tab, an online match, or a running game's private objects.
"""
import asyncio
import re
import time
import unicodedata
from urllib.parse import urlsplit

import goal
import web_pages
import web_intent as web
from web_session import Browser,PageChanged,WebError

_TITLE=re.compile(r"红色警戒(?:\s*(?:2|二|Ⅱ))?|红警(?:\s*(?:2|二|Ⅱ))?|red\s*alert\s*(?:2|ii)|ra\s*2",re.I)
_WIN=re.compile(r"玩赢|打赢|争取赢|赢(?:得胜利|下一[把局]|一[局把]|了|下|为止)|获胜|取胜|取得胜利|获得胜利|直到赢|玩到赢|打到赢|赢电脑|击败电脑|战胜电脑")
_OTHER=re.compile(r"""模拟器|本地|桌面|安装版|联机|匹配|排位|真人|对战平台|网战|多人|网站里|当前|攻略|教学|方法|怎么|如何|教程|看看|为什么|告诉|分析|能不能|是否|说说|可否|如果|假如|要是|打开第|第[一二三四五六\d]|战役|特定|指定|困难|中等|冷酷|不要|不许|别|停止|取消|禁止|不[玩用能打在想要]|离线|还没|只搜|只找|仅搜|别玩|地址|网址|网站名|[「」『』“”'"?？:@/\\\n]""",re.I)
_PORTALS={"www.ra2web.com","ra2web.com","www.wangerhuoda.com","wangerhuoda.com"}
_HOST="game.ra2web.com"
_LABELS=("搜索并核实可玩网页","进入单机遭遇战","核实双方和开局","指挥对战","核对本局胜负")
_BLOCK_MEDIA=["*.ogg*","*.wav*","*.mp3*","*.mp4*","*.aac*","*.wma*","*.webm*","*.flac*","*.aud*",
              "*theme*","*Theme*","*THEME*","*music*","*Music*","*MUSIC*","*soundtrack*",
              "*bgm*","*BGM*","*movies*.mix*","*MOVIES*.MIX*","*.zip*","*.7z*","*.rar*"]


def subject(text):
    """Select a capability only for a literal game AND a request to win a game."""
    s=unicodedata.normalize("NFKC",text).strip()
    s=re.sub(r"在浏览器(?:中|里|内)","用浏览器",s)
    if (not 3<=len(s)<=100 or goal.PRIVATE.search(s) or goal.local_context(s)
            or not _WIN.search(s) or _OTHER.search(s) or web._UNSAFE.search(s)):
        return ""
    hits=list(_TITLE.finditer(s))
    if len(hits)!=1:
        return ""
    m=hits[0]
    # Do not silently drop a version number, a different edition or an
    # extra request (e.g. "send the result to ...").
    tail=s[:m.start()]+" "+s[m.end():]
    left=re.sub(r"[\s，,。!！、]+|(?:请|帮我|给我|自己|自动|你来|让它|让他|让你|你|替我|来个|成功|现在|可以|麻烦|直接|我要|我想|"
                r"联网|上网|在网上|网上|在线|网页|单机|单人|浏览器|电脑版|版|去|从|使用|用|打开|开始|开局|开|进去|进入|进|入|搜一搜|搜索|搜一下|搜|查找|找到|找|"
                r"一款|一个|随便|挑战|挑|选|择|合适|可以|能|的|来|个|再|先|并且|并|接着|然后|到|进行|一场|一把|一局|一盘|"
                r"游玩|试玩|玩|打|游戏|人机|电脑|遭遇战|简单|对手|获得|得|直到|赢|争取|击败|战胜|获胜|取胜|取得|胜利|为止|吧|啊|呀|哦)","",tail)
    return m[0] if not left else ""


def outline(text,title,obj,existing):
    query=title+" 在线玩 网页版"
    route=web.Route((web.Step("search",query),web.Step("plan","单人遭遇战，核实本局胜负",phases=_LABELS[1:])),
                    existing.browser if existing else "")
    advice=goal.safe_steps(obj,text)
    return goal.Outline("web",title,"win",goal.conditions(obj,text),_LABELS,"挑战红警 2 · 单机遭遇战",
                        route,learned=bool(advice),suggestions=advice,check="本局客户端报告胜利")


def requested(job):
    strategy=getattr(job,"strategy",None)
    return bool(strategy and getattr(strategy,"aim",None)=="win" and
                strategy.scope=="web" and job.live and not job.demo and not job.point and
                not job.dialog.restored and (not job.dialog.after_stop or job.dialog.work.mode=="new") and
                job.dialog.work.mode in {"new","continue","retry"} and
                subject(job.request) and strategy.topic==subject(job.request))


def host(url):
    try:
        parts=urlsplit(url)
        if (parts.scheme=="https" and parts.path in ("","/") and parts.port in (None,443)
                and not parts.query and not parts.fragment and parts.username is None):
            return parts.hostname or ""
    except (ValueError,TypeError):
        pass
    return ""


# Ground every click in live text, actual bounds and occlusion. Keep navigations
# in the same private tab (including result links normally opening a new tab).
_HIT=r"""function(q){
 if (location.origin!==q.origin || document.visibilityState!=='visible')return null;
 const norm=s=>s.replace(/\s+/g,' ').trim();
 const a=[...document.querySelectorAll(q.link?'a[href]':'button,.menu-button,.list-item')].filter(v=>
  v instanceof HTMLElement && v.offsetHeight && !v.disabled && getComputedStyle(v).visibility==='visible' &&
  (q.link ? v.href===q.link && !v.hasAttribute('download') && (!q.search || !!v.closest('#b_results li.b_algo h2')) :
   norm(v.innerText)===q.word));
 if(!a.length||!q.link && a.length!==1)return null;
 const el=a[0];
 if(q.link)el.target='_self';
 const get=()=>{const t=el.getBoundingClientRect(),x=Math.round(t.x+t.width/2),y=Math.round(t.y+t.height/2);
  return el.contains(document.elementFromPoint(x,y))?[x,y]:null;};
 if(!get())el.scrollIntoView({behavior:'instant',block:'center'});
 return get();
}"""
_MENU=r"""(()=>{const t=(document.body?.innerText||'').split('\n').map(x=>x.trim()).filter(Boolean);
 const visible=s=>[...document.querySelectorAll(s)].filter(v=>v.offsetHeight && !v.disabled);
 const words=visible('button,.menu-button').map(v=>v.innerText.trim()).filter(Boolean);
 const ai=t.filter(v=>/^AI[-－]/i.test(v));
 const update=t.some(v=>/^(当前版本|版本更新|更新日志|更新内容|更新公告|版本\s*v?\d|[vV]\d+\.\d+)/.test(v)) &&
   !t.some(v=>/阅读并同意|同意协议|用户协议|授权访问|接受条款/.test(v));
 return {words:words.slice(0,28),update,menus:t.includes('主选单'),solo:t.includes('单机模式'),ai,
   match:t.includes('遭遇战')&&t.includes('作战'),map:t.includes('黄金国 (2)'),
   maps:t.includes('游戏地图'),loading:t.some(v=>/加载中|准备中|正在启动/.test(v)),
   blocked:t.some(v=>/验证您|验证码|人机验证|captcha|verify you are human/i.test(v)),
   failure:t.some(v=>/连接失败|加载失败|加载超时|网络错误|资源错误|网络异常|下载失败|ERR_/.test(v)),
   percent:t.find(v=>/^\d{1,3}%$/.test(v))||'',
   login:visible('input[type=password]').length>0,
   links:visible('a[href]').filter(v=>v.href==='https://game.ra2web.com/'&&v.innerText.trim()).length,
   settings:visible('input[type=range]').map(x=>x.value)};
})()"""


class Session:
    def __init__(self,root,headless=False):
        self.browser=Browser(root,headless=headless,silent=True)
        self.stage=0
        self.started=False
        self.board=None
        self.control=None
        self.nonce=None
        self.last_seq=0
        self.done=None
        self.job=None
        self.check=None
        self.observer=None

    async def close(self):
        await self.browser.close()

    async def mark(self,kind,**data):
        if self.observer is not None:
            await self.observer(self,kind,data)

    def advance(self,stage,line):
        self.check()
        job=self.job
        self.stage=max(stage,self.stage)
        job.dialog.plan.done=self.stage
        job.progress(line,True)
        job.publish()

    async def connect(self):
        """Follow a rendered organic result, then a rendered official player link."""
        job,b=self.job,self.browser
        await b.start(job.strategy.route.browser)
        await b.call("Network.enable")
        await b.call("Network.setBlockedURLs",urls=_BLOCK_MEDIA)
        if b.headless:
            await b.call("Emulation.setDeviceMetricsOverride",width=1360,height=840,deviceScaleFactor=1,mobile=False)
        query=job.strategy.route.steps[0].value
        first="";site=""
        for term in dict.fromkeys((query,"RA2WEB","game.ra2web.com")):
            self.check()
            job.progress("正在搜索 "+term,True)
            try:
                page=await web_pages.search(b,self.check,term)
            except web_pages.Unavailable:
                await self.mark("search_timeout",query=term)
                job.progress("暂未读到结果，换一组关键词重新查找")
                continue
            await self.mark("search",count=len(page.links),query=term)
            candidates=[link for _,link in page.links if host(link) in _PORTALS|{_HOST}]
            if not candidates:
                job.progress("暂未找到支持单机操作的入口，正在换关键词")
                continue
            first=min(candidates,key=lambda s:host(s)!=_HOST)
            site=host(first)
            if await self.click(link=first,search=True):
                break
            first=""
        if not first:
            raise WebError("搜索结果中暂未核实可用的单机网页。")
        await self.mark("result_link",host=site)
        if site!=_HOST:
            end=time.monotonic()+26
            while time.monotonic()<end:
                self.check()
                try:
                    if host((await b.frame())["url"]) in _PORTALS:
                        row=await b.read(_MENU,fresh=True)
                        if row and row["links"] and await self.click(link="https://"+_HOST+"/"):
                            await self.mark("player_link",host=_HOST)
                            break
                except PageChanged:
                    pass
                await asyncio.sleep(.4)
            else:
                raise WebError("没有找到可核实的正式游戏入口。")
        self.advance(1,"已找到在线客户端，正在核实单机入口")

    async def click(self,word="",*,link="",search=False):
        b=self.browser
        frame=await b.frame()
        site=urlsplit(frame["url"])
        origin=site.scheme+"://"+site.netloc
        if (site.scheme!="https" or site.netloc not in (
                {"cn.bing.com","www.bing.com","bing.com"} if search else _PORTALS if link else {_HOST})):
            return False
        if link and host(link) not in (_PORTALS|{_HOST} if search else {_HOST}):
            return False
        data=dict(word=word,link=link,origin=origin,search=search)
        hit=await b.read(_HIT,argument=data)
        if not hit:
            return False
        x,y=hit
        await b.call("Input.dispatchMouseEvent",type="mouseMoved",x=x,y=y)
        await asyncio.sleep(.1)
        self.check()
        if await b.read(_HIT,argument=data)!=hit:
            return False
        await b.click(x,y,self.check)
        return True

    async def enter(self):
        b=self.browser
        begin=time.monotonic()
        end=begin+210
        chosen=False
        last=beat=0
        reloads=0
        changed=begin
        previous=None
        while time.monotonic()<end:
            self.check()
            await asyncio.sleep(.35)
            try:
                current=await b.frame()
                if not current["url"].startswith("https://"+_HOST+"/"):
                    elapsed=time.monotonic()-begin
                    if elapsed>55 or self.started or self.nonce:
                        raise WebError("点击后仍未进入已核实的游戏客户端。")
                    if elapsed>8 and time.monotonic()-last>15:
                        last=time.monotonic()
                        portal=host(current["url"]) in _PORTALS
                        error=current.get("unreachableUrl","")
                        await self.mark("link_wait",portal=portal,network=host(error)==_HOST)
                        self.job.progress("正在重新核对客户端入口",True)
                        if portal:
                            row=await b.read(_MENU,fresh=True)
                            if row and row["links"] and not (row["blocked"] or row["login"]):
                                if await self.click(link="https://"+_HOST+"/"):
                                    await self.mark("player_link",host=_HOST,retry=True)
                        elif host(error)==_HOST:
                            await b.call("Page.reload",ignoreCache=False)
                    continue
                menu=await b.read(_MENU,fresh=True)
            except PageChanged:
                continue
            if not menu:
                continue
            if menu["login"] or menu["blocked"]:
                raise WebError("页面要求登录或验证，未进入对局。")
            words=menu["words"]
            if not self.nonce:
                self.nonce=b.document
            if b.document!=self.nonce:
                raise PageChanged("对局页面已重载，旧菜单已作废。")
            now=time.monotonic()
            shape=(menu["menus"],menu["solo"],menu["maps"],menu["match"],menu["loading"],len(words))
            if previous!=shape:
                previous=shape
                changed=now
            if now-beat>12:
                beat=now
                self.job.progress("正在加载游戏菜单 · "+str(round(now-begin))+" 秒")
                await self.mark("boot",shape=shape,failure=menu["failure"],retries=reloads,
                                notice="我知道了" in words,update=menu["update"])
            if (not self.started and self.stage==1 and reloads<2 and
                    not (menu["menus"] or menu["solo"] or menu["match"] or menu["maps"]) and
                    (menu["failure"] and now-changed>7 or now-changed>52)):
                self.check()
                reloads+=1
                self.job.progress("启动暂未完成，正在重新载入客户端",True)
                self.nonce=None
                await b.call("Page.reload",ignoreCache=False)
                await asyncio.sleep(2)
                changed=time.monotonic()
                previous=None
                continue
            if time.monotonic()-last<1.2:
                continue
            action=""
            if "我知道了" in words and menu["update"] and self.stage==1 and not (menu["match"] or menu["maps"]):
                action="我知道了"
            elif menu["menus"] and "单机模式" in words and self.stage==1:
                action="单机模式"
            elif menu["solo"] and "遭遇战" in words and self.stage==1:
                action="遭遇战"
            elif menu["maps"] and menu["map"] and self.stage>=2:
                action="使用地图" if chosen else "黄金国 (2)"
            elif menu["match"] and "开始游戏" in words and menu["ai"]==["AI-简单"]:
                if self.stage==1:
                    self.advance(2,"已核实单机遭遇战 · 一名电脑对手")
                action="开始游戏" if menu["map"] else "自订战役"
                if action=="开始游戏" and self.started:
                    break
            if not action:
                continue
            if not await self.click(action):
                continue
            await self.mark("menu",name=action,opponents=len(menu["ai"]),settings=menu["settings"])
            last=time.monotonic()
            if action=="黄金国 (2)":
                chosen=True
            if action=="开始游戏":
                self.started=True
                self.job.progress("正在载入单机地图 · 黄金国",True)
                break
        if not self.started:
            raise WebError("客户端还未进入可核实的双人单机设置，未进入联机模式。")

    async def run(self,job,check):
        import battlefield,tactics
        self.job,self.check=job,check
        job.caption=job.dialog.caption="红警 2 · 单机挑战"
        job.dialog.long=True
        job.dialog.plan.steps=list(_LABELS)
        job.dialog.plan.done=self.stage
        job.publish()
        if self.done:
            return self.done
        if not job.web_model():
            return "paused","指挥对战需要设置 DeepSeek API Key。"
        if not self.stage:
            await self.connect()
        if not self.started:
            await self.enter()
        if not self.board:
            self.board=battlefield.Field(self)
        if not self.control:
            self.control=tactics.Commander()
        value=await self.control.run(self)
        if value[0]=="done":
            self.advance(len(_LABELS),"已核实这局游戏的胜利结算")
        self.done=value
        return value
