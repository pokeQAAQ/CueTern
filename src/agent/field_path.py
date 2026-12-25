"""Local proposals for one explicit, literal action in a verified application.

Only the ordinary planner's command stream can act. Re-read focus, identity,
title and field contents at dispatch. A selected row alone is never a receipt.
"""
import asyncio
import json
import win32gui

import field_action
import field_proof
import guidance
import locator
from freefall.act.mapping import Mapping


def same_control(a,b):
    return bool(a and b and a.get("runtime") and a.get("pid") and
                (a["pid"],a["runtime"])==(b.get("pid"),b.get("runtime")))


def center(el):
    return tuple(round(el[k]+el[a]*.5) for k,a in (("x","w"),("y","h")))


def visible(job,el,*,layout=False):
    # Some providers omit runtime IDs on buttons. In that case require an
    # exact automation ID too. The dispatch probe re-checks ID and geometry.
    identified=el.get("runtime") or el.get("aid") and field_action.send_button(el)
    if (not identified or not el.get("pid") or not (layout or el.get("enabled"))
            or el.get("secure") is not False or el.get("toolbar")):
        return False
    x,y=center(el)
    l,t,r,b=win32gui.GetWindowRect(job.app_window)
    return (l<=x<r and t<=y<b and not job.inside((x,y)) and
            locator.root_at((x,y))==job.app_window)


def command(text):
    return "type "+json.dumps(text,ensure_ascii=False)+"\n"


