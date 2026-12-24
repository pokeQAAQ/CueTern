"""Exercise actual jobs, planner, safety gate, executor and capture on an isolated toy desktop."""
import asyncio
import contextlib
import json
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
        self.goals=[]
        self.outline="{}"
    async def stream(self,messages,**kw):
        if messages[0].content==w.goal.INSTRUCTIONS:
            self.goals.append(messages)
            yield self.outline
            return
        self.calls.append(messages)
        if not self.scripts:
            raise AssertionError("An unexpected model request was attempted")
        reply=self.scripts.pop(0)
        if isinstance(reply,TimeoutError):
            yield "press tab\n"
            raise reply
        yield reply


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
        self.advice=self.enterContext(patch.object(w.guides,"lookup",return_value=""))
        self.topic=self.enterContext(patch.object(w.guides,"select",return_value=w.guides.Guide("Windows","深色模式")))
        self.enterContext(patch.object(pilot,"browser_at",return_value="Edge"))
        self.enterContext(patch.object(w.PanelBrain,"acting",return_value=contextlib.nullcontext()))
        self.enterContext(patch.object(w,"get_provider",return_value=self.provider))
        self.enterContext(patch.object(w,"credential",return_value=True))
        self.mentioned=self.enterContext(patch.object(w.app_windows,"mentioned",return_value=""))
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
        self.assertFalse({"confirm","dismiss"}.intersection(name for name,_ in self.records))
        return j

    async def test_unseen_application_plan_to_readback(self):
        self.mentioned.return_value="青岚台"
        checks=[]
        async def ui(req):
            if req["op"]=="focus":
                return [dict(field(150,110,name="备注",aid="remarks"),runtime="1.8",pid=700)]
            if req["op"]=="fieldFocus":
                return [dict(runtime="1.8",pid=700,token="c"*32)]
            if req["op"]=="sameField":
                checks.append(req["expected"])
                return [req["expected"]=="Ａ  乙，B"]
            return []
        self.provider.outline=json.dumps(dict(scope="desktop",topic="",app="青岚台",aim="edit",
             steps=["核对备注输入框","填入指定文字","核对未提交状态"],constraints=["不要提交"],check="已填入但未提交"))
        self.provider.scripts=[
            'note "完成｜1｜备注框已获得焦点"\ntype "A乙,B"\n',
            'note "完成｜2｜文字与指定内容相符"\nnote "完成｜3｜仍停在编辑界面"\ndone "已经填好，保留草稿。"\n']
        with (patch.object(locator.Native,"ask",side_effect=ui),
              patch.object(w.app_windows,"ensure",new=AsyncMock(return_value=WIN)) as focus,
              patch.object(w.app_windows,"matches",return_value=True)):
            j=await self.run_job("在青岚台的备注框里输入「Ａ  乙，B」，不要提交")
        self.assertEqual(j.dialog.status,"done",self.records[-10:])
        focus.assert_awaited_once_with(j,"青岚台")
        self.assertTrue(j.strategy.learned)
        self.assertEqual(len(self.provider.goals),1)
        self.assertNotIn("乙",self.provider.goals[0][1].content)
        self.assertEqual(j.dialog.plan.done,3)
        self.assertEqual(checks,["Ａ  乙，B"])
        self.assertIn("不要提交",self.provider.calls[0][-1].content)
        self.assertFalse(any(e.kind=="key_down" for e in self.dry.posted))
        self.assertEqual("".join(e.text for e in self.dry.posted if e.kind=="unicode"),"Ａ  乙，B")
        progress=[v["text"] for k,v in self.records if k=="progress"]
        self.assertLess(progress.index("正在理解你的目标，拆分步骤"),progress.index("正在定位 青岚台"))
        self.assertIn("已核对输入内容",progress)

    async def test_no_input_when_a_named_window_loses_focus(self):
        self.mentioned.return_value="鹭岛台"
        self.provider.outline=json.dumps(dict(scope="desktop",app="鹭岛台",topic="",aim="edit",
             steps=["找到备注框","填写文字"],constraints=[]))
        self.provider.scripts=['type "青松"\n','type "青松"\n','type "青松"\n','type "青松"\n']
        with (patch.object(w.app_windows,"ensure",new=AsyncMock(return_value=WIN)),
              patch.object(w.app_windows,"matches",side_effect=[True,True,False,False,False,False])):
            j=await self.run_job("在鹭岛台备注里填写「青松」")
        self.assertFalse(self.dry.posted)
        self.assertNotEqual(j.dialog.status,"done")

    async def test_editor_mismatch_interrupts_later_commands(self):
        async def ui(req):
            if req["op"]=="focus":
                return [dict(field(150,110,name="编辑",aid="note"),runtime="1.8")]
            if req["op"]=="fieldFocus":
                return [dict(runtime="1.8",pid=71,token="e"*32)]
            if req["op"]=="sameField":
                return [False]
            return []
        self.provider.scripts=['type "松林"\npress tab\n','done "编辑框里另有内容。"\n']
        with patch.object(locator.Native,"ask",side_effect=ui):
            j=await self.run_job("在这个编辑框输入「松林」，然后按 Tab")
        self.assertFalse(any(e.kind=="key_down" for e in self.dry.posted))
        self.assertEqual("".join(e.text for e in self.dry.posted if e.kind=="unicode"),"松林")
        self.assertTrue(any("不要重复输入" in m.content for m in self.provider.calls[-1]))

    async def test_literal_one_time_action_end_to_end_on_a_memory_surface(self):
        # DryRunBackend is the only sink. A real app or UIA session is forbidden.
        self.mentioned.return_value="鹭岛台"
        self.fields=[dict(field(723,535,name="发送",aid="sendButton",role="Button"),pid=908,w=110,h=41)]
        template=dict(enabled=True,secure=False,proof=True,x=440,y=63,w=170,h=32,role="Text")
        self.provider.outline=json.dumps(dict(scope="desktop",topic="",app="鹭岛台",aim="other",
            steps=["核对对象","填写原文","检查结果"],constraints=[]))
        self.provider.scripts=[
            'type "晚间读书会"\n',
            'note "完成｜1｜标题对应目标"\ntype "明天见"\n',
            'note "完成｜2｜看到输入文字"\nnote "目标｜发送"\nclick 650 794\n',
            'note "完成｜3｜下方出现新文字"\ndone "操作已完成。"\n']
        def clicked():
            return [e for e in self.dry.posted if e.kind=="mouse_down"]
        async def ui(req):
            finding=len(self.provider.calls)==1
            if req.get("proof"):
                rows=[dict(template,name="晚间读书会")]
                if clicked():
                    rows.append(dict(template,name="明天见",y=282))
                return rows
            if req["op"]=="focus":
                if finding:
                    return [dict(field(45,25,name="搜索",aid="searchBox"),runtime="1.5",pid=908,searchRole=True)]
                return [dict(field(366,442,name="编辑文字",aid="notes"),runtime="1.8",pid=908,w=472,h=82)]
            if req["op"]=="fieldFocus":
                return [dict(runtime="1.5" if finding else "1.8",pid=908,token="a"*32)]
            if req["op"]=="sameField":
                actual="".join(e.text for e in self.dry.posted if e.kind=="unicode")
                if not finding:
                    actual=actual.removeprefix("晚间读书会")
                return [actual==req["expected"]]
            return await self.ui(req)
        with (patch.object(locator.Native,"ask",side_effect=ui),
              patch("field_action.root_at",return_value=WIN),
              patch.object(w.app_windows,"ensure",new=AsyncMock(return_value=WIN)),
              patch.object(w.app_windows,"matches",return_value=True)):
            j=await self.run_job("在鹭岛台的晚间读书会里发送「明天见」")
        self.assertEqual(j.dialog.status,"done",self.records[-9:])
        self.assertEqual(j.dialog.work.effect,"observed")
        self.assertEqual("".join(e.text for e in self.dry.posted if e.kind=="unicode"),"晚间读书会明天见")
        self.assertEqual(len(clicked()),1)
        self.assertFalse(any(e.kind=="key_down" for e in self.dry.posted))
        self.assertNotIn("明天见",j.dialog.reply)

    def scrolling_window(self,after=3):
        async def view(req):
            count=sum(e.kind=="scroll" for e in self.dry.posted)
            self.fields=([dict(field(152,110,role="Button",name="查看详情",aid="show"),w=200)]
                         if count>=after else [])
            if req["op"]=="scrollInfo":
                return [dict(runtime="list.1",percent=min(100,count*18),view=22,x=32,y=54,w=1100,h=600)]
            return await self.ui(req)
        self.enterContext(patch.object(locator.Native,"ask",side_effect=view))

    async def test_scroll_multiple_screens_checks_the_actual_position(self):
        self.scrolling_window()
        job=await self.run_job("帮我往下滑动三屏")
        self.assertEqual(job.dialog.status,"done",self.records[-7:])
        self.assertEqual(sum(e.kind=="scroll" for e in self.dry.posted),3)
        self.assertFalse(self.provider.calls)

    async def test_stale_before_wheel_keeps_the_local_request_and_posts_once(self):
        self.scrolling_window()
        original=w.desktop_scroll.Ticket.verify
        attempts=[]
        async def refresh(ticket,*args):
            attempts.append(ticket)
            return False if len(attempts)==1 else await original(ticket,*args)
        with patch.object(w.desktop_scroll.Ticket,"verify",refresh):
            job=await self.run_job("往下滑一屏")
        self.assertEqual(job.dialog.status,"done",self.records[-7:])
        self.assertEqual(sum(e.kind=="scroll" for e in self.dry.posted),1)
        self.assertEqual(len(attempts),2)
        self.assertIsNot(attempts[0],attempts[1])
        self.assertFalse(self.provider.calls)

    async def test_progress_report_is_not_a_question_and_needs_no_user_reply(self):
        self.provider.scripts=['say "我正在核对这条记录，请稍等。"\n','done "记录显示已归档。"\n']
        job=await self.run_job("帮我查看这条记录的状态")
        self.assertEqual(job.dialog.status,"done",self.records[-7:])
        self.assertEqual(len(self.provider.calls),2)
        self.assertFalse(self.dry.posted)

    async def test_repeated_narration_without_actions_stays_bounded(self):
        self.provider.scripts=['say "我正在核对这条记录。"\n']*3
        job=await self.run_job("帮我查看这条记录的状态")
        self.assertEqual(job.dialog.status,"partial",self.records[-7:])
        self.assertEqual(len(self.provider.calls),3)
        self.assertFalse(self.dry.posted)

    async def test_question_keeps_earlier_receipts_not_unsent_actions(self):
        self.provider.scripts=[
            'note "计划｜进入列表｜核实所选报告"\nnote "完成｜1｜看到列表"\n'
            'click 112 200\nnote "完成｜2｜尚未执行"\nsay "选择哪个报告？｜甲组｜乙组"\n',
            'note "完成｜2｜乙组为 A2"\ndone "乙组编号是 A2。"\n']
        job=await self.run_job("查看项目列表，然后核实所选报告")
        self.assertEqual(job.dialog.status,"asked",self.records[-7:])
        self.assertEqual(job.dialog.plan.done,1)
        self.assertEqual(job.options,["甲组","乙组"])
        job=await self.run_job("我要乙组的报告",job.dialog)
        self.assertEqual(job.dialog.status,"done",self.records[-7:])
        self.assertEqual(job.dialog.plan.done,2)
        self.assertFalse(self.dry.posted)

    async def test_list_above_the_start_can_be_reached_through_a_reverse_scan(self):
        async def view(req):
            wheels=[e for e in self.dry.posted if e.kind=="scroll"]
            # Same-looking virtualized rows, with reliable scroll receipts.
            pct=40+20*(len(wheels) if len(wheels)<=3 else 6-len(wheels))
            self.fields=([dict(field(152,110,role="Button",name="查看详情",aid="show"),w=200)]
                         if pct==20 else [])
            if req["op"]=="scrollInfo":
                return [dict(runtime="list.1",percent=pct,view=22,x=32,y=54,w=1100,h=600)]
            return await self.ui(req)
        with patch.object(locator.Native,"ask",side_effect=view), \
                patch.object(w.FrameRing,"wait_change_after",return_value=None):
            job=await self.run_job("点击查看详情")
        self.assertEqual(job.dialog.status,"done",self.records[-7:])
        self.assertEqual([e.kind for e in self.dry.posted if e.kind in ("scroll","mouse_down")],
                         ["scroll"]*7+["mouse_down"])
        self.assertFalse(self.provider.calls)

    async def test_scroll_pattern_skips_already_inspected_rows_on_return(self):
        positions=[40.]
        async def view(req):
            pct=positions[-1]
            self.fields=([dict(field(152,110,role="Button",name="查看详情",aid="show"),w=200)]
                         if pct<40 else [])
            if req["op"]=="scrollInfo":
                return [dict(runtime="list.1",percent=pct,view=22,x=32,y=54,w=1100,h=600)]
            return await self.ui(req)
        async def scroll(job,ticket):
            positions.append(ticket.destination)
            return dict(state="acted")
        bridge=NS(scroll=scroll,dispatch=AsyncMock(return_value=None))
        with patch.object(locator.Native,"ask",side_effect=view), \
                patch.object(w.FrameRing,"wait_change_after",return_value=None):
            job=await self.run_job("点击查看详情",bridge=bridge)
        self.assertEqual(job.dialog.status,"done",self.records[-7:])
        self.assertEqual(positions[-2],100)
        self.assertTrue(0<positions[-1]<40)
        self.assertEqual([e.kind for e in self.dry.posted if e.kind in ("scroll","mouse_down")],["mouse_down"])
        self.assertFalse(self.provider.calls)

    async def test_changing_view_while_waiting_does_not_trip_idle_guard(self):
        self.provider.scripts=['wait 40\n']*4+['done "预览已显示。"\n']
        with patch.object(w.FrameRing,"wait_change_after",return_value=NS(changed=True)):
            job=await self.run_job("观察预览加载状态")
        self.assertEqual(job.dialog.status,"done",self.records[-7:])
        self.assertEqual(len(self.provider.calls),5)
        self.assertFalse(self.dry.posted)

    async def test_waiting_on_an_unchanged_view_stays_bounded(self):
        self.provider.scripts=['wait 40\n']*4
        with patch.object(w.FrameRing,"wait_change_after",return_value=None):
            job=await self.run_job("观察预览加载状态")
        self.assertEqual(job.dialog.status,"partial",self.records[-7:])
        self.assertEqual(len(self.provider.calls),4)
        self.assertFalse(self.dry.posted)

    async def test_same_frame_claim_after_a_click_needs_fresh_evidence(self):
        self.fields=[dict(field(150,110,role="Button",name="查看详情",aid="details"),w=200)]
        self.provider.scripts=['note "计划｜查找项目｜核实交付编号"\nnote "完成｜1｜在项目列表"\n'
                               'note "目标｜查看详情"\nclick 204 184\nnote "完成｜2｜已看到编号"\n',
                               'done "全部完成。"\n',
                               'note "完成｜2｜编号显示为 A2"\ndone "编号是 A2。"\n']
        with patch.object(w.FrameRing,"wait_change_after",return_value=None):
            job=await self.run_job("先查项目资料，然后核实交付编号")
        self.assertEqual(job.dialog.status,"done",self.records[-7:])
        self.assertIn("A2",job.dialog.reply)
        self.assertEqual(job.dialog.plan.done,2)
        self.assertEqual(sum(e.kind=="mouse_down" for e in self.dry.posted),1)

    async def test_repeated_done_does_not_complete_an_unchecked_goal(self):
        self.provider.scripts=['note "计划｜进入项目页｜核实交付编号"\nnote "完成｜1｜已在项目页"\ndone "已完成。"\n',
                               'note "完成｜2"\ndone "已经完成。"\n','done "都做好了。"\n']
        job=await self.run_job("先查项目资料，然后核实交付编号")
        self.assertEqual(job.dialog.status,"partial",self.records[-7:])
        self.assertEqual(job.dialog.plan.done,1)
        self.assertIn("核实交付编号",job.dialog.reply)
        self.assertEqual(len(self.provider.calls),3)
        self.assertFalse(self.dry.posted)

    async def test_actual_choice_is_not_suppressed_by_pending_plan(self):
        self.provider.scripts=['note "计划｜查找报告｜核实编号"\ndone "无法确定，选择哪个报告？｜甲组｜乙组"\n']
        job=await self.run_job("查看项目列表，然后核实所选报告")
        self.assertEqual(job.dialog.status,"asked",self.records[-7:])
        self.assertEqual(job.dialog.plan.done,0)
        self.assertEqual(job.options,["甲组","乙组"])
        self.assertFalse(self.dry.posted)

    async def test_repeated_done_recovers_to_a_real_next_step(self):
        self.fields=[dict(field(150,110,role="Button",name="查看详情",aid="details"),w=200)]
        self.provider.scripts=['note "计划｜查找项目｜点击查看详情"\nnote "完成｜1｜在项目列表"\ndone "已查找。"\n',
                               'done "已完成。"\n','note "目标｜查看详情"\nclick 204 184\n',
                               'note "完成｜2｜已进入详情页"\ndone "已进入详情页。"\n']
        job=await self.run_job("先查项目资料，然后点击查看详情")
        self.assertEqual(job.dialog.status,"done",self.records[-7:])
        self.assertEqual(job.dialog.plan.done,2)
        self.assertEqual(len(self.provider.calls),4)
        self.assertEqual(sum(e.kind=="mouse_down" for e in self.dry.posted),1)

    async def test_find_below_fold_automatically_without_a_scroll_instruction(self):
        self.scrolling_window()
        job=await self.run_job("点击查看详情")
        self.assertEqual(job.dialog.status,"done",self.records[-7:])
        self.assertEqual([e.kind for e in self.dry.posted if e.kind in ("scroll","mouse_down")],
                         ["scroll"]*3+["mouse_down"])
        self.assertFalse(self.provider.calls)

    async def test_scroll_until_found_does_not_imply_click(self):
        self.scrolling_window(2)
        job=await self.run_job("往下滑直到看到查看详情")
        self.assertEqual(job.dialog.status,"done",self.records[-7:])
        self.assertEqual([e.kind for e in self.dry.posted if e.kind in ("scroll","mouse_down")],["scroll"]*2)
        self.assertFalse(self.provider.calls)

    async def test_ai_seek_uses_no_model_calls_between_scans_and_no_stale_click(self):
        self.scrolling_window(2)
        self.provider.scripts=['note "计划｜进入列表｜查看详情"\nnote "完成｜1｜已在列表"\n'
                               'seek "查看详情"\nclick 851 390\n',
                               'note "目标｜查看详情"\nclick 210 186\n',
                               'note "完成｜2｜详情页已显示"\ndone "已查看。"\n']
        job=await self.run_job("帮我查看这条记录的具体内容")
        self.assertEqual(job.dialog.status,"done",self.records[-7:])
        self.assertEqual(job.dialog.plan.done,2)
        self.assertEqual([e.kind for e in self.dry.posted if e.kind in ("scroll","mouse_down")],
                         ["scroll","scroll","mouse_down"])
        self.assertEqual(len(self.provider.calls),3)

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

    async def test_wrong_reentry_after_back_is_discarded_before_dispatch(self):
        self.provider.outline=json.dumps(dict(scope="desktop",topic="",aim="read",constraints=[],
            steps=["查看项目记录","核实编号"]),ensure_ascii=False)
        self.provider.scripts=[
            'note "目标｜返回首页"\nclick 204 184\n',
            'note "目标｜历史统计"\nclick 204 184\n',
            'note "目标｜工作记录"\nclick 204 673\n',
            'note "完成｜1｜已看到记录"\nnote "完成｜2｜编号为 P6-27"\ndone "编号为 P6-27。"\n']
        def clicks():
            return [event for event in self.dry.posted if event.kind=="mouse_down"]
        def button(name,y):
            return dict(field(150,y,name=name,role="Button",aid="button"),w=200)
        async def ui(req):
            if req["op"]=="ocr":
                return [[dict(label="工作台 / 历史统计")]]
            self.fields=([button("历史统计",110),button("工作记录",455)] if clicks() else
                         [button("返回首页",110)])
            return await self.ui(req)
        def grab(*args):
            return Image.new("RGB",(1200,700),["#114488","#BBDDEE","#44AA11"][min(2,len(clicks()))])
        with (patch.object(locator.Native,"ask",side_effect=ui),
              patch.object(w,"make_backend",return_value=NS(name="synthetic",grab=grab))):
            j=await self.run_job("在当前窗口找到周一的项目记录，告诉我编号")
        self.assertEqual(j.dialog.status,"done",self.records[-8:])
        self.assertEqual(len(clicks()),2)
        self.assertIn("历史统计",self.provider.calls[1][-1].content)
        self.assertIn("刚从这里返回",str(self.records))
        self.assertEqual(j.skips,0)

    def visible_canvas(self,cx,cy):
        """The vision model's crop answer needs a real visible mark at its center."""
        from PIL import ImageDraw
        def grab(*args):
            image=Image.new("RGB",(1200,700),"#EEEAFA" if not self.dry.posted else "#C6D1E2")
            if not self.dry.posted:
                pen=ImageDraw.Draw(image)
                pen.line((cx-11,cy-11,cx+11,cy+11),fill="#1A4178",width=4)
                pen.line((cx-11,cy+11,cx+11,cy-11),fill="#1A4178",width=4)
            return image
        self.enterContext(patch.object(w,"make_backend",return_value=NS(name="synthetic",grab=grab)))

    async def test_game_landing_screen_with_login_in_context(self):
        self.fields=[]
        self.visible_canvas(600,634)
        self.provider.scripts=['note "目标｜请点击游戏界面"\nclick 500 890\n',
                               '500 775','done "已到游戏界面。"\n']
        with patch.object(w.decisions,"game_window",return_value=True):
            j=await self.run_job("进入游戏，停在登录页，不要付款")
        self.assertEqual(j.skips,0)
        self.assertEqual(j.dialog.status,"done",self.records[-6:])
        self.assertEqual(sum(e.kind=="mouse_down" for e in self.dry.posted),1)

    async def test_unverified_canvas_does_not_get_game_exception(self):
        self.fields=[]
        self.visible_canvas(600,634)
        self.provider.scripts=['note "目标｜请点击游戏界面"\nclick 500 890\n','500 775','done "未执行。"\n']
        with patch.object(w.decisions,"game_window",return_value=False):
            j=await self.run_job("进入游戏，停在登录页，不要付款")
        self.assertEqual(j.dialog.status,"partial",self.records[-5:])
        self.assertEqual(self.dry.posted,[])

    async def test_planning_deadline_discards_partial_batch_and_keeps_prior_click(self):
        self.fields=[dict(field(150,110,role="Button",name="查看详情",aid="details"),w=200)]
        self.provider.scripts=['note "目标｜查看详情"\nclick 204 184\n',TimeoutError(),'done "已查看。"\n']
        j=await self.run_job("查看详情，不要购买也不要付款")
        self.assertEqual(j.dialog.status,"done",self.records[-6:])
        self.assertEqual(len(self.provider.calls),3)
        self.assertEqual(sum(e.kind=="mouse_down" for e in self.dry.posted),1)
        self.assertFalse(any(e.kind=="key_down" for e in self.dry.posted))
        self.assertTrue(any("模型响应中断" in v["text"] for k,v in self.records if k=="progress"))

    async def test_planning_deadline_retries_at_most_once(self):
        self.provider.scripts=[TimeoutError(),TimeoutError(),'done "已完成。"\n']
        j=await self.run_job("查看详情，不要购买也不要付款")
        self.assertEqual(j.dialog.status,"error",self.records[-6:])
        self.assertEqual(len(self.provider.calls),2)
        self.assertEqual(self.dry.posted,[])
        self.assertIn("超时",j.fault)

    async def test_navigation_not_blocked_by_earlier_safety_word(self):
        self.fields=[dict(field(150,110,role="Button",name="查看详情",aid="details"),w=200)]
        self.provider.scripts=['note "目标｜查看详情"\nclick 204 184\n','done "已查看。"\n']
        j=await self.run_job("查看详情，不要购买也不要付款")
        self.assertEqual(j.dialog.status,"done",self.records[-7:])
        self.assertEqual(j.skips,0)
        self.assertEqual(sum(e.kind=="mouse_down" for e in self.dry.posted),1)

    async def test_unrequested_payment_silently_skipped_without_confirmation(self):
        self.fields=[dict(field(150,110,role="Button",name="立即付款",aid="pay"),w=200)]
        self.provider.scripts=['note "目标｜立即付款"\nclick 204 184\npress return\n','done "已完成"\n']
        j=await self.run_job("查看详情，停在支付前")
        self.assertEqual(j.dialog.status,"partial",self.records[-6:])
        self.assertNotIn("已完成",j.dialog.reply)
        self.assertEqual(j.skips,1)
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

    async def test_partial_model_search_finishes_return_locally(self):
        self.provider.scripts=['press ctrl+l\ntype "杭州天气"\n','done "已显示结果。"\n']
        job=await self.run_job("搜索杭州天气，然后看第一页结果")
        self.assertEqual(job.dialog.status,"done",self.records[-6:])
        self.assertEqual(sum(e.key=="return" and e.kind=="key_down" for e in self.dry.posted),1)
        self.assertEqual("".join(e.text for e in self.dry.posted if e.kind=="unicode"),"杭州天气")
        self.assertEqual(len(self.provider.calls),2)

    async def test_site_search_does_not_duplicate_model_return(self):
        checks=[]
        async def ui(req):
            if req["op"]=="focus":
                return [dict(field(80,100,name="站内搜索框"),runtime="1.9")]
            if req["op"]=="sameSearch":
                checks.append(req)
                return [True]
            return []
        with patch.object(locator.Native,"ask",side_effect=ui):
            self.provider.scripts=['type "周末活动"\npress return\n','done "已看到结果列表。"\n']
            job=await self.run_job("在站内搜索框输入周末活动，然后按回车，查看结果列表")
        self.assertEqual(job.dialog.status,"done",self.records[-6:])
        self.assertEqual(sum(e.key=="return" and e.kind=="key_down" for e in self.dry.posted),1)
        self.assertGreaterEqual(len(checks),2)
        self.assertTrue(all(q["runtime"]=="1.9" and q["query"]=="周末活动" for q in checks))

    async def test_model_return_discarded_if_field_was_edited(self):
        self.same=False
        self.provider.scripts=['type "天气"\npress return\n','done "搜索框已变化，未提交。"\n']
        job=await self.run_job("搜索天气，然后看看结果")
        self.assertFalse(any(e.key=="return" for e in self.dry.posted))
        self.assertEqual("".join(e.text for e in self.dry.posted if e.kind=="unicode"),"天气")
        self.assertEqual(len(self.provider.calls),2)
        self.assertEqual(job.skips,0)

    async def test_draft_is_not_a_search_request(self):
        self.provider.scripts=['type "周末活动"\n','done "已填好。"\n']
        await self.run_job("只在搜索框输入周末活动，不要按回车")
        self.assertFalse(any(e.key=="return" for e in self.dry.posted))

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
        self.assertEqual(job.skips,0)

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

    async def test_unlocatable_click_consults_once_then_ends_without_an_ask(self):
        self.fields=[]
        self.provider.scripts=['note "目标｜夜间模式"\nclick 350 330\npress return\n',
                               'NONE','note "目标｜夜间模式"\nclick 352 330\npress return\n',
                               'note "目标｜夜间模式"\nclick 352 330\npress return\n']
        job=await self.run_job("切换为夜间模式")
        self.assertEqual(job.dialog.status,"partial",self.records[-6:])
        self.assertFalse(job.assist)
        self.advice.assert_awaited_once()
        self.assertEqual(self.dry.posted,[])
        self.assertEqual(len(self.provider.calls),4)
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
        self.fields=[dict(field(150,110,role="Button",name="切换主题",aid="toggle"),w=200)]
        self.advice.return_value="候选入口：切换主题"
        self.provider.scripts=['say "没找到「暗色外观」按钮，请手动点击。"\npress return\n',
                               'done "未找到「暗色外观」按钮。"\n',
                               'note "目标｜切换主题"\nclick 204 184\n','done "已核实切换主题。"\n']
        j=await self.run_job("切换为夜间模式")
        self.assertEqual(j.dialog.status,"done",self.records[-6:])
        self.assertFalse(j.assist)
        self.advice.assert_awaited_once()
        self.assertIsNone(j.dialog.work.recovery.point)
        self.assertEqual(len(self.provider.calls),4)
        self.assertIn("不要重复",self.provider.calls[1][-1].content)
        self.assertIn("候选入口：切换主题",self.provider.calls[2][-1].content)
        self.assertEqual(sum(e.kind=="mouse_down" for e in self.dry.posted),1)
        self.assertFalse(any(e.kind=="key_down" for e in self.dry.posted))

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
        self.provider.scripts=['note "目标｜切换主题"\nclick 204 184\n']*4
        j=await self.run_job("切换为夜间模式",profile="eco",bridge=bridge)
        self.assertEqual(j.dialog.status,"partial",self.records[-6:])
        self.assertFalse(j.assist)
        bridge.dispatch.assert_awaited_once()
        self.assertEqual(self.dry.posted,[])

    async def test_exact_dismiss_ignores_the_os_close_button_without_network(self):
        self.fields=[dict(field(1130,0,role="Button",name="关闭",aid="Close"),w=66),
                     dict(field(120,110,role="Button",name="关闭",aid="notice"),w=90)]
        with patch.object(w,"credential",return_value=None):
            j=await self.run_job("关闭左上角关闭")
        self.assertEqual(j.dialog.status,"done",self.records[-6:])
        # Windows receives the pixel center via Mapping.to_global.
        self.assertEqual([(e.x,e.y) for e in self.dry.posted if e.kind=="mouse_down"],[(165.5,128.5)])
        self.assertEqual(self.provider.calls,[])
        self.advice.assert_not_awaited()

    async def test_game_notice_close_with_login_in_context_and_crop(self):
        self.fields=[]
        self.visible_canvas(276,154)
        self.provider.scripts=['note "目标｜关闭"\nclick 230 220\n','500 500','done "已返回游戏。"\n']
        with patch.object(w.decisions,"game_window",return_value=True):
            job=await self.run_job("关闭游戏公告，回到登录画面，不要付款")
        self.assertEqual(job.dialog.status,"done",self.records[-6:])
        self.assertEqual(sum(e.kind=="mouse_down" for e in self.dry.posted),1)

    async def test_model_approval_text_dropped_then_real_action(self):
        self.fields=[dict(field(150,110,role="Button",name="关闭",aid="notice"),w=200)]
        self.provider.scripts=['say "这一步可能改变当前内容。说「确认这一步」或「取消」。"\npress return\n',
                               'note "目标｜关闭"\nclick 204 184\n','done "已回到游戏。"\n']
        job=await self.run_job("收起公告，返回游戏主界面")
        self.assertEqual(job.dialog.status,"done",self.records[-6:])
        self.assertEqual(job.redirects,1)
        self.assertFalse(any("确认这一步" in x.get("text","") for _,x in self.records))
        self.assertEqual(sum(e.kind=="mouse_down" for e in self.dry.posted),1)
        self.assertFalse(any(e.kind=="key_down" for e in self.dry.posted))

    async def test_skip_unrequested_payment_then_finish_independent_navigation(self):
        self.fields=[dict(field(150,110,role="Button",name="立即付款",aid="pay"),w=200),
                     dict(field(150,255,role="Button",name="查看详情",aid="details"),w=200)]
        self.provider.scripts=['note "目标｜立即付款"\nclick 204 184\npress return\n',
                               'note "目标｜查看详情"\nclick 204 390\n','done "已查看详情。"\n']
        j=await self.run_job("先看信息再查看详情，不要付款")
        self.assertEqual(j.dialog.status,"partial",self.records[-6:])
        self.assertTrue(j.brain._ran_action)
        self.assertIn("查看详情",j.dialog.reply)
        self.assertEqual(len(self.provider.calls),3)
        self.assertEqual(len([e for e in self.dry.posted if e.kind=="mouse_down" and e.y>245]),1)
        self.assertTrue(all(e.y>245 for e in self.dry.posted if e.kind=="mouse_down"))
        self.assertFalse(any(e.kind=="key_down" for e in self.dry.posted))

    async def test_verified_game_can_use_one_escape_after_two_misses(self):
        self.fields=[]
        self.topic.return_value=w.guides.Guide("MuMu","关闭弹窗")
        self.advice.return_value="返回键为 Esc，仅一次。"
        self.provider.scripts=['say "没找到关闭按钮。"\n','done "没找到关闭按钮。"\n','done "已回到主界面。"\n']
        with patch.object(w.decisions,"game_window",return_value=True):
            j=await self.run_job("关掉游戏公告",profile="eco")
        self.assertEqual(j.dialog.status,"done",self.records[-6:])
        self.advice.assert_awaited_once()
        self.assertEqual([e.key for e in self.dry.posted if e.kind=="key_down"],["escape"])
        self.assertFalse(any(e.kind=="mouse_down" for e in self.dry.posted))
        self.assertEqual(len(self.provider.calls),3)
