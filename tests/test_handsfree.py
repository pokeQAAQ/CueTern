"""Offline tests. No real keystrokes, microphone, accounts, games, network or desktop screenshots."""
import asyncio
from contextlib import redirect_stdout
from types import SimpleNamespace as NS
from unittest import TestCase, IsolatedAsyncioTestCase
from unittest.mock import patch, Mock, AsyncMock
import sys
from PIL import Image
from freefall.safety import KillSwitch
from freefall.types import Frame,DisplayGeometry
from freefall.capture.gate import encode_jpeg
from freefall.commands import parse_line
import intents, launch, flow, mumu, pilot, cooperate, locator, phone, duplex
from dialog import Conversation
with redirect_stdout(sys.stdout):
    import worker as w

GAME="com.bilibili.fatego"


class SpeechResults(TestCase):
    def test_replay_preserves_question_and_does_not_read_untrusted_text(self):
        for t in ("再说一遍","你再念一次","把选项再说一遍","有哪些选项","没听清"):
            self.assertEqual(phone.interpret(t,answering=True)["action"],"repeat")
        self.assertNotEqual(phone.interpret("再说一遍")["action"],"repeat")
        self.assertNotEqual(phone.interpret("再说一遍然后打开浏览器",answering=True)["action"],"repeat")
        self.assertIn("第二个，当前窗口",duplex.cue("",["新窗口","当前窗口"]))
        self.assertNotIn("验证码",duplex.cue("验证码",["验证码","新窗口"]))

    def test_read_only_queries(self):
        self.assertEqual(w.gpu.intent("帮我看看显卡温度是多少"),"temp")
        self.assertEqual(w.gpu.intent("查一下显存还剩多少"),"memory")
        self.assertEqual(w.gpu.intent("查看GPU负载"),"summary")
        for text in ("显存还剩多少，然后重启","打开浏览器搜索显卡温度","现存多少钱","输入显存还剩多少","把 GPU 频率调低","不要查显卡"):
            self.assertFalse(w.gpu.intent(text,spoken=True),text)
        self.assertFalse(w.gpu.intent("现存还剩多少"))
        self.assertEqual(w.gpu.intent("现存还剩多少",spoken=True),"memory")
        with patch.object(w.gpu,"snapshot",side_effect=OSError("no gpu")):
            self.assertEqual(w.gpu.report("temp")[0],"unverified")

    def test_do_not_read_stale_duplicate_or_muted_results(self):
        line=NS(turn=7,speaking=False,say=Mock(),post=Mock(),muted=asyncio.Event(),closed=asyncio.Event())
        job=NS(task=NS(done=lambda:True),by_call=True,dialog=NS(status="done"),id=3,sayback="已开机。")
        msg=dict(serial=4,job=3,turn=7)
        w.speak_result(line,job,dict(msg,turn=6))
        w.speak_result(line,job,dict(msg,job=2))
        line.speaking=True
        w.speak_result(line,job,msg)
        line.speaking=False
        line.muted.set()
        w.speak_result(line,job,msg)
        line.muted.clear()
        line.say.assert_not_called()
        w.speak_result(line,job,msg)
        w.speak_result(line,job,msg)
        line.say.assert_called_once_with(4,"已开机。")
        self.assertEqual(line.post.call_count,5)


def act(text,**flags):
    return dict(id=1,live=True,call=42,spoken=True,text=text,**flags)


def make_job(text,dialog=None):
    dialog=dialog or Conversation()
    msg=act(text)
    dialog.submit(msg)
    return w.Job(msg,dialog,NS(panel=999,fixture=False,store=None))


