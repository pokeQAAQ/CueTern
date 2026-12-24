"""Compile a small sequence of explicit low-risk instructions.

Only fresh user text is admitted. No model, OCR, prior assistant message,
question label or checkpoint can introduce a new step. A partial match never
executes the recognized prefix on its own.
"""
from dataclasses import dataclass
import re

import win32gui
from intents import Request,parse as native_request
import launch
import pilot
from pilot import parse as exact_intent,_PRIVATE
from locator import RISKY
from steer import key

_JOIN=re.compile(r"(?:[,，。；;、]\s*)?(?:然后再?|接着再?|之后再?|接下来|最后再?|并且|再(?=打开|启动|切到|点击|点开|点一下|新建|搜|查|返回|放大|缩小|定位)|并(?=打开|启动|新建|搜|点击))[,，、\s]*|[；;]\s*|[,，]\s*(?=新建|新开|打开|启动|点击|点一下|搜索|查一下|定位地址栏|返回上一页|放大网页|缩小网页)")
_SKIP=re.compile(r"不|别|除非|如果|假如|否则|条件|不要|取消|等一下|错了|改成|替换|先看|只说|告诉我|是否|怎么|请问|关闭(?!游戏公告|公告|弹窗|弹框|提示)|而是|先别|一旦|只要|或者|也许|不要|不能|[？?\n\r\\|｜]")
_QUOTED=re.compile(r"「[^」]*」|『[^』]*』|“[^”]*”|‘[^’]*’|\"[^\"]*\"|'[^']*'")


@dataclass(frozen=True)
class Part:
    text:str
    action:Request|None=None


def compile_steps(text,spoken=False):
    if not 4<len(text)<360 or _SKIP.search(text) or _PRIVATE.search(text) or RISKY.search(text):
        return None
    # Never turn part of a query or a quoted button name into a second command.
    if any(_JOIN.search(m[0]) for m in _QUOTED.finditer(text)):
        return None
    if any(c in _QUOTED.sub("",text) for c in "“”‘’「」『』\"'"):
        return None
    fragments=[t.strip(" \t,，。！!、；;") for t in _JOIN.split(text)]
    if not 2<=len(fragments)<=8 or not all(fragments):
        return None
    steps=[]
    actions=False
    has_browser=None
    for i,frag in enumerate(fragments):
        app=native_request(frag,spoken=spoken)
        if app and (app.tail or app.kind not in {"app","browser"}):
            return None
        if not app:
            pair=launch.app_request(frag)
            if pair and not pair[1] and pair[0]!=launch.MUMU:
                app=Request("app",pair[0])
        if app:
            if actions or not launch.TARGETS[app.name][0].is_file():
                return None
            has_browser=app.name in ("Edge","Chrome")
        else:
            intent=exact_intent(frag,has_browser is not False)
            if not intent:
                return None
            if intent.kind=="search" and i!=len(fragments)-1:
                return None
            actions=True
        if steps and key(frag)==key(steps[-1].text):
            return None
        steps.append(Part(frag,app))
    return Sequence(steps)


class Sequence:
    """Consume real receipts immediately. A pause never repeats a delivered step."""
    def __init__(self,steps):
        self.steps=steps
        self.index=0
        self.window=0
        self.restored=False
        self.delivered=False
        self.awaiting_field=False

    @property
    def current(self):
        return self.steps[self.index] if self.index<len(self.steps) else None

    def sync(self,job):
        plan=job.dialog.plan
        plan.steps=[s.text[:64] for s in self.steps]
        plan.done=self.index
        plan.notes=[]
        job.publish()

    def advance(self,job):
        if not self.current:
            return
        self.index+=1
        self.awaiting_field=False
        self.delivered=True
        job.dialog.work.selected.pop("control",None)
        self.sync(job)

    def prepare(self,job):
        self.sync(job)
        if self.awaiting_field:
            return "paused","已在地址栏输入，尚未确认提交。请直接说新的搜索要求。"
        if self.current and not self.current.action:
            if self.restored:
                return "paused","已保留进度。窗口可能变了，请重新说出下一步。"
            active=win32gui.GetForegroundWindow()
            if self.window and self.window!=active:
                return "paused","窗口已切换。切回原窗口后说「继续」。"
            self.window=active
            browser=bool(pilot.browser_at(active))
            if not all(exact_intent(s.text,browser) for s in self.steps[self.index:]):
                return "paused","当前窗口与后面的要求不匹配，已停止。"
        return None

    def message(self):
        return "已执行全部 "+str(len(self.steps))+" 步，最后一步是「"+self.steps[-1].text[:48]+"」。"


async def launch_prefix(seq,job):
    """Open only the complete, recognized application clauses."""
    seq.sync(job)
    if seq.restored and seq.current:
        return "paused","上次任务进度已保留。为避免操作其他窗口，请说出下一步要求。"
    while seq.current and seq.current.action:
        if job.kill.stopped:
            return "paused","已经暂停。"
        app=seq.current.action
        result=await job.open_requested_app(app.name,"")
        job.started_app=None
        if not result or result[0]!="done":
            return result or ("paused","还没确认 "+app.name+" 的窗口，不继续后面的操作。")
        seq.window=win32gui.GetForegroundWindow()
        if seq.window not in launch.windows(app.name):
            return "paused","刚才打开的窗口已切换，请切回后继续。"
        seq.advance(job)
    if not seq.current:
        return "done",seq.message()
    return None
