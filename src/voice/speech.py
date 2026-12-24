"""One-shot dictation, local pause and interruptible voice steering. PCM stays in RAM."""
import asyncio
import queue
import threading
import time
from contextlib import aclosing
from pathlib import Path
from freefall.audio import EnergyVAD, mic_chunks, rms_dbfs, read_wav
from live_asr import Recognizer
from freefall.safety import KillSwitch
from freefall.act.interrupt import UserInputMonitor
from steer import route, decision
from voicegate import VoiceGate


class LocalSTT:
    """Keep legacy dictation and the call path under the same privacy policy."""
    async def transcribe(self,pcm,rate):
        if rate!=16000:
            raise ValueError("Unsupported sample rate")
        return await asyncio.to_thread(lambda:Recognizer().feed(pcm,True))


async def collect(chunks, stop, update):
    vad=EnergyVAD(hangover_ms=1800, noise_escape_ms=2200, max_utterance_s=45, min_db=-49)
    audio=bytearray()
    voiced=False
    prev=-1
    async with aclosing(chunks):
        async for pcm,rate in chunks:
            if rate!=16000:
                raise ValueError("Unsupported microphone rate")
            audio.extend(pcm)
            duration=len(audio)/32000
            if int(duration*8)!=prev:
                prev=int(duration*8)
                update(duration,max(0,min(1,(rms_dbfs(pcm)+56)/48)))
            for event in vad.feed(pcm,emit_speech=False):
                if event.kind=="start":
                    voiced=True
                if event.kind=="end":
                    return event.pcm
            if stop.is_set() or duration>=45 or (duration>=8 and not voiced):
                break
    return bytes(audio) if voiced else b""


async def dictate(send,uid,stop,fixture=False,source=None,stt=None,recorded=None):
    def update(elapsed,level):
        send("voice",uid,stage="listening",seconds=round(elapsed,2),level=round(level,2))
    try:
        if fixture:
            update(.1,.5)
            while not stop.is_set():
                await asyncio.sleep(.01)
            send("voice",uid,stage="result",text="请改成蓝色",seconds=1.2)
            return
        async with asyncio.timeout(49):
            pcm=recorded if recorded is not None else await collect(source or mic_chunks(chunk_ms=40),stop,update)
        if not pcm:
            send("voice",uid,stage="error",text="没听清语音，未上传。可以重试或直接打字。")
            return
        send("voice",uid,stage="recognizing",seconds=round(len(pcm)/32000,2))
        engine=stt or LocalSTT()
        text=(await engine.transcribe(pcm,16000)).strip()
        if text:
            send("voice",uid,stage="result",text=text[:4000],seconds=round(len(pcm)/32000,2))
        else:
            send("voice",uid,stage="error",text="没有识别到文字，请重新说一次。")
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        detail="语音识别暂时失败，请检查网络或改用文字。" if "pcm" in locals() else "麦克风不可用，请检查输入设备和权限。"
        if "402" in str(exc):
            detail="语音识别余额不足，已停止。"
        send("voice",uid,stage="error",text=detail)


