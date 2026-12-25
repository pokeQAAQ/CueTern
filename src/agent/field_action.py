"""One explicitly requested text action on a named object in an identified app.

A proposal from a model is never a source of the object, body, or final action.
No application-specific UI paths, accelerators or window titles are assumed.
The field, active heading and button are all checked locally. A stale read can
only cancel the last action. It cannot make it eligible for replay.
"""
import asyncio
from dataclasses import dataclass,field
import re
import time
import win32gui

import app_windows
import field_proof
import goal
from freefall.decide.local import risky
from locator import root_at


# A destination must be explicit in the active task. Never infer one from
# a pronoun, a contact list, another task or the AI's wording.
_ORDER=re.compile(r"(?:请|麻烦你?|帮我|给我|替我|你|直接|现在|先|在|打开|切到|进入|用|到)*")
_SINGLE=re.compile(r"(?:里面|中|里|的|上)?(?:给|向|在|到|打开|找到|进入|选择)?\s*"
                   r"(?P<item>「[^」]{2,36}」|『[^』]{2,36}』|“[^”]{2,36}”|[\w\u3400-\u9fff .-]{2,36}?)"
                   r"(?:里面|中|里|内)?\s*[,，]?\s*(?:请|帮我|给我)?"
                   r"(?P<verb>发送|发一?[条个句段])(?:一?[条个句段])?(?:消息|文字|文本)?\s*[:：]?\s*(?P<body>.+)")
_UNCLEAR=re.compile(r"(?:如果|假如|之前|是否|怎么|如何|请问|等我|需不需要|不要|别发|别给|停止|取消|不发|不准|"
                    r"不给|没让|没叫|不用|给谁|当前|这个|那个|第[一二三四五六七八九十\d]|所有|群发|每个|"
                    r"转发|转账|上传|支付|账号|付款|命令|脚本|删除|群公告|订阅|购买|登录|"
                    r"发给|订单|授权|充值|安装|卸载|再发|重新|还是|或者|然后|同时|分别|[?？|\\\r\n])")
_CHAIN=re.compile(r"[,，;；、]|(?:记得|然后|接着|顺便|说完|并且|再(?:发|找|点击|帮|打开)|发完|发出去|确认一下|别|不用|不要|先不|可以吗|好吗)")
_BUTTON={"发送","send"}
_MEDIA=re.compile(r"文件|图片|附件")
_SEND_ID=re.compile(r"send(?:message)?(?:button|btn)?|btnsend|发送",re.I)


def send_button(el):
    return bool(el.get("role")=="Button" and el.get("name","").casefold() in _BUTTON and
                (not el.get("aid") or _SEND_ID.fullmatch(el["aid"])))


STEPS=("在应用内找到指定对象","核实当前对象和输入框","写入并核对原文","触发一次并核实结果")


def check_interrupted(snapshot,text):
    """Veto a second insert on an identical, freshly supplied instruction.

    Saved data cannot initiate an action or supply a destination or body.
    Only a fresh command and a full live readback can be considered.
    """
    if (not isinstance(text,str) or not text or not isinstance(snapshot,dict) or snapshot.get("effect") or
            snapshot.get("live") is not True or snapshot.get("status") not in {"error","partial"} or
            snapshot.get("working_goal")!=text or not isinstance(snapshot.get("requests"),list)
            or snapshot["requests"][-1:]!=[text]):
        return 0
    when=snapshot.get("draft_origin") or snapshot.get("timestamp")
    if type(when) is not int or not 0<=time.time()-when<=900:
        return 0
    events=snapshot.get("diagnostics")
    last=events[-1] if events and isinstance(events,list) else None
    if (snapshot.get("draft_origin") or
            snapshot.get("unverified_input") and isinstance(last,dict) and last.get("phase")=="body"
            and last.get("editor_blank")==1 and last.get("title_read")==1
            and last.get("pending")==1 and last.get("issue_count")==2):
        return when
    return 0


def outline(app):
    return goal.Outline("desktop","","edit",(),STEPS,"发送消息",app=app,
                        check="同一对象下出现本次指定的原文")


