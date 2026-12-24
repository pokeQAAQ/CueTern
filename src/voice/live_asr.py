"""Local incremental Chinese/English speech recognition. No audio leaves this process."""
from pathlib import Path
import re
import sys
import threading
import unicodedata

HERE=Path(__file__).resolve().parent
ROOT=HERE/"models"/"xasr"
_engine=None
_lock=threading.Lock()


def libraries():
    for sub in ("ocr","streaming"):
        path=str(HERE/sub)
        if path not in sys.path:
            sys.path.append(path)
    import numpy
    import sherpa_onnx
    return numpy,sherpa_onnx


def prepare():
    global _engine
    with _lock:
        if _engine is None:
            np,so=libraries()
            recognizer=so.OnlineRecognizer.from_transducer(
                tokens=str(ROOT/"tokens.txt"),encoder=str(ROOT/"encoder.int8.onnx"),
                decoder=str(ROOT/"decoder.onnx"),joiner=str(ROOT/"joiner.int8.onnx"),
                num_threads=2,provider="cpu",decoding_method="greedy_search")
            _engine=np,recognizer
    return _engine


def normalize(text):
    text=unicodedata.normalize("NFC",text).strip()
    text=re.sub(r"(?<=[，。！？：]) +","",text)
    text=re.sub(r"(?:木木|沐沐|慕慕|穆穆|牧牧|目目|m[uU]\s*m[uU])\s*模拟器","MuMu模拟器",text,flags=re.I)
    text=re.sub(r"(?<![A-Za-z])F\s*G\s*O(?![A-Za-z])","FGO",text,flags=re.I)
    text=re.sub(r"^((?:请|帮我|现在|就在|在|回到|切到|看一下|看看)*当前)见面"
                r"(?=(?:里面?|上|中)?[，, ]*(?:发[一送个句条]|搜|查找|输入|点击|滑|往[上下]|选择|找|有|显示))",
                r"\1界面",text)
    return text


class Recognizer:
    def __init__(self):
        self.np,self.engine=prepare()
        self.reset()

    def reset(self):
        self.stream=self.engine.create_stream()

    def feed(self,pcm,final=False):
        if pcm:
            self.stream.accept_waveform(16000,self.np.frombuffer(pcm,dtype="<i2").astype("float32")/32768)
        if final:
            # Flush sufficient right context for short words such as "第二个".
            self.stream.accept_waveform(16000,self.np.zeros(7200,dtype="float32"))
            self.stream.input_finished()
        updated=final
        while self.engine.is_ready(self.stream):
            self.engine.decode_stream(self.stream)
            updated=True
        return normalize(self.engine.get_result(self.stream)) if updated else None
