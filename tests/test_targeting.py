"""Deterministic screens only. No Windows input, live capture or inference."""
import asyncio
import time
import unittest
from unittest.mock import Mock,patch,AsyncMock
from types import SimpleNamespace as NS
from PIL import Image
import win32gui
from freefall.types import Frame,DisplayGeometry
from freefall.capture.gate import encode_jpeg
from freefall.safety import KillSwitch
from freefall.commands import parse_line
import locator,cooperate,pilot
from test_handsfree import make_job
import worker as w

WIN=100
PANEL=999


def field(x,y,*,role="Edit",name="查找",aid="SearchBox",secure=False,enabled=True):
    return dict(role=role,name=name,aid=aid,secure=secure,enabled=enabled,x=x,y=y,w=492,h=36)


class Targeting(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.object(w,"send"))
        self.front=self.enterContext(patch.object(win32gui,"GetForegroundWindow",return_value=WIN))
        self.enterContext(patch.object(win32gui,"IsWindow",return_value=True))
        self.enterContext(patch.object(win32gui,"IsIconic",return_value=False))
        self.root=self.enterContext(patch.object(locator,"root_at",return_value=WIN))
        self.enterContext(patch.object(pilot,"root_at",side_effect=lambda p:self.root(p)))
        self.enterContext(patch.object(pilot,"browser_at",return_value="Edge"))
        self.img=Image.new("RGB",(1200,700),"white")
        self.frame=Frame(encode_jpeg(self.img),1200,700,1,display=DisplayGeometry(0,0,0,1200,700,1))
        self.first=field(140,110)
        self.second=field(140,456)
        self.elements=[self.first,self.second]

    async def ui(self,r):
        if r["op"]=="find":
            return self.elements
        if r["op"]=="point":
            return [item for item in self.elements if item["x"]<=r["x"]<item["x"]+item["w"] and item["y"]<=r["y"]<item["y"]+item["h"]]
        return []

    def plan(self,text,dlg=None):
        job=make_job(text,dlg)
        job.inside=lambda p:False
        job.brain=NS(space="norm1000",ring=NS(newest=lambda:self.frame),provider=NS(query=AsyncMock(side_effect=AssertionError("no zoom"))))
        job.locator=locator.Locator(NS(latest=self.img),job)
        job.locator.native.ask=AsyncMock(side_effect=self.ui)
        job.pilot=pilot.LocalPilot(job,job.request)
        return job

    async def test_distinguish_real_fields(self):
        self.assertIsNone(locator.native_match([field(1,1,name="文本",aid="Description")],(32,19),"搜索框"))
        self.assertIsNone(locator.native_match([self.first],(150,116),"地址栏"))
        with self.assertRaises(locator.Protected):
            locator.native_match([field(1,1,secure=True)],(32,24),"搜索框")
        self.assertFalse(locator.native_candidates([field(1,1,enabled=False)],"搜索框"))
        self.assertFalse(locator.native_candidates([field(1,1,secure=True)],"搜索框"))
        addr=field(40,50,aid="addressBar",name="地址栏和搜索栏")
        self.assertTrue(locator.field_match(addr,"address"))
        self.assertFalse(locator.field_match(addr,"search"))
        self.assertFalse(locator.field_match(field(40,40,role="Text"),"search"))

    async def test_repaired_search_caption_must_match_at_that_point(self):
        j=self.plan("在应用内查找文件")
        j.repaired_target="查找"
        self.elements=[dict(self.first,w=114)]
        j.locator.native.read=AsyncMock(return_value=[])
        with patch.object(locator,"local_read",return_value=[]):
            near=parse_line("click 200 127",width=1200,height=700)
            _,hit=await j.locator.refine(self.frame,near,"查找")
            self.assertEqual(hit.method,"控件")
            far=parse_line("click 818 540",width=1200,height=700)
            with self.assertRaises(locator.Protected):
                await j.locator.refine(self.frame,far,"查找")
        j.brain.provider.query.assert_not_awaited()

    async def test_blank_edit_cannot_be_selected_by_caption_or_reused_id(self):
        el=dict(field(10,100,name="",aid=""),runtime="2.1",pid=52)
        target="消息输入框"
        self.assertIsNone(locator.native_match([el],(44,127),target))
        self.assertIsNotNone(locator.native_match([el],(44,127),target,bound_editor=el))
        for props in (dict(runtime="2.2"),dict(pid=65),dict(toolbar=True),dict(aid="urlbar"),dict(x=31)):
            self.assertIsNone(locator.native_match([dict(el,**props)],(44,127),target,bound_editor=el))

    async def test_unique_far_away_verified_before_click(self):
        self.elements=[self.second]
        j=self.plan("点击搜索框")
        cmd=parse_line("click 15 45",width=1200,height=700)
        (x,y),hit=await j.locator.refine(self.frame,cmd,"搜索框")
        self.assertEqual(hit.method,"窗口控件")
        self.assertTrue(140<x<600 and 456<y<492)
        self.assertTrue(j.locator.verify())
        self.front.return_value=12345
        self.assertFalse(j.locator.verify())
        self.assertEqual(j.dialog.meter.used,0)

    async def test_occlusion_stops_target(self):
        self.elements=[self.first]
        j=self.plan("点击搜索框")
        self.root.return_value=215
        with self.assertRaises(locator.Changed):
            await j.locator.look_up(WIN,"搜索框")

    async def test_two_positions_answered_by_voice(self):
        j=self.plan("点击搜索框")
        with self.assertRaises(asyncio.CancelledError):
            await j.pilot.batch(self.frame)
        self.assertEqual(j.reason[0],"asked")
        self.assertIn("上面｜下面",j.reason[1])
        j.dialog.complete(*j.reason)
        j=self.plan("下面那个",j.dialog)
        self.assertEqual(j.request,"点击搜索框")
        reply=await j.pilot.batch(self.frame)
        self.assertTrue("click" in reply)
        self.assertGreater(j.pilot.hit.y,450)
        self.assertEqual(j.dialog.meter.calls,0)

    async def test_no_stale_follow_up(self):
        j=self.plan("点击搜索框")
        with self.assertRaises(asyncio.CancelledError):
            await j.pilot.batch(self.frame)
        j.dialog.complete(*j.reason)
        self.elements=[field(140,520)]
        j=self.plan("第二个",j.dialog)
        with self.assertRaises(asyncio.CancelledError):
            await j.pilot.batch(self.frame)
        self.assertEqual(j.reason[0],"paused")

    async def test_position_routing_and_guarded_execution(self):
        j=self.plan("请点击上面的搜索框")
        reply=await j.pilot.batch(self.frame)
        self.assertTrue(reply.startswith('note "目标｜搜索框"'))
        hit=j.pilot.hit
        self.assertEqual(hit.y,128)
        j.locator.checked=((0,0,1,1),None,hit)
        self.assertTrue(j.pilot.allow_post(NS(verb="click")))
        self.front.return_value=12
        self.assertFalse(j.pilot.allow_post(NS(verb="click")))
        self.front.return_value=WIN
        j.pilot.accepted=True
        self.assertIn("done",await j.pilot.batch(self.frame))

    async def test_search_requires_known_window_field_and_value(self):
        j=self.plan("搜索DeepSeek V4 Flash")
        self.assertEqual(await j.pilot.batch(self.frame),"press ctrl+k\n")
        j.pilot.accepted=True
        j.locator.native.ask=AsyncMock(return_value=[dict(field(0,0,name="地址栏和搜索栏",aid="urlbar"),toolbar=True)])
        self.assertIn('type "DeepSeek V4 Flash"',await j.pilot.batch(self.frame))
        j.pilot.accepted=True
        with self.assertRaises(asyncio.CancelledError):
            await j.pilot.batch(self.frame)
        self.assertIn("未提交",j.reason[1])
        j=self.plan("搜索明天的天气")
        await j.pilot.batch(self.frame)
        j.pilot.accepted=True
        self.front.return_value=87
        with self.assertRaises(asyncio.CancelledError):
            await j.pilot.batch(self.frame)
        self.assertEqual(j.reason[0],"paused")

    async def test_model_retry_after_miss_is_bounded(self):
        j=self.plan("查看目标")
        j.locator.last_point=(502,602)
        j.locator.last_window=WIN
        brain=NS(job=j,feedback=[],interrupt=Mock(),replan=False)
        self.assertIsNone(w.PanelBrain.problem(brain,"游戏入口","局部画面里无法唯一确认指定目标。"))
        brain.interrupt.assert_called_once_with("needs_replan")
        self.assertIn("不要重复",brain.feedback[0])
        self.assertFalse(j.assist)
        result=w.PanelBrain.problem(brain,"游戏入口","仍然无法确认")
        self.assertIsNone(result)
        self.assertFalse(j.assist)
        self.assertEqual(brain.lookup_pending,(WIN,"游戏入口"))
        self.assertIsNone(w.PanelBrain.problem(brain,"游戏入口","没有其他入口"))
        self.assertEqual(j.reason[0],"partial")
        self.assertEqual(j.dialog.work.recovery.point,(502,602))

    async def test_password_and_payment_never_get_automatic_handback(self):
        j=self.plan("查看目标")
        brain=NS(job=j,feedback=[],interrupt=Mock(),redirect=Mock())
        w.PanelBrain.problem(brain,"付款","找不到")
        self.assertFalse(j.assist)
        brain.redirect.assert_called_once_with(skip=True)
        self.assertIsNone(j.reason)
        brain.interrupt.assert_not_called()


