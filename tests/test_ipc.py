"""Offline protocol tests staged by scripts/test.ps1."""
import json
import os
from pathlib import Path
import queue
import subprocess
import threading
import time
import unittest
from audio_assets import uses_audio


ROOT = Path(__file__).resolve().parents[1]
PYTHON = Path(__import__("sys").executable)
WORKER = ROOT / "panel" / "worker.py"


class WorkerProtocol(unittest.TestCase):
    """Only the synthetic, non-acting --fixture backend is exercised."""

    def setUp(self):
        env = {k: v for k, v in os.environ.items() if not k.upper().endswith("API_KEY")}
        self.worker = subprocess.Popen(
            [str(PYTHON), "-X", "utf8", str(WORKER), "--fixture"],
            cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, encoding="utf-8", bufsize=1,
        )
        self.addCleanup(self.cleanup_worker)
        self.lines = queue.Queue()
        self.errors = []
        self.history = []
        self.readers = []
        for stream, emit in (
            (self.worker.stdout, self.lines.put),
            (self.worker.stderr, self.errors.append),
        ):
            thread = threading.Thread(target=self.read_stream, args=(stream, emit), daemon=True)
            self.readers.append(thread)
            thread.start()
        self.expect("ready", timeout=20)

    def read_stream(self, stream, emit):
        try:
            for line in stream:
                emit(line)
        finally:
            if stream is self.worker.stdout:
                self.lines.put(None)

    def cleanup_worker(self):
        if self.worker.poll() is None:
            self.worker.kill()
            self.worker.wait(timeout=5)
        for reader in self.readers:
            reader.join(timeout=2)
        for stream in (self.worker.stdin, self.worker.stdout, self.worker.stderr):
            stream.close()

    def diagnostic(self):
        return f"recent events: {self.history[-10:]!r}\nstderr: {''.join(self.errors[-12:])}"

    def send(self, op, **fields):
        message = json.dumps(dict(op=op, **fields), ensure_ascii=False)
        self.worker.stdin.write(message + "\n")
        self.worker.stdin.flush()

    def expect(self, kind, task_id=None, timeout=6):
        """Read incrementally, permitting progress and fixture events in either order."""
        deadline = time.monotonic() + timeout
        observed = 0
        while True:
            while observed < len(self.history):
                event = self.history[observed]
                observed += 1
                if task_id is not None and event.get("id") != task_id:
                    continue
                if event.get("event") == kind:
                    return event
                if task_id is not None and event.get("event") == "end":
                    self.fail(f"task {task_id} ended before {kind}: {self.diagnostic()}")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self.fail(f"timeout waiting for {kind}({task_id}): {self.diagnostic()}")
            try:
                line = self.lines.get(timeout=remaining)
            except queue.Empty:
                self.fail(f"timeout waiting for {kind}({task_id}): {self.diagnostic()}")
            if line is None:
                self.fail(f"unexpected EOF waiting for {kind}({task_id}): {self.diagnostic()}")
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                self.fail(f"stdout must contain JSON lines only: {line!r}")
            self.assertIsInstance(event, dict)
            self.assertIn("event", event)
            self.history.append(event)
            if event["event"] == "error" or event.get("status") == "error":
                self.fail(self.diagnostic())

    def test_secret_in_input_is_not_forwarded_or_recalled(self):
        token = "sk-" + os.urandom(16).hex()
        self.send("run", id=42, text="这是我的密钥 " + token, live=False, fresh=True)
        reply = self.expect("end", 42)
        self.assertEqual(reply.get("status"), "stopped")
        self.assertIn("未发送", reply["text"])
        self.start_task(43, "继续检查模拟窗口", False)
        self.assertNotIn(token, str(self.history))

    def start_task(self, task_id, text, fresh):
        self.send("run", id=task_id, text=text, live=False, fresh=fresh)
        self.expect("started", task_id)
        request = self.expect("fixture", task_id)["text"]
        self.assertIn(text, request)
        self.assertTrue(self.expect("progress", task_id)["text"])
        return request

    def assert_exits(self):
        try:
            code = self.worker.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.fail(f"worker did not exit promptly: {self.diagnostic()}")
        for reader in self.readers:
            reader.join(timeout=2)
            self.assertFalse(reader.is_alive())
        self.assertEqual(code, 0, self.diagnostic())
        diagnostics = "".join(self.errors)
        for warning in ("Traceback (most recent call last)", "Task was destroyed", "was never awaited"):
            self.assertNotIn(warning, diagnostics)

    def test_question_stops_even_with_a_queued_click(self):
        self.start_task(1, "测试分支", fresh=True)
        event = self.expect("end", 1)
        self.assertEqual(event["status"], "asked")
        self.assertEqual(event["options"], ["草稿一", "草稿二"])
        self.assertFalse(any("点击" in e.get("text","") for e in self.history if e["event"]=="progress"))
        request = self.start_task(2, "草稿二", fresh=False)
        self.assertIn("打开哪个文件", request)
        self.assertIn("测试分支", request)
        self.expect("end", 2)
        self.send("quit")
        self.assert_exits()

    def call_event(self,stage,number=71,timeout=6):
        deadline=time.monotonic()+timeout
        while True:
            try:
                line=self.lines.get(timeout=max(0,deadline-time.monotonic()))
            except queue.Empty:
                self.fail(f"timeout waiting for {stage}: {self.diagnostic()}")
            if not line:
                self.fail(self.diagnostic())
            event=json.loads(line)
            self.history.append(event)
            if event.get("event")=="call" and event["id"]==number:
                if event["stage"]==stage:
                    return event
                self.assertNotEqual(event["stage"],"error",self.diagnostic())

    def test_call_stale_turn_and_closed_session_rejected(self):
        self.send("call_start",call=71,live=False)
        self.call_event("ready")
        for i in range(1,3):
            self.send("call_sample",call=71,text="指令"+str(i))
            self.assertEqual(self.call_event("final")["turn"],i)
        self.send("run",id=50,call=71,turn=1,text="旧语音",fresh=True,spoken=True)
        self.assertEqual(self.expect("end",50)["status"],"paused")
        self.send("run",id=51,call=71,turn=2,text="新指令",fresh=True,spoken=True)
        self.assertIn("新指令",self.expect("fixture",51)["text"])
        self.send("call_end",call=71)
        self.assertEqual(self.expect("end",51)["status"],"stopped")
        self.send("run",id=52,call=71,turn=2,text="迟到语音",fresh=True,spoken=True)
        self.assertEqual(self.expect("end",52)["status"],"paused")
        self.assertFalse(any(e["event"]=="started" and e["id"] in {50,52} for e in self.history))
        self.send("quit")
        self.assert_exits()

    def test_call_in_existing_task_and_two_mutes(self):
        self.start_task(61,"当前还在执行",True)
        self.send("call_start",call=71,live=False)
        self.call_event("ready")
        for _ in range(2):
            self.send("call_mute",call=71,muted=True)
            self.assertTrue(self.call_event("mute")["muted"])
            self.send("call_sample",call=71,text="不应响应")
            self.send("call_mute",call=71,muted=False)
            self.assertFalse(self.call_event("mute")["muted"])
            self.call_event("ready")
        self.assertFalse(any(e["event"]=="end" or e.get("stage")=="final" for e in self.history))
        self.send("call_sample",call=71,text="改成只读模式",partial="改成")
        self.assertEqual(self.call_event("partial")["text"],"改成")
        self.assertEqual(self.call_event("final")["turn"],1)
        self.assertEqual(self.expect("end",61)["status"],"paused")
        self.send("run",id=62,call=71,turn=1,text="改成只读模式",fresh=False,spoken=True)
        prompt=self.expect("fixture",62)["text"]
        self.assertIn("当前还在执行",prompt)
        self.assertIn("改成只读模式",prompt)
        self.send("quit")
        self.assert_exits()

    def test_stopping_question_revokes_spoken_ordinal(self):
        self.send("call_start",call=71,live=False)
        self.call_event("ready")
        self.send("run",id=81,call=71,text="打开悠悠模拟器",live=False,fresh=True)
        self.assertEqual(self.expect("end",81)["status"],"asked")
        self.send("stop",id=81)
        self.send("call_sample",call=71,text="第二个")
        self.assertEqual(self.call_event("final")["action"],"ask")
        self.send("call_sample",call=71,text="打开记事本")
        self.assertEqual(self.call_event("final")["action"],"submit")
        self.send("quit")
        self.assert_exits()

    @uses_audio("interrupt")
    def test_voice_stops_stream_before_recognition(self):
        self.send("run",id=1,text="保持上下文",live=False,fresh=True,handsfree=True)
        self.expect("watch",1)
        self.expect("fixture",1)
        t=time.monotonic()
        self.send("test_voice")
        self.assertEqual(self.expect("voice",-1)["stage"],"listening")
        self.assertEqual(self.expect("end",1)["status"],"paused")
        self.assertLess(time.monotonic()-t,1.0)
        self.send("mic_end",voice=-1)
        self.send("quit")
        self.assert_exits()

    def test_mic_button_pause_and_cancel(self):
        self.start_task(1,"正在执行的任务",True)
        self.send("mic",voice=4)
        self.assertEqual(self.expect("end",1)["status"],"paused")
        self.assertEqual(self.expect("voice",4)["stage"],"listening")
        self.send("mic_cancel",voice=4)
        text=self.start_task(2,"我用打字补充",False)
        self.assertIn("正在执行的任务",text)
        self.send("quit")
        self.assert_exits()

    def test_point_applies_to_one_submission_only(self):
        self.send("point",id=0)
        self.assertTrue(self.expect("point",0)["ok"])
        self.send("run",id=1,text="这里",fresh=True,live=False,pin=True)
        self.assertIn("标记点（500，500）",self.expect("fixture",1)["text"])
        self.send("run",id=2,text="下一个",fresh=False,live=False,pin=True)
        self.assertNotIn("标记点",self.expect("fixture",2)["text"])
        self.send("point",id=2)
        self.expect("point",2)
        self.send("unpoint")
        self.send("run",id=3,text="换一个",fresh=True,live=False,pin=True)
        self.assertNotIn("标记点",self.expect("fixture",3)["text"])
        self.send("quit")
        self.assert_exits()

    @uses_audio("interrupt")
    def test_repeat_local_barge_in_no_transcription(self):
        for i in range(1,6):
            self.send("run",id=i,text=f"第{i}次纠正",fresh=i==1,live=False,
                      handsfree=True,pauseOnly=True)
            self.expect("watch",i)
            self.expect("fixture",i)
            self.send("test_voice")
            event=self.expect("end",i)
            self.assertEqual(event["status"],"paused")
            self.assertIn("未上传",event["text"])
        self.start_task(6,"继续",False)
        self.assertFalse(any(e["event"]=="voice" for e in self.history))
        self.send("quit")
        self.assert_exits()

    @uses_audio("interrupt")
    def test_cancel_listening_does_not_leak_into_another_task(self):
        self.send("run",id=1,text="原任务",fresh=True,live=False,handsfree=True)
        self.expect("fixture",1)
        self.send("test_voice")
        self.expect("voice",-1)
        self.send("mic_cancel",voice=-1)
        self.expect("end",1)
        request=self.start_task(2,"再试一次",True)
        self.assertNotIn("原任务",request)
        self.assertFalse(any(e.get("stage")=="result" for e in self.history))
        self.send("quit")
        self.assert_exits()

    def test_pause_steer_replace_stop_and_quit(self):
        initial = '在画布写上 "测试 A&B"\n字体设为黑色'
        correction = "改成蓝色"
        replacement = "选第三项"
        self.start_task(1, initial, fresh=True)
        self.send("pause", id=1)
        self.assertEqual(self.expect("end", 1)["status"], "paused")
        second = self.start_task(2, correction, fresh=False)
        self.assertIn("测试 A&B", second)
        self.assertIn("字体设为黑色", second)
        # The second fixture stream is still running when the next command arrives.
        third = self.start_task(3, replacement, fresh=False)
        self.assertIn("测试 A&B", third)
        self.assertIn(correction, third)
        self.send("stop", id=3)
        self.assertEqual(self.expect("end", 3)["status"], "stopped")
        new = self.start_task(4, "打开计算器", fresh=True)
        for old in ("测试 A&B", "字体设为黑色", correction, replacement):
            self.assertNotIn(old, new)
        self.send("quit")
        self.assert_exits()

    def test_eof_during_active_stream(self):
        self.start_task(1, "请标出搜索框", fresh=True)
        self.worker.stdin.close()
        self.assert_exits()


if __name__ == "__main__":
    unittest.main(verbosity=2)
