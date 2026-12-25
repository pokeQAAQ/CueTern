"""Read-only receipts for text just typed into one focused Windows editor.

This is not an input gate. No credentials, field values or screenshots are
requested from the helper. Only literal equality is a positive receipt.
"""
import asyncio
from dataclasses import dataclass, field
import re
import time

import win32gui
from freefall.commands import MAX_TYPE_CHARS
from freefall.decide.local import risky
import goal


@dataclass(slots=True)
class Ticket:
    hwnd:int
    runtime:str
    pid:int
    _token:str=field(repr=False)
    _expected:str=field(repr=False)
    _job:int=field(repr=False)
    _native:object=field(repr=False)
    _expires:float=field(repr=False)
    lookup:bool=False

    def retire(self):
        self._expected=""
        self._expires=0

    def matches(self,job,editor,text):
        """Validate a second independent UIA focus reading at dispatch time."""
        return bool(self._job==id(job) and self._expected==text and self._expires>time.monotonic()
                    and _ready(job,self.hwnd,self._native) and editor and editor.get("runtime")==self.runtime
                    and editor.get("pid")==self.pid and (search_editor(editor,job) if self.lookup else ordinary(editor)))


def search_editor(editor,job=None):
    """A local application search role. Browser toolbars never qualify here."""
    from search_entry import search_control
    label=(editor.get("name") or "")+" "+(editor.get("aid") or "")
    if (editor.get("role")!="Edit" or not editor.get("enabled") or editor.get("secure") is not False
            or not editor.get("runtime") or editor.get("toolbar") or goal.PRIVATE.search(label)
            or risky(label) or re.search(r"地址栏|网址栏|密码|控制台|命令行|addressbar|urlbar|omnibox|password",label,re.I)):
        return False
    if search_control(editor) or (editor.get("searchRole") and not editor.get("name")):
        return True
    # Some desktop clients expose only an exact accessible name. A name
    # never binds a general search field. This exception needs the same
    # unique, bounded edit found in the current verified application.
    path=getattr(job,"field_path",None)
    bound=getattr(path,"plain_search",None)
    if bound and not editor.get("aid") and editor.get("pid"):
        import locator
        return bool(path.action.current(job) and locator._same_control(bound,editor))
    # Compound Windows/Qt identifiers may be prefixed by the containing panel.
    # A label without a corroborating search role or exact leaf ID is insufficient.
    leaf=re.split(r"[.\\/:]",editor.get("aid") or "")[-1]
    leaf=re.sub("[-_ ]","",leaf).casefold()
    name=re.sub(r"\s+","",editor.get("name") or "").casefold()
    return bool(re.fullmatch(r"(?:搜索|查找)(?:框|栏|联系人)?|search(?:box|contacts)?|find",name)
                and leaf in {"searchbar","searchedit","searchbox","searchfield","searchinput",
                             "searchlineedit","searchtextbox","findbox","findedit"})


def ordinary(editor):
    label=(editor.get("name") or "")+" "+(editor.get("aid") or "")
    return bool(editor.get("role")=="Edit" and editor.get("enabled") and editor.get("secure") is False
                and not editor.get("toolbar") and not editor.get("searchRole") and not goal.PRIVATE.search(label)
                and not risky(label) and not re.search(
                    r"密码|签名|代码|命令|控制台|终端|shell|console|command|script|path|地址|网址|搜索|查找|收件人|金额|账号|账户|"
                    r"password|search|findbox|addressbar|urlbar|omnibox|recipient|account|amount",
                    label,re.I))


async def named_edit(job,text):
    """Bind a fresh user literal to the ordinary editor the user actually named."""
    if (not job.live or job.demo or job.dialog.restored or job.dialog.work.mode!="new"
            or job.kill.stopped or not job.locator or not text or risky(text) or goal.PRIVATE.search(text)):
        return None
    source=job.dialog.work.utterance
    if text not in goal.typed_literals(source) or goal.PRIVATE.search(source):
        return None
    first=await job.locator.native.ask(dict(op="focus",x=0,y=0))
    if not first or not ordinary(first[0]):
        return None
    editor=first[0]
    name=editor.get("name","").strip()
    if not name or name not in goal.external_text(source):
        return None
    ticket=await before(job,text)
    if not ticket or not ticket.matches(job,editor,text):
        return None
    return ticket,name


