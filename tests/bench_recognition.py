"""Read-only benchmark of raw ASR, punctuation/case insensitive CER.

Pass a local FLEURS cmn_hans_cn split folder with transcript.tsv and WAVs.
No microphone, action dispatch, API key, synthesis or audio uploads.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import time
import unicodedata

from live_asr import Recognizer,libraries
import proofread


def clean(text):
    return "".join(c for c in unicodedata.normalize("NFKC",text).casefold() if c.isalnum())


def distance(a,b):
    x=list(range(len(b)+1))
    for i,c in enumerate(a):
        y=[i+1]
        for j,m in enumerate(b):
            y.append(min(x[j]+int(c!=m),y[-1]+1,x[j+1]+1))
        x=y
    return x[-1]


def recordings(path):
    np,_=libraries()
    for row in (path/"transcript.tsv").read_text(encoding="utf-8").splitlines():
        parts=row.split("\t")
        if len(parts)<4 or not parts[1].endswith(".wav") or Path(parts[1]).name!=parts[1]:
            continue
        f=path/parts[1]
        if not f.is_file():
            continue
        data=f.read_bytes()
        loc=data.index(b"data")
        size=int.from_bytes(data[loc+4:loc+8],"little")
        if data[:4]!=b"RIFF" or data[20:28]!=b"\x03\0\x01\0\x80>\0\0":
            raise ValueError("Expected a 16 kHz, mono float WAV")
        waveform=np.frombuffer(data[loc+8:loc+8+size],dtype="<f4")
        yield parts[2],np.clip(waveform*32768,-32768,32767).astype("<i2").tobytes()


def run(folder):
    decoder=Recognizer()
    proofread.warm().result(timeout=50)
    results=Counter()
    for expected,pcm in recordings(folder):
        decoder.reset()
        first=decoder.feed(pcm,final=True)
        start=time.monotonic()
        second=proofread._read(pcm)
        selected,kind=proofread.reconcile(first,second)
        results["review_ms"]+=round((time.monotonic()-start)*1000)
        results[kind]+=1
        results["sentences"]+=1
        results["seconds"]+=len(pcm)/32000
        for name,normalizer in [("raw",clean),("digits",lambda s:proofread.number_forms(clean(s)))]:
            ref=normalizer(expected)
            results[name+"_chars"]+=len(ref)
            for tag,hyp in [("streaming",first),("second",second),("combined",selected)]:
                results[name+"_"+tag+"_edits"]+=distance(ref,normalizer(hyp))
    if not results["sentences"]:
        raise ValueError("No matching waveforms")
    results["seconds"]=round(results["seconds"],2)
    return dict(results)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("folders",nargs="+",type=Path)
    print(json.dumps([run(f) for f in parser.parse_args().folders],indent=2))
