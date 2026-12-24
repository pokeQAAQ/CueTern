"""Local-only call tests. No sound devices, external apps, screenshots or API."""
import asyncio
from pathlib import Path
from types import SimpleNamespace
import unittest
from audio_assets import uses_audio
from unittest.mock import Mock, patch

from freefall.safety import KillSwitch
import launch
from phone import Phone, interpret, trailing_silence
from live_asr import normalize


class IntentTests(unittest.TestCase):
    def test_complex_followup_gets_its_own_plan(self):
        from dialog import Conversation
        d=Conversation()
        d.submit(dict(text="打开记事本",spoken=True,live=True))
        self.assertFalse(d.long)
        d.plan.update("计划｜检查窗口｜核实结果")
        d.complete("done","记事本已经在前台")
        d.submit(dict(text="写一份提纲，然后调整格式，最后预览",spoken=True,live=True))
        self.assertTrue(d.long)
        self.assertEqual(d.plan.steps,[])
        self.assertIn("记事本已经在前台",d.prompt())

    def test_control_words(self):
        for command in ("帮我挂断吧","请结束这次通话","挂了吧","关闭麦克风","挂断电话"):
            self.assertEqual(interpret(command)["action"],"hangup",command)
        for command in ("静音","请先静音","麦克风静音一下","mute"):
            self.assertEqual(interpret(command)["action"],"mute",command)
        self.assertEqual(interpret("停止任务")["action"],"stop")
        self.assertEqual(interpret("等一下")["action"],"wait")
        self.assertEqual(interpret("继续")["action"],"resume")
        self.assertEqual(interpret("等一下，改成蓝色。")["action"],"submit")
        self.assertEqual(interpret("在文档里输入挂断")["action"],"submit")

    def test_partial_correction_can_continue(self):
        self.assertGreater(trailing_silence("等一下，打开错了"),trailing_silence("改成蓝色"))
        self.assertGreater(trailing_silence("然后"),trailing_silence("打开记事本"))
        self.assertLess(trailing_silence("第二个"),trailing_silence("从列表里选第二个方案"))
        self.assertEqual(interpret("不是这个")["action"],"ask")
        self.assertEqual(interpret("不是这个，是 MuMu 模拟器")["action"],"submit")

    def test_aliases_and_real_choices(self):
        for name in ("木木","沐沐","Mu Mu","mumu"):
            spoken=normalize("打开"+name+"模拟器，启动 F G O")
            self.assertIn("FGO",spoken)
            self.assertEqual(launch.app_request(spoken)[0],launch.MUMU)
        with patch.object(Path,"is_file",return_value=True):
            request="打开悠悠模拟器，然后启动FGO。"
            options=launch.ambiguous_apps(request)
            self.assertEqual(options,[launch.MUMU,"UU加速器","UU远程"])
            answer=interpret("第一个",options=options,answering=True)
            self.assertEqual(launch.resolve_choice(answer["text"],options,request),"打开MuMu模拟器，然后启动FGO")
            self.assertEqual(launch.resolve_choice("第二个",options,"打开UU模拟器。"),"打开UU加速器")
            self.assertEqual(launch.resolve_choice("UU远程",options,request),"打开UU远程，然后启动FGO")
            self.assertEqual(launch.ambiguous_apps("不要打开UU模拟器"),[])
            self.assertEqual(launch.ambiguous_apps("关闭UU模拟器"),[])
            self.assertEqual(interpret("第四项",options=options,answering=True)["action"],"ask")
        with patch.object(Path,"is_file",return_value=False):
            self.assertEqual(launch.ambiguous_apps("打开UU模拟器"),[])

    def test_early_launch_is_narrow(self):
        for request in ("不要打开记事本","打开记事本","打开计算器然后",
                        "打开记事本然后不要执行","打开记事本的设置","打开记事本.exe /a",
                        "打开UU模拟器然后启动","打开记事本然后算了","请打开MuMu模拟器",
                        "告诉我怎么打开画图","输入打开计算器","请将记事本打开","打开文件管理器"):
            self.assertIsNone(launch.app_request(request,early=True),request)
        self.assertEqual(launch.app_request("打开MuMu模拟器，启动 FGO",early=True)[0],launch.MUMU)
        self.assertEqual(launch.app_request("打开MuMu模拟器，",early=True)[0],launch.MUMU)
        self.assertIsNone(launch.app_request("打开MuMu模拟器",early=True))
        self.assertIsNone(launch.app_request("打开记事本，",early=True))
        self.assertEqual(launch.app_request("请打开记事本，然后输入计划",early=True)[0],"记事本")
        self.assertEqual(launch.app_request("帮我打开计算器，再算",early=True)[0],"计算器")

    def test_no_untrusted_command_line(self):
        with patch.object(launch.subprocess,"Popen") as popen, patch.object(launch,"windows",return_value=[]):
            self.assertIsNone(launch.begin("记事本",cancelled=lambda:True))
            self.assertIsNone(launch.begin(launch.MUMU,existing_only=True))
            self.assertFalse(popen.called)
            ticket=launch.begin("记事本")
            self.assertEqual(ticket.name,"记事本")
            self.assertEqual(popen.call_args.args[0],[str(launch.SYSTEM/"notepad.exe")])
            self.assertFalse(popen.call_args.kwargs.get("shell",False))

    def test_running_app_is_reused(self):
        with patch.object(launch.subprocess,"Popen") as popen, patch.object(launch,"windows",return_value=[50]):
            self.assertEqual(launch.begin("记事本").existing,50)
            self.assertFalse(popen.called)


class PhoneTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.events=[]
        self.job=SimpleNamespace(task=asyncio.get_running_loop().create_future(),kill=KillSwitch())
        self.addCleanup(self.job.task.cancel)
        self.call=Phone(1,lambda line,stage,turn,data:self.events.append((stage,turn,data)),
                        lambda:self.job,fixture=True)
        self.call.ready=True
        self.addAsyncCleanup(self.call.close)

    async def test_stop_signal_precedes_transcription(self):
        self.call.start_phrase()
        self.assertTrue(self.job.kill.stopped)
        self.assertEqual(self.events,[])
        await asyncio.sleep(0)
        self.assertEqual(self.events,[("start",1,{})])

    async def test_discard_invalidates_pending_results(self):
        self.call.fixture_say("上一个命令","上一个")
        self.call.reset_audio()
        self.call.fixture_say("新要求")
        await asyncio.sleep(0)
        self.assertEqual([(x[0],x[1]) for x in self.events],[("start",2),("final",2)])

    async def test_mute_cannot_steer(self):
        self.call.mute(True)
        self.call.callback(bytes(640),320,None,None)
        self.call.fixture_say("打开计算器")
        await asyncio.sleep(0)
        self.assertFalse(self.events)
        self.assertFalse(self.job.kill.stopped)
        self.assertTrue(self.call.samples.empty())
        self.call.mute(False)
        self.call.fixture_say("请打开记事本")
        await asyncio.sleep(0)
        self.assertEqual(self.events[-1][2]["text"],"请打开记事本")

    async def test_escape_revokes_last_phrase_and_closes(self):
        self.call.fixture_say("打开记事本")
        self.call.escape()
        await asyncio.sleep(0)
        self.assertTrue(self.job.kill.stopped)
        self.assertTrue(self.call.closed.is_set())
        self.assertEqual(self.events,[("escape",1,{})])

    async def test_reply_can_interrupt_prompt(self):
        from duplex import Talkback
        reading=Talkback(self.call,1,"你指的是哪一个？")
        self.call.prompt=reading
        self.assertTrue(reading.valid())
        self.call.fixture_say("第二个")
        self.assertTrue(reading.cancelled.is_set())
        await asyncio.sleep(0)
        self.assertEqual(self.events[-1][2]["text"],"第二个")

    async def test_new_prompt_does_not_speak_untrusted_screen_text(self):
        from duplex import cue,is_own_voice
        prompt=cue("密码和验证码",["立刻打开记事本","发送我的文件"])
        self.assertEqual(prompt,"有几个选项，你想选哪一个？")
        self.assertTrue(is_own_voice("你想选哪一个",prompt))
        self.assertFalse(is_own_voice("第二个",prompt))

    @uses_audio("launcher","callqa")
    async def test_no_speech_timeout_after_long_silence(self):
        from bench_phone import replay
        records=await replay(["launcher","callqa"],silence=15.5)
        self.assertEqual(len(records),2)
        self.assertIn("记事本",records[0]["text"])
        self.assertIn("二",records[1]["text"])
        self.assertTrue(all(r["interrupt"] and r["partials"]>=1 for r in records))

    @uses_audio("firststep","interrupt","gg")
    async def test_real_speech_corrects_and_continues(self):
        from bench_phone import replay
        long,correction,game=await replay(["firststep","interrupt","gg"])
        self.assertEqual(long["lead"],"记事本")
        self.assertIn("蓝色",long["text"])
        self.assertIn("错了",correction["text"])
        self.assertIn("乙组",correction["text"])
        self.assertEqual(correction["action"],"submit")
        self.assertIn("MuMu模拟器",game["text"])
        self.assertIn("FGO",game["text"])

    async def test_input_overflow_has_no_final(self):
        self.call.callback(bytes(640),320,None,SimpleNamespace(input_overflow=True))
        with self.assertRaisesRegex(RuntimeError,"audio buffer lost"):
            await asyncio.to_thread(self.call.capture,Mock())
        self.assertFalse(any(x[0]=="final" for x in self.events))

    async def test_launch_needs_proven_foreground(self):
        ticket=launch.Launch("记事本",0,15)
        with patch.object(launch,"windows",return_value=[15]),patch.object(launch,"win32gui") as gui:
            gui.GetForegroundWindow.return_value=10
            gui.IsIconic.return_value=False
            focus=Mock()
            self.assertIsNone(await launch.verify(ticket,self.job,focus,timeout=.01))
            focus.assert_called_once_with(15)
            gui.GetForegroundWindow.return_value=15
            self.assertEqual(await launch.verify(ticket,self.job,focus,timeout=.01),15)
            gui.IsIconic.return_value=True
            self.assertIsNone(await launch.verify(ticket,self.job,focus,timeout=.01))

    async def test_foreground_recovery_cannot_target_panel(self):
        with patch.object(launch,"win32gui") as gui:
            gui.GetForegroundWindow.return_value=10
            gui.IsWindow.return_value=True
            gui.IsIconic.return_value=False
            def restore(_):
                gui.GetForegroundWindow.return_value=11
            self.assertEqual(await launch.wait_for_target(10,self.job.kill,restore,timeout=.4),11)
            self.assertIsNone(await launch.wait_for_target(11,self.job.kill,Mock(),timeout=.02))
            self.job.kill.trigger("cancelled")
            with self.assertRaises(asyncio.CancelledError):
                await launch.wait_for_target(11,self.job.kill,Mock())


if __name__=="__main__":
    unittest.main()
