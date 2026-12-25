"""One private stdio connection per panel. A stopped plan is never resumed blindly."""
import argparse
import asyncio
import time
import json
import os
from pathlib import Path
import re
import sys
import threading
from types import SimpleNamespace

import win32gui
from freefall._win32 import ensure_dpi_aware
from freefall.act.backend import make_input_backend
from freefall.act.executor import Executor, ExecResult
from freefall.act.interrupt import UserInputMonitor
from freefall.act.windows import WindowsBackend
from freefall.brain import Brain, BrainConfig
from freefall.capture.backends import make_backend
from freefall.capture.capturer import Capturer
from freefall.capture.displays import cursor_position, pick_display, display_at
from freefall.capture.ring import FrameRing
from freefall.cli import watch_user_input
from freefall.clock import SessionClock
from service import PanelConfig as Config, DATA, credential, TOKEN_IN_TASK
from freefall.decide import get_decider
from freefall.providers import get_provider
from freefall.providers._http import aclose_all
from freefall.redact import redact
from freefall.safety import KillSwitch
from freefall.tasks import TaskStore
from freefall.types import DisplayGeometry
from dialog import Conversation, Checkpoint
from locator import Locator, Screen, Uncertain, Protected, Changed, RISKY, RepeatGuard, Native
from cooperate import Handoff
from economy import Planner, PROFILES
from freefall.commands import format_command
from freefall.safety.gate import Verdict
from speech import dictate, Listen, Steering, check_mic
from phone import Phone, interpret
import duplex
from live_asr import libraries as speech_libraries, prepare as prepare_recognizer, normalize
import launch
import app_windows
import goal
import research
import guidance
import surface
import field_proof
import field_action
from field_action import FieldAction
import field_path
import desktop_trail
import gpu
from pace import Momentum,caption
import desktop_scroll
import intent_plan
from freefall.act.mapping import Mapping
import decisions
import guides
from native_tasks import LocalRunner
from web_tasks import WebTasks
from search_entry import SearchEntry,enter
from freefall.brain.loop import STOPPED_BEFORE_SEND
from sequence import launch_prefix
from pilot import LocalPilot
import pilot as local_pilot
from noca_bridge import Bridge
from intents import command, technical, speech_names

ROOT = Path(__file__).resolve().parents[1]
OUT = sys.stdout
if __name__=="__main__":
    # Keep the IPC pipe exclusively for JSON. Some native speech libraries
    # print diagnostics to the C runtime's stdout, independently of Python.
    OUT=os.fdopen(os.dup(sys.stdout.fileno()),"w",encoding="utf-8",buffering=1)
    os.dup2(sys.stderr.fileno(),sys.stdout.fileno())
sys.stdout = sys.stderr

class PanelExecutor(Executor):
    def __init__(self, owner, *args, **kw):
        super().__init__(*args, **kw)
        self.owner = owner

    async def execute(self, cmd, frame):
        pilot=getattr(self.owner,"pilot",None)
        entry=getattr(self.owner,"entry",None)
        proof=entry.current if entry and self.live else None
        editor=None
        handoff=getattr(self.owner,"field_action",None)
        bound=getattr(self.owner,"web_window",0)
        if self.live and bound and win32gui.GetForegroundWindow()!=bound:
            self.owner.abort("partial","目标窗口已切换，保留刚才的进度。")
            raise asyncio.CancelledError()
        if self.live and cmd.verb=="scroll":
            ticket=getattr(self.owner,"scroll_ticket",None)
            pos=tuple(round(v) for v in Mapping.for_frame(frame).to_global(cmd.args["x"],cmd.args["y"]))
            hwnd=ticket.window if ticket else win32gui.GetForegroundWindow()
            if (not desktop_scroll.available(hwnd,self.owner,pos) or
                    (ticket and not await ticket.verify(self.owner,cmd,frame))):
                self.owner.scroll_ticket=None
                self.owner.brain.observe_again("滚动区域有变化，重新查看当前画面。")
                return ExecResult(cmd,error=STOPPED_BEFORE_SEND)
            bridge=getattr(self.owner,"bridge",None)
            if ticket and bridge and hasattr(bridge,"scroll") and ticket.destination is not None:
                outcome=await bridge.scroll(self.owner,ticket)
                if outcome:
                    self.owner.scroll_ticket=None
                    # After an uncertain COM reply, observe the position first.
                    # Never double a potentially completed movement with a wheel.
                    ticket.posted=outcome["state"] in {"acted","unknown"}
                    if not ticket.posted:
                        self.owner.brain.observe_again("列表已变化，重新定位滚动区域。")
                        return ExecResult(cmd,error=STOPPED_BEFORE_SEND)
                    return ExecResult(cmd,posted_t=self.clock.now(),injected=True)
                if not await ticket.verify(self.owner,cmd,frame):
                    self.owner.scroll_ticket=None
                    self.owner.brain.observe_again("滚动前窗口已经改变。")
                    return ExecResult(cmd,error=STOPPED_BEFORE_SEND)
            self.backend.locked_target=hwnd
            try:
                result=await super().execute(cmd,frame)
            finally:
                self.backend.locked_target=0
                self.owner.scroll_ticket=None
            if ticket:
                ticket.posted=result.error is None and result.injected
            return result
        if proof:
            valid=(await entry.same(proof) if enter(cmd) else
                   cmd.verb=="type" and cmd.args["text"]==proof.query and await entry.focus(proof.query)==proof)
            if not valid or self.owner.kill.stopped or self.owner.brain._stopping():
                entry.invalidate()
                self.owner.brain.observe_again("原输入框或内容已改变，未执行。请先查看新画面，不要重复提交。")
                return ExecResult(cmd,error=STOPPED_BEFORE_SEND)
        if self.live and pilot and not pilot.disabled and pilot.issued and cmd.verb in {"click","double","press","type"}:
            if not pilot.allow_post(cmd):
                self.owner.abort("paused","操作前目标发生变化，未继续。")
                raise asyncio.CancelledError()
            self.backend.locked_target=pilot.hwnd
            if pilot.intent.kind=="search" and pilot.step>1 and (
                    not await pilot.address() or (pilot.step==3 and not await pilot.search_matches())):
                self.owner.abort("paused","搜索框或内容已变化，未继续。")
                raise asyncio.CancelledError()
        if self.live and cmd.verb=="type":
            target=win32gui.GetForegroundWindow()
            focused=await self.owner.locator.native.ask(dict(op="focus",x=0,y=0))
            pinned=getattr(self.owner,"pinned_edit",None)
            self.owner.pinned_edit=None
            if pinned and pinned[0] is cmd:
                editor=pinned[1]
                if not editor.matches(self.owner,focused[0] if focused else None,cmd.args["text"]):
                    editor.retire()
                    self.owner.edit_issue="field_changed"
                    self.owner.brain.observe_again("指定的编辑框已变动，正在重新查找。")
                    return ExecResult(cmd,error=STOPPED_BEFORE_SEND)
            if handoff and cmd.args["text"]!=handoff.body:
                if (not editor or not editor.lookup or cmd.args["text"]!=handoff.item
                        or not handoff.current(self.owner) or handoff.receipt
                        or await field_proof.after(self.owner,editor,empty=True) is not True):
                    self.owner.brain.observe_again("对象名称只写入当前应用内已核实的空搜索框。先重新检查焦点。")
                    return ExecResult(cmd,error=STOPPED_BEFORE_SEND)
            elif handoff:
                if (not editor or not handoff.current(self.owner) or
                        await handoff.visible(self.owner)!=(True,False) or
                        await field_proof.after(self.owner,editor,empty=True) is not True):
                    self.owner.brain.observe_again("无法核实当前编辑对象，未输入正文。先核对当前任务的标题。")
                    return ExecResult(cmd,error=STOPPED_BEFORE_SEND)
            if focused and focused[0].get("secure"):
                self.owner.brain.redirect(skip=True)
                return ExecResult(cmd,error="protected input")
            if not proof and not (pilot and not pilot.disabled and pilot.issued):
                strategy=getattr(self.owner,"strategy",None)
                if strategy and strategy.app and strategy.scope=="desktop":
                    # No unrelated foreground window may receive the user's data.
                    # A real app transition must be observed before typing.
                    app_ok=app_windows.matches(target,strategy.app)
                    if not app_ok and not goal.matches_transition(self.owner.request,strategy.app,target):
                        self.owner.brain.observe_again("当前前台不是指定应用。先切换到指定应用，再定位输入位置。")
                        return ExecResult(cmd,error=STOPPED_BEFORE_SEND)
                if not editor:
                    editor=await field_proof.before(self.owner,cmd.args["text"])
            if target!=win32gui.GetForegroundWindow():
                self.owner.abort("paused","输入前窗口改变，请检查目标。")
                raise asyncio.CancelledError()
            initial=focused[0] if focused else {}
            changed=editor and ((initial.get("pid") and editor.pid!=initial["pid"]) or
                                (initial.get("runtime") and editor.runtime!=initial["runtime"]))
            hint=self.owner.focus_hint
            if hint and (target,initial.get("pid"),initial.get("runtime"),initial.get("name"))!=hint:
                changed=True
            if changed or self.owner.kill.stopped or self.owner.brain._stopping():
                if editor:
                    editor.retire()
                self.owner.edit_issue="field_changed"
                if changed:
                    self.owner.brain.observe_again("指定的编辑框已变动，尚未输入。")
                return ExecResult(cmd,error=STOPPED_BEFORE_SEND)
            last=self.owner.dialog.work.last_write
            same_field=last and target==last.hwnd and (not editor or
                       (editor.pid,editor.runtime)==(last.pid,last.runtime))
            if (same_field and cmd.args["text"]==last.text and
                    not field_proof.repeat_requested(self.owner.request)):
                # Rephrasing a model command cannot cause a second insertion.
                # A new user task or a different editor gets its own receipt.
                try:
                    same=await field_proof.after(self.owner,editor) if editor else None
                finally:
                    if editor:
                        editor.retire()
                if same:
                    self.owner.edit_issue="retype"
                    self.owner.brain.observe_again("原输入框仍与要求完全相同，未重复输入。只观察后续结果或处理其他步骤。")
                else:
                    self.owner.dialog.work.pending_write=last
                    self.owner.brain.observe_again("已输入过，原编辑框现有内容有变化。不要重复输入或提交。")
                return ExecResult(cmd,error=STOPPED_BEFORE_SEND)
            self.backend.expected_target = target
        if self.live and cmd.verb in {"click", "double"}:
            # Re-probe before any posting path, including a supported app
            # action and the accessibility bridge.
            probe=getattr(self.owner.locator,"recheck",None)
            if probe and not await probe():
                if handoff:
                    handoff.button=None
                self.owner.brain.observe_again("执行前控件或遮挡发生变化，正在重新观察。")
                return ExecResult(cmd,error=STOPPED_BEFORE_SEND)
            if handoff and handoff.button is cmd:
                hit=self.owner.locator.checked[2]
                if not await handoff.verify(self.owner,cmd,hit):
                    handoff.button=None
                    self.owner.brain.observe_again("执行前对象或字段已变，未触发操作。")
                    return ExecResult(cmd,error=STOPPED_BEFORE_SEND)
                handoff.consume(self.owner)
                self.backend.locked_target=handoff.hwnd
                try:
                    result=await super().execute(cmd,frame)
                finally:
                    self.backend.locked_target=0
                if result.error is None and result.injected and await handoff.observe(self.owner):
                    self.owner.progress("已看到当前对象下出现新内容",True)
                    self.owner.brain.feedback.append("已核实编辑区上方出现了这段原文，不要再次发送。")
                elif (result.error is None and result.injected and handoff.surface
                        and handoff.current(self.owner)):
                    # The click is irrevocable. Allow just one hover and another
                    # measurement if pointer feedback is obscuring the footer.
                    handoff.surface.posted=True
                    self.owner.progress("已点击一次，正在核对结果",True)
                else:
                    self.owner.blocker="pending_effect"
                    self.owner.abort(*self.owner.partial())
                return result
            bridge=getattr(self.owner,"bridge",None)
            outcome=await bridge.dispatch(self.owner,cmd) if bridge else None
            if outcome:
                if getattr(self.owner,"field_path",None):
                    self.owner.field_path.proposed=""
                if outcome["state"]!="acted" or outcome.get("verified") is False:
                    changed=outcome["state"] in ("expired","changed")
                    self.owner.abort("paused","窗口或控件已变，之前的动作已作废。" if changed else
                                     "暂时无法确认控件的结果。请先检查，不会重复点击。")
                    raise asyncio.CancelledError()
                if pilot and pilot.issued==cmd.verb and not pilot.disabled:
                    pilot.semantic_method=outcome.get("method","")
                    pilot.delivered()
                # A successful Invoke has no generic UIA postcondition. Don't
                # issue the same press while a slow application paints.
                if outcome.get("method")=="invoke":
                    self.owner.brain.repeats.acknowledge()
                what={"focus":"已聚焦","select":"已选中","invoke":"已按下"}.get(outcome.get("method"),"已操作")
                self.owner.progress(what+"「"+self.owner.locator.checked[2].label[:18]+"」",True)
                return ExecResult(cmd,posted_t=self.clock.now(),injected=not outcome.get("already",False))
            if self.owner.kill.stopped or self.owner.brain._stopping():
                return ExecResult(cmd,error=STOPPED_BEFORE_SEND)
            if not self.owner.locator.verify():
                self.owner.brain.observe_again("画面已更新，旧点击未执行。请在新画面重新定位。")
                return ExecResult(cmd,error=STOPPED_BEFORE_SEND)
            if getattr(self.owner,"field_path",None):
                # Past this point input may have reached the OS even if
                # delivery is interrupted. No automatic replay is allowed.
                self.owner.field_path.proposed=""
        # An automatic escape belongs only to this one MuMu window. Lock each
        # physical key event to it, then return focus control to the next turn.
        hwnd=getattr(self.owner.brain,"back_window",0)
        if self.live and hwnd and cmd.verb=="press":
            self.owner.brain.back_window=0
            if (cmd.args.get("keys") not in (["escape"],["esc"]) or hwnd!=win32gui.GetForegroundWindow()
                    or not decisions.game_window(hwnd) or self.owner.kill.stopped):
                self.owner.blocker="window"
                self.owner.abort(*self.owner.partial())
                raise asyncio.CancelledError()
            self.backend.locked_target=hwnd
            try:
                result=await super().execute(cmd,frame)
            finally:
                self.backend.locked_target=0
            self.owner.brain.feedback.append("已尝试一次返回。看新图核实。若有退出提示就取消，不再按返回或退出应用。")
        elif proof:
            self.backend.locked_target=proof.hwnd
            try:
                result=await super().execute(cmd,frame)
            finally:
                self.backend.locked_target=0
            if result.error is None and result.injected:
                entry.delivered(cmd)
                if enter(cmd):
                    self.owner.progress("搜索已提交，正在检查结果")
                    self.owner.brain.feedback.append("已核实搜索框内容并按回车。观察结果页，继续后面的目标，不要再输入同一个词。")
            else:
                entry.invalidate()
        else:
            if handoff and editor and cmd.verb=="type" and cmd.args["text"]==handoff.body:
                handoff.checkpoint(self.owner,editor)
            if editor:
                # A cancellation can arrive between SendInput and the first
                # UIA read. The next worker may observe this write, never replay it.
                self.owner.dialog.work.pending_write=field_proof.PendingWrite.start(editor)
            result=await super().execute(cmd, frame)
        visual=getattr(getattr(self.owner,"field_path",None),"visual",None)
        if (visual and visual.choice and cmd.verb=="click" and result.injected and result.error is None):
            visual.clicked=visual.choice[1]
        if (self.live and cmd.verb=="type" and result.error and
                any(e.kind=="unicode" for e in result.events)):
            # A takeover can be noticed only after a Unicode chunk was posted.
            # injected=False alone does not prove that nothing reached Windows.
            flow=self.owner.dialog.work
            if not flow.pending_write:
                flow.pending_write=field_proof.PendingWrite(target,"",0,cmd.args["text"])
            self.owner.edit_issue="input_pending"
            self.owner.save()
        if editor:
            try:
                if result.error is None and result.injected:
                    pending=self.owner.dialog.work.pending_write
                    if pending:
                        pending.sent=True
                    verified=await field_proof.settle(self.owner,editor)
                    if verified:
                        self.owner.dialog.work.last_write=pending
                        self.owner.dialog.work.pending_write=None
                        self.owner.edit_issue=""
                        self.owner.brain.feedback.append("已本机回读，当前控件与输入原文完全一致。不要重复输入。仍需核实后续结果。")
                        self.owner.progress("已核对输入内容")
                        if handoff and cmd.args["text"]==handoff.body and handoff.current(self.owner):
                            handoff.receipt=editor
                            self.owner.brain.feedback.append("只可在同一对象下点击原文为发送的按钮一次，不用回车。")
                    else:
                        self.owner.edit_issue="input_sent"
                        if visual and handoff and editor is visual.ticket:
                            visual.remember_post(self.owner,editor,pending)
                        self.owner.save()
                        self.owner.brain.observe_again("已输入一次，但无法核实整个字段与原文一致。先看新画面检查位置、已有文字和焦点，不要重复输入或直接提交。")
                elif result.error==STOPPED_BEFORE_SEND:
                    self.owner.dialog.work.pending_write=None
            finally:
                if not handoff or handoff.receipt is not editor:
                    editor.retire()
        if (self.live and pilot and not pilot.disabled and pilot.issued==cmd.verb
                and result.error is None and result.injected):
            pilot.delivered()
        return result


