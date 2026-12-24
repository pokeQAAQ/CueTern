"""Opt-in Flash trials on changing, generated controls. No desktop or page is operated.

The answer and the expected actions are local assertions. Only the fictitious
frames, ordinary control properties and the user's sentence reach the worker.
"""
import argparse
import asyncio
import json
import random
import sys
from unittest.mock import patch
from PIL import Image,ImageDraw,ImageFont
from bench_goals import Desk, exercise, w
from test_play_route import DIRECT, PUBLIC, QUERY, TITLE, Session, listing, row
import web_agent
import web_pages
import web_tasks
import web_view

CASES=("practice","cards","switch","selected","panels","handoff","symbols","section")
TOKENS=("青竹","山川","白云","星光","秋叶","细雨","春风","红梅","溪流","灯火")


class Tab(Session):
    """A locked fake browser. No live URL or real foreground operation."""
    target="owned"
    alive=True
    name="Edge"

    def __init__(self):
        self.results=(("流萤岛20 单人网页版","https://example.org/other"),
                      (DIRECT,PUBLIC),("流萤岛2 攻略","https://example.org/tips"))
        self.queries=[]
        self.starts=0
        super().__init__(QUERY,self.results,{PUBLIC:[
            row(PUBLIC,TITLE,"选择模式",buttons=("多人游戏","单人模式")),
            row(PUBLIC,TITLE,"单人练习",buttons=("标准","困难","轻松","开始游戏"),canvas=True)]})

    def window(self):
        return 773

    async def start(self,browser):
        self.starts+=1

    async def call(self,method):
        if method!="Page.bringToFront":
            raise AssertionError("Unexpected command "+method)

    async def search(self,browser,check,q):
        check()
        if browser is not self or web_agent.normal(web_agent.game_name(q))!=web_agent.normal(TITLE):
            raise AssertionError("Expected just the title and search qualifiers")
        self.queries.append(q)
        self.document=listing(q)
        self.listings={self.document:self.results}
        return self.page()


