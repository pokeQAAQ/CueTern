"""Offline regressions for the public Windows application. No microphone or game access."""
import asyncio
import concurrent.futures
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock, patch
import uuid

from PIL import Image
import win32crypt

import intents
import duplex
import microphone
import mumu
import phone
import proofread
import sequence
import service
from dialog import Conversation
from locator import RepeatGuard


class LocalAccounts(unittest.TestCase):
    def test_missing_invalid_and_protected_credentials(self):
        with TemporaryDirectory() as folder, patch.object(service, "DATA", Path(folder)):
            target = Path(folder) / "key.dpapi"
            self.assertIsNone(service.credential())
            for bad in (b"", b"unprotected", b"x" * 4097):
                target.write_bytes(bad)
                self.assertIsNone(service.credential())
            for valid in (False, True):
                token = ("sk-" if valid else "") + uuid.uuid4().hex
                target.write_bytes(win32crypt.CryptProtectData(token.encode(), None, None, None, None, 1))
                self.assertNotIn(token.encode(), target.read_bytes())
                self.assertEqual(service.credential(), token if valid else None)
                self.assertIsNone(service.PanelConfig().api_key("other"))

    def test_streams_do_not_change_the_input_device(self):
        sound = Mock()
        sound.query_hostapis.return_value = [dict(name="Windows WASAPI", default_input_device=3)]
        def choose(other):
            sound.query_devices.side_effect = lambda *a, **k: {
                "name": other if a else "麦克风 (USB)", "max_input_channels": 1}
            return list(microphone.profiles(sound))
        self.assertEqual([p[0] for p in choose("麦克风（USB）")], ["WASAPI", "default", "buffered"])
        self.assertEqual([p[0] for p in choose("扬声器")], ["default", "buffered"])
        sound.check_input_settings.side_effect = ValueError("unsupported converter")
        self.assertEqual([p[0] for p in choose("麦克风 (USB)")], ["default", "buffered"])

    def test_two_pass_recognition_limits(self):
        self.assertEqual(proofread.number_forms("二〇二六年十二月"), "2026年12月")
        for text in ("一百二", "十二万", "三千五"):
            self.assertEqual(proofread.number_forms(text), text)
        for a, b in (("确认发送", "不要发送"), ("现在打开计算器", "现在不要打开计算器"),
                     ("输入这个数字", "不要输入这个数字")):
            self.assertEqual(proofread.reconcile(a, b), ("", "conflict"))
        for a, b in (("搜索杭州明天的天气", "搜索苏州明天的天气"),
                     ("请打开上面第二个文件", "请打开上面第三个文件"),
                     ("我刚才说的是右边的", "我刚才说的是左边的"),
                     ("点击这个窗口的预览", "点击这个窗口的删除")):
            self.assertEqual(proofread.reconcile(a, b)[1], "stream")
        self.assertEqual(proofread.reconcile("继续", "确认付款")[0], "继续")

    def test_repeated_letters_require_a_complete_reading(self):
        for verb in ("请打开", "关闭", "切到"):
            short,full = verb+" Q。",verb+" Q Q。"
            self.assertEqual(proofread.reconcile(short,full),(full,"review"))
            for other in ("",short,verb+" QW",verb+" QQ音乐","关掉 Q Q"):
                self.assertEqual(proofread.reconcile(short,other)[0],short)
            self.assertEqual(proofread.reconcile(full,short)[0],full)
        self.assertEqual(proofread.reconcile("关闭 Q？","关闭 QQ")[0],"关闭 Q？")
        self.assertEqual(proofread.reconcile("关闭 Q","不要关闭 QQ"),("","conflict"))

    def test_destination_is_never_swapped_for_a_similar_sound(self):
        a="在云舟台给春日小组发一个晚安。"
        for b in ("在云舟台给春日晓组发一个晚安。","在云舟台给春日小组二发送晚安"):
            self.assertEqual(proofread.reconcile(a,b),("","recipient"))
        self.assertEqual(proofread.reconcile(a,a.replace("晚安","早安"))[0],a)
        self.assertEqual(proofread.reconcile("输入"+a,"输入"+a.replace("春日","春天"))[1],"stream")
        self.assertEqual(proofread.normalize("在当前见面往下滑"),"在当前界面往下滑")
        for s in ("输入当前见面往下滑","给当前见面发一个晚安","当前见面的地方"):
            self.assertEqual(proofread.normalize(s),s)

    def test_long_phrase_is_bounded(self):
        phrase = proofread.Phrase()
        phrase.push(bytes(24 * 32000 + 1), 0)
        self.assertTrue(phrase.limit)
        self.assertEqual(phrase.take(), (None, 0))

    def test_changing_labels_do_not_hide_loops(self):
        def frame(color):
            out = BytesIO()
            Image.new("RGB", (1280, 900), color).save(out, format="JPEG")
            return NS(jpeg=out.getvalue())
        for points in [[(500, 560), (867, 774)], [(356, 270), (750, 62), (700, 344)]]:
            guard = RepeatGuard()
            pages = [frame(i * 65) for i in range(1, len(points) + 1)]
            for i, (x, y) in enumerate(points * 2 + points[:1]):
                stuck = guard.stuck(x + i % 4, y + i % 3, "不同标签" + str(i), pages[i % len(points)], 45)
                self.assertEqual(stuck, i == len(points) * 2)
            self.assertTrue(guard.loop)
            self.assertFalse(guard.stuck(*points[0], "下一步", pages[0], 78))

    def test_sequence_requires_unambiguous_complete_input(self):
        with patch.object(Path, "is_file", return_value=True), patch.object(intents, "default_browser", return_value="Edge"):
            plan = sequence.compile_steps("打开浏览器，新建一个标签页，然后搜索杭州天气", spoken=True)
            self.assertEqual([p.text for p in plan.steps], ["打开浏览器", "新建一个标签页", "搜索杭州天气"])
            for text in ("不要打开浏览器，然后点击确认", "新建标签页，然后支付",
                         "打开浏览器，然后搜索「新建标签页，然后点击结果」",
                         "如果开始了，就点击「搜索」，然后点击预览", "搜索今天，然后打开浏览器",
                         "新建标签页，然后做刚才那件事", "打开浏览器，然后输入我的密码"):
                self.assertIsNone(sequence.compile_steps(text), text)

    def test_close_requires_an_unambiguous_new_instruction(self):
        with patch.object(Path, "is_file", return_value=True), patch.object(intents, "has_other_emulator", return_value=False):
            self.assertEqual(intents.device_request("关掉 M E M U 模拟器", spoken=True).kind, "emu_close")
            self.assertEqual(intents.device_request("模拟器开着吗？").kind, "emu_status")
            for text in ("关掉模拟器？", "请不要关闭模拟器", "输入关闭模拟器", "把所有模拟器关闭",
                         "自动关闭模拟器然后删掉缓存", "关闭模拟器还是关电脑", "如果模拟器开着就关闭模拟器"):
                self.assertIsNone(intents.device_request(text, spoken=True), text)
            dialog = Conversation()
            dialog.submit(dict(text="关闭模拟器", spoken=True, live=True))
            self.assertTrue(dialog.work.close_requested)
            restored = Conversation.from_snapshot(dialog.snapshot())
            self.assertFalse(restored.work.close_requested)
        with patch.object(intents, "has_other_emulator", return_value=True):
            self.assertIsNone(intents.device_request("关闭模拟器", spoken=True))


