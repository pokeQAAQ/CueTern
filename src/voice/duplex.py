"""Private, in-memory Windows prompt playback with a far-end echo reference."""
import asyncio
from difflib import SequenceMatcher
from pathlib import Path
import re
import threading
import subprocess
import sys
from live_asr import libraries
from steer import key

HERE=Path(__file__).resolve().parent
MODEL=HERE/"models"/"localvqe-v1.4-aec-200K-f32.gguf"


def engine_path():
    # LocalVQE 0.6.3 passes paths to a narrow native fopen. Both the normal
    # launcher and the installer set cwd to the app root. Keep a verified
    # relative path there so a Unicode user name is never passed to fopen.
    try:
        return MODEL.relative_to(Path.cwd().resolve())
    except ValueError:
        return MODEL
RATE=16000
HOP=256
SPOKEN_OPTIONS=frozenset({
    "新窗口","当前窗口","新建窗口","新标签页","当前标签页","新建标签页","另开标签页","原窗口",
    "只读","只读预览","仅预览","预览","编辑","编辑文档","查看","查看详情","阅读模式","普通模式",
    "列表","网格","图标","详细信息","浅色","深色","跟随系统","中文","英文","简体中文","繁体中文",
    "春季","夏季","秋季","冬季","今天","明天","昨天","本周","上周","下周","本月","上月","下月",
    "继续等待","再等一会儿","再检查一次","重新检查当前屏幕并继续","我先手动操作","换个办法","我点好了，继续",
    "上一个","下一个","第一个","第二个","第三个","前一个","后一个","桌面","下载目录","文档目录",
    "按时间","按名称","按大小","升序","降序","本机","浏览器","应用内","个人","团队","草稿一","草稿二"})


def cue(question,choices):
    """Read local prompts only. Never speak arbitrary text copied from the screen."""
    if choices and all(name in ("MuMu模拟器","UU加速器","UU远程") for name in choices):
        return "你想用哪个应用？"+"，".join(choices)+"？"
    if choices and all(name in ("Edge","Chrome","Firefox") for name in choices):
        return "可以用"+"，".join(choices)+"。你选哪个浏览器？"
    if choices and all(name in ("FGO 国服","FGO 日服","FGO 英文版","FGO 繁中版") for name in choices):
        return "想打开哪个版本？"+"，".join(choices)+"？"
    if question=="有多台安卓设备，要打开哪台？" and choices:
        return "有"+str(len(choices))+"台设备可选。你想打开第几台？"
    if choices and all(name in ("上面","中间","下面","左边","右边") for name in choices):
        return "你指的是"+"，还是".join(choices)+"？"
    if 1<=len(choices or ())<=3 and all(name in SPOKEN_OPTIONS for name in choices):
        labels=["第"+("一二三"[i])+"个，"+value for i,value in enumerate(choices)]
        return "，".join(labels)+"。选哪个？"
    if choices:
        return "有几个选项，你想选哪一个？"
    if "位置" in question or "哪个" in question:
        return "你指的是哪一个？"
    if "听清" in question:
        return "刚才没听清，能再说一遍吗？"
    return "接下来你想怎么做？"


_speaker_lock=threading.Lock()


def synthesize(text):
    """Isolate the native SAPI engine. Never pass words in process arguments."""
    data=text.encode("utf-8")
    if not 0<len(data)<=1024 or b"\0" in data:
        raise ValueError("invalid prompt")
    result=subprocess.run(
        [sys.executable,"-I","-B","-X","utf8",str(HERE/"speaker.py")],
        cwd=HERE, creationflags=subprocess.CREATE_NO_WINDOW,
        input=data,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=7)
    pcm=result.stdout
    if result.returncode or not 3200<=len(pcm)<=15*32000 or len(pcm)%2:
        raise RuntimeError("speech engine unavailable")
    return pcm


def recognizer_libraries():
    np,_=libraries()
    from pylocalvqe import LocalVQE
    from pylocalvqe.assets import verify_model
    verify_model(engine_path(),"v1.4-aec-200k")
    return np,LocalVQE


def is_own_voice(text,reference):
    """Second guard against clipped/partly recognized copies of the assistant."""
    value=key(text)
    expected=key(reference)
    if not value or not expected:
        return False
    if re.fullmatch(r"(?:我选|选)?第?[一二两三四五六七八九十\d]+[个项]?",value):
        return False
    if value in expected:
        return True
    match=SequenceMatcher(None,value,expected,autojunk=False)
    return (match.ratio()>.58 or match.find_longest_match().size>=max(3,len(value)*.55)
            or any(term in value for term in ("你想用哪个","你想选哪","几个选项","指的是哪一个","你想怎么做")))