class PanelBrain(Brain):
    """Stop before the next action even when a model appends commands to a question."""
    def __init__(self, job, **kwargs):
        super().__init__(**kwargs)
        self.job = job
        self.pin_hint = ""
        self.hints.append(job.dialog.plan.summary())
        flow=getattr(job.dialog,"work",None)
        self.repeats = getattr(flow,"click_guard",None) or RepeatGuard()
        if flow:
            flow.click_guard=self.repeats
        self.pending_label = ""
        self.misses = 0
        self.idle_checks = 0
        self.checkpoint_done=0
        self.observed_changes=0
        self.repositioned = False
        self.await_change=None
        self.await_receipt=None
        self.previous_view=None
        self.trail=desktop_trail.Trail()
        self.replan=False
        self.lookup_pending=None
        self.used_guides=set()
        self.back_window=0
        self.back_tried=False
        self.redraws=0
        self.momentum=Momentum()
        self.rechecked=None
        self.premature=0
        self.narrations=0
        self.denied_reason=""
        self.job.blocker=""
        self.job.skip_reason=""

    def scrolled(self,frame,position):
        # UIA can report motion even when identical-looking virtual rows
        # don't change enough pixels. A return sweep has its own direction.
        if position not in self.momentum.positions and self._prev_actions and all(
                line.startswith("scroll ") for line in self._prev_actions):
            self._repeat_streak=0
        if self.momentum.advance(self._turn_no,frame,position):
            self.redraws=0
            self.premature=0
            self.job.blocker=""

    def observe_again(self,reason):
        if self._stopping() or self.replan:
            return
        import outcomes
        self.job.blocker=outcomes.locate(reason,"changed")
        self.redraws+=1
        p=self.job.pilot
        explorer=getattr(self.job,"explorer",None)
        scan=(getattr(p,"scan",None) if p and not p.disabled else None) or getattr(explorer,"active",None)
        retry_scroll=bool(scan and scan.discard_unposted())
        local=bool(p and not p.disabled and (retry_scroll or p.intent.kind in {"click","double"})
                   and not p.accepted)
        if local and (self.redraws>2 or not p.check()):
            self.job.abort("paused","控件位置仍未稳定，未点击。")
            return
        if self.redraws>3:
            self.job.abort(*self.job.partial())
            return
        if local:
            # Re-run the same local lookup on a fresh frame. A moving caption
            # does not authorize broader model control or a second sent click.
            p.issued=""
            p.hit=None
        elif p:
            p.disabled=True
        if getattr(self.job,"edit_issue","")=="input_sent":
            self.job.progress("正在核对已输入的内容")
        elif getattr(self.job,"edit_issue","")=="field_changed":
            self.job.progress("输入焦点已变化，正在重新定位")
        else:
            self.job.progress("画面有变化，正在重新定位")
        self.feedback.append(reason)
        self.replan=True
        self.interrupt("needs_replan")

    def _asked(self):
        # The base loop treats a standalone "say" as a request for input.
        # A progress update should not put a live call into answer mode.
        asked=super()._asked()
        if not asked:
            self.narrations=0
            return False
        if not self.job.live or not self.said or self._stopping():
            return True
        line=self.said[-1]
        if (not re.search(r"正在|我(?:会|将|准备|先|接着|来|继续)|接下来|下一步|稍等|稍候|已(?:经)?(?:打开|找到|完成|进入|切换|搜索|定位|选择)",line)
                or re.search(r"[?？｜|]|哪|是否|请(?!稍)|需要你|告诉我|选一个|[吗呢][。！! ]*$",line)):
            return True
        self.narrations+=1
        if self.narrations>=3:
            self.job.blocker="narration"
            self.job.abort(*self.job.partial())
            return False
        self.feedback.append("已向用户报告进度。现在直接做下一步，不要仅播报计划。已完成则核实结果并用 done。")
        return False

    async def _finalize(self,cmd,assessed):
        entry=getattr(self.job,"entry",None)
        if (entry and self.job.live and not self._stopping() and cmd.verb in
                {"type","press","click","double","hold","drag"}):
            if not await entry.prepare(cmd):
                self.observe_again(getattr(entry,"rejection","") or "上一条搜索已提交或输入内容已变化。未重复输入和提交。请重新看结果。")
                return Verdict("deny","search changed")
            action=getattr(self.job,"field_action",None)
            if action and cmd.verb=="type":
                if (self.job.dialog.work.effect or action.receipt or self.gate.held_keys()
                        or self.gate.mouse_held() or assessed.action=="deny"):
                    self.denied_reason="resend"
                    return Verdict("deny","repeat or blocked input")
                focused=await self.job.locator.native.ask(dict(op="focus",x=0,y=0))
                lookup=cmd.args["text"]!=action.body
                ticket=None
                visual=getattr(getattr(self.job,"field_path",None),"visual",None)
                if visual and visual.intent==cmd.args["text"]:
                    ticket=await visual.issue(self.job,cmd.args["text"],focused[0] if focused else None)
                elif focused:
                    ticket=(await action.lookup(self.job,focused[0],cmd.args["text"]) if lookup
                            else await action.editor(self.job,focused[0]))
                if not ticket:
                    self.observe_again("在此应用的空搜索框里仅输入对象原名，先找到并打开正确对象。" if lookup else
                                       "没有核实当前编辑对象和输入框，尚未输入正文。先核对正确的对象标题，避免重复。")
                    self.job.blocker="send"
                    return Verdict("deny","target changed")
                self.job.pinned_edit=cmd,ticket
                if decisions.only_score(assessed) or (not assessed.force and assessed.action=="confirm"
                          and assessed.reason=="the focused element is unknown"):
                    name=(focused[0].get("name") if focused else "") or ("搜索框" if lookup else "编辑框")
                    assessed=await self.gate.assess(cmd,self.ring.newest(),"target: "+name,
                        targets=[dict(role="AXSearchField" if lookup else "field",title=name)],held=(),allow_fast=False)
            elif (action and cmd.verb=="click" and assessed.action!="deny" and not self.gate.held_keys()
                  and not self.gate.mouse_held() and self.job.locator.checked):
                if await action.verify(self.job,cmd,self.job.locator.checked[2]):
                    action.button=cmd
                else:
                    visual=getattr(getattr(self.job,"field_path",None),"visual",None)
                    if visual and visual.choice and visual.choice[1]=="submit":
                        self.job.blocker="field_changed"
                        return Verdict("deny","target changed")
            elif (entry.current and entry.permits(cmd) and assessed.action=="confirm" and
                    not assessed.force and assessed.reason=="the focused element is unknown"):
                # The queued assessment ran before the earlier focus/type.
                # Reassess with the actual focused field in dispatch order.
                f=entry.current
                # Map the verified Windows search role into Freefall's AX
                # schema. An ordinary Edit named "Search notes" cannot qualify.
                target=dict(role="field" if f.address else "AXSearchField",title=f.name,id=f.aid,
                            label="Address and search bar" if f.address else "Search")
                assessed=await self.gate.assess(cmd,self.ring.newest(),"target: "+f.name,
                    targets=[target],held=self.gate.held_keys(),allow_fast=False)
            elif (cmd.verb=="type" and not entry.current and decisions.only_score(assessed)
                  and not self.gate.held_keys() and not self.gate.mouse_held()):
                # E.g. a "do not submit" constraint can inflate a local score
                # for an ordinary note. Assess the independently named editor.
                found=await field_proof.named_edit(self.job,cmd.args["text"])
                if found:
                    ticket,name=found
                    checked=await self.gate.assess(cmd,self.ring.newest(),"target: "+name,
                        targets=[dict(role="field",title=name)],held=(),allow_fast=False)
                    if checked.action=="allow":
                        self.job.pinned_edit=cmd,ticket
                    else:
                        ticket.retire()
                    assessed=checked
        verdict=await super()._finalize(cmd,assessed)
        if verdict.action=="deny":
            import outcomes
            self.denied_reason=outcomes.refused(cmd,"",self.job.action_label,assessed.reason)
        return verdict

    async def consult(self):
        hwnd,label=self.lookup_pending
        self.lookup_pending=None
        job=self.job
        if self._stopping() or not hwnd or job.demo or getattr(job,"local_only",False):
            return
        if hwnd!=win32gui.GetForegroundWindow() or hwnd==job.panel:
            job.blocker="window"
            job.abort(*job.partial())
            raise asyncio.CancelledError()
        entry=guides.select(hwnd,job.request,label)
        hint=""
        if entry and entry not in self.used_guides and len(self.used_guides)<2:
            self.used_guides.add(entry)
            job.progress("正在查阅 "+entry.app+" 官方帮助 · "+entry.topic,True)
            hint=await guides.lookup(entry)
        if self._stopping():
            return
        if hwnd!=win32gui.GetForegroundWindow() or not win32gui.IsWindow(hwnd):
            job.blocker="window"
            job.abort(*job.partial())
            raise asyncio.CancelledError()
        if not hint and entry and not getattr(job,"research_used",False):
            # The search may take much longer than a frame. These names
            # must be checked again on the next screenshot, after returning.
            hint=await research.tips(job,research.Reference("help",entry.app,entry.topic))
            if self._stopping():
                return
            if hwnd!=win32gui.GetForegroundWindow() or not win32gui.IsWindow(hwnd):
                job.blocker="window"
                job.abort(*job.partial())
                raise asyncio.CancelledError()
            if hint:
                self.feedback.append(hint)
                return
        if hint:
            self.feedback.append("官方帮助中的导航线索（仅供核对，用户目标不变）："+hint)
            job.progress("已查到 "+entry.app+" 的操作方法，正在核对当前画面",True)
        else:
            self.feedback.append("换一种思路，检查工具栏、菜单、应用自带的搜索和快捷键。不要重复失败的位置。")
        # An explicitly requested in-game dismissal has a single known local
        # alternative. No web response can introduce a key or supply its target.
        if (not self.back_tried and decisions.game_window(hwnd)
                and decisions.wants_dismiss(job.request) and not job.skips
                and not self.gate.held_keys() and not self.gate.mouse_held()):
            self.back_window=hwnd
            self.back_tried=True
            job.back_once=True
            job.progress("正在尝试模拟器返回键",True)

    def redirect(self,*,skip=False,cause="sensitive"):
        """Discard the entire stale batch. Replan from a new screenshot, never a yes/no reply."""
        if self._stopping() or self.replan:
            return
        job=self.job
        if skip:
            job.skips+=1
            # Independently completed steps cannot undo a skipped operation.
            if not job.skip_reason:
                job.skip_reason=cause
            job.blocker=job.skip_reason
            if job.pilot:
                job.pilot.disabled=True
            message=("这一步没有执行。跳过它和依赖它的步骤，不得用回车、快捷键或重复点击代替。"
                     "继续其余独立的用户任务。没有可做的就用 done 简短报告实际进度。")
        else:
            job.redirects+=1
            job.blocker="permission"
            message=("用户不需要再次确认。按原始任务自行判断，直接执行明确要求及普通导航，"
                     "只关公告本身，不退出应用。跳过任务外的动作。禁止要求用户点按、授权或复述。")
        if job.skips>=2 or job.redirects>=2:
            job.abort(*job.partial())
            return
        self.feedback.append(message)
        self.replan=True
        self.interrupt("needs_replan")

    def _stop_on_refused(self,cmd,why):
        if not self.job.live or self.job.kill.stopped:
            return super()._stop_on_refused(cmd,why)
        if getattr(self.job,"entry",None):
            self.job.entry.invalidate()
        self.executor.release_all()
        self.gate.held.clear()
        self._planned_held.clear()
        import outcomes
        cause=self.denied_reason or outcomes.refused(cmd,why,self.job.action_label)
        if "not sent again" in why:
            cause="resend"
        self.redirect(skip=True,cause=cause)

    def _plan(self,cmd):
        plan=super()._plan(cmd)
        p=getattr(self.job,"pilot",None)
        if p and not p.disabled and p.field and p.intent.kind=="search" and p.step in (2,3) and (
                cmd.verb=="type" or cmd.verb=="press" and cmd.args["keys"]==["return"]):
            # Evaluate real, focused UIA evidence in the same gate as all
            # other actions. Execution re-checks the window, focus and text.
            plan["targets"]=list(plan.get("targets",[]))+[p.field]
            plan["allow_fast"]=False
        return plan

    async def _settle(self):
        pilot=getattr(self.job,"pilot",None)
        direct=pilot and not pilot.disabled and (pilot.accepted or pilot.scan and pilot.scan.success)
        # A local plan reports the issued action only. Focus/selection are
        # checked via UIA and the next search step also verifies the field.
        # Don't spend two full 1.5s timeouts observing an unchanged desktop.
        # Leave the full observation window intact for model-planned actions.
        prior=self.cfg.app_response_timeout_s
        # Only the bounded local path can mark these batches. Its explicit
        # waits are followed by fresh UIA / pixel reads, even when there is
        # no full-screen repaint. Keep the normal timeout for submission.
        local=getattr(self.job,"field_batch","")
        poll=local=="probe" and self._turn_verbs=={"wait"}
        if local and local!="done" and self.job.field_path:
            self.job.field_path.frames.request(self.clock.now())
        if poll or local=="done" and self._turn_verbs=={"done"}:
            self.cfg.app_response_timeout_s=min(prior,.01)
        elif (local in {"search_box","query","result","editor","body","reveal"}
              and self._turn_verbs and self._turn_verbs<={"click","type","note"}):
            self.cfg.app_response_timeout_s=min(prior,.38)
        elif "scroll" in self._turn_verbs:
            self.cfg.app_response_timeout_s=min(prior,.42)
        elif direct:
            if self._last_mutating_cmd is None:
                self.cfg.app_response_timeout_s=.01
            elif pilot.semantic_method:
                self.cfg.app_response_timeout_s=.16
            elif pilot.intent.kind in ("key","search"):
                self.cfg.app_response_timeout_s=.36
        try:
            stable = await super()._settle()
        finally:
            self.cfg.app_response_timeout_s=prior
        if (not poll and not self.cfg.dry_run and not self._stopping() and self._turn_verbs
                and self._turn_verbs <= {"wait","note"}
                and self.job.dialog.plan.done==self.checkpoint_done
                and getattr(self.ring,"changes",0)==self.observed_changes):
            self.idle_checks += 1
            if self.idle_checks>3:
                self.job.blocker="idle"
                self.job.abort(*self.job.partial())
                raise asyncio.CancelledError()
            self.job.progress("正在本机等待页面变化")
            changed=await self.ring.wait_change_after(self.clock.now(), min(4.5, 1.25*self.idle_checks))
            if changed is not None:
                # A loading screen can change during a wait. Observe it
                # again, but don't renew the task budget for passive waits.
                self.idle_checks=0
        else:
            self.idle_checks = 0
        return stable

    async def _turn(self, turn):
        self.pending_label = ""
        self.click_sent = False
        self.replan=False
        if turn==1 and not self.cfg.dry_run:
            self.momentum.advance(turn,self.ring.newest())
        if self.lookup_pending:
            await self.consult()
        if self.await_change is not None:
            # Only reset the recovery budget once new pixels corroborate an
            # action. A new prompt or a different label isn't progress.
            changed=self.ring.changed_after(self.await_change) or self._moved_since_mutation(self._last_posted_client_t)
            if self.job.observations:
                self.job.observations[-1]+="，画面变化" if changed else "，未见变化"
            if changed:
                self.job.dialog.work.recovery.progressed()
                self.redraws=0
                self.job.blocker=""
                strategy=getattr(self.job,"strategy",None)
                plan=self.job.dialog.plan
                if self.previous_view and not self._stopping():
                    await self.trail.changed(self.job,*self.previous_view)
                if (strategy and strategy.scope=="desktop" and self.await_receipt and not self.job.skips
                        and plan.done+1<len(plan.steps) and self.await_receipt[0]=="control"
                        and goal.navigated(plan.steps[plan.done],self.await_receipt[1])
                        and self.ring.changed_after(self.await_change)):
                    plan.done+=1
                    self.job.publish()
                    self.hints[-1]=plan.summary()
                if not self.cfg.dry_run and self.momentum.advance(turn,self.ring.newest(),self.await_receipt):
                    self.premature=0
            self.await_change=None
            self.await_receipt=None
            self.previous_view=None
        if not self.cfg.dry_run and not self._stopping():
            extension=self.momentum.extend(turn,self.clock.now(),self.cfg.max_turns,self.cfg.max_seconds)
            if extension:
                self.cfg.max_turns,self.cfg.max_seconds=extension
                self.job.budget=self.cfg.max_turns
                if not self.job.dialog.long:
                    self.job.dialog.long=True
                    self.job.publish()
                self.job.progress("已核实新进度，继续执行后续步骤")
        if turn == 1 and self.job.pin:
            self.pin_hint = self.job.pin
            self.hints.insert(0,self.pin_hint)
        if turn>1 and self.pin_hint and self.pin_hint in self.hints:
            self.hints.remove(self.pin_hint)
        self.observed_changes=getattr(self.ring,"changes",0)
        self.checkpoint_done=self.job.dialog.plan.done
        return await super()._turn(turn)

    def problem(self,label,reason,*,has_point=True):
        import outcomes
        if hasattr(self.job,"decisions"):
            self.job.decisions["misses"]+=1
        self.job.blocker=outcomes.locate(reason)
        r=self.job.dialog.work.recovery
        locator=self.job.locator
        r.point=locator.last_point if has_point else None
        r.foreground=locator.last_window if has_point else 0
        n=r.failed(label,reason)
        title="「"+r.blocked[:28]+"」"
        if RISKY.search(label) or re.search("密码|口令|验证码|账号|验证登录|解锁",label):
            self.redirect(skip=True)
            return None
        if "多个同名" in str(reason):
            # Ambiguity is not an invitation to click the nearest alternative.
            return "有几个"+title+"，你指的是哪一个？可以说位置或旁边的文字。"
        if n>=3:
            self.job.abort(*self.job.partial())
            return None
        if n==1:
            explorer=getattr(self.job,"explorer",None)
            if explorer and not re.search("重复|已处理|不能点击|没有变化|回到了相同",str(reason)):
                explorer.request(label)
            self.job.progress("没找到"+title+"，正在换一种方法",True)
        else:
            self.lookup_pending=(r.foreground or win32gui.GetForegroundWindow(),label)
            self.job.progress("正在查找其他入口",True)
        self.feedback.append("这次没有执行。"+str(reason)+" "+r.guidance())
        self.replan=True
        self.interrupt("needs_replan")
        return None

    async def relocate(self,cmd,frame,assessment,plan):
        label, self.pending_label = self.pending_label, ""
        if not label and hasattr(self.job,"decisions"):
            self.job.decisions["missing_labels"]=self.job.decisions.get("missing_labels",0)+1
        chosen,self.job.chosen_control=getattr(self.job,"chosen_control",None),None
        old = await assessment if assessment else None
        if old and old.action == "deny":
            return assessment, None
        try:
            flow=getattr(getattr(self.job,"dialog",None),"work",None)
            if flow and flow.recovery.already_handled(label,None):
                raise Uncertain("用户已经处理这个目标。不要重复点击。")
            (x,y), hit = await self.job.locator.refine(frame,cmd,label)
        except Protected as exc:
            if "密码" in str(exc):
                self.redirect(skip=True,cause="secure")
            else:
                self.observe_again("控件位置和画面暂时不一致，旧点击未执行。换入口或在新图中重新定位。")
            return assessment,None
        except Changed as exc:
            visual=getattr(getattr(self.job,"field_path",None),"visual",None)
            if visual:
                visual.refresh_unposted(self.job)
            self.misses += 1
            if self.misses >= 2:
                if flow:
                    return assessment,self.problem(label,exc)
                return assessment, "连续两次无法定位，应该怎样继续？｜重新查找指定目标｜我先手动操作"
            self.feedback.append(str(exc))
            self.replan=True
            self.interrupt("needs_replan")
            return assessment,None
        except Uncertain as exc:
            if (not self.repositioned and self.job.live and not self.job.demo
                    and "被悬浮窗遮住" in str(exc) and not self._stopping()):
                # Move our own window once. Discard this click completely. A new
                # observation, target label and safety decision are mandatory.
                self.repositioned=True
                send("uncover",self.job.id)
                await asyncio.sleep(.28)
                self.feedback.append("侧栏已移开，请根据新画面重新定位。")
                self.replan=True
                self.interrupt("needs_replan")
                return assessment,None
            if flow:
                return assessment,self.problem(label,exc)
            what = "「"+label+"」" if label else "目标"
            return assessment, str(exc)+" 要如何处理"+what+"？｜换一个位置查找｜我先手动操作"
        if self._stopping():
            return assessment,None
        if chosen and not guidance.matches(chosen,hit,self.job.locator.last_window):
            self.observe_again("候选控件身份已改变，未点击。请按新画面重新选择。")
            return assessment,None
        state=surface.state_of(getattr(hit,"element",None) or {})
        if state and surface.keep_state(self.job.request,hit.label,state):
            self.job.progress("保留「"+hit.label[:18]+"」当前状态",True)
            self.observe_again("已核实该选项符合要求或用户要求保持原状，未重复点击。继续检查其他目标。")
            return assessment,None
        if self.trail.avoid(hit.label):
            self.job.progress("刚从这里返回，正在寻找其他入口",True)
            self.observe_again("该入口正是刚离开的页面，未重复点击。请从其他类别或入口继续查找。")
            return assessment,None
        if self.trail.breadcrumb(hit,y,frame.height):
            self.job.progress("已打开此项，正在核对页面内容",True)
            self.observe_again("上一步已进入此项。页头同名文字不是已验证的按钮，先读正文核对结果，不要重进。")
            return assessment,None
        self.misses=0
        cmd.args.update(x=x,y=y)
        cmd.raw=format_command(cmd)
        # Keep the model's next-turn coordinate history aligned to the corrected hit.
        if self.space=="norm1000":
            args=dict(cmd.args,x=round((x+.5)*1000/frame.width),y=round((y+.5)*1000/frame.height))
            from dataclasses import replace
            cmd.source=format_command(replace(cmd,args=args))
        self._pointer_at=(x,y)
        self.job.progress(hit.method+"定位  ·  "+hit.label[:20],True)
        # A prior sentence such as "open the game and sign in" must not
        # cause every navigation click to inherit the risk of signing in.
        # Keep the previous hard decision and re-assess the actual named hit.
        routine=(not (old and old.action=="confirm" and not decisions.only_score(old))
                 and decisions.routine_click(self.job,cmd,hit,label))
        context = ("target: "+hit.label if routine else "Task: "+self.task+" / target: "+hit.label)
        refined = dict(plan or {})
        refined["targets"] = list(refined.get("targets",[]))+[{"role":hit.role,"name":hit.label,"title":hit.label}]
        refined["allow_fast"]=False
        verdict = await self.gate.assess(cmd,frame,context,**refined)
        if verdict.action=="allow":
            if old and old.action=="confirm" and not (routine and decisions.only_score(old)):
                verdict=old
            elif RISKY.search(label+" "+hit.label):
                verdict=Verdict("confirm","target consequence",force=True)
        self.job.action_label=hit.label
        checked = asyncio.get_running_loop().create_future()
        checked.set_result(verdict)
        return checked,None

    async def _dispatch(self, cmd, timing, frame, assessment=None, plan=None):
        question = None
        choice=None
        self.denied_reason=""
        self.job.action_label = ""
        pending=getattr(getattr(self.job.dialog,"work",None),"pending_write",None)
        visual=getattr(getattr(self.job,"field_path",None),"visual",None)
        if (pending and not self._stopping() and cmd.verb not in {"note","inspect","wait","move"}
                and not (visual and visual.allow_refocus(self.job,cmd))):
            # The prior batch did not settle. Re-read the original editor,
            # even if the model has reformatted the command or changed its mind.
            if not await self.job.recover_write():
                if assessment:
                    assessment.cancel()
                self.job.abort(*self.job.partial())
                return
            if cmd.verb=="type" or (self.job.field_action and cmd.verb=="press"):
                if assessment:
                    assessment.cancel()
                self.observe_again("原输入框文字已核实。不要重复输入，只核实剩余目标。")
                return
        if ("scroll" in self._turn_verbs and not self.cfg.dry_run and
                cmd.verb not in {"wait","note","say","inspect"}):
            if assessment:
                assessment.cancel()
            self.feedback.append("滚动后内容和位置变了，已丢弃旧画面的后续动作。先重新观察。")
            return
        if (cmd.verb in {"say","answer","done"} and decisions.asks_permission(cmd.args.get("text",""))
                and not (mechanical_miss(cmd.args.get("text","")) or technical_gap(cmd.args.get("text","")))):
            if assessment:
                assessment.cancel()
            self.redirect()
            return
        if cmd.verb == "note":
            if self.job.live and not self.job.demo and re.match(r"^\s*完成\s*[｜|]",cmd.args["text"]):
                # A batch is based on the image before its first action.
                # An assertion in its tail cannot attest the resulting screen.
                proof=re.split(r"[｜|]",cmd.args["text"])
                acted=self._turn_verbs.intersection({"press","type","click","double","drag","scroll"})
                if acted or len(proof)<3 or not proof[2].strip():
                    if assessment:
                        assessment.cancel()
                    self.feedback.append("完成记录需要操作后的新画面。先复核，再用 note \"完成｜序号｜画面依据\"，不要重复操作。")
                    return
            match = re.match(r"^目标[｜|:：]\s*(.+)",cmd.args["text"])
            if match and not self._stopping():
                self.pending_label = match.group(1).strip()[:60]
                if assessment:
                    assessment.cancel()
                return
        if (cmd.verb=="done" and not self.cfg.dry_run and not self._stopping()
            and self._turn_verbs.intersection({"press","type","click","double","drag","scroll"})):
            if assessment:
                assessment.cancel()
            self.feedback.append("本轮操作后必须先看新图核实。确认成功则只用 done 给出结果，不要重复操作。")
            return
        if (cmd.verb=="done" and re.search(r"无法确定|无法判断|不确定|请选择|选择哪",cmd.args["text"])
                and re.search(r"[?？｜|]",cmd.args["text"])):
            question=cmd.args["text"]
        if (not question and cmd.verb=="done" and self.job.live and not self._stopping() and not self.job.skips
                and not technical_gap(cmd.args["text"]) and not mechanical_miss(cmd.args["text"])):
            checklist=self.job.dialog.plan
            pilot=self.job.pilot
            if ((self.job.dialog.long or len(checklist.steps)>1) and checklist.done<len(checklist.steps) and
                    (not pilot or pilot.disabled) and not self.job.demo):
                pending=tuple(checklist.steps[checklist.done:])
                if assessment:
                    assessment.cancel()
                if self.rechecked!=pending:
                    self.rechecked=pending
                    self.premature=0
                self.premature+=1
                if self.premature>=3:
                    # A repeated assertion is not evidence. In particular don't
                    # send "done" to Conversation.complete, which checks all items.
                    self.job.blocker="unverified"
                    self.job.abort(*self.job.partial())
                    return
                self.job.progress("正在核对剩余步骤 · "+pending[0][:22])
                self.feedback.append("任务清单还有未核实步骤："+str(list(pending))+
                    "。对照屏幕，已完成的依次用 note \"完成｜"+str(checklist.done+1)+"｜具体画面依据\"，"
                    "未完成的直接操作。仅打开应用或搜索不能当成整个任务完成。")
                if self.premature==2:
                    self.feedback.append("只处理这一项："+pending[0]+"。换入口或 seek 查找控件，不要重复相同结论。")
                return
        if cmd.verb in {"click","double"} and self.job.locator and not self._stopping():
            if self.click_sent:
                if assessment:
                    assessment.cancel()
                self.feedback.append("本轮只执行第一个点击。请重新查看屏幕后再决定下一步。")
                self.interrupt("needs_replan")
                return
            choice=getattr(self.job,"chosen_control",None)
            assessment, question = await self.relocate(cmd,frame,assessment,plan)
            if self._stopping() or self.replan:
                return
            self.click_sent=True
        if (cmd.verb in {"say","answer","done"} and not self.cfg.dry_run and self.job.locator and
                not self._stopping() and (mechanical_miss(cmd.args["text"]) or technical_gap(cmd.args["text"]))):
            if assessment:
                assessment.cancel()
            # A planning failure has no trusted location. In particular don't
            # watch for a click at a previous unrelated step's coordinates.
            item=re.search(r"[「“](.{1,30}?)[」”]",cmd.args["text"])
            label=self.pending_label or (item[1] if item else "") or self.job.dialog.work.recovery.blocked
            question=self.problem(label or "指定的控件","尚未找到这个控件。",has_point=False)
            if self._stopping() or self.replan:
                return
        elif cmd.verb == "say":
            text = cmd.args.get("text","")
            if re.search(r"[?？｜|]|请选择|请确认|不确定|无法判断|请告诉我", text):
                question = text
        if cmd.verb in {"click","double"} and not self.cfg.dry_run:
            x, y = cmd.args["x"], cmd.args["y"]
            checked=getattr(self.job.locator,"checked",None)
            if not question and self.repeats.stuck(x,y,self.job.action_label,frame,
                    getattr(self.job.locator,"last_window",0),checked[2] if checked else None):
                reason=("操作回到了相同的页面，停止来回点击。先找其他入口，或说明缺少什么。"
                        if self.repeats.loop else "相同操作后页面没有变化，不要再点击。")
                question = self.problem(self.job.action_label,reason)
                if self._stopping() or self.replan:
                    return
        elif cmd.verb in {"type","press","drag","scroll"}:
            self.repeats = RepeatGuard()
            if getattr(self.job.dialog,"work",None):
                self.job.dialog.work.click_guard=self.repeats
        if question and not self._stopping():
            if assessment is not None:
                assessment.cancel()
            self.job.abort("asked", redact(question)[:1200])
            return
        if (cmd.verb=="press" and cmd.args.get("keys") in (["escape"],["esc"])
                and not self._stopping() and decisions.wants_dismiss(self.job.request)):
            if self.back_tried and not self.back_window:
                if assessment:
                    assessment.cancel()
                self.redirect(skip=True,cause="repeat")
                return
            self.back_tried=True
        await super()._dispatch(cmd, timing, frame, assessment, plan)
        if not self._stopping():
            self.job.log("dispatch 0 " + cmd.raw)
            if not self.cfg.dry_run and cmd is self._last_mutating_cmd and self.job.action_label:
                self.job.last_target=redact(self.job.action_label)[:26]
        if (not self._stopping() and not self.cfg.dry_run and frame and
                cmd.verb in {"press","type","click","double","drag","scroll"} and cmd is self._last_mutating_cmd):
            # Upstream clears _last_mutating_cmd during settlement. Keep a
            # receipt only for a command which actually reached the executor.
            self.await_change=max(frame.t,self._last_dispatch_t or 0)
            record={"click":"点击","double":"双击","type":"输入","press":"按键",
                    "drag":"拖动","scroll":"滚动"}.get(cmd.verb,cmd.verb)
            if cmd.verb in {"click","double"}:
                record+=self.job.last_target
                if getattr(choice,"before",""):
                    record+="（点击前界面："+choice.before+"）"
                hit=self.job.locator.checked[2] if self.job.locator and self.job.locator.checked else None
                self.job.clicked_edit=bool(hit and hit.role=="Edit")
                self.job.focus_hint=None
            elif cmd.verb=="type" and self.job.dialog.work.last_write:
                record+="已核实"
            elif cmd.verb=="press":
                record+="+".join(cmd.args.get("keys",()))[:32]
            self.job.observations=(self.job.observations+[record])[-4:]
            self.await_receipt=(("control",self.job.last_target) if
                                self.job.action_label and cmd.verb in {"click","double"} else None)
            strategy=getattr(self.job,"strategy",None)
            if (strategy and strategy.scope=="desktop" and self.job.locator and not self.cfg.dry_run
                    and self.await_receipt and self.await_receipt[0]=="control"):
                name=self.await_receipt[1]
                self.previous_view=(self.job.locator.last_window,name,frame if desktop_trail.returning(name) else None)
            elif (strategy and strategy.scope=="desktop" and cmd.verb=="press" and self.job.locator
                    and not self.cfg.dry_run and set(cmd.args.get("keys",()))=={"alt","left"}):
                self.previous_view=(win32gui.GetForegroundWindow(),"返回",frame)
            else:
                self.previous_view=None
        if (cmd.verb == "note" and not self._stopping() and
                not (self.job.skips and cmd.args["text"].startswith("完成"))):
            if self.job.dialog.plan.update(cmd.args["text"]):
                self.job.publish()
            self.hints[-1] = self.job.dialog.plan.summary()
        if cmd.verb == "answer" and not self._stopping():
            self.job.log('say: "' + cmd.args["text"] + '"')


