"""Opt-in smoke test of the real vendor provider. Operates only on this test's own controls."""
import asyncio
import json
import os
import sys
import threading
import time
from types import SimpleNamespace as NS
import win32api,win32con as C,win32gui as gui,win32process
from freefall._win32 import ensure_dpi_aware
from freefall.safety import KillSwitch
from freefall.safety.gate import Verdict
from decisions import AutomaticGate
from locator import Native,native_match,root_at
from noca_bridge import Bridge

class Fixture:
    def __init__(self):
        self.ready=threading.Event()
        self.count=0
        self.hwnd=0
        self.thread=threading.Thread(target=self.render,daemon=True)

    def render(self):
        def proc(hwnd,msg,a,b):
            if msg==C.WM_COMMAND and (a & 65535)==11 and (a>>16)==0:
                self.count+=1
                return 0
            if msg==C.WM_DESTROY:
                gui.PostQuitMessage(0)
                return 0
            return gui.DefWindowProc(hwnd,msg,a,b)
        cls=gui.WNDCLASS()
        cls.lpszClassName="CueTernValidator"+str(os.getpid())
        cls.hInstance=win32api.GetModuleHandle(None)
        cls.lpfnWndProc=proc
        cls.hbrBackground=C.COLOR_WINDOW+1
        atom=gui.RegisterClass(cls)
        x=(win32api.GetSystemMetrics(0)-434)//2
        y=(win32api.GetSystemMetrics(1)-222)//2
        self.hwnd=gui.CreateWindowEx(C.WS_EX_TOPMOST|C.WS_EX_TOOLWINDOW,atom,"CueTern · 控件校验",C.WS_CAPTION|C.WS_POPUP,
                    x,y,434,222,0,0,cls.hInstance,None)
        self.button=gui.CreateWindow("BUTTON","校验一次",C.WS_CHILD|C.WS_VISIBLE|C.WS_TABSTOP|C.BS_PUSHBUTTON,
                        32,23,150,39,self.hwnd,11,cls.hInstance,None)
        self.edit=gui.CreateWindowEx(C.WS_EX_CLIENTEDGE,"EDIT","",C.WS_CHILD|C.WS_VISIBLE|C.WS_TABSTOP,
                        32,81,347,36,self.hwnd,12,cls.hInstance,None)
        gui.CreateWindow("STATIC","本机测试，完成后自动关闭",C.WS_CHILD|C.WS_VISIBLE,32,135,358,29,self.hwnd,14,cls.hInstance,None)
        gui.ShowWindow(self.hwnd,C.SW_SHOW)
        # The first ShowWindow can inherit a hidden console launcher's state.
        if not gui.IsWindowVisible(self.hwnd):
            gui.ShowWindow(self.hwnd,C.SW_SHOW)
        gui.UpdateWindow(self.hwnd)
        try:gui.SetForegroundWindow(self.hwnd)
        except Exception:pass
        self.ready.set()
        gui.PumpMessages()


async def run():
    ensure_dpi_aware()
    program=Fixture()
    bridge=Bridge()
    native=Native()
    result={}
    clock=time.monotonic()
    try:
        assert await bridge.open(),"provider unavailable"
        result['startup_ms']=round(1000*(time.monotonic()-clock))
        program.thread.start()
        assert await asyncio.to_thread(program.ready.wait,3)
        h=program.hwnd
        assert h and win32process.GetWindowThreadProcessId(h)[1]==os.getpid(),"test identity"
        # Foreground activation can lag window creation on a busy desktop.
        for _ in range(75):
            await asyncio.sleep(.04)
            if gui.GetForegroundWindow()==h:
                break
        assert gui.GetForegroundWindow()==h,"test surface not focused"
        cursor=gui.GetCursorPos()
        async def sample(target):
            l,t,r,b=gui.GetWindowRect(target)
            x,y=(l+r)//2,(t+b)//2
            assert root_at((x,y))==h and gui.GetForegroundWindow()==h
            items=await native.ask(dict(op="point",x=x,y=y))
            assert items and items[0]["pid"]==os.getpid(), "non-fixture point"
            item=items[0]
            assert not item["secure"]
            return dict(op="prepare",hwnd=h,x=x,y=y,pid=item["pid"],aid=item.get("aid") or "",name=item["name"],
                        role=item["role"],bounds=[item[k] for k in ("x","y","w","h")])
        edit=await sample(program.edit)
        t=time.monotonic()
        prep=await bridge.query(edit,1.5)
        assert prep["state"]=="ready",("focus prepare",prep)
        applied=await bridge.query({"op":"apply","token":prep["token"]},1.5)
        result["focus"]=applied
        result["focus_ms"]=round(1000*(time.monotonic()-t))
        assert applied.get("verified"),applied
        replay=await bridge.query({"op":"apply","token":prep["token"]},1.5)
        assert replay["state"]=="expired",replay
        result["replay_blocked"]=True
        req=await sample(program.button)
        prep=await bridge.query(req,1.5)
        assert prep["state"]=="ready",("prepare",prep)
        gui.SetWindowText(program.button,"关闭")
        moved=await bridge.query({"op":"apply","token":prep["token"]},1.5)
        assert moved["state"]=="changed" and program.count==0, (moved,program.count)
        result["stale_blocked"]=True
        req=await sample(program.button)
        items=await native.ask(dict(op="point",x=req["x"],y=req["y"]))
        hit=native_match(items,(req["x"],req["y"]),"关闭")
        assert hit and gui.GetForegroundWindow()==h
        def still_here():
            return gui.IsWindow(h) and gui.GetForegroundWindow()==h and root_at((hit.x,hit.y))==h and win32process.GetWindowThreadProcessId(h)[1]==os.getpid()
        # All mutations target the test form. There is no OS click fallback.
        job=NS(locator=NS(checked=(None,None,hit),bound=h,last_window=h,verify=still_here),
               panel=program.edit,kill=KillSwitch(),brain=NS(_stopping=lambda:False),
               request="关闭游戏公告",skips=0)
        cmd=NS(verb="click",args={"button":"left","count":1,"x":hit.x,"y":hit.y})
        gate=AutomaticGate(job,live=True)
        assert gate.confirm is None
        verdict=await gate.finalize(cmd,Verdict("confirm","risk 1.00 >= 0.6",backend="local"))
        assert verdict.action=="allow" and not verdict.confirmed
        result["dismiss_without_prompt"]=True
        t=time.monotonic()
        result['invoke']=await bridge.dispatch(job,cmd)
        result['invoke_ms']=round(1000*(time.monotonic()-t))
        await asyncio.sleep(.15)
        result['button_events']=program.count
        result['cursor_unchanged']=gui.GetCursorPos()==cursor
        assert result["invoke"] and result["invoke"]["state"]=="acted" and program.count==1,result
        return result
    finally:
        if program.hwnd and gui.IsWindow(program.hwnd) and win32process.GetWindowThreadProcessId(program.hwnd)[1]==os.getpid():
            gui.PostMessage(program.hwnd,C.WM_CLOSE,0,0)
            await asyncio.to_thread(program.thread.join,1)
        await native.close()
        await bridge.shutdown()


if __name__=="__main__":
    print(json.dumps(asyncio.run(run()),ensure_ascii=False,indent=2))
