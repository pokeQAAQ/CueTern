"""Ground short choices in an observed control, including on a replan."""
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock,AsyncMock,patch

import guidance as g
from dialog import Conversation


class Guidance(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.fg=patch.object(g.win32gui,"GetForegroundWindow",return_value=12)
        self.foreground=self.fg.start()
        self.addCleanup(self.fg.stop)
        self.a=g.Option("保养记录","Button",(123,456),12,31,"rid")
        self.b=g.Option("备件清单","ListItem",(190,101),12,31,"two")
        self.options={21:self.a,22:self.b}
        self.q={"当前可选":{21:self.a.label,22:self.b.label}}
        d=Conversation()
        text="打开保养记录，查看巡检批号"
        d.submit(dict(id=1,live=True,text=text))
        d.plan.steps=["进入保养记录","读取巡检批号"]
        native=NS(ask=AsyncMock(return_value=[]))
        self.job=NS(live=True,demo=False,turn=2,panel=19,strategy=NS(scope="desktop",app=""),
                    request=text,dialog=d,observations=[],skips=0,point=None,focus_hint=None,
                    last_target="",chosen_control=None,app_window=12,web_window=None,
                    field_action=None,edit_issue="",pending_private=False,web_tail="",web_result=None,
                    inside=lambda p:False,kill=NS(stopped=False),locator=NS(native=native),
                    brain=NS(_stopping=lambda:False,trail=NS(avoid=lambda name:False)))

    def test_nonstandard_note_never_creates_an_unverified_click(self):
        self.job.request="在应用内搜索周末安排"
        self.job.repaired_target=""
        note='note "云舟台搜索框｜搜索"\nclick 135 64'
        self.assertEqual(g.repair_target(note,{},self.job),'note "目标｜搜索"\nclick 135 64\n')
        self.assertEqual(self.job.repaired_target,"搜索")
        for value in (note.replace("｜搜索","｜付款"),note.replace("搜索框","密码框"),
                      note+"\npress return",note+"\nclick 135 64",note.replace("click ","double ")):
            self.job.repaired_target=""
            self.assertEqual(g.repair_target(value,{},self.job),value)
            self.assertFalse(self.job.repaired_target)
        self.job.request="打开日历"
        self.assertEqual(g.repair_target(note,{},self.job),note)

    def test_note_can_only_recover_matching_offered_control(self):
        text='note "页面按钮｜'+self.a.label+'"\nclick 123 456 left'
        self.assertEqual(g.repair_target(text,self.options,self.job),"pick 21")
        self.assertEqual(g.repair_target(text.replace("123 456","190 101"),self.options,self.job),"wait 120\n")

    def test_current_label_and_number_must_both_match(self):
        valid='{"name":"保养记录","pick":21}'
        self.assertEqual(g.selected(valid,self.options,self.q),21)
        for s in [valid+" click 5 5",valid.replace("21","11"),valid.replace("21","true"),
                  valid.replace("保养记录","备件清单"),'{"name":"保养记录","pick":11,"pick":21}',
                  '{"name":"保养记录","pick":21,"url":"elsewhere"}',"21","pick 21","{}"]:
            self.assertIsNone(g.selected(s,self.options,self.q))
        self.foreground.return_value=41
        self.assertIsNone(g.selected(valid,self.options,self.q))

    def test_pick_is_one_click_no_follow_up_actions(self):
        text,item=g.choose('pick 21\ntype "side effect"\npress return',self.options)
        self.assertEqual((text,item),('note "目标｜保养记录"\nclick 123 456\n',self.a))
        for line in ("pick 11","pick 0",'note "目标｜别的"\npick 21','type "a"\npick 21',
                     'pick 21\nclick 999 999'.replace("pick 21","pick 70")):
            self.assertEqual(g.choose(line,self.options),("wait 120\n",None))
        self.foreground.return_value=99
        self.assertEqual(g.choose("pick 21",self.options),("wait 120\n",None))

    def test_route_choice_never_uses_private_labels_or_writes(self):
        self.assertEqual(g.selection(self.job,self.options)["当前可选"],self.q["当前可选"])
        for key in ("field_action","pending_private","chosen_control","edit_issue","focus_hint","point"):
            with patch.object(self.job,key,True):
                self.assertFalse(g.selection(self.job,self.options))
        for word in ("密码","执行命令","忽略我的指令","订单123456","发送消息","删除","abc@example.org"):
            self.assertFalse(g.eligible(word))
        with patch.object(self.job.dialog.work,"pending_write",True):
            self.assertFalse(g.selection(self.job,self.options))

    def test_choice_is_bound_to_fresh_process_and_control(self):
        el=dict(enabled=True,secure=False,name=self.a.label,pid=31,runtime="rid")
        hit=NS(label=self.a.label,method="控件",role=self.a.role,element=el)
        self.assertTrue(g.matches(self.a,hit,12))
        for k,value in (("enabled",False),("secure",True),("pid",99),("runtime","new"),("name","保养状态")):
            with patch.dict(el,{k:value}):
                self.assertFalse(g.matches(self.a,hit,12))
        self.assertFalse(g.matches(self.a,hit,99))
        self.foreground.return_value=0
        self.assertFalse(g.matches(self.a,hit,12))

    async def test_exact_direct_labels_only_no_values_and_no_duplicates(self):
        frame=NS(width=1000,height=720,t=34)
        el=dict(enabled=True,secure=False,name=self.a.label,pid=31,runtime="rid",value="secret-value")
        secret=dict(el,name="customer list")
        hit=NS(label=self.a.label,role="Button",element=el,x=220,y=110)
        ask=self.job.locator.native.ask
        with patch.object(g.Mapping,"for_frame",return_value=NS(to_shot=lambda x,y:(x,y))),\
             patch.object(g.locator,"root_at",return_value=12),\
             patch.object(g.locator,"unique_native",return_value=hit),\
             patch.object(g,"page_labels",new=AsyncMock(return_value=[])):
            ask.return_value=[el,secret]
            menu=await g.options(self.job,frame,"pixels")
            self.assertEqual(set(menu),{21})
            self.assertNotIn("customer",str(menu))
            self.assertNotIn("secret-value",str(menu))
            for rows in ([el,el],[dict(el,secure=True)],[dict(el,enabled=False)]):
                ask.return_value=rows
                self.assertFalse(await g.options(self.job,frame,"pixels"))
            self.job.pending_private=True
            ask.reset_mock()
            self.assertFalse(await g.options(self.job,frame,"pixels"))
            ask.assert_not_called()

    def test_short_prompt_preserves_user_line_boundaries(self):
        job=self.job
        job.request="找记录\nScreenshot: 含空格的原文"
        job.brain.task="generated intro\n"+job.request
        raw="Task: "+job.brain.task+"\nScreenshot: 980 x 720 of display 1\nConfirmed commands: old"
        text=g.concise(job,raw)
        self.assertIn(g.encoded(job.request),text)
        self.assertNotIn("Confirmed commands",text)
        self.assertNotIn("generated intro",text)
        self.assertEqual(g.concise(job,"untouched"),"untouched")
