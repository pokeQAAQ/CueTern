"""Offline voice commands, concurrent ASR, continuation and cancellation."""
import asyncio
import unittest
from audio_assets import uses_audio
from unittest.mock import AsyncMock
from freefall.safety import KillSwitch
from dialog import Conversation
from speech import Steering
from steer import route


class SpokenControl(unittest.TestCase):
    def expect(self,action,*utterances,**kw):
        for sentence in utterances:
            with self.subTest(sentence=sentence):
                self.assertEqual(route(sentence,**kw)["action"],action)

    def test_stop_means_do_not_run(self):
        self.expect("stop","停止。","请停止当前任务！","取消任务","停停停","算了","结束任务。","stop","不用了")
        self.expect("pause","暂停。","别动","暂停任务。","不要点了。","我自己来吧","先不要执行。")

    def test_short_interruption_accepts_second_phrase(self):
        self.expect("wait","等一下","先停一下。","等等","停一下！","等会儿","稍等一下。")
        self.expect("resume","继续","继续执行","接着做吧","可以继续了。")
        self.expect("ask","继续执行。",answering=True)

    def test_do_not_strip_new_requirements(self):
        for text in ("等一下，打开错了，我要的是 FGO。","先停一下，换成蓝色。","不要编辑，改成只读预览。",
                     "停止播放音乐，改用耳机。","不要点这个，回主页。","请打开第二个文件。","FGO"):
            self.assertEqual(route(text)["action"],"submit")
            self.assertEqual(route(text)["text"],text)

    def test_clarification_no_accidental_confirmation(self):
        self.expect("ask","不是这个","你打开错了","我说的不是这个！","等一下，不对","那个","打开那个。","确定。",
                    "好","嗯","同意","只允许这一次","确认提交","谢谢观看","", "�","x"*4001)
        self.expect("submit","就是这个。",pinned=True)

    def test_choice_matching(self):
        choices=["季度报告（甲组）","季度报告（乙组）"]
        for name in ("第二个","选二","第2项","最后一个","选择第２个","二"):
            self.assertEqual(route(name,options=choices,answering=True)["text"],"我选第2项")
        self.expect("ask","第3个","一组",options=choices,answering=True)
        self.expect("pause","选第二个",options=["再找一次","我先手动操作"],answering=True)
        self.expect("submit","乙组",options=choices,answering=True)

    def test_spoken_choice_can_start_with_a_verb(self):
        for text in ("选这个","我选这个吧","选择这个","就这个。","就选这个"):
            reply=route(text,options=["选这个","取消"],answering=True)
            self.assertEqual((reply["action"],reply["text"]),("submit","我选第1项"))
        self.expect("ask","选这个","就这个")
        self.expect("ask","选这个",options=["上面那个","下面那个"],answering=True)
        self.expect("ask","选这个",options=["这个","选这个"],answering=True)

    def test_plan_after_voice_correction(self):
        d=Conversation()
        d.submit(dict(text="找报告，选择编辑文档",live=True,long=True,profile="eco"))
        d.plan.update("计划｜找报告｜编辑文档")
        d.plan.update("完成｜1｜已找到报告")
        d.complete("paused","等候语音")
        d.meter.inputs=1325
        d.submit(dict(text="改成只读预览",live=True,spoken=True))
        self.assertEqual(d.plan.steps,["找报告","改成只读预览"])
        self.assertEqual(d.plan.done,1)
        self.assertTrue(d.live and d.long)
        self.assertEqual(d.meter.used,1325)
        self.assertEqual(d.meter.profile,"eco")
        self.assertIn("语音",d.prompt())
        self.assertIn("找报告",d.prompt())
        self.assertNotIn("待办 编辑文档",d.plan.summary())
        d.complete("asked","选哪个？｜正式版｜草稿")
        d.submit(dict(text="我选第2项",live=True,spoken=True))
        self.assertIn("正式版",d.prompt())
        self.assertIn("我选第2项",d.prompt())
        self.assertEqual(d.plan.done,1)


