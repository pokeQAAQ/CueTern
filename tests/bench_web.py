"""Opt-in public web acceptance. No credentials, desktop capture, or OS keystrokes."""
import argparse
import asyncio
from contextlib import ExitStack
import json
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch

import win32gui
import worker
from dialog import Conversation
import mine_web
from web_tasks import WebTasks


async def bench(visible,skip_docs):
    web=WebTasks(Path(tempfile.gettempdir())/"CueTern-web-checks",headless=not visible)
    options=SimpleNamespace(fixture=False,panel=win32gui.GetDesktopWindow(),web=web)
    dialog=Conversation()
    events=[]
    def record(kind,id=0,**data):
        if kind=="progress":
            events.append(data["text"])
        elif kind=="end":
            events.append(data["status"])
    async def run(text,interrupt=False):
        events.clear()
        msg={"id":1,"text":text,"live":True}
        dialog.submit(msg)
        job=worker.Job(msg,dialog,options)
        start=time.monotonic()
        job.task=asyncio.create_task(job.work())
        if interrupt:
            while not job.task.done() and not any("安全格 " in item for item in events):
                await asyncio.sleep(.025)
            if not job.task.done():
                job.abort("paused","模拟用户插话")
        await job.finish()
        assert dialog.meter.calls==0
        if dialog.status not in ("done","paused") or (dialog.status=="paused" and not interrupt):
            raise RuntimeError(f"Step {dialog.plan.done} ended as {dialog.status}. {dialog.reply[:100]}")
        if visible and not web.browser.window():
            raise RuntimeError("No unique visible window owned by the test browser")
        return dict(status=dialog.status,steps=dialog.plan.done,seconds=round(time.monotonic()-start,2))

    stats={}
    with ExitStack() as stack:
        def fail(*a,**kw):
            raise AssertionError("A non-web path was attempted")
        stack.enter_context(patch.object(worker,"send",record))
        for name in ("make_backend","get_provider","credential","GuardedInput"):
            stack.enter_context(patch.object(worker,name,fail))
        stack.enter_context(patch.object(worker.launch,"wait_for_target",fail))
        try:
            if not skip_docs:
                stats["docs"]=await run("搜索 Python 文档，打开第一条，然后在站内搜索 pathlib，再在页内查找 pathlib，然后告诉我标题")
                assert stats["docs"]["steps"]==5
            first=await run("搜索扫雷，然后打开一个自己开始游玩并获得胜利",True)
            stats["first"]=first
            browser=web.browser
            target=browser.target
            if first["status"]=="paused":
                before=await mine_web.observe(browser,lambda:None)
                await asyncio.sleep(.5)
                after=await mine_web.observe(browser,lambda:None)
                assert before.board==after.board and before.opened>0
                stats["paused_at"]=after.opened
                stats["resume"]=await run("继续")
                assert browser.target==target
            position=await mine_web.observe(browser,lambda:None)
            assert position.won and position.opened==71
            stats.update(won=position.won,opened=position.opened,engine=browser.name,
                         calls=dialog.meter.calls,visible=bool(browser.window()))
            profile=browser.profile
        finally:
            await web.close()
        stats["profile_removed"]=not profile.exists()
        return stats


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--online",action="store_true",help="run the public website smoke test")
    ap.add_argument("--visible",action="store_true",help="show the separate browser window")
    ap.add_argument("--skip-docs",action="store_true",help="only check public solo play and resume")
    args=ap.parse_args()
    if not args.online:
        ap.error("Use --online to contact the search engine and public websites.")
    print(json.dumps(asyncio.run(bench(args.visible,args.skip_docs))),file=worker.OUT,flush=True)
