"""Use the quiet part of a phrase for an optional, entirely local second read."""
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
import hashlib
from pathlib import Path
import re
import threading

from live_asr import libraries, normalize
from steer import key

MODEL=Path(__file__).resolve().parent/"models"/"sensevoice"
DIGESTS={"model.int8.onnx":"c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51",
         "tokens.txt":"f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc"}
_lock=threading.Lock()
_worker=ThreadPoolExecutor(max_workers=1,thread_name_prefix="local-speech-review")
_engine=None
_loading=None
_running=None


def _prepare():
    global _engine
    for name,digest in DIGESTS.items():
        with (MODEL/name).open("rb") as f:
            if hashlib.file_digest(f,"sha256").hexdigest()!=digest:
                return False
    np,so=libraries()
    recognizer=so.OfflineRecognizer.from_sense_voice(
        model=str(MODEL/"model.int8.onnx"),tokens=str(MODEL/"tokens.txt"),
        language="zh",num_threads=3,use_itn=True,provider="cpu")
    _engine=(np,recognizer)
    return True


def warm():
    """The streaming recognizer is always sufficient. Never hold up a call."""
    global _loading
    with _lock:
        if _loading is None:
            _loading=_worker.submit(_prepare)
        return _loading


def _read(pcm):
    np,recognizer=_engine
    stream=recognizer.create_stream()
    stream.accept_waveform(16000,np.frombuffer(pcm,dtype="<i2").astype("float32")/32768)
    recognizer.decode_stream(stream)
    return normalize(stream.result.text.strip())


def submit(pcm):
    # No backlog of audio when the machine is under load.
    global _running
    with _lock:
        if _engine is None or (_running and not _running.done()):
            return None
        _running=_worker.submit(_read,pcm)
        return _running


# A second decoder cannot grant permission, omit a negative, alter a choice,
# switch a named app, or convert dictated words into a control command.
_CONTROL=re.compile(r"确认|确定|同意|授权|拒绝|允许|批准|密码|密钥|口令|验证码|登录|取消|暂停|停止|静音|挂断|退出|关机|关闭|关掉|重启|删除|清空|购买|支付|付款|转账|覆盖|发布|发送|提交|上传|卸载|安装|消费|充值|签名|抽卡|重置|退款|下单|绑定|选第|第.{1,2}[个项号条]|第一组|第二组|[甲乙丙丁]组|登录|shutdown|confirm|password|delete|submit|send|transfer|pay\b|stop|cancel",re.I)
_NEGATIVE=re.compile(r"不要|不能|不许|不用|不准|不想|不必|不可|别再|别点|先别|别去|别开|拒绝|禁止|别动|切勿|暂缓|不(?:打|开|发|买|付|删|登|选|做|关|点|用|提交)|do[n’']?t|donot|never")
_FROZEN=re.compile(r"fgo|mumu|memu|uu(?:远程|加速器|模拟器)|deepseek|edge|chrome|firefox|模拟器|计算器|记事本|[上下左右]边|[左右]侧|[上下]面那个|[甲乙丙丁]组|[第编]号|右键|左键|双击|单击|第[零一二三四五六七八九两十\d]+|[0-9]+",re.I)
_VERBS=re.compile(r"打开|切换|启动|关闭|搜索|查找|输入|写入|点击|删除|发送|选择|粘贴|复制|下载|新建|返回|打开|预演|实操|改成|换成|说的是|不是|而是|继续|只读|别|不要")
_LITERAL=re.compile(r"输入|写入|听写|打字|写下|原样|键入|粘贴|搜索|搜一下|查找|改名|重命名|密码|[「“”」]")
_DANGER=re.compile(r"点|开|输入|运行|启|选|按|发|支付|删|关|改|执行|提交|装|转|切|继续|取消|允许|授权|操作|下载|访问|exit|open|click|press",re.I)


_NUM=re.compile(r"[零〇一二两三四五六七八九十百千万亿0-9]+")
_DIGITS=str.maketrans("零〇一二两三四五六七八九","001223456789")


