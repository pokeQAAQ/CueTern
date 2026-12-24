"""In-memory editors. No Windows input hooks, UI automation or network."""
import asyncio
import json
import unittest
from unittest.mock import AsyncMock,patch

from freefall.act.events import TYPE_CHUNK
import locator
import test_pipeline as pipeline
from test_targeting import WIN,field
import worker as w


class InterruptedType(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # Reuse the synthetic capture, fake model, UIA stub and DryRunBackend
        # without inheriting and running the entire desktop pipeline suite.
        await pipeline.Pipeline.asyncSetUp(self)
        config=w.BrainConfig
        self.enterContext(patch.object(w,"BrainConfig",side_effect=lambda **kw:
                                      config(app_response_timeout_s=.03,**kw)))
        self.enterContext(patch.object(w,"Screen",side_effect=lambda backend,panel:backend))
        self.enterContext(patch.object(w.app_windows,"ensure",side_effect=AssertionError("app launch")))
        self.reads=[]
        self.runtime="1.8"
        self.submitted_early=False
        self.mode="different"
        # Exact same text, but slightly different line formatting on retry.
        self.provider.scripts=['type'+space+'"松林"\npress return\n' for space in (" ","   "," ")]
        self.provider.scripts+=['done "未找到目标控件"\n']*4

    def typed(self):
        return "".join(e.text for e in self.dry.posted if e.kind=="unicode")

    async def ui(self,request):
        if request["op"]=="focus":
            return [dict(field(150,110,name="编辑",aid="note"),runtime=self.runtime,pid=71)]
        if request["op"]=="fieldFocus":
            if self.mode=="missing" or self.mode=="lost" and self.typed():
                return []
            return [dict(runtime=self.runtime,pid=71,token="e"*32)]
        if request["op"]=="sameField":
            if self.mode=="unknown":
                return []
            if not request["expected"]:
                return [not self.typed()]
            if len(self.reads)<3 and any(e.kind=="key_down" for e in self.dry.posted):
                self.submitted_early=True
            self.reads.append(self.typed())
            if self.mode in {"exact","lost"} or self.mode=="delayed" and len(self.reads)>2:
                return [self.typed()==request["expected"]]
            return [False]
        return []

    async def exercise(self):
        job=await pipeline.Pipeline.run_job(self,"在这个编辑框输入「松林」，然后按回车")
        self.assertEqual(self.typed(),"松林",job.brain.confirmed)
        self.assertFalse(any(e.kind=="mouse_down" for e in self.dry.posted))
        return job

    def assert_not_submitted(self,job):
        self.assertFalse(any(e.kind in {"key_down","mouse_down"} for e in self.dry.posted))
        self.assertNotIn(job.dialog.status,{"done","error"})

    async def check_unverified(self):
        self.assert_not_submitted(await self.exercise())
        self.assertRegex(self.records[-1][1]["text"],r"已经输入|已输入|输入框")

    async def test_mismatch_does_not_retype_or_submit(self):
        await self.check_unverified()

    async def test_unreadable_receipt_does_not_retype_or_submit(self):
        self.mode="unknown"
        await self.check_unverified()

    async def test_slow_editor_retries_observation_only(self):
        self.mode="delayed"
        job=await self.exercise()
        self.assertNotEqual(job.dialog.status,"error")
        self.assertGreaterEqual(len(self.reads),3)
        self.assertFalse(self.submitted_early)

    async def check_verified(self,instruction):
        self.provider.scripts=[s.replace("press return\n","") for s in self.provider.scripts]
        job=await pipeline.Pipeline.run_job(self,instruction)
        self.assertNotEqual(job.dialog.status,"error")
        self.assertEqual(self.typed(),"松林",job.brain.confirmed)

    async def test_negative_repeat_request_is_not_permission_to_duplicate(self):
        self.mode="exact"
        await self.check_verified("在这个编辑框输入「松林」，不要重复输入")

    async def test_loss_of_uia_ticket_does_not_erase_verified_input(self):
        self.mode="lost"
        await self.check_verified("在这个编辑框输入「松林」，然后检查文字")

    async def test_distinct_verified_fields_can_receive_the_same_literal(self):
        # A form can auto-advance between two observations in the same window.
        values={"1.8":"","1.9":""}
        memory_post=self.dry.post
        def write(event):
            memory_post(event)
            if event.kind=="unicode":
                values[self.runtime]+=event.text
        async def form(request):
            self.runtime="1.8" if len(self.provider.calls)<=1 else "1.9"
            if request["op"]=="sameField":
                return [values[self.runtime]==request["expected"]]
            return await self.ui(request)
        self.dry.post=write
        self.provider.scripts=['type "松林"\n','type "松林"\n','done "已填好两栏"\n']
        with patch.object(locator.Native,"ask",side_effect=form):
            job=await pipeline.Pipeline.run_job(self,"在表格第一栏和第二栏各输入「松林」")
        self.assertEqual(values,{"1.8":"松林","1.9":"松林"})
        self.assertEqual(job.dialog.status,"done")

    def simulate_takeover(self,*,change_field=False):
        # Notify via the real event-loop adapter, but never install an OS hook.
        # The executor observes the takeover only after posting its first chunk.
        monitor=w.watch_user_input
        writes=[]
        def listen(brain,executor,loop):
            notify=monitor(brain,executor,loop)
            memory_post=self.dry.post
            def takeover(event):
                memory_post(event)
                if event.kind=="unicode":
                    writes.append((self.runtime,event.text))
                    if len(writes)==1:
                        if change_field:
                            self.runtime="1.9"
                        notify("mouse_move")
            self.dry.post=takeover
            return notify
        self.enterContext(patch.object(w,"watch_user_input",side_effect=listen))
        return writes

    async def test_takeover_after_posting_unicode_cannot_repeat_the_text(self):
        writes=self.simulate_takeover()
        job=await self.exercise()
        self.assertEqual(writes,[("1.8","松林")])
        self.assert_not_submitted(job)

    async def test_takeover_when_the_original_editor_becomes_unreadable(self):
        self.mode="unknown"
        self.simulate_takeover()
        self.assert_not_submitted(await self.exercise())

    async def check_partial_write(self):
        writes=self.simulate_takeover(change_field=True)
        text="山谷"*(TYPE_CHUNK//2+4)
        self.provider.scripts=[s.replace("松林",text) for s in self.provider.scripts]
        job=await pipeline.Pipeline.run_job(self,"在这个编辑框输入「"+text+"」，然后按回车")
        self.assertEqual(writes,[("1.8",text[:TYPE_CHUNK])])
        self.assertEqual(self.runtime,"1.9")
        self.assert_not_submitted(job)

    async def test_partial_write_cannot_follow_focus_to_another_field(self):
        await self.check_partial_write()

    async def test_partial_write_without_a_ticket_cannot_follow_focus(self):
        self.mode="missing"
        await self.check_partial_write()

    async def test_takeover_during_field_probe_does_not_write_in_the_new_editor(self):
        monitor=w.watch_user_input
        def listen(brain,executor,loop):
            self.notify=monitor(brain,executor,loop)
            return self.notify
        async def changing(request):
            if request["op"]=="fieldFocus" and self.runtime=="1.8":
                self.runtime="1.9"
                self.notify("mouse_move")
                await asyncio.sleep(0)  # Let the input event reach the brain.
            return await self.ui(request)
        self.provider.scripts=['type "松林"\npress return\n']+['done "未找到目标控件"\n']*4
        with (patch.object(w,"watch_user_input",side_effect=listen),
              patch.object(locator.Native,"ask",side_effect=changing)):
            job=await pipeline.Pipeline.run_job(self,"在这个编辑框输入「松林」，然后按回车")
        self.assertEqual(self.runtime,"1.9")
        self.assertFalse(self.dry.posted)
        self.assertNotIn(job.dialog.status,{"done","error"})

    async def test_changed_focus_before_dispatch_is_not_a_posted_edit(self):
        self.mentioned.return_value="鹭岛台"
        self.provider.outline=json.dumps(dict(scope="desktop",topic="",app="鹭岛台",aim="other",
                                             steps=["核对对象","填写原文","检查结果"],constraints=[]))
        self.provider.scripts=['type "晚间读书会"\npress return\n']*3+['done "未找到目标控件"\n']*4
        focus=[]
        async def changing(request):
            if request["op"]=="focus":
                # The initially empty search field loses focus between
                # assessment and dispatch, with the app and PID unchanged.
                focus.append("1.9" if len(focus)%2 else "1.8")
                return [dict(field(150,110,name="搜索",aid="searchBox"),
                             runtime=focus[-1],pid=71,searchRole=True)]
            return await self.ui(request)
        with (patch.object(w.app_windows,"ensure",new=AsyncMock(return_value=WIN)),
              patch.object(w.app_windows,"matches",return_value=True),
              patch("field_action.root_at",return_value=WIN),
              patch.object(locator.Native,"ask",side_effect=changing)):
            job=await pipeline.Pipeline.run_job(self,"在鹭岛台的晚间读书会里发送「明天见」")
        self.assertEqual(focus[:2],["1.8","1.9"])
        self.assertFalse(self.dry.posted)
        self.assertNotIn(job.dialog.status,{"done","error"})
        self.assertNotRegex(self.records[-1][1]["text"],r"已输入|已经输入")
