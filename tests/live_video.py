"""Private, event-driven recording for the opt-in skirmish benchmark only.

Only the CDP session created by this headless test is eligible. Frames never
leave the computer. No audio, desktop, intermediate image files, or page script.
"""
import asyncio
import base64
import contextlib
import json
import os
import shutil
import subprocess
import time

from web_session import WebError


FPS=24


class Cast:
    def __init__(self,directory,event):
        self.event=event
        self.path=directory/"pending.mp4"
        self.final=directory/"victory.mp4"
        self.proc=None
        self.browser=None
        self.target=self.session=""
        self.pump=None
        self.count=self.received=0
        self.acks=set()
        self.halt=False
        self.previous=None
        self.start=self.last=0.
        self.times=[]
        self.queue=asyncio.Queue(36)
        self.ffmpeg=shutil.which("ffmpeg")
        self.probe=shutil.which("ffprobe")
        if not self.ffmpeg or not self.probe:
            raise RuntimeError("Local ffmpeg and ffprobe are required for recording")

    async def open(self,b):
        if not (b.headless and b.silent and b.incognito and b.pipe and b.target and b.session
                and not b.navigation and not self.browser):
            raise ValueError("Recording requires a fresh, muted, private headless browser")
        self.browser,self.target,self.session=b,b.target,b.session
        self.proc=await asyncio.create_subprocess_exec(
            self.ffmpeg,"-n","-loglevel","error","-nostdin","-threads","2",
            "-f","mjpeg","-framerate",str(FPS),"-i","pipe:0","-an","-vf",
            "scale=1360:840:force_original_aspect_ratio=decrease,pad=1360:840:(ow-iw)/2:(oh-ih)/2,setsar=1",
            "-c:v","libx264","-threads","4","-pix_fmt","yuv420p","-crf","19",
            "-preset","veryfast","-movflags","+faststart",os.fspath(self.path),
            stdin=asyncio.subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        self.pump=asyncio.create_task(self.encode())
        b.pipe.on_cast=self.frame
        self.start=time.monotonic()
        await b.call("Page.startScreencast",format="jpeg",quality=86,maxWidth=1360,maxHeight=840,everyNthFrame=1)
        self.event("recording",fps=FPS,audio=False)

    async def ack(self,number):
        # Acknowledge at display cadence. Chromium can otherwise produce
        # hundreds of redundant JPEG events per second on high-refresh PCs.
        await asyncio.sleep(.042)
        with contextlib.suppress(RuntimeError,OSError,WebError):
            if pipe:=self.browser.pipe:
                await pipe.send("Page.screencastFrameAck",dict(sessionId=number),self.session,3)

    def frame(self,reply):
        b=self.browser
        if (self.halt or reply.get("sessionId")!=self.session or b.target!=self.target or
                b.session!=self.session or not b.pipe):
            return
        params=reply["params"]
        task=asyncio.create_task(self.ack(params["sessionId"]))
        self.acks.add(task)
        task.add_done_callback(self.acks.discard)
        self.received+=1
        stamp=time.monotonic()-self.start
        self.last=stamp
        if self.queue.full():
            self.queue.get_nowait()
        self.queue.put_nowait((stamp,params["data"]))

    async def encode(self):
        # Reproduce wall-clock time even while the client is waiting for a map.
        while True:
            stamp,packet=await self.queue.get()
            jpeg=base64.b64decode(packet) if packet else None
            current=self.previous or jpeg
            while current and self.count<round(stamp*FPS):
                self.proc.stdin.write(current)
                await self.proc.stdin.drain()
                self.count+=1
            if not jpeg:
                break
            self.previous=jpeg

    def note(self,kind):
        if self.start:
            delta=round(time.monotonic()-self.start,2)
            self.times.append((kind,delta,self.received))
            self.event("record_at",stage=kind,seconds=delta,frames=self.received,
                       lag=round(delta-self.count/FPS,2))

    def verify(self):
        output=subprocess.check_output([self.probe,"-v","error","-show_entries",
            "stream=codec_name,width,height,nb_frames,duration","-of","json",os.fspath(self.path)],
            timeout=15,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        streams=json.loads(output)["streams"]
        if len(streams)!=1:
            return False
        video=streams[0]
        markers={k:f for k,t,f in self.times}
        return (video["codec_name"]=="h264" and video["width"]==1360 and video["height"]==840 and
                int(video["nb_frames"])==self.count and abs(float(video["duration"])-self.count/FPS)<.2 and
                0<markers.get("result_link",0)<markers.get("start",0)<markers.get("result",0) and
                self.received>markers["result"] and self.last>=self.count/FPS-10)

    async def close(self,won):
        self.halt=True
        kept=False
        try:
            if not self.proc:
                return False
            b=self.browser
            if b.pipe:
                b.pipe.on_cast=None
                if b.session==self.session:
                    with contextlib.suppress(RuntimeError,OSError,WebError):
                        await b.call("Page.stopScreencast",timeout=2)
            if self.acks:
                await asyncio.gather(*list(self.acks),return_exceptions=True)
            if won and self.pump:
                async with asyncio.timeout(45):
                    if self.pump.done():
                        await self.pump
                    await self.queue.put((time.monotonic()-self.start,None))
                    await self.pump
                    self.proc.stdin.close()
                    if await self.proc.wait()==0 and await asyncio.to_thread(self.verify):
                        self.path.replace(self.final)
                        kept=True
            return kept
        finally:
            if self.pump:
                self.pump.cancel()
                await asyncio.gather(self.pump,return_exceptions=True)
            if self.proc and self.proc.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    self.proc.kill()
                await self.proc.wait()
            self.path.unlink(missing_ok=True)
            self.event("record_end",kept=kept,frames=self.count,received=self.received,
                       seconds=round(self.count/FPS,2))
