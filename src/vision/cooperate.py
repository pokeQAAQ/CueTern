"""One-shot handback for a blocked, low-risk point in a specific window.

No recording, keyboard data, network or replay. Only a small, local luminance
sample around the expected control is retained until the handback expires.
"""
import asyncio
import secrets
import time
from PIL import Image, ImageGrab
import win32api
import win32gui
from freefall.act.interrupt import UserInputMonitor
from freefall.safety import KillSwitch
from locator import root_at


def glimpse(hwnd,point):
    """Return a low-resolution signature for visible target pixels only."""
    l,t,r,b=win32gui.GetWindowRect(hwnd)
    x,y=point
    rect=max(l,x-156),max(t,y-90),min(r,x+156),min(b,y+90)
    if rect[2]-rect[0]<24 or rect[3]-rect[1]<18:
        return None
    image=ImageGrab.grab(bbox=rect,all_screens=True)
    return image.convert("L").resize((52,30),Image.Resampling.BILINEAR).tobytes()


def changed(before,after):
    if not before or not after or len(before)!=len(after):
        return False
    diff=[abs(a-b) for a,b in zip(before,after)]
    return (sum(d>34 for d in diff)>len(diff)*.025 and sum(diff)/len(diff)>2.2)


def released():
    return all(not win32api.GetAsyncKeyState(k)&0x8000 for k in (1,2,4,5,6))


class Handoff:
    def __init__(self,job,emit,*,expiry=150):
        self.job=job
        recovery=job.dialog.work.recovery
        self.hwnd=recovery.foreground
        self.point=recovery.point
        self.emit=emit
        self.until=time.monotonic()+expiry
        self.loop=asyncio.get_running_loop()
        self.nonce=""
        self.issued=0
        self.generation=0
        self.stop=KillSwitch()
        self.listen=None
        self.task=None
        self.event=asyncio.Event()
        self.before=None
        self.candidate=None

    def alive(self):
        # An "asked" transition intentionally kills the old executor. This
        # observer has no executor, and owns a separate cancellation token.
        return (not self.stop.stopped and not self.job.handoff_disabled and
                time.monotonic()<self.until and self.job.dialog.status=="asked" and
                self.job.dialog.work.recovery.allow_handoff and win32gui.IsWindow(self.job.panel))

    def within(self,p):
        return bool(p and self.point and self.hwnd and self.hwnd!=self.job.panel and
                    abs(p[0]-self.point[0])<=154 and abs(p[1]-self.point[1])<=90 and
                    not self.job.inside(p) and root_at(p)==self.hwnd)

    def can_resume(self):
        return (self.alive() and self.within(self.point) and
                win32gui.GetForegroundWindow()==self.hwnd and released())

    def receive(self,point,window):
        """Runs on the event loop. A stray click or keystroke cancels the candidate."""
        self.generation+=1
        self.nonce=""
        self.candidate=None
        if window==self.hwnd and self.alive() and self.within(point):
            self.candidate=point
            self.event.set()

    def hook(self,kind,_keycode,_at):
        # OS hook must never block for an image or call a remote service.
        if kind=="mouse_down":
            p=win32gui.GetCursorPos()
            self.loop.call_soon_threadsafe(self.receive,p,root_at(p))
        elif kind in ("key_down","scroll"):
            self.loop.call_soon_threadsafe(self.receive,None,0)

    def grant(self,nonce):
        if not self.nonce or not secrets.compare_digest(self.nonce,str(nonce)):
            return False
        self.nonce=""
        return bool(time.monotonic()-self.issued<2.5 and self.can_resume())

    def cancel(self):
        self.nonce=""
        self.stop.trigger("cancelled")
        if self.task and not self.task.done():
            self.task.cancel()
        self.before=None

    def escape(self):
        self.emit("assist_stop",self.job.id)
        self.cancel()

    async def start(self):
        if not self.alive() or not self.within(self.point):
            return False
        try:
            self.before=await asyncio.to_thread(glimpse,self.hwnd,self.point)
            if not self.before or not self.alive():
                return False
            self.listen=UserInputMonitor(self.stop,self.hook,
                    on_kill=lambda:self.loop.call_soon_threadsafe(self.escape)).start()
            if self.listen.error:
                self.listen.stop()
                return False
            self.task=asyncio.create_task(self.run())
            self.task.add_done_callback(lambda _task:self.listen.stop())
            return True
        except Exception:
            if self.listen:
                self.listen.stop()
            return False

    async def confirm(self):
        generation=self.generation
        def current():
            return self.candidate and generation==self.generation and self.can_resume()
        # Wait for release and a quiet moment, then reject animations, hover
        # highlights and any other input arriving during the comparison.
        for _ in range(18):
            await asyncio.sleep(.12)
            if not self.candidate or self.generation!=generation or not self.alive():
                return False
            if self.listen.idle_for()>=.62 and released():
                break
        else:
            return False
        if not current():
            return False
        for _ in range(3):
            first=await asyncio.to_thread(glimpse,self.hwnd,self.point)
            await asyncio.sleep(.24)
            if not current():
                return False
            second=await asyncio.to_thread(glimpse,self.hwnd,self.point)
            if (current() and changed(self.before,first) and changed(self.before,second)
                    and not changed(first,second)):
                self.nonce=secrets.token_hex(16)
                self.issued=time.monotonic()
                self.emit("handback",self.job.id,nonce=self.nonce)
                return True
            await asyncio.sleep(.32)
            if not current():
                return False
        return False

    async def run(self):
        try:
            while self.alive():
                try:
                    await asyncio.wait_for(self.event.wait(),min(2,max(.01,self.until-time.monotonic())))
                except TimeoutError:
                    continue
                self.event.clear()
                if self.candidate and await self.confirm():
                    # No second automatic handback for this wait, even when
                    # the user is now speaking or composing a different instruction.
                    await asyncio.sleep(2.6)
                    break
        except (OSError,win32gui.error,ValueError):
            pass
        finally:
            self.before=None
            self.nonce=""
            if not self.stop.stopped:
                self.emit("assist_expired",self.job.id)
