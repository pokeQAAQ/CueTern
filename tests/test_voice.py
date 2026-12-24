"""Replays synthetic audio and non-speech signals. Never opens a microphone."""
import asyncio
from pathlib import Path
import time
import unittest
from audio_assets import uses_audio
from unittest.mock import AsyncMock, patch
from freefall.audio import read_wav
from freefall.safety import KillSwitch
from speech import Listen
from voicegate import model, VoiceGate


def sample():
    pcm, rate = read_wav(Path(__file__).parent / "qa" / "interrupt.wav")
    assert rate == 16000
    return pcm


class Audio(unittest.TestCase):
    def test_noise(self):
        np, _ = model()
        size = 16000 * 8
        rng = np.random.default_rng(12443)
        t = np.arange(size) / 16000
        white = rng.normal(0, 1320, size)
        fan = 3000*np.sin(2*np.pi*120*t)+600*np.sin(2*np.pi*240*t)+white*.45
        keys = np.zeros(size)
        for i in range(1500, size-1000, 2600):
            keys[i:i+1000] = rng.normal(0, 9000, 1000)*np.exp(-np.arange(1000)/140)
        for name, noise in (("hum", fan), ("white", white), ("keys", keys),
                            ("mixed", keys+fan), ("tone", 8000*np.sin(2*np.pi*440*t))):
            with self.subTest(name=name):
                gate = VoiceGate()
                self.assertEqual(list(gate.feed(noise.clip(-32767,32767).astype("<i2").tobytes())), [])
                self.assertEqual(gate.finish(), b"")
                self.assertLessEqual(len(gate.recent), 11)

    @uses_audio("interrupt")
    def test_soft_voice_and_silence(self):
        np, _ = model()
        audio = np.frombuffer(sample(), dtype="<i2")
        for level in (1, .35, .1, .04, .02):
            with self.subTest(level=level):
                gate = VoiceGate()
                self.assertEqual(list(gate.feed(bytes(16000))), [])
                speech = (level*audio).astype("<i2").tobytes()
                self.assertEqual(list(gate.feed(speech+bytes(64000))), ["start", "end"])
                self.assertTrue(gate.finish())


class Interrupt(unittest.IsolatedAsyncioTestCase):
    @uses_audio("interrupt")
    async def test_actual_audio_interrupt_during_blocked_planner(self):
        class RunningJob:
            id = 2
            def __init__(self):
                self.kill = KillSwitch()
                self.aborted = False
            def abort(self, status, reason):
                self.aborted = status == "paused"
        job = RunningJob()
        events = []
        watcher = Listen(job, lambda event,*a,**kw:events.append(event), local_only=True)
        detector = await asyncio.to_thread(VoiceGate)
        audio = sample()
        def feed():
            watcher.samples.put_nowait(audio[:32000])
            return watcher.capture(detector)
        with patch.object(watcher, "read", feed), patch("speech.dictate", new_callable=AsyncMock) as asr:
            task = asyncio.create_task(watcher.run())
            await asyncio.wait_for(watcher.ready.wait(), 3)
            # Simulate a busy automation thread. The physical input guard must still trip.
            deadline = time.monotonic()+1
            while not job.kill.stopped and time.monotonic()<deadline:
                time.sleep(.002)
            self.assertTrue(job.kill.stopped)
            await asyncio.wait_for(task, 2)
            self.assertTrue(job.aborted)
            self.assertNotIn("voice", events)
            asr.assert_not_awaited()

    async def test_fail_closed_if_microphone_disappears(self):
        class RunningJob:
            id = 1
            kill = KillSwitch()
            reason = None
            def abort(self, status, reason):
                self.reason = status
                self.kill.trigger(reason)
        job = RunningJob()
        watcher = Listen(job, lambda *a,**kw:None)
        with patch.object(watcher, "read", side_effect=OSError("no input device")):
            await watcher.run()
        self.assertEqual(job.reason,"paused")
        self.assertTrue(job.kill.stopped and watcher.ready.is_set())
        self.assertTrue(watcher.failure)


if __name__ == "__main__":
    unittest.main(verbosity=2)