class Interrupts(unittest.IsolatedAsyncioTestCase):
    async def test_speaker_failure_leaves_call_open(self):
        events = []
        call = phone.Phone(3, lambda _, stage, turn, data: events.append((stage, data)), lambda: None, fixture=True)
        call.ready = True
        spoken = "你指的是哪一个？"
        with patch.object(duplex.subprocess, "run", return_value=NS(returncode=1, stdout=b"")) as helper:
            await duplex.Talkback(call, 2, spoken).run()
            await asyncio.sleep(.01)
            self.assertNotIn(spoken, str(helper.call_args.args))
            self.assertEqual(helper.call_args.kwargs["input"], spoken.encode("utf-8"))
        self.assertFalse(call.closed.is_set())
        self.assertIn(("read_done", dict(serial=2, ok=False)), events)
        call.fixture_say("改成第一个")
        await asyncio.sleep(.01)
        self.assertIn(("final", dict(text="改成第一个")), events)
        call.shutdown()

    async def test_cancelled_prompt_never_starts_a_worker(self):
        call = phone.Phone(1, Mock(), lambda: None, fixture=True)
        prompt = duplex.Talkback(call, 1, "上一个问题")
        prompt.cancel()
        with patch.object(duplex, "synthesize") as render:
            await prompt.run()
            render.assert_not_called()
        call.shutdown()

    async def test_short_review_and_recipient_disagreement(self):
        for first,second,event,value in (
            ("关闭 Q","关闭 Q Q","final","关闭 Q Q"),
            ("给春日小组发一个晚安","给春日晓组发一个晚安","unclear","名字不同")):
            events = []
            call=phone.Phone(1,lambda _,stage,turn,data: events.append((stage,data)),lambda:None,fixture=True)
            try:
                future=concurrent.futures.Future()
                call.finish_phrase(first,NS(take=lambda: (future,2)),"")
                await asyncio.sleep(.005)
                future.set_result(second)
                await asyncio.sleep(.03)
                self.assertEqual([e[0] for e in events],[event])
                self.assertIn(value,events[0][1]["text"])
            finally:
                call.shutdown()

    async def test_interruption_wins_against_late_transcript(self):
        for reason in ("mute", "new", "shutdown"):
            events = []
            call = phone.Phone(1, lambda _, stage, turn, data: events.append(stage), lambda: None, fixture=True)
            future = concurrent.futures.Future()
            call.finish_phrase("帮我打开电脑上的计算器", NS(take=lambda: (future, 12)), "")
            await asyncio.sleep(0)
            if reason == "mute":
                call.mute(True)
                call.mute(False)
            elif reason == "new":
                call.start_phrase()
            else:
                call.shutdown()
            future.set_result("帮我打开电脑上的计算器")
            await asyncio.sleep(.03)
            self.assertNotIn("final", events)
            call.shutdown()

    async def test_new_turn_replaces_unconsumed_final(self):
        events = []
        call = phone.Phone(1, lambda _, stage, turn, data: events.append((stage, turn)), lambda: None, fixture=True)
        call.start_phrase()
        call.post("final", text="旧要求")
        call.start_phrase()
        call.post("final", text="新要求")
        await asyncio.sleep(.01)
        self.assertNotIn(("final", 1), events)
        self.assertIn(("final", 2), events)
        call.shutdown()

    async def test_close_one_device_and_verify(self):
        device = mumu.Instance("0", "test", True, True, 41, 13)
        inactive = replace(device, running=False, ready=False, pid=0, hwnd=0)
        with patch.object(mumu, "state", side_effect=[device, device, inactive]), patch.object(mumu, "cli", new_callable=AsyncMock) as cli:
            self.assertTrue(await mumu.close_device(device, Mock(), Mock(), grace=0))
            cli.assert_awaited_once_with("control", "-v", "0", "shutdown")
        with patch.object(mumu, "state", return_value=inactive), patch.object(mumu, "cli", new_callable=AsyncMock) as cli:
            self.assertFalse(await mumu.close_device(device, Mock(), Mock(), grace=0))
            cli.assert_not_awaited()

    async def test_changed_or_cancelled_device_receives_no_request(self):
        device = mumu.Instance("0", "test", True, True, 41, 13)
        for other in (replace(device, pid=93), replace(device, name="other"), replace(device, hwnd=56)):
            with patch.object(mumu, "state", side_effect=[device, other]), patch.object(mumu, "cli", new_callable=AsyncMock) as cli:
                with self.assertRaises(mumu.DeviceError):
                    await mumu.close_device(device, Mock(), Mock(), grace=0)
                cli.assert_not_awaited()
        with patch.object(mumu, "state", return_value=device), patch.object(mumu, "cli", new_callable=AsyncMock) as cli:
            check = Mock(side_effect=[None, None, asyncio.CancelledError()])
            with self.assertRaises(asyncio.CancelledError):
                await mumu.close_device(device, check, Mock(), grace=0)
            cli.assert_not_awaited()
