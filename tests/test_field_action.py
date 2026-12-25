"""Synthetic control observations only. No real application or external message."""
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock,Mock,patch

from freefall.safety.gate import Verdict
import field_action as fa
import decisions
import worker as w
from test_handsfree import make_job


class Contract(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.source="在鹭岛台的晚间读书会里发送「明天见」"
        self.job=job=make_job(self.source)
        job.opened="鹭岛台"
        job.app_window=730
        job.save=Mock()
        job.inside=lambda p:False
        self.editor=dict(role="Edit",runtime="9.72",name="编辑文字",secure=False,aid="note",enabled=True,
                         pid=878,x=325,y=480,w=430,h=84)
        self.title=dict(role="Text",name="晚间读书会",enabled=True,secure=False,proof=True,x=415,y=42,w=180,h=40)
        self.text=dict(self.title,name="明天见",y=415)
        self.rows=[self.title]
        self.same=True
        self.hit=NS(x=740,y=580,label="发送",role="Button",method="控件",
                    element=dict(role="Button",name="发送",enabled=True,secure=False,pid=878,aid="sendButton"))
        self.click=NS(verb="click",args={"button":"left"})
        self.watch=self.enterContext(patch.object(fa.win32gui,"GetForegroundWindow",return_value=730))
        self.enterContext(patch.object(fa.win32gui,"GetWindowRect",return_value=(0,0,860,700)))
        self.enterContext(patch.object(fa,"root_at",return_value=730))
        self.enterContext(patch.object(decisions,"root_at",return_value=730))
        self.enterContext(patch.object(fa.app_windows,"matches",return_value=True))
        self.enterContext(patch.object(w,"send"))
        async def ask(req):
            if req["op"]=="find":
                self.assertIs(req.get("proof"),True)
                return self.rows
            if req["op"]=="focus":
                return [self.editor]
            if req["op"]=="fieldFocus":
                return [{"token":"c"*32,"runtime":"9.72","pid":878}]
            if req["op"]=="sameField":
                return [self.same]
            raise AssertionError("no external effects")
        job.locator=NS(native=NS(ask=ask),checked=(0,0,self.hit),bound=730,last_window=730,verify=lambda:True)
        self.action=job.field_action=fa.FieldAction.bind(job)
        self.assertTrue(self.action)

    def test_explicit_original_words_only(self):
        raw="打开鹭岛台 给冬日读书群发一个明天见"
        self.assertEqual(fa.literal(raw,"鹭岛台"),("冬日读书群","明天见"))
        safe=fa.planning_text(raw,"鹭岛台")
        self.assertNotIn("读书群",safe)
        self.assertNotIn("明天见",safe)
        for item in ("全部群","所有群","三十个群","多个群","各个群","这些群","同事和同学群","所有读书群","群"):
            self.assertIsNone(fa.literal("打开鹭岛台 给"+item+"发一个明天见","鹭岛台"),item)
        self.assertEqual(fa.literal("给我JK春季读书小组里发一个明早见","JK"),("春季读书小组","明早见"))
        self.assertEqual(fa.literal("在云舟的「北岸组」里发送「Ａ  乙，B」","云舟"),("北岸组","Ａ  乙，B"))
        for raw in ("不要在JK给晚间读书会发送明早见","给我JK他们发一个明早见","在JK给小云和小岛发送明早见",
                    "在JK给小云发送明早见然后关闭窗口","在JK给小云发送明早见可以吗","在JK给小云发送验证码",
                    "在JK给小云发送「第一句」然后再发一句","在JK给小云发送明早见，别发",
                    "在JK给小云发送明早见还是明晚见","我说如果在JK给小云发送「明早见」","在JK里发送明早见",
                    "在JK给小云发送「上门」然后提交订单","打开JK给北岸组发一个文件","在JK北岸组里发送「密码」",
                    "在JK给小云发送「付款」","在JK给小云发送 https://example.org","把「在JK给小云发送早上好」打出来"):
            self.assertIsNone(fa.literal(raw,"JK"),raw)

    def test_media_nouns_in_explicit_names_are_not_attachments(self):
        for name in ("文件传输助手","文件归档小组","图片工作室","附件审查团队"):
            self.assertEqual(fa.literal("打开云舟台给"+name+"发个你好","云舟台"),(name,"你好"))
            self.assertIsNone(fa.literal("打开云舟台给"+name+"发个文件","云舟台"))
        self.assertEqual(fa.literal("打开云舟台，然后给文件传输助手发个早安","云舟台"),("文件传输助手","早安"))
        self.assertIsNone(fa.literal("打开云舟台给春日小组发个早安","云舟"))
        for phrase in ("给文件发个你好","给图片发个你好","给小组发个附件","给文件夹发个你好",
                       "给文件传输助手发个图片","给文件传输助手发个你好然后发个文件","把文件上传给小组发个你好"):
            self.assertIsNone(fa.literal("打开云舟台"+phrase,"云舟台"),phrase)

    def test_spoken_names_do_not_change_the_dictated_message(self):
        for body in ("早安！","明天见。","Ａ  乙，B","艾吉浏览器"):
            raw="打开云舟台，给春日小组发个「"+body+"」"
            spoken=w.speech_names(raw)
            self.assertEqual(fa.literal(spoken,"云舟台"),("春日小组",body))
            self.assertEqual(w.speech_names(spoken),spoken)

    async def test_revision_only_while_original_live_window_was_bound_and_no_write(self):
        flow=self.job.dialog.work
        for denial in ("发给新同学","发票怎么办","转发给他","发文件","发送照片","发给别人","重新发送弟弟",
                       "发一个订单","发我刚才的原文","改成发这是我的密码","发你好然后关掉"):
            self.assertFalse(fa.revision(flow,denial),denial)
        self.watch.return_value=731
        self.assertFalse(fa.revision(flow,"发明早见"))
        self.watch.return_value=730
        with patch.object(fa.time,"monotonic",return_value=flow.field_stamp+120):
            self.assertFalse(fa.revision(flow,"发明早见"))
        for attr,flag in (("pending_write",True),("last_write",object()),("effect","issued")):
            with patch.object(flow,attr,flag):
                self.assertFalse(fa.revision(flow,"发明早见"))
        self.job.dialog.complete("partial","暂时没有找到输入框")
        latest=make_job("发明早见",self.job.dialog)
        self.assertTrue(flow.rejoining)
        latest.opened,latest.app_window="鹭岛台",730
        action=fa.FieldAction.bind(latest)
        self.assertEqual((action.item,action.body),("晚间读书会","明早见"))
        self.assertTrue(action.current(latest))
        self.assertFalse(action.receipt)

    async def test_missing_duplicate_and_list_names_do_not_bind(self):
        for rows in ([],[self.title,self.title],[dict(self.title,role="ListItem")],
                     [dict(self.title,x=45)],[dict(self.title,y=345)],[dict(self.title,proof=False)],
                     [dict(self.title,name="晚间读书会二组")],[self.title,self.text]):
            self.rows=rows
            self.assertIsNone(await self.action.editor(self.job,self.editor),str(rows))

    async def test_header_changes_and_stale_field(self):
        self.action.receipt=await self.action.editor(self.job,self.editor)
        self.assertTrue(await self.action.verify(self.job,self.click,self.hit))
        self.rows=[dict(self.title,name="别的记录")]
        self.assertFalse(await self.action.verify(self.job,self.click,self.hit))
        self.rows=[self.title]
        self.same=False
        self.assertFalse(await self.action.verify(self.job,self.click,self.hit))
        self.same=True
        self.watch.return_value=657
        self.assertFalse(await self.action.verify(self.job,self.click,self.hit))

    async def test_preserves_existing_draft(self):
        self.same=False
        self.assertIsNone(await self.action.editor(self.job,self.editor))

    async def test_lookup_is_bound_to_the_item_and_a_fresh_local_search_field(self):
        j,a=self.job,self.action
        local=dict(self.editor,name="搜索",aid="searchBox",searchRole=True)
        for suspect in (self.editor,dict(local,role="Button"),dict(local,toolbar=True),
                        dict(local,name="地址栏",aid="addressBar"),dict(local,secure=True),
                        dict(local,pid=199),dict(local,runtime="88.9")):
            self.assertIsNone(await a.lookup(j,suspect,a.item),suspect)
        self.assertIsNone(await a.lookup(j,local,a.body))
        self.assertIsNone(await a.lookup(j,local,self.source))
        self.assertIsNone(await a.lookup(j,local,a.item+"2"))
        ticket=await a.lookup(j,local,a.item)
        self.assertTrue(ticket.lookup)
        self.assertTrue(ticket.matches(j,local,a.item))
        self.assertFalse(ticket.matches(j,self.editor,a.item))
        self.assertFalse(ticket.matches(j,local,a.body))
        self.assertIsNone(await a.editor(j,local))
        self.same=False
        self.assertIsNone(await a.lookup(j,local,a.item))

    async def test_keyboard_cannot_duplicate_the_terminal_action(self):
        gate=decisions.AutomaticGate(self.job,live=True)
        for keys in (["enter"],["return"],["ctrl","enter"]):
            press=NS(verb="press",args={"keys":keys})
            self.assertEqual((await gate.finalize(press,Verdict("allow","ok"))).action,"deny")

    async def test_no_shortcut_or_different_button(self):
        self.action.receipt=await self.action.editor(self.job,self.editor)
        self.assertTrue(self.action.receipt)
        for name,value in (("role","Text"),("label","确定"),("method","局部复核"),("x",101),("y",149)):
            hit=NS(**dict(vars(self.hit),**{name:value}))
            self.assertFalse(self.action.eligible(self.job,self.click,hit))
        for key,value in (("name","公开发布"),("aid","paymentSubmit"),("pid",750),("enabled",False),("secure",True)):
            hit=NS(**dict(vars(self.hit),element=dict(self.hit.element,**{key:value})))
            self.assertFalse(self.action.eligible(self.job,self.click,hit))
        for cmd in (NS(verb="press",args={"keys":["return"]}),NS(verb="double",args={}),
                    NS(verb="click",args={"button":"right"}),NS(verb="click",args={"count":2})):
            self.assertFalse(self.action.eligible(self.job,cmd,self.hit))

    async def test_gate_demands_identity_and_never_overrides_denials(self):
        gate=decisions.AutomaticGate(self.job,live=True)
        verdict=Verdict("confirm","target consequence",force=True)
        self.assertEqual((await gate.finalize(self.click,verdict)).action,"deny")
        self.action.receipt=await self.action.editor(self.job,self.editor)
        self.assertTrue(await self.action.verify(self.job,self.click,self.hit))
        self.action.button=self.click
        for reason in ("always asks: payment","always asks: credentials","other consequence"):
            self.assertEqual((await gate.finalize(self.click,Verdict("confirm",reason))).action,"deny")
        for status,reason in (("deny","blocked"),("confirm","secure field"),("confirm","sends again: test"),
                              ("confirm","always asks: credentials"),("confirm","always asks: payment")):
            self.assertEqual((await gate.finalize(self.click,Verdict(status,reason,force=True))).action,"deny")
        self.assertEqual((await gate.finalize(self.click,verdict)).action,"allow")
        self.action.consume(self.job)
        self.assertEqual((await gate.finalize(self.click,verdict)).action,"deny")
        self.job.save.assert_called_once()

    async def test_interrupted_after_effect_never_replays(self):
        self.action.receipt=await self.action.editor(self.job,self.editor)
        self.action.consume(self.job)
        self.job.dialog.complete("paused","暂停")
        for d in (self.job.dialog,w.Conversation.from_snapshot(self.job.dialog.snapshot())):
            resume=make_job("继续",d)
            with (patch.object(w,"make_backend",side_effect=AssertionError("no replay")),
                  patch.object(w,"Native",return_value=NS(close=AsyncMock())),
                  patch.object(self.action,"observe",new=AsyncMock(return_value=False))):
                status,text=await resume.work()
            self.assertEqual(status,"partial")
            self.assertIn("没有重复",text)
        self.assertFalse(self.action.receipt)

    async def test_pause_between_typing_and_action_reacquires_only_the_original_editor(self):
        old=await self.action.editor(self.job,self.editor)
        self.action.checkpoint(self.job,old)
        self.job.dialog.complete("paused","")
        resumed=make_job("",self.job.dialog)
        resumed.opened,resumed.app_window=self.job.opened,self.job.app_window
        resumed.locator=self.job.locator
        resumed.inside=lambda p:False
        anew=resumed.field_action=fa.FieldAction.bind(resumed)
        self.assertIsNotNone(anew)
        self.assertFalse(anew.receipt)
        self.assertIsNone(await anew.editor(resumed,self.editor))
        self.editor["runtime"]="9.73"
        self.assertFalse(await anew.recover(resumed))
        self.editor["runtime"]="9.72"
        self.rows=[dict(self.title,name="另一条目")]
        self.assertFalse(await anew.recover(resumed))
        self.rows=[self.title]
        self.same=False
        self.assertFalse(await anew.recover(resumed))
        self.same=True
        self.assertTrue(await anew.recover(resumed))
        self.assertIsNot(anew.receipt,old)
        self.assertTrue(await anew.verify(resumed,self.click,self.hit))
        self.assertIsNone(await anew.editor(resumed,self.editor))
        resumed.dialog.complete("paused","")
        switched=make_job("继续",self.job.dialog)
        switched.opened,switched.app_window=resumed.opened,740
        self.assertIsNone(fa.FieldAction.bind(switched))
        next_job=make_job("打开记事本",switched.dialog)
        self.assertIsNone(next_job.dialog.work.field_session)

    async def test_can_check_a_late_result_without_repeating_the_action(self):
        self.action.receipt=await self.action.editor(self.job,self.editor)
        self.action.consume(self.job)
        self.rows.append(self.text)
        self.job.dialog.complete("paused","暂停")
        resume=make_job("继续",self.job.dialog)
        native=NS(ask=self.job.locator.native.ask,close=AsyncMock())
        with (patch.object(w,"make_backend",side_effect=AssertionError("no replay")),
              patch.object(w,"Native",return_value=native)):
            status,text=await resume.work()
        self.assertEqual(status,"done")
        self.assertEqual(self.job.dialog.work.effect,"observed")
        native.close.assert_awaited_once()

    async def test_delayed_positive_receipt_is_one_effect(self):
        self.action.receipt=await self.action.editor(self.job,self.editor)
        self.action.consume(self.job)
        with patch.object(self.action,"visible",new=AsyncMock(side_effect=[(True,False),(True,True)])):
            self.assertTrue(await self.action.observe(self.job))
        self.assertEqual(self.job.dialog.work.effect,"observed")
        self.job.dialog.complete("done","已完成")
        resume=make_job("继续",self.job.dialog)
        self.assertEqual((await resume.work())[0],"done")

    async def test_continue_on_drawn_view_observes_only_original_window_once(self):
        import field_receipt
        self.action.receipt=await self.action.editor(self.job,self.editor)
        self.action.surface=object()
        self.action.consume(self.job)
        self.job.dialog.complete("partial","没有看清界面")
        resume=make_job("继续",self.job.dialog)
        with (patch.object(w,"make_backend",side_effect=AssertionError("no actions")),
              patch.object(field_receipt,"inspect_visible",new=AsyncMock(
                  return_value=("done",field_receipt.FOUND))) as check):
            self.assertEqual(await resume.work(),("done",field_receipt.FOUND))
            self.assertEqual(check.await_args.kwargs["expected_hwnd"],730)
            self.assertEqual(self.job.dialog.work.effect,"observed")
            self.job.dialog.complete("done","核对成功")
            self.assertEqual((await make_job("继续",self.job.dialog).work())[0],"done")
            check.assert_awaited_once()

    async def test_no_restore_mode_or_headerless_action(self):
        self.job.dialog.restored=True
        self.assertIsNone(fa.FieldAction.bind(self.job))
        self.job.dialog.restored=False
        self.job.dialog.work.mode="retry"
        self.assertIsNone(fa.FieldAction.bind(self.job))

    async def test_fresh_instruction_after_stop_can_bind_its_own_target(self):
        self.job.dialog.complete("stopped","")
        new=make_job("在鹭岛台的午间读书会里发送『中午见』",self.job.dialog)
        new.app_window,new.opened=730,"鹭岛台"
        action=fa.FieldAction.bind(new)
        self.assertEqual((action.item,action.body),("午间读书会","中午见"))
        self.assertFalse(action.pending or action.receipt)
