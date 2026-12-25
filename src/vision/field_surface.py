"""Local evidence for applications that draw their controls.

A word on screen can identify a navigation target. It never grants permission
to edit, select a person or submit a message by itself.
"""
import asyncio
import math
import re
import time

import win32gui
import win32process
import locator
import guidance
import field_layout
import field_pixels as pixels
import field_receipt
import field_choice
from field_layout import Word,crop,padded
from freefall.act.mapping import Mapping


class VisualTicket:
    """A job-local proof for one click followed by one literal insertion."""
    def __init__(self,surface,box,text,lookup,*,read_only=False):
        self.surface=surface
        self.hwnd=surface.path.action.hwnd
        self.pid=win32process.GetWindowThreadProcessId(self.hwnd)[1]
        self.box=box
        self.runtime="surface:"+("query" if lookup else "body")+":"+str(id(surface))
        self.control=surface.lookup_control if lookup and not read_only else None
        if self.control:
            self.runtime=self.control["runtime"]
        self._expected=text
        self.lookup=lookup
        self.read_only=read_only
        self.expires=time.monotonic()+25

    def retire(self):
        self._expected=""
        self.expires=0

    def matches(self,job,editor,text):
        v=self.surface
        if self.control:
            import field_proof
            if (not editor or self.pid!=self.control.get("pid") or
                    not locator._same_control(self.control,editor) or not field_proof.search_editor(editor,job)):
                return False
        elif editor:
            return False
        return bool(self.expires>time.monotonic() and getattr(job.field_path,"visual",None) is v
                    and v.ticket is self and v.current(job) and self._expected==text
                    and win32process.GetWindowThreadProcessId(self.hwnd)[1]==self.pid
                    and (v.focused(job,self.box) if not self.read_only else
                         not self.lookup and v.rechecking(job) and v.same_title(job,v.take(job)))
                    and pixels.unobstructed(job,self.box))

    async def check(self,job,empty):
        if self.read_only and empty:
            return None
        focus=await job.locator.native.ask(dict(op="focus",x=0,y=0)) if self.control else []
        if not self.matches(job,focus[0] if focus else None,self._expected):
            job.decisions["focus_lost"]=1
            return None
        return await self.surface.value(job,self,empty)


