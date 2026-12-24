"""Local 16 kHz speech detector. Silero VAD 6.3 (see silero-vad-LICENSE.txt)."""
from collections import deque
from functools import lru_cache
import hashlib
from pathlib import Path
import sys


@lru_cache(maxsize=1)
def model():
    root = Path(__file__).resolve().parent
    libs = str(root / "ocr")
    if libs not in sys.path:
        sys.path.append(libs)
    import numpy as np
    import onnxruntime as ort
    weights = (root / "silero_vad_16k_op15.onnx").read_bytes()
    if hashlib.sha256(weights).hexdigest() != "59892301a48e373121ff29ef512598b4e5ff7ebba1a461e05d490fb3c21b354b":
        raise ValueError("Unexpected voice detector model")
    options = ort.SessionOptions()
    options.intra_op_num_threads = options.inter_op_num_threads = 1
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    session = ort.InferenceSession(weights, options, providers=["CPUExecutionProvider"])
    return np, session


class VoiceGate:
    """Only a small rolling prelude is held until consecutive speech frames arrive."""
    def __init__(self, quiet_frames=42):
        self.quiet_frames=quiet_frames
        self.np, self.session = model()
        self.rate = self.np.array(16000, dtype="int64")
        self.state = self.np.zeros((2, 1, 128), dtype="float32")
        self.buffer = self.np.zeros((1, 576), dtype="float32")
        self.pending = bytearray()
        self.recent = deque(maxlen=11)
        self.recording = bytearray()
        self.hits = self.quiet = 0
        self.started = False

    def probability(self, block):
        self.buffer[:, 64:] = self.np.frombuffer(block, dtype="<i2") / 32768.0
        value, self.state = self.session.run(None, {"input": self.buffer, "state": self.state, "sr": self.rate})
        self.buffer[:, :64] = self.buffer[:, -64:]
        return float(value[0, 0])

    def feed(self, pcm):
        self.pending.extend(pcm)
        while len(self.pending) >= 1024:
            block = bytes(self.pending[:1024])
            del self.pending[:1024]
            prob = self.probability(block)
            if not self.started:
                self.recent.append(block)
                self.hits = self.hits + 1 if prob >= .50 else 0
                if self.hits >= 2:
                    self.started = True
                    self.recording.extend(b"".join(self.recent))
                    self.recent.clear()
                    yield "start"
                continue
            self.recording.extend(block)
            self.quiet = self.quiet + 1 if prob < .32 else 0
            if self.quiet >= self.quiet_frames or len(self.recording) >= 45 * 32000:
                yield "end"
                return

    def finish(self):
        if not self.started:
            return b""
        # Keep a short tail, without paying to transcribe the full end-of-speech gap.
        cut = max(0, self.quiet - 9) * 1024
        if cut:
            return bytes(self.recording[:-cut])
        return bytes(self.recording + self.pending)