def send(event, id=0, **data):
    print(json.dumps(dict(event=event, id=id, **data), ensure_ascii=True), file=OUT, flush=True)


class GuardedInput(WindowsBackend):
    """Check each SendInput batch, including individual pasted characters."""
    def __init__(self, job):
        super().__init__()
        self.job = job
        self.releasing = False
        self.typing = None
        self.expected_target = None
        self.locked_target = 0

    def post(self, event):
        self.releasing = event.kind in {"mouse_up", "key_up"} or (
            self.job.kill.stopped and event.kind == "mouse_drag")
        if not self.releasing and event.kind.startswith(("mouse", "scroll")):
            pos = win32gui.GetCursorPos() if event.x is None else (int(event.x), int(event.y))
            bound=getattr(self.job,"web_window",0)
            if bound and decisions.root_at(pos)!=bound:
                self.job.abort("partial","目标已离开原窗口，保留刚才的进度。")
                raise RuntimeError("destination changed")
            if self.job.inside(pos):
                self.job.abort("paused", "目标被悬浮窗挡住，请拖开窗口后继续。")
                raise RuntimeError("panel in the way")
            visual=getattr(getattr(self.job,"field_path",None),"visual",None)
            if (visual and visual.choice and event.kind=="mouse_down" and
                    not decisions.owns_point(self.job,self.job.app_window,pos,decisions.root_at(pos))):
                self.job.abort("partial","应用内目标已变化，未继续点击。")
                raise RuntimeError("destination changed")
        self.in_text = event.kind=="unicode"
        self.typing = self.expected_target if self.in_text else None
        super().post(event)

    def _dispatch(self, inputs):
        if not self.releasing:
            front = win32gui.GetForegroundWindow()
            if not front or front == self.job.panel or not win32gui.IsWindow(self.job.panel):
                self.job.abort("paused", "悬浮窗正在接收输入，已暂停。")
            bound=getattr(self.job,"web_window",0)
            if (self.typing and front!=self.typing) or (self.locked_target and front!=self.locked_target) or (bound and front!=bound):
                self.job.abort("paused", "输入目标已变化，停止输入。")
            if self.in_text and not self.typing:
                self.typing=front
            if self.job.kill.stopped:
                raise RuntimeError("interrupted")
        super()._dispatch(inputs)


