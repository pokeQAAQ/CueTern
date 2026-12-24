"""Isolated job tests. Never deliver a window message to the real desktop."""
import unittest
from unittest.mock import patch,AsyncMock
import app_windows as apps
import test_pipeline as harness
from test_targeting import WIN


class WindowRequest(unittest.IsolatedAsyncioTestCase):
    run_job=harness.Pipeline.run_job
    ui=harness.Pipeline.ui

    async def asyncSetUp(self):
        await harness.Pipeline.asyncSetUp(self)
        self.closed=False
        self.tray=False
        self.prompt=False
        self.frames=self.enterContext(patch.object(apps,"windows",return_value=[WIN]))
        self.match=self.enterContext(patch.object(apps,"matches",return_value=True))
        self.proc=self.enterContext(patch.object(apps.win32process,"GetWindowThreadProcessId",return_value=(16,35)))
        self.enterContext(patch.object(apps,"_catalog",return_value={}))
        self.enterContext(patch.object(apps.win32gui,"IsWindow",side_effect=lambda h:h!=WIN or not self.closed))
        self.enterContext(patch.object(apps.win32gui,"IsWindowVisible",side_effect=lambda h:not self.tray))
        self.enterContext(patch.object(apps.win32gui,"IsWindowEnabled",side_effect=lambda h:not self.prompt))
        self.post=self.enterContext(patch.object(apps.win32gui,"PostMessage",side_effect=lambda *args:setattr(self,"closed",True)))
        self.launch=self.enterContext(patch.object(apps.subprocess,"Popen",side_effect=AssertionError("no launch")))

    def test_scope_is_literal(self):
        for s in ("请把云舟台关掉","关闭云舟台","帮我关闭云舟台窗口。","关掉 云舟台 吧"):
            self.assertEqual(apps.close_name(s),"云舟台",s)
        for s in ("输入关闭云舟台","关闭弹窗","关闭蓝牙","关掉当前窗口","关闭应用","关闭浏览器",
                  "请不要关闭云舟台","先关闭云舟台然后打开其他应用","关闭云舟台吗？","关闭 PowerShell",
                  "关闭 cmd.exe","关闭云舟台 --all","关闭「云舟台」","关闭 MuMu 模拟器","退出登录"):
            self.assertFalse(apps.close_name(s),s)

    async def test_lookup_and_close_one_verified_app(self):
        j=await self.run_job("关闭 Q Q。")
        self.assertEqual(j.dialog.status,"done",self.records[-4:])
        self.assertEqual(j.dialog.work.effect,"observed")
        self.assertEqual(j.dialog.diagnostics[-1]["phase"],"close")
        self.post.assert_called_once_with(WIN,0x10,0,0)
        self.assertFalse(self.provider.calls or self.provider.goals or self.dry.posted)

    async def test_ambiguous_initial_is_not_an_app(self):
        j=await self.run_job("关闭 q")
        self.assertEqual(j.dialog.status,"asked")
        self.assertIn("完整应用名",j.dialog.reply)
        self.assertFalse(self.post.called or self.frames.called or self.provider.calls)

    async def test_answer_with_full_name_is_sufficient(self):
        j=await self.run_job("关闭 q")
        j=await self.run_job("Q Q",j.dialog)
        self.assertEqual(j.dialog.status,"done")
        self.assertEqual(j.dialog.requests[-1],"Q Q")
        self.post.assert_called_once_with(WIN,0x10,0,0)

    async def test_clarification_never_survives_a_different_turn(self):
        j=await self.run_job("关闭 q")
        for s in ("打开 Q Q","同意","确定","不要关闭 Q Q","PP","Q","关闭其他窗口"):
            self.assertFalse(apps.complete_close("关闭 q",s))
        j.dialog.work.close_hint=("关闭 q",0)
        j.dialog.submit(dict(id=2,live=True,text="QQ"))
        self.assertEqual(j.dialog.work.utterance,"QQ")
        self.assertFalse(j.dialog.work.close_hint or self.post.called)

    async def test_window_replaced_during_preparation(self):
        self.proc.side_effect=[(16,35),(16,35),(16,44)]
        j=await self.run_job("请帮我关闭云舟台")
        self.assertEqual((j.dialog.status,j.dialog.work.effect),("partial",""))
        self.post.assert_not_called()

    async def test_ambiguous_or_missing_window_never_falls_back_to_current(self):
        for windows,status in (([],"partial"),([WIN,77],"asked")):
            self.frames.return_value=windows
            j=await self.run_job("关闭 QQ")
            self.assertEqual(j.dialog.status,status)
        self.assertFalse(self.post.called or self.dry.posted or self.launch.called or self.provider.calls)

    async def test_tray_does_not_claim_exit(self):
        self.post.side_effect=lambda *args:setattr(self,"tray",True)
        j=await self.run_job("把云舟台关掉")
        self.assertEqual(j.dialog.status,"done")
        self.assertIn("收起",j.dialog.reply)
        self.post.assert_called_once()

    async def test_modal_and_continue_never_post_twice(self):
        self.post.side_effect=lambda *args:setattr(self,"prompt",True)
        j=await self.run_job("关闭云舟台")
        self.assertEqual((j.dialog.status,j.dialog.work.effect),("partial","issued"))
        self.assertIn("保存",j.dialog.reply)
        self.prompt=False
        j=await self.run_job("继续",j.dialog)
        self.assertEqual(j.dialog.status,"partial")
        self.post.assert_called_once()
        self.assertFalse(self.dry.posted or self.provider.calls)

    async def test_plain_open_does_not_call_the_planner(self):
        self.mentioned.return_value="云舟台"
        self.enterContext(patch.object(apps,"ensure",new=AsyncMock(return_value=WIN)))
        j=await self.run_job("打开云舟台")
        self.assertEqual((j.dialog.status,j.dialog.foreground_app[:2]),("done",("云舟台",WIN)))
        self.assertFalse(self.provider.calls or self.provider.goals or self.post.called)