class Listen:
    """Opt-in barge-in. Trip the input gate from an audio thread, before network ASR."""
    quiet_frames=42
    def __init__(self,job,send,fixture=False,local_only=False):
        self.job,self.send,self.fixture=job,send,fixture
        self.local_only=local_only
        self.loop=asyncio.get_running_loop()
        self.ready=asyncio.Event()
        self.heard=threading.Event()
        self.stop=threading.Event()
        self.cancel=threading.Event()
        self.lost_audio=threading.Event()
        self.samples=queue.Queue(maxsize=100)
        self.uid=-job.id
        self.duration=0
        self.failure=""

    def replay_fixture(self):
        if not self.fixture:
            raise RuntimeError("Synthetic input is only allowed during offline tests")
        pcm,rate=read_wav(Path(__file__).parent/"qa"/"interrupt.wav")
        if rate!=16000:
            raise ValueError("Invalid fixture sample rate")
        for i in range(0,32000,640):
            self.samples.put_nowait(pcm[i:i+640])

    def available(self):
        self.ready.set()
        if not self.cancel.is_set() and not self.job.kill.stopped:
            self.send("watch",self.job.id,enabled=True)

    def interrupt(self):
        if self.cancel.is_set() and not self.local_only:
            return
        self.job.abort("paused","听到你说话，任务已暂停。")
        if not self.local_only:
            self.send("voice",self.uid,stage="listening",seconds=0.0,level=.5)

    def capture(self, vad):
        self.loop.call_soon_threadsafe(self.available)
        chunks=0
        last=time.monotonic()
        while not self.cancel.is_set():
            try:
                pcm=self.samples.get(timeout=.08)
            except queue.Empty:
                if not self.fixture and time.monotonic()-last>2.5:
                    raise RuntimeError("microphone stopped")
                if self.stop.is_set():
                    break
                continue
            last=time.monotonic()
            for event in vad.feed(pcm):
                if event=="start":
                    if self.cancel.is_set() or self.job.kill.stopped:
                        return None
                    self.heard.set()
                    self.job.kill.trigger("voice interrupt")
                    self.loop.call_soon_threadsafe(self.interrupt)
                    if self.local_only:
                        return None
                if event=="end":
                    return vad.finish()
            if self.heard.is_set():
                chunks+=1
                if chunks%6==0:
                    self.duration=chunks*.02
                    level=max(0,min(1,(rms_dbfs(pcm)+56)/48))
                    self.loop.call_soon_threadsafe(self.level,level)
                if self.stop.is_set():
                    break
        if self.cancel.is_set():
            return None
        return vad.finish()

    def level(self,value):
        self.send("voice",self.uid,stage="listening",seconds=self.duration,level=value)

    def read(self):
        vad=VoiceGate(self.quiet_frames)
        if self.cancel.is_set():
            return None
        if self.fixture:
            return self.capture(vad)
        import sounddevice as sd
        def cb(indata,frames,t,status):
            if status and status.input_overflow:
                self.lost_audio.set()
            try:
                self.samples.put_nowait(bytes(indata))
            except queue.Full:
                self.lost_audio.set()
        with sd.RawInputStream(samplerate=16000,channels=1,dtype="int16",blocksize=320,callback=cb):
            return self.capture(vad)

    async def deliver(self,audio):
        if self.heard.is_set() and not self.cancel.is_set() and not self.local_only:
            await dictate(self.send,self.uid,self.stop,self.fixture,recorded=audio)

    def fail(self):
        self.failure="无法监听语音，已暂停。请检查麦克风或关闭语音打断。"
        self.job.abort("paused",self.failure)
        if self.heard.is_set():
            self.send("voice",self.uid,stage="error",text=self.failure)

    async def run(self):
        reader=asyncio.create_task(asyncio.to_thread(self.read))
        try:
            audio=await asyncio.shield(reader)
            await self.deliver(audio)
        except Exception:
            self.fail()
        finally:
            self.cancel.set()
            self.ready.set()
            # Release the physical input device before handing it to the next request.
            if not reader.done():
                try:
                    await asyncio.wait_for(reader,1)
                except Exception:
                    pass
            while not self.samples.empty():
                try:
                    self.samples.get_nowait()
                except queue.Empty:
                    break


