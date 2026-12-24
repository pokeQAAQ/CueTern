"""A slow model sets objectives. A fast, cancellable loop executes grounded orders.

Only compact battle observations go to the model. No screenshots, browser
scripts, player names, bookmarks, control IDs or off-screen targets leave here.
"""
import asyncio
from collections import Counter
from dataclasses import asdict,dataclass
import json
import math
import time

import httpx
from freefall.types import Message
import deliberation as deep
from web_session import WebError


_COMMAND="""你指挥红警2单机遭遇战。快速游戏消灭敌方基地建筑和基地车获胜。左右开局，陆地相通。基地车要展开，电厂供电，矿场提供经济，有兵营和矿场才可建战车工厂。双方初始一万资金。经验：只有两矿车时，后续资金很快耗尽。小批坦克冲入对方十几名步兵中容易逐个被击毁。先建立稳定经济，组成足以集火的主力再出发，先摧毁敌人造兵手段。钱少优先保证坦克，遭受损失应重新集结。根据当前实际战况动态修改战略。
只答一个 JSON 对象，包含下面全部字段。每轮给出整局期望总规模（包含已经造好的），不写命令或说明。
base: 期望建筑优先级数组，使用 power 电厂、mine 矿场、barracks 兵营、factory 战车厂，每种至少一次，可加电厂、矿场或战车厂，最多6项。
miners: 目标矿车总数 2至6，tanks: 期望主战坦克总数 4至30，troops: 期望基础步兵总数 0至24。
wave: 主力出击所需坦克数量 4至14，不能多于坦克总数。
mode: rush 达到阈值就出击，probe 派先头侦察并在达到阈值时总攻，push 已有优势时立即出击，guard 暂时在基地防御，等威胁解除且攒齐 wave 辆坦克后自动反击。前线主力持续战斗，不让其闲置。已在敌方基地内并能打掉生产建筑时不因余额低停止交战。大量损失且久攻不下时增援会重新按 wave 组队。对方已失去生产能力而己方基地安全时应尽快进攻剩余建筑。
focus: base 优先消灭敌人基地，armor 优先威胁己方的装甲部队，production 优先敌方生产建筑，power 优先敌方供电。"""
_BUILD={"power","mine","barracks","factory"}
_MODE={"rush","probe","push","guard"}
_FOCUS={"base","armor","production","power"}
_NAMES={"power":"电厂","mine":"矿场","barracks":"兵营","factory":"战车工厂"}
_MODES={"rush":"集结出击","probe":"侦察并集结","push":"推进","guard":"守卫基地"}
_UNIT={"MTNK","HTNK"}
_RIFLE={"E1","E2"}


@dataclass(frozen=True)
class Directive:
    base:tuple
    miners:int
    tanks:int
    troops:int
    wave:int
    mode:str
    focus:str


def parse(raw):
    def pairs(rows):
        if len(dict(rows))!=len(rows):
            raise ValueError()
        return dict(rows)
    if not isinstance(raw,str) or len(raw)>450:
        return None
    try:
        value=json.loads(raw.strip(),object_pairs_hook=pairs)
    except (ValueError,RecursionError):
        return None
    if not isinstance(value,dict) or set(value)!={"base","miners","tanks","troops","wave","mode","focus"}:
        return None
    data=value["base"]
    if (not isinstance(data,list) or not 4<=len(data)<=6 or
            not all(isinstance(s,str) and s in _BUILD for s in data) or set(data)!=_BUILD or
            not isinstance(value["mode"],str) or value["mode"] not in _MODE or
            not isinstance(value["focus"],str) or value["focus"] not in _FOCUS or
            any(type(value[k]) is not int for k in ("miners","tanks","troops","wave")) or
            not 2<=value["miners"]<=6 or
            not 4<=value["tanks"]<=30 or not 0<=value["troops"]<=24 or
            not 4<=value["wave"]<=min(14,value["tanks"])):
        return None
    return Directive(**dict(value,base=tuple(data)))


def point(u):
    return (u["x"],u["y"])