class Echo:
    """Process only while a local prompt or its room tail could be audible."""
    def __init__(self,pcm):
        np,engine=recognizer_libraries()
        self.np=np
        self.processor=engine(engine_path(),threads=1)
        self.pcm=pcm
        self.reference=np.frombuffer(pcm,dtype="<i2").astype("float32")/32768
        self.power=np.r_[0.,np.cumsum(self.reference**2,dtype="float64")]
        self.delay=None
        self.pending=bytearray()
        self.silence=np.zeros(HOP,dtype="float32")
        self.start=None
        self.cut=len(self.reference)
        self.cursor=0

    def attach(self,position):
        self.start=position

    def truncate(self,position):
        if self.start is not None:
            self.cut=max(0,min(self.cut,position-self.start+HOP))

    def active(self,position):
        return self.start is not None and self.start<=position<self.start+self.cut+int(.56*RATE)

    def align(self,mic):
        """Align the output reference to the physical mic path, not wall-clock time.
        A strong copy of the outgoing prompt is held back while AEC adapts.
        """
        np=self.np
        energy=float(mic@mic)
        if energy<.00004:
            return 0.
        margin=HOP if self.delay is not None else RATE//2
        center=self.cursor-(self.delay or 0)
        left=max(0,center-margin)
        right=min(self.cut,self.cursor+HOP*2,center+margin+HOP)
        if right-left<HOP:
            return 0.
        raw=np.correlate(self.reference[left:right],mic,mode="valid")
        power=self.power[left+HOP:right+1]-self.power[left:right-HOP+1]
        score=np.abs(raw)/np.sqrt(energy*np.maximum(.0004,power))
        peak=int(np.argmax(score))
        confidence=float(score[peak])
        delay=self.cursor-left-peak
        if confidence>.59 and (self.delay is None or abs(delay-self.delay)<=32 or confidence>.84):
            if self.delay is None:
                self.processor.reset()
            self.delay=delay
        return confidence

    def feed(self,position,pcm):
        if not self.active(position):
            if self.pending:
                tail=bytes(self.pending)
                self.pending.clear()
                return tail+pcm
            return pcm
        np=self.np
        if self.cursor==0:
            self.cursor=position-self.start
        self.pending.extend(pcm)
        output=bytearray()
        while len(self.pending)>=HOP*2:
            mic=np.frombuffer(bytes(self.pending[:HOP*2]),dtype="<i2").astype("float32")/32768
            del self.pending[:HOP*2]
            confidence=self.align(mic)
            pos=self.cursor-max(0,(self.delay or 0)-HOP)
            if pos+HOP<=self.cut:
                ref=self.reference[pos:pos+HOP]
            elif pos>=self.cut:
                ref=self.silence
            else:
                ref=self.silence.copy()
                ref[:self.cut-pos]=self.reference[pos:self.cut]
            self.cursor+=HOP
            clean=self.processor.process(mic,ref)
            if confidence>.71:
                clean=self.silence
            output.extend(np.clip(clean*32768,-32768,32767).astype("<i2").tobytes())
        return bytes(output)


class Talkback:
    def __init__(self,line,serial,text):
        self.serial=serial
        self.line=line
        self.turn=line.turn
        self.text=text
        self.cancelled=threading.Event()
        self.echo=None
        self.task=None

    def cancel(self):
        self.cancelled.set()
        if self.echo:
            self.echo.truncate(self.line.frames)

    def valid(self):
        line=self.line
        return (not self.cancelled.is_set() and not line.closed.is_set() and
                not line.muted.is_set() and line.turn==self.turn and not line.speaking)

    def render(self):
        # Discard stale prompts before spawning a helper. Rapid interruptions
        # never queue multiple Windows speech engines or delay recognition.
        with _speaker_lock:
            if not self.valid():
                return False
            pcm=synthesize(self.text)
        if not self.valid():
            return False
        echo=Echo(pcm)
        if not self.valid():
            return False
        if self.line.fixture:
            # Exercise synthesis and initialize the real processor without playing sound.
            return True
        import sounddevice as sd
        with sd.RawOutputStream(samplerate=RATE,channels=1,dtype="int16",
                                blocksize=HOP,latency="low") as output:
            if not self.valid():
                return False
            self.echo=echo
            echo.attach(self.line.frames)
            for offset in range(0,len(pcm),HOP*2):
                if not self.valid():
                    output.abort()
                    echo.truncate(self.line.frames)
                    return False
                output.write(pcm[offset:offset+HOP*2].ljust(HOP*2,b"\0"))
        return True

    async def run(self):
        ok=False
        try:
            ok=await asyncio.to_thread(self.render)
        except Exception:
            # Playback is optional. A missing output device must never block input.
            self.cancel()
        finally:
            if not self.line.closed.is_set():
                self.line.post("read_done",serial=self.serial,ok=ok)
