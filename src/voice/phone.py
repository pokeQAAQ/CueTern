"""An explicit microphone session that outlives individual planner jobs."""
import asyncio
import queue
import re
import threading
import time
from freefall.act.interrupt import UserInputMonitor
from freefall.audio import rms_dbfs
from freefall.safety import KillSwitch
from live_asr import Recognizer, normalize
from voicegate import VoiceGate
from launch import app_request
from steer import key, route, decision
from intents import command
from duplex import Talkback, is_own_voice
from microphone import capture_stream
import proofread


def trailing_silence(text):
    """Silero frames of 32 ms. Let a person finish corrections and conjunctions."""
    plain=key(text)
    if re.search(r"(再帮我|等一下我|接下来|把|选择|切换到|在|帮我先|准备|跟着|点那个|就是|改一下|等我|后再|并且|先去|如果|等到|我想要|我觉得|不对是|先打开|别急|等等我|但是要|我还没说完|只需要|搜索|搜一下|还有一个|然后再|到时候|等会儿)$",plain):
        return 36
    if re.search(r"(?:错[了啦]?|不对|不是这个|不是那个|等一下|等下|稍等|你先|停一下|先别|我是说|我要的是|我说的是|请你|帮我|然后|接着|或者|改成|换成|换到|改为|说完|但是|最后|还有|帮我把|在里面|输入|写入|打开|启动|不要|别再|继续把|请把|第一步|第二步)$",plain):
        return 34
    if re.fullmatch(r"(?:停止|暂停|挂断|静音|取消任务|停止任务|继续|第?[一二两三四五六七八九十\d]+[个项]?|stop|pause|resume)",plain):
        return 9
    request=app_request(text)
    if request and not request[1]:
        return 12
    if re.fullmatch(r"(?:请|麻烦你|你|就|我想|帮我|给我|我)?(?:切到前台|你自己处理|自己处理|我点好了|继续执行|收起侧栏|展开侧栏|等一等|重试|换个办法|上面那个|下面那个|左边那个|右边那个|没听清|再说一遍)",plain):
        return 11
    if len(plain)>18 or re.search(r"(?:然后|接着|最后|第一步|不要|改成|不是|打开错了)",plain):
        return 17
    return 14