class Demo:
    name = "offline"

    def __init__(self, job):
        self.job = job

    def grab(self, display, max_edge):
        from PIL import Image
        return Image.new("RGB", (800, 450), "#eaf0fa")

    async def stream(self, messages, **kwargs):
        send("fixture", self.job.id, text=messages[-1].content)
        if self.job.dialog.requests[-1] in {"分步测试","找到季度报告，核对名称后打开"}:
            yield 'note "计划｜查找文件｜核对名称｜打开文件"\nnote "完成｜1｜看到了两个文件"\nsay "选择哪个文件？｜春季｜夏季"\n'
            return
        latest=self.job.dialog.requests[-1]
        if latest in {"关闭游戏公告","返回游戏主界面","关闭左上角的关闭按钮"}:
            if self.job.redirects:
                yield 'done "已收起公告。"\n' if latest!="返回游戏主界面" else 'done "已回到主界面。"\n'
            elif latest=="关闭游戏公告":
                yield 'say "要关闭吗？输入「确认关闭」或「取消」。"\n'
            elif latest=="返回游戏主界面":
                yield 'say "这一步可能改变当前内容。说「确认这一步」或「取消」。"\n'
            else:
                yield 'done "请确认是否关闭？｜确认｜取消"\n'
            return
        if self.job.dialog.requests[-1] == "测试分支":
            yield 'say "打开哪个文件？｜草稿一｜草稿二"\nclick 40 40\n'
            return
        if (self.job.dialog.requests[-1] == "草稿二" or
                (self.job.dialog.requests[-1]=="我选第2项" and self.job.dialog.requests[0]=="测试分支")):
            yield 'say "选择了草稿二"\n'
            return
        yield 'say "离线测试中"\n'
        await asyncio.Event().wait()


