"""Foreground-only desktop scrolling and local, incremental label search.

This module can propose only a wheel event. An actual click, including one
after a scroll, goes through the full locator and normal gate on a new frame.
"""
import asyncio
from dataclasses import dataclass
import math
import re

import win32gui
from PIL import Image,ImageChops
from freefall.act.mapping import Mapping

import locator
from motion import Motion


def eligible(label):
    return (isinstance(label,str) and 2<=len(label.strip())<=38 and not locator.RISKY.search(label)
            and not re.search(r"指定的控件|那个按钮|窗口标题|上角|关闭|最大化|最小化|退出|叉号|弹窗|验证码|密码|"
                              r"账号|登录|允许|同意|确认|授权|未找到|刚才|这里|当前目标|输入框|地址栏|搜索框|"
                              r"手动|打断|任务|[\n\r|｜]",label))


def available(hwnd,job,point):
    return bool(hwnd and hwnd!=job.panel and not job.kill.stopped and win32gui.IsWindow(hwnd)
                and win32gui.GetForegroundWindow()==hwnd and not win32gui.IsIconic(hwnd)
                and not job.inside(point) and locator.root_at(point)==hwnd)


def scrollable_app(hwnd):
    try:
        name=win32gui.GetClassName(hwnd)
    except Exception:
        return False
    if name in ("CabinetWClass","ExploreWClass","MozillaWindowClass"):
        return True
    if name=="Chrome_WidgetWin_1":
        from pilot import browser_at
        return bool(browser_at(hwnd))
    return False


def visible_area(hwnd,frame):
    try:
        l,t,r,b=win32gui.GetWindowRect(hwnd)
    except Exception:
        return None
    m=Mapping.for_frame(frame)
    l,t=max(l,round(m.origin_x)),max(t,round(m.origin_y))
    r,b=min(r,round(m.origin_x+m.width_pt)),min(b,round(m.origin_y+m.height_pt))
    if r-l>=120 and b-t>=110:
        return l,t,r,b


def thumb(job,frame,box):
    image=job.locator.screen.latest
    if image is None:
        return None
    m=Mapping.for_frame(frame)
    l,t,r,b=box
    l,r=round(l-m.origin_x),round(r-m.origin_x)
    t,b=round(t-m.origin_y),round(b-m.origin_y)
    if r-l<80 or b-t<60:
        return None
    return image.crop((l,t,r,b)).convert("L").resize((104,64),Image.Resampling.BILINEAR)


def changed(a,b):
    if a is None or b is None:
        return False
    return sum(ImageChops.difference(a,b).histogram()[12:])>=38


@dataclass(frozen=True)
class Region:
    point:tuple
    box:tuple
    runtime:str=""
    percent:float=-1
    view:float=-1

    def boundary(self,down):
        return self.percent>=99.99 if down else 0<=self.percent<=.01


async def at(job,hwnd,point,box):
    if not available(hwnd,job,point):
        return None
    rows=await job.locator.native.ask(dict(op="scrollInfo",hwnd=hwnd,x=point[0],y=point[1]))
    if not available(hwnd,job,point) or any(item.get("blocked") for item in rows):
        return None
    for row in rows:
        if not row.get("runtime") or not 0<=row.get("percent",-1)<=100:
            continue
        x,y,w,h=(round(row[k]) for k in ("x","y","w","h"))
        area=(max(x,box[0]),max(y,box[1]),min(x+w,box[2]),min(y+h,box[3]))
        if area[0]<=point[0]<area[2] and area[1]<=point[1]<area[3]:
            return Region(point,area,row["runtime"],row["percent"],row["view"])
    return Region(point,box)


@dataclass
class Ticket:
    window:int
    region:Region
    amount:int
    before:object
    destination:float|None=None
    posted:bool=False

    def matches(self,job,cmd,frame):
        if (self.posted or cmd.verb!="scroll" or cmd.args["dy"]!=self.amount or cmd.args["dx"]!=0):
            return False
        pos=tuple(round(v) for v in Mapping.for_frame(frame).to_global(cmd.args["x"],cmd.args["y"]))
        return math.dist(pos,self.region.point)<=6 and available(self.window,job,pos)

    async def verify(self,job,cmd,frame):
        if not self.matches(job,cmd,frame):
            return False
        current=await at(job,self.window,self.region.point,self.region.box)
        return bool(current and current.runtime==self.region.runtime and
                    abs(current.percent-self.region.percent)<.15 and self.matches(job,cmd,frame))


