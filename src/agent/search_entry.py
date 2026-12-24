"""A short-lived, per-command receipt for search text and its one Return."""
import asyncio
from dataclasses import dataclass
import re
import time

import win32gui
from locator import RISKY,field_match
import pilot
import web_intent


def explicit_query(text):
    """Match a direct search or a named search box with an explicit submit."""
    if (not text or len(text)>300 or web_intent._NEGATIVE.search(text)
            or web_intent._PRIVATE.search(text) or any(c in text for c in "\r\n\t|")):
        return ""
    direct=web_intent.parse(text,simple=True)
    if direct and direct.steps[0].kind=="search":
        value=direct.steps[0].value
        if value in text and web_intent.safe_phrase(value):
            return value
    m=re.search(r"(?:搜索框|搜索栏|搜索输入框|搜索框里|查找框|地址栏)(?:里|内|中)?\s*[,，]?\s*"
                r"(?:输入一下|输入|键入|填入|写入)\s*[「“\"]?(.{1,90}?)[」”\"]?\s*[,，]?\s*"
                r"(?:然后|并且|并|再|之后)?\s*(?:按下|按|敲|点击)?(?:回车键?|提交搜索|搜索按钮|进行搜索)"
                r"(?:[ ，,。!！]|然后|并|再|后|$)",text)
    if m and web_intent.safe_phrase(m[1].strip()):
        return m[1].strip()
    return ""


def enter(cmd):
    return cmd.verb=="press" and cmd.args.get("keys") in (["return"],["enter"])


def search_control(el):
    """Windows search role, or corroborating exact automation ID and caption."""
    if not el.get("runtime") or not field_match(el,"search"):
        return False
    if el.get("searchRole"):
        return True
    aid=re.sub(r"[-_ ]","",el.get("aid") or "").lower()
    name=re.sub(r"\s+","",el.get("name") or "").lower()
    return bool(aid in {"searchbox","searchfield","searchinput","searchtextbox","findbox","findtext","findinpage"}
                and re.fullmatch(r"(?:(?:站内|系统|页面|网页|应用|本页)?(?:搜索|查找)(?:栏|框|输入框)?|search(?:box|field)?|findinpage)",name))


@dataclass(frozen=True)
class Field:
    hwnd:int
    runtime:str
    address:bool
    name:str
    aid:str
    query:str


class SearchEntry:
    def __init__(self,job):
        self.job=job
        self.pending=self.current=self.sent=None
        self.command=None
        self.until=0
        self.blocked=False
        self.query=""
        flow=job.dialog.work
        if job.live and not job.demo and not job.point and not job.dialog.restored and flow.mode=="new":
            self.query=explicit_query(flow.utterance)

    async def focus(self,query):
        job=self.job
        hwnd=win32gui.GetForegroundWindow()
        if job.kill.stopped or not hwnd or hwnd==job.panel or not job.locator:
            return None
        data=await job.locator.native.ask(dict(op="focus",x=0,y=0))
        if not data or hwnd!=win32gui.GetForegroundWindow() or job.kill.stopped:
            return None
        el=data[0]
        name,aid=el.get("name") or "",el.get("aid") or ""
        if (el.get("secure") or not el.get("enabled") or el.get("role") not in {"Edit","ComboBox"}
                or RISKY.search(name+" "+aid) or web_intent._PRIVATE.search(name)):
            return None
        address=bool(el.get("toolbar") and pilot.browser_at(hwnd) and field_match(el,"address"))
        runtime=el.get("runtime","")
        if not address and not search_control(el):
            return None
        return Field(hwnd,runtime,address,name,aid,query)

    async def same(self,origin):
        if not origin or time.monotonic()>self.until:
            return False
        if await self.focus(origin.query)!=origin:
            return False
        req=dict(op="sameQuery" if origin.address else "sameSearch",query=origin.query,
                 runtime=origin.runtime,hwnd=origin.hwnd)
        result=await self.job.locator.native.ask(req)
        return (result==[True] and not self.job.kill.stopped and
                win32gui.GetForegroundWindow()==origin.hwnd and time.monotonic()<=self.until)

    async def prepare(self,cmd):
        self.command=self.current=None
        job=self.job
        p=job.pilot
        if p and not p.disabled and p.issued:
            # LocalPilot verifies the toolbar and the exact query before and
            # after gate evaluation. It owns its own sequence receipts.
            if (p.intent.kind=="search" and p.field and p.check() and p.hwnd==win32gui.GetForegroundWindow()
                    and ((cmd.verb=="type" and p.step==2 and cmd.args.get("text")==p.intent.value)
                         or (enter(cmd) and p.step==3))):
                self.command=cmd
            return True
        if not self.query:
            return True
        if cmd.verb=="type" and cmd.args.get("text")==self.query:
            self.pending=None
            field=await self.focus(self.query)
            if field:
                if self.sent and self.sent.hwnd==field.hwnd:
                    return False
                self.command,self.current=cmd,field
                self.blocked=False
        elif enter(cmd) and self.pending:
            for delay in (0,.07,.14):
                if delay:
                    await asyncio.sleep(delay)
                if await self.same(self.pending):
                    self.command,self.current=cmd,self.pending
                    return True
            self.invalidate()
            return False
        elif enter(cmd) and self.blocked:
            return False
        elif cmd.verb in {"press","click","double","type","drag","hold"}:
            self.pending=None
            self.blocked=False
        return True

    def invalidate(self):
        self.pending=self.current=self.command=None
        self.blocked=True

    def delivered(self,cmd):
        if not self.current:
            return
        if cmd.verb=="type":
            self.until=time.monotonic()+8
            self.pending=self.current
        elif enter(cmd):
            self.sent=self.current
            self.blocked=True
            self.pending=None
        self.current=self.command=None

    def permits(self,cmd):
        return (self.command is cmd and not self.job.kill.stopped and
                (not self.current or self.current.hwnd==win32gui.GetForegroundWindow()))
