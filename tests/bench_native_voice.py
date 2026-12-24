"""Opt-in end-to-end smoke test. No microphone, screen grab, API or mouse injection.
The only permitted semantic action is Invoke on a Button we own.
"""
import asyncio
import contextlib
import json
import os
import sys
import time
from types import SimpleNamespace as NS
from unittest.mock import patch
from PIL import Image
from freefall._win32 import ensure_dpi_aware
from freefall.act.quartz import DryRunBackend
from bench_noca import Fixture,gui,C,win32process
from noca_bridge import Bridge
from live_asr import Recognizer
import duplex, phone, intents
with contextlib.redirect_stdout(sys.stdout):
    import worker as w


class Offline:
    name="offline"
    coordinate_space="norm1000"
    def __init__(self):
        self.requests=0

    async def stream(self,*a,**kw):
        self.requests+=1
        raise AssertionError("No network provider in a native action test")
        yield ""


async def run():
    ensure_dpi_aware()
    sample=duplex.synthesize("点击查看详情。")
    asr=Recognizer()
    asr.reset()
    for i in range(0,len(sample),1024):
        asr.feed(sample[i:i+1024])
    spoken=asr.feed(b"",True)
    action=phone.interpret(intents.speech_names(spoken))
    assert action["action"]=="submit" and action["text"].rstrip("。")=="点击查看详情",action
    program=Fixture()
    dry=DryRunBackend()
    api=Offline()
    bridge=Bridge()
    try:
        assert await bridge.open()
        program.thread.start()
        assert await asyncio.to_thread(program.ready.wait,3)
        await asyncio.sleep(.15)
        h=program.hwnd
        def ours():
            return (h and gui.IsWindow(h) and gui.GetForegroundWindow()==h and
                    win32process.GetWindowThreadProcessId(h)[1]==os.getpid() and
                    gui.IsWindow(program.button) and gui.GetParent(program.button)==h)
        assert ours(),"test window is not active"
        gui.SetWindowText(program.button,"查看详情")
        events=[]
        allowed=bridge.dispatch
        async def own_dispatch(job,cmd):
            hit=job.locator.checked[2]
            assert (ours() and job.locator.bound==h and hit.element["pid"]==os.getpid()
                    and hit.role=="Button" and hit.label=="查看详情"
                    and gui.WindowFromPoint((hit.x,hit.y))==program.button),"non-fixture control"
            return await allowed(job,cmd)
        bridge.dispatch=own_dispatch
        cursor=gui.GetCursorPos()
        d=w.Conversation()
        msg=dict(id=1,call=1,spoken=True,live=True,text=action["text"],profile="eco")
        d.submit(msg)
        job=w.Job(msg,d,NS(panel=program.edit,fixture=False,bridge=bridge,store=None))
        l,t,r,b=gui.GetWindowRect(h)
        display=w.DisplayGeometry(1,l,t,r-l,b-t,1)
        def blank(d,m):
            return Image.new("RGB",(r-l,b-t),"#F2F2F2")
        with contextlib.ExitStack() as ctx:
            for key,value in dict(
                send=lambda kind,id=0,**data:events.append((kind,data.get("text",""))),
                make_backend=lambda:NS(name="blank",grab=blank),
                cursor_position=lambda:(l+30,t+44),
                display_at=lambda x,y:display,pick_display=lambda:display,
                get_provider=lambda *a:api, GuardedInput=lambda job:dry,
                UserInputMonitor=lambda *a,**kw:NS(start=lambda:NS(idle_for=lambda:10,error=None,stop=lambda:None))
            ).items():
                ctx.enter_context(patch.object(w,key,value))
            ctx.enter_context(patch.object(w.Job,"confirm",return_value=False))
            ctx.enter_context(patch.object(w.Handoff,"start",return_value=False))
            ctx.enter_context(patch.object(w.PanelBrain,"acting",return_value=contextlib.nullcontext()))
            start=time.monotonic()
            job.task=asyncio.create_task(job.work())
            await asyncio.wait_for(job.finish(),8)
            duration=round((time.monotonic()-start)*1000)
        await asyncio.sleep(.1)
        result=dict(asr=spoken,status=d.status,after_text_ms=duration,button_events=program.count,
                prompt_tokens=d.meter.used,api_requests=api.requests,physical_events=len(dry.posted),
                cursor_unchanged=gui.GetCursorPos()==cursor,semantic=any("已按下" in s for _,s in events))
        assert (result["status"]=="done" and result["button_events"]==1 and result["semantic"]
                and not result["api_requests"] and not result["prompt_tokens"] and not dry.posted), (result,events)
        return result
    finally:
        if program.hwnd and gui.IsWindow(program.hwnd) and win32process.GetWindowThreadProcessId(program.hwnd)[1]==os.getpid():
            gui.PostMessage(program.hwnd,C.WM_CLOSE,0,0)
            await asyncio.to_thread(program.thread.join,1)
        await bridge.shutdown()


if __name__=="__main__":
    print(json.dumps(asyncio.run(run()),ensure_ascii=False,indent=2))