def technical_gap(text):
    """A missing technique is our problem. Preserve real choices and missing values."""
    if not text or len(text)>250 or re.search(r"哪个|哪一个|哪种|几种|多个|哪个位置|同名|还是|请选择|[｜|]|密码|口令|验证码",text):
        return False
    return bool(re.search(r"没(?:有)?找到|未找到|找不到|看不到|无法(?:定位|识别|找到|操作|继续|完成)|"
                          r"不会(?:操作|设置|使用|处理|执行)|不(?:知道|清楚|确定)(?:怎么|如何|从哪|在哪)|"
                          r"不知道该|需要你(?:自己)?(?:操作|点击)|请(?:你|您)?(?:自己|手动|自行)(?:操作|点击|处理)",text))


def mechanical_miss(text):
    """Retry only an unambiguous failure to find an ordinary UI element."""
    if (not text or len(text)>220 or RISKY.search(text) or
            re.search(r"密码|付款|密钥|凭据|口令|验证码|授权|隐私|账户|账号|解锁|权限|验证|安装|安全|同名|多个|两个|几处|哪一|哪个|选择|确认|是否|还是|[｜|]",text)):
        return False
    missing=re.search(r"没(?:有)?(?:能)?(?:看到|找到|看见)|无法(?:定位|找到|识别)|未(?:能)?(?:找到|看到|定位)|找不到|找不着|看不到|看不见",text)
    return bool(missing and re.search(r"按钮|图标|搜索框|输入框|入口|菜单|选项卡|控件|工具栏|地址栏|启动键|开机键",text))


def split_question(text):
    pieces=[s.strip() for s in re.split(r"[｜|]",text) if s.strip()]
    if 1<len(pieces)<=4 and all(len(s)<=45 for s in pieces[1:]):
        return pieces[0],pieces[1:]
    return text,[]


def spoken_stats(text):
    # Only measurements, never a device name or arbitrary screen text.
    values=text.partition("\n")[2] or text
    return values.replace("\n","，").replace("°C","度").replace("GB","吉字节")


async def brief(dialog,topic,fixture=False,*,continuing=False):
    """Read-only voice aside. Don't submit a job, edit history or consume a choice."""
    if topic in {"memory","temp","summary"}:
        if fixture:
            return "测试显卡温度 42 度。"
        status,text=await asyncio.to_thread(gpu.report,topic)
        return spoken_stats(text) if status=="done" else "暂时读不到显卡状态。"
    total=len(dialog.plan.steps)
    progress=("共"+str(total)+"步，已完成"+str(dialog.plan.done)+"步。") if total else ""
    if continuing and dialog.status=="paused":
        if dialog.plan.done<total:
            progress+="正在处理"+redact(dialog.plan.steps[dialog.plan.done])[:22]+"。"
        elif not total and dialog.caption:
            progress+="正在处理"+dialog.caption+"。"
        return progress+"我会接着做。"
    state={"paused":"任务已暂停。说继续就好。","asked":"我在等你回答。",
           "done":"任务已结束。" if dialog.live else "预演已结束。",
           "stopped":"任务已经停止。","unverified":"结果还没有核实。","partial":"本次操作已经结束。",
           "error":"遇到错误，任务已暂停。","running":"正在处理。"}
    return progress+state.get(dialog.status,"还没有任务。")


def speak_result(phone,job,msg):
    # A delayed UI acknowledgement must not speak over the next instruction.
    # Only phrases that originate in our local task handlers can be read here.
    if (job and job.id==msg.get("job") and job.task.done() and job.by_call
            and msg.get("turn")==phone.turn and job.dialog.status=="done" and job.sayback
            and not phone.speaking and not phone.muted.is_set() and not phone.closed.is_set()):
        phrase,job.sayback=job.sayback,""
        phone.say(msg["serial"],phrase)
    else:
        phone.post("read_done",serial=msg["serial"],ok=False)