def followup(job):
    """Carry only an app the user opened. Require a fresh exact object and body."""
    d=job.dialog
    flow=d.work
    if (not job.live or job.demo or job.point or d.restored or d.after_stop or flow.mode!="new"
            or flow.sequence or flow.action or flow.effect or flow.pending_write):
        return None
    source=flow.utterance
    if not re.fullmatch(r"(?:请|帮我|麻烦你?|现在|直接)*(?:给|向).{2,42}发(?:送|一?[条个句段]).+",source):
        return None
    rest=re.sub(r"^(?:请|帮我|麻烦你?|现在|直接)*","",source)
    if (not _SINGLE.fullmatch(rest) or _UNCLEAR.search(goal.external_text(rest))
            or goal.PRIVATE.search(rest) or goal.forbid_submit(rest)):
        return None
    saved=getattr(d,"foreground_app",None)
    if not saved:
        return False
    app,hwnd,stamp=saved
    new="在"+app+rest
    if (not 0<=time.monotonic()-stamp<=180 or hwnd!=win32gui.GetForegroundWindow()
            or hwnd==job.panel or not app_windows.matches(hwnd,app) or not literal(new,app)):
        return False
    flow.bound_app=app,hwnd
    # Keep the original transcript in the conversation. Only the execution
    # scope includes the bound application and never an old person's name.
    job.request=flow.utterance=flow.goal=new
    flow.strategy=outline(app)
    return True


def _sentence(source,app):
    if not app or not source or len(source)>260 or goal.PRIVATE.search(source) or goal.forbid_submit(source):
        return None
    left,sep,tail=source.partition(app)
    if not sep or not _ORDER.fullmatch(left.replace(" ","")) or source.count(app)!=1:
        return None
    tail=tail.strip()
    # Speech recognition may put a clause boundary after the application.
    # Only remove a connector immediately before an explicit addressee.
    tail=re.sub(r"^(?:(?:里面|里|中|上)\s*)?[,，。]?\s*(?:然后|接着|并且|再)?\s*"
                r"(?:请|帮我|麻烦你?)?\s*(?=给|向)","",tail)
    m=_SINGLE.fullmatch(tail)
    if not m:
        return None
    # A word can end at the exact point a verb starts: 给 [名称群] [发一个].
    # Split only at a single, explicit destination. A broadcast verb elsewhere
    # (including inside the object or instruction following it) remains invalid.
    ix=m.start("verb")
    if (tail[ix-1:ix+1]=="群发" and m.end("item")==ix and
            re.fullmatch(r"(?:里|中|上)?(?:给|向|在|到)\s*",tail[:m.start("item")]) and
            len(m["item"])>=3 and not re.search(
                r"群群$|全部|各个|多个|几个|所有|这些|很多|若干|任意|每一?|不同|批量|一个群|所有人|[两三四五六七八九十\d]个群",
                m["item"])):
        tail=tail[:ix]+" "+tail[ix:]
    if _UNCLEAR.search(goal.external_text(left+app+tail)):
        return None
    return m


def literal(source,app):
    m=_sentence(source,app)
    if not m:
        return None
    item=m["item"]
    if item.startswith(("「","『","“")):
        item=item[1:-1]
    elif "给" in item:
        # A second addressee marker can be the tail of a longer application
        # name. Never interpret that tail as part of an unquoted destination.
        return None
    # Media nouns belong to the object when a speaker names a destination,
    # e.g. a file-transfer assistant. Never reinterpret an attachment as text.
    if (_MEDIA.search(item) and (not re.fullmatch(r"(?:里面|中|里|的|上)?(?:给|向)\s*",m.string[:m.start("item")])
            or not re.search(r"(?:助手|小组|群|团队|中心|工作室|工作组|服务台|办公室|讨论组)$",item))):
        return None
    if (item.strip()!=item or _UNCLEAR.search(item) or risky(item) or
            re.search(r"^(?:他|她|它|大家|你们|他们|朋友|同事|群里|某人|联系人|某个|最近的人)$|和|与|以及|还有",item)):
        return None
    body=m["body"]
    quoted=re.fullmatch(r'(?:「([^」]+)」|『([^』]+)』|“([^”]+)”|"([^"]+)")[。！!]?',body)
    if quoted:
        body=next(part for part in quoted.groups() if part)
    elif _CHAIN.search(body) or re.search(r'[「」『』“”"‘’]',body):
        return None
    if (not body.strip() or len(body)>60 or body==item or goal.PRIVATE.search(body) or _MEDIA.search(body)
            or risky(body) or any(ord(c)<32 for c in body) or "\u200b" in body):
        return None
    return item,body


def planning_text(source,app):
    """The extra text-only planner needs roles, not a name or message."""
    if literal(source,app):
        return "在"+app+"内找到用户指定的唯一对象，核对标题，发送指定原文一次并核实结果"
    return goal.external_text(source)