def _ready(job,hwnd,native):
    if job.kill.stopped:
        raise asyncio.CancelledError
    return (job.live and not job.demo and hwnd and hwnd!=job.panel and job.locator
            and native is job.locator.native and hwnd==win32gui.GetForegroundWindow())


async def before(job,text:str)->Ticket|None:
    """Pin a writable, non-password field without reading its original contents."""
    if (not isinstance(text,str) or not 1<=len(text)<=MAX_TYPE_CHARS or
            "\0" in text or re.search(r"[\ud800-\udfff]",text)):
        return None
    try:
        native=job.locator.native
        hwnd=win32gui.GetForegroundWindow()
        if not _ready(job,hwnd,native):
            return None
        expires=time.monotonic()+30
        reply=await native.ask(dict(op="fieldFocus",hwnd=hwnd))
        if not _ready(job,hwnd,native) or time.monotonic()>=expires:
            return None
        if not isinstance(reply,list) or len(reply)!=1 or not isinstance(reply[0],dict):
            return None
        item=reply[0]
        if set(item)!={"runtime","pid","token"}:
            return None
        runtime,pid,token=item["runtime"],item["pid"],item["token"]
        if (type(pid) is not int or pid<=0 or not isinstance(runtime,str) or
                not re.fullmatch(r"-?[0-9]{1,10}(?:\.-?[0-9]{1,10}){0,63}",runtime) or
                not isinstance(token,str) or not re.fullmatch(r"[0-9a-f]{32}",token)):
            return None
        return Ticket(hwnd,runtime,pid,token,text,id(job),native,expires)
    except asyncio.CancelledError:
        raise
    except Exception:
        return None


async def after(job,ticket:Ticket|None,*,empty=False)->bool|None:
    """True for exact equality, False for an observed mismatch, None if unknown.

    A caller may sample again while waiting for a paint. This function never
    replays an input, changes focus or submits anything.
    """
    if not isinstance(ticket,Ticket):
        visual=getattr(getattr(job,"field_path",None),"visual",None)
        if visual and ticket and ticket is visual.ticket:
            return await ticket.check(job,empty)
        return None
    def current():
        return (ticket._job==id(job) and time.monotonic()<ticket._expires
                and _ready(job,ticket.hwnd,ticket._native))
    try:
        if current():
            data=await ticket._native.ask(dict(op="sameField",hwnd=ticket.hwnd,runtime=ticket.runtime,
                                               pid=ticket.pid,token=ticket._token,expected="" if empty else ticket._expected))
            if current() and isinstance(data,list) and len(data)==1 and type(data[0]) is bool:
                return data[0]
    except asyncio.CancelledError:
        ticket.retire()
        raise
    except Exception:
        pass
    ticket.retire()
    return None


@dataclass(repr=False)
class PendingWrite:
    """One possible write, never a capability to retype or submit.

    UIA can lag a successful Windows input call. Only retain the value in
    memory until this editor reports it or the user changes the task.
    """
    hwnd:int
    runtime:str
    pid:int
    text:str
    sent:bool=False

    @classmethod
    def start(cls,ticket):
        return cls(ticket.hwnd,ticket.runtime,ticket.pid,ticket._expected)

    async def observed(self,job):
        if not self.hwnd or job.kill.stopped or self.hwnd!=win32gui.GetForegroundWindow():
            return False
        fresh=await before(job,self.text)
        if not fresh:
            return False
        try:
            return ((fresh.hwnd,fresh.pid,fresh.runtime)==(self.hwnd,self.pid,self.runtime)
                    and await after(job,fresh) is True)
        finally:
            fresh.retire()


def repeat_requested(request):
    instructions=goal.external_text(request)
    return (not re.search("不|别|禁止|无需|避免|勿|取消|只|[吗?？]",instructions) and
            bool(re.search("连续输入两次|再输入一次|输入两次|重复输入一次",instructions)))


async def settle(job,ticket):
    """Wait for a delayed accessibility update without posting more input."""
    for delay in (0,.06,.14,.28):
        if delay:
            await asyncio.sleep(delay)
        if job.kill.stopped:
            raise asyncio.CancelledError
        same=await after(job,ticket)
        if same is not False:
            return same
    return False