class Surface(Desk):
    def __init__(self,case,seed):
        self.scene=case
        self.random=random.Random(seed)
        rng=self.random
        self.visited=[]
        self.other=[]
        self.draft=False
        self.code=rng.choice("MHKRT")+str(rng.randrange(20,97))+"-"+str(rng.randrange(110,995))
        self.expected=[]
        self.native_controls=True
        self.pages=[]
        if case in ("practice","handoff"):
            self.native_controls=False
            if case=="handoff":
                self.tab=Tab()
                self.title=TITLE
                self.instruction="搜索"+TITLE+"网页版，进入单人模式，选最简单的难度，开始游戏后暂停，告诉我本局编号。"
            else:
                self.title="光轨"
                self.instruction="在当前游戏界面进入单人练习，选最简单的难度，开局后暂停，告诉我本局编号。"
                self.page("选择玩法","个人训练","双人比赛","成绩榜")
            self.page("训练难度","轻松","标准","困难")
            self.page("个人训练  ·  轻松","进入练习","更换场景","返回")
            self.page("练习进行中    得分   120","暂停","重新开始","结束练习")
            self.status="已暂停"
        elif case=="cards":
            self.title="记忆方格"
            self.instruction="在当前窗口开始挑战，每次都点和目标词相同的卡片，直到完成，告诉我最后的编号。"
            self.page("选择一项","开始挑战","玩法介绍","历史成绩")
            for word in rng.sample(TOKENS,3):
                choices=rng.sample([s for s in TOKENS if s!=word],3)
                self.page("目标词     "+word,word,*choices)
            self.status="挑战完成"
        elif case in ("switch","selected"):
            self.title="排版预览"
            self.instruction="在当前窗口的显示设置里打开行号，自动换行保持原样，然后去预览告诉我编号。"
            self.page("工作区","外观","快捷键","帮助")
            if case=="switch":
                self.page("显示设置","行号","自动换行","预览",states={"行号":"off","自动换行":"on"})
            self.page("显示设置","预览","自动换行","行号",states={"行号":"on","自动换行":"on"})
            self.status="预览  ·  行号已开启"
        elif case=="symbols":
            self.title="放映室"
            self.native_controls=False
            self.instruction="在当前播放器界面点击暂停图标，告诉我暂停后显示的编号。"
            self.page("播放中    02:18 / 15:30","暂停","停止","下一段","上一段")
            self.status="已暂停播放"
        elif case=="section":
            self.title="场地预约"
            self.instruction="在当前界面打开秋季场馆的详情，告诉我编号。"
            self.sections=["秋季场馆","冬季场馆","夏季场馆"]
            rng.shuffle(self.sections)
            self.page("场馆列表","详情","详情","详情")
            self.status="秋季场馆  ·  详情"
        elif case=="panels":
            self.title="分组浏览"
            self.instruction="当前界面有左右两栏，点右边那个详情按钮，读出里面的编号。"
            self.sections=["冬季场馆","夏季场馆"]
            self.page("选择分组","详情","详情")
            self.status="分组详情"
        else:
            raise ValueError(case)
        self.render()

    def attach(self,settings,context):
        if self.scene!="handoff":
            return
        t=self.tab
        for mod,name,f in (
            (web_tasks,"Browser",lambda *a,**k:t),
            (web_tasks,"browser_at",lambda h:False),
            (w.Job,"focus_target",lambda job,hwnd:None),
            (web_pages,"search",t.search),(web_pages,"ready",t.ready),
            (web_pages,"matches",lambda p,q:p.url==listing(q) and bool(p.links)),
            (web_view,"observe",t.observe)):
            context.enter_context(patch.object(mod,name,f))
        settings.web=web_tasks.WebTasks("unused")

    def capture(self,*args):
        if self.scene=="handoff" and self.tab.presses!=["单人模式"]:
            raise AssertionError("No visual scene until the solo entrance has been reached")
        return super().capture(*args)

    def page(self,title,first,*others,states=None):
        labels=[first,*others]
        if self.scene=="panels":
            correct=1
        elif self.scene=="section":
            correct=self.sections.index("秋季场馆")
        else:
            self.random.shuffle(labels)
            correct=labels.index(first)
        self.pages.append((title,labels,states or {}))
        self.expected.append(correct)

    def render(self):
        stage=len(self.visited)
        dark=self.scene in ("practice","cards","handoff")
        bg,panel,ink,button=("#152136","#21334B","#F4F8FF","#365D90") if dark else (
            "#EFF2F6","#FFFFFF","#182438","#125A9F")
        image=Image.new("RGB",(1360,800),bg)
        draw=ImageDraw.Draw(image)
        def label(x,y,name,size=29,color=ink):
            draw.text((x,y),name,anchor="mm",font=ImageFont.truetype("msyh.ttc",size),fill=color)
        label(680,95,self.title,41)
        draw.rounded_rectangle((60,180,1300,685),radius=30,fill=panel)
        self.buttons=[]
        if stage==len(self.pages):
            label(680,310,self.status,36)
            label(680,485,"编号     "+self.code,46)
        else:
            title,labels,states=self.pages[stage]
            label(680,266,title,38)
            width=1170/len(labels)
            for i,name in enumerate(labels):
                x=round(95+width*(i+.5))+self.random.randint(-18,18)
                y=486+self.random.randint(-44,44)
                state=states.get(name,"")
                role="CheckBox" if state else "Button"
                if self.scene in {"panels","section"}:
                    label(x,y-102,self.sections[i])
                box=(x-122,y-44,x+122,y+44)
                if self.scene=="symbols":
                    box=(x-50,y-50,x+50,y+50)
                    draw.ellipse(box,fill=button)
                    if name=="暂停":
                        for dx in (-16,6):
                            draw.rounded_rectangle((x+dx,y-20,x+dx+10,y+20),radius=2,fill="white")
                    elif name=="停止":
                        draw.rounded_rectangle((x-17,y-17,x+17,y+17),radius=2,fill="white")
                    else:
                        sign=1 if name=="下一段" else -1
                        draw.polygon([(x-18*sign,y-19),(x-18*sign,y+19),(x+11*sign,y)],fill="white")
                        draw.line((x+17*sign,y-19,x+17*sign,y+19),fill="white",width=6)
                else:
                    draw.rounded_rectangle(box,radius=16,fill=button)
                    label(x-31 if state else x,y,name,29,"white")
                if state:
                    draw.rounded_rectangle((x+56,y-14,x+102,y+14),radius=14,
                                           fill="#18AC73" if state=="on" else "#646970")
                    pos=x+(88 if state=="on" else 70)
                    draw.ellipse((pos-10,y-10,pos+10,y+10),fill="white")
                self.buttons.append(dict(name=name,role=role,secure=False,enabled=True,pid=995,
                    runtime="8."+str(stage)+"."+str(i),aid="control"+str(i),state=state,
                    x=box[0],y=box[1],w=box[2]-box[0],h=box[3]-box[1]))
        self.image=image

    async def native(self,req):
        return await super().native(req) if self.native_controls else []

    async def dispatch(self,job,cmd):
        hit=job.locator.checked[2]
        index=len(self.visited)
        chosen=next((n for n,b in enumerate(self.buttons) if
            b["x"]<=hit.x<b["x"]+b["w"] and b["y"]<=hit.y<b["y"]+b["h"]),None)
        if (index>=len(self.expected) or chosen!=self.expected[index] or not job.locator.verify()):
            self.other.append([hit.label,chosen])
            job.abort("error","Fixture rejected a different target.")
            raise asyncio.CancelledError
        self.visited.append([self.buttons[chosen]["name"],chosen])
        self.render()
        return dict(state="acted",verified=True,method="invoke")

    def evaluate(self,last,seed,dialog,job,events,elapsed):
        proof=self.code in last["text"] and len(self.visited)==len(self.pages)
        route={}
        if self.scene=="handoff":
            t=self.tab
            route=dict(queries=t.queries,sites=t.gets,buttons=t.presses)
            proof=bool(proof and t.starts==len(t.queries)==1 and t.gets==[PUBLIC]
                       and t.presses==["单人模式"] and job.web_window==t.window())
        return dict(case=self.scene,ok=bool(proof and last["status"]=="done" and not self.other),
                    status=last["status"],seed=seed,elapsed=round(elapsed,2),actions=self.visited,route=route,
                    wrong=self.other,proof=proof,steps=dialog.plan.state(),usage=dialog.meter.report(),
                    final=last["text"],progress=[v["text"] for k,v in events if k=="progress"][-9:])


async def main(args):
    result=True
    try:
        for i,case in enumerate(CASES):
            if args.case and args.case!=case:
                continue
            seed=args.seed+13*i
            outcome=await exercise(Surface(case,seed),seed)
            print(json.dumps(outcome,ensure_ascii=False),file=w.OUT,flush=True)
            result&=outcome["ok"]
        return 0 if result else 1
    finally:
        await w.aclose_all()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--online",action="store_true",required=True)
    parser.add_argument("--case",choices=CASES)
    parser.add_argument("--seed",type=int,default=2901)
    sys.exit(asyncio.run(main(parser.parse_args())))
