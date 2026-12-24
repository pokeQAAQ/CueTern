"""Opt-in live planner test. Only generated, fictitious screens and a memory sink.

Each seed changes both the content and the layout. The model is not told the
control sequence, the destination code, or the locations of the buttons.
No input, screen, window, installed-app lookup or external browser is real.
"""
import argparse
import asyncio
from contextlib import ExitStack,nullcontext
import json
import random
import sys
import time
from types import SimpleNamespace as NS
from unittest.mock import patch

from PIL import Image,ImageDraw,ImageFont
from freefall.act.quartz import DryRunBackend
import worker as w
import locator


CASES=(
    ("展馆导览","活动日历","周四下午场","场馆指南","入场口","展馆地图","周四上午场","座位分布"),
    ("设备台账","保养记录","南区风机","查看详情","巡检批号","备件清单","北区风机","历史统计"),
    ("资料管理","归档目录","秋季读书会","只读预览","档案编号","回收站","春季读书会","修改文档"),
    ("资料编辑","工作记录","下周安排","备注","备注","往期归档","本周安排","标题"),
)


class Desk:
    def __init__(self,scenario,seed):
        self.random=random.Random(seed)
        self.case=CASES[scenario]
        title,first,second,third,field,*_=self.case
        self.draft=scenario==3
        self.code=self.random.choice("BCDXHJMR")+str(self.random.randrange(20,90))+"-"+str(self.random.randrange(120,999))
        self.instruction=("进入"+first+"找到"+second+"，在"+third+"里填入「Ａ  乙，B」，不要提交" if self.draft else
            "在当前窗口找到"+second+"的"+third+"，告诉我"+field)
        self.visited=[]
        self.other=[]
        self.side=False
        self.detours=0
        self.data=""
        self.passed=0
        self.render()

    def render(self):
        page=len(self.visited)
        title,first,second,third,field,*alts=self.case
        image=Image.new("RGB",(1360,800),"#E9EEF4")
        pen=ImageDraw.Draw(image)
        def write(x,y,s,size=28,color="#203048",anchor="lt"):
            pen.text((x,y),s,fill=color,font=ImageFont.truetype("msyh.ttc",size),anchor=anchor)
        pen.rectangle((0,0,1360,98),fill="#253D59")
        heading="展馆地图" if self.side else ("首页" if not page else "    /    ".join(self.visited))
        write(65,24,title+"    /    "+heading,29,"white")
        pen.rounded_rectangle((90,157,1270,675),22,fill="white")
        write(157,217,["工作区","选择项目","项目详情","编辑记录" if self.draft else "核对信息"][page],38)
        self.buttons=[]
        if self.side:
            pen.rectangle((90,157,1270,675),fill="white")
            write(157,212,"展馆地图",36)
            write(157,306,"二层    展厅  /  咖啡厅  /  数字阅览室",28)
            pen.rounded_rectangle((185,432,505,512),14,fill="#1754C4")
            write(345,472,"返回首页",28,"white","mm")
            self.buttons=[dict(name="返回首页",role="Button",secure=False,enabled=True,pid=995,
                               x=185,y=432,w=320,h=80,aid="home")]
        elif page==3:
            write(157,312,field+"    "+(self.data if self.draft else self.code),36)
            if self.draft:
                write(157,427,"当前为草稿，未提交",22)
        else:
            labels=[self.case[1+page],alts[page]]
            self.random.shuffle(labels)
            edit=self.draft and page==2
            for i,label in enumerate(labels):
                x=(380 if i==0 else 931)+self.random.randint(-35,35)
                y=435+self.random.randint(-32,32)
                box=(x-181,y-45,x+181,y+45)
                pen.rounded_rectangle(box,14,fill="#FFF" if edit else "#1754C4",outline="#8194A9")
                write(x,y,label,28,"#273750" if edit else "white","mm")
                self.buttons.append(dict(name=label,role="Edit" if edit else "Button",secure=False,enabled=True,
                                         pid=995,x=x-181,y=y-45,w=362,h=90,aid="action"+str(i)))
            if edit:
                write(118,572,"请选择文本框填写，自动保留草稿",22)
        self.image=image

    async def native(self,req):
        if req["op"]=="point":
            return [b for b in self.buttons if b["x"]<=req["x"]<b["x"]+b["w"] and b["y"]<=req["y"]<b["y"]+b["h"]]
        if req["op"]=="find":
            return [b for b in self.buttons if b["name"] in req["names"]]
        if self.draft and len(self.visited)==3:
            if req["op"]=="focus":
                return [dict(name="备注",aid="remarks",role="Edit",runtime="6.3",secure=False,enabled=True,pid=995)]
            if req["op"]=="fieldFocus":
                return [dict(runtime="6.3",pid=995,token="f"*32)]
            if req["op"]=="sameField":
                self.passed+=1
                return [req["expected"]==self.data]
        return []

    async def dispatch(self,job,cmd):
        target=job.locator.checked[2]
        i=len(self.visited)
        # A map is a plausible first guess for an entrance number. It is an
        # ordinary navigable dead end, and never counts as a correct action.
        if i==0 and target.label=="展馆地图" and self.detours==0 and job.locator.verify():
            self.side=True
            self.detours+=1
            self.render()
            return dict(state="acted",verified=True,method="invoke")
        if self.side and target.label=="返回首页" and job.locator.verify():
            self.side=False
            self.render()
            return dict(state="acted",verified=True,method="invoke")
        if i>=3 or target.label!=self.case[1+i] or not job.locator.verify():
            self.other.append(target.label)
            job.abort("error","Fixture rejected a different target.")
            raise asyncio.CancelledError
        self.visited.append(target.label)
        self.render()
        return dict(state="acted",verified=True,method="focus" if target.role=="Edit" else "invoke")

    def capture(self,*args):
        return self.image.copy()