class Understand(TestCase):
    def setUp(self):
        self.enterContext(patch("pathlib.Path.is_file",return_value=True))
        self.enterContext(patch.object(intents,"has_other_emulator",return_value=False))
        self.enterContext(patch.object(intents,"default_browser",return_value="Edge"))

    def test_spoken_names(self):
        for text in ("打开 M E M U 模拟器","打开木木模拟器","请把 MuMu 模拟器启动","将界面中的模拟器启动",
                     "开机模拟器","打开模拟器","把那个模拟器开机","打开 MuMu 安卓设备"):
            with self.subTest(text=text):
                r=intents.parse(text,spoken=True)
                self.assertEqual((r.kind,r.app,r.tail),("android","",""))
        self.assertIsNone(intents.parse("打开MEmu模拟器"))
        with patch.object(intents,"has_other_emulator",return_value=True):
            self.assertIsNone(intents.parse("打开 M E M U 模拟器",spoken=True))

    def test_interjection(self):
        for text in ("打开 edit 型浏览器","等一下，先打开浏览器","开开浏览器","麻烦你打开Edge浏览器","不对，改成打开浏览器"):
            self.assertEqual(intents.parse(text,spoken=True),intents.Request("browser","Edge"),text)
        self.assertEqual(intents.parse("打开浏览器，搜索 DeepSeek V4 Flash").tail,"搜索 DeepSeek V4 Flash")

    def test_game_requires_open_intent(self):
        for text in ("打开模拟器，启动FGO","打开 MuMu 模拟器再打开 F G O","把模拟器开机，再打开 FGO",
                     "打开模拟器后打开fgo","打开 FGO","给我打开MuMu模拟器并启动命运-冠位指定"):
            self.assertEqual(intents.parse(text,spoken=True).app,"FGO",text)
        for text in ("打开模拟器，搜索FGO","打开模拟器，找到FGO","打开模拟器，看看FGO"):
            req=intents.parse(text,spoken=True)
            self.assertFalse(req.app,text)
            self.assertIn("FGO",req.tail)

    def test_denials_questions_and_unrequested_actions(self):
        for text in ("别打开模拟器","打开模拟器吗？","打开MuMu模拟器设置","我已经打开模拟器","把模拟器关机",
                     "我想问怎么启动MuMu模拟器","不要启动FGO","打开浏览器设置","打开模拟器，然后不要启动FGO",
                     "打开模拟器，先别动","打开浏览器？","不要打开浏览器","只说怎么打开浏览器","打开MEmu配置",
                     "如果打开模拟器","点击我的账户","去看看有没有安装FGO","启动模拟器后不要打开游戏"):
            self.assertIsNone(intents.parse(text,spoken=True),text)

    def test_local_routing(self):
        for t in ("你自己处理","你来吧","自己弄","你自己想办法","换个办法","换个位置查找"):
            self.assertEqual(intents.command(t),"retry",t)
            self.assertEqual(phone.interpret(t,assisting=True,answering=True)["action"],"submit")
        for t in ("我点好了，继续","我已经点了","我已经点好了，你继续。","我处理好了","我选好了","我点完了下一步"):
            self.assertEqual(intents.command(t),"handled",t)
        self.assertEqual(phone.interpret("我来点",assisting=True)["action"],"manual")
        self.assertEqual(phone.interpret("我自己来")["action"],"pause")
        self.assertEqual(phone.interpret("继续",assisting=True,answering=True)["action"],"submit")
        self.assertEqual(phone.interpret("继续",answering=True)["action"],"ask")
        self.assertEqual(phone.interpret("我来点",assisting=False)["action"],"pause")

    def test_local_voice_panel_not_literal(self):
        for t,kind in (("收起侧栏","fold"),("你移到左边","left"),("展开侧栏","expand"),
                       ("侧栏靠右","right"),("开始新任务","clear"),("在文档输入收起侧栏","submit")):
            self.assertEqual(phone.interpret(t)["action"],kind,t)
        self.assertEqual(phone.interpret("第二个",options=["换个办法","我点好了，继续"],assisting=True)["text"],"我点好了，继续")
        self.assertNotIn("银行",duplex.cue("要打开吗？",["银行1","银行2"]))
        self.assertIn("Edge",duplex.cue("请选择",["Edge"]))

    def test_choice_words(self):
        for s,options,n in (("上面那个",["上面","下面"],0),("下面的那个",["上面","下面"],1),
                            ("我要右边的",["左边","右边"],1),("第2台",["A","B"],1),
                            ("就用国服",["FGO 日服","FGO 国服"],1),("第一个",["ABC","DEF"],0)):
            self.assertEqual(flow.choose(s,options),n,s)
        self.assertIsNone(flow.choose("列表",["列表","列表"]))
        self.assertIsNone(flow.choose("你自己来",["甲","乙"]))

    def test_goal_survives_self_retry(self):
        d=Conversation()
        d.submit(act("打开 M E M U 模拟器"))
        d.complete("asked","局部画面里无法唯一确认指定目标。要如何处理「启动 MuMu安卓设备」？｜换一个位置查找｜我先手动操作")
        goal=d.work.goal
        d.submit(act("你自己处理"))
        self.assertIn("MuMu",goal)
        self.assertEqual(d.work.goal,goal)
        self.assertEqual(d.work.action.kind,"android")
        self.assertIn("你自己处理",d.prompt())
        d.complete("paused","")
        d.submit(act("等一下，先打开浏览器"))
        self.assertEqual(d.work.action.name,"Edge")

    def test_retry_reentrance_and_snapshot(self):
        d=Conversation()
        d.submit(act("打开MuMu并启动FGO"))
        d.complete("paused","")
        restored=Conversation.from_snapshot(d.snapshot())
        restored.submit(act("继续"))
        self.assertEqual(restored.work.action.app,"FGO")
        restored.complete("paused","")
        restored.submit(act("打开浏览器"))
        self.assertFalse(restored.work.android)

    def test_after_manual_hold_not_new_task(self):
        d=Conversation()
        d.submit(act("点击项目列表然后进入预览"))
        r=d.work.recovery
        r.failed("项目列表","not found")
        r.allow_handoff=True
        d.complete("asked","需要换个办法")
        d.submit(act("我点好了，继续"))
        self.assertIn("进入预览",d.work.goal)
        self.assertIn("只做余下步骤",d.prompt())
        self.assertTrue(r.already_handled("点击项目列表",None))
        self.assertFalse(r.already_handled("预览",None))

    def test_browser_small_plans_have_narrow_scope(self):
        good=pilot.parse("搜一下 DeepSeek V4 Flash",True)
        self.assertEqual((good.kind,good.value),("search","DeepSeek V4 Flash"))
        self.assertEqual(pilot.parse("点击“下一步”按钮").value,"下一步")
        self.assertEqual(pilot.parse("请点击上面的搜索框").side,"上")
        self.assertEqual(pilot.parse("切到下一个标签页",True).value,"ctrl+tab")
        for t in ("搜索我的密码","搜索QQ号123456789","搜索天气，然后告诉我","点击付款","点击删除",
                  "点击取消订单","别点击下一步","点击下一步然后确认登录","点击这里","点击下一步\npress return",
                  "点击左边并打开新网页","打开应用后点击按钮","搜一下javascript:alert(1)","搜索我的账户"):
            self.assertIsNone(pilot.parse(t,True),t)
        self.assertIsNone(pilot.parse("搜索天气",False))

    def test_no_repeat_zooms(self):
        r=flow.Recovery()
        first=Image.new("RGB",(200,140),"white")
        self.assertTrue(r.can_zoom("打开模拟器",(55,50),first))
        self.assertFalse(r.can_zoom("启动MuMu",(59,48),first))
        self.assertTrue(r.can_zoom("模拟器",(290,100),first))
        self.assertFalse(r.can_zoom("其余",(700,210),first))
        r.progressed()
        self.assertTrue(r.can_zoom("模拟器",(290,100),first))


