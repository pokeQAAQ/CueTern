"""Count provider-reported usage. Quality profiles change image size only."""
import asyncio
import json
import re
import deliberation as deep
import goal
import guidance
from freefall.types import Message

PROFILES = {"eco":960,"auto":1280,"fine":1600}

class Meter:
    def __init__(self, state=None):
        state = state or {}
        self.inputs = state.get("inputs", 0)
        self.outputs = state.get("outputs", 0)
        self.unknown = state.get("unknown", 0)
        self.calls = state.get("calls", 0)
        self.zooms = state.get("zooms", 0)
        self.thoughts = state.get("thoughts", 0)
        self.reasoning = state.get("reasoning", 0)
        self.searches = state.get("searches", 0)
        self.fetches = state.get("fetches", 0)
        self.profile = state.get("profile") if state.get("profile") in PROFILES else "auto"

    @property
    def used(self):
        return self.inputs + self.outputs

    def configure(self, profile):
        if profile in PROFILES:
            self.profile = profile

    def report(self):
        return dict(vars(self))

    def count(self, timing, zoom):
        self.calls += 1
        self.zooms += int(zoom)
        if timing is None or timing.input_tokens is None or timing.output_tokens is None:
            self.unknown += 1
        else:
            self.inputs += int(timing.input_tokens)
            self.outputs += int(timing.output_tokens)


def compact_context(text):
    # TaskStore repeats the active goal. Retain actions, progress and user edits.
    text = re.sub(r"(?m)^Tasks:\n[^\n]{0,160}\n(?=Screenshot:|Notes:)", "", text)
    lines = []
    for line in text.splitlines():
        if line.startswith("Confirmed commands: "):
            commands = line[20:].split("; ")
            recent = [c for c in commands if not c.startswith('note "目标')][-7:]
            line = "Confirmed commands: " + "; ".join(recent)
        if line.startswith("Notes: "):
            facts = [c for c in line[7:].split(" | ") if not c.startswith(("目标｜","计划｜","完成｜","调整计划｜"))]
            if not facts:
                continue
            line = "Notes: " + " | ".join(facts)
        lines.append(line)
    return "\n".join(lines)