def revision(flow,utterance):
    """Replace a not-yet-written body only in the current live, bound task."""
    session=flow.field_session
    if (not session or session[2] or flow.effect or flow.pending_write or flow.last_write or
            not flow.field_stamp or time.monotonic()-flow.field_stamp>90):
        return ""
    app,hwnd,_=session
    before=literal(flow.goal,app)
    if (not before or hwnd!=win32gui.GetForegroundWindow() or not app_windows.matches(hwnd,app)):
        return ""
    m=re.fullmatch(r"(?:改成|改为|我是说|内容改成)?(?:发送|发一?[句条个段]|发)\s*[:：]?\s*(.{1,62})",utterance)
    if not m:
        return ""
    body=m[1]
    if (body.startswith(("给","个","一下","到","他","她","它","群","来","票","现","布","邮件","图片","文件","照片","送","出去"))
            or _UNCLEAR.search(utterance) or _MEDIA.search(utterance) or _CHAIN.search(body) or re.search("通知|改成|原来|刚才|之前|别人|对象|继续",body)):
        return ""
    original=_sentence(flow.goal,app)
    start=flow.goal.partition(app)[0]+app+" "+original.string[:original.start("verb")]
    current=start+"发送"+body
    after=literal(current,app)
    if after and after[0]==before[0] and after[1]!=before[1] and after[1] in {body,body[1:-1]}:
        return current
    return ""


def same(item,expected):
    return bool(item.get("enabled") and item.get("secure") is False and item.get("name")==expected)


