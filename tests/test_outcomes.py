"""No live input, windows, inference, capture or network."""
import asyncio
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock, patch

import outcomes
import worker
from test_handsfree import make_job


class OutcomeTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.emit=self.enterContext(patch.object(worker,"send"))
        self.job=make_job("查看任务进度")

    async def test_interrupt_diagnostics_never_write_free_text(self):
        j=self.job
        j.phase="search_box"
        j.interrupt_source="speech"
        j.decisions.update(missing_labels=2,repairs=1,local_steps=4)
        j.task=asyncio.create_task(asyncio.sleep(0,result=("paused","听到说话，已暂停。")))
        await j.finish()
        row=j.dialog.diagnostics[-1]
        self.assertEqual((row["phase"],row["interrupt"],row["missing_labels"],row["repairs"],row["local_steps"]),
                         ("search_box","speech",2,1,4))
        j.phase=j.interrupt_source=j.request
        j.dialog.record(j,"paused")
        self.assertNotIn(j.request,str(j.dialog.diagnostics))

    async def test_emergency_stop_is_identified_separately(self):
        j=self.job
        j.task=asyncio.create_task(asyncio.sleep(1))
        j.abort("stopped","已通过双击 Esc 停止。")
        await j.finish()
        self.assertEqual(j.dialog.diagnostics[-1]["interrupt"],"escape")

    async def test_repeated_failure_keeps_checked_count_and_next_generic_step(self):
        j=self.job
        j.dialog.plan.steps=["打开列表","核实交付编号"]
        j.dialog.plan.done=1
        j.blocker="unverified"
        j.task=asyncio.create_task(asyncio.sleep(0,result=j.partial()))
        await j.finish()
        self.assertEqual(j.dialog.status,"partial")
        self.assertEqual(j.dialog.plan.done,1)
        self.assertIn("1/2",j.dialog.reply)
        self.assertIn("核实交付编号",j.dialog.reply)

    async def test_skipped_actions_are_not_disguised_as_success(self):
        j=self.job
        j.skips=1
        j.skip_reason="send"
        j.last_target="临时讨论组"
        j.dialog.plan.steps=["打开列表","给临时讨论组发送内部留言"]
        j.dialog.plan.done=1
        result=NS(status="done",summary="留言已发出",error=None)
        status,text=outcomes.incomplete(j,result)
        self.assertEqual(status,"partial")
        self.assertIn("未能核实发送",text)
        self.assertIn("1/2",text)
        for private in ("临时讨论组","留言","已发出","本次未执行"):
            self.assertNotIn(private,text)
        j.dialog.plan.steps=[]
        self.assertNotIn("临时讨论组",j.partial()[1])

    async def test_refusal_preserves_cause_without_forwarding_arbitrary_command(self):
        j=self.job
        j.skip_reason=""
        j.action_label="发送"
        cmd=NS(verb="click",args={"text":"只给收件人看的文字"})
        brain=NS(job=j,executor=Mock(),gate=Mock(),_planned_held=set(),replan=False,
                 feedback=[],interrupt=Mock(),_stopping=lambda:False,denied_reason="")
        brain.redirect=lambda **kw: worker.PanelBrain.redirect(brain,**kw)
        worker.PanelBrain._stop_on_refused(brain,cmd,"click denied")
        self.assertEqual(j.skips,1)
        self.assertIn("发送目标",j.partial()[1])
        self.assertNotIn("只给收件人",j.partial()[1])
        brain.replan=False
        worker.PanelBrain._stop_on_refused(brain,NS(verb="press"),"press denied")
        self.assertEqual(j.reason[0],"partial")
        self.assertIn("发送目标",j.reason[1])
        self.assertNotIn("已完成",j.reason[1])

    async def test_window_change_when_consulting_overrides_old_failure(self):
        j=self.job
        j.blocker="target"
        brain=NS(job=j,lookup_pending=(100,"不应回显的姓名"),_stopping=lambda:False)
        with patch.object(worker.win32gui,"GetForegroundWindow",return_value=500):
            with self.assertRaises(asyncio.CancelledError):
                await worker.PanelBrain.consult(brain)
        self.assertEqual(j.reason[0],"partial")
        self.assertIn("窗口",j.reason[1])
        self.assertNotIn("姓名",j.reason[1])

    async def test_early_stops_explain_what_was_observed(self):
        j=self.job
        j.locator=NS(last_point=None,last_window=100)
        for reason,text in (("没有找到目标","控件"),("操作回到了相同的页面","来回"),
                            ("页面没有变化","没有变化"),("控件还不能点击","不可用"),
                            ("局部复核超时","超时")):
            self.assertIn(text,outcomes.REASONS[outcomes.locate(reason)])
        brain=NS(job=j,replan=False,feedback=[],interrupt=Mock())
        for _ in range(3):
            worker.PanelBrain.problem(brain,"私人标题","没有找到目标")
        self.assertEqual(j.reason[0],"partial")
        self.assertIn("控件",j.reason[1])
        self.assertNotIn("私人标题",j.reason[1])

    async def test_engine_diagnostics_and_dubious_claims_stay_private(self):
        j=self.job
        for status,detail,stuck,expected in (
            ("stuck","every line was refused","","范围"),
            ("stuck","skipped a third attempt","","重复"),
            ("stuck","","the same text was typed","重复输入"),
            ("timeout","","","超时"),
            ("max_turns","","","步数"),
            ("unverified","model said done but its last action changed nothing","","没有变化"),
            ("unverified","step_done returned no verdict","","无法证实"),
        ):
            result=NS(status=status,summary="已经成功",error=detail+" 私密内容",stuck_reason=stuck)
            label,text=outcomes.incomplete(j,result)
            self.assertIn(expected,text)
            self.assertNotIn("已经成功",text)
            self.assertNotIn("私密内容",text)
            self.assertEqual(label,"unverified" if status=="unverified" else "partial")
        for status in ("asked","stopped","done"):
            self.assertIsNone(outcomes.incomplete(j,NS(status=status,error=None)))

    async def test_model_failures_are_localized_without_echoing_error(self):
        for error,explanation in (
            ("HTTP 401","密钥"),("402 Payment Required","余额"),("HTTP 429","限流"),
            ("HTTP 503","暂时不可用"),("ReadTimeout","请求超时"),
            ("planner returned no text","可识别"),("no frames captured","屏幕"),
            ("connection reset","连接中断"),("unrecognized reply","模型请求失败"),
        ):
            text=outcomes.failure(error+" https://private.example/user?token=ABCD",model=True)
            self.assertIn(explanation,text)
            self.assertNotIn("private",text)
            self.assertNotIn("ABCD",text)

    async def test_unexpected_exception_preserves_progress_and_never_echoes_content(self):
        j=self.job
        j.dialog.plan.steps=["打开列表","给小明回复消息"]
        j.dialog.plan.done=1
        async def fail():
            raise RuntimeError("opaque failure for 小明, private draft")
        j.task=asyncio.create_task(fail())
        await j.finish()
        receipt=self.emit.call_args.kwargs
        self.assertEqual(receipt["status"],"error")
        self.assertIn("1/2",receipt["text"])
        self.assertIn("本机",receipt["text"])
        self.assertNotIn("private",receipt["text"])
        self.assertNotIn("小明",receipt["text"])

    async def test_user_stop_wins_over_an_error(self):
        j=self.job
        j.abort("stopped","已停止。")
        j.task=asyncio.create_task(asyncio.sleep(0,result=("error","HTTP 429")))
        await j.finish()
        self.assertEqual(self.emit.call_args.kwargs["status"],"stopped")
        self.assertEqual(self.emit.call_args.kwargs["text"],"已停止。")

    async def test_provider_failure_reaches_the_panel_after_an_earlier_skip(self):
        j=self.job
        j.live=False
        j.demo=True
        async def fail(brain,prompt):
            j.skips=1
            j.skip_reason="send"
            return NS(status="error",error="ReadTimeout secret-path",failed_model="fixture")
        with patch.object(worker.PanelBrain,"run",fail), patch.object(worker,"Capturer"):
            j.task=asyncio.create_task(j.work())
            await j.finish()
        event=self.emit.call_args.kwargs
        self.assertEqual(event["status"],"error")
        self.assertIn("模型请求超时",event["text"])
        self.assertIn("发送目标",event["text"])
        self.assertNotIn("secret-path",event["text"])

    async def test_unverified_model_summary_never_appears_as_a_success(self):
        j=self.job
        j.live=False
        j.demo=True
        result=NS(status="unverified",error="step_done returned no verdict",summary="私密内容已发送。")
        with patch.object(worker.PanelBrain,"run",return_value=result), patch.object(worker,"Capturer"):
            j.task=asyncio.create_task(j.work())
            await j.finish()
        event=self.emit.call_args.kwargs
        self.assertEqual(event["status"],"unverified")
        self.assertIn("无法证实",event["text"])
        self.assertNotIn("私密内容",event["text"])