class Steering(Listen):
    """Keep the same mic open during ASR so 'wait ... use the other file' works
    across a natural pause. The UI owns the final task ID and mode checks.
    """
    reply_seconds=12
    # Each inference frame spans 32 ms. Keep listening through ASR as a hedge
    # against natural mid-sentence pauses, instead of adding more trailing silence.
    quiet_frames=32

    def __init__(self,job,send,fixture=False,*,mode="interrupt",uid=None,
                 options=(),answering=False,pinned=False,follow=True,stt=None):
        super().__init__(job,send,fixture)
        self.mode=mode
        if uid is not None:
            self.uid=uid
        self.options=tuple(options)
        self.answering=answering
        self.pinned=pinned
        self.follow=follow
        self.engine=stt
        self.answers=queue.SimpleQueue()
        self.escape=threading.Event()
        self.monitor=None

    def replay_fixture(self,text="请改成蓝色"):
        if not self.fixture:
            raise RuntimeError("Offline input only")
        self.answers.put(text)
        super().replay_fixture()
        # Follow one second of synthetic speech by real VAD end-of-speech silence.
        self.samples.put_nowait(bytes(48000))

    def emit(self,stage,**fields):
        def output():
            if not self.cancel.is_set():
                self.send("voice",self.uid,stage=stage,**fields)
        self.loop.call_soon_threadsafe(output)

    def protect_pause(self):
        # Job.finish removes its own ESC monitor while speech is being transcribed.
        if self.fixture or self.monitor or self.cancel.is_set():
            return
        self.monitor=UserInputMonitor(KillSwitch(),on_kill=self.escape.set).start()

    def begin(self):
        self.ready.set()
        if self.cancel.is_set():
            return
        if self.mode=="interrupt":
            self.send("watch",self.job.id,enabled=True)
        else:
            self.protect_pause()
            if self.mode=="reply":
                self.send("voice",self.uid,stage="follow",seconds=self.reply_seconds,question="")
            else:
                self.send("voice",self.uid,stage="listening",seconds=0.,level=0.)

    def interrupt(self):
        if self.cancel.is_set():
            return
        self.job.abort("paused","已按语音暂停，正在听新要求。")
        self.send("voice",self.uid,stage="listening",seconds=0.,level=.5)
        self.protect_pause()

    async def transcribe(self,audio):
        if self.fixture and self.engine is None:
            return self.answers.get_nowait()
        if self.engine is None:
            self.engine=LocalSTT()
        async with asyncio.timeout(20):
            return (await self.engine.transcribe(audio,16000)).strip()

    def capture(self,vad):
        self.loop.call_soon_threadsafe(self.begin)
        last=time.monotonic()
        deadline=last+self.reply_seconds if self.mode!="interrupt" else None
        future=None
        fragments=[]
        clips=[]
        questions=0
        voiced_at=level_at=0
        try:
            while not self.cancel.is_set():
                if self.escape.is_set():
                    return decision("stop")
                if self.lost_audio.is_set():
                    if self.mode=="interrupt" and not self.heard.is_set():
                        self.job.kill.trigger("speech buffer overflow")
                        raise RuntimeError("audio dropped before speech detection")
                    return decision("incomplete",question="语音有中断，请把新要求再说一遍。")
                try:
                    pcm=self.samples.get(timeout=.025)
                    last=time.monotonic()
                except queue.Empty:
                    pcm=None
                    if not self.fixture and time.monotonic()-last>2.5:
                        raise RuntimeError("audio unavailable")
                now=time.monotonic()
                if deadline and now>=deadline and not vad.started:
                    return decision("timeout")
                ended=False
                for event in vad.feed(pcm or b""):
                    if event=="start":
                        if self.cancel.is_set():
                            return None
                        if self.mode=="interrupt" and not self.heard.is_set():
                            if self.job.kill.stopped:
                                return None
                            self.heard.set()
                            self.job.kill.trigger("voice interrupt")
                            self.loop.call_soon_threadsafe(self.interrupt)
                        else:
                            self.heard.set()
                            self.emit("listening",seconds=0.,level=.5)
                        voiced_at=level_at=now
                        deadline=None
                    elif event=="end":
                        ended=True
                if vad.started and pcm and now-level_at>=.12:
                    level_at=now
                    self.emit("listening",seconds=round(now-voiced_at,2),
                              level=max(0,min(1,(rms_dbfs(pcm)+56)/48)))
                if self.stop.is_set() and not vad.started and not future:
                    return decision("pause")
                if vad.started and (ended or self.stop.is_set()):
                    self.stop.clear()
                    if len(vad.recording)>=45*32000 or len(clips)+len(fragments)>=3:
                        # Never run a truncated sentence or discard a correction on slow ASR.
                        return decision("incomplete",question="这段话没能完整识别，请再说一次。")
                    audio=vad.finish()
                    self.emit("recognizing",seconds=round(len(audio)/32000,2))
                    clips.append(audio)
                    vad=VoiceGate(self.quiet_frames)
                if clips and future is None:
                    future=asyncio.run_coroutine_threadsafe(self.transcribe(clips.pop(0)),self.loop)
                if not future or not future.done() or (not vad.started and vad.hits):
                    continue
                try:
                    text=future.result()
                except Exception:
                    return decision("error",question="语音识别暂时失败，已暂停。可以重试或直接打字。")
                future=None
                choice=route(text,options=self.options,answering=self.answering,pinned=self.pinned)
                if choice["action"] in {"stop","pause"}:
                    return choice
                if vad.started or clips:
                    # Already hearing a second phrase. Never launch a stale first instruction.
                    if choice["action"]=="submit":
                        fragments.append(text)
                    continue
                if fragments and choice["action"]=="submit" and not self.answering:
                    choice=route(" ".join(fragments+[text]),options=self.options,
                                 answering=self.answering,pinned=self.pinned)
                fragments.clear()
                if choice["action"] not in {"wait","ask"} or not self.follow or questions>=2:
                    return choice
                questions+=1
                deadline=time.monotonic()+self.reply_seconds
                self.emit("follow",seconds=self.reply_seconds,question=choice["question"])
        finally:
            if future:
                future.cancel()
        return None

    async def deliver(self,result):
        if result and not self.cancel.is_set():
            if self.escape.is_set():
                result=decision("stop")
            elif self.lost_audio.is_set() and result["action"] in {"resume","submit"}:
                result=decision("incomplete",question="没有听到完整要求，请再说一次。")
            self.send("voice",self.uid,stage="result",**result)

    def fail(self):
        self.failure="麦克风不可用，已暂停。请检查设备或直接打字。"
        if self.mode=="interrupt":
            self.job.abort("paused",self.failure)
            if not self.heard.is_set():
                return
        self.send("voice",self.uid,stage="error",text=self.failure)

    async def run(self):
        try:
            await super().run()
        finally:
            if self.monitor:
                self.monitor.stop()


