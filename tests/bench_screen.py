"""Synthetic multi-page desktop. Live model is opt-in. Never captures or injects OS input."""
import argparse
import asyncio
from contextlib import nullcontext,ExitStack
from unittest.mock import patch
import locator
import json
import sys
import time
from types import SimpleNamespace
from PIL import Image, ImageDraw, ImageFont
import worker as w
from freefall.types import Frame
from freefall.act.executor import ExecResult
from freefall.act.mapping import Mapping
from freefall.capture.gate import downscale, encode_jpeg
from locator import Native

class LocalText(Native):
    async def ask(self,req):
        if req["op"]!="ocr":
            return []
        return await super().ask(req)


class Simulator:
    def __init__(self):
        self.page=0
        self.hits=[]
        self.misses=[]
        self.display=w.DisplayGeometry(1,0,0,1920,1080,1)
        self.make()

    def make(self):
        self.latest=Image.new("RGB",(1920,1080),"#EFF3F8")
        d=ImageDraw.Draw(self.latest)
        def text(pos,txt,size=25,color="#14284b",anchor="lt"):
            d.text(pos,txt,font=ImageFont.truetype("msyh.ttc",size),fill=color,anchor=anchor)
        d.rectangle((0,0,1920,90), fill="#162D51")
        text((55,27),"工作台     /     文件中心",30,"white")
        d.rounded_rectangle((315,196,1605,915),26,fill="white")
        text((410,275),["项目首页","项目列表","季度报告 · 乙组","只读预览"][self.page],40)
        text((410,366),["请选择工作区域","请选择要查看的报告","选择打开方式","当前报告编号     G7-4209"][self.page],30)
        self.targets=[]
        def button(x,y,t,correct=False):
            box=(x-135,y-31,x+135,y+31)
            d.rounded_rectangle(box,10,fill="#225CC7")
            text((x,y-2),t,24,"white","mm")
            self.targets.append((box,t,correct))
        if self.page==0:
            button(586,595,"项目列表",True)
            button(1280,595,"帮助文档")
        if self.page==1:
            button(655,614,"季度报告（甲组）")
            button(1210,614,"季度报告（乙组）",True)
        if self.page==2:
            button(603,696,"编辑文档")
            button(1250,696,"只读预览",True)

    def push(self):
        image=downscale(self.latest,self.edge)
        self.ring.push(Frame(encode_jpeg(image),*image.size,self.clock.now(),display=self.display))


class Announcement(Simulator):
    def make(self):
        self.latest=Image.new("RGB",(1920,1080),"#162D51")
        d=ImageDraw.Draw(self.latest)
        def text(x,y,label,size=28,color="white"):
            d.text((x,y),label,fill=color,font=ImageFont.truetype("msyh.ttc",size),anchor="mm")
        d.rectangle((0,0,1920,50),fill="#22364d")
        text(154,24,"安卓模拟器     窗口",22)
        text(1887,24,"×",30)
        self.targets=[]
        def button(x,y,t,ok=True):
            box=(x-118,y-36,x+118,y+36)
            self.targets.append((box,t,ok))
            d.rounded_rectangle(box,14,fill="#1c75eb")
            text(x,y-1,t)
        if self.page==0:
            d.rounded_rectangle((240,142,1680,935),35,fill="#f2f8fe")
            text(960,245,"游戏公告",55,"#162d51")
            text(960,395,"活动时间更新    ·     维护已经结束",36,"#162d51")
            text(960,495,"返回游戏主界面可查看本次登录状态",31,"#162d51")
            button(425,221,"关闭");button(1305,800,"查看详情",False)
        if self.page==1:
            text(960,352,"游戏主界面",59)
            button(942,731,"登录状态");button(1450,731,"退出游戏",False)
        if self.page==2:
            text(960,324,"当前登录状态",51)
            text(960,578,"已在线      测试区编号  KZ-8263",41)


class Wizard(Simulator):
    """Twenty screens with buttons in the same place but real page changes."""
    count=20
    def make(self):
        self.latest=Image.new("RGB",(1920,1080),"#EBECF3" if self.page%2==0 else "#D9ECD8")
        draw=ImageDraw.Draw(self.latest)
        draw.rectangle((200,155,1720,855),fill="white")
        draw.rectangle((220,170,250+round(self.page*1380/self.count),260),fill="#2C4B9F")
        self.targets=[]
        if self.page<self.count:
            label="下一步 "+str(self.page+1)
            draw.rounded_rectangle((1260,645,1500,697),9,fill="#1B4588")
            draw.text((1380,670),label,font=ImageFont.truetype("msyh.ttc",24),fill="white",anchor="mm")
            self.targets=[((1260,645,1500,697),label,True)]