class Planner:
    """Buffer one short command batch. A late question must preempt earlier clicks."""
    def __init__(self, provider, job):
        self.inner = provider
        self.job = job
        self.name = provider.name
        self.coordinate_space = getattr(provider, "coordinate_space", "pixels")
        self.timing = None

    @property
    def can_think(self):
        return (self.job.live and not self.job.demo and not getattr(self.job,"local_only",False)
                and deep.supported(self.inner))

    async def query(self, messages, images, max_tokens, zoom=False,*,level=None,reference=None):
        if getattr(self.job,"local_only",False):
            self.job.abort("paused","这一步需要看屏。请在设置中填写 DeepSeek API Key，然后说「继续」。本次没有上传画面。")
            raise asyncio.CancelledError()
        meter = self.job.dialog.meter
        if reference is not None and (not self.can_think or level is not deep.RESEARCH):
            raise ValueError("No research channel")
        if level is not None and self.can_think:
            if self.job.kill.stopped or self.job.reason:
                raise asyncio.CancelledError
            turn=deep.Result()
            self.sources=()
            self.excerpts=()
            try:
                async with asyncio.timeout(level.seconds):
                    answer=await deep.run(self.inner,self.job,level,messages,images,turn,reference=reference)
                    if answer:
                        self.sources=tuple(turn.sources)
                        self.excerpts=tuple(turn.excerpts)
                    return answer
            finally:
                self.timing=turn.timing
                meter.count(turn.timing,zoom)
                meter.thoughts+=1
                meter.reasoning+=turn.reasoning  # A subset of outputs, never added to used twice.
                meter.searches+=turn.searches
                meter.fetches+=turn.fetches
                self.job.usage()
        result = []
        before = getattr(self.inner, "timing", None)
        try:
            async with asyncio.timeout(30 if not zoom else 9):
                async for token in self.inner.stream(messages, images=images, max_tokens=max_tokens):
                    result.append(token)
        finally:
            timing = getattr(self.inner,"timing",None)
            if not zoom:
                self.timing = timing
            if not self.job.demo:
                meter.count(timing if timing is not before else None, zoom)
                self.job.usage()
        return "".join(result)

    async def stream(self, messages, *, images=(), max_tokens=600, **kwargs):
        self.job.chosen_control=None
        self.job.repaired_target=""
        self.job.field_batch=""
        if getattr(self.job,"back_once",False):
            self.job.back_once=False
            yield "press escape\n"
            return
        local=getattr(self.job,"pilot",None)
        if local and not local.disabled:
            batch=await local.batch(self.job.brain.ring.newest())
            if batch:
                yield batch
                return
        if self.job.demo:
            async for packet in self.inner.stream(messages, images=images, max_tokens=max_tokens):
                yield packet
            return
        path=getattr(self.job,"field_path",None)
        if path:
            batch=await path.next_step(self.job,self.job.brain.ring.newest(),self.coordinate_space)
            if batch:
                if batch.startswith("wait "):
                    self.job.field_batch="probe"
                    counts=self.job.decisions
                    counts["field_polls"]=counts.get("field_polls",0)+1
                elif batch.startswith("done "):
                    self.job.field_batch="done"
                else:
                    self.job.field_batch=path.awaiting
                    self.job.decisions["local_steps"]+=1
                yield batch
                return
        entry=getattr(self.job,"entry",None)
        if entry and entry.pending and not self.job.kill.stopped:
            # A typed search without its Return is incomplete. The normal
            # gate and executor will both re-check the focused field.
            yield "press return\n"
            return
        explorer=getattr(self.job,"explorer",None)
        if explorer and explorer.active:
            batch=await explorer.batch(self.job.brain.ring.newest())
            if batch:
                yield batch
                return
        prefix=guidance.SYSTEM+(guidance.PLAN if self.job.dialog.plan.steps else
                                guidance.NEW_PLAN if self.job.dialog.long else "")
        if self.coordinate_space!="norm1000":
            prefix=prefix.replace("全图左上0 0至右下1000 1000","当前截图像素坐标")
        brain=getattr(self.job,"brain",None)
        raw=messages[-1].content
        offered={}
        if brain:
            frame=brain.ring.newest()
            await guidance.focus(self.job)
            offered=await guidance.options(self.job,frame,self.coordinate_space)
            context=guidance.concise(self.job,raw)
            if context==raw:
                context=compact_context(raw)
            context=guidance.brief(self.job,context,offered)
            if getattr(brain,"trail",None) and (hint:=brain.trail.hint()):
                context+="\n"+hint
        else:
            context=compact_context(raw)
        if local and getattr(local,"seq",None) and local.seq.current and local.disabled:
            pending=[s.text for s in local.seq.steps[local.seq.index:]]
            context+="\n本机已处理前 "+str(local.seq.index)+" 步。只核实并继续以下用户步骤："+str(pending)
            if not getattr(self.job,"local_only",False) and local.flow.sequence is local.seq:
                # Once a planner owns the remainder it may have acted without a
                # local receipt. Do not replay the same steps on the next turn.
                local.flow.sequence=None
                self.job.save()
        try:
            batch=""
            if brain and self.can_think and (question:=guidance.selection(self.job,offered)):
                self.job.decisions["choices"]+=1
                self.job.progress("正在判断从哪个入口继续")
                reply=await self.query([Message("system",guidance.SELECT),
                    Message("user",guidance.encoded(question))],(),100,level=deep.CHOOSE)
                if self.job.kill.stopped or brain._stopping():
                    return
                index=guidance.selected(reply,offered,question)
                if index is not None:
                    batch="pick "+str(index)
                    self.job.decisions["chosen"]+=1
                else:
                    self.job.decisions["fallback"]+=1
            if not batch:
                msgs=[Message("system",prefix),Message("user",context)]
                if brain and self.can_think and (self.job.strategy or self.job.dialog.work.recovery.attempts):
                    hard=bool(self.job.dialog.work.recovery.attempts or self.job.blocker)
                    if hard:
                        self.job.progress("正在重新核对画面，换一种做法")
                    batch=await self.query(msgs,images,min(max_tokens,420),level=deep.REVIEW if hard else deep.STEP)
                    # A reasoning turn can exhaust its output before giving an
                    # action. Nothing has been dispatched. Try once without
                    # thinking, preserving the same frame and action checks.
                    if not batch.strip() and not self.job.kill.stopped and not brain._stopping():
                        self.job.progress("未收到操作，重新核对本次画面")
                        batch=await self.query(msgs,images,min(max_tokens,320))
                else:
                    batch=await self.query(msgs,images,min(max_tokens,420))
        except TimeoutError as exc:
            # The outer asyncio deadline can expire before the HTTP timer.
            # Route both through the same one-shot, pre-dispatch retry in
            # Brain.run. The partial buffer is discarded and the screen refreshed.
            from httpx import ReadTimeout
            raise ReadTimeout("Desktop planning request timed out") from exc
        # If the planner changed its mind, do not click before asking.
        raw_batch=batch
        batch=guidance.caption_pick(guidance.repair_target(batch,offered,self.job),offered)
        if raw_batch!=batch and not batch.startswith("wait ") and hasattr(self.job,"decisions"):
            self.job.decisions["repairs"]=self.job.decisions.get("repairs",0)+1
        commands = batch.splitlines()
        ask = [s for s in commands if s.strip().startswith("say ") and re.search("[?？｜|]|请确认|请选择|不确定",s)]
        # A question or seek replaces the rest of the batch. Only observations
        # made before its first action can possibly have been verified.
        notes=[]
        for line in commands:
            line=line.strip()
            if not line:
                continue
            if not line.startswith("note "):
                break
            if line.startswith(('note "计划｜','note "新计划｜','note "调整计划｜','note "完成｜')):
                notes.append(line)
        if ask:
            batch = "\n".join(notes+ask[:1])+"\n"
        elif guidance.an_option(batch,offered):
            batch,self.job.chosen_control=guidance.choose(batch,offered)
            if not self.job.chosen_control and brain:
                brain.feedback.append("该编号不属于当前画面，未点击。只用本轮编号，或看新图选目标。")
        elif explorer:
            search=next((m for s in commands if (m:=re.fullmatch(r'seek\s+"([^"\n]{2,38})"',s.strip()))),None)
            if search:
                if explorer.request(search[1]):
                    local=await explorer.batch(self.job.brain.ring.newest())
                else:
                    local=None
                if not local:
                    self.job.brain.feedback.append("先核对当前画面。这个目标没有更多可滚动区域，请改用别的入口。")
                batch="\n".join([*notes,local or "wait 160\n"])
        yield goal.preserve_quotes(batch,getattr(self.job,"request",""))