class Scan:
    def __init__(self,job,hwnd,spec=None,*,label=""):
        self.job=job
        self.window=hwnd
        self.spec=spec
        self.label=label or (spec.term if spec else "")
        self.down=not spec or spec.direction in ("down","end")
        self.reversed=False
        self.origin=None
        self.fallback=bool(spec) or scrollable_app(hwnd)
        self.ticket=None
        self.moved=0
        self.delivery_count=0
        self.quiet=0
        self.stagnant=0
        self.chosen=None
        self.amount=None
        self.status=""
        self.success=False
        self.seen=set()

    def check(self):
        if self.job.kill.stopped:
            raise asyncio.CancelledError()
        if self.window!=win32gui.GetForegroundWindow() or not win32gui.IsWindow(self.window):
            self.job.abort("paused","操作窗口已经切换，没有滚动其他窗口。")
            raise asyncio.CancelledError()

    def discard_unposted(self):
        """A rejected proposal didn't move the list or consume a screen."""
        ticket=self.ticket
        if not ticket or ticket.posted:
            return False
        self.check()
        self.seen.discard((ticket.region.runtime,round(ticket.region.percent,3),self.down))
        self.ticket=None
        if self.job.scroll_ticket is ticket:
            self.job.scroll_ticket=None
        self.delivery_count=max(0,self.delivery_count-1)
        self.quiet=0
        return True

    async def probe(self,frame):
        box=visible_area(self.window,frame)
        if not box:
            return None
        if self.chosen:
            fresh=await at(self.job,self.window,self.chosen.point,box)
            if fresh and fresh.runtime==self.chosen.runtime:
                return fresh
            return None
        left,top,right,bottom=box
        native=[]
        other=[]
        for rx,ry in ((.49,.57),(.68,.54),(.32,.60),(.52,.76)):
            pos=(round(left+(right-left)*rx),round(top+(bottom-top)*ry))
            if not Mapping.for_frame(frame).to_shot(*pos):
                continue
            region=await at(self.job,self.window,pos,box)
            if not region:
                continue
            if region.runtime:
                native.append(region)
                if not region.boundary(self.down):
                    break
            else:
                other.append(region)
        if native:
            return native[-1]
        if self.fallback and other:
            return other[0]
        return None

    async def verify_effect(self,frame,region):
        ticket=self.ticket
        if not ticket:
            return
        if not ticket.posted:
            self.status="本次滚动未送达。"
            return
        if not region or region.runtime!=ticket.region.runtime:
            self.status="滚动区域已经改变。"
            return
        if region.runtime:
            change=(region.percent-ticket.region.percent)*(1 if self.down else -1)
            moved=change>.001
            if moved and .05<=region.view<99:
                # Adapt wheel ticks to the actual scrollable content. Leave
                # overlap, since the system's lines-per-notch setting varies.
                target=.65*100*region.view/(100-region.view)
                self.amount=max(1,min(7,round(abs(ticket.amount)/40*target/change)))
        else:
            moved=changed(ticket.before,thumb(self.job,frame,region.box))
        if moved:
            self.moved+=1
            self.quiet=self.stagnant=0
            if region.runtime:
                key=(self.window,region.runtime,round(region.percent,3),self.down)
                brain=self.job.brain
                if hasattr(brain,"scrolled"):
                    brain.scrolled(frame,key)
        elif not self.quiet:
            self.quiet=1
            return
        else:
            self.stagnant+=1
        self.ticket=None
        self.quiet=0

    async def next(self,frame):
        self.check()
        region=await self.probe(frame)
        self.check()
        if self.ticket:
            await self.verify_effect(frame,region)
            if self.quiet and not self.status:
                return "wait 360\n"
        if self.status or not region:
            self.status=self.status or "没有定位到可滚动的区域。"
            return None
        self.chosen=region
        if self.origin is None:
            self.origin=region.percent
        edge=region.boundary(self.down)
        spec=self.spec
        if not self.label and spec:
            if edge:
                self.success=True
                self.status="已到这个区域的"+("底部。" if self.down else "顶部。")
                return None
            if spec.direction in ("down","up") and self.moved>=spec.count:
                self.success=True
                self.status="已向"+("下" if self.down else "上")+"滚动"+("一小段。" if spec.small else str(self.moved)+" 次。")
                return None
        key=(region.runtime,round(region.percent,3),self.down)
        repeated=region.runtime and key in self.seen
        if edge or self.stagnant or repeated:
            if self.label and not spec and not self.reversed and (self.origin>0 or self.origin<0 and self.moved>0):
                self.reversed=True
                self.down=False
                self.stagnant=0
                self.amount=None
                return await self.next(frame)
            self.status="当前区域已没有可辨认的新内容。"
            return None
        # Percentage changes are stronger evidence than similar-looking rows.
        # Reserve the short blind-search limit for surfaces without UIA.
        limit=14 if self.label else (40 if spec.direction in ("start","end") else spec.count+1)
        if region.runtime and (self.label or spec.direction in ("start","end")):
            limit=140
        if self.delivery_count>=limit:
            self.status="已核实滚动 "+str(self.moved)+" 次，仍未找到目标位置。"
            return None
        self.seen.add(key)
        pos=Mapping.for_frame(frame).to_shot(*region.point)
        if pos is None:
            self.status="滚动区域不在当前显示器。"
            return None
        x,y=pos
        if self.job.brain.space=="norm1000":
            x=round((x+.5)*1000/frame.width)
            y=round((y+.5)*1000/frame.height)
        height=region.box[3]-region.box[1]
        amount=self.amount or max(1,min(6,round(height/160)))
        if spec and spec.small:
            amount=1
        if spec and spec.direction in ("start","end"):
            amount=max(9,amount)
        delta=40*amount*(1 if self.down else -1)
        destination=None
        if region.runtime and 0<region.view<100:
            fraction=.22 if spec and spec.small else .68
            stride=fraction*100*region.view/(100-region.view)
            if spec and spec.direction in ("start","end"):
                stride=100
            # On a return sweep a scroll pattern can skip the portion of the
            # list we just inspected. Keep overlap with the initial viewport.
            anchor=min(self.origin,region.percent) if self.reversed and self.origin>0 else region.percent
            destination=max(0.,min(100.,anchor+(stride if self.down else -stride)))
        self.ticket=Ticket(self.window,region,delta,thumb(self.job,frame,region.box),destination)
        self.job.scroll_ticket=self.ticket
        self.delivery_count+=1
        self.job.progress("正在向"+("下" if self.down else "上")+
                          ("找「"+self.label[:15]+"」" if self.label else "滚动")+" · "+str(self.delivery_count))
        return f"scroll {x} {y} 0 {delta}\nwait 180\n"