@dataclass(repr=False)
class FieldAction:
    app:str
    hwnd:int
    item:str
    body:str
    field:dict=field(default_factory=dict)
    receipt:object=None
    button:object=None
    pending:tuple=()
    surface:object=None

    @classmethod
    def bind(cls,job):
        flow=job.dialog.work
        if (not job.live or job.demo or job.point or job.dialog.restored or not job.app_window
                or flow.effect or (flow.mode!="new" and (job.dialog.after_stop or not flow.rejoining))):
            return None
        args=literal(flow.goal if flow.rejoining else flow.utterance,job.opened)
        if not args:
            return None
        if flow.rejoining and flow.field_session:
            app,hwnd,pending=flow.field_session
            if (job.opened,job.app_window)!=(app,hwnd):
                return None
        else:
            pending=()
            flow.field_session=(job.opened,job.app_window,pending)
            flow.field_stamp=time.monotonic()
        return cls(job.opened,job.app_window,*args,pending=pending)

    def checkpoint(self,job,ticket):
        # A pause may arrive during Unicode injection. In memory only, retain
        # identity, never the old helper's receipt or permission to type again.
        self.pending=(ticket.runtime,ticket.pid)
        job.dialog.work.field_session=(self.app,self.hwnd,self.pending)

    async def recover(self,job):
        if not self.pending or self.receipt or not self.current(job) or job.dialog.work.effect:
            return False
        focused=await job.locator.native.ask(dict(op="focus",x=0,y=0))
        if not focused:
            return False
        el=focused[0]
        if not field_proof.ordinary(el) or (el.get("runtime"),el.get("pid"))!=self.pending or not el.get("w"):
            return False
        self.field=dict(el)
        if await self.visible(job)!=(True,False):
            return False
        fresh=await field_proof.before(job,self.body)
        if not fresh:
            return False
        if (fresh.matches(job,el,self.body) and await field_proof.after(job,fresh) is True
                and self.current(job)):
            self.receipt=fresh
            return True
        fresh.retire()
        return False

    def current(self,job):
        flow=job.dialog.work
        watch=bool(flow.effect=="issued" and flow.effect_view is self and flow.mode in {"retry","continue","handled"})
        resume=flow.rejoining and flow.field_session==(self.app,self.hwnd,self.pending)
        source=flow.goal if watch or resume else flow.utterance
        return bool(not job.kill.stopped and job.app_window==self.hwnd and job.opened==self.app
                    and self.hwnd==win32gui.GetForegroundWindow() and self.hwnd!=job.panel
                    and app_windows.matches(self.hwnd,self.app) and (flow.mode=="new" or watch or resume)
                    and not job.dialog.restored and not job.point and job.live and not job.demo
                    and literal(source,self.app)==(self.item,self.body))

    async def visible(self,job,editor=None):
        if not self.current(job):
            return False,False
        if self.surface:
            return await self.surface.visible(job)
        rows=await job.locator.native.ask(dict(op="find",hwnd=self.hwnd,edit=False,
                    proof=True,body=self.body,names=[self.item,self.body]))
        if not self.current(job) or not rows or len(rows)>=48:
            return False,False
        l,t,r,b=win32gui.GetWindowRect(self.hwnd)
        # A list row elsewhere in the app does not identify the current editor.
        area=editor or self.field
        x=area.get("x",l)
        right=x+area.get("w",r-l)
        top=area.get("y",b)
        headers=[]
        bodies=[]
        for el in rows:
            history=bool(el.get("history") and el.get("role") in {"ListItem","DataItem","Text"}
                         and same(el,self.body) and el.get("pid") and el.get("pid")==area.get("pid"))
            if not history and (not el.get("proof") or el.get("role") not in {"Header","HeaderItem","Text","TitleBar"}):
                continue
            cx=round(el["x"]+el["w"]*.5)
            cy=round(el["y"]+el["h"]*.5)
            if (not x-16<=cx<=right+16 or cy>=top or job.inside((cx,cy))
                    or root_at((cx,cy))!=self.hwnd):
                continue
            if not history and same(el,self.item) and t<=cy<t+(b-t)*.29:
                headers.append(cy)
            if same(el,self.body):
                bodies.append(cy)
        return (len(headers)==1, bool(len(headers)==1 and any(cy>headers[0] for cy in bodies)))

    async def lookup(self,job,el,text):
        if (text!=self.item or not self.current(job) or self.receipt or self.pending or job.dialog.work.effect
                or not el or not field_proof.search_editor(el,job)):
            return None
        ticket=await field_proof.before(job,text)
        if not ticket:
            return None
        ticket.lookup=True
        if (ticket.matches(job,el,text) and await field_proof.after(job,ticket,empty=True) is True
                and self.current(job)):
            return ticket
        ticket.retire()
        return None

    async def editor(self,job,el):
        if self.pending or not self.current(job) or job.dialog.work.effect or not el or not field_proof.ordinary(el):
            return None
        if not el.get("runtime") or not el.get("pid") or not el.get("w"):
            return None
        self.field=dict(el)
        header,existing=await self.visible(job)
        if not header or existing:
            return None
        ticket=await field_proof.before(job,self.body)
        if (not ticket or not ticket.matches(job,el,self.body)
                or await field_proof.after(job,ticket,empty=True) is not True):
            return None
        return ticket

    def eligible(self,job,cmd,hit):
        data=hit.element or {}
        if (not self.receipt or job.skips or job.dialog.work.effect or not self.current(job)
                or cmd.verb!="click" or cmd.args.get("button","left")!="left" or cmd.args.get("count",1)!=1
                or hit.role!="Button"
                or job.locator.bound!=self.hwnd or hit.label.casefold() not in _BUTTON
                or not job.locator.verify() or root_at((hit.x,hit.y))!=self.hwnd):
            return False
        if self.surface:
            return self.surface.eligible(job,hit)
        if (hit.method not in {"控件","窗口控件"} or not same(data,hit.label) or data.get("pid")!=self.receipt.pid
                or not send_button(data)):
            return False
        return self.near_editor(hit.x,hit.y)

    def near_editor(self,x,y):
        return self.adjacent(self.field,x,y)

    @staticmethod
    def adjacent(f,x,y):
        return bool(f and f["x"]-12<=x<=f["x"]+f["w"]+142 and
                    f["y"]-10<=y<=f["y"]+f["h"]+116)

    async def verify(self,job,cmd,hit):
        if self.pending and not self.receipt and not await self.recover(job):
            return False
        if not self.eligible(job,cmd,hit):
            return False
        if await self.visible(job)!=(True,False) or await field_proof.after(job,self.receipt) is not True:
            return False
        return self.eligible(job,cmd,hit)

    def consume(self,job):
        # Persist at-most-once intent before control can leave this process.
        job.dialog.work.effect="issued"
        job.dialog.work.effect_app=self.app
        job.dialog.work.effect_time=int(time.time())
        job.dialog.work.field_session=None
        job.dialog.work.effect_view=self
        self.button=None
        self.receipt.retire()
        self.receipt=None
        job.save()

    async def observe(self,job):
        for delay in (0,.16,.35,.6):
            if delay:
                await asyncio.sleep(delay)
            if not self.current(job):
                return False
            if await self.visible(job)==(True,True):
                job.dialog.work.effect="observed"
                job.dialog.work.effect_view=None
                job.save()
                return True
        return False
