"""Reproducible in-memory room echo and double-talk tests. Opens no audio devices."""
import time
from pathlib import Path
import json
from freefall.audio import read_wav
from live_asr import libraries,Recognizer
from voicegate import VoiceGate
from duplex import cue, synthesize, Echo, is_own_voice

ROOT=Path(__file__).parent
PROMPT=cue("请选择",("MuMu模拟器","UU加速器","UU远程"))


def mixture(pcm,reply,delay_ms,reply_ms=990):
    np,_=libraries()
    original=np.frombuffer(pcm,dtype="<i2").astype("float32")
    delay=int(delay_ms*16)
    audio=np.zeros(len(original)+delay+32000,dtype="float32")
    for lag,gain in [(0,.55),(121,.095),(237,.06),(361,-.08),(646,.04)]:
        offset=delay+lag
        audio[offset:offset+len(original)]+=original*gain
    if reply:
        sample,rate=read_wav(ROOT/"qa"/(reply+".wav"))
        near=np.frombuffer(sample,dtype="<i2").astype("float32")
        offset=int(reply_ms*16)
        audio[offset:offset+len(near)]+=near*.8
    audio+=np.random.default_rng(77).normal(scale=14,size=len(audio))
    return np.clip(audio,-32768,32767).astype("<i2").tobytes()


def measure(prompt,phrase,reply,delay,reply_ms=990):
    mic=mixture(prompt,reply,delay,reply_ms)
    echo=Echo(prompt)
    echo.attach(0)
    decoder=Recognizer()
    vad=VoiceGate(quiet_frames=24)
    starts=[]
    captures=[]
    t0=time.perf_counter()
    for pos in range(0,len(mic),640):
        clean=echo.feed(pos//2,mic[pos:pos+640])
        for action in vad.feed(clean):
            if action=="start":
                starts.append(pos//32)
            elif action=="end":
                captures.append(decoder.feed(bytes(vad.recording),final=True))
                decoder.reset()
                vad=VoiceGate(quiet_frames=24)
    accepted=[p for p in captures if p and not is_own_voice(p,phrase)]
    return dict(delay=delay,answer=reply,starts=starts,heard=captures,accepted=accepted,
                wall_ms=round((time.perf_counter()-t0)*1000))


if __name__=="__main__":
    prompt=synthesize(PROMPT)
    for delay in (48,135,220):
        for answer in ("","callqa"):
            print(json.dumps(measure(prompt,PROMPT,answer,delay),ensure_ascii=False),flush=True)
