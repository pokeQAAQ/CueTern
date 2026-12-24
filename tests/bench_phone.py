"""Replay known 16 kHz SAPI fixtures through the call's actual audio path.
No microphone, speaker, real screenshots or real actions. The optional
--planner mode sends only the synthetic task and generated screens to Flash.
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path
import time
from types import SimpleNamespace

from freefall.audio import read_wav, rms_dbfs
from freefall.safety import KillSwitch
from live_asr import Recognizer
from phone import Phone, interpret

HERE=Path(__file__).resolve().parent
SAMPLES=("firststep","calltest","simulation","callqa","gg","launcher","voice2","steer","interrupt","testzh")


async def replay(names,*,realtime=False,silence=1.2):
    decoder=await asyncio.to_thread(Recognizer)
    events=[]
    job=SimpleNamespace(kill=KillSwitch(),task=asyncio.current_task())
    def on_event(line,stage,turn,data):
        if stage!="level":
            events.append((time.perf_counter(),stage,turn,data,job.kill.stopped))
    call=Phone(33,on_event,lambda:job,fixture=True)
    reader=asyncio.create_task(asyncio.to_thread(call.capture,decoder))
    results=[]
    async def until(test,timeout=5):
        start=time.perf_counter()
        while not test():
            if reader.done():
                await reader
                raise RuntimeError("audio ended")
            if time.perf_counter()-start>timeout:
                raise TimeoutError(str(events[-4:]))
            await asyncio.sleep(.003)
    try:
        await until(lambda:events and events[-1][1]=="ready")
        for index,name in enumerate(names,1):
            pcm,rate=read_wav(HERE/"qa"/(name+".wav"))
            assert rate==16000 and name in SAMPLES
            stream=bytes(11520)+pcm+bytes(int(32000*silence))
            job.kill=KillSwitch()
            t0=time.perf_counter()
            voiced=[]
            for i in range(0,len(stream),640):
                block=stream[i:i+640]
                if rms_dbfs(block)>-43:
                    voiced.append(i/32000)
                if realtime:
                    await asyncio.sleep(max(0,t0+(i+len(block))/32000-time.perf_counter()))
                else:
                    await until(lambda:call.samples.qsize()<40)
                call.callback(block,len(block)//2,None,None)
            await until(lambda:call.samples.empty() and any(x[1] in {"final","unclear"} and x[2]==index for x in events))
            if call.turn!=index:
                raise AssertionError((name,"unexpected segmentation",[(x[2],x[3]) for x in events if x[1]=="final"]))
            sequence=[ev for ev in events if ev[2]==index]
            onset=next(ev for ev in sequence if ev[1]=="start")
            partials=[ev for ev in sequence if ev[1]=="partial"]
            lead=next((ev for ev in sequence if ev[1]=="lead"),None)
            last=sequence[-1]
            assert job.kill.stopped and onset[4] and last[1]=="final" and partials, sequence
            text=last[3]["text"]
            row=dict(sample=name,text=text,partials=len(partials),interrupt=onset[4],
                     lead=lead[3]["name"] if lead else None,
                     action=interpret(text,options=("甲","乙") if name=="callqa" else ())["action"])
            if realtime:
                start=t0+voiced[0]
                finish=t0+voiced[-1]+.02
                row.update(onset_ms=round((onset[0]-start)*1000),
                           caption_ms=round((partials[0][0]-start)*1000),
                           lead_before_end_ms=round((finish-lead[0])*1000) if lead else None,
                           final_after_end_ms=round((last[0]-finish)*1000))
            results.append(row)
        assert call.ready and not call.closed.is_set() and not call.lost.is_set()
        return results
    finally:
        call.shutdown()
        await reader


async def synthetic_test():
    from bench_screen import run
    utterance,=await replay(["steer"],realtime=True)
    assert utterance["interrupt"] and utterance["action"]=="submit"
    result=await run(online=True,profile="eco",correction=utterance["text"])
    assert result["status"]=="done" and not result["misses"],result
    assert [h[0] for h in result["hits"]]==["只读预览"],result
    assert "G7-4209" in result["events"][-1],result
    return dict(speech=utterance,planner=result,
                after_speech_estimate_s=round(utterance["final_after_end_ms"]/1000+result["seconds"],2))


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--realtime",action="store_true")
    ap.add_argument("--all",action="store_true")
    ap.add_argument("--planner",action="store_true")
    ap.add_argument("--silence",type=float,default=1.20)
    args=ap.parse_args()
    out=sys.stdout
    measured=asyncio.run(synthetic_test() if args.planner else
                         replay(SAMPLES if args.all else SAMPLES[:4],realtime=args.realtime,silence=args.silence))
    print(json.dumps(measured,ensure_ascii=False,indent=2),file=out)