class FieldPath:
    def __init__(self,action):
        self.action=action
        self.used=set()
        self.search=None
        self.awaiting=""
        self.sent_query=False
        self.waits=0
        self.resolved=False
        self.bound_editor=None
        self.plain_search=None
        self.visual=None

    def search_fields(self,job,editors):
        self.plain_search=None
        primary=[el for el in editors if field_proof.search_editor(el)]
        l,t,r,b=win32gui.GetWindowRect(job.app_window)
        plain=[el for el in editors if el.get("role")=="Edit" and not el.get("aid")
               and not el.get("searchRole") and el.get("name","").casefold() in {"搜索","查找","搜索框","search","find"}
               and l<=el["x"] and el["x"]+el["w"]<=r and t<=el["y"]<=t+(b-t)*.32
               and el["w"]>=max(72,el["h"]*2) and 14<=el["h"]<=100]
        if len(primary)+len(plain)>1 and not any(same_control(self.search,e) for e in primary+plain):
            return []
        if len(plain)==1 and not primary:
            self.plain_search=dict(plain[0])
        return primary+plain

    def progress(self,job,phase,caption,done=0):
        if phase!="observed" and not self.action.current(job):
            self.end(job,"window")
        if job.phase!=phase:
            job.phase=phase
            job.progress(caption,True)
        plan=job.dialog.plan
        if tuple(plan.steps)==field_action.STEPS and plan.done<done:
            plan.done=done
            job.publish()

    def end(self,job,cause):
        job.blocker=cause
        job.abort(*job.partial())
        raise asyncio.CancelledError

    async def rows(self,job,*,layout=False,**params):
        if not self.action.current(job):
            self.end(job,"window")
        rows=await job.locator.native.ask(dict(op="find",hwnd=self.action.hwnd,**params))
        if getattr(job.locator.native,"available",None) is False:
            job.decisions["uia_misses"]=job.decisions.get("uia_misses",0)+1
        if not self.action.current(job):
            self.end(job,"window")
        if len(rows)>=48:
            self.end(job,"incomplete_list")
        return [el for el in rows if visible(job,el,layout=layout)]

    def pick(self,job,frame,space,el,label,phase):
        if (not label or len(label)>60 or not self.action.current(job)
                or not visible(job,el) or not frame):
            return None
        if phase in self.used:
            return None
        editor=el if el["role"]=="Edit" and not el.get("name") else None
        hit=locator.native_match([el],center(el),label,bound_editor=editor)
        if not hit or hit.label!=label:
            return None
        xy=Mapping.for_frame(frame).to_shot(hit.x,hit.y)
        if not xy:
            return None
        x,y=xy
        if space=="norm1000":
            x,y=round((x+.5)*1000/frame.width),round((y+.5)*1000/frame.height)
        job.chosen_control=guidance.Option(label,hit.role,(x,y),self.action.hwnd,el["pid"],
            el.get("runtime",""),el.get("state",""),screen=(hit.x,hit.y))
        self.bound_editor=editor
        self.used.add(phase)
        self.awaiting=phase
        self.waits=0
        return 'note '+json.dumps("目标｜"+label,ensure_ascii=False)+'\nclick %d %d\n'%(x,y)

    def waiting(self,phase):
        if self.awaiting==phase and self.waits<3:
            self.waits+=1
            return "wait 180\n"
        return None

    async def next_step(self,job,frame,space):
        self.bound_editor=None
        if self.visual:
            self.visual.choice=None
        a=self.action
        flow=job.dialog.work
        if self.visual and not job.skips and not job.kill.stopped:
            if (flow.effect=="issued" and flow.effect_view is a and self.visual.posted
                    and a.surface is self.visual and a.current(job)):
                if move:=self.visual.move_aside(job,frame,space,"after_send"):
                    return move
                self.visual.posted=False
                await asyncio.sleep(.24)
                await a.observe(job)
            elif flow.pending_write and self.visual.rechecking(job):
                return await self.visual.resume_draft(job,frame,space)
        if flow.effect=="observed":
            self.progress(job,"observed","已核实操作结果",4)
            return 'done "已在指定对象下看到新内容。"\n'
        if self.visual and (flow.effect or flow.pending_write or job.skips):
            self.end(job,"pending_effect" if flow.effect else "input_pending" if flow.pending_write else "field_changed")
        if flow.effect or job.kill.stopped or flow.pending_write or job.skips:
            return None
        if not a.current(job):
            self.end(job,"window")
        if self.visual and self.visual.clicked:
            return await self.visual.next_step(job,frame,space)
        if a.receipt:
            header,existing=await a.visible(job)
            if not header or existing:
                self.end(job,"existing_body" if existing else "target_header")
            if await field_proof.after(job,a.receipt) is not True:
                self.end(job,"field_changed")
            self.progress(job,"submit","原文已核对，正在定位发送按钮",3)
            buttons=await self.rows(job,names=["发送","Send"],edit=False)
            buttons=[el for el in buttons if field_action.send_button(el) and el["pid"]==a.receipt.pid and
                     a.near_editor(*center(el))]
            job.decisions["submit_buttons"]=len(buttons)
            if len(buttons)==1:
                picked=self.pick(job,frame,space,buttons[0],buttons[0]["name"],"submit")
                if picked:
                    return picked
            if not buttons and (wait:=self.waiting("body")):
                return wait
            self.end(job,"submit_unavailable")
        if a.pending:
            return None
        editors=await self.rows(job,edit=True,names=[],fields=True)
        search=self.search_fields(job,editors)
        candidates=[el for el in editors if field_proof.ordinary(el)]
        job.decisions.update(edits=len(editors),search_edits=len(search),ordinary_edits=len(candidates))
        if not (search or candidates or self.search):
            if (not editors and (not self.used or self.visual) and not flow.last_write and not flow.rejoining
                    and getattr(job.locator.native,"available",None) is True):
                import field_surface
                if not self.visual:
                    self.visual=field_surface.Surface(self)
                return await self.visual.next_step(job,frame,space)
            return None
        focused=await job.locator.native.ask(dict(op="focus",x=0,y=0))
        focus=focused[0] if focused else {}
        if not a.current(job):
            self.end(job,"window")
        # Only consider the single editor under a heading matching the exact
        # destination. A named result in a list is insufficient.
        if candidates:
            matches=[]
            for el in candidates[:5]:
                header,already=await a.visible(job,el)
                if header:
                    matches.append((el,already))
            job.decisions["headings"]=len(matches)
            if len(matches)==1 and len(candidates)<=5:
                el,existing=matches[0]
                if existing:
                    self.end(job,"existing_body")
                if not el.get("name"):
                    buttons=await self.rows(job,names=["发送","Send"],edit=False,layout=True)
                    linked=[b for b in buttons if field_action.send_button(b) and b["pid"]==el["pid"]
                            and a.adjacent(el,*center(b))]
                    if len(linked)!=1:
                        self.end(job,"editor_unreadable")
                self.resolved=True
                self.progress(job,"editor","已核实对象，正在核对输入框",1)
                if not same_control(el,focus):
                    if wait:=self.waiting("editor"):
                        return wait
                    return self.pick(job,frame,space,el,el.get("name") or "消息输入框","editor")
                if not field_proof.ordinary(focus):
                    self.end(job,"field_changed")
                if "body" not in self.used:
                    ticket=await field_proof.before(job,a.body)
                    if not ticket:
                        self.end(job,"editor_unreadable")
                    try:
                        if not ticket.matches(job,focus,a.body):
                            self.end(job,"field_changed")
                        empty=await field_proof.after(job,ticket,empty=True)
                        if empty is not True:
                            self.end(job,"draft_present" if empty is False else "editor_unreadable")
                    finally:
                        ticket.retire()
                    self.used.add("body")
                    self.awaiting="body"
                    self.waits=0
                    self.progress(job,"body","输入框已定位，正在核对原文",2)
                    return command(a.body)
                return None
        if self.resolved:
            self.end(job,"target_header")
        if self.awaiting=="result":
            if wait:=self.waiting("result"):
                return wait
            self.progress(job,"heading","正在检查当前对象标题",1)
            return None
        last=flow.last_write
        if (self.search and last and last.hwnd==a.hwnd and last.text==a.item and
                (last.pid,last.runtime)==(self.search["pid"],self.search["runtime"])):
            self.sent_query=True
        if self.sent_query:
            self.progress(job,"result","正在核对精确匹配的结果")
            found=await self.rows(job,names=[a.item],edit=False)
            hits=[el for el in found if el.get("name")==a.item and
                  el.get("role") in {"Button","ListItem","TreeItem","MenuItem"} and
                  el["pid"]==self.search["pid"]]
            job.decisions["exact_rows"]=len(hits)
            if len(hits)>1:
                self.end(job,"duplicate_target")
            if hits:
                return self.pick(job,frame,space,hits[0],a.item,"result")
            return self.waiting("query")
        if len(search)!=1:
            return None
        el=search[0]
        self.progress(job,"search_box","正在定位应用内搜索框")
        if not same_control(el,focus):
            if wait:=self.waiting("search_box"):
                return wait
            label=el["name"] if self.plain_search else "搜索框"
            return self.pick(job,frame,space,el,label,"search_box")
        if not field_proof.search_editor(focus,job) or "query" in self.used:
            return None
        self.search=el
        self.progress(job,"query","搜索框已定位，只查找指定对象")
        ticket=await field_proof.before(job,a.item)
        if not ticket:
            return None
        ticket.lookup=True
        try:
            if not ticket.matches(job,focus,a.item):
                self.end(job,"field_changed")
            empty=await field_proof.after(job,ticket,empty=True)
            if empty is False and await field_proof.after(job,ticket) is True:
                self.sent_query=True
            elif empty is not True:
                self.end(job,"query_occupied")
        finally:
            ticket.retire()
        if not a.current(job):
            self.end(job,"window")
        self.used.add("query")
        self.awaiting="query"
        self.waits=0
        return "wait 120\n" if self.sent_query else command(a.item)
