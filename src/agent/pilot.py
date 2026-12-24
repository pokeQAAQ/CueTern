"""Small locally grounded plans for an exact user instruction.

Plans go through the ordinary queue, safety assessments, locator, live input
guard and operator interrupt. No command is taken from window or option text.
"""
import asyncio
from dataclasses import dataclass
import math
import re
import time
import unicodedata
import win32gui
from freefall.act.mapping import Mapping
from freefall.commands import quote
from locator import Changed, RISKY, variants, native_candidates, native_match, field_intent, field_match, root_at
import launch
from decisions import title_close
import desktop_scroll
import motion
from search_entry import safe_search_query


@dataclass(frozen=True)
class Intent:
    kind:str
    value:str
    side:str=""
    scroll:motion.Motion|None=None
    ordinal:int=0


_KEYS={
    "关闭标签页":"ctrl+w","关闭当前标签页":"ctrl+w","关掉当前标签页":"ctrl+w",
    "新建标签页":"ctrl+t","打开新标签页":"ctrl+t","新建一个标签页":"ctrl+t","新开一个标签页":"ctrl+t",
    "下一个标签页":"ctrl+tab","上一个标签页":"ctrl+shift+tab",
    "返回上一页":"alt+left","回到上一页":"alt+left","前进一页":"alt+right",
    "定位地址栏":"ctrl+l","选中地址栏":"ctrl+l","聚焦地址栏":"ctrl+l",
    "放大网页":"ctrl+plus","缩小网页":"ctrl+-","恢复网页缩放":"ctrl+0",
}
_PRIVATE=re.compile(r"密码|口令|验证码|密钥|身份证|银行卡|私钥|账号|手机号|账户|令牌|邮件|登录|密码框|key\b|token\b|password|secret\b|[0-9]{8,}",re.I)
_MULTIPLE=re.compile(r"之后|然后|接着|并且|并打开|同时|顺便|接下来|再(?:点|开|按|把|找|查|打|发|输|搜|选|进|去|写)|帮我|然后再|告诉我|给我|是吗|能否|可否|不要|取消|别点|不用|如何|怎么|为什么|先别|看看能不能|别开|不需要|别再|如果|是否|需要你|不用了|算了")
_BUTTON=re.compile(r"^(?:在(?:当前)?(?:屏幕|页面|窗口|界面)(?:上|里|中)?[,，]?)?(双击|点一下|点按|点击|单击|点开|点)(?:一下|那个|这个)?(?:(?:最|靠)?([上下左右])(?:面|边|侧|方)(?:的)?(?:那个|这个)?)?(.{1,45})$")
_SEARCH=re.compile(r"^(?:(?:用|在)(?:默认)?(?:浏览器|edge|chrome)(?:浏览器)?(?:里|上|中)?[,，]?)?(?:然后|请|并且|顺便|并|再|帮我|接着|直接|去|上网|给我)*(?:搜一下|搜索一下|搜索(?!框|栏|输入框)|搜一搜|搜(?!索)|查一下)(.{1,92})$",re.I)


_PANEL=r"(?:当前|这个|这条|这层|那个|上面的|游戏里的|游戏内的)?(?:游戏|活动|系统)?(?:公告|弹窗|提示|弹框|通知|遮罩|浮层|广告|对话框)"
_CORNER=r"(左上|右上|左下|右下)(?:角|方)?(?:的)?"
_DISMISS=re.compile(r"^(?:(?:点一下|点击|点|按下|关闭|关掉)?(?:"+_PANEL+r"的?)?(?:"+_CORNER+r")?"
                    r"(?:关闭|关掉|叉叉?|叉号|小叉|[xX×✕✖])(?:按钮|图标|键)?|"
                    r"(?:关闭|关掉|关一下|收起|跳过)"+_PANEL+r"|(?:把)?"+_PANEL+r"(?:关闭|关掉|关了|收起))(?:吧|一下)?$")


