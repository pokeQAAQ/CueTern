"""Audio input for the isolated WPF integration test. Never open a device."""
import asyncio
from pathlib import Path

from freefall.audio import read_wav
from phone import Phone


class FixtureAudio(Phone):
    # Only synthetic speech created for the test, no paths from inbound messages.
    files={"simulation","callqa","calltest","gg","testzh","launcher","firststep"}

    def __init__(self,*args,**kw):
        super().__init__(*args,**kw)
        if not self.fixture:
            raise ValueError("Only for --fixture")
        self.samples_queued=asyncio.Queue()

    async def feed(self):
        while not self.closed.is_set():
            try:
                name=await asyncio.wait_for(self.samples_queued.get(),.15)
            except asyncio.TimeoutError:
                self.callback(bytes(640),320,None,None)
                continue
            assert name in self.files
            pcm,rate=read_wav(Path(__file__).parent/"qa"/(name+".wav"))
            assert rate==16000
            sequence=bytes(8320)+pcm+bytes(38400)
            for offset in range(0,len(sequence),640):
                while self.samples.qsize()>=26 and not self.closed.is_set():
                    await asyncio.sleep(.003)
                if self.closed.is_set():
                    return
                self.callback(sequence[offset:offset+640].ljust(640,b"\0"),320,None,None)

    def run(self):
        self.capture(self.recognizer())

    async def serve(self):
        pump=asyncio.create_task(self.feed())
        try:
            await super().serve()
        finally:
            pump.cancel()
            await asyncio.gather(pump,return_exceptions=True)
