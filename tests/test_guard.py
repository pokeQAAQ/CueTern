"""Offline action checks staged by scripts/test.ps1."""
import asyncio
from contextlib import redirect_stdout
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from freefall.act.events import OSEvent
from freefall.act.windows import KEYEVENTF_KEYUP, MOUSEEVENTF_LEFTUP

# The CLI worker reserves stdout for JSON messages on import.
with redirect_stdout(sys.stdout):
    import worker


PANEL, TARGET = 10, 20


class GuardTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.gui = self.enterContext(patch.object(worker, "win32gui"))
        self.gui.GetForegroundWindow.return_value = TARGET
        self.gui.IsWindow.return_value = True
        self.gui.GetWindowRect.return_value = (100, 100, 350, 500)
        self.gui.GetCursorPos.return_value = (150, 150)
        self.send = self.enterContext(patch.object(worker, "send"))
        # Both layers are mocked. Never construct a native backend or call SendInput.
        self.enterContext(patch.object(worker.WindowsBackend, "__init__", return_value=None))
        self.dispatch = self.enterContext(patch.object(worker.WindowsBackend, "_dispatch"))
        self.job = worker.Job({"id": 7}, worker.Conversation(), SimpleNamespace(panel=PANEL, fixture=True))
        self.backend = worker.GuardedInput(self.job)
        self.backend._user32 = Mock()
        self.backend._user32.MapVirtualKeyW.return_value = 0
        self.backend._user32.GetSystemMetrics.side_effect = {76: 0, 77: 0, 78: 1600, 79: 900}.__getitem__

    def assert_blocked(self, event):
        with self.assertRaises(RuntimeError):
            self.backend.post(event)
        self.dispatch.assert_not_called()
        self.assertTrue(self.job.kill.stopped)
        self.assertEqual(self.job.reason[0], "paused")

    async def test_panel_hit_is_blocked_even_without_focus(self):
        self.assert_blocked(OSEvent("mouse_down", 100, 100))

    async def test_scroll_at_cursor_in_panel_is_blocked(self):
        self.assert_blocked(OSEvent("scroll", dy=1))

    async def test_keyboard_blocked_when_panel_has_focus(self):
        self.gui.GetForegroundWindow.return_value = PANEL
        self.assert_blocked(OSEvent("key_down", key="a"))

    async def test_disappearing_panel_stops_input(self):
        self.gui.IsWindow.return_value = False
        self.assert_blocked(OSEvent("key_down", key="a"))

    async def test_focus_rechecked_between_characters(self):
        self.gui.GetForegroundWindow.side_effect = [TARGET, PANEL]
        with self.assertRaises(RuntimeError):
            self.backend.post(OSEvent("unicode", text="甲乙"))
        self.dispatch.assert_called_once()
        self.assertEqual(self.dispatch.call_args.args[0][0].ki.wScan, ord("甲"))
        self.assertTrue(self.job.kill.stopped)

    async def test_focus_change_to_unrelated_app(self):
        self.gui.GetForegroundWindow.side_effect = [TARGET, TARGET+1]
        with self.assertRaises(RuntimeError):
            self.backend.post(OSEvent("unicode",text="甲乙"))
        self.assertEqual(self.dispatch.call_count,1)
        self.assertTrue(self.job.kill.stopped)

    async def test_audio_thread_interrupt_mid_character_batch(self):
        self.dispatch.side_effect = lambda inputs: self.job.kill.trigger("voice interrupt")
        with self.assertRaises(RuntimeError):
            self.backend.post(OSEvent("unicode",text="第一句之后马上停"))
        self.dispatch.assert_called_once()
        self.assertEqual(self.dispatch.call_args.args[0][0].ki.wScan, ord("第"))
        with self.assertRaises(RuntimeError):
            self.backend.post(OSEvent("mouse_down", 360, 100))
        self.dispatch.assert_called_once()

    async def test_release_still_allowed_after_stop_and_focus_change(self):
        self.backend.post(OSEvent("key_down", key="a"))
        self.backend.post(OSEvent("mouse_down", 350, 100))
        self.assertEqual(self.dispatch.call_count, 2)
        self.dispatch.reset_mock()
        self.job.abort("stopped", "test")
        self.gui.GetForegroundWindow.return_value = PANEL
        self.backend.post(OSEvent("key_up", key="a"))
        self.backend.post(OSEvent("mouse_up"))
        key, button = self.dispatch.call_args_list
        self.assertTrue(key.args[0][0].ki.dwFlags & KEYEVENTF_KEYUP)
        self.assertTrue(button.args[0][0].mi.dwFlags & MOUSEEVENTF_LEFTUP)
        with self.assertRaises(RuntimeError):
            self.backend.post(OSEvent("key_down", key="a"))
        self.assertEqual(self.dispatch.call_count, 2)

    def gate(self,text="关闭游戏公告",caption="关闭"):
        self.enterContext(patch.object(worker.decisions,"win32gui",self.gui))
        self.enterContext(patch.object(worker.decisions,"root_at",return_value=TARGET))
        self.gui.GetWindowRect.return_value=(0,0,1200,800)
        self.job.live=True
        self.job.demo=False
        self.job.request=self.job.dialog.work.utterance=text
        self.job.dialog.work.mode="new"
        self.hit=SimpleNamespace(x=235,y=135,label=caption,method="控件",
              element={"name":caption,"enabled":True,"role":"Button","aid":"test"})
        self.job.locator=SimpleNamespace(last_window=TARGET,checked=(0,None,self.hit),
                                      bound=TARGET,verify=lambda:True)
        self.click=SimpleNamespace(verb="click",args={"x":235,"y":135,"button":"left"})
        return worker.decisions.AutomaticGate(self.job,live=True)

    async def resolve(self,gate,cmd=None,reason="risk 1.00 >= 0.6",force=False):
        v=worker.Verdict("confirm",reason,backend="local",force=force)
        checked=await asyncio.wait_for(gate.finalize(cmd or self.click,v),.25)
        self.assertFalse(checked.confirmed)
        self.assertIsNone(gate.confirm)
        self.send.assert_not_called()
        return checked.action

    async def test_dismiss_does_not_open_any_challenge(self):
        for label in ["关闭","关闭公告","关闭按钮","×","X","知道了","稍后再说","Close","Dismiss"]:
            with self.subTest(label=label):
                self.assertEqual(await self.resolve(self.gate(caption=label)),"allow")

    async def test_caption_bar_never_substitutes_for_announcement(self):
        gate=self.gate()
        self.hit.x,self.hit.y=1180,15
        self.assertEqual(await self.resolve(gate),"deny")
        cmd=SimpleNamespace(verb="press",args={"keys":["alt","f4"]})
        self.assertEqual(await self.resolve(gate,cmd),"deny")
        self.job.dialog.work.utterance="关闭当前窗口"
        self.assertEqual(await self.resolve(gate,cmd),"allow")
        self.assertEqual(await self.resolve(gate),"allow")
        self.job.dialog.work.utterance="关闭当前标签页"
        self.assertEqual(await self.resolve(gate,cmd),"deny")
        cmd.args["keys"]=["ctrl","w"]
        self.assertEqual(await self.resolve(gate,cmd),"allow")

    async def test_real_objective_is_not_an_acknowledgement(self):
        for text in ("确认","同意","你自己处理","确认发送吗","我不确认发送","确认付款","不要发送","确认发送？",
                     "他说确认发送","我选第一个","别发","请帮我确认发送","点击发送之前先看看"):
            self.assertFalse(worker.decisions.named_action(text,"发送"),text)
        for text in ("点击发送","请点「发送」","发送"):
            self.assertTrue(worker.decisions.named_action(text,"发送"),text)
        self.assertEqual(worker.interpret("确认发送")["action"],"ignore")
        self.assertEqual(worker.interpret("确认这一步")["action"],"ignore")
        self.assertEqual(worker.interpret("输入确认付款")["action"],"submit")

    async def test_exact_action_runs_once_and_send_again_is_not_replayed(self):
        gate=self.gate("点击发送","发送")
        self.assertEqual(await self.resolve(gate),"allow")
        self.assertEqual(await self.resolve(gate,reason="sends again: repeated",force=True),"deny")
        self.job.dialog.restored=True
        self.assertEqual(await self.resolve(gate),"deny")

    async def test_deny_and_sensitive_targets_do_not_emit_prompt(self):
        gate=self.gate()
        denied=await gate.finalize(self.click,worker.Verdict("deny","blocked"))
        self.assertEqual(denied.action,"deny")
        for reason in ["always asks: credentials","secure field","signature","sends again: repeat"]:
            self.assertEqual(await self.resolve(gate,reason=reason,force=True),"deny")
        self.hit.element["secure"]=True
        self.assertEqual(await self.resolve(gate),"deny")

    async def test_shortcut_cannot_bypass_skipped_action(self):
        gate=self.gate("阅读不要付款","立即付款")
        self.assertEqual(await self.resolve(gate,force=True),"deny")
        self.job.skips=1
        for keys in (["return"],["space"],["ctrl","return"]):
            cmd=SimpleNamespace(verb="press",args={"keys":keys})
            self.assertEqual((await gate.finalize(cmd,worker.Verdict("allow"))).action,"deny")
        self.send.assert_not_called()

    async def test_login_status_is_not_a_login_action(self):
        gate=self.gate("查看登录状态","登录状态")
        self.hit.role="Button"
        reason='always asks: credentials: button "登录状态"'
        self.assertEqual(await self.resolve(gate,reason=reason,force=True),"allow")
        self.assertEqual(await self.resolve(gate,reason="secure field",force=True),"deny")
        self.hit.element["name"]="立即登录"
        self.assertEqual(await self.resolve(gate,reason=reason,force=True),"deny")
        self.hit.element["name"]="登录状态"
        self.hit.method="局部复核"
        self.assertEqual(await self.resolve(gate,reason=reason,force=True),"deny")
        self.hit.method="本机文字"
        self.job.request="不要查看登录状态"
        self.assertEqual(await self.resolve(gate,reason=reason,force=True),"deny")

    async def test_cancel_or_switch_prevents_injection(self):
        gate=self.gate()
        for hwnd in (PANEL,0,TARGET+1):
            self.gui.GetForegroundWindow.return_value=hwnd
            self.assertEqual(await self.resolve(gate),"deny")
        self.gui.GetForegroundWindow.return_value=TARGET
        self.job.locator.verify=lambda:False
        self.assertEqual(await self.resolve(gate),"deny")
        self.job.locator.verify=lambda:True
        self.job.kill.trigger("stop")
        self.assertEqual(await self.resolve(gate),"deny")

    def test_permission_rephrasing_never_becomes_a_real_choice(self):
        for prompt in ("要关闭吗？输入「确认关闭」或「取消」。","这一步可能改变当前内容。输入「确认这一步」或「取消」。",
                       "请确认是否继续？｜继续｜取消","是否允许我操作？","要不要我点一下？","请你确认删除",
                       "Do you want me to continue?", "请手动点击按钮。","继续还是取消？","可以继续吗？",
                       "请给出决定｜拒绝｜仅允许这一次","继续执行吗？","关闭吗？",
                       "还不确定，继续还是取消？｜继续｜取消","无法确定，选哪个？｜确定｜取消"):
            self.assertTrue(worker.decisions.asks_permission(prompt),prompt)
        for prompt in ("选择哪个文件？｜春季｜夏季","请确认你想要哪一个？｜左边｜右边",
                       "窗口里有两个关闭按钮，你指的是哪一个？","已确认结果。","已关闭。",
                       "其他结果还不确定。选这个，还是取消？｜选这个｜取消",
                       "无法确定哪一个，选哪项？｜上面｜下面｜取消"):
            self.assertFalse(worker.decisions.asks_permission(prompt),prompt)

    def test_restore_does_not_revive_obsolete_action_challenges(self):
        d=worker.Conversation()
        d.submit(dict(live=True,text="返回游戏主界面"))
        d.complete("asked","要关闭吗？输入「确认关闭」或「取消」。")
        restored=worker.Conversation.from_snapshot(d.snapshot())
        self.assertEqual(restored.status,"partial")
        self.assertFalse(restored.reply)
        self.assertNotIn("确认关闭",str(restored.recent))
        restored.submit(dict(live=True,text="你自己想办法"))
        self.assertNotIn("确认关闭",restored.prompt())

    async def test_once_only_move_before_replanning_occluded_click(self):
        async def blocked(*args):
            raise worker.Uncertain("目标被悬浮窗遮住，请将窗口换到另一侧。")
        agent=SimpleNamespace(job=SimpleNamespace(id=8,live=True,demo=False,locator=SimpleNamespace(refine=blocked)),
            pending_label="按钮",repositioned=False,feedback=[],interrupt=Mock(),_stopping=lambda:False)
        self.assertEqual(await worker.PanelBrain.relocate(agent,object(),object(),None,None),(None,None))
        self.send.assert_called_once_with("uncover",8)
        agent.interrupt.assert_called_once_with("needs_replan")
        _,question=await worker.PanelBrain.relocate(agent,object(),object(),None,None)
        self.assertIn("如何处理",question)
        self.assertEqual(self.send.call_count,1)


if __name__ == "__main__":
    unittest.main()
