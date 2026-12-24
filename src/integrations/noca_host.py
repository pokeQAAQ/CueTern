"""Windows UIA bridge in a private, disposable process.

Uses the pinned upstream NOCA backend and its own comtypes/pydantic versions.
No server, endpoint, arbitrary command, global key injection or value writes.
Only the exact foreground control prepared in this pipe can be operated.
"""
import json
from pathlib import Path
import secrets
import sys
import time

ROOT=Path(__file__).resolve().parent
sys.path[:0]=[str(ROOT/"noca_runtime"),str(ROOT/"vendor"/"noca"/"controllers")]
sys.coinit_flags=0

from computer_controller.platforms.windows.semantic import (
    ComtypesUiaBackend, UiaPattern as Pattern, SemanticActionName as Action)
import win32gui


def root_at(point):
    child=win32gui.WindowFromPoint(point)
    return win32gui.GetAncestor(child,2) if child else 0


def metadata(info):
    return (info.process_id,info.runtime_id,info.control_type,info.automation_id,info.name,info.bounds)


def supported(info,patterns):
    role=info.control_type.removeprefix("ControlType.")
    if role=="Edit" and info.focusable:
        return None,Action.FOCUS
    if role in {"TabItem","RadioButton","ListItem","TreeItem"} and Pattern.SELECTION_ITEM in patterns:
        return Pattern.SELECTION_ITEM,Action.SELECT
    if role=="Button" and Pattern.INVOKE in patterns:
        return Pattern.INVOKE,Action.INVOKE
    return None