def interpret(text,*,options=(),answering=False,pinned=False,assisting=False):
    text=normalize(text)
    control=re.sub(r"^(?:请你|请|帮我|给我|先|现在)*","",key(text))
    control=re.sub("[吧啊啦了]+$","",control)
    control=re.sub(r"(?<=展开)(?:测栏|侧蓝|测蓝|车栏|侧兰)$","侧栏",control)
    control=re.sub(r"(?<=收起)(?:测栏|侧蓝|测蓝|车栏|侧兰)$","侧栏",control)
    if control in {"挂断","挂断吧","挂断电话","挂断通话","结束通话","关闭麦克风","别再听","退出通话","关闭语音","结束语音通话","我要挂","断开通话","挂","挂电话","挂掉电话","挂掉","退出语音通话","关掉麦克风","结束这次通话","hangup"}:
        return decision("hangup")
    if control.removesuffix("一下") in {"静音","麦克风静音","通话静音","关闭话筒","静音麦克风","mute"}:
        return decision("mute")
    # A real pending decision is consumed in worker.on_phone before this
    # router. A late confirmation alone never creates an independent task.
    if re.fullmatch(r"(?:确认|确定)(?:这一步|删除|清空|安装|卸载|支付|付款|购买|发送|提交|授权|重置|同意|登录|消耗|发布|关闭|覆盖|签名|转账)",control):
        return decision("ask",question="没有在等这项确认。你想做什么？")
    if re.fullmatch(r"(?:你|现在|目前|当前|请|告诉我|跟我说说|说一下|说说|汇报一下|看看|查询|查一下)*(?:任务进度|进度|进展|做到哪一步|做到了哪一步|做到哪|进度怎么样|进行到哪一步|还剩几步|完成几步|完成了几步|做了几步|做完了吗)(?:了|啦|呢|啊|怎么样|了吗|了没)?",control):
        return decision("brief","progress")
    if answering and re.fullmatch(
            r"(?:你|麻烦你|能不能)?(?:(?:把)?(?:选项|问题|刚才的问题|刚才的选项)?(?:重新|再|重复)(?:说|念|读|讲|播报)?(?:一遍|一次|一下)?|有什么选项|有哪些选项|选项是什么|你刚才说什么|你刚才问什么|没听清|我没听清)",control):
        return decision("repeat",text)
    for action,names in (
        ("fold",{"收起侧边栏","收起侧栏","收起悬浮窗","缩小悬浮窗","你收起来","先收起来","收起面板","收起来"}),
        ("expand",{"展开侧边栏","展开侧栏","展开悬浮窗","显示悬浮窗","展开面板","打开侧栏"}),
        ("left",{"侧栏靠左","侧栏移到左边","悬浮窗移到左边","你移到左边","你去左边"}),
        ("right",{"侧栏靠右","侧栏移到右边","悬浮窗移到右边","你移到右边","你去右边"}),
        ("clear",{"开始新任务","新建任务","开个新任务","换个新任务","重新开始一个任务"})):
        if control in names:
            return decision(action,text)
    if assisting:
        mode=command(text)
        if mode=="manual":
            return decision("manual",text)
        if mode in {"handled","continue","retry"}:
            return decision("submit",text)
        if options and tuple(options)==("换个办法","我点好了，继续"):
            if re.fullmatch(r"(?:我选|选择|选)?第?[一1](?:个|项)?",control):
                return decision("submit","换个办法")
            if re.fullmatch(r"(?:我选|选择|选)?第?[二两2](?:个|项)?",control):
                return decision("submit","我点好了，继续")
    elif command(text)=="manual":
        return decision("pause",text)
    if not answering and not options and re.fullmatch(r"(?:选|我选)?第[一二两三四五六七八九十\d]+[个项]?",control):
        return decision("ask",question="你要选哪个列表里的项目？")
    return route(text,options=options,answering=answering,pinned=pinned)


