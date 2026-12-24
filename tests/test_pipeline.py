"""Exercise actual jobs, planner, safety gate, executor and capture on an isolated toy desktop."""
import asyncio
import contextlib
import unittest
from unittest.mock import patch,Mock,AsyncMock
from types import SimpleNamespace as NS
from PIL import Image
from freefall.act.quartz import DryRunBackend
from test_handsfree import make_job
from test_targeting import WIN,field
import worker as w
import locator,pilot


class Synthetic:
    name="synthetic"
    coordinate_space="norm1000"
    def __init__(self):
        self.calls=[]
        self.scripts=[]
    async def stream(self,messages,**kw):
        self.calls.append(messages)
        if not self.scripts:
            raise AssertionError("An unexpected model request was attempted")
        yield self.scripts.pop(0)


class Pipeline(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.dry=DryRunBackend()
        self.provider=Synthetic()
        self.records=[]
        self.enterContext(patch.object(w,"send",side_effect=lambda name,id=0,**d:self.records.append((name,d))))
        self.enterContext(patch.object(w.win32gui,"GetForegroundWindow",return_value=WIN))
        self.enterContext(patch.object(w.win32gui,"GetWindowRect",side_effect=lambda h:
                                         (900,400,1190,450) if h!=WIN else (0,0,1200,700)))
        self.enterContext(patch.object(w.win32gui,"IsWindow",return_value=True))
        self.enterContext(patch.object(w.win32gui,"IsIconic",return_value=False))
        self.enterContext(patch.object(locator,"root_at",return_value=WIN))
        self.enterContext(patch.object(pilot,"root_at",return_value=WIN))
        self.enterContext(patch.object(w.decisions,"root_at",return_value=WIN))
        self.enterContext(patch.object(pilot,"browser_at",return_value="Edge"))
        self.enterContext(patch.object(w.PanelBrain,"acting",return_value=contextlib.nullcontext()))
        self.enterContext(patch.object(w,"get_provider",return_value=self.provider))
        self.enterContext(patch.object(w,"credential",return_value=True))
        self.enterContext(patch.object(w,"UserInputMonitor",return_value=NS(start=lambda:NS(
                idle_for=lambda:10,error=None,stop=lambda:None))))
        self.enterContext(patch.object(w,"GuardedInput",return_value=self.dry))
        self.enterContext(patch.object(w,"make_backend",return_value=NS(name="synthetic",grab=lambda d,m:
                Image.new("RGB",(1200,700),"#EEEAFA" if not self.dry.posted else "#C6D1E2"))))
        self.enterContext(patch.object(w,"cursor_position",return_value=(400,250)))
        self.enterContext(patch.object(w,"display_at",return_value=None))
        self.enterContext(patch.object(w,"pick_display",return_value=w.DisplayGeometry(1,0,0,1200,700,1)))
        self.enterContext(patch.object(w.Handoff,"start",return_value=False))
        self.enterContext(patch.object(locator,"local_read",return_value=[]))
        self.enterContext(patch.object(locator.Native,"ask",side_effect=self.ui))
        self.confirm=self.enterContext(patch.object(w.Job,"confirm",return_value=False))
        self.fields=[field(150,110),field(150,455)]
        self.same=True

    async def ui(self,r):
        if r["op"]=="find":
            return self.fields
        if r["op"]=="point":
            return [e for e in self.fields if e["x"]<=r["x"]<e["x"]+e["w"] and e["y"]<=r["y"]<e["y"]+e["h"]]
        if r["op"]=="focus":
            return [dict(field(76,25,name="地址栏和搜索栏",aid="urlbar"),toolbar=True)]
        if r["op"]=="sameQuery":
            return [self.same]
        return []

    async def run_job(self,text,dialog=None,profile="auto",bridge=None):
        j=make_job(text,dialog)
        j.bridge=bridge
        j.dialog.meter.profile=profile
        j.task=asyncio.create_task(j.work())
        await asyncio.wait_for(j.finish(),8)
        return j

    async def test_native_reads_gpu_without_model_or_screenshot(self):
        with patch.object(w.gpu,"snapshot",return_value=dict(card="Test GPU",temp=51,load=16,free=5,total=8)), \
                patch.object(w,"make_backend",side_effect=AssertionError("screen capture")):
            for text,expected in [("告诉我显卡现在多少度","51 度"),("还有多少险存","5 吉字节"),("看看显卡状态","使用率 16%")]:
                j=await self.run_job(text)
                self.assertEqual(j.dialog.status,"done")
                self.assertTrue(self.records[-1][1]["sayback"])
                self.assertIn(expected,j.sayback)
                self.assertNotIn("Test GPU",j.sayback)
        self.assertEqual(self.dry.posted,[])
        self.assertEqual(self.provider.calls,[])

    async def test_verified_semantic_action_never_also_clicks(self):
        self.fields=[self.fields[0]]
        bridge=NS(dispatch=AsyncMock(return_value=dict(state="acted",method="focus",verified=True)))
        j=await self.run_job("点击搜索框",bridge=bridge)
        self.assertEqual(j.dialog.status,"done",self.records[-6:])
        bridge.dispatch.assert_awaited_once()
        self.assertEqual(self.dry.posted,[])
        self.assertEqual(self.provider.calls,[])

    async def test_game_landing_screen_with_login_in_context(self):
        self.fields=[]
        self.provider.scripts=['note "目标｜请点击游戏界面"\nclick 500 890\n',
                               '500 775','done "已到游戏界面。"\n']
        with patch.object(w.decisions,"game_window",return_value=True):
            j=await self.run_job("进入游戏，停在登录页，不要付款")
        self.confirm.assert_not_awaited()
        self.assertEqual(j.dialog.status,"done",self.records[-6:])
        self.assertEqual(sum(e.kind=="mouse_down" for e in self.dry.posted),1)

    async def test_unverified_canvas_does_not_get_game_exception(self):
        self.fields=[]
        self.provider.scripts=['note "目标｜请点击游戏界面"\nclick 500 890\n','500 775']
        with patch.object(w.decisions,"game_window",return_value=False):
            await self.run_job("进入游戏，停在登录页，不要付款")
        self.confirm.assert_awaited_once()
        self.assertEqual(self.dry.posted,[])

    async def test_navigation_not_blocked_by_earlier_safety_word(self):
        self.fields=[dict(field(150,110,role="Button",name="查看详情",aid="details"),w=200)]
        self.provider.scripts=['note "目标｜查看详情"\nclick 204 184\n','done "已查看。"\n']
        j=await self.run_job("查看详情，不要购买也不要付款")
        self.assertEqual(j.dialog.status,"done",self.records[-7:])
        self.confirm.assert_not_awaited()
        self.assertEqual(sum(e.kind=="mouse_down" for e in self.dry.posted),1)

    async def test_real_payment_still_requires_a_specific_decision(self):
        self.fields=[dict(field(150,110,role="Button",name="立即付款",aid="pay"),w=200)]
        self.provider.scripts=['note "目标｜立即付款"\nclick 204 184\n']
        await self.run_job("查看详情，停在支付前")
        self.confirm.assert_awaited_once()
        self.assertEqual(self.dry.posted,[])

    async def test_ambiguous_semantic_outcome_blocks_pixel_fallback(self):
        self.fields=[self.fields[0]]
        for state in ("unknown","changed","expired","acted"):
            bridge=NS(dispatch=AsyncMock(return_value=dict(state=state,verified=False)))
            j=await self.run_job("点击搜索框",bridge=bridge)
            self.assertEqual(j.dialog.status,"paused",self.records[-6:])
            bridge.dispatch.assert_awaited_once()
        self.assertEqual(self.dry.posted,[])
        self.assertEqual(self.provider.calls,[])

    async def test_pick_by_voice_then_execute_once(self):
        j=await self.run_job("点击搜索框")
        self.assertEqual(j.dialog.status,"asked",self.records[-5:])
        self.assertEqual(self.dry.posted,[])
        k=await self.run_job("下面那个",j.dialog)
        self.assertEqual(k.dialog.status,"done",self.records[-7:])
        hits=[(e.x,e.y) for e in self.dry.posted if e.kind=="mouse_down"]
        self.assertEqual(len(hits),1)
        self.assertLess(abs(hits[0][1]-473),3)
        self.assertEqual(self.provider.calls,[])
        self.assertEqual(k.dialog.meter.used,0)

    async def test_address_bar_change_abandons_search(self):
        self.same=False
        job=await self.run_job("搜索杭州天气")
        self.assertEqual(job.dialog.status,"paused",self.records[-6:])
        self.assertFalse(any(e.key=="return" for e in self.dry.posted))
        self.assertEqual(self.provider.calls,[])

    async def test_synthetic_search(self):
        j=await self.run_job("搜索杭州天气")
        self.assertEqual(j.dialog.status,"done",self.records[-7:])
        self.assertEqual("".join(e.text for e in self.dry.posted if e.kind=="unicode"),"杭州天气")
        self.assertEqual(sum(e.kind=="key_down" and e.key=="return" for e in self.dry.posted),1)
        self.assertEqual(j.dialog.meter.calls,0)

    async def test_local_sequence_without_cloud(self):
        with patch.object(w,"credential",return_value=None):
            job=await self.run_job("新建标签页，然后定位地址栏，最后搜索杭州天气")
        self.assertEqual(job.dialog.status,"done",self.records[-5:])
        self.assertEqual(job.dialog.plan.done,3)
        self.assertEqual(job.dialog.plan.steps,["新建标签页","定位地址栏","搜索杭州天气"])
        self.assertFalse(self.provider.calls)
        self.assertEqual(sum(e.key=="return" and e.kind=="key_down" for e in self.dry.posted),1)
        self.assertEqual("".join(e.text for e in self.dry.posted if e.kind=="unicode"),"杭州天气")

    async def test_sequence_pending_input_never_resubmits(self):
        self.same=False
        first=await self.run_job("新开一个标签页，然后搜索杭州天气")
        self.assertEqual(first.dialog.status,"paused",self.records[-4:])
        self.assertEqual(first.dialog.plan.done,1)
        self.assertTrue(first.dialog.work.sequence.awaiting_field)
        before=len(self.dry.posted)
        follow=await self.run_job("继续",first.dialog)
        self.assertEqual(follow.dialog.status,"paused")
        self.assertEqual(len(self.dry.posted),before)
        self.assertFalse(self.provider.calls)

    async def test_follow_up_revises_search_without_reopening_tab(self):
        with patch.object(w,"credential",return_value=None):
            first=await self.run_job("新建一个标签页，然后搜索杭州天气")
            self.assertEqual(first.dialog.status,"done",self.records[-5:])
            self.dry.posted.clear()
            second=await self.run_job("等一下，改成上海",first.dialog)
            self.assertEqual(second.dialog.status,"done",self.records[-5:])
            self.assertEqual("".join(e.text for e in self.dry.posted if e.kind=="unicode"),"上海天气")
            self.assertEqual(sum(e.kind=="key_down" and e.key=="return" for e in self.dry.posted),1)
            self.assertFalse(any(e.kind=="key_down" and e.key=="t" for e in self.dry.posted))
        self.assertFalse(self.provider.calls)
        self.assertNotIn("last_search",first.dialog.snapshot())

    async def test_revised_search_cannot_switch_browser(self):
        first=await self.run_job("搜索杭州天气")
        self.dry.posted.clear()
        with patch.object(pilot,"browser_at",return_value="Chrome"):
            next_job=await self.run_job("改为上海",first.dialog)
        self.assertEqual(next_job.dialog.status,"paused")
        self.assertFalse(self.dry.posted)
        self.assertFalse(self.provider.calls)

    def test_search_correction_does_not_invent_missing_context(self):
        self.assertIsNone(pilot.revise_search("改成上海","明天的车票"))
        self.assertIsNone(pilot.revise_search("把杭州改成上海","杭州到杭州"))
        self.assertIsNone(pilot.revise_search("改成关机","杭州天气"))
        self.assertEqual(pilot.revise_search("换成明天","北京今天天气"),"搜索北京明天天气")
        self.assertEqual(pilot.revise_search("把杭州改成上海","杭州到苏州的车票"),"搜索上海到苏州的车票")

    async def test_unconfigured_planner_never_attempts_network(self):
        with patch.object(w,"credential",return_value=None):
            j=await self.run_job("读一下屏幕上的图表")
        self.assertEqual(j.dialog.status,"paused",self.records[-4:])
        self.assertIn("没有上传",self.records[-1][1]["text"])
        self.assertFalse(self.provider.calls)
        self.assertEqual(j.dialog.meter.calls,0)

    async def test_restored_sequence_cannot_replay_even_after_second_continue(self):
        self.same=False
        first=await self.run_job("新建标签页，然后搜索杭州天气")
        self.assertEqual(first.dialog.status,"paused")
        saved=first.dialog.snapshot()
        saved["pending_input"]=False
        restored=type(first.dialog).from_snapshot(saved)
        before=len(self.dry.posted)
        self.same=True
        for instruction in ["继续","继续","我点好了，继续"]:
            follow=await self.run_job(instruction,restored)
            self.assertEqual(follow.dialog.status,"paused")
            self.assertEqual(follow.dialog.plan.done,1)
            self.assertEqual(len(self.dry.posted),before)
        self.assertFalse(self.provider.calls)

    async def test_local_canvas_without_key_requires_two_matches(self):
        self.fields=[]
        crops=[]
        async def read(crop,label):
            crops.append(crop.size)
            scale=crop.width/1200 if crop.width>500 else 1
            x,y=(610*scale,395*scale) if crop.width>500 else (232,146)
            return [[dict(label="请点击游戏界面",x=x-85,y=y-17,w=170,h=34)]]
        with patch.object(w,"credential",return_value=None), patch.object(locator.Native,"read",side_effect=read):
            job=await self.run_job("点击游戏界面")
        self.assertEqual(job.dialog.status,"done",self.records[-6:])
        self.assertEqual(crops,[(1080,630),(464,292)])
        points=[(e.x,e.y) for e in self.dry.posted if e.kind=="mouse_down"]
        self.assertEqual(len(points),1)
        self.assertLess(abs(points[0][0]-610),3)
        self.assertLess(abs(points[0][1]-395),3)
        self.assertFalse(self.provider.calls)
        self.confirm.assert_not_awaited()

    async def test_moved_canvas_caption_does_not_become_model_permission(self):
        self.fields=[]
        def read(crop,label):
            x,y=(549,355) if crop.width>500 else (310,146)
            return [[dict(label="只读预览",x=x-54,y=y-12,w=108,h=24)]]
        with patch.object(locator.Native,"read",side_effect=read):
            job=await self.run_job("点击只读预览")
        self.assertEqual(job.dialog.status,"paused",self.records[-5:])
        self.assertFalse(self.dry.posted)
        self.assertFalse(self.provider.calls)

    async def test_canvas_disambiguation_is_local(self):
        self.fields=[]
        def read(crop,label):
            return [[dict(label="只读预览",x=x-45,y=318,w=90,h=22)] for x in (215,691)]
        with patch.object(locator.Native,"read",side_effect=read):
            job=await self.run_job("点击只读预览")
        self.assertEqual(job.dialog.status,"asked",self.records[-5:])
        self.assertIn("左",job.dialog.reply)
        self.assertFalse(self.dry.posted)
        self.assertFalse(self.provider.calls)

    async def test_unlocatable_click_automatically_changes_plan_then_stops(self):
        self.fields=[]
        self.provider.scripts=['note "目标｜夜间模式"\nclick 350 330\npress return\n',
                               'NONE','note "目标｜夜间模式"\nclick 352 330\npress return\n']
        job=await self.run_job("切换为夜间模式")
        self.assertEqual(job.dialog.status,"asked",self.records[-6:])
        self.assertTrue(job.assist)
        self.assertEqual(self.dry.posted,[])
        self.assertEqual(len(self.provider.calls),3)
        self.assertEqual(job.dialog.meter.zooms,1)
        self.assertIn("不要重复",self.provider.calls[2][-1].content)

    async def test_unlocatable_click_recovers_to_verified_control(self):
        self.fields=[dict(field(150,110,role="Button",name="切换主题",aid="toggle"),w=200)]
        self.provider.scripts=['note "目标｜暗色外观"\nclick 800 830\npress return\n',
                               'note "目标｜切换主题"\nclick 204 184\n','done "已点击切换主题。"\n']
        j=await self.run_job("切换为夜间模式",profile="eco")
        self.assertEqual(j.dialog.status,"done",self.records[-7:])
        self.assertEqual(len([e for e in self.dry.posted if e.kind=="mouse_down"]),1)
        self.assertFalse(any(e.key for e in self.dry.posted))
        self.assertFalse(j.assist)

    async def test_missing_button_report_retries_without_a_dead_end(self):
        self.provider.scripts=['say "没找到「暗色外观」按钮，请手动点击。"\npress return\n',
                               'done "未找到「暗色外观」按钮。"\n']
        j=await self.run_job("切换为夜间模式")
        self.assertEqual(j.dialog.status,"asked",self.records[-6:])
        self.assertTrue(j.assist)
        self.assertIsNone(j.dialog.work.recovery.point)
        self.assertEqual(len(self.provider.calls),2)
        self.assertIn("不要重复",self.provider.calls[1][-1].content)
        self.assertEqual(self.dry.posted,[])

    async def test_decision_is_preserved_on_missing_button(self):
        self.provider.scripts=['say "没有找到原来的入口，选择哪个？｜个人｜团队"\npress return\n']
        j=await self.run_job("去应用工作区")
        self.assertEqual(j.dialog.status,"asked",self.records[-6:])
        self.assertFalse(j.assist)
        self.assertEqual(j.options,["个人","团队"])
        self.assertEqual(len(self.provider.calls),1)
        self.assertEqual(self.dry.posted,[])

    async def test_model_cannot_invoke_slow_button_twice(self):
        self.fields=[dict(field(150,110,role="Button",name="切换主题",aid="toggle"),w=200)]
        bridge=NS(dispatch=AsyncMock(return_value=dict(state="acted",method="invoke",verified=None)))
        self.provider.scripts=['note "目标｜切换主题"\nclick 204 184\n']*3
        j=await self.run_job("切换为夜间模式",profile="eco",bridge=bridge)
        self.assertEqual(j.dialog.status,"asked",self.records[-6:])
        self.assertTrue(j.assist)
        bridge.dispatch.assert_awaited_once()
        self.assertEqual(self.dry.posted,[])
