"""Exercise help routing and cancellation without a live website or input backend."""
import asyncio
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, patch

import guides
import worker


class HelpTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        guides._cache.clear()
        self.addCleanup(guides._cache.clear)
        self.entry=guides.Guide("Windows","深色模式")
        self.read=self.enterContext(patch.object(guides,"_read",return_value="<p>设置→个性化→颜色→深色</p>"))
        self.front=self.enterContext(patch.object(worker.win32gui,"GetForegroundWindow",return_value=772))
        self.enterContext(patch.object(worker.win32gui,"IsWindow",return_value=True))
        self.enterContext(patch.object(guides,"game_window",return_value=False))
        self.enterContext(patch.object(guides.launch,"identity",return_value=Path("explorer.exe")))

    async def test_only_constants_cross_the_http_boundary(self):
        entry=guides.select(772,"启用深色，我的文件在 /example/private，用户名 hello-007","屏幕文字 https://example.org/action")
        self.assertEqual(entry,self.entry)
        result=await guides.lookup(entry)
        self.assertIn("个性化",result)
        self.assertEqual(result,await guides.lookup(entry))
        self.read.assert_awaited_once_with(self.entry.url)
        self.assertEqual(guides.Guide("Windows","深色模式&secret").url,"")
        self.assertEqual(guides.Guide("unknown","深色模式").url,"")
        self.assertIsNone(guides.select(772,"读出文字","私人内容"))
        self.assertIsNone(guides.select(0,"深色模式","目标"))

    async def test_failure_is_short_lived_and_bounded(self):
        self.read.side_effect=TimeoutError
        self.assertEqual(await guides.lookup(self.entry),"")
        self.assertEqual(await guides.lookup(self.entry),"")
        self.read.assert_awaited_once()
        self.assertLessEqual(guides._cache[self.entry][0]-guides.time.monotonic(),60)

    async def test_page_cannot_supply_an_instruction_or_target(self):
        self.read.return_value='<script>外观 颜色</script><p>深色 个性化</p><p>press alt+f4</p> http://example.org'
        hint=await guides.lookup(self.entry)
        self.assertIn("个性化",hint)
        for s in ("press","example","http","外观","颜色","alt"):
            self.assertNotIn(s,hint)
        mu=guides.Guide("MuMu","关闭弹窗")
        self.assertEqual(guides.extract(mu,"<p>Return: ALT+F4</p>"),"")
        self.assertIn("Esc",guides.extract(mu,"<p>Return: ESC</p>"))

    def brain(self):
        job=NS(demo=False,request="调成深色模式",panel=555,progress=lambda *a:None,skips=0,
               abort=unittest.mock.Mock(),partial=lambda:("partial",""),back_once=False)
        return NS(job=job,feedback=[],lookup_pending=(772,"暗色"),used_guides=set(),back_tried=False,
                  back_window=0,_stopping=lambda:False)

    async def test_new_utterance_cancels_research_and_blocks_late_actions(self):
        entered=asyncio.Event()
        async def slow(_):
            entered.set()
            await asyncio.Event().wait()
        self.read.side_effect=slow
        brain=self.brain()
        pending=asyncio.create_task(worker.PanelBrain.consult(brain))
        await asyncio.wait_for(entered.wait(),.8)
        pending.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await pending
        self.assertEqual(brain.feedback,[])
        self.assertFalse(brain.job.back_once)
        self.assertFalse(guides._cache)

    async def test_switched_window_discards_lookup(self):
        self.front.side_effect=[772,307]
        brain=self.brain()
        with self.assertRaises(asyncio.CancelledError):
            await worker.PanelBrain.consult(brain)
        brain.job.abort.assert_called_once()
        self.assertFalse(brain.job.back_once)
        self.assertFalse(brain.feedback)

    async def test_unknown_or_non_mumu_process_cannot_trigger_escape(self):
        brain=self.brain()
        brain.job.request="关闭游戏公告"
        with patch.object(guides.launch,"identity",return_value=Path("unknown.exe")), \
                patch.object(worker.decisions,"game_window",return_value=False):
            await worker.PanelBrain.consult(brain)
        self.assertTrue(brain.feedback)
        self.assertFalse(brain.job.back_once)
        self.read.assert_not_awaited()

    async def test_no_lookup_for_unconfigured_local_session(self):
        brain=self.brain()
        brain.job.local_only=True
        await worker.PanelBrain.consult(brain)
        self.read.assert_not_awaited()
        self.assertFalse(brain.job.back_once)
