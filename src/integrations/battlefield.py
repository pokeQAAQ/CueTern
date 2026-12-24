"""Read only the public player console and submit normal single-player orders.

All executable JavaScript is fixed here. Neither the LLM, the search provider
nor the game can supply code. A call is confined to one verified document.
"""
import asyncio
import time

from web_session import PageChanged,WebError


_PUBLIC=r"""function(q){
 if (location.origin!=='https://game.ra2web.com') return null;
 const c=window.werhdClient;
 if (!c) return {phase:'boot'};
 const id=c.battleId, events=c.since(q.seq).slice(-64);
 const end=events.find(x=>x.type==='gameEnd' && q.id!=null && x.battleId===q.id);
 const out={phase:c.phase,id,seq:events.length?events[events.length-1].seq:q.seq,
  result:end?.outcome||'',version:c.version};
 if(out.result || c.phase!=='inGame')return out;
 const a=window.werhd;
 if(!a||!id || (q.id!=null&&q.id!==id))return {invalid:true};
 const m=a.missionInfo(),p=a.players(),me=a.me();
 if(m.campaign||m.mapName.toLowerCase()!=='mp14t2.map'||m.gameMode!==1||p.length!==2||
    me.isObserver||!me.combatant||p.some(x=>x.isObserver)||
    p.filter(x=>x.isAi&&!x.allied).length!==1||!p.some(x=>!x.isAi&&x.name===me.name))
  return {invalid:true};
 const enemy=p.find(x=>x.isAi);
 Object.assign(out,{tick:a.tick(),clock:a.time(),map:m.mapName,ai:!!enemy.isAi,
  lost:me.defeated,won:enemy.defeated,team:me.country});
 if(me.defeated||enemy.defeated)return out;
 const mine=a.units('self'),them=a.units('enemy'),av=a.production.available(),
       queues=a.production.queues(),dim=a.map.size();
 const own=new Map(mine.map(u=>[u.id,u])),foe=new Map(them.map(u=>[u.id,u]));
 const uniq=ids=>[...new Set(ids)].filter(i=>own.has(i)).slice(0,96);
 const live=(x,y)=>Number.isInteger(x)&&Number.isInteger(y)&&x>=0&&y>=0&&x<dim.width&&y<dim.height;
 const get=u=>a.rules(u.name,u.type);
 // Follow one of our own units through the ordinary player camera. This is
 // a local viewpoint only and never counts as a successful gameplay order.
 if(!q.orders && q.follow!=null && own.has(q.follow) && a.camera?.centerAt){
   const at=own.get(q.follow).tile;
   if(live(at.rx,at.ry))out.followed=a.camera.centerAt(at.rx,at.ry);
 }
 if(q.orders){
   if(q.id!==id || q.tick>out.tick || out.tick-q.tick>48)return {...out,receipts:[]};
   const results=[];
   for(const v of q.orders.slice(0,12)){
    const ids=uniq(v.ids||[]),first=own.get(ids[0]),[x,y]=v.pt||[];
    let used=true;
    switch(v.kind){
     case 'deploy':
      if(!first?.canDeploy||!get(first)?.deploysInto)used=false;
      else used=a.deploy([first.id]);break;
     case 'produce':{
       const item=av.find(s=>s.name===v.name),queue=queues.find(s=>s.type===v.queue);
       if(!item || !queue || queue.size || queue.status!==a.QueueStatus.Idle||
             !a.production.available(v.queue).some(s=>s.name===v.name))used=false;
       else a.produce(v.name,1);break;}
     case 'resume':{
       const z=queues.find(s=>s.type===v.queue);
       if(!z || z.status!==a.QueueStatus.OnHold)used=false;
       else a.resume(v.queue);break;}
     case 'place':
       if(!live(x,y)||!queues.some(z=>z.status===a.QueueStatus.Ready && z.items[0]?.name===v.name)||
            !a.map.visible(x,y)||!a.canPlace(v.name,x,y))used=false;
       else a.place(v.name,x,y);break;
     case 'repair':
       if(!first||first.type!==a.ObjectType.Building||first.hasWrenchRepair||
          first.hitPoints>=first.maxHitPoints || !get(first)?.repairable)used=false;
       else a.repair(first.id);break;
     case 'attack':
       if(!ids.length || !foe.has(v.target))used=false;
       else a.attack(ids,v.target);break;
     case 'push':case 'move':
       if(!ids.length||!live(x,y)||(v.kind==='move'&&!a.map.visible(x,y)))used=false;
       else if(v.kind==='push')a.attackMove(ids,x,y);else a.move(ids,x,y);
       break;
     default:used=false;
    }
    const last=a.lastCommand?.();
    results.push(used && last?.accepted!==false);
   }
   return {...out,receipts:results};
 }
 const simple=u=>({id:u.id,name:u.name,type:u.type,x:u.tile.rx,y:u.tile.ry,hp:u.hitPoints,
          max:u.maxHitPoints,idle:u.isIdle,army:!!(u.primaryWeapon?.ag||u.secondaryWeapon?.ag),
          airborne:u.zone===a.ZoneType.Air,
          deploy:u.canDeploy,repair:u.hasWrenchRepair,range:u.primaryWeapon?.maxRange||0});
 const rules={};
 for(const u of [...av,...mine,...them]){
   if(Object.hasOwn(rules,u.name))continue;
   const r=get(u); if(!r)continue;
   rules[u.name]={cost:r.cost,power:r.power,category:r.category,factory:r.factory,armor:r.armor,
     yard:r.constructionYard,defense:r.isBaseDefense,ref:r.refinery,harvester:r.harvester,
     naval:r.naval,deploy:r.deploysInto,gun:!!r.primary?.ag,cat:r.buildCat,type:r.type,
     range:r.primary?.range||0,air:r.airportBound,passengers:r.passengers,
     damage:r.primary?.damage,versus:r.primary?.versus};
 }
 // Only visible, nearby targets of our own ground forces. Ask the live
 // player interface about weapon range, including elevation and minimum range.
 const friendly=mine.slice(0,240).map(simple),visible=them.slice(0,240).map(simple);
 for(const u of friendly){
   if(![3,7].includes(u.type)||!u.army||rules[u.name]?.harvester)continue;
   u.shots=visible.filter(v=>!v.airborne&&[2,3,7].includes(v.type)&&
     Math.abs(v.x-u.x)<24&&Math.abs(v.y-u.y)<24&&a.inRange(u.id,v.id,'current')).map(v=>v.id);
 }
 const spots={};
 for(const z of queues){
   if(z.status!==a.QueueStatus.Ready||!z.items.length||z.type>1)continue;
   const name=z.items[0].name,possible=[],used=new Set();
   const hubs=mine.filter(u=>u.type===a.ObjectType.Building);
   for(let r=2;r<10&&possible.length<90;r++)for(const h of hubs){
    for(let dx=-r;dx<=r;dx++)for(let dy=-r;dy<=r;dy++){
     if(Math.max(Math.abs(dx),Math.abs(dy))!==r)continue;
     const x=h.tile.rx+dx,y=h.tile.ry+dy,k=x*dim.height+y;
     if(!live(x,y)||used.has(k))continue;
     used.add(k);
     if(a.map.visible(x,y)&&a.canPlace(name,x,y))possible.push([x,y]);
    }
   }
   spots[name]=possible.slice(0,90);
 }
 const pools={};
 for(const z of queues)pools[z.type]=a.production.available(z.type).map(v=>v.name);
 return {...out,credits:me.credits,power:me.power,mapSize:dim,us:friendly,
    seen:visible,queues,pools,rules,spots};
}"""


