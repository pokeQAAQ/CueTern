"""Lifecycle and single-use transaction for the local NOCA UIA helper."""
import asyncio
import json
from pathlib import Path
import subprocess
import sys
import time
import win32gui
from locator import RISKY, root_at, field_intent


class Bridge:
    def __init__(self):
        self.p=None
        self.ready=False
        self.warming=None
        self.next_try=0

    def warm(self):
        if (not self.ready and time.monotonic()>=self.next_try and
                (not self.warming or self.warming.done())):
            self.warming=asyncio.create_task(self.open())

    async def open(self):
        if self.p:
            await self.close()
        try:
            path=Path(__file__).with_name("noca_host.py")
            self.p=await asyncio.create_subprocess_exec(sys.executable,"-I","-B","-u","-X","utf8",str(path),
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                cwd=str(path.parent),creationflags=subprocess.CREATE_NO_WINDOW)
            data=await self.read(6.0)
            self.ready=data["state"]=="connected"
            if self.ready:
                return True
        except Exception:
            pass
        self.next_try=time.monotonic()+30
        await self.close()
        return False

    async def read(self,seconds):
        raw=await asyncio.wait_for(self.p.stdout.readline(),seconds)
        if not raw:
            raise EOFError()
        data=json.loads(raw)
        if not isinstance(data,dict) or "state" not in data:
            raise ValueError("bad UIA response")
        return data

    async def query(self,request,seconds):
        try:
            self.p.stdin.write(json.dumps(request,ensure_ascii=True).encode("ascii")+b"\n")
            await self.p.stdin.drain()
            return await self.read(seconds)
        except (Exception,asyncio.CancelledError) as exc:
            await self.close()
            if isinstance(exc,asyncio.CancelledError):
                raise
            return {"state":"unknown" if request.get("op")=="apply" else "unavailable"}

    async def close(self):
        p,self.p=self.p,None
        self.ready=False
        if not p:
            return
        try:
            if p.stdin:
                p.stdin.close()
            await asyncio.wait_for(p.wait(),.23)
        except (TimeoutError,OSError):
            if p.returncode is None:
                try:
                    p.kill()
                except ProcessLookupError:
                    pass
                await p.wait()

    async def shutdown(self):
        if self.warming and not self.warming.done():
            await asyncio.gather(self.warming,return_exceptions=True)
        await self.close()

    async def scroll(self,job,ticket):
        """Turn one verified foreground wheel request into one UIA scroll."""
        if ticket.destination is None or not ticket.region.runtime:
            return None
        if not self.ready:
            self.warm()
            return None
        x,y=ticket.region.point
        def current():
            return (not job.kill.stopped and not job.brain._stopping() and win32gui.IsWindow(job.panel)
                    and win32gui.GetForegroundWindow()==ticket.window and root_at((x,y))==ticket.window
                    and not job.inside((x,y)) and job.scroll_ticket is ticket and not ticket.posted)
        if not current():
            return {"state":"changed"}
        prep=dict(op="prepareScroll",hwnd=ticket.window,x=x,y=y,runtime=ticket.region.runtime,
                  percent=ticket.region.percent,destination=ticket.destination)
        reply=await self.query(prep,.85)
        if not current():
            return {"state":"changed"}
        if reply["state"] in ("unsupported","unavailable"):
            return None
        if reply["state"]!="ready" or not reply.get("token"):
            return {"state":"changed"}
        return await self.query(dict(op="apply",token=reply["token"]),1.2)

    async def dispatch(self,job,cmd):
        locator=job.locator
        if (cmd.verb!="click" or cmd.args.get("count",1)!=1 or cmd.args.get("button","left")!="left"
                or not locator or not locator.checked or not locator.bound):
            return None
        hit=locator.checked[2]
        item=hit.element
        if (not item or item.get("secure") or not item.get("pid") or not item.get("enabled")
                or hit.role not in ("Button","TabItem","RadioButton","ListItem","TreeItem","Edit")
                or RISKY.search(hit.label+" "+item["name"]) or hit.role=="Edit" and not field_intent(hit.label)):
            return None
        if not self.ready:
            self.warm()
            if self.warming:
                try:
                    await asyncio.wait_for(asyncio.shield(self.warming),.28)
                except TimeoutError:
                    return None
            if not self.ready:
                return None

        def current():
            return (not job.kill.stopped and not job.brain._stopping() and
                    win32gui.IsWindow(job.panel) and locator.verify() and
                    locator.bound==win32gui.GetForegroundWindow() and
                    root_at((hit.x,hit.y))==locator.bound)

        if not current():
            return {"state":"changed"}
        prep=dict(op="prepare",hwnd=locator.bound,x=hit.x,y=hit.y,name=item["name"].strip(),
                  role=hit.role,aid=item.get("aid") or "",pid=item["pid"],
                  bounds=[item[k] for k in ("x","y","w","h")])
        reply=await self.query(prep,.96)
        if not current():
            return {"state":"changed"}
        if reply["state"] in ("unsupported","unavailable"):
            # Nothing was sent. The original safety-checked click is still
            # eligible after the caller revalidates its video frame.
            return None
        if reply["state"]!="ready" or not reply.get("token"):
            return {"state":"changed"}
        return await self.query(dict(op="apply",token=reply["token"]),1.3)