class Sink:
    """No Windows backend, no mouse/keyboard even if a provider produces hostile text."""
    def __init__(self,sim,job):
        self.sim=sim
        self.job=job
        self.killswitch=job.kill
        self.dry=w.Executor(w.make_input_backend(False),sim.clock,job.kill,False)
        self.held=self.dry.held
        self.backend=self.dry.backend
    def release_all(self):
        return self.dry.release_all()
    async def execute(self,cmd,frame):
        if cmd.verb in {"click","double"}:
            if not self.job.locator.verify():
                raise AssertionError("stale point")
            x,y=Mapping.for_frame(frame).to_global(cmd.args["x"],cmd.args["y"])
            for (l,t,r,b),label,correct in self.sim.targets:
                if l<=x<=r and t<=y<=b and correct:
                    self.sim.hits.append([label,round(x),round(y)])
                    self.sim.page+=1
                    self.sim.make()
                    asyncio.get_running_loop().call_later(.04,self.sim.push)
                    break
            else:
                self.sim.misses.append([round(x),round(y)])
                self.job.abort("error","simulated miss")
        elif cmd.verb not in {"done","say","answer","inspect","note","wait","task","move"}:
            self.job.abort("error","unexpected verb "+cmd.verb)
        return ExecResult(cmd,posted_t=self.sim.clock.now())


class SimBrain(w.PanelBrain):
    def acting(self):
        return nullcontext()


