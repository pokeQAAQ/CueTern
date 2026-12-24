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

    async def prompt(self):
        pending = asyncio.create_task(self.job.confirm(object(), SimpleNamespace(reason="offline")))
        await asyncio.sleep(0)
        self.assertEqual(self.send.call_args.args, ("confirm", 7))
        self.assertTrue(self.job.token)
        self.assertEqual(self.send.call_args.kwargs["token"], self.job.token)
        self.assertEqual(self.send.call_args.kwargs["target"], TARGET)
        return pending

    def assert_dismissed(self):
        self.send.assert_called_with("dismiss", 7)
        self.assertEqual(self.job.token, "")
        self.assertIsNone(self.job.answer)
        self.dispatch.assert_not_called()

    async def test_same_target_approval(self):
        pending = await self.prompt()
        self.job.answer.set_result(True)
        self.assertTrue(await pending)
        self.assert_dismissed()

    async def test_changed_target_rejects_approval(self):
        pending = await self.prompt()
        self.gui.GetForegroundWindow.return_value = TARGET + 1
        self.job.answer.set_result(True)
        self.assertFalse(await pending)
        self.assert_dismissed()

    async def test_user_decline(self):
        pending = await self.prompt()
        self.job.answer.set_result(False)
        self.assertFalse(await pending)
        self.assert_dismissed()

    async def test_voice_is_one_turn_and_one_exact_action(self):
        self.job.action_label="发送"
        pending=await self.prompt()
        self.assertEqual(self.job.phrase,"确认发送")
        self.assertNotIn(self.job.phrase,self.job.cue)
        phone=SimpleNamespace(id=7,turn=4,muted=asyncio.Event(),closed=asyncio.Event(),speaking=False)
        msg=dict(id=7,spoken=True,call=7,turn=4,yes=True,token=self.job.token,text="确认发送")
        self.job.spoken_reply=(7,4,self.job.token)
        self.job.respond(dict(msg,token="old"),phone)
        self.assertFalse(self.job.answer.done())
        self.job.respond(msg,phone)
        self.assertTrue(await pending)
        self.job.respond(msg,phone)
        self.assert_dismissed()

    async def test_late_speech_does_not_resume(self):
        self.job.action_label="删除记录"
        pending=await self.prompt()
        phone=SimpleNamespace(id=7,turn=5,muted=asyncio.Event(),closed=asyncio.Event(),speaking=False)
        self.job.spoken_reply=(7,4,self.job.token)
        msg=dict(id=7,spoken=True,call=7,turn=4,yes=True,token=self.job.token,text="确认删除")
        self.job.respond(msg,phone)
        self.assertFalse(await pending)
        self.assert_dismissed()

    async def test_direction_is_not_consent(self):
        for x in ("确认","同意","你自己处理","确认发送吗","我不确认发送","确认付款","不要发送","确认发送？",
                  "他说确认发送","点击确认发送","我选第一个","别发","发送消息","请帮我确认发送"):
            self.assertNotEqual(worker.decisions.reply(x,"确认发送"),"accept",x)
        self.assertEqual(worker.decisions.reply("确认发送。","确认发送"),"accept")
        self.assertEqual(worker.decisions.reply("取消","确认发送"),"refuse")
        self.assertEqual(worker.decisions.reply("改成只读","确认发送"),"other")
        self.assertEqual(worker.interpret("确认发送")["action"],"ask")
        self.assertEqual(worker.interpret("确认付款")["action"],"ask")
        self.assertEqual(worker.interpret("输入确认付款")["action"],"submit")

    async def test_stop_takes_precedence_over_approval(self):
        pending = await self.prompt()
        self.job.kill.trigger("test")
        self.job.answer.set_result(True)
        self.assertFalse(await pending)
        self.assert_dismissed()

    async def test_cancel_pending_prompt(self):
        self.job.task = await self.prompt()
        self.job.abort("stopped", "test")
        with self.assertRaises(asyncio.CancelledError):
            await self.job.task
        self.assert_dismissed()

    async def test_no_prompt_if_panel_or_no_foreground(self):
        for hwnd in (PANEL, 0):
            self.gui.GetForegroundWindow.return_value = hwnd
            self.assertFalse(await self.job.confirm(object(), SimpleNamespace(reason="offline")))
        self.send.assert_not_called()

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