def tag(r):
    if r.get("yard"):
        return "base"
    if r.get("ref"):
        return "mine"
    if r.get("type")==2 and r.get("power",0)>0:
        return "power"
    if r.get("type")==2 and r.get("factory") in (2,3) and not r.get("naval"):
        return "barracks" if r["factory"]==2 else "factory"
    if r.get("defense"):
        return "defense"
    if r.get("harvester"):
        return "miner"
    if r.get("type")==7 and r.get("deploy") not in (None,"","none","<none>","(none)","NONE") and not r.get("gun"):
        return "mobile"
    return {2:"building",3:"infantry",7:"vehicle"}.get(r.get("type"),"other")


class Commander:
    def __init__(self):
        self.directive=None
        self.pending=None
        self.decision=None
        self.issued=0
        self.valid=0
        self.decisions=0
        self.home=self.scout=None
        self.launched=False
        self.marched=set()
        self.last_mode=""
        self.stamps={}
        self.tried=set()
        self.goals={}
        self.turn=0
        self.last_move=-1
        self.last_state={}
        self.last_reason=""
        self.last_snapshot=()
        self.last_brief=-1
        self.last_progress=0
        self.start=time.monotonic()
        self.observed=set()
        self.tick=0
        self.losses=0
        self.front=set()
        self.waves=0
        self.refinery_tick=0
        self.attack_tick=0
        self.last_tanks=0
        self.view=None
        self.jam=None
        self.clearances=0
        self.last_threat=-1000
        self.fort_ids=set()
        self.front_progress=0
        self.attrition=False

    async def decide(self,s,reason,situation):
        model=s.job.web_model()
        if not model or not getattr(model,"can_think",False):
            return None
        payload=dict(节点=reason,观察=situation)
        if self.directive:
            payload["原战略"]=asdict(self.directive)
        msgs=[Message("system",_COMMAND),Message("user",json.dumps(payload,ensure_ascii=False,separators=(",",":")))]
        for attempt in range(2):
            if self.decisions>=12:
                return None
            self.decisions+=1
            try:
                careful=not self.directive or reason in {"主力减员，重新集结","发现对方建筑"}
                if careful and not attempt:
                    raw=await model.query(msgs,(),230,level=deep.PLAN)
                else:
                    raw=await model.query(msgs,(),230)
            except (RuntimeError,TimeoutError,OSError,ValueError,httpx.HTTPError):
                raw=""
            s.check()
            result=parse(raw)
            if result:
                await s.mark("policy",turn=self.decisions,reason=reason,plan=asdict(result),tick=self.tick)
                return result
            msgs[-1]=Message("user",msgs[-1].content+"\n请核对全部七项，严格输出单个合法 JSON，名称使用规定英文值。")
        return None

    def update(self,snap):
        self.tick=snap["tick"]
        self.rules=snap["rules"]
        self.s=snap
        self.us=snap["us"]
        self.seen=snap["seen"]
        self.roles={k:tag(r) for k,r in self.rules.items()}
        previous=self.totals["mine"] if self.turn else 0
        self.totals=Counter(self.role(u) for u in self.us)
        if self.totals["mine"]>previous:
            self.refinery_tick=self.tick
        self.tanks=[u for u in self.us if u["name"] in _UNIT]
        self.infantry=[u for u in self.us if u["name"] in _RIFLE]
        self.army=self.tanks+self.infantry
        self.losses+=max(0,self.last_tanks-len(self.tanks))
        self.last_tanks=len(self.tanks)
        self.front.intersection_update(u["id"] for u in self.army)
        if not self.home:
            start=next((u for u in self.us if self.role(u) in ("base","mobile")),self.us[0])
            self.home=point(start)
            # Horizontal symmetry of the two visible starts on the lobby
            # preview swaps the isometric axes. This is a scouting hypothesis.
            self.scout=self.home[::-1]
        self.near=[u for u in self.seen if math.dist(point(u),self.home)<14 and u["army"]]
        if self.near:
            self.last_threat=self.tick
        self.forts=[u for u in self.seen if u["type"]==2]
        current={u["id"] for u in self.forts}
        if self.fort_ids-current or current and not self.fort_ids:
            self.front_progress=self.tick
        self.fort_ids=current
        self.attrition=bool(self.directive and self.forts and self.losses>=self.directive.wave and
                             self.tick-self.front_progress>=1800)
        if any(q["type"]==3 and q["status"]==3 and q["items"] for q in snap["queues"]):
            if self.jam is None:
                self.jam=self.tick
        else:
            self.jam=None
            self.clearances=0
        core=[u for u in self.tanks if u["id"] in self.front] or self.tanks
        self.center=(tuple(round(sum(u[k] for u in core)/len(core)) for k in ("x","y")) if core else self.home)
        if self.forts:
            self.scout=point(min(self.forts,key=lambda u:math.dist(self.center,point(u))))
        self.turn+=1

    def role(self,u):
        return self.roles.get(u["name"],"unknown")

    def report(self):
        return dict(时间秒=int(self.s["clock"]),金钱=self.s["credits"],电力=self.s["power"],
                    己方=dict(self.totals),坦克=len(self.tanks),步兵=len(self.infantry),已出击=self.launched,
                    视野内敌方=dict(Counter(map(self.role,self.seen))),基地周围威胁数=len(self.near),
                    已发起进攻次数=self.waves,已损失坦克=self.losses,在前线的坦克=sum(u["id"] in self.front for u in self.tanks),
                    主力距对方建筑格数=min((round(math.dist(self.center,point(u))) for u in self.forts),default=None),
                    已尝试疏通车厂出口=self.clearances,进攻久未奏效=self.attrition)

    def authorize(self,key,interval):
        if self.stamps.get(key,-1000)+interval>self.tick:
            return False
        self.stamps[key]=self.tick
        return True

    def placement(self,name,spots):
        # Prefer a close legal site, preserve the front exit for vehicles.
        buildings=[point(u) for u in self.us if u["type"]==2]
        def score(p):
            gap=min((math.dist(p,b) for b in buildings),default=0)
            d=math.dist(p,self.home)
            return (tuple(p) in self.tried or gap<2.5,d-0.55*gap+
                    (.2 if self.roles.get(name)=="factory" else -.15)*math.dist(p,self.scout),p)
        return min(spots,key=score)

    def production(self):
        p=self.directive
        structures=next((q for q in self.s["queues"] if q["type"]==0),None)
        if not self.totals["base"]:
            for u in self.us:
                if self.role(u)=="mobile" and u.get("deploy") and self.authorize("deploy",30):
                    yield dict(kind="deploy",ids=[u["id"]])
            return
        for u in self.us:
            if (u["type"]==2 and not u.get("repair") and u.get("max") and
                    u.get("hp",1)<.6*u["max"] and self.s["credits"]>240 and self.authorize(("repair",u["id"]),90)):
                yield dict(kind="repair",ids=[u["id"]])
        for q in self.s["queues"]:
            if q["status"]==2 and self.authorize(("resume",q["type"]),35):
                yield dict(kind="resume",queue=q["type"])
        if structures and structures["status"]==3 and structures["items"] and self.authorize("place",8):
            building=structures["items"][0]["name"]
            if spots:=self.s["spots"].get(building):
                xy=self.placement(building,spots)
                self.tried.add(tuple(xy))
                yield dict(kind="place",name=building,pt=xy)
        pools=self.s["pools"]
        idle={q["type"] for q in self.s["queues"] if q["status"]==0 and not q["size"]}
        def order(q,name):
            return dict(kind="produce",queue=q,name=name)
        if 0 in idle and self.authorize("build",12):
            possible={self.roles.get(k):k for k in pools.get("0",())}
            need=Counter()
            wanted=list(p.base)
            if (self.s.get("power") or {}).get("isLowPower"):
                wanted=["power"]*(self.totals["power"]+1)+wanted
            if (not self.totals["miner"] and self.totals["mine"] and not self.totals["factory"]
                    and self.tick-self.refinery_tick>180 and self.s["credits"]>1450):
                wanted=["mine"]*(self.totals["mine"]+1)+wanted
            for cat in wanted:
                need[cat]+=1
                if (need[cat]>self.totals[cat] and cat in possible and
                        (cat!="factory" or need[cat]==1 or self.s["credits"]>=2400) and
                        (cat!="mine" or need[cat]==1 or self.s["credits"]>=1750)):
                    yield order(0,possible[cat])
                    break
        if 3 in idle and self.authorize("armor",10):
            miner=next((n for n in pools.get("3",[]) if self.roles.get(n)=="miner"),None)
            tank=next((n for n in pools.get("3",[]) if n in _UNIT),None)
            if (miner and self.totals["miner"]<p.miners and not self.near and
                    (self.totals["miner"]<2 or self.tick-self.refinery_tick>90 and
                     (self.totals["miner"]<3 or len(self.tanks)>=max(2,self.totals["miner"]-1)))):
                yield order(3,miner)
            elif tank and len(self.tanks)<p.tanks:
                yield order(3,tank)
        if (2 in idle and len(self.infantry)<p.troops and self.s["credits"]>(900 if self.near else 2000) and
                self.authorize("troops",12)):
            rifle=next((n for n in pools.get("2",[]) if n in _RIFLE),None)
            if rifle:
                yield order(2,rifle)

    def clear_factory(self):
        """A ready tank can be trapped inside the factory by its predecessors."""
        if self.jam is None or self.tick-self.jam<120 or self.near or self.clearances>=4:
            return
        if not self.authorize("exit",180):
            return
        doors=[point(u) for u in self.us if self.role(u)=="factory"]
        waiting=[u["id"] for u in self.army if u["id"] not in self.front and u["idle"]
                 and any(math.dist(point(u),d)<7 for d in doors)]
        if not waiting:
            return
        x,y=self.home
        # Stay close enough to defend. Vary the angle if a spot is unreachable.
        dx,dy=((8,9),(9,-7),(-7,9),(-7,-7))[self.clearances]
        self.clearances+=1
        yield dict(kind="move",ids=waiting,pt=(x+dx,y+dy))

    def combat(self):
        p=self.directive
        groups=[]
        ready=list(self.army)
        ids={u["id"] for u in self.tanks}
        reserve=ids-self.front
        frontline=ids & self.front
        if self.launched and not frontline and self.tick-self.attack_tick>=90:
            self.launched=False
            self.observed.discard("主力减员，重新集结")
        needed=p.wave if not self.launched else max(3,(p.wave+1)//2)
        if p.mode=="push" and (not self.waves or len(frontline)>=2):
            needed=min(needed,4)
        if self.attrition or p.mode=="guard" and not frontline:
            needed=p.wave
        # If the model capped our total strength, use the largest group it
        # permits. A distant survivor must not block the next full wave.
        needed=min(needed,max(3,p.tanks-len(frontline)))
        # Even the last model decision has an explicit end condition.
        # Defensive regrouping ends when the base has been safe for a while.
        if (p.mode!="guard" or self.tick-self.last_threat>=270) and len(reserve)>=needed:
            self.launched=True
            self.waves+=1
            self.attack_tick=self.tick
            self.front.update(u["id"] for u in ready)
        if self.near:
            guards=[u for u in ready if math.dist(point(u),self.home)<14 and
                    (u["id"] not in self.front or len(self.near)>2 or p.mode=="guard")]
            if guards:
                first=min(self.near,key=lambda u:math.dist(self.home,point(u)))
                groups.append((guards,"attack",first["id"]))
                ready=[u for u in ready if u not in guards]
        if not self.launched and p.mode=="probe" and self.infantry and not self.forts:
            ready=[u for u in ready if u==self.infantry[0]]
        elif not self.launched:
            ready=[]
        else:
            ready=[u for u in ready if u["id"] in self.front]
        if ready:
            tanks=[u for u in ready if u["id"] in ids]
            soldiers=[u for u in ready if u["id"] not in ids]
            if soldiers:
                screen=[u for u in self.seen if self.role(u)=="infantry" and
                        any(math.dist(point(u),point(v))<8 for v in soldiers)]
                if screen:
                    enemy=min(screen,key=lambda u:math.dist(self.center,point(u)))
                    groups.append((soldiers,"attack",enemy["id"]))
                else:
                    groups.append((soldiers,"push",self.scout))
            if tanks:
                target=self.target()
                if target:
                    groups.append((tanks,"attack",target["id"]))
                else:
                    groups.append((tanks,"push",self.scout))
        for people,kind,where in groups:
            ids=[]
            for u in people:
                uid=u["id"]
                old=self.goals.get(uid)
                if old and old[:2]==(kind,where) and self.tick-old[2]<(36 if u["idle"] else 240):
                    continue
                if old and self.tick-old[2]<10:
                    continue
                self.goals[uid]=(kind,where,self.tick)
                ids.append(uid)
            if ids:
                self.last_move=self.tick
                self.marched.update(ids)
                yield dict(kind=kind,ids=ids,**({"target":where} if kind=="attack" else {"pt":where}))

    def target(self):
        focus=self.directive.focus
        if not self.seen:
            return None
        def rank(u):
            cat=self.role(u)
            d=math.dist(point(u),self.center)
            threat=bool(u["army"] and d<max(6,u["range"]+2) and cat!="miner")
            main=(cat in {"mobile","base"} if focus=="base" else
                  cat in {"vehicle","defense"} and u["army"] if focus=="armor" else
                  cat in {"barracks","factory"} if focus=="production" else cat=="power")
            # A firing structure remains dangerous even if the rules do not
            # flag it as a base defense. Keep tanks on hard targets.
            group=(0 if threat and (cat in {"vehicle","defense"} or u["type"]==2 or focus=="armor") else
                   1 if main else 2 if cat in {"mobile","base","factory","barracks","defense"} else
                   3 if u["type"]==2 else 4 if threat else 5)
            return (group,d+min(1600,u.get("hp",0))*.002,u["id"])
        eligible=[u for u in self.seen if u["type"]==2 or self.role(u)=="mobile"
                  or math.dist(point(u),self.center)<10 and self.role(u)!="miner"]
        return min(eligible,key=rank) if eligible else None

    def viewpoint(self):
        """Reframe only after significant movement, using an actual friendly unit."""
        group=[u for u in self.tanks if u["id"] in self.front]
        if not group or len(self.near)>3 and not self.forts:
            candidates=[u for u in self.us if self.role(u) in ("base","mobile")]
            if not candidates or not self.view:
                return None
            lead=candidates[0]
        else:
            # Avoid pointing between distant groups of reinforcements.
            lead=min(group,key=lambda u:(sum(math.dist(point(u),point(v)) for v in group),
                                         math.dist(point(u),self.scout)))
        if self.view and math.dist(self.view,point(lead))<6:
            return None
        if not self.authorize("camera",90):
            return None
        self.view=point(lead)
        return lead["id"]

    def milestone(self):
        if self.pending or self.decisions>=12 or self.tick-self.last_brief<360:
            return ""
        for test,reason in ((len(self.near)>1,"基地受到威胁"),(bool(self.forts),"发现对方建筑"),
                            (self.attrition,"攻势停滞，重估增援规模和目标"),
                            (self.waves and not self.launched and self.losses>=3,"主力减员，重新集结"),
                            (self.directive.mode=="guard" and len(self.tanks)>=self.directive.wave and not self.near,"主力集结完毕"),
                            (self.totals["factory"]>0,"战车生产线已就绪"),
                            (self.launched,"主力已出击"),
                            (len(self.tanks)>1 and self.s["credits"]<500,"资金紧张")):
            if test and reason not in self.observed:
                self.observed.add(reason)
                return reason
        if self.decisions<7 and self.tick-self.last_brief>=4100:
            return "根据最新经济、兵力和侦察进展决定下一阶段"
        return ""

    def message(self):
        if self.near:
            return "守卫基地"
        if self.jam is not None and self.tick-self.jam>=120:
            return "疏通战车工厂出口"
        if self.directive.mode=="guard" and not self.launched and self.tick-self.last_threat<270:
            return "防守后重新集结"
        if self.attrition and self.launched and len(self.tanks)>1:
            return "继续进攻，集结下一批增援"
        if self.launched:
            return "进攻对方基地" if self.forts else "推进并侦察"
        if self.tanks:
            return "集结坦克 "+str(len(self.tanks))+" / "+str(self.directive.wave)
        if not self.totals["base"]:
            return "展开基地车"
        for key in self.directive.base:
            if not self.totals[key]:
                return "建设"+_NAMES[key]
        return "组织生产"

    async def run(self,s):
        job,board=s.job,s.board
        try:
            if not self.directive:
                job.progress("地图载入中 · 正在制定开局战略",True)
                self.pending=asyncio.create_task(self.decide(s,"开局",dict(单机=True,对手=1,起始单位="基地车")))
            # A long match can outlast the first planning window. Only a
            # newly observed drop in opposing structures earns extra time.
            stop_at=time.monotonic()+950
            counted=set()
            last_tick,last_change=-1,time.monotonic()
            while time.monotonic()<stop_at:
                s.check()
                snap=await board.read()
                s.check()
                if board.result:
                    break
                if snap["phase"]=="paused":
                    return "paused","游戏已暂停，正在保留本局进度。"
                if snap.get("won") or snap.get("lost"):
                    if self.authorize("ending",1):
                        job.progress("正在等待本局结算")
                    await asyncio.sleep(.3)
                    continue
                if snap["tick"]==last_tick:
                    if time.monotonic()-last_change>35:
                        raise WebError("客户端暂时未推进，保留原对局。")
                    await asyncio.sleep(.25)
                    continue
                last_tick,last_change=snap["tick"],time.monotonic()
                before=self.fort_ids
                self.update(snap)
                if self.launched and len(self.fort_ids)<len(before) and before-self.fort_ids-counted:
                    counted.update(before-self.fort_ids)
                    stop_at=max(stop_at,time.monotonic()+180)
                if s.stage<3:
                    s.advance(3,"已核实单人对局 · 正在指挥")
                if self.pending and (self.pending.done() or not self.directive):
                    directive=await self.pending
                    self.pending=None
                    if directive:
                        self.directive=directive
                        job.progress("战略 · "+_MODES[directive.mode]+" · 坦克 "+str(directive.wave)+" 辆",True)
                    if not self.directive:
                        return "partial","没有取得有效的开局战略，未替模型代打。"
                if reason:=self.milestone():
                    self.last_brief=self.tick
                    self.pending=asyncio.create_task(self.decide(s,reason,self.report()))
                current=self.message()
                if current!=self.last_mode or time.monotonic()-self.last_progress>=10:
                    self.last_mode=current
                    self.last_progress=time.monotonic()
                    job.progress(current+" · "+str(self.s["credits"])+" 资金")
                    await s.mark("state",tick=self.tick,status=current,facts=self.report(),
                                 units=dict(Counter(u["name"] for u in self.us)),
                                 queues=[[q["type"],q["status"],[item["name"] for item in q["items"]]]
                                         for q in self.s["queues"] if q["status"]],
                                 choices=self.s["pools"] if self.turn<4 or not self.launched else {},
                                 waves=self.waves,home=self.home,front=self.center,objective=self.scout)
                orders=[*self.production(),*self.combat(),*self.clear_factory()]
                board.follow=self.viewpoint()
                if orders:
                    self.issued+=len(orders)
                    self.valid+=sum(await board.apply(orders))
                    if board.result:
                        break
                await asyncio.sleep(.29)
            if board.result:
                s.advance(4,"正在核对本局结算")
                await s.mark("result",id=board.battle,outcome=board.result,orders=self.issued,
                             accepted=self.valid,policies=self.decisions,tick=board.tick,
                             seconds=round(time.monotonic()-self.start,2))
            if (board.result=="victory" and board.live and self.valid>0 and
                    self.directive and self.marched):
                job.sayback="已打赢这局红警。"
                return "done","红警 2 · 黄金国，已战胜简单电脑。单机对局结算为胜利。"
            if board.result=="defeat":
                return "partial","这局电脑获胜。没有把开局或出击算作胜利。"
            return "partial","没有核实到这局的胜利结算。"
        finally:
            if self.pending:
                self.pending.cancel()
                await asyncio.gather(self.pending,return_exceptions=True)
                self.pending=None