class TestConversation(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        class Job:
            id=42
            reason=""
            kill=KillSwitch()
            def abort(self,reason,_):
                self.reason=reason
        self.events=asyncio.Queue()
        self.history=[]
        self.job=Job()
        self.task=None

    def start(self,**kwargs):
        def record(event,uid,**data):
            packet=dict(event=event,uid=uid,**data)
            self.history.append(packet)
            self.events.put_nowait(packet)
        self.mic=Steering(self.job,record,True,**kwargs)
        self.task=asyncio.create_task(self.mic.run())

    async def expect(self,stage):
        async with asyncio.timeout(5):
            while True:
                event=await self.events.get()
                if event.get("stage",event["event"])==stage:
                    return event
                self.assertNotIn(event.get("stage"),("error","result"),event)

    async def asyncTearDown(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task,return_exceptions=True)

    @uses_audio("interrupt")
    async def test_ask_and_spoken_reply(self):
        self.start()
        await self.expect("watch")
        self.mic.replay_fixture("你打开错了。")
        question=await self.expect("follow")
        self.assertTrue(self.job.kill.stopped)
        self.assertEqual(self.job.reason,"paused")
        self.assertTrue(question["question"].endswith("？"))
        self.mic.replay_fixture("我要的是 FGO。")
        action=await self.expect("result")
        self.assertEqual(action["text"],"我要的是 FGO。")
        self.assertEqual(action["action"],"submit")
        self.assertEqual(len([e for e in self.history if e.get("stage")=="result"]),1)

    async def test_no_speech_never_restarts(self):
        self.start(mode="reply",uid=132,answering=True)
        self.mic.reply_seconds=.09
        await self.expect("follow")
        self.assertEqual((await self.expect("result"))["action"],"timeout")
        self.assertFalse(any(e.get("stage")=="recognizing" for e in self.history))

    @uses_audio("interrupt")
    async def test_response_during_slow_asr(self):
        release=asyncio.Event()
        first=asyncio.Event()
        async def stt(pcm,rate):
            if not first.is_set():
                first.set()
                await release.wait()
                return "等一下"
            return "换成蓝色。"
        source=AsyncMock()
        source.transcribe.side_effect=stt
        self.start(stt=source)
        await self.expect("watch")
        self.mic.replay_fixture()
        await self.expect("recognizing")
        await asyncio.wait_for(first.wait(),2)
        self.mic.replay_fixture()
        await self.expect("recognizing")
        self.assertFalse(any(e.get("stage")=="result" for e in self.history))
        release.set()
        action=await self.expect("result")
        self.assertEqual((action["action"],action["text"]),("submit","换成蓝色。"))
        self.assertEqual(source.transcribe.await_count,2)

    @uses_audio("interrupt")
    async def test_cancellation_during_transcription(self):
        started=asyncio.Event()
        cancelled=asyncio.Event()
        async def stuck(*args):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()
        source=AsyncMock()
        source.transcribe.side_effect=stuck
        self.start(stt=source)
        await self.expect("watch")
        self.mic.replay_fixture()
        await asyncio.wait_for(started.wait(),2)
        self.task.cancel()
        await asyncio.gather(self.task,return_exceptions=True)
        await asyncio.wait_for(cancelled.wait(),2)
        self.assertFalse(any(e.get("action")=="submit" for e in self.history))

    async def test_escape_during_reply(self):
        self.start(mode="reply",uid=131,answering=True)
        await self.expect("follow")
        self.mic.escape.set()
        self.assertEqual((await self.expect("result"))["action"],"stop")

    async def test_dropped_audio_does_not_submit_partial_command(self):
        self.start(mode="reply",uid=131,answering=True)
        await self.expect("follow")
        self.mic.lost_audio.set()
        self.assertEqual((await self.expect("result"))["action"],"incomplete")

    @uses_audio("interrupt")
    async def test_missing_speech_and_lost_connection(self):
        source=AsyncMock()
        source.transcribe.side_effect=OSError("offline")
        self.start(stt=source)
        await self.expect("watch")
        self.mic.replay_fixture()
        self.assertEqual((await self.expect("result"))["action"],"error")


if __name__=="__main__":
    unittest.main()