async def check_mic(send,uid,fixture=False):
    """Use the real call pipeline without constructing a task or lasting history."""
    if fixture:
        send("mic_check",uid,stage="ready",text="现在说一句话试试。")
        await asyncio.sleep(.06)
        send("mic_check",uid,stage="passed",text="听到「停一下」。没有执行。")
        return
    from phone import Phone
    result=asyncio.get_running_loop().create_future()
    def observe(line,stage,turn,data):
        if result.done():
            return
        if stage=="ready":
            send("mic_check",uid,stage="ready",text="现在说一句话，只试听，不执行。")
        elif stage=="partial":
            send("mic_check",uid,stage="ready",text="听到「"+data["text"][-32:]+"」")
        elif stage=="final":
            result.set_result(("passed","听到「"+data["text"][:56]+"」。没有执行。"))
        elif stage in {"unclear","escape","error","reconnecting"}:
            result.set_result(("error","没有听清，请检查麦克风和系统权限。"))
    call=Phone(uid,observe,lambda:None)
    call.task=asyncio.create_task(call.serve())
    try:
        stage,answer=await asyncio.wait_for(result,12)
        send("mic_check",uid,stage=stage,text=answer)
    except TimeoutError:
        send("mic_check",uid,stage="timeout",text="没有听到人声，试试靠近麦克风。")
    finally:
        await call.close()