class Controls:
    def __init__(self):
        self.driver=ComtypesUiaBackend()
        self.pending=None

    def locate(self,request,deadline):
        hwnd=request["hwnd"]
        pos=request["x"],request["y"]
        if (not hwnd or win32gui.GetForegroundWindow()!=hwnd or win32gui.IsIconic(hwnd)
                or root_at(pos)!=hwnd):
            return None
        # NOCA exposes info, patterns and perform for a UIAutomationClient
        # element. Resolve the exact element via the same owner's UIA instance
        # to avoid collecting all controls or another application's text.
        api=self.driver._automation
        point=self.driver._uia_module.tagPOINT(*pos)
        node=api.ElementFromPoint(point)
        for _ in range(4):
            if not node or self.driver.is_protected(node,deadline):
                return None
            info=self.driver.info(node,deadline)
            role=info.control_type.removeprefix("ControlType.")
            if role==request["role"]:
                if (info.offscreen is not False or info.password or info.enabled is not True or
                        not info.runtime_id or not info.bounds or not info.process_id):
                    return None
                if ((info.name or "").strip()!=request["name"] or
                        (info.automation_id or "")!=request["aid"] or info.process_id!=request["pid"]):
                    return None
                l,t,w,h=info.bounds
                if not l<=pos[0]<l+w or not t<=pos[1]<t+h:
                    return None
                if any(abs(a-b)>2 for a,b in zip(info.bounds,request["bounds"])):
                    return None
                return node,info
            if role in {"Window","Document","Pane"}:
                return None
            node=api.ControlViewWalker.GetParentElement(node)
        return None

    def prepare(self,request):
        self.pending=None
        deadline=time.monotonic_ns()+650_000_000
        found=self.locate(request,deadline)
        if not found:
            return dict(state="changed")
        node,info=found
        patterns=self.driver.patterns(node,deadline) if request["role"]!="Edit" else ()
        operation=supported(info,patterns)
        if not operation:
            return dict(state="unsupported")
        token=secrets.token_hex(16)
        self.pending=(token,time.monotonic()+1.25,metadata(info),request,operation)
        return dict(state="ready",token=token,method=operation[1].value)

    def region(self,request,deadline):
        hwnd=request["hwnd"]
        point=request["x"],request["y"]
        if (not hwnd or win32gui.GetForegroundWindow()!=hwnd or root_at(point)!=hwnd or
                win32gui.IsIconic(hwnd) or not 0<=request["destination"]<=100):
            return None
        api=self.driver._automation
        node=api.ElementFromPoint(self.driver._uia_module.tagPOINT(*point))
        for _ in range(35):
            if not node or time.monotonic_ns()>=deadline or self.driver.is_protected(node,deadline):
                return None
            identity=".".join(str(i) for i in node.GetRuntimeId())
            if identity==request["runtime"]:
                if node.CurrentIsOffscreen or not node.CurrentIsEnabled:
                    return None
                scroll=self.driver._pattern(node,Pattern.SCROLL,deadline,optional=True)
                if (not scroll or not scroll.CurrentVerticallyScrollable or
                        abs(scroll.CurrentVerticalScrollPercent-request["percent"])>=.15):
                    return None
                return scroll
            node=api.ControlViewWalker.GetParentElement(node)
        return None

    def prepare_scroll(self,request):
        self.pending=None
        if not self.region(request,time.monotonic_ns()+620_000_000):
            return dict(state="unsupported")
        token=secrets.token_hex(16)
        self.pending=(token,time.monotonic()+1.1,None,request,(Pattern.SCROLL,None))
        return dict(state="ready",token=token,method="scroll")

    def apply(self,token):
        prepared,self.pending=self.pending,None
        if not prepared or token!=prepared[0] or time.monotonic()>=prepared[1]:
            return dict(state="expired")
        _,until,identity,request,(pattern,operation)=prepared
        deadline=time.monotonic_ns()+650_000_000
        if pattern==Pattern.SCROLL:
            scroll=self.region(request,deadline)
            if (not scroll or time.monotonic()>=until or time.monotonic_ns()>=deadline or
                    win32gui.GetForegroundWindow()!=request["hwnd"] or
                    root_at((request["x"],request["y"]))!=request["hwnd"]):
                return dict(state="changed")
            # Use NOCA's UIA connection and the same one-use identity check.
            # -1 leaves the horizontal position unchanged. The worker checks
            # the new vertical percentage before considering the move done.
            scroll.SetScrollPercent(-1.0,float(request["destination"]))
            return dict(state="acted",method="scroll")
        found=self.locate(request,deadline)
        if not found or metadata(found[1])!=identity:
            return dict(state="changed")
        node,info=found
        if pattern is not None and pattern not in self.driver.patterns(node,deadline):
            return dict(state="changed")
        if operation==Action.FOCUS and not info.focusable:
            return dict(state="changed")
        if (time.monotonic()>=until or time.monotonic_ns()>=deadline or
                win32gui.GetForegroundWindow()!=request["hwnd"] or
                root_at((request["x"],request["y"]))!=request["hwnd"]):
            return dict(state="changed")
        if (operation==Action.FOCUS and info.focused or operation==Action.SELECT and
                self.driver.pattern_state(node,pattern,deadline)):
            return dict(state="acted",verified=True,already=True,method=operation.value)
        # Any exception from here onward is an ambiguous result. Calling the
        # same action again could toggle a state or submit a duplicate.
        self.driver.perform(node,pattern,operation,None,deadline)
        verified=None
        if operation in {Action.FOCUS,Action.SELECT}:
            for _ in range(4):
                if operation==Action.FOCUS:
                    verified=self.driver.focus_state(node,deadline).focused is True
                else:
                    verified=bool(self.driver.pattern_state(node,pattern,deadline))
                if verified:
                    break
                time.sleep(.035)
        return dict(state="acted",verified=verified,already=False,method=operation.value)


def send(value):
    print(json.dumps(value,ensure_ascii=True,separators=(",",":")),flush=True)


def main():
    controls=Controls()
    try:
        send({"state":"connected" if controls.driver.is_ready() else "unavailable"})
        for line in sys.stdin:
            applying=False
            try:
                msg=json.loads(line)
                if msg["op"]=="close":
                    break
                if msg["op"]=="prepare":
                    send(controls.prepare(msg))
                elif msg["op"]=="prepareScroll":
                    send(controls.prepare_scroll(msg))
                elif msg["op"]=="apply":
                    applying=True
                    send(controls.apply(msg["token"]))
                else:
                    send({"state":"unsupported"})
            except Exception as exc:
                controls.pending=None
                send({"state":"unknown" if applying else "unavailable","error":type(exc).__name__})
    finally:
        controls.driver.close()


if __name__=="__main__":
    main()
