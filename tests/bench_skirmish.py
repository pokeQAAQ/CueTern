"""Opt-in end-to-end live, unassisted, single-player acceptance test.

The observer only reads the new private browser. No synthetic controls, input,
opponent, game state or model answers. No personal browser profile or desktop.
"""
import argparse
import asyncio
import base64
from contextlib import ExitStack
import json
from pathlib import Path
import sys
import time
from types import SimpleNamespace as NS
from unittest.mock import patch

import win32gui
import worker as w
import skirmish


async def run(directory,*,record=False):
    directory=Path(directory).resolve()
    directory.mkdir(parents=True,exist_ok=False)
    started=time.monotonic()
    def event(kind,**data):
        record=json.dumps(dict(time=round(time.monotonic()-started,2),kind=kind,**data),
                          ensure_ascii=False,separators=(",",":"))
        with (directory/"trial.jsonl").open("a",encoding="utf-8") as f:
            f.write(record+"\n")
        if kind not in {"orders","state","progress"}:
            print(record[:340],file=w.OUT,flush=True)
    def send(kind,*args,**data):
        if kind in {"progress","end"}:
            event(kind,text=data.get("text",""),status=data.get("status",""))
    def forbidden(*args,**kwargs):
        raise AssertionError("Skirmish should not interact with other applications")
    history=[]
    video=None
    good=False
    if record:
        from live_video import Cast
        video=Cast(directory,event)
        navigate=skirmish.Browser.navigate
        async def recorded(browser,url):
            if not video.browser:
                await video.open(browser)
            return await navigate(browser,url)
    first_push=False
    async def shot(session,stage):
        browser=session.browser
        frame=await browser.frame()
        if (not browser.headless or not frame.get("url","").startswith("https://game.ra2web.com/")
                or frame.get("loaderId")!=session.nonce):
            return
        data=await browser.call("Page.captureScreenshot",format="jpeg",quality=85,timeout=7)
        (directory/(stage+".jpg")).write_bytes(base64.b64decode(data["data"]))
    async def observe(session,kind,**data):
        nonlocal first_push
        event(kind,**data)
        history.append((kind,data))
        if video:
            if kind in {"search","result_link","player_link","menu","start","result","policy"}:
                video.note(kind)
            if kind=="result":
                await asyncio.sleep(6)
                video.note("score")
            return
        if kind=="menu" and data["name"]=="开始游戏":
            await shot(session,"1-loading")
        if kind=="start":
            await shot(session,"2-start")
        if kind=="state" and not first_push and data["facts"]["已出击"]:
            first_push=True
            await shot(session,"3-push")
        if kind=="result":
            await shot(session,"4-outcome")
            await asyncio.sleep(3)
            await shot(session,"5-score")
    message=dict(id=1,live=True,text="联网搜索红警2网页版，选择单人遭遇战，自己打赢一局")
    web=w.WebTasks(directory/"browser",headless=True)
    try:
        with ExitStack() as ctx:
            if video:
                ctx.enter_context(patch.object(skirmish.Browser,"navigate",recorded))
            for obj,k,v in ((w,"send",send),(skirmish.Session,"mark",observe),
                            (w.Job,"open_requested_app",forbidden),(w.LocalRunner,"execute",forbidden),
                            (w,"make_backend",forbidden),(w,"GuardedInput",forbidden)):
                ctx.enter_context(patch.object(obj,k,v))
            d=w.Conversation()
            d.submit(message)
            job=w.Job(message,d,NS(fixture=False,web=web,panel=win32gui.GetDesktopWindow()))
            event("request",text=message["text"])
            job.task=asyncio.create_task(job.work())
            await asyncio.wait_for(job.finish(),1600)
            if job.task.done() and not job.task.cancelled() and job.task.exception():
                import traceback
                traceback.print_exception(job.task.exception(),file=w.OUT)
            def events(key):
                return [x for k,x in history if k==key]
            actions=[x["name"] for x in events("menu")]
            orders=[o["op"] for row in events("orders") for o in row["orders"] if o["accepted"]]
            good=bool(d.status=="done" and events("search") and events("result_link") and
                      all(s in actions for s in ("单机模式","遭遇战","开始游戏")) and
                      actions.count("开始游戏")==1 and len(events("start"))==1 and
                      events("start")[0]["ai"] and len(events("policy"))>=1 and
                      {"deploy","produce","place","attack"}<=set(orders) and
                      len(events("result"))==1 and events("result")[0]["outcome"]=="victory" and
                      events("start")[0]["id"]==events("result")[0]["id"] and
                       (video or (directory/"4-outcome.jpg").is_file()))
            event("acceptance",passed=good,model=d.meter.report(),plans=len(events("policy")),status=d.status)
    finally:
        try:
            if video:
                good=await video.close(good) and good
        finally:
            await web.close()
            await w.aclose_all()
    return 0 if good else 1


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--online",required=True,action="store_true")
    p.add_argument("--output",required=True)
    p.add_argument("--record",action="store_true",help="Keep the muted local MP4 only on verified victory")
    args=p.parse_args()
    sys.exit(asyncio.run(run(args.output,record=args.record)))