class Job:
    def __init__(self, msg, dialog, args):
        self.id, self.live = msg["id"], msg.get("live") is True
        self.panel, self.demo = args.panel, args.fixture
        self.point=msg.get("point")
        self.pin=""
        self.dialog = dialog
        self.kill = KillSwitch()
        self.loop = asyncio.get_running_loop()
        self.begin_time=self.loop.time()
        self.start_usage=dialog.meter.report()
        self.decisions=dict(choices=0,chosen=0,misses=0,fallback=0,missing_labels=0,repairs=0,local_steps=0)
        self.interrupt_source=""
        self.blocker=""
        self.task = self.brain = None
        self.reason = None
        self.skips = 0
        self.back_once=False
        self.redirects = 0
        self.turn = 0
        self.last_say = ""
        self.action_label = ""
        self.last_target = ""
        self.chosen_control=None
        self.observations=[]
        self.caption_frame=None
        self.caption_labels=[]
        self.caption_buttons=[]
        self.icon_points=[]
        self.focus_hint=None
        self.clicked_edit=False
        self.pending_private=bool(goal.PRIVATE.search(dialog.work.goal))
        self.locator = None
        self.pilot = None
        self.scroll_ticket=None
        self.explorer=None
        self.bridge = getattr(args,"bridge",None) if self.live and not self.demo else None
        self.web=getattr(args,"web",None) if self.live and not self.demo else None
        self.web_window=0
        self.web_tail=""
        self.web_result=None
        self.web_planner=None
        self.research_used=False
        self.strategy=None
        self.app_window=0
        self.pinned_edit=None
        self.edit_issue=""
        self.field_action=None
        self.field_path=None
        self.field_batch=""
        self.phase=""
        self.draft=goal.forbid_submit(dialog.work.goal)
        self.watch = None
        self.auto_voice = msg.get("autoVoice") is True
        self.manual_pause = False
        self.options = []
        self.local_options = []
        self.sayback=""
        self.assist=False
        self.handoff=None
        self.handoff_disabled=False
        self.request = dialog.work.goal or msg.get("text","").strip()
        self.caption=getattr(dialog,"caption","") or caption(self.request)
        self.entry=SearchEntry(self)
        self.started_app = msg.get("_ticket")
        self.opened = ""
        self.by_call = bool(msg.get("call"))
        self.spoken = msg.get("spoken") is True
        self.store = getattr(args, "store", None)
        self.budget = (40 if dialog.long else 12) if self.live else (12 if dialog.long else 6)
        self.scanning=False

    def progress(self,text,record=False):
        if not self.reason:
            self.scanning=text.startswith(("正在向下找","正在向上找","正在向下滚动 ·","正在向上滚动 ·"))
            send("progress", self.id, text=text, turn=self.turn, limit=self.budget, record=record)

    def cancel_handoff(self):
        self.handoff_disabled=True
        if self.handoff:
            self.handoff.cancel()
        self.dialog.work.recovery.allow_handoff=False

    def usage(self):
        send("usage",self.id,**self.dialog.meter.report())

    def web_model(self):
        # Exact navigation, local scans and supported solo boards need no key.
        if not self.web_planner and not self.demo and self.live and credential():
            cfg=Config(provider="deepseek:deepseek-flash",decider="local",stt_language="zh",dry_run=False)
            self.web_planner=Planner(get_provider(cfg.provider,cfg),self)
        return self.web_planner

    def save(self):
        if self.store:
            try:
                self.store.write(self.dialog)
            except Exception:
                send("warning", self.id, text="未能保存恢复点，当前操作不受影响。")

    def publish(self):
        send("plan", self.id, **self.dialog.plan.state(), extended=self.dialog.long,
             goal=self.dialog.work.goal[:300],title=self.caption)
        self.save()

    def inside(self, point):
        if not self.panel or not win32gui.IsWindow(self.panel):
            return False
        x, y = point
        l, t, r, b = win32gui.GetWindowRect(self.panel)
        return l <= x < r and t <= y < b

    def abort(self, status, why):
        if self.reason is not None:
            return
        if status=="stopped" and why=="已通过双击 Esc 停止。":
            self.interrupt_source="escape"
        self.reason = (status, why)
        self.kill.trigger(why)
        if self.task and not self.task.done():
            self.task.cancel()

    def partial(self):
        import outcomes
        return outcomes.partial(self)

    async def recover_write(self):
        flow=self.dialog.work
        pending=flow.pending_write
        if not isinstance(pending,field_proof.PendingWrite) or self.dialog.restored or self.kill.stopped:
            return False
        if self.field_action and self.field_action.pending:
            ok=await self.field_action.recover(self)
        else:
            ok=await pending.observed(self)
        if not ok or self.kill.stopped or flow.pending_write is not pending:
            return False
        flow.last_write=pending
        flow.pending_write=None
        self.edit_issue=""
        self.progress("已重新核实原输入框的内容")
        self.brain.feedback.append("原输入框已核对一致。不要重复输入或猜测提交键，核实下一步。")
        self.save()
        return True

    def log(self, line):
        if self.reason:
            return
        if line.startswith("turn "):
            self.turn += 1
            self.dialog.turns += 1
            if self.scanning:
                self.scanning=False
                return
            text = "正在查看屏幕"
        elif line.startswith("say: "):
            self.last_say = line[5:].strip('"')
            send("say", self.id, text=redact(self.last_say)[:1200])
            return
        elif line.startswith("dispatch "):
            raw = line.split(None, 2)[-1]
            verb, _, arg = raw.partition(" ")
            if verb in {"say", "done", "ask", "answer", "note"}:
                return
            if verb=="wait" and arg.isdigit() and int(arg)<600:
                return
            if self.scanning and verb=="scroll":
                return
            name = {"click":"点击","double":"双击","wait":"等待界面响应","inspect":"查看局部",
                    "press":"按键","type":"输入文字","scroll":"滚动","drag":"拖动",
                    "move":"移动鼠标","hold":"按住","release":"释放按键"}.get(verb,"分析下一步")
            if verb in ("click","double") and self.action_label:
                text=name+"「"+redact(self.action_label)[:26]+"」"
            elif verb=="scroll":
                text="正在向上滚动" if arg.split() and arg.split()[-1].startswith("-") else "正在向下滚动"
            else:
                text=name+("  "+arg[:32] if verb=="press" else "")
        elif line.startswith("model call failed") and "trying this turn once more" in line:
            text = "模型响应中断，正在重新查看当前画面"
        elif line.startswith("interrupted:"):
            text = "检测到手动操作，等待鼠标和键盘空闲"
        elif "SKIPPED" in line or "DENIED" in line:
            return
        else:
            return
        self.progress(text,line.startswith("dispatch "))

    def focus_target(self,handle=0):
        if not self.kill.stopped:
            send("focus",self.id,target=handle)

    def uncover(self):
        if not self.kill.stopped:
            send("uncover",self.id)

    async def open_requested_app(self,name,rest):
        if self.kill.stopped or not self.panel or not win32gui.IsWindow(self.panel):
            raise asyncio.CancelledError()
        monitor=None
        if not self.by_call:
            monitor=UserInputMonitor(self.kill,on_kill=lambda:self.loop.call_soon_threadsafe(
                self.abort,"stopped","已通过双击 Esc 停止。")).start()
        try:
            if monitor and monitor.error:
                return "paused","无法启动紧急停止监听，实操已取消。"
            self.progress("正在定位 "+name,True)
            ticket=self.started_app
            if not ticket or ticket.name!=name:
                ticket=await asyncio.to_thread(launch.begin,name,cancelled=lambda:self.kill.stopped)
            if self.kill.stopped:
                raise asyncio.CancelledError()
            if not ticket:
                return None
            hwnd=await launch.verify(ticket,self,self.focus_target)
            if not hwnd:
                return "partial","没有找到 "+name+" 的可用窗口。"
            self.opened=name
            self.progress("已核实 "+name+" 在前台",True)
            if not rest:
                return "done",name+" 已在前台。"
            return None
        except OSError:
            return "paused","无法启动"+name+"，请检查安装位置。"
        finally:
            if monitor:
                monitor.stop()

    async def locate_app(self,app):
        """An application name is a hint, never a path or a command line."""
        if not self.panel or not win32gui.IsWindow(self.panel) or self.kill.stopped:
            raise asyncio.CancelledError
        monitor=None
        if not self.by_call:
            monitor=UserInputMonitor(self.kill,on_kill=lambda:self.loop.call_soon_threadsafe(
                self.abort,"stopped","已通过双击 Esc 停止。")).start()
        try:
            if monitor and monitor.error:
                return "paused","无法接收紧急停止按键，已暂停。"
            self.progress("正在定位 "+app)
            self.phase="application"
            bound=self.dialog.work.bound_app
            if bound:
                name,hwnd=bound
                if app!=name or hwnd!=win32gui.GetForegroundWindow() or not app_windows.matches(hwnd,app):
                    return "partial","刚才的应用已切换，未向其他窗口输入。"
            else:
                hwnd=await app_windows.ensure(self,app)
            if self.kill.stopped or self.reason:
                raise asyncio.CancelledError
            if hwnd and hwnd==win32gui.GetForegroundWindow() and app_windows.matches(hwnd,app):
                self.opened=app
                self.app_window=hwnd
                self.dialog.foreground_app=(app,hwnd,time.monotonic())
                self.progress("已核实 "+app+" 在前台",True)
                if self.strategy.aim=="open" and app_windows.open_only(self.request,app):
                    return "done",app+" 已在前台。"
            else:
                self.progress("正在从屏幕查找应用入口")
        finally:
            if monitor:
                monitor.stop()

    async def work(self):
        if self.watch:
            await asyncio.wait_for(self.watch.ready.wait(),5)
            if self.watch.failure or self.kill.stopped:
                return "paused",self.watch.failure or "已暂停"
        if self.demo and self.live:
            raise RuntimeError("离线测试禁止实操")
        flow=self.dialog.work
        if flow.field_reply=="cancel":
            return "stopped","已取消选择，未输入正文。"
        if flow.field_reply=="expired":
            self.blocker="result_changed"
            return "partial","上次的候选列表已失效，请重新说出应用、对象和内容。"
        if flow.field_reply=="repeat" and flow.field_offer:
            self.blocker="duplicate_target"
            self.decisions["choice_count"]=len(flow.field_offer.identities)
            return "asked",flow.field_offer.prompt
        if self.dialog.work.pending_write is True:
            return self.partial()
        if self.live and self.dialog.work.mode in {"retry","continue","handled"} and self.dialog.work.effect:
            if self.dialog.work.effect=="observed":
                return "done","上次操作已核实，没有重复执行。"
            view=self.dialog.work.effect_view
            if view and not self.dialog.restored and not self.dialog.after_stop:
                self.app_window,self.opened=view.hwnd,view.app
                if view.current(self):
                    self.progress("正在核实上次操作的结果")
                    if view.surface:
                        # A fresh worker has no live ring for the old visual
                        # ticket. Inspect visible pixels without opening a
                        # window, posting input or invoking a model.
                        import field_receipt
                        try:
                            status,text=await asyncio.wait_for(field_receipt.inspect_visible(
                                view.app,self.dialog.snapshot(),self.panel,self.decisions,
                                expected_hwnd=view.hwnd),12)
                        except Exception:
                            return "partial",field_receipt.NOT_FOUND
                        if status=="done" and view.current(self):
                            self.dialog.work.effect="observed"
                            self.dialog.work.effect_view=None
                            self.save()
                            return status,text
                        return "partial",field_receipt.NOT_FOUND
                    self.locator=SimpleNamespace(native=Native())
                    try:
                        if await view.observe(self):
                            return "done","已在指定对象下看到新内容，没有重复执行。"
                    finally:
                        await self.locator.native.close()
            return "partial","上次操作可能已生效，暂未核实结果，没有重复执行。"
        if self.demo and self.request=="本机播报测试":
            self.sayback="模拟器已开机。"
            return "done",self.sayback
        stats=gpu.intent(self.request,spoken=self.spoken)
        if stats and not self.demo and self.dialog.work.mode=="new":
            self.progress("正在本机查看显卡状态")
            measured=await asyncio.to_thread(gpu.report,stats)
            if measured[0]=="done":
                self.sayback=spoken_stats(measured[1])
            return measured
        if self.dialog.work.mode=="clarify" and self.dialog.work.local_choice:
            return "asked",self.dialog.reply
        if self.demo and self.request=="协作测试" and self.dialog.work.mode!="handled":
            self.assist=True
            self.dialog.work.recovery.allow_handoff=True
            self.dialog.work.recovery.blocked="资料列表"
            return "asked","还没找到「资料列表」。可以直接点这一步。｜换个办法｜我点好了，继续"
        first_plan=False
        if self.live and not self.demo:
            self.phase="planning"
            planning_monitor=None
            linked=field_action.followup(self)
            if linked is False:
                self.phase="application"
                return "asked","要在哪个应用里查找？请说应用名、对象和内容。"
            if linked:
                self.strategy=self.dialog.work.strategy
            close=app_windows.close_name(self.request) if not linked and self.dialog.work.mode=="new" else ""
            reference=research.direct(self) if not linked else None
            intent=intent_plan.candidate(self) if not (reference or linked) else None
            first_plan=bool(intent and not self.dialog.work.strategy)
            if not self.by_call and (intent or reference or close):
                planning_monitor=UserInputMonitor(self.kill,on_kill=lambda:self.loop.call_soon_threadsafe(
                    self.abort,"stopped","已通过双击 Esc 停止。")).start()
                if planning_monitor.error:
                    planning_monitor.stop()
                    return "paused","无法接收紧急停止按键，已暂停。"
            try:
                if close:
                    result=await app_windows.close_window(self,close)
                    if result:
                        return result
                    self.phase="planning"
                if reference:
                    if not self.web_model():
                        return "paused","联网核实需要在设置中填写 DeepSeek API Key。"
                    self.caption=self.dialog.caption="联网查证"
                    self.publish()
                    return await research.answer(self,reference)
                if intent or self.dialog.work.mode in {"continue","retry"}:
                    self.strategy=await intent_plan.understand(self,intent)
            finally:
                if planning_monitor:
                    planning_monitor.stop()
            if self.kill.stopped or self.reason:
                raise asyncio.CancelledError
        if self.strategy:
            outline=self.strategy
            self.caption=self.dialog.caption=outline.title
            self.dialog.long=True
            self.budget=max(self.budget,40)
            if self.dialog.work.mode=="new" or first_plan:
                if (len(self.dialog.requests)>1 and not outline.reuse and
                        (outline.app or outline.route) and not goal.refers_back(self.request)):
                    self.dialog.isolate(keep_current=True)
                self.dialog.plan.steps=list(outline.steps)
                self.dialog.plan.done=0
                self.dialog.plan.notes=[]
            self.publish()
            index=min(self.dialog.plan.done,len(self.dialog.plan.steps)-1)
            if index>=0:
                self.progress("准备"+self.dialog.plan.steps[index],True)
            if outline.route and outline.route.steps[0].kind=="search" and not outline.reuse:
                self.entry.query=outline.route.steps[0].value
                self.entry.search_goal=True
        self.local_options=launch.ambiguous_apps(self.request)
        if self.local_options:
            return "asked","你想打开的是哪个应用？｜"+"｜".join(self.local_options)
        if self.web:
            self.phase="web"
            result=await self.web.execute(self)
            if result:
                return result
        planned_web=bool(self.strategy and self.strategy.route)
        if planned_web and not self.web_tail:
            # If the dedicated browser is unavailable, the visual planner
            # must use the extracted phrase. Never reparse the full utterance
            # as a single local search or revive a stale tab after interruption.
            if self.strategy.reuse:
                return "partial","刚才的结果页已离开前台，未向其他窗口输入。"
            self.dialog.work.sequence=None
        native=None if self.web_tail or planned_web else self.dialog.work.action
        action=None if self.web_tail or planned_web or flow.field_offer else launch.app_request(self.request)
        seq=self.dialog.work.sequence if self.live and not self.demo else None
        if seq:
            self.budget=max(self.budget,len(seq.steps)+5)
            if self.dialog.work.mode=="handled" and not seq.restored and seq.current and not seq.current.action:
                seq.advance(self)
            result=await launch_prefix(seq,self)
            if result:
                if result[0]=="done":
                    self.sayback="已完成 "+str(len(seq.steps))+" 步。"
                return result
        elif native and self.live and not self.demo:
            result=await LocalRunner(self).execute(native)
            if result:
                if result[0]=="done":
                    if native.kind in {"emu_close","emu_status"}:
                        self.sayback=result[1]
                    elif native.kind=="android":
                        self.sayback="游戏正在运行。" if native.app else "模拟器已开机。"
                    elif native.kind=="focus":
                        self.sayback="模拟器已切到前台。"
                    elif native.kind=="browser":
                        self.sayback="浏览器已打开。"
                    elif native.name=="文件资源管理器":
                        self.sayback="文件夹已打开。"
                    if "后台" in result[1]:
                        self.sayback+="窗口在后台。"
                return result
        elif action and self.live and not self.demo:
            launch_result=await self.open_requested_app(*action)
            if launch_result:
                return launch_result
        elif (self.strategy and self.strategy.scope=="desktop" and self.strategy.app
              and not self.web_tail and not self.dialog.restored and not self.point):
            result=await self.locate_app(self.strategy.app)
            if result:
                return result
        if self.live and self.app_window and self.opened:
            self.field_action=FieldAction.bind(self)
            if self.field_action:
                self.field_path=field_path.FieldPath(self.field_action)
        if self.dialog.work.rejoining and self.dialog.work.field_session and not self.field_action:
            return "partial","原任务的应用窗口已经变化，保留已有内容，没有重复输入。"
        cfg = Config(provider="deepseek:deepseek-flash", decider="local", stt_language="zh",
                     dry_run=not self.live)
        if self.demo:
            provider = backend = Demo(self)
            display = DisplayGeometry(1, 0, 0, 800, 450, 1)
            if self.point:
                self.pin="标记点（500，500）"
        else:
            if not self.panel or not win32gui.IsWindow(self.panel):
                raise RuntimeError("悬浮窗已关闭")
            if self.live and not await launch.wait_for_target(self.panel,self.kill,self.focus_target):
                return "paused","没能把焦点切回应用，已暂停。你可以说「打开记事本」或点一下要操作的窗口后说「继续」。"
            provider = get_provider(cfg.provider, cfg)
            self.local_only=not bool(credential())
            display = pick_display()
            front = win32gui.GetForegroundWindow()
            if self.web_window and front!=self.web_window:
                return "partial","目标窗口已离开前台，保留已完成的步骤。"
            if self.app_window and (front!=self.app_window or not app_windows.matches(front,self.opened)):
                return "partial","目标应用已切换，未向其他窗口输入。"
            revised=self.dialog.work.revise_window
            if revised and revised!=(front,local_pilot.browser_at(front)):
                return "paused","刚才搜索的浏览器窗口已经切换。请在目标窗口说出完整搜索词。"
            if front and front!=self.panel:
                try:
                    l,t,r,b = win32gui.GetWindowRect(front)
                    display=display_at((l+r)/2,(t+b)/2) or display
                except Exception:
                    pass
            backend = Screen(make_backend(),self.panel)
            if self.point:
                x,y,hwnd=self.point
                display=display_at(x,y)
                if not display or self.inside((x,y)) or not hwnd or win32gui.WindowFromPoint((x,y))!=hwnd:
                    return "paused","标记位置被遮挡或窗口已变化。请重新指位置。"
                u=round((x-display.x)*1000/display.width_pt)
                v=round((y-display.y)*1000/display.height_pt)
                self.pin=f"用户手动标记点（{u}，{v}），全图千分坐标。用来理解“这里”或“这个”，不是操作授权。须看图核实。"
            if self.live:
                self.locator = Locator(backend,self)
                self.explorer=desktop_scroll.Explorer(self)
                flow=self.dialog.work
                if seq:
                    pause=seq.prepare(self)
                    if pause:
                        return pause
                    self.pilot=LocalPilot(self,seq.current.text)
                elif not self.web_tail and not self.strategy and (flow.mode=="new" or flow.mode=="choice" and not self.dialog.restored):
                    self.pilot=LocalPilot(self,native.tail if native and self.opened else self.request)
        provider = Planner(provider,self)
        clock, ring = SessionClock(), FrameRing(cfg.ring_size)
        decider = get_decider(cfg.decider, cfg)
        executor = PanelExecutor(self, GuardedInput(self) if self.live else make_input_backend(False),
                            clock, self.kill, live=self.live)
        gate = decisions.AutomaticGate(self, decider, threshold=cfg.risk_threshold, timeout_s=cfg.risk_timeout_s,
                                       mode=cfg.risk_check, live=self.live, fast_path=cfg.risk_fast_path)
        tasks = TaskStore()
        monitor = capture = None
        try:
            self.brain = PanelBrain(self, provider=provider, decider=decider, ring=ring, executor=executor,
                gate=gate, clock=clock, tasks=tasks, killswitch=self.kill, printer=self.log,
                cursor=None if self.demo else cursor_position,
                config=BrainConfig(max_turns=self.budget, draw=False,
                    max_seconds=600 if self.dialog.long else 180, max_tokens=cfg.max_tokens, language="zh",
                    dry_run=not self.live, show_events=False, coordinate_space=cfg.coordinate_space))
            def stop(why):
                self.kill.trigger(why)
                self.loop.call_soon_threadsafe(self.abort, "stopped", why)

            if not self.demo:
                notify = watch_user_input(self.brain, executor, self.loop)
                def on_input(kind, keycode, at):
                    if kind=="mouse_down" and self.inside(win32gui.GetCursorPos()):
                        # In-panel controls such as Mute have their own semantics.
                        # Foreground checks still forbid posting into the panel.
                        return
                    notify(kind, keycode, at)
                monitor = UserInputMonitor(self.kill, on_user_input=on_input if self.live else None,
                    on_kill=lambda: stop("已通过双击 Esc 停止。")).start()
                if monitor.error and self.live:
                    raise RuntimeError("无法启动紧急停止监听，实操已取消。")
                self.brain.user_idle = monitor.idle_for
            capture = Capturer(backend, display, clock, ring, fps=cfg.fps, max_edge=PROFILES[self.dialog.meter.profile],
                gate=self.field_path.frames if self.field_path else None,
                jpeg_quality=cfg.jpeg_quality, on_capture_lost=lambda: stop("屏幕捕获中断，已停止。")).start()
            prompt = self.dialog.prompt()
            if self.web_result is not None:
                prompt+="\n前面的网页步骤已完成，已切换到"+self.opened+"。只在此应用中完成剩余要求："+self.web_tail
            elif self.web_tail:
                prompt+="\n已在独立浏览器核实前面的步骤，不要重新打开浏览器或重复搜索。只继续用户剩余要求："+self.web_tail
            elif self.opened and native and native.tail:
                prompt+="\n已经在本机核实 "+self.opened+" 正在运行。不要重复启动。只按当前屏幕做接下来的要求："+native.tail
            elif self.opened:
                prompt+="\n已在本机核实 "+self.opened+" 在前台。不要重复打开，观察屏幕后继续剩余要求。"
            self.brain.note_task_id = tasks.add((self.dialog.work.goal or self.request)[:100], activate=True).id
            if self.dialog.work.pending_write:
                if not await self.recover_write():
                    return self.partial()
            elif self.field_action and self.field_action.pending:
                if await self.field_action.recover(self):
                    self.progress("已核对刚才填写的原文，正在接着处理",True)
                    self.brain.feedback.append("同一对象的正文已核对。不要重复输入，仅核对同一对象下的发送按钮。")
                else:
                    self.brain.feedback.append("上次可能已经输入。不要重复填写，先找回原编辑框焦点并检查当前标题和内容。")
            self.phase="search_box" if self.field_action else "screen"
            result = await self.brain.run(prompt)
            import outcomes
            if self.dialog.work.pending_write and result.status not in {"stopped","killed","cancelled","error"}:
                return self.partial()
            if result.status=="error":
                self.fault=outcomes.failure(result.error,model=bool(getattr(result,"failed_model","")))
                return "error",self.fault
            receipt=outcomes.incomplete(self,result)
            if receipt:
                return receipt
            if result.status=="done" and self.field_action:
                if self.dialog.work.effect=="observed":
                    return "done","已在指定对象下看到新内容。"
                return outcomes.partial(self,"pending_effect" if self.dialog.work.effect else "send")
            if result.status=="done" and seq and not seq.current:
                self.sayback="已完成 "+str(len(seq.steps))+" 步。"
            detail = str(result.summary or "")
            if result.error:
                detail += " " + str(result.error)
            return result.status, redact(detail.strip())[:1400]
        finally:
            executor.release_all()
            if capture:
                capture.stop()
            if monitor:
                monitor.stop()
            tasks.close()
            self.dialog.remember(self.brain)
            if self.field_path and self.field_path.visual:
                self.field_path.visual.release()
            if self.locator:
                await self.locator.native.close()

    async def finish(self):
        try:
            status, text = await self.task
        except asyncio.CancelledError:
            status, text = "stopped", "已停止"
        except Exception as exc:
            import outcomes
            self.fault=outcomes.failure(exc)
            status, text = "error",self.fault
        if self.watch and not self.watch.heard.is_set():
            self.watch.cancel.set()
        if self.reason:
            status, text = self.reason
        elif self.manual_pause and status in {"stopped","killed","cancelled"}:
            status,text="paused","已暂停，正在等待你的修改。"
        if self.watch and self.watch.heard.is_set() and not (self.reason and self.reason[0]=="stopped"):
            status,text="paused",("已按语音暂停，音频未上传。" if self.watch.local_only else "已按语音暂停，等你补充要求。")
        if status == "error":
            import outcomes
            text=outcomes.receipt(self,getattr(self,"fault",None) or outcomes.failure(text))
        if status in {"asked","done"} and decisions.asks_permission(text):
            self.blocker="permission"
            status,text=self.partial()
        self.assist=self.assist and status=="asked"
        self.dialog.complete(status, text or self.last_say)
        self.dialog.record(self,status)
        self.publish()
        options = []
        if status == "asked":
            text,options=split_question(text)
        self.options=options
        watching=False
        if self.assist and not self.handoff_disabled:
            r=self.dialog.work.recovery
            r.delivered+=1
            if self.demo:
                watching=True
            elif self.live and r.point and r.foreground and not r.manual_target:
                self.handoff=Handoff(self,send)
                watching=await self.handoff.start()
        send("end", self.id, status=status, text=text, options=options,assist=self.assist,watching=watching,
             sayback=bool(status=="done" and self.sayback and self.by_call),
             interrupted=bool(self.watch and self.watch.heard.is_set() and not self.watch.local_only))