def parse(text,browser=False):
    raw=unicodedata.normalize("NFKC",text).strip(" \t。！!，,")
    if len(raw)>140 or _PRIVATE.search(raw) or any(c in raw for c in '\t\n\r|\\｜'):
        return None
    move=motion.parse(raw)
    if move:
        if not move.term:
            return Intent("scroll",move.direction,scroll=move)
        if desktop_scroll.eligible(move.term):
            return Intent("click" if move.activate else "locate",move.term,scroll=move)
        return None
    clean=re.sub(r"^((?:嗯|好的|请|你|帮我|给我|麻烦|先|直接|现在|我想|我要)[,， ]*)*","",raw)
    clean=re.sub(r"\s+","",clean)
    # Validate the whole suffix before treating it as data. Questions and
    # quoted literals may contain action verbs, but they are never actions.
    if browser and (found:=_SEARCH.fullmatch(clean)):
        from intents import original_tail
        candidate=original_tail(raw,found[1])
        # Normalize only for parsing. Keep the user's full-width punctuation
        # and spaces inside a quoted literal when the source span is exact.
        source=text.strip(" \t。！!，,")
        tail=source[len(raw)-len(candidate):]
        full=safe_search_query(tail if unicodedata.normalize("NFKC",tail)==candidate else candidate)
        return Intent("search",full) if full else None
    if '"' in raw:
        return None
    if _MULTIPLE.search(clean) or re.search(r"[?？]|点错|点完|点过|点了|点好|点这里|点那里",clean):
        return None
    close=_DISMISS.fullmatch(clean)
    if close and clean not in ("关闭","关掉","x","X","×","叉"):
        return Intent("click","关闭",close[1] or "overlay")
    if browser:
        key=re.sub(r"^(?:帮我|请|把|给我|切换到|切到|转到|跳到|在浏览器里)*","",clean).removesuffix("吧")
        if key in _KEYS:
            return Intent("key",_KEYS[key])
    m=_BUTTON.fullmatch(clean)
    if m:
        caption=m[3]
        ordinal=0
        placement=re.fullmatch(r"(?:第([一二两三四五六七八九1-9])个|正?中间(?:的)?(?:那个|这个)?)(?:的)?(.+)",caption)
        if placement and not m[2]:
            number=placement[1]
            ordinal=(-1 if not number else int(number) if number.isdigit() else
                     "一二三四五六七八九".index(number.replace("两","二"))+1)
            caption=placement[2]
        label=re.sub(r"([”」’])(?:按钮|选项卡|图标|菜单项)$",r"\1",caption).strip("“”「」‘’")
        if (not label or label in ("这里","那里","那个","这个","它","一下","一下吧","好","那个按钮","按钮","图标")
                or RISKY.search(label) or not re.fullmatch(r"[a-zA-Z0-9\u3400-\u9fff_+.()\-]{1,38}",label)):
            return None
        return Intent("double" if m[1]=="双击" else "click",label,m[2] or "",ordinal=ordinal)
    return None


def spatial(hits):
    """Order by the axis that actually separates the choices."""
    dx=max(p.x for p in hits)-min(p.x for p in hits)
    dy=max(p.y for p in hits)-min(p.y for p in hits)
    horizontal=dx>dy
    ordered=sorted(hits,key=(lambda p:(p.x,p.y)) if horizontal else (lambda p:(p.y,p.x)))
    first,last=("左边","右边") if horizontal else ("上面","下面")
    if len(hits)==2:
        labels=[first,last]
    elif len(hits)==3:
        labels=[first,"中间",last]
    else:
        labels=[]
    return labels,ordered