class Field:
    def __init__(self,session):
        self.session=session
        self.browser=session.browser
        self.document=session.nonce
        self.target=self.browser.target
        self.ctx=None
        self.battle=None
        self.seq=0
        self.tick=-1
        self.result=""
        self.live=False
        self.follow=None

    async def invoke(self,orders=None):
        b=self.browser
        self.session.check()
        frame=await b.frame()
        if (frame.get("loaderId")!=self.document or b.target!=self.target or
                not frame.get("url","").startswith("https://game.ra2web.com/")):
            raise PageChanged("原单机对局页面已更换。")
        if not self.ctx:
            ref=await b.call("Runtime.evaluate",expression="window",objectGroup="cue-player")
            self.ctx=ref.get("result",{}).get("objectId")
        if not self.ctx:
            raise PageChanged("无法识别游戏窗口。")
        self.session.check()
        payload=dict(id=self.battle,seq=self.seq,tick=self.tick,orders=orders,
                     follow=self.follow if not orders and self.live else None)
        if not orders:
            self.follow=None
        packet=await b.call("Runtime.callFunctionOn",objectId=self.ctx,functionDeclaration=_PUBLIC,
                            arguments=[dict(value=payload)],returnByValue=True,timeout=7)
        self.session.check()
        row=packet.get("result",{}).get("value")
        if "exceptionDetails" in packet or not isinstance(row,dict):
            await self.session.mark("adapter_error",reason=str(packet.get("result",{}).get(
                "description",""))[:120])
            raise WebError("对局暂时没有返回有效的玩家视野。")
        if row.get("invalid"):
            raise WebError("未能确认是同一局、仅有一个电脑对手的单人遭遇战。")
        if row.get("followed"):
            await self.session.mark("camera",tick=row["tick"])
        self.seq=max(self.seq,row.get("seq",0))
        if self.live and row.get("id") not in (None,self.battle):
            raise WebError("对局编号已经变化，原指令已作废。")
        result=row.get("result")
        if result in {"victory","defeat","quit","disconnect"} and self.live:
            self.result=result
            return row
        if row.get("phase")=="inGame":
            if not row.get("ai") or not row.get("id") or row.get("tick",-1)<self.tick:
                raise WebError("没有核实到连续的单机对局进度。")
            self.tick=row["tick"]
            if not self.live:
                self.battle=row["id"]
                self.live=True
                await self.session.mark("start",id=self.battle,version=row["version"],
                                        map=row["map"],team=row["team"],ai=row["ai"],tick=self.tick)
        return row

    async def read(self):
        started=last=time.monotonic()
        percent=""
        while True:
            row=await self.invoke()
            if self.result or row.get("us") or row.get("lost") or row.get("won"):
                return row
            if row.get("phase")=="paused":
                return row
            now=time.monotonic()
            if now-last>8:
                last=now
                if not self.live:
                    from skirmish import _MENU
                    info=await self.browser.read(_MENU)
                    value=info.get("percent","")
                    if value and value!=percent:
                        percent=value
                        self.session.job.progress("正在载入单机对局 · "+value)
                else:
                    self.session.job.progress("正在核实本局结算")
            if now-started>(22 if self.live else 320):
                raise WebError("暂未读到本局结算。" if self.live else "客户端还没载入完成，保留原网页。")
            await asyncio.sleep(.65 if not self.live else .25)

    async def apply(self,orders):
        if not self.live or self.result or not orders:
            return []
        row=await self.invoke(orders)
        replies=row.get("receipts") or []
        await self.session.mark("orders",tick=self.tick,
            orders=[dict(op=p["kind"],unit=p.get("name",""),size=len(p.get("ids",())),
                         accepted=i<len(replies) and replies[i]) for i,p in enumerate(orders)])
        return replies
