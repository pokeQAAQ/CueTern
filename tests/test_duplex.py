"""Generated speech mixed in memory. Speakers and microphones stay closed."""
import asyncio
import time
import unittest
from audio_assets import uses_audio

from bench_echo import measure, mixture, PROMPT
from duplex import Echo, Talkback, synthesize
from live_asr import Recognizer
from phone import Phone, interpret


class EchoTests(unittest.TestCase):
    @uses_audio("callqa")
    def test_playback_and_double_talk(self):
        pcm=synthesize(PROMPT)
        for delay in (48,135,220):
            with self.subTest(delay=delay):
                quiet=measure(pcm,PROMPT,"",delay)
                self.assertEqual(quiet["starts"],[],quiet)
                self.assertEqual(quiet["accepted"],[],quiet)
                overlap=measure(pcm,PROMPT,"callqa",delay)
                self.assertEqual(len(overlap["accepted"]),1,overlap)
                self.assertEqual(interpret(overlap["accepted"][0],options=("甲","乙"))["text"],"我选第2项")


class DuplexTests(unittest.IsolatedAsyncioTestCase):
    @uses_audio("callqa")
    async def test_conversation_receiver_keeps_listening_during_speech(self):
        events=[]
        received=asyncio.Event()
        def emit(line,stage,turn,data):
            events.append((stage,data))
            if stage in ("final","unclear","echo"):
                received.set()
        call=Phone(1,emit,lambda:None,fixture=True)
        call.prompt=Talkback(call,4,PROMPT)
        prompt=await asyncio.to_thread(synthesize,PROMPT)
        call.prompt.echo=await asyncio.to_thread(Echo,prompt)
        call.prompt.echo.attach(0)
        decoder=await asyncio.to_thread(Recognizer)
        reader=asyncio.create_task(asyncio.to_thread(call.capture,decoder))
        try:
            delay=135
            stream=mixture(prompt,"callqa",delay)
            until=time.monotonic()+8
            cut=False
            for i in range(0,len(stream),640):
                if call.prompt.cancelled.is_set() and not cut:
                    # Match speaker cancellation in response to detected speech.
                    stream=mixture(prompt[:i],"callqa",delay)
                    cut=True
                if i>=len(stream) or received.is_set():
                    break
                call.callback(stream[i:i+640].ljust(640,b"\0"),320,None,None)
                while call.samples.qsize()>4:
                    self.assertLess(time.monotonic(),until)
                    await asyncio.sleep(.002)
            await asyncio.wait_for(received.wait(),3)
            self.assertTrue(cut)
            self.assertEqual([s for s,d in events if s in ("start","final","echo","unclear")],["start","final"])
            self.assertIn("二",events[-1][1]["text"])
            self.assertTrue(call.ready)
            self.assertFalse(call.closed.is_set())
        finally:
            call.shutdown()
            await reader

if __name__=="__main__":
    unittest.main()