def ordinal_hit(hits,ordinal):
    """Use a rank only when matching controls form one clear row or column."""
    if not hits or not ordinal or ordinal>len(hits) or ordinal < -1:
        return None
    if ordinal==-1 and (len(hits)<3 or not len(hits)%2):
        return None
    _,ordered=spatial(hits)
    if len(ordered)>1:
        xspan=abs(ordered[-1].x-ordered[0].x)
        yspan=abs(ordered[-1].y-ordered[0].y)
        axis,other=("x","y") if xspan>yspan else ("y","x")
        space=min(getattr(b,axis)-getattr(a,axis) for a,b in zip(ordered,ordered[1:]))
        cross=[getattr(h,other) for h in ordered]
        if space<18 or max(cross)-min(cross)>max(16,space*.55):
            return None
    return ordered[len(ordered)//2 if ordinal==-1 else ordinal-1]


def revise_search(text,query):
    """Narrow corrections to the immediately preceding browser search."""
    reply=unicodedata.normalize("NFKC",text).strip(" ，,。!！")
    reply=re.sub(r"^(?:(?:等一下|等下|不对|我说错了|稍等|请|帮我|你先)[, ]*)+","",reply)
    if len(reply)>110 or re.search(r"[?？]|取消|先别|别再|不要|不用|暂停|停止|算了|不是|如果|关闭|打开|提交|发送|同意|关机|挂断|静音|确认|重启|运行|应用|安装|支付|执行",reply):
        return None
    match=re.fullmatch(r"(?:改|换)(?:成|为)?(?:搜索|搜一下|搜|查一下)(.{1,84})",reply)
    replacement=""
    if match:
        replacement=match[1]
    elif pair:=re.fullmatch(r"(?:把|将)(.+?)(?:改成|改为|换成)(.{1,40})",reply):
        if query.count(pair[1])==1:
            replacement=query.replace(pair[1],pair[2])
    elif city:=re.fullmatch(r"(?:改成|改为|换成|我说的是)([\u3400-\u9fff]{2,7})",reply):
        # Preserve a simple weather query. Other short edits are ambiguous.
        weather=re.fullmatch(r"([\u3400-\u9fff]{2,6}?)(今天|明天|后天|本周|下周)?的?天气(预报)?",query)
        if (weather and city[1]!=weather[1] and
                not re.search(r"那|这个|前|后(?!天)|第|一样|这里|那里|刚才|然后|点击|地址|时间|浏览|输入|继续|开始|已经",city[1])):
            if city[1] in {"今天","明天","后天","本周","下周"}:
                replacement=weather[1]+city[1]+"天气"+(weather[3] or "")
            elif "天气" in city[1]:
                replacement=city[1]
            else:
                replacement=city[1]+query[len(weather[1]):]
    if not replacement or replacement==query:
        return None
    candidate=parse("搜索"+replacement,True)
    return "搜索"+candidate.value if candidate and candidate.kind=="search" else None


def point_key(hwnd,hit):
    return (int(hwnd),hit.role,hit.x,hit.y,hit.label)


def browser_at(hwnd):
    if not hwnd:
        return ""
    try:
        path=launch.identity(hwnd)
        if path:
            for name in ("Edge","Chrome"):
                if name in launch.TARGETS and path==launch.TARGETS[name][0] and win32gui.GetClassName(hwnd)=="Chrome_WidgetWin_1":
                    return name
    except OSError:
        pass
    return ""


class LocalPilot:
    def __init__(self,job,text):
        self.job=job
        self.flow=job.dialog.work
        self.seq=getattr(self.flow,"sequence",None)
        self.seq_index=self.seq.index if self.seq else -1
        self.hwnd=win32gui.GetForegroundWindow()
        self.browser=browser_at(self.hwnd)
        self.intent=parse(text,bool(self.browser))
        self.disabled=not self.intent or bool(job.point) or not job.live or bool(self.flow.recovery.manual_target and not self.seq)
        self.issued=""
        self.accepted=False
        self.semantic_method=""
        self.hit=None
        self.step=0
        self.field=None
        self.relocations=0
        self.scan=None

    def delivered(self):
        self.accepted=True
        if self.intent.kind=="search" and self.browser:
            self.flow.last_search=(self.intent.value,self.hwnd,self.browser,time.monotonic())
        if not self.seq or self.seq.index!=self.seq_index:
            return
        # A search consists of Ctrl+K, type and Enter. An interrupted type
        # must never implicitly authorize a later Enter.
        if self.intent.kind=="search":
            if self.step==2:
                self.seq.awaiting_field=True
                self.job.save()
            if self.step<3:
                return
        if self.intent.kind=="key" and self.intent.value=="ctrl+l":
            return
        self.seq.advance(self.job)

    async def next_step(self):
        if self.accepted and self.intent.kind=="key" and self.intent.value=="ctrl+l" and self.seq.index==self.seq_index:
            if not await self.address():
                self.abort("unverified","没有确认地址栏获得焦点，未执行下一步。")
            self.seq.advance(self.job)
        if self.seq.index==self.seq_index:
            return None
        if not self.seq.current:
            return "done "+quote(self.seq.message())+"\n"
        if not self.check() or self.seq.window!=self.hwnd or browser_at(self.hwnd)!=self.browser:
            self.abort("paused","窗口已切换，后面的操作还没执行。")
        self.intent=parse(self.seq.current.text,bool(self.browser))
        if not self.intent:
            self.abort("paused","下一步与当前窗口不符，已暂停。")
        self.seq_index=self.seq.index
        self.issued=self.semantic_method=""
        self.accepted=False
        self.step=0
        self.hit=self.field=None
        self.scan=None
        self.job.progress("第 "+str(self.seq.index+1)+" 步 · "+self.seq.current.text[:36],True)
        return None

    def check(self):
        if self.job.kill.stopped:
            raise asyncio.CancelledError()
        return (win32gui.GetForegroundWindow()==self.hwnd and self.hwnd!=self.job.panel and
                win32gui.IsWindow(self.hwnd) and not win32gui.IsIconic(self.hwnd))

    def abort(self,status,text):
        self.job.abort(status,text)
        raise asyncio.CancelledError()

    async def address(self):
        self.field=None
        data=await self.job.locator.native.ask({"op":"focus","x":0,"y":0})
        if not data or not self.check() or not self.browser or self.browser!=browser_at(self.hwnd):
            return False
        el=data[0]
        if el.get("secure") or not el.get("enabled") or not el.get("toolbar") or not field_match(el,"address"):
            return False
        name=el.get("name","").strip()
        if name.lower() not in {"地址和搜索栏","地址栏和搜索栏","地址栏和搜索框","地址栏与搜索栏",
                                "address and search bar","search or enter address"}:
            return False
        # Freefall's cross-platform schema uses English accessibility names.
        # Keep the verbatim localized title too. A web form called "search"
        # cannot qualify: UIA must prove a browser toolbar outside the document.
        self.field={"role":"field" if el["role"]=="Edit" else "combobox",
                    "title":name,"id":el.get("aid",""),"label":"Address and search bar"}
        return True

    def allow_post(self,cmd):
        if self.disabled or not self.issued:
            return True
        if not self.check():
            return False
        if cmd.verb in ("click","double"):
            bound=self.job.locator.checked
            if not self.hit or not bound:
                return False
            verified=bound[2]
            if self.hit.method=="本机文字":
                return bool(verified.method=="本机文字" and self.job.locator.bound==self.hwnd
                            and verified.label==self.hit.label
                            and math.dist((self.hit.x,self.hit.y),(verified.x,verified.y))<=12
                            and root_at((verified.x,verified.y))==self.hwnd)
            return bool(verified.role==self.hit.role and verified.method in ("控件","窗口控件","输入框")
                        and math.dist((self.hit.x,self.hit.y),(verified.x,verified.y))<10
                        and root_at((verified.x,verified.y))==self.hwnd)
        return True

    async def candidates(self,label):
        items=await self.job.locator.native.ask(dict(op="find",hwnd=self.hwnd,
                names=sorted(variants(label)),edit=bool(field_intent(label))))
        matches=native_candidates(items,label)
        return [hit for hit in matches if hit.role in ("Edit","ComboBox","Button","TabItem","MenuItem",
                "RadioButton","ListItem","CheckBox","TreeItem","Hyperlink") and not RISKY.search(hit.label)]

    async def button(self,frame):
        intent=self.intent
        label=intent.value
        hits=await self.candidates(label)
        def within(h):
            if label!="关闭" or not intent.side:
                return True
            if title_close(self.hwnd,h):
                return False
            if intent.side=="overlay":
                return True
            left,top,right,bottom=win32gui.GetWindowRect(self.hwnd)
            return (("左" in intent.side)==(h.x<(left+right)/2) and
                    ("上" in intent.side)==(h.y<(top+bottom)/2))
        hits=[h for h in hits if within(h)]
        selected=self.flow.selected.get("control")
        if not hits and intent.kind in ("click","locate") and self.check():
            try:
                hits=[h for h in await self.job.locator.text_candidates(self.hwnd,label,frame) if within(h)]
            except Changed as exc:
                self.abort("paused",str(exc))
        if hits and intent.kind=="locate":
            return self.finish_step("已找到「"+label+"」。")
        if selected:
            hits=[h for h in hits if point_key(self.hwnd,h)==selected]
            if len(hits)!=1:
                self.flow.selected.pop("control",None)
                self.abort("paused","刚才选中的控件已经移动，请重新说出目标。")
        elif intent.ordinal:
            picked=ordinal_hit(hits,intent.ordinal)
            if not picked:
                self.disabled=True
                return None
            hits=[picked]
        if len(hits)>1 and len(intent.side)==1:
            axis=(lambda h:h.x) if intent.side in "左右" else (lambda h:h.y)
            ranked=sorted(hits,key=axis,reverse=intent.side in "右下")
            if abs(axis(ranked[0])-axis(ranked[1]))>=18:
                hits=ranked[:1]
        if len(hits)>1:
            names,ordered=spatial(hits)
            if names:
                self.flow.remember_choice("control",names,[point_key(self.hwnd,h) for h in ordered])
                self.abort("asked","窗口里有"+str(len(hits))+"个「"+label+"」，用哪一个？｜"+"｜".join(names))
            self.abort("asked","窗口里有多个「"+label+"」，请说明位置或旁边的文字。")
        if not hits:
            if (not selected and self.check() and not intent.side and desktop_scroll.eligible(label)
                    and not self.accepted and not self.flow.recovery.already_handled(label,None)):
                if not self.scan:
                    self.scan=desktop_scroll.Scan(self.job,self.hwnd,intent.scroll,label=label)
                batch=await self.scan.next(frame)
                if batch:
                    return batch
                if intent.scroll and self.scan.delivery_count:
                    self.abort("partial",self.scan.status+"尚未找到「"+label+"」。")
            self.disabled=True
            return None
        self.hit=hit=hits[0]
        pos=(hit.x,hit.y)
        if self.job.inside(pos):
            if self.step==0:
                # Moving our own panel requires a fresh snapshot; no click yet.
                self.job.uncover()
                self.step=1
                await asyncio.sleep(.3)
                return 'wait 180\n'
            self.abort("paused","浮条还挡着目标。说「你移到左边」或「你移到右边」。")
        if not self.check() or root_at(pos)!=self.hwnd:
            self.abort("paused","目标被其他窗口挡住了，已暂停。")
        if hit.method!="本机文字":
            items=await self.job.locator.native.ask(dict(op="point",x=hit.x,y=hit.y))
            second=native_match(items,pos,label)
            if not second or second.role!=hit.role or math.dist(pos,(second.x,second.y))>8:
                if self.check() and self.relocations<2:
                    self.relocations+=1
                    self.hit=None
                    self.job.progress("控件正在移动，重新定位")
                    return 'wait 220\n'
                self.abort("paused","这个位置的控件刚刚变了，已暂停。")
        xy=Mapping.for_frame(frame).to_shot(*pos)
        if xy is None or not self.check():
            self.abort("paused","目标不在当前屏幕。")
        x,y=xy
        if self.job.brain.space=="norm1000":
            x=round((x+.5)*1000/frame.width)
            y=round((y+.5)*1000/frame.height)
        self.issued=intent.kind
        self.job.progress("已找到「"+label+"」",True)
        return "note "+quote("目标｜"+label)+"\n"+intent.kind+" "+str(x)+" "+str(y)+"\n"

    def finish_step(self,message):
        if not self.seq:
            return "done "+quote(message)+"\n"
        self.seq.advance(self.job)
        if not self.seq.current:
            return "done "+quote(self.seq.message())+"\n"
        return "wait 100\n"

    async def batch(self,frame):
        if self.disabled or not frame:
            return None
        if self.seq:
            finished=await self.next_step()
            if finished:
                return finished
        if not self.check() and not self.accepted:
            self.abort("paused","窗口已切换，已放弃原来的动作。")
        if self.issued and not self.accepted:
            self.abort("paused","这一步没有通过核对，未重复操作。")
        intent=self.intent
        if intent.kind=="scroll":
            if not self.scan:
                self.scan=desktop_scroll.Scan(self.job,self.hwnd,intent.scroll)
            batch=await self.scan.next(frame)
            if batch:
                return batch
            if self.scan.success:
                return self.finish_step(self.scan.status)
            self.abort("partial",self.scan.status)
        if intent.kind in ("click","double","locate"):
            if not self.issued:
                return await self.button(frame)
            if self.semantic_method in ("focus","select"):
                receipt="已聚焦" if self.semantic_method=="focus" else "已选中"
                return "done "+quote(receipt+"「"+intent.value+"」。")+"\n"
            verb="双击" if intent.kind=="double" else "点击"
            # Report only the actual action. Never invent its effect.
            return "done "+quote("已"+verb+"「"+intent.value+"」。")+"\n"
        if intent.kind=="key":
            if self.issued:
                if intent.value=="ctrl+l" and not await self.address():
                    self.abort("unverified","已按快捷键，还没确认地址栏获得焦点。")
                return 'done "已在浏览器执行快捷键 '+intent.value+'。"\n'
            self.issued="press"
            return 'press '+intent.value+'\n'
        if self.step==3:
            return 'done "已在 '+self.browser+' 提交搜索。"\n'
        if not self.check() or self.browser!=browser_at(self.hwnd):
            self.abort("paused","浏览器已切换，未继续输入。")
        self.accepted=False
        if self.step==0:
            self.issued="press"
            self.step=1
            return 'press ctrl+k\n'
        if not await self.settled(self.address):
            self.abort("paused","没有找到浏览器的地址栏，已停止输入。")
        if self.step==1:
            self.issued="type"
            self.step=2
            return 'type '+quote(intent.value)+'\n'
        # Check only an exact query in the focused non-secret address field.
        if not await self.settled(self.search_matches):
            self.abort("paused","地址栏里的内容与搜索词不一致，未提交搜索。")
        self.issued="press"
        self.step=3
        return 'press return\n'

    async def search_matches(self):
        return (self.check() and await self.job.locator.native.ask(
                dict(op="sameQuery",hwnd=self.hwnd,query=self.intent.value))==[True] and self.check())

    async def settled(self,probe):
        # Accessibility updates can arrive just after the screenshot. Poll
        # the field itself, never repeat Ctrl+K, the text, or the Return.
        for delay in (0,.06,.14):
            if delay:
                await asyncio.sleep(delay)
            if not self.check():
                return False
            if await probe():
                return True
        return False