def prepare_native_libraries():
    # On Windows, loading NumPy's native runtime for the first time in a pool
    # thread can block while the pipe reader waits for the next UI message.
    # Import ahead of the reader. This opens no audio stream and takes no image.
    try:
        from voicegate import model
        model()
    except Exception:
        # The audio path refuses to run without a working detector. Text
        # tasks and native Windows OCR remain available independently.
        pass
    try:
        import sounddevice
    except Exception:
        pass
    try:
        import rapidocr_onnxruntime
    except Exception:
        pass
    try:
        speech_libraries()
    except Exception:
        pass
    try:
        import win32com.client
        duplex.recognizer_libraries()
    except Exception:
        pass


async def serve(args):
    args.store = None
    saved = None
    if not args.fixture:
        ensure_dpi_aware()
        DATA.mkdir(parents=True,exist_ok=True)
        args.store = Checkpoint(DATA / "previous.dpapi")
        args.web=WebTasks(DATA / "web")
        try:
            saved = args.store.read()
        except Exception:
            send("warning", text="上次记录无法读取，可以新建任务。")
    else:
        # Fixture routes have no dependency on the user's installed software.
        launch.ambiguous_apps=lambda text: ([launch.MUMU,"UU加速器","UU远程"]
                if launch.AMBIGUOUS.search(text) and "打开" in text else [])
    queue = asyncio.Queue()
    loop = asyncio.get_running_loop()

    dialog, job, finished = Conversation(), None, None
    voice = stop_voice = voice_id = voice_stream = None
    probe = None
    review_task=None
    review_id=None
    point=None
    phone = None
    phone_live = False

    def on_phone(line,stage,turn,fields):
        if line is not phone:
            return
        if stage in {"escape","error","start","reconnecting"} and review_task and not review_task.done():
            review_task.cancel()
        if stage in {"escape","error","start","reconnecting"} and job and job.task and not job.task.done():
            job.interrupt_source=job.interrupt_source or {"escape":"escape","start":"speech"}.get(stage,"audio")
            job.abort("stopped" if stage=="escape" else "paused",
                      "已紧急停止" if stage=="escape" else "听到说话，已暂停。" if stage=="start" else "通话中断，已暂停。")
        if stage=="start":
            line.pending=None
        if stage in ("escape","error","reconnecting") and job:
            job.cancel_handoff()
        if stage=="lead":
            # A stable, complete launch clause may start a harmless Windows app
            # while the user continues. Never speculate edits or generic commands.
            if (not phone_live or args.fixture or turn!=line.turn or not line.speaking or
                    line.muted.is_set() or line.closed.is_set() or not win32gui.IsWindow(args.panel)
                    or fields["name"] not in launch.EARLY|launch.REFOCUS_ONLY or dialog.status in {"asked","limit"}
                    or (job and not job.task.done())):
                return
            try:
                line.pending=launch.begin(fields["name"],existing_only=fields["name"] in launch.REFOCUS_ONLY,
                    cancelled=lambda:line.closed.is_set() or line.muted.is_set() or turn!=line.turn)
            except OSError:
                line.pending=None
            if not line.pending:
                return
            line.lead_turn=turn
            if line.pending.existing:
                fields["target"]=line.pending.existing
        if stage=="final":
            if turn!=line.turn or line.closed.is_set() or line.muted.is_set():
                return
            options=split_question(dialog.reply)[1] if dialog.status=="asked" else ()
            utterance=speech_names(fields["text"])
            fields=interpret(utterance,options=options,
                             answering=dialog.status=="asked",pinned=point is not None,
                             assisting=bool(dialog.status=="asked" and ((job and job.assist) or technical(dialog.reply))))
            if dialog.status in {"paused","asked","limit","running"} and fields["action"]=="submit":
                topic=gpu.intent(utterance,spoken=True)
                if topic:
                    fields=dict(action="brief",text=topic,question="")
        send("call",line.id,stage=stage,turn=turn,**fields)

    def reader():
        try:
            for line in sys.stdin:
                msg = json.loads(line.lstrip("\ufeff"))
                # Also signal the executor from the pipe thread: it can still be
                # posting a long unicode batch while the asyncio loop is busy.
                current = job
                if current and (msg["op"] in {"quit","clear","mic"} or
                        (msg["op"] in ("pause","stop") and current.id==msg.get("id")) or
                        (msg["op"]=="run" and not msg.get("handback")) or
                        (msg["op"]=="call_end" and phone and msg.get("call")==phone.id)):
                    current.handoff_disabled=True
                if msg["op"] in {"call_end","quit"} and phone and (msg["op"]=="quit" or msg.get("call")==phone.id):
                    phone.shutdown()
                    if current:
                        current.interrupt_source=current.interrupt_source or "disconnected"
                        current.kill.trigger("call ended")
                if current and msg["op"] in {"mic","pause","stop","quit","clear","run"}:
                    if msg["op"] not in {"pause","stop"} or current.id == msg.get("id"):
                        current.manual_pause=msg["op"] in {"mic","pause"}
                        current.interrupt_source=current.interrupt_source or {"mic":"microphone","pause":"panel","run":"replacement",
                            "clear":"stop","stop":"stop","quit":"disconnected"}.get(msg["op"],"other")
                        current.kill.trigger("user interruption")
                loop.call_soon_threadsafe(queue.put_nowait, msg)
                if msg["op"] == "quit":
                    return
        finally:
            if job:
                job.interrupt_source=job.interrupt_source or "disconnected"
                job.kill.trigger("panel disconnected")
            loop.call_soon_threadsafe(queue.put_nowait, {"op":"quit"})

    prepare_native_libraries()
    if not args.fixture:
        def warm_speech():
            try:
                prepare_recognizer()
            except Exception:
                pass
        threading.Thread(target=warm_speech,daemon=True,name="local-asr").start()
    threading.Thread(target=reader, daemon=True).start()
    send("ready", saved=bool(saved), configured=bool(args.fixture or credential()))
    if not args.fixture:
        args.bridge=Bridge()
        args.bridge.warm()
    try:
        while True:
            msg = await queue.get()
            op = msg["op"]
            if review_task and (op in {"run","clear","quit","restore","mic","reply","call_end"}
                    or (op in {"stop","pause"} and msg.get("id")==review_id)):
                if not review_task.done():
                    review_task.cancel()
                await asyncio.gather(review_task,return_exceptions=True)
                review_task=review_id=None
            if probe and op in {"mic_check","cancel_check","mic","reply","run","stop","clear","quit","restore","call_start"}:
                probe.cancel()
                await asyncio.gather(probe,return_exceptions=True)
                probe=None
            if op=="mic_check":
                if (phone and not phone.closed.is_set()) or (job and not job.task.done()) or (voice and not voice.done()):
                    send("mic_check",msg["id"],stage="busy",text="麦克风正在使用，请稍后重试。")
                else:
                    probe=asyncio.create_task(check_mic(send,msg["id"],args.fixture))
                continue
            if op=="cancel_check":
                continue
            if op=="call_start":
                if phone:
                    await phone.close()
                if voice:
                    voice.cancel()
                    await asyncio.gather(voice,return_exceptions=True)
                    voice=voice_stream=None
                phone_live=msg.get("live") is True
                if args.fixture and msg.get("testAudio"):
                    from fixture_audio import FixtureAudio
                    phone=FixtureAudio(msg["call"],on_phone,lambda:job,fixture=True)
                else:
                    phone=Phone(msg["call"],on_phone,lambda:job,fixture=args.fixture)
                phone.task=asyncio.create_task(phone.serve())
                continue
            if op.startswith("call_"):
                if not phone or phone.id!=msg.get("call"):
                    continue
                if op=="call_end":
                    if job:
                        job.cancel_handoff()
                    if job and not job.task.done():
                        job.abort("stopped","通话已结束，任务已停止。")
                    await phone.close()
                    phone=None
                elif op=="call_mute":
                    phone.mute(msg.get("muted") is True)
                    send("call",phone.id,stage="mute",turn=phone.turn,muted=phone.muted.is_set())
                    if phone.ready and not phone.muted.is_set():
                        send("call",phone.id,stage="ready",turn=phone.turn)
                elif op=="call_discard":
                    phone.reset_audio()
                elif op=="call_say":
                    if msg.get("turn")!=phone.turn or (job and not job.task.done()):
                        phone.post("read_done",serial=msg["serial"],ok=False)
                    else:
                        question,choices=split_question(dialog.reply) if dialog.status=="asked" else ("",[])
                        if job and job.assist and dialog.status=="asked":
                            cue="我还没找到。你可以说换个办法，或者点好后告诉我。"
                        else:
                            cue=duplex.cue(question,choices)
                        phone.say(msg["serial"],cue)
                elif op=="call_result":
                    speak_result(phone,job,msg)
                elif op=="call_brief":
                    def valid():
                        return (msg.get("turn")==phone.turn and not phone.speaking and
                                not phone.closed.is_set() and not phone.muted.is_set() and
                                (not job or job.task.done()))
                    reply=await brief(dialog,msg.get("topic"),args.fixture,continuing=msg.get("continuing") is True) if valid() else ""
                    if reply and valid():
                        phone.post("brief",serial=msg["serial"],text=reply)
                        phone.say(msg["serial"],reply)
                    else:
                        phone.post("read_done",serial=msg["serial"],ok=False)
                elif op=="call_silence":
                    phone.cancel_prompt()
                elif op=="call_mode":
                    phone_live=msg.get("live") is True
                elif op=="call_sample" and args.fixture:
                    phone.fixture_say(msg["text"],msg.get("partial"))
                elif op=="call_audio" and args.fixture and hasattr(phone,"samples_queued"):
                    phone.samples_queued.put_nowait(msg["name"])
                continue
            if op=="fixture_handback" and args.fixture:
                if job and job.id==msg.get("id") and job.assist and dialog.status=="asked":
                    send("handback",job.id,nonce="offline")
                continue
            if op=="assist_pause":
                if job and job.id==msg.get("id") and job.assist:
                    job.cancel_handoff()
                continue
            if op=="run" and msg.get("handback"):
                if not (job and msg.get("previous")==job.id and job.assist and not job.handoff_disabled
                        and dialog.status=="asked" and not msg.get("fresh") and not msg.get("spoken")
                        and not (phone and (phone.speaking or phone.closed.is_set() or phone.turn!=msg.get("turn")))
                        and ((args.fixture and msg["handback"]=="offline") or
                        (job.live and msg.get("live") is True and job.handoff and job.handoff.grant(msg["handback"])))):
                    send("end",msg["id"],status="paused",text="当前窗口已改变。说「我点好了」可以继续。",options=[])
                    continue
                msg["text"]="我点好了，继续"
                msg["_handback"]=True
            if op=="run" and msg.get("call") and (not phone or phone.closed.is_set() or
                    phone.id!=msg["call"] or (msg.get("spoken") and
                    (phone.turn!=msg.get("turn") or phone.muted.is_set() or phone.speaking))):
                send("end",msg["id"],status="paused",text="已放弃过期语音。",options=[])
                continue
            if op=="point":
                point=None
                try:
                    if args.fixture:
                        point=(400,225,1)
                    else:
                        pos=win32gui.GetCursorPos()
                        hwnd=win32gui.WindowFromPoint(pos)
                        l,t,r,b=win32gui.GetWindowRect(args.panel)
                        if hwnd and not (l<=pos[0]<r and t<=pos[1]<b):
                            point=(*pos,hwnd)
                except Exception:
                    point=None
                send("point",msg["id"],ok=point is not None)
                continue
            if op=="unpoint":
                point=None
                continue
            if op=="test_voice" and args.fixture and voice_stream:
                if isinstance(voice_stream,Steering):
                    voice_stream.replay_fixture(msg.get("text","请改成蓝色"))
                else:
                    voice_stream.replay_fixture()
                continue
            if op=="mic_end":
                if msg.get("voice")==voice_id and stop_voice:
                    stop_voice.set()
                continue
            if op=="reply" and not (job and job.id==msg.get("id") and job.task.done()
                    and job.auto_voice and dialog.status=="asked"):
                send("voice",msg["voice"],stage="error",text="语音回答已过期，请重新输入。")
                continue
            if op=="mic_cancel" and msg.get("voice")!=voice_id:
                continue
            if op=="stop" and job and msg.get("id")!=job.id:
                continue
            if voice and op in {"mic","reply","mic_cancel","quit","clear","run","stop"}:
                if voice_stream:
                    voice_stream.cancel.set()
                voice.cancel()
                await asyncio.gather(voice,return_exceptions=True)
                voice=voice_stream=None
            if op in {"mic","reply"}:
                if job:
                    job.cancel_handoff()
                if job and not job.task.done():
                    job.abort("paused","已暂停，等你补充要求。")
                voice_id=msg["voice"]
                if op=="reply" or msg.get("autoVoice") is True:
                    voice_stream=Steering(job or SimpleNamespace(id=msg["id"]),send,args.fixture,
                        mode="reply" if op=="reply" else "push", uid=voice_id,
                        options=job.options if job and dialog.status=="asked" else (),
                        answering=dialog.status=="asked",pinned=point is not None,
                        follow=op=="reply" or msg.get("handsfree") is True)
                    stop_voice=voice_stream.stop
                    voice=asyncio.create_task(voice_stream.run())
                else:
                    stop_voice=asyncio.Event()
                    voice=asyncio.create_task(dictate(send,voice_id,stop_voice,args.fixture))
                if job and op=="mic":
                    await finished
                    job=None
                continue
            if op == "restore" and not job and saved:
                dialog = Conversation.from_snapshot(saved)
                send("restored", msg["id"], recent=dialog.recent, goal=dialog.work.goal or dialog.requests[0],title=dialog.caption,
                     status=dialog.status, wasLive=dialog.live, extended=dialog.long,
                     usage=dialog.meter.report(), **dialog.plan.state())
                saved = None
                continue
            if op not in {"run","stop","pause","clear","quit"}:
                continue
            if op=="run" and TOKEN_IN_TASK.search(str(msg.get("text",""))):
                if job and job.task and not job.task.done():
                    job.abort("paused","检测到疑似密钥，已暂停。")
                    await finished
                send("end",msg["id"],status="stopped",text="未发送疑似密钥，请在设置中填写。")
                continue
            if op=="run" and not args.fixture and re.search("发送结果",str(msg.get("text",""))):
                import field_receipt
                review=field_receipt.ASK.fullmatch(str(msg.get("text","")).strip())
                if review:
                    if job and job.task and not job.task.done():
                        send("end",msg["id"],status="paused",text="当前任务还在进行，尚未核对。",options=[])
                        continue
                    review_id=msg["id"]
                    review_task=asyncio.create_task(field_receipt.review(
                        review[1].strip(),review_id,args.store,args.panel,send))
                    await asyncio.sleep(0)
                    continue
            if op=="stop" and not job and dialog.status=="asked":
                dialog.complete("stopped","")
                continue
            if op in {"stop","pause"} and (not job or msg["id"] != job.id):
                continue
            if op=="run" and not msg.get("fresh") and dialog.status=="asked" and dialog.requests:
                options=split_question(dialog.reply)[1]
                previous=dialog.requests[-1]
                if options and options==launch.ambiguous_apps(previous):
                    msg["text"]=launch.resolve_choice(msg.get("text",""),options,previous)
            if job:
                job.cancel_handoff()
                if not job.task.done():
                    # Replacing an active stream is an interruption. Only an
                    # explicit stop or a fresh session should erase context.
                    if op=="run" and not msg.get("fresh"):
                        job.interrupt_source=job.interrupt_source or "replacement"
                        job.abort("paused","已收到补充要求。")
                    else:
                        job.abort("paused" if op=="pause" else "stopped",
                                  "已暂停，可修改要求。" if op=="pause" else "已停止。")
                await finished
                if op=="stop" and dialog.status in {"asked","paused"}:
                    dialog.complete("stopped","")
                    job.save()
                job = None
            if op == "quit":
                break
            if op=="run" and msg.get("text") and msg.get("spoken"):
                msg["text"]=speech_names(msg["text"])
            draft_origin=0
            if op=="run" and msg.get("live") and not msg.get("pin") and not dialog.restored:
                snapshot=dialog.snapshot() if dialog.requests else saved
                draft_origin=field_action.check_interrupted(snapshot,msg.get("text"))
            if op == "clear" or msg.get("fresh"):
                dialog = Conversation()
                saved = None
                if args.store:
                    try:
                        args.store.clear()
                    except OSError:
                        send("warning", text="本次上下文已清空，但本地旧记录未能删除。")
            if op != "run":
                if op=="clear":
                    point=None
                continue
            if msg.get("call") and msg.get("spoken") and phone and phone.lead_turn==msg.get("turn"):
                msg["_ticket"]=phone.pending
                phone.pending=None
            msg["point"] = point if msg.get("pin") else None
            point=None
            dialog.submit(msg)
            dialog.draft_origin=draft_origin if dialog.work.mode=="new" else 0
            if not dialog.requests:
                send("end", msg["id"], status="error", text="请先输入任务。")
                continue
            job = Job(msg, dialog, args)
            send("started", job.id)
            job.publish()
            job.usage()
            if msg.get("handsfree") is True:
                if job.auto_voice and msg.get("pauseOnly") is not True:
                    job.watch = Steering(job,send,args.fixture)
                else:
                    job.watch = Listen(job,send,args.fixture,local_only=msg.get("pauseOnly") is True)
                voice_stream=job.watch
                stop_voice,voice_id=job.watch.stop,job.watch.uid
                voice=asyncio.create_task(job.watch.run())
            job.task = asyncio.create_task(job.work())
            finished = asyncio.create_task(job.finish())
    finally:
        if job:
            job.cancel_handoff()
        if phone:
            await phone.close()
        if review_task:
            review_task.cancel()
            await asyncio.gather(review_task,return_exceptions=True)
        if probe:
            probe.cancel()
            await asyncio.gather(probe,return_exceptions=True)
        if voice:
            voice.cancel()
            await asyncio.gather(voice,return_exceptions=True)
        if job and not job.task.done():
            job.abort("stopped", "窗口已关闭")
            await finished
        if getattr(args,"bridge",None):
            await args.bridge.shutdown()
        if getattr(args,"web",None):
            await args.web.close()
        await aclose_all()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixture", action="store_true")
    parser.add_argument("--panel", type=int, default=0)
    asyncio.run(serve(parser.parse_args()))