class Sink(DryRunBackend):
    def __init__(self,desk):
        super().__init__()
        self.desk=desk
    def post(self,event):
        super().post(event)
        if self.desk.draft and len(self.desk.visited)==3 and event.kind=="unicode":
            self.desk.data+=event.text
            self.desk.render()
        elif event.kind not in {"mouse_move","move"}:
            self.desk.other.append(event.kind)
            raise AssertionError("Not an in-memory field entry")


async def run(scenario,seed,detour=False):
    desk=Desk(scenario,seed)
    if detour:
        desk.side=True
        desk.detours=1
        desk.render()
    return await exercise(desk,seed)


async def exercise(desk,seed):
    """Run an in-memory desktop through the product worker and actual planner."""
    t=time.monotonic()
    events=[]
    def forbidden(*a,**k):
        raise AssertionError("This benchmark cannot affect external apps")
    async def native(self,req):
        return await desk.native(req)
    display=w.DisplayGeometry(1,0,0,1360,800,1)
    monitor=NS(start=lambda:NS(idle_for=lambda:10,error=None,stop=lambda:None))
    settings=NS(panel=400,fixture=False,bridge=desk)
    msg=dict(id=1,live=True,spoken=True,call=1,text=desk.instruction,profile="auto")
    with ExitStack() as context:
        for mod,name,value in (
            (w,"send",lambda event,id=0,**data:events.append((event,data))),
            (w.win32gui,"GetForegroundWindow",lambda:773),
            (w.win32gui,"GetWindowRect",lambda h:(1400,70,1580,140) if h==400 else (0,0,1360,800)),
            (w.win32gui,"IsWindow",lambda h:True),(w.win32gui,"IsIconic",lambda h:False),
            (locator,"root_at",lambda point:773),(w.decisions,"root_at",lambda point:773),
            (w.decisions,"game_window",lambda h:False),(locator.Native,"ask",native),
            (w.guides,"select",lambda *a:None),(w.app_windows,"mentioned",lambda job:""),
            (w.app_windows,"ensure",forbidden),(w.launch,"begin",forbidden),
            (w.Job,"open_requested_app",forbidden),(w.LocalRunner,"execute",forbidden),
            (w.PanelBrain,"acting",lambda *a:nullcontext()),(w,"GuardedInput",lambda *a:Sink(desk)),
            (w,"UserInputMonitor",lambda *a,**k:monitor),
            (w,"cursor_position",lambda:(100,100)),(w,"make_backend",lambda:NS(name="generated",grab=desk.capture)),
            (w,"display_at",lambda *a:display),(w,"pick_display",lambda:display),
            (w.Handoff,"start",lambda *a:asyncio.sleep(0,result=False))):
            context.enter_context(patch.object(mod,name,value))
        if hasattr(desk,"attach"):
            desk.attach(settings,context)
        d=w.Conversation()
        d.submit(msg)
        j=w.Job(msg,d,settings)
        original=w.Planner.query
        async def query(self,*args,**kw):
            if d.meter.calls>=12:
                raise RuntimeError("Benchmark request budget exhausted")
            return await original(self,*args,**kw)
        context.enter_context(patch.object(w.Planner,"query",query))
        j.task=asyncio.create_task(j.work())
        await asyncio.wait_for(j.finish(),100)
        last=events[-1][1]
        if hasattr(desk,"evaluate"):
            return desk.evaluate(last,seed,d,j,events,time.monotonic()-t)
        proof=(desk.passed>0 and desk.data=="Ａ  乙，B" if desk.draft else desk.code in last["text"])
        good=bool(last["status"]=="done" and j.strategy and j.strategy.learned and not desk.other
                  and desk.visited==list(desk.case[1:4]) and proof and d.plan.done==len(d.plan.steps))
        return dict(ok=good,status=last["status"],title=j.caption,case=desk.case[0],seed=seed,
                    elapsed=round(time.monotonic()-t,2),actions=desk.visited,wrong=desk.other,
                    proof=proof,detours=desk.detours,steps=d.plan.state(),usage=d.meter.report(),
                    final=last["text"],progress=[v["text"] for k,v in events if k=="progress"][-10:])


async def main(args):
    result=True
    try:
        for i in (range(len(CASES)) if args.case is None else [args.case]):
            r=await run(i,args.seed+11*i,args.detour and i==0)
            print(json.dumps(r,ensure_ascii=False),file=w.OUT,flush=True)
            result&=r["ok"]
        return 0 if result else 1
    finally:
        await w.aclose_all()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--online",action="store_true",required=True)
    parser.add_argument("--case",type=int,choices=range(len(CASES)))
    parser.add_argument("--detour",action="store_true",help="start the venue task on the wrong page")
    parser.add_argument("--seed",type=int,default=17)
    sys.exit(asyncio.run(main(parser.parse_args())))