class Phone:
    """The audio thread can stop input even while the event loop is posting keys.
    Inference only runs for speech. Neither the file system nor the network gets audio.
    """
    def __init__(self,uid,emit,current,*,fixture=False,recognizer=Recognizer):
        self.id=uid
        self.emit=emit
        self.current=current
        self.fixture=fixture
        self.recognizer=recognizer
        self.loop=asyncio.get_running_loop()
        self.closed=threading.Event()
        self.muted=threading.Event()
        self.lost=threading.Event()
        self.samples=queue.Queue(maxsize=256)
        self.frames=0
        self.prompt=None
        self.prompt_tasks=set()
        self.turn=self.revision=0
        self.speaking=False
        self.ready=False
        self.pending=None
        self.lead_turn=0
        self.task=None
        self.monitor=None
        self.stream_kind=""
        self.review_enabled=recognizer is Recognizer

    def post(self,stage,**details):
        rev,turn=self.revision,self.turn
        def deliver():
            if stage in {"partial","final","unclear","echo","lead"} and turn!=self.turn:
                return
            if not self.closed.is_set() and rev==self.revision:
                self.emit(self,stage,turn,details)
        self.loop.call_soon_threadsafe(deliver)

    def stop_job(self,reason):
        job=self.current()
        if job and job.task and not job.task.done():
            if reason=="call interruption" and getattr(job,"answer",None) is not None and not job.answer.done():
                # The only executor is already blocked waiting for this reply.
                # No action can leave until a full, matching utterance arrives.
                return
            job.kill.trigger(reason)

    def shutdown(self):
        self.closed.set()
        self.cancel_prompt()
        self.speaking=self.ready=False
        self.revision+=1

    def escape(self):
        self.stop_job("double escape during call")
        self.shutdown()
        self.loop.call_soon_threadsafe(self.emit,self,"escape",self.turn,{})

    def reset_audio(self):
        self.cancel_prompt()
        self.revision+=1
        self.speaking=False
        self.lost.clear()
        while not self.samples.empty():
            try:
                self.samples.get_nowait()
            except queue.Empty:
                break

    def mute(self,value):
        if value:
            self.muted.set()
            self.ready=False
        self.reset_audio()
        if not value:
            self.muted.clear()
            if self.fixture:
                self.ready=True

    def cancel_prompt(self):
        if self.prompt:
            self.prompt.cancel()

    def say(self,serial,text):
        if self.closed.is_set() or self.muted.is_set() or self.speaking or not self.ready:
            self.post("read_done",serial=serial,ok=False)
            return
        self.cancel_prompt()
        self.prompt=Talkback(self,serial,text)
        task=asyncio.create_task(self.prompt.run())
        self.prompt_tasks.add(task)
        task.add_done_callback(self.prompt_tasks.discard)

    def callback(self,indata,frames,at,status):
        if self.closed.is_set() or self.muted.is_set():
            return
        if status and status.input_overflow:
            self.lost.set()
        try:
            position=self.frames
            self.frames+=frames
            self.samples.put_nowait((self.revision,position,bytes(indata)))
        except queue.Full:
            self.lost.set()

    def start_phrase(self):
        if self.muted.is_set() or self.closed.is_set():
            return
        self.turn+=1
        self.speaking=True
        self.cancel_prompt()
        self.stop_job("call interruption")
        self.post("start")

    def fixture_say(self,text,partial=None):
        if not self.fixture or not self.ready or self.muted.is_set() or self.closed.is_set():
            return
        self.start_phrase()
        if partial:
            self.post("partial",text=partial,level=.72)
        self.speaking=False
        self.post("final",text=text)

    def finish_phrase(self,text,phrase,overlap):
        """The capture thread stays free to stop a job while review finishes."""
        rev,turn=self.revision,self.turn
        other,length=phrase.take()
        if overlap and (not text or is_own_voice(text,overlap)):
            self.post("echo")
            return
        if not text or self.lost.is_set():
            self.post("unclear",text="没听到完整要求，可以再说一遍吗？")
            return
        if not other:
            self.post("final",text=text,review="stream")
            return
        async def decide():
            value=""
            try:
                # Wait only for longer utterances, bounded by the latest turn.
                if other.done():
                    value=other.result()
                elif len(key(text))>6:
                    value=await asyncio.wait_for(asyncio.wrap_future(other),min(.32,.018*length))
            except (Exception,asyncio.CancelledError):
                pass
            if (rev!=self.revision or turn!=self.turn or self.closed.is_set()
                    or self.muted.is_set() or self.lost.is_set() or self.speaking):
                return
            best,reason=proofread.reconcile(text,value)
            if not best:
                self.emit(self,"unclear",turn,dict(text="没听清是要执行还是不要，请再说一次。"))
            elif overlap and is_own_voice(best,overlap):
                self.emit(self,"echo",turn,{})
            else:
                self.emit(self,"final",turn,dict(text=best,review=reason))
        self.loop.call_soon_threadsafe(lambda:asyncio.create_task(decide()))

    def capture(self,decoder=None):
        rev=self.revision
        vad=VoiceGate(quiet_frames=24)
        last=level_at=time.monotonic()
        previous=lead=""
        overlap=""
        sent_lead=False
        phrase=proofread.Phrase()
        if self.review_enabled:
            proofread.warm()
        if decoder is None:
            # Buffer the first syllables even if the user beats model warmup.
            decoder=self.recognizer()
        if self.closed.is_set() or self.muted.is_set():
            return
        self.ready=True
        self.post("ready",device=self.stream_kind)
        last=time.monotonic()
        while not self.closed.is_set() and not self.muted.is_set():
            if rev!=self.revision:
                phrase.clear()
                rev=self.revision
                vad=VoiceGate(quiet_frames=24)
                decoder.reset()
                if not self.ready and not self.muted.is_set():
                    self.ready=True
                    self.post("ready")
                last=time.monotonic()
            try:
                source,position,pcm=self.samples.get(timeout=.045)
            except queue.Empty:
                if time.monotonic()-last>3:
                    raise RuntimeError("microphone disconnected")
                continue
            if source!=rev or rev!=self.revision:
                continue
            last=time.monotonic()
            if self.lost.is_set():
                raise RuntimeError("audio buffer lost")
            prompt=self.prompt
            echo=prompt.echo if prompt else None
            reverse=bool(echo and echo.active(position))
            if echo and (reverse or echo.pending):
                pcm=echo.feed(position,pcm)
            ending=False
            for event in vad.feed(pcm):
                if event=="start":
                    if self.closed.is_set() or self.muted.is_set() or rev!=self.revision:
                        break
                    overlap=prompt.text if reverse else ""
                    phrase.clear()
                    phrase=proofread.Phrase()
                    self.start_phrase()
                    previous=lead=""
                    sent_lead=False
                elif event=="end":
                    ending=True
            if not vad.started or self.closed.is_set() or rev!=self.revision:
                continue
            if last-level_at>=.09:
                level_at=last
                self.post("level",level=min(1,max(0,(rms_dbfs(pcm)+56)/48)))
            if not vad.recording and not ending:
                continue
            # Feed each 32 ms frame, independently of the 20 ms device block.
            more=bytes(vad.recording)
            vad.recording.clear()
            if self.review_enabled:
                phrase.push(more,vad.quiet)
            text=decoder.feed(more,final=ending)
            if rev!=self.revision or self.closed.is_set() or self.muted.is_set():
                continue
            if text and not ending:
                if text!=previous:
                    previous=text
                    vad.quiet_frames=trailing_silence(text)
                    if not overlap or not is_own_voice(text,overlap):
                        self.post("partial",text=text)
                candidate=app_request(text,early=True)
                if not overlap and candidate and lead==candidate[0] and not sent_lead:
                    sent_lead=True
                    self.post("lead",name=lead)
                lead=candidate[0] if candidate else ""
            if ending:
                self.speaking=False
                self.finish_phrase(text,phrase,overlap)
                decoder.reset()
                vad=VoiceGate(quiet_frames=24)

    def run(self):
        if self.fixture:
            self.ready=True
            self.post("ready")
            self.closed.wait()
            return
        import sounddevice as sd
        failures=0
        skip=set()
        while not self.closed.is_set():
            if self.muted.is_set():
                self.closed.wait(.05)
                continue
            started=time.monotonic()
            self.stream_kind=""
            try:
                with capture_stream(sd,self.callback,skip=skip) as kind:
                    self.stream_kind=kind
                    self.capture()
                failures=0
                skip.clear()
            except (RuntimeError,sd.PortAudioError,OSError):
                if self.closed.is_set() or self.muted.is_set():
                    continue
                if time.monotonic()-started>20:
                    failures=0
                    skip.clear()
                self.stop_job("voice input unavailable")
                self.ready=False
                self.reset_audio()
                failures+=1
                if failures>3:
                    raise
                if self.stream_kind:
                    skip.add(self.stream_kind)
                    if len(skip)==3:
                        skip.clear()
                self.post("reconnecting",text="麦克风暂时断开，正在重连…")
                self.closed.wait(.35*failures)

    async def serve(self):
        try:
            if not self.fixture:
                self.monitor=UserInputMonitor(KillSwitch(),on_kill=self.escape).start()
                if self.monitor.error:
                    raise RuntimeError("Emergency key monitoring unavailable")
            await asyncio.to_thread(self.run)
        except Exception as exc:
            if not self.closed.is_set():
                self.stop_job("voice input unavailable")
                self.emit(self,"error",self.turn,dict(text="通话已断开，任务已暂停。请检查麦克风权限和本机识别组件。",reason=type(exc).__name__))
        finally:
            if self.monitor:
                self.monitor.stop()
            self.shutdown()

    async def close(self):
        self.shutdown()
        if self.task and self.task is not asyncio.current_task():
            await asyncio.gather(self.task,return_exceptions=True)
        if self.prompt_tasks:
            await asyncio.gather(*self.prompt_tasks,return_exceptions=True)
        self.reset_audio()