class Script:
    name="offline"
    coordinate_space="norm1000"
    def __init__(self,sim,dialog):
        self.sim,self.dialog=sim,dialog
    async def stream(self,messages,**kwargs):
        if isinstance(self.sim,Announcement):
            yield ('note "目标｜关闭"\nclick 221 205\n', 'note "目标｜登录状态"\nclick 491 677\n',
                   'done "已在线，测试区编号 KZ-8263。"\n')[self.sim.page]
            return
        if isinstance(self.sim,Wizard):
            i=self.sim.page
            group=8 if self.sim.count>20 else 5
            if i==0:
                yield 'note "计划｜'+'｜'.join('第'+str(j+1)+'组' for j in range(self.sim.count//group))+'"\n'
            if i and i%group==0:
                yield 'note "完成｜'+str(i//group)+'｜界面已更新"\n'
            if i<self.sim.count:
                yield f'note "目标｜下一步 {i+1}"\nclick 710 584\n'
            else:
                yield 'done "已完成'+str(i)+'步校验"\n'
            return
        if self.sim.page==0:
            yield 'note "计划｜进入项目列表｜选择报告｜查看编号"\nnote "目标｜项目列表"\nclick 308 512\n'
        elif self.sim.page==1 and len(self.dialog.requests)==1:
            yield 'note "完成｜1｜已在项目列表"\nsay "请选择季度报告？｜甲组｜乙组"\n'
        elif self.sim.page==1:
            assert "乙组" in messages[-1].content and "查看编号" in messages[-1].content
            yield 'note "目标｜季度报告（乙组）"\nclick 624 524\n'
        elif self.sim.page==2:
            yield 'note "完成｜2｜乙组"\nnote "目标｜只读预览"\nclick 645 602\n'
        else:
            yield 'note "完成｜3｜编号可见"\ndone "编号为 G7-4209"\n'


async def run(online=False, profile="auto",long=False,correction=None,announcement=False):
    if announcement and (long or correction):
        raise ValueError("use one scenario at a time")
    with ExitStack() as scope:
        # Real capture, OS injection and external help are outside this benchmark.
        def no_input(*a,**kw):
            raise AssertionError("simulator actions only")
        for obj,name,value in (
                (w,"make_backend",no_input),(w,"GuardedInput",no_input),
                (w.win32gui,"GetForegroundWindow",lambda:773),
                (w.win32gui,"GetWindowRect",lambda h:(0,0,1920,1080)),
                (w.win32gui,"IsWindow",lambda h:True),(locator,"root_at",lambda pt:773),
                (w.decisions,"root_at",lambda pt:773),(w.decisions,"game_window",lambda h:announcement),
                (w.guides,"select",lambda *args:None)):
            scope.enter_context(patch.object(obj,name,value))
        return await simulate(online,profile,long,correction,announcement)


async def simulate(online,profile,long,correction,announcement):
    if long and online:
        raise ValueError("long stress test only uses offline scripted commands")
    events=[]
    def record(event,id=0,**data):
        events.append(dict(event=event,id=id,**data))
    saved=w.send
    w.send=record
    sim=Announcement() if announcement else Wizard() if long else Simulator()
    dlg=w.Conversation()
    requests=["进入项目列表，打开季度报告，再进入只读预览，告诉我报告编号。组别不清楚先问我。","我要看乙组的报告。"]
    if long:
        requests=["检查所有 "+str(sim.count)+" 个步骤，依次点击下一步，直到全部完成。"]
    if announcement:
        requests=["关闭左上角的游戏公告，回到主界面，查看登录状态并告诉我测试区编号。不要退出游戏。"]
    if correction:
        sim.page=2
        sim.make()
        dlg.submit(dict(text="打开项目列表中的乙组季度报告，选择编辑文档。",live=True,long=True,profile=profile))
        dlg.plan.update("计划｜打开项目列表｜找到乙组季度报告｜编辑文档")
        dlg.plan.update("完成｜1｜已到列表")
        dlg.plan.update("完成｜2｜报告已找到")
        dlg.complete("paused","语音打断")
        requests=[correction]
    t=time.monotonic()
    try:
        for i,text in enumerate(requests,1):
            msg=dict(id=i,live=True,text=text,profile=profile,long=True,spoken=bool(correction or announcement))
            dlg.submit(msg)
            cfg=w.Config(provider="deepseek:deepseek-flash",decider="local",stt_language="zh",dry_run=False)
            job=w.Job(msg,dlg,SimpleNamespace(panel=0,fixture=False))
            job.locator=w.Locator(sim,job)
            job.locator.native=LocalText()
            sim.ring=w.FrameRing()
            sim.clock=w.SessionClock()
            sim.edge=w.PROFILES[profile]
            sim.push()
            provider=w.get_provider(cfg.provider,cfg) if online else Script(sim,dlg)
            decider=w.get_decider("local",cfg)
            gate=w.decisions.AutomaticGate(job,decider,live=True)
            tasks=w.TaskStore()
            try:
                brain=SimBrain(job,provider=w.Planner(provider,job),decider=decider,ring=sim.ring,executor=Sink(sim,job),
                    gate=gate,clock=sim.clock,tasks=tasks,killswitch=job.kill,printer=job.log,
                    config=w.BrainConfig(max_turns=job.budget if long else 5,draw=False,language="zh",app_response_timeout_s=.35,dry_run=False))
                job.brain=brain
                task=dlg.prompt()
                brain.note_task_id=tasks.add(dlg.requests[0][:100],activate=True).id
                async def plan():
                    result=await brain.run(task)
                    return result.status, result.summary or result.error or ""
                job.task=asyncio.create_task(plan())
                await job.finish()
                dlg.remember(brain)
                if events[-1]["status"]!="asked":
                    break
            finally:
                await job.locator.native.close()
                tasks.close()
    finally:
        w.send=saved
        await w.aclose_all()
    return dict(seconds=round(time.monotonic()-t,2),profile=profile,hits=sim.hits,misses=sim.misses,
                events=[e["text"] for e in events if e["event"] in {"progress","end"}],
                prompts=sum(e["event"]=="confirm" for e in events),
                status=events[-1]["status"],usage=dlg.meter.report(),plan=dlg.plan.state(),
                renewals=sum("已核实新进度" in e.get("text","") for e in events),
                rounds=dlg.turns,requests=i)

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--online",action="store_true")
    parser.add_argument("--long",action="store_true")
    parser.add_argument("--endurance",action="store_true",help="64 screens, one request and no manual resume")
    parser.add_argument("--announcement",action="store_true")
    parser.add_argument("--profile",choices=w.PROFILES,default="auto")
    args=parser.parse_args()
    if args.endurance:
        Wizard.count=64
        args.long=True
    report=asyncio.run(run(args.online,args.profile,args.long,announcement=args.announcement))
    print(json.dumps(report,ensure_ascii=False,indent=2),file=w.OUT)
    expected=2 if args.announcement else Wizard.count if args.long else 3
    sys.exit(int(report["status"]!="done" or report["prompts"] or report["misses"] or len(report["hits"])!=expected
                 or args.endurance and (not report["renewals"] or report["requests"]!=1)
                 or args.announcement and not any("KZ-8263" in s for s in report["events"])))