class Surface:
    def __init__(self,path):
        self.path=path
        self.attempted=False
        self.bar=None
        self.lookup_control=None
        self.checked_query=False
        self.choice=None
        self.base=None
        self.area=None
        self.ticket=None
        self.intent=None
        self.clicked=""
        self.pending=None
        self.posted=False
        self.active_box=None
        self.caret=None
        self.custom_focus=None
        self.flicker_at=0
        self.blink_origin=None
        self.placeholder=False
        self.strip=None
        self.reuse=False
        self.result_image=None
        self.head=None
        self.editor=None
        self.history=None
        self.submit=None
        self.title=None
        self.title_pixels=None
        self.initial_history=None
        self.draft=None
        self.refreshed=set()
        self.popup=None
        self.result=None
        self.result_mark=None
        self.result_key=None

    def release(self):
        """Forget chat crops and editing capability at the end of this run."""
        if self.ticket:
            self.ticket.retire()
        self.base=self.result_image=self.title_pixels=self.initial_history=None
        self.draft=self.clean=self.intent=self.ticket=self.pending=self.choice=None
        self.posted=False

    def focused(self,job,box):
        owned,caret=pixels.focus(self.path.action.hwnd,box)
        if not owned:
            return False
        if self.caret:
            return bool(caret)
        return bool(self.custom_focus and pixels.focus_window()==self.custom_focus and self.active_box==box
                    and self.clicked=="editor" and self.same_title(job,self.take(job)))

    def current(self,job):
        if not self.path.action.current(job) or not self.area:
            return False
        shot=pixels.snapshot(job,job.brain.ring.newest())
        return bool(shot and (*shot[0],*shot[1].size)==self.area)

    def take(self,job):
        if not self.current(job):
            self.path.end(job,"window")
        return pixels.snapshot(job,job.brain.ring.newest())

    async def value(self,job,ticket,empty):
        if ticket is not self.ticket or not self.current(job):
            return None
        shot=self.take(job)
        box=ticket.box
        if not ticket.lookup and (self.editor!=box or not self.same_title(job,shot)):
            return None
        if empty:
            if self.active_box!=box or self.intent is None:
                return None
            if self.custom_focus and time.monotonic()-self.flicker_at>2:
                return None
            now=crop(shot,self.strip or pixels.body_box(box,ticket.lookup))
            if self.placeholder:
                _,current=pixels.focus(ticket.hwnd,box)
                aligned=bool(current and math.dist(current,self.caret)<3)
                changed=locator.substantially_changed(self.clean,now)
                return ticket.lookup and aligned and not changed
            if self.custom_focus and self.blink_origin and not pixels.clean_box(now):
                difference=pixels.blink(self.clean,now)
                return bool(difference and math.dist(difference,self.blink_origin)<=2)
            return pixels.clean_box(now) and not locator.substantially_changed(self.clean,now)
        if not ticket.lookup:
            return await self.check_draft(job,shot,ticket)
        region=self.strip or pixels.body_box(box,ticket.lookup)
        seen=await pixels.small_text(job.locator.native,shot,region,ticket._expected)
        correct=bool(pixels.exact(seen,ticket._expected))
        job.decisions["query_read"]=int(correct)
        return (correct and self.current(job)
                and not locator.substantially_changed(crop(shot,region),crop(self.take(job),region)))

    async def check_draft(self,job,shot,ticket):
        a=self.path.action
        if not ticket._expected or ticket._expected!=a.body:
            return False
        _,caret=pixels.focus(a.hwnd,self.editor)
        box=field_layout.literal_box(shot,self.editor,a.body,caret)
        if not box:
            return False
        # All foreground ink must belong to the one literal. OCR of a substring
        # with another line, a pre-existing prefix or a suffix never qualifies.
        margin=max(6,round(box.h*.44))
        region=padded(shot,box,margin)
        proof=crop(shot,region)
        if self.draft and self.draft[0]==box and self.draft[1].tobytes()==proof.tobytes():
            return True
        matches=bool(await pixels.read_literal(job.locator.native,shot,region,box,a.body))
        job.decisions["body_read"]=int(matches)
        if not matches or not self.current(job):
            return False
        fresh=self.take(job)
        if not self.same_title(job,fresh) or locator.substantially_changed(proof,crop(fresh,region)):
            return False
        self.draft=box,proof
        return True

    def move_aside(self,job,frame,space,phase):
        """One hover on blank history background. Never click or use Escape."""
        if phase in self.path.used or not frame or not self.history or not self.current(job):
            return None
        self.path.used.add(phase)
        shot=self.take(job)
        if not self.same_title(job,shot):
            return None
        history=self.history
        for col,row in ((.33,.48),(.42,.68),(.24,.28),(.5,.42)):
            x=round(history.x+col*history.w)
            y=round(history.y+row*history.h)
            patch=Word("",x-17,y-12,34,24)
            if (not pixels.inside(history,patch) or not pixels.unobstructed(job,patch)
                    or not pixels.clean_box(crop(shot,patch))):
                continue
            point=Mapping.for_frame(frame).to_shot(x,y)
            if point:
                sx,sy=point
                if space=="norm1000":
                    sx,sy=round((sx+.5)*1000/frame.width),round((sy+.5)*1000/frame.height)
                job.decisions["pointer_moved"]=1
                return "move %d %d\n"%(sx,sy)
        return None

    async def prepare(self,job,box,lookup):
        a=self.path.action
        owned,native=pixels.focus(a.hwnd,box)
        job.decisions["native_caret"]=int(bool(native))
        if not owned or not self.current(job) or not pixels.unobstructed(job,box):
            self.path.end(job,"field_changed")
        await asyncio.sleep(.24)
        first=crop(self.take(job),box)
        flicker=False
        self.custom_focus=None
        self.blink_origin=None
        unseen=None
        if not native:
            first_event=None
            before=pixels.focus_window()
            for _ in range(15):
                await asyncio.sleep(.096)
                now=crop(self.take(job),box)
                event=pixels.blink(first,now)
                if not event:
                    continue
                if first_event and math.dist(event,first_event)<=2 and before and before==pixels.focus_window():
                    flicker=box.x+event[0],box.y+event[1]
                    self.custom_focus=before
                    self.flicker_at=time.monotonic()
                    self.blink_origin=event
                    unseen=min((first,now),key=lambda img:pixels.ink_extent(img)[0])
                    break
                first_event,first=event,now
        self.strip=None
        self.clean=unseen if unseen is not None and not lookup else crop(self.take(job),pixels.body_box(box,lookup))
        blank=pixels.clean_box(self.clean)
        self.placeholder=False
        self.caret=native
        if not lookup and (native or flicker):
            self.active_box=box
            if not blank:
                if pixels.occlusion(self.clean,job,box)=="pointer":
                    ref=job.brain.ring.newest()
                    if move:=self.move_aside(job,ref,self.space,"uncover"):
                        job.progress("正在移开指针，复核输入框",True)
                        return move
                for _ in range(14):
                    await asyncio.sleep(.16)
                    shot=self.take(job)
                    if not self.same_title(job,shot) or not self.focused(job,box):
                        self.path.end(job,"field_changed")
                    fresh=crop(shot,box)
                    if pixels.clean_box(fresh):
                        self.clean=fresh
                        blank=True
                        self.flicker_at=time.monotonic()
                        break
        if lookup and native:
            shot=self.take(job)
            at_start=0<=native[0]-box.x<=min(box.w*.29,box.h*1.42)
            if at_start:
                self.strip=pixels.entry_strip(box,native)
                self.clean=crop(shot,self.strip)
                blank=pixels.clean_box(self.clean)
                if not blank:
                    labels=await pixels.small_text(job.locator.native,shot,self.strip,"搜索")
                    active=await asyncio.to_thread(pixels.bars,shot[1],shot[0])
                    enclosing=[e for e in active if pixels.inside(e,Word("",*native,1,1))
                               and abs(box.x-e.x)<box.h*.4 and abs(box.h-e.h)<box.h*.3]
                    if len(enclosing)==1:
                        box=self.bar=enclosing[0]
                        self.strip=pixels.entry_strip(box,native)
                        self.clean=crop(shot,self.strip)
                    self.placeholder=pixels.placeholder(box,crop(shot,box),native,labels)
                    job.decisions["hint_empty"]=int(self.placeholder)
                    blank=self.placeholder
                if blank:
                    self.strip=Word("",self.strip.x,self.strip.y,self.strip.w-round(box.h*.77),self.strip.h)
                    self.clean=crop(shot,self.strip)
            else:
                blank=False
        job.decisions["blink"]=int(bool(flicker))
        if not native and (lookup or not flicker):
            self.path.end(job,"editor_unreadable")
        if not blank:
            self.path.end(job,"query_occupied" if lookup else "draft_present")
        if not lookup:
            insertion=native or flicker
            if not self.same_title(job,self.take(job)) or not self.editor or self.editor!=box:
                self.path.end(job,"target_header")
            if job.decisions.get("divider_layout"):
                unit=job.decisions["type_size"]
                in_line=(box.x<=insertion[0]<=box.x+unit*2.5 and box.y<=insertion[1]<=box.y+unit*2)
                if not in_line:
                    self.path.end(job,"editor_unreadable")
            if insertion[0]-box.x>max(box.w*.14,45) or insertion[1]-box.y>max(box.h*.55,42):
                self.path.end(job,"field_changed")
            a.surface=self
        self.active_box=box
        self.intent=a.item if lookup else a.body
        self.ticket=VisualTicket(self,box,self.intent,lookup)
        phase="query" if lookup else "body"
        self.path.used.add(phase)
        self.path.awaiting=phase
        self.path.waits=0
        self.path.progress(job,phase,"正在按原名查找" if lookup else "正在填写并核实原文",0 if lookup else 2)
        import field_path
        return field_path.command(self.intent)

    async def issue(self,job,text,focus=None):
        t=self.ticket
        matched=bool(t and not t.read_only and self.intent==text and t.matches(job,focus,text))
        if matched and await t.check(job,True) is True:
            job.decisions["issue_count"]=job.decisions.get("issue_count",0)+1
            return t

    @staticmethod
    def supports(action):
        token=r"[\u3400-\u9fffA-Za-z0-9]{2,24}"
        return bool(re.fullmatch(token,action.item) and re.fullmatch(token+r"[。！]?",action.body))

    async def from_step(self,job,frame,space,phase,editor):
        """Switch observation methods without replaying any input."""
        import field_path
        import field_proof
        path=self.path
        a=path.action
        flow=job.dialog.work
        self.space=space
        if phase=="choice":
            # A spoken answer starts a new Job, with a new accessibility
            # bridge. Probe it before relying on any previous observation.
            focused=await job.locator.native.ask(dict(op="focus",x=0,y=0))
            if (not a.current(job) or any(e.get("secure") or e.get("toolbar") for e in focused)):
                path.end(job,"result_changed")
        shot=pixels.snapshot(job,frame)
        if (not shot or not self.supports(a) or job.skips or flow.pending_write or flow.effect
                or a.pending or a.receipt or getattr(job.locator.native,"available",False) is not True):
            path.end(job,"editor_unreadable")
        self.attempted=True
        self.area=(*shot[0],*shot[1].size)
        if phase=="choice":
            offer=flow.field_offer
            if (not offer or offer.area!=self.area or not isinstance(editor,Word)
                    or not offer.valid(flow) or flow.field_index is None):
                path.end(job,"result_changed")
            self.bar=editor
        else:
            if not editor:
                path.end(job,"field_changed")
            self.bar=Word("",*(round(editor[k]) for k in ("x","y","w","h")))
        if phase=="result" and "result" in path.used:
            self.clicked="result"
            return await self.open_editor(job,frame,space)
        x,y,w,h=self.area
        bar=self.bar
        if (bar.x<x or bar.y<y or bar.point[0]>x+w*.48 or bar.y>y+h*.32
                or bar.w<max(60,bar.h*2) or not 14<=bar.h<=100
                or not pixels.unobstructed(job,bar)):
            path.end(job,"field_changed")
        self.clicked="search_box"
        if phase=="search_box":
            # The failed UIA probe grants no right to type. Recheck ownership,
            # role, focus, native insertion point and blank pixels first.
            if (not field_proof.search_editor(editor,job) or not field_path.visible(job,editor)
                    or flow.last_write or "query" in path.used):
                path.end(job,"field_changed")
            focused=await job.locator.native.ask(dict(op="focus",x=0,y=0))
            if focused:
                if (not locator._same_control(editor,focused[0])
                        or not field_proof.search_editor(focused[0],job)):
                    path.end(job,"field_changed")
                self.lookup_control=dict(focused[0])
            job.progress("正在用本机画面核实搜索输入位置",True)
            return await self.prepare(job,bar,True)
        # A result list may be drawn even when its search box is an accessible
        # edit. Never type or click the query again while switching to pixels.
        if phase not in {"query","choice"}:
            path.end(job,"field_changed")
        labels=await pixels.small_text(job.locator.native,shot,bar,a.item)
        seen=pixels.exact(labels,a.item)
        if not seen:
            seen=pixels.exact(await pixels.scan(job.locator.native,shot,bar,a.item,color=True),a.item)
        self.checked_query=bool(len(seen)==1 and pixels.inside(bar,seen[0]) and self.current(job)
            and not locator.substantially_changed(crop(shot,bar),crop(self.take(job),bar)))
        job.decisions["query_check"]=int(self.checked_query)
        if not self.checked_query:
            path.end(job,"result_changed" if phase=="choice" else "field_changed")
        self.reuse=True
        self.ticket=VisualTicket(self,bar,a.item,True,read_only=True)
        path.awaiting="query"
        path.waits=0
        return await self.results(job,frame,space)

    async def read(self,job,frame):
        shot=pixels.snapshot(job,frame)
        if not shot:
            return None
        origin,img=shot
        w,h=img.size
        scale=min(1,math.sqrt(590000/(w*h)),1190/w,825/h)
        source=img if scale==1 else img.resize((round(w*scale),round(h*scale)))
        native=job.locator.native
        rows=list(pixels.words(await native.read(source,"搜索"),origin,scale))
        if not self.path.action.current(job):
            self.path.end(job,"window")
        rows=[e for e in rows if e.h>=6 and e.w>=5 and pixels.unobstructed(job,e)]
        area=(*origin,w,h)
        if self.area and self.area!=area:
            self.path.end(job,"window")
        self.area=area
        fields=await asyncio.to_thread(pixels.bars,img,origin)
        marked=[]
        filled=[]
        for box in fields:
            if (box.point[0]>=area[0]+area[2]*.48 or box.y>area[1]+area[3]*.17
                    or not self.path.action.current(job) or not pixels.unobstructed(job,box)):
                continue
            seen=[e for e in rows if pixels.is_search(e.name) and pixels.inside(box,e)]
            if not seen:
                labels=await pixels.small_text(native,shot,box,"搜索")
                seen=[e for e in labels if pixels.is_search(e.name)]
                rows+=seen
                if not seen and pixels.exact(labels,self.path.action.item) and box.point[0]<area[0]+area[2]*.4:
                    filled.append(box)
            if seen:
                marked.append(box)
        lines=[]
        if not marked and not filled:
            try:
                lines=await asyncio.to_thread(locator.local_read,img)
            except (OSError,ValueError,RuntimeError,ImportError):
                lines=[]
            more=[e for e in pixels.words(lines,origin) if pixels.unobstructed(job,e)]
            rows+=more
            marked=[b for b in fields if b.point[0]<area[0]+area[2]*.48 and
                    any(pixels.inside(b,e) and pixels.is_search(e.name) for e in more)]
        if not self.path.action.current(job):
            self.path.end(job,"window")
        if len(marked)==1 and not self.bar:
            self.bar=marked[0]
        elif len(filled)==1 and not marked and not self.bar and not self.clicked:
            self.bar=filled[0]
            self.reuse=True
        groups=pixels.classify(rows,area,self.path.action)
        search,send,targets,bodies,auth=groups
        job.decisions.update(vision_reads=job.decisions.get("vision_reads",0)+1,
                             visual_search=len(search),visual_auth=int(auth))
        return area,groups

    async def results(self,job,frame,space):
        path=self.path
        a=path.action
        if not self.reuse:
            last=job.dialog.work.last_write
            if not last or last.runtime!=self.ticket.runtime or last.text!=a.item:
                path.end(job,"input_sent" if job.dialog.work.pending_write else "field_changed")
        path.progress(job,"result","正在匹配本机搜索结果")
        await asyncio.sleep(.28)
        shot=self.take(job)
        x,y,w,h=self.area
        box=self.bar
        top=box.y+box.h+3
        pane=Word("",max(x,box.x-box.h//2),top,min(x+w-box.x,box.w+round(box.h*2.1)),y+h-top-5)
        img=crop(shot,pane)
        if self.result_image and not locator.substantially_changed(self.result_image,img):
            if wait:=path.waiting("query"):
                return wait
            path.end(job,"target")
        self.result_image=img
        native=job.locator.native
        rows=await pixels.scan(native,shot,pane,a.item,color=True)
        marks=pixels.profile_marks(shot,pane)
        if len(pixels.exact(rows,a.item))>1 or not pixels.result_rows(a.item,rows,pane,marks):
            rows+=await pixels.scan(native,shot,pane,a.item)
        if len(pixels.exact(rows,a.item))>1 or not pixels.result_rows(a.item,rows,pane,marks):
            rows+=list(pixels.words(await asyncio.to_thread(locator.local_read,img),(pane.x,pane.y)))
        if not self.current(job):
            path.end(job,"window")
        possible=pixels.exact(rows,a.item)
        hits=pixels.result_rows(a.item,rows,pane,marks)
        unresolved=pixels.unresolved(rows,possible,hits,marks)
        job.decisions.update(exact_rows=len(possible),result_hits=len(hits),reused_query=int(self.reuse),
                             unresolved_rows=len(unresolved),ignored_rows=max(0,len(possible)-len(hits)-len(unresolved)),
                             row_checks=job.decisions.get("row_checks",0)+1)
        if not hits:
            if job.dialog.work.field_offer:
                path.end(job,"result_changed")
            if wait:=path.waiting("query"):
                return wait
            path.end(job,"target")
        if locator.substantially_changed(img,crop(self.take(job),pane)):
            if wait:=path.waiting("query"):
                return wait
            path.end(job,"field_changed")
        anchors=[pixels.avatar(hit,marks) for hit in hits]
        keys=[pixels.row_key(shot,mark) for mark in anchors]
        index=field_choice.resolve(path,job,"pixels",keys,uncertain=bool(unresolved),
                                   bar=self.bar,area=self.area)
        self.result=hits[index]
        self.result_mark=anchors[index]
        self.result_key=keys[index]
        if self.result_key!=pixels.row_key(self.take(job),self.result_mark):
            path.end(job,"result_changed")
        self.bind_result(job,self.result)
        return self.pick(job,frame,space,self.result,"result",a.item)

    def bind_result(self,job,el):
        """A drop-down may have its own non-activating top-level window."""
        main=job.app_window
        p=el.point
        hwnd=locator.root_at(p)
        self.popup=None
        if hwnd==main:
            return
        if (not hwnd or job.inside(p) or self.reuse and not self.checked_query
                or not self.ticket or not self.ticket.lookup):
            self.path.end(job,"covered")
        owner=win32gui.GetAncestor(hwnd,3)
        other=win32process.GetWindowThreadProcessId(hwnd)
        current=win32process.GetWindowThreadProcessId(main)
        same_pid=current[1]==other[1]
        linked=owner==main or win32gui.GetWindow(hwnd,4)==main
        l,t,r,b=win32gui.GetWindowRect(hwnd)
        x,y,w,h=self.area
        bar=self.bar
        below=(abs(l-bar.x)<=bar.h*1.7 and abs(t-(bar.y+bar.h))<=bar.h*1.6 and
               r-l<=w*.69 and r<=x+w and b<=y+h+bar.h and t<el.y)
        job.decisions["row_link"]=int(linked and same_pid and below)
        if not (linked and same_pid and below and self.current(job)):
            self.path.end(job,"covered")
        self.popup=hwnd,(l,t,r,b)

    def owns_popup(self,job,main,hwnd,point):
        if (not self.popup or self.popup[0]!=hwnd or not self.choice or self.choice[1]!="result"
                or not self.result or self.choice[2]!=self.result or self.clicked!="search_box"
                or math.dist(self.result.point,point)>4 or main!=job.app_window or not self.current(job)):
            return False
        try:
            return bool(win32gui.GetWindowRect(hwnd)==self.popup[1] and win32gui.IsWindowVisible(hwnd)
                    and win32process.GetWindowThreadProcessId(hwnd)[1]==self.ticket.pid
                    and (win32gui.GetAncestor(hwnd,3)==main or win32gui.GetWindow(hwnd,4)==main))
        except (OSError,win32gui.error):
            return False

    async def header(self,job,shot):
        a=self.path.action
        native=job.locator.native
        x,y,w,h=self.area
        left=max(x+round(w*.26),self.bar.x+self.bar.w if self.bar else x)
        if x+w-left<.31*w:
            return None
        region=Word("",left,y,x+w-left,round(h*.165))
        candidates=pixels.exact(await pixels.scan(native,shot,region,a.item),a.item)
        if not candidates:
            raw=await asyncio.to_thread(locator.local_read,crop(shot,region))
            candidates=pixels.exact(pixels.words(raw,(region.x,region.y)),a.item)
        candidates=[e for e in candidates if pixels.unobstructed(job,e) and e.x>=left
                    and e.point[0]<x+w*.78 and e.h>=10]
        job.decisions["headings"]=len(candidates)
        if len(candidates)!=1:
            return None
        head=candidates[0]
        title=padded(shot,head,round(head.h*.65),round(head.h*.36))
        check=pixels.exact(await pixels.small_text(native,shot,title,a.item),a.item)
        if not check:
            wide=padded(shot,head,round(head.h*1.65),round(head.h*.7))
            check=pixels.exact(await pixels.scan(native,shot,wide,a.item,color=True),a.item)
        if not check:
            lines=await asyncio.to_thread(locator.local_read,crop(shot,title).resize((title.w*2,title.h*2)))
            check=pixels.exact(pixels.words(lines,(title.x,title.y),2),a.item)
        ok=bool(len(check)==1 and abs(check[0].w-head.w)<head.w*.2 and
                math.dist(check[0].point,head.point)<max(5,head.h*.38))
        job.decisions["title_read"]=int(ok)
        if not ok:
            return None
        self.title=title
        self.title_pixels=crop(shot,title)
        return head

    async def buttons(self,job,shot):
        x,y,w,h=self.area
        width=min(round(w*.4),420)
        height=min(round(h*.21),235)
        region=Word("",x+w-width,y+h-height,width,height)
        rows=await pixels.scan(job.locator.native,shot,region,"发送")
        found=pixels.classify(rows,self.area,self.path.action)[1]
        if not found:
            more=await asyncio.to_thread(locator.local_read,crop(shot,region))
            rows+=list(pixels.words(more,(region.x,region.y)))
            found=pixels.classify(rows,self.area,self.path.action)[1]
        found=[e for e in found if pixels.unobstructed(job,e) and e.h>=9]
        job.decisions["submit_buttons"]=len(found)
        return found

    def same_title(self,job,shot):
        return bool(self.head and self.title and self.title_pixels and pixels.unobstructed(job,self.head)
                    and not locator._target_changed(self.title_pixels,crop(shot,self.title)))

    async def open_editor(self,job,frame,space):
        path=self.path
        a=path.action
        path.progress(job,"heading","正在核对目标标题",1)
        await asyncio.sleep(.33)
        shot=self.take(job)
        self.head=await self.header(job,shot)
        if not self.head:
            if wait:=path.waiting("result"):
                return wait
            path.end(job,"target_header")
        found=await self.buttons(job,shot)
        if len(found)!=1:
            path.end(job,"editor_unreadable")
        button=found[0]
        job.decisions["button_shape"]=int(bool(field_layout.button_boundary(shot,button)))
        layout=field_layout.composer(shot,self.head,button,job.decisions,read_only=self.rechecking(job))
        if not layout or not self.same_title(job,self.take(job)):
            path.end(job,"editor_unreadable")
        self.editor,self.history=layout
        self.submit=button
        path.progress(job,"editor","已核对标题，正在检查输入框",1)
        blank=pixels.clean_box(crop(shot,self.editor))
        job.decisions["editor_blank"]=int(blank)
        history_box=Word("",self.history.x+self.history.w//3,self.history.y,
                         self.history.w-self.history.w//3,self.history.h)
        if pixels.exact(await pixels.scan(job.locator.native,shot,history_box,a.body),a.body):
            path.end(job,"existing_body")
        if not pixels.unobstructed(job,self.editor):
            path.end(job,"editor_unreadable")
        if self.rechecking(job):
            if blank:
                path.end(job,"input_pending")
            return await self.read_back(job,frame,space)
        if not blank:
            path.end(job,"draft_present")
        return self.pick(job,frame,space,self.editor,"editor","消息输入框")

    def remember_post(self,job,editor,pending):
        """Keep a link to this job's one completed insertion, never its ticket."""
        if (editor is self.ticket and not editor.lookup and not editor.read_only
                and self.clicked=="editor" and self.pending is None and pending and pending.sent
                and (pending.hwnd,pending.pid,pending.runtime,pending.text)==
                    (editor.hwnd,editor.pid,editor.runtime,self.path.action.body)):
            self.pending=pending

    def owns_post(self,job):
        a=self.path.action
        flow=job.dialog.work
        p=self.pending
        return bool(p and p.sent and "body" in self.path.used and not job.skips
                    and p.hwnd==a.hwnd and p.text==a.body and (p.runtime,p.pid)==a.pending
                    and p.pid==win32process.GetWindowThreadProcessId(a.hwnd)[1]
                    and (p is flow.pending_write or (p is flow.last_write and a.receipt is self.ticket)))

    def rechecking(self,job):
        flow=job.dialog.work
        if (flow.effect or flow.mode!="new" or not self.path.action.current(job) or job.skips
                or getattr(job.field_path,"visual",None) is not self):
            return False
        if self.pending is not None:
            return self.clicked in {"editor","reveal"} and self.owns_post(job)
        origin=getattr(job.dialog,"draft_origin",0)
        return bool(type(origin) is int and 0<origin<=time.time()<=origin+900
                    and self.clicked in {"result","reveal"} and not self.reuse and not flow.pending_write)

    def can_refocus(self,job,shot):
        if (not self.rechecking(job) or not self.same_title(job,shot)
                or not pixels.unobstructed(job,self.editor)):
            return False
        x,y=self.editor.point
        pad=max(15,job.decisions["type_size"])
        area=Word("",x-pad,y-pad,2*pad,2*pad)
        return bool(self.editor.h>=area.h and self.editor.w>=area.w and pixels.clean_box(crop(shot,area))
                    and pixels.occlusion(crop(shot,self.editor),job,self.editor)=="popup")

    def allow_refocus(self,job,cmd):
        # Keep the pending-write lock. The only allowed click is the center of
        # the very same editor, with a linked, non-overlapping suggestion pane.
        return bool(self.pending is job.dialog.work.pending_write and self.pending
                    and self.choice==("消息输入框","reveal",self.editor)
                    and self.clicked=="editor" and self.current(job) and not self.path.action.receipt
                    and cmd.verb=="click" and cmd.args.get("button","left")=="left"
                    and cmd.args.get("count",1)==1 and self.can_refocus(job,self.take(job)))

    async def read_back(self,job,frame,space):
        """Verify every glyph in the existing field, without issuing new text."""
        path=self.path
        a=path.action
        if not self.rechecking(job) or not self.current(job) or not self.editor:
            path.end(job,"input_pending")
        shot=self.take(job)
        if not self.same_title(job,shot) or not pixels.unobstructed(job,self.editor):
            path.end(job,"field_changed")
        job.decisions["rechecked"]=1
        path.progress(job,"body","正在核对输入框中的原文",2)
        self.intent=None
        self.ticket=VisualTicket(self,self.editor,a.body,False,read_only=True)
        if await self.ticket.check(job,False) is not True:
            self.ticket.retire()
            shot=self.take(job)
            if "reveal" not in path.used and self.can_refocus(job,shot):
                job.decisions["linked_popup"]=1
                job.progress("正在核对被建议列表遮住的草稿",True)
                return self.pick(job,frame,space,self.editor,"reveal","消息输入框")
            path.end(job,"input_pending" if self.pending else "draft_present")
        if not self.rechecking(job) or not self.same_title(job,self.take(job)):
            path.end(job,"field_changed")
        a.surface=self
        a.receipt=self.ticket
        path.used.add("body")
        job.decisions["draft_reused"]=1
        if self.pending:
            flow=job.dialog.work
            if flow.pending_write is not self.pending:
                path.end(job,"input_pending")
            flow.last_write=self.pending
            flow.pending_write=None
            job.edit_issue=""
            job.blocker=""
            job.save()
        return await self.submit_step(job,frame,space)

    async def resume_draft(self,job,frame,space):
        if self.clicked=="reveal":
            if move:=self.move_aside(job,frame,space,"uncover_draft"):
                return move
            await asyncio.sleep(.18)
        return await self.read_back(job,frame,space)

    async def visible(self,job):
        if (getattr(getattr(job,"field_path",None),"visual",None) is not self or
                not self.current(job) or self.editor is None):
            return False,False
        shot=self.take(job)
        if not self.same_title(job,shot) or not pixels.unobstructed(job,self.editor):
            return False,False
        if not job.dialog.work.effect:
            return True,False
        if not self.draft or not pixels.clean_box(crop(shot,self.editor)):
            return True,False
        job.decisions["draft_cleared"]=1
        old=((self.history.x,self.history.y),self.initial_history)
        def changed(el):
            return (pixels.unobstructed(job,el)
                    and locator._target_changed(crop(old,el),crop(shot,el)))
        bubble=await field_receipt.read_bubble(job.locator.native,shot,self.history,
                                               self.path.action.body,job.decisions,changed)
        if not bubble:
            return True,False
        # A submitted click is not a delivery acknowledgement. Wait for a
        # second paint to exclude transient text, stale rows and error badges.
        await asyncio.sleep(.16)
        fresh=self.take(job)
        if (self.same_title(job,fresh) and pixels.unobstructed(job,self.editor)
                and pixels.clean_box(crop(fresh,self.editor)) and pixels.unobstructed(job,bubble)
                and field_receipt.stable(shot,fresh,self.history,bubble)):
            job.decisions["history_match"]=1
            return True,True
        return True,False

    def eligible(self,job,hit):
        a=self.path.action
        if (not self.choice or self.choice[1]!="submit" or self.choice[2]!=self.submit or
                not self.ticket or self.ticket.lookup or a.receipt is not self.ticket or not self.draft
                or (not self.ticket.read_only and self.clicked!="editor")
                or not self.ticket.matches(job,None,a.body)
                or self.submit.point!=(hit.x,hit.y) or hit.method!="本机文字" or hit.element
                or not self.same_title(job,self.take(job)) or getattr(job,"draft",False)
                or self.choice[0]!=hit.label or not pixels.unobstructed(job,self.submit)
                or not field_layout.button_boundary(self.take(job),self.submit)):
            return False
        return True

    async def submit_step(self,job,frame,space):
        import field_proof
        path=self.path
        a=path.action
        if ("submit" in path.used or a.receipt is not self.ticket or not self.draft or
                not self.current(job) or job.dialog.work.effect or job.dialog.work.pending_write):
            path.end(job,"field_changed")
        if await field_proof.after(job,a.receipt) is not True:
            path.end(job,"field_changed")
        path.progress(job,"submit","原文已核对，正在复核发送按钮",3)
        shot=self.take(job)
        found=await self.buttons(job,shot)
        if (len(found)!=1 or math.dist(found[0].point,self.submit.point)>self.submit.h or
                not field_layout.button_boundary(shot,found[0]) or not self.same_title(job,self.take(job))):
            path.end(job,"submit_unavailable")
        self.submit=found[0]
        if await field_receipt.read_bubble(job.locator.native,shot,self.history,a.body,
                                           job.decisions,lambda el: pixels.unobstructed(job,el)):
            path.end(job,"existing_body")
        self.initial_history=crop(shot,self.history)
        label="发送" if "发送" in pixels.compact(self.submit.name) else "Send"
        return self.pick(job,frame,space,self.submit,"submit",label)

    def pick(self,job,frame,space,el,phase,label):
        path=self.path
        shot=pixels.snapshot(job,frame)
        if not shot or phase in path.used:
            path.end(job,"field_changed")
        if not pixels.unobstructed(job,el) and not (phase=="result" and self.popup and el==self.result):
            path.end(job,"covered")
        xy=Mapping.for_frame(frame).to_shot(*el.point)
        if not xy:
            path.end(job,"target")
        x,y=xy
        if space=="norm1000":
            x,y=round((x+.5)*1000/frame.width),round((y+.5)*1000/frame.height)
        self.choice=(label,phase,el)
        self.base=crop(shot,el)
        role="Composer" if phase in {"editor","reveal"} else "Caption"
        job.chosen_control=guidance.Option(label,role,(x,y),job.app_window,0,"",screen=el.point)
        path.awaiting=phase
        path.used.add(phase)
        path.waits=0
        return 'note '+guidance.encoded('目标｜'+label)+'\nclick %d %d\n'%(x,y)

    def hit(self,job,frame,label,point):
        if not self.choice:
            return None
        expected,phase,el=self.choice
        shot=pixels.snapshot(job,frame)
        if (not shot or label!=expected or math.dist(point,el.point)>4 or job.inside(el.point)
                or not locator.owns_point(job,job.app_window,el.point,locator.root_at(el.point))
                or locator.substantially_changed(self.base,crop(shot,el))):
            raise locator.Changed("应用内目标已经变化。")
        if phase=="result" and (not self.result_mark or
                self.result_key!=pixels.row_key(shot,self.result_mark)):
            raise locator.Changed("匹配项发生变化，未选择。")
        if phase in {"editor","reveal"}:
            clear=pixels.clean_box(crop(shot,el)) if phase=="editor" else self.can_refocus(job,shot)
            if not self.same_title(job,shot) or not clear:
                raise locator.Changed("编辑位置已经变化。")
            return locator.Hit(*el.point,label,"本机布局","Edit")
        return locator.Hit(*el.point,label,"本机文字")

    def refresh_unposted(self,job):
        if not self.choice or job.dialog.work.effect:
            return
        _,phase,_=self.choice
        if self.clicked==phase or phase in self.refreshed or phase=="submit":
            return
        self.refreshed.add(phase)
        self.path.used.discard(phase)
        self.result_image=None
        if not self.clicked:
            self.attempted=False
            self.bar=None
            self.reuse=False

    async def next_step(self,job,frame,space):
        path=self.path
        a=path.action
        self.space=space
        if self.clicked=="search_box" and self.bar and "query" not in path.used:
            return await self.prepare(job,self.bar,True)
        if (self.reuse or self.ticket and self.ticket.lookup) and "result" not in path.used:
            return await self.results(job,frame,space)
        if self.clicked=="result":
            return await self.open_editor(job,frame,space)
        if self.clicked in {"editor","reveal"}:
            if a.receipt:
                return await self.submit_step(job,frame,space)
            if self.clicked=="reveal":
                return await self.resume_draft(job,frame,space)
            if "body" in path.used:
                path.end(job,"field_changed")
            return await self.prepare(job,self.editor,False)
        if self.attempted:
            path.end(job,"field_changed")
        self.attempted=True
        if not self.supports(a):
            path.end(job,"editor_unreadable")
        job.progress("正在本机辨认应用内文字",True)
        found=await self.read(job,frame)
        if not found:
            path.end(job,"window")
        area,(search,send,targets,bodies,auth)=found
        if auth:
            path.end(job,"login")
        if self.reuse:
            path.awaiting="query"
            return await self.results(job,frame,space)
        if self.bar:
            return self.pick(job,frame,space,self.bar,"search_box","搜索")
        path.end(job,"editor_unreadable")