def number_forms(s):
    """Comparison only. A Chinese year and the same four digits may agree."""
    def number(match):
        raw=match[0]
        digits=raw.translate(_DIGITS)
        if digits.isdecimal():
            return digits
        if len(digits)>17 or re.search(r"\d\d|[万亿]",digits):
            return raw
        total=0
        num=None
        unit=10000
        for c in digits:
            if c.isdecimal():
                num=int(c)
            else:
                next_unit={"十":10,"百":100,"千":1000}[c]
                if unit<=next_unit or (num is None and (next_unit!=10 or total)):
                    return raw
                unit=next_unit
                total+=(1 if num is None else num)*unit
                num=None
        if unit>10 and num:
            # “一百二” can mean 102 or 120. Never choose for the user.
            return raw
        return str(total+(num or 0))
    return _NUM.sub(number,s)


_SHORT_APP=re.compile(r"((?:请|帮我|麻烦你?|现在|直接)*(?:打开|启动|切到|切换到|关闭|关掉))([a-z])(\2?)(吧|一下)?")
_RECIPIENT=re.compile(r"(?:给|向)(?!我(?:打开|进入|切换|切到))(.{2,38}?)(?:里|中)?(?:发送|发一?[条个句段]|发消息)")


def short_app(text):
    return bool(not re.search("[?？]",text) and _SHORT_APP.fullmatch(key(text)))


def addressee(text):
    # A speaker may dictate an instruction as literal text. Do not interpret
    # a name within a quoted example, a search or a body as a destination.
    match=_RECIPIENT.search(text)
    if not match or re.search(r'写|输入|键入|打字|搜索|查找|听写|复制|粘贴|发送|[「“"『]',text[:match.start()]):
        return ""
    return match[1].strip(' 「」“”"『』,，').casefold()


def reconcile(first,second):
    """Keep the streaming version for short commands and exact strings.

    Return (caption, source). A conflict on a negative asks for a repeat.
    Never splice decoders into a sentence that neither decoder produced.
    """
    first,second=normalize(first or ""),normalize(second or "")
    a,b=key(first),key(second)
    dest,other=addressee(first),addressee(second)
    if dest and other and dest!=other:
        return "","recipient"
    if not a or not b or a==b:
        return first,"agree" if a and a==b else "stream"
    if _DANGER.search(a+b) and bool(_NEGATIVE.search(a))!=bool(_NEGATIVE.search(b)):
        return "","conflict"
    one,two=_SHORT_APP.fullmatch(a),_SHORT_APP.fullmatch(b)
    if one and two and one[1]==two[1] and one[2]==two[2] and one[4]==two[4]:
        # Require a complete reading. A single initial alone never expands
        # into an application name and no prefix search takes place.
        if not one[3] and two[3] and short_app(first) and short_app(second):
            return second,"review"
        return first,"stream"
    if dest or other:
        return first,"stream"
    if _LITERAL.search(first) or _LITERAL.search(second):
        return first,"stream"
    if len(a)>6 and len(b)>6:
        a,b=number_forms(a),number_forms(b)
    if _CONTROL.search(a) or _CONTROL.search(b):
        return first,"stream"
    if len(a)<7 or len(b)<7 or max(len(a),len(b))>240:
        return first,"stream"
    if _FROZEN.findall(a)!=_FROZEN.findall(b) or _VERBS.findall(a)!=_VERBS.findall(b):
        return first,"stream"
    match=SequenceMatcher(None,a,b,autojunk=False)
    if match.ratio()<.72 or abs(len(a)-len(b))>max(2,len(a)//6):
        return first,"stream"
    if _DANGER.search(a+b) and (a[:2]!=b[:2] or (("?" in first or "？" in first)!=("?" in second or "？" in second))):
        return first,"stream"
    return second,"review"


class Phrase:
    """Only the current phrase is held, at most 24 seconds of mono PCM."""
    def __init__(self):
        self.samples=bytearray()
        self.pass2=None
        self.limit=False
        self.probes=0

    def clear(self):
        self.samples.clear()
        if self.pass2:
            self.pass2.cancel()
        self.pass2=None

    def push(self,pcm,quiet):
        if self.limit:
            return
        if len(self.samples)+len(pcm)>24*32000:
            self.clear()
            self.limit=True
            return
        self.samples.extend(pcm)
        if quiet<3:
            if self.pass2:
                self.pass2.cancel()
                self.pass2=None
        elif (not self.pass2 and self.probes<5 and len(self.samples)>=14400
                and quiet<=7):
            self.pass2=submit(bytes(self.samples))
            if self.pass2:
                self.probes+=1

    def take(self):
        result=self.pass2
        self.pass2=None
        length=len(self.samples)/32000
        self.samples.clear()
        return result,length