class Explorer:
    """Let the planner ask for a label search without approving a click."""
    def __init__(self,job):
        self.job=job
        self.active=None
        self.done=set()

    def request(self,label):
        hwnd=win32gui.GetForegroundWindow()
        if (not hwnd or hwnd==self.job.panel or not eligible(label)
                or (hwnd,label) in self.done or len(self.done)>=5 or self.job.kill.stopped):
            return False
        if not self.active:
            self.active=Scan(self.job,hwnd,label=label)
        return True

    async def batch(self,frame):
        scan=self.active
        if not scan or not frame:
            return None
        scan.check()
        visible=await self.job.locator.native.ask(dict(op="find",hwnd=scan.window,
                        names=sorted(locator.variants(scan.label)),edit=False))
        found=bool(locator.native_candidates(visible,scan.label))
        if not found and scan.delivery_count:
            try:
                found=bool(await self.job.locator.text_candidates(scan.window,scan.label,frame))
            except locator.Changed:
                scan.check()
                found=False
        if not found:
            line=await scan.next(frame)
            if line:
                return line
        self.done.add((scan.window,scan.label))
        self.active=None
        self.job.scroll_ticket=None
        if found or scan.delivery_count:
            reason=("当前可见「"+scan.label+"」，请重新核对后决定下一步。" if found else
                    "已滚动查找「"+scan.label+"」，尚未找到。换其他入口，不重复搜索。")
            self.job.progress(reason,True)
            self.job.brain.feedback.append(reason)
        return None
