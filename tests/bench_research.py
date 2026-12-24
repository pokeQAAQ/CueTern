"""Real text planner, random in-memory documents, no desktop or public navigation."""
import argparse
import asyncio
from contextlib import ExitStack
import json
import random
import re
import sys
import time
from types import SimpleNamespace as NS
from unittest.mock import patch

import worker as w
import web_pages
import web_tasks
from test_web_objectives import Library,RESULTS


async def run(seed):
    rng=random.Random(seed)
    topic="青岚站观测记录"
    request="搜索"+topic+"，分别打开前三条结果，比较记录的水位，列出各站名称和对应水位，指出哪个最高"
    rows=rng.sample(["松林","南桥","芦苇","银杏","长堤","新港"],4)
    readings=rng.sample(range(108,980),4)
    links=tuple((name+"站观测报告",f"https://doc{i}.example.org/record") for i,name in enumerate(rows))
    evidence={url:f"{rows[i]}站水位 {readings[i]} 厘米。" for i,(_,url) in enumerate(links)}
    library=Library(topic,links,evidence)
    def forbidden(*args,**kwargs):
        raise AssertionError("No system input or live browser allowed")
    replies=[]
    def capture(event,*args,**kw):
        if event=="end":
            replies.append(kw)
    original=w.Planner.query
    async def bounded(self,messages,images,limit,**kwargs):
        if images or dialogue.meter.calls>=9:
            raise AssertionError("Text-only benchmark budget reached")
        return await original(self,messages,images,limit,**kwargs)
    with ExitStack() as stack:
        for obj,name,value in (
                (web_tasks,"Browser",lambda *a,**kw:library),(w,"send",capture),
                (w.Planner,"query",bounded),(w,"make_backend",forbidden),(w,"GuardedInput",forbidden),
                (w.Job,"open_requested_app",forbidden),(w.LocalRunner,"execute",forbidden),
                (w.launch,"begin",forbidden),(w,"launch_prefix",forbidden),
                (w.app_windows,"mentioned",lambda job:""),(w.app_windows,"ensure",forbidden),
                (w.win32gui,"IsWindow",lambda hwnd:True),(w.win32gui,"GetForegroundWindow",lambda:2),
                (web_tasks,"browser_at",lambda hwnd:""),(web_pages,"search",library.search),
                (web_pages,"ready",library.ready)):
            stack.enter_context(patch.object(obj,name,value))
        tab=web_tasks.WebTasks("unused",headless=True)
        dialogue=w.Conversation()
        msg=dict(id=1,text=request,live=True,spoken=True,call=7)
        dialogue.submit(msg)
        job=w.Job(msg,dialogue,NS(fixture=False,panel=1,web=tab))
        started=time.monotonic()
        job.task=asyncio.create_task(job.work())
        await asyncio.wait_for(job.finish(),45)
    reply=replies[-1]
    line=reply["text"]
    highest=rows[readings.index(max(readings[:3]))]
    visited=[url for url in library.visits if url!=RESULTS]
    ok=(reply["status"]=="done" and job.strategy and job.strategy.learned
        and library.queries==[topic] and visited==[u for _,u in links[:3]]
        and all(name in line and str(n) in line for name,n in zip(rows[:3],readings[:3]))
        and re.search(highest+r"[^，,。；\n]{0,24}最高|最高[^，,。；\n]{0,16}"+highest,line)
        and rows[3] not in line and str(readings[3]) not in line)
    return dict(ok=bool(ok),seed=seed,seconds=round(time.monotonic()-started,2),
                opened=len(visited),observations=readings[:3],expected=highest,reply=line,
                state=reply["status"],usage=dialogue.meter.report())


async def main(args):
    try:
        result=await run(args.seed)
        print(json.dumps(result,ensure_ascii=False),file=w.OUT)
        return 0 if result["ok"] else 1
    finally:
        await w.aclose_all()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--online",action="store_true",required=True)
    parser.add_argument("--seed",type=int,default=93)
    sys.exit(asyncio.run(main(parser.parse_args())))