class Handback(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch.object(win32gui,"IsWindow",return_value=True))
        self.front=self.enterContext(patch.object(win32gui,"GetForegroundWindow",return_value=WIN))
        self.root=self.enterContext(patch.object(cooperate,"root_at",return_value=WIN))
        self.enterContext(patch.object(cooperate,"released",return_value=True))
        self.enterContext(patch.object(cooperate,"UserInputMonitor"))
        self.emit=Mock()
        self.job=make_job("点项目再核对编号")
        self.job.inside=lambda p:p[0]<400
        self.job.assist=True
        self.job.kill.trigger("asked")
        self.job.dialog.complete("asked","需要协作")
        r=self.job.dialog.work.recovery
        r.foreground=WIN
        r.point=(500,300)
        r.allow_handoff=True
        self.before=bytes([10]*1560)
        self.after=bytes([150]*1560)
        self.samples=self.enterContext(patch.object(cooperate,"glimpse",return_value=self.after))
        self.h=cooperate.Handoff(self.job,self.emit)
        self.h.before=self.before
        self.h.listen=NS(idle_for=lambda:1)
        self.enterContext(patch.object(cooperate.asyncio,"sleep",new=AsyncMock()))

    async def test_blocked_step_not_global_click(self):
        h=self.h
        for click,front in [((390,300),WIN),((500,300),PANEL),((900,306),WIN),(None,0)]:
            h.receive(click,front)
            self.assertIsNone(h.candidate)
        self.emit.assert_not_called()
        self.samples.assert_not_called()

    async def test_stable_change_and_one_shot_nonce(self):
        h=self.h
        h.receive((530,290),WIN)
        self.assertTrue(await h.confirm())
        token=self.emit.call_args.kwargs["nonce"]
        self.assertFalse(h.grant("bad"))
        self.assertTrue(h.grant(token))
        self.assertFalse(h.grant(token))

    async def test_no_change_no_handback(self):
        self.samples.return_value=self.before
        self.h.receive((494,307),WIN)
        self.assertFalse(await self.h.confirm())
        self.emit.assert_not_called()

    async def test_cancelled_or_changed_foreground(self):
        self.h.receive((501,312),WIN)
        self.front.return_value=957
        self.assertFalse(await self.h.confirm())
        self.front.return_value=WIN
        self.h.cancel()
        self.assertFalse(self.h.can_resume())
        self.emit.assert_not_called()

    async def test_approval_and_pause_never_arm(self):
        for state in ("running","paused","done","stopped","limit"):
            self.job.dialog.status=state
            self.assertFalse(await self.h.start())
        self.job.dialog.status="asked"
        self.job.dialog.work.recovery.allow_handoff=False
        self.assertFalse(await self.h.start())
        self.samples.assert_not_called()
        self.emit.assert_not_called()

    async def test_key_or_click_during_settle_invalidates_event(self):
        def arrive(*args):
            self.h.receive(None,0)
            return self.after
        self.samples.side_effect=arrive
        self.h.receive((488,306),WIN)
        self.assertFalse(await self.h.confirm())
        self.emit.assert_not_called()