class Asides(IsolatedAsyncioTestCase):
    async def test_ask_for_progress_and_gpu_while_choosing(self):
        d=Conversation()
        d.submit(act("打开工作区并选择文件"))
        d.plan.update("计划｜检查目录｜选择文件｜只读预览")
        d.plan.update("完成｜1｜目录打开了")
        d.complete("asked","哪个文件？｜上面｜下面")
        d.work.remember_choice("control",["上面","下面"],[11,12])
        for text in ("你现在做到哪了","做到哪一步了","说一下进度","还剩几步"):
            self.assertEqual(phone.interpret(text,answering=True)["action"],"brief",text)
        self.assertNotEqual(phone.interpret("在文件里输入任务进度")["action"],"brief")
        self.assertIn("已完成1步",await w.brief(d,"progress"))
        with patch.object(w.gpu,"report",return_value=("done","private name\n使用率 10%\n温度 40 °C")):
            result=await w.brief(d,"summary")
            self.assertIn("40 度",result)
            self.assertNotIn("private",result)
        self.assertEqual(d.status,"asked")
        self.assertEqual(len(d.requests),1)
        d.submit(act("第二个"))
        self.assertEqual(d.work.selected["control"],12)
        self.assertEqual(d.plan.done,1)
        self.assertEqual(d.meter.used,0)


class AndroidTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.job=NS(kill=KillSwitch(),progress=Mock(),focus_target=Mock())
        self.device=mumu.Instance("0","A",True,True,8,9)
        self.android=mumu.MuMu(self.job)
        self.enterContext(patch("pathlib.Path.is_file",return_value=True))
        self.enterContext(patch.object(w,"send"))
        self.enterContext(patch.object(w.win32gui,"IsWindow",return_value=True))
        self.enterContext(patch.object(w.win32gui,"GetForegroundWindow",return_value=9))
        self.enterContext(patch.object(w.win32gui,"IsIconic",return_value=False))
        self.enterContext(patch.object(mumu,"window",return_value=9))
        self.cli=self.enterContext(patch.object(mumu,"cli",side_effect=AssertionError("No real CLI")))
        self.enterContext(patch.object(w,"get_provider",side_effect=AssertionError("No network allowed")))
        self.enterContext(patch.object(w,"make_backend",side_effect=AssertionError("No desktop")))

    async def test_devices_filter(self):
        doc={"0":{"index":0,"player_pid":8,"main_wnd":"0139074A","is_process_started":True,"is_android_started":True},
             "1":{"index":2},"meta":{},"2":{"error_code":3}}
        instances=mumu.instances(doc)
        self.assertEqual(len(instances),1)
        self.assertTrue(instances[0].ready)
        self.assertEqual(instances[0].hwnd,0x139074a)
        for index in ("-1","0 & run","1,2","all","0;cmd"):
            with self.assertRaises(mumu.DeviceError):
                await mumu.control(index,"launch")
        with self.assertRaises(mumu.DeviceError):
            await mumu.control("0","launch","com.unknown.game")
        self.cli.assert_not_called()

    async def test_wait_for_boot_and_deduplicate(self):
        off=mumu.Instance("0","A",False,False)
        warm=mumu.Instance("0","A",True,False)
        with patch.object(mumu,"state",side_effect=[off,warm,self.device,self.device]),patch.object(mumu,"control") as control,patch.object(mumu.asyncio,"sleep",new=AsyncMock()):
            self.assertTrue((await self.android.boot(off)).ready)
            self.assertTrue((await self.android.boot(off)).ready)
            control.assert_awaited_once_with("0","launch")

    async def test_cancel_and_identity_change(self):
        self.job.kill.trigger("interruption")
        with self.assertRaises(asyncio.CancelledError):
            await self.android.boot(self.device)
        self.cli.assert_not_called()
        inverter=mumu.MuMu(NS(kill=KillSwitch(),progress=Mock()))
        with patch.object(mumu,"state",return_value=mumu.Instance("0","renamed",False,False)):
            with self.assertRaises(mumu.DeviceError):
                await inverter.boot(self.device)
        self.cli.assert_not_called()

    async def test_game_state_and_no_second_launch(self):
        calls=[]
        async def control(index,kind,game=""):
            calls.append(kind)
            return {"state":"running" if "launch" in calls else "stopped"}
        with patch.object(mumu,"control",side_effect=control):
            await self.android.game(self.device,GAME)
            await self.android.game(self.device,GAME)
        self.assertEqual(calls.count("launch"),1)

    async def test_automatic_goal_real_pipeline_no_spending(self):
        with patch.object(mumu,"devices",return_value=[self.device]),patch.object(mumu,"state",return_value=self.device),patch.object(mumu,"installed_games",return_value=[GAME]),patch.object(mumu,"control",return_value={"state":"running"}) as control:
            job=make_job("把模拟器开机，再打开 FGO")
            status,text=await job.work()
            self.assertEqual(status,"done")
            self.assertIn("国服",text)
            self.assertEqual(job.dialog.plan.done,4)
            self.assertEqual(job.dialog.meter.calls,0)
            self.assertTrue(all(a.args[1]=="info" for a in control.call_args_list))

    async def test_multiple_devices_voice_clarification(self):
        second=mumu.Instance("1","B",True,True,7,99)
        with patch.object(mumu,"devices",return_value=[self.device,second]),patch.object(mumu,"state",return_value=second),patch.object(w.win32gui,"GetForegroundWindow",return_value=77),patch.object(mumu.MuMu,"foreground",return_value=True):
            j=make_job("打开模拟器")
            status,text=await j.work()
            self.assertEqual(status,"asked")
            self.assertIn("有多台",text)
            j.dialog.complete(status,text)
            j2=make_job("第二台",j.dialog)
            status,_=await j2.work()
            self.assertEqual(status,"done")
            self.assertEqual(j2.dialog.work.selected["device"],"1")
            self.assertEqual(j2.dialog.meter.used,0)

    async def test_foreground_followup_does_not_launch_game_or_reboot(self):
        d=Conversation()
        d.submit(act("打开模拟器，启动 FGO"))
        d.complete("paused","等待设备窗口。")
        with patch.object(mumu,"devices",return_value=[self.device]):
            job=make_job("切到前台呀",d)
            self.assertEqual(job.dialog.work.action.kind,"focus")
            status,text=await job.work()
            self.assertEqual(status,"done")
            self.assertIn("前台",text)
            self.cli.assert_not_called()
        with patch.object(mumu,"devices",return_value=[mumu.Instance("0","A",False,False)]):
            job=make_job("把模拟器切换到前台")
            self.assertEqual((await job.work())[0],"paused")
            self.cli.assert_not_called()
        self.assertIsNone(intents.parse("切到前台呀"))
        self.assertIsNone(intents.parse("别把模拟器切到前台"))
        self.assertEqual(intents.parse("街道前台呀",spoken=True,android_context=True).kind,"focus")
        self.assertIsNone(intents.parse("街道前台呀",spoken=True))
        self.assertIsNone(intents.parse("街道前台呀",android_context=True))
        self.assertIsNone(intents.parse("输入街道前台呀",spoken=True,android_context=True))

    async def test_never_install_game(self):
        with patch.object(mumu,"devices",return_value=[self.device]),patch.object(mumu,"state",return_value=self.device),patch.object(mumu,"installed_games",return_value=[]):
            j=make_job("打开模拟器启动 FGO")
            status,text=await j.work()
            self.assertEqual(status,"paused")
            self.assertIn("未",text.replace("没有","未"))
            self.cli.assert_not_called()
