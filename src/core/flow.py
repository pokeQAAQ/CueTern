"""Per-conversation goal, explicit progress and bounded recovery.

User intent survives a temporary worker job, a spoken interjection, or the
user completing a step by hand. Coordinates and screen data are memory-only.
"""
from collections import deque
from dataclasses import replace
import re
import time
from intents import parse, command, technical, device_request
from steer import key
import launch


def choose(text,options):
    clean=key(text)
    if not clean or not options:
        return None
    match=re.fullmatch(r"(?:我说的是|我要的是|我选|我要|就选|选|选择|点击|点|开|打开)?第?([一二两三四五六七八九]|[1-9]\d?)(?:个|项|条|台|号|个选项)?",clean)
    if match:
        n=int(match[1]) if match[1].isdigit() else "零一二三四五六七八九".index(match[1].replace("两","二"))
        if 0<n<=len(options):
            return n-1
    stripped=re.sub(r"^(?:我想要|我选|就选|选择|选|打开|启动|切换到|我要|我说的是|点击|点|就用|用)","",clean)
    names=[key(x) for x in options]
    if names.count(stripped)==1:
        return names.index(stripped)
    directional=re.fullmatch(r"(?:最|靠)?([上下左右])(?:面|边|方|侧)?(?:的|那个|那一个|那项|的那个|的那一个|的那台)?(?:吧|啊)?",stripped)
    if directional:
        found=[i for i,n in enumerate(names) if n.startswith(directional[1])]
        if len(found)==1:
            return found[0]
    if stripped in {"国服","日服","英文版","繁中版"}:
        match=[i for i,n in enumerate(names) if n=="fgo"+stripped]
        if len(match)==1:
            return match[0]
    if stripped in {"最后一个","最后一项","最后一台"}:
        return len(options)-1
    return None


def blocked_name(text):
    s=key(text)
    s=re.sub(r"^(?:打开|点击|双击|选择|启动|单击|切到|点按|进入)","",s)
    return re.sub(r"(?:按钮|图标|未开机|选项卡|菜单项|输入框控件)$","",s)[:60]


class Recovery:
    """Limit both extra model crops and automated retries of the same step."""
    def __init__(self):
        self.zooms=deque(maxlen=10)
        self.attempts=0
        self.blocked=""
        self.reason=""
        self.point=None
        self.foreground=0
        self.area=None
        self.allow_handoff=False
        self.manual_target=""
        self.ask_count=0
        self.last_question=""
        self.delivered=0
        self.manual_point=None

    def progressed(self):
        self.attempts=0
        self.blocked=self.reason=self.manual_target=""
        self.allow_handoff=False
        self.point=self.area=self.manual_point=None
        self.foreground=0
        self.zooms.clear()
        self.ask_count=0
        self.last_question=""
        self.delivered=0

    def can_zoom(self,label,point,crop):
        from PIL import Image
        view=crop.convert("L").resize((16,10),Image.Resampling.BILINEAR).tobytes()
        name=blocked_name(label)
        now=time.monotonic()
        # Avoid paying for the same visual question again and again, even when
        # the model renames the same icon or moves its guess by a few pixels.
        for old,xy,shape,stamp in self.zooms:
            if now-stamp>120:
                continue
            near=abs(xy[0]-point[0])<=56 and abs(xy[1]-point[1])<=45
            similar=sum(abs(a-b) for a,b in zip(view,shape))/len(view)<11
            if near and (name==old or similar):
                return False
        if len(self.zooms)>=2:
            return False
        self.zooms.append((name,tuple(point),view,now))
        return True

    def failed(self,label,reason):
        self.attempts+=1
        self.blocked=label[:60] or "这个控件"
        self.reason=str(reason)[:110]
        return self.attempts

    def already_handled(self,label,point):
        if not self.manual_target:
            return False
        same=blocked_name(label)==blocked_name(self.manual_target)
        if self.manual_point and point:
            near=abs(point[0]-self.manual_point[0])<60 and abs(point[1]-self.manual_point[1])<40
            return same or near and blocked_name(label) in {"目标","按钮","图标",""}
        return same

    def repeated_question(self,question):
        name=key(question.split("｜",1)[0])
        self.ask_count=self.ask_count+1 if self.last_question==name else 1
        self.last_question=name
        return self.ask_count>1

    def guidance(self):
        if self.manual_target:
            return "用户已手动处理“"+self.manual_target+"”。先核对现状，只做余下步骤，严禁重复刚才的操作。"
        if self.blocked:
            return ("上一次无法定位“"+self.blocked+"”。不要重复这个位置。优先换用键盘导航或另一个可见入口。"
                    "不得用命令行、脚本或绕过授权。如果操作已完成就只报告核实结果。")
        return ""


class Work:
    def __init__(self):
        self.goal=""
        self.strategy=None
        self.planning=None
        self.field_session=None
        self.field_offer=None
        self.field_index=None
        self.field_reply=""
        self.bound_app=None
        self.close_hint=None
        self.field_stamp=0
        self.pending_write=None
        self.last_write=None
        self.rejoining=False
        self.effect=""
        self.effect_app=""
        self.effect_time=0
        self.effect_view=None
        self.action=None
        self.android=False
        self.utterance=""
        self.mode=""
        self.local_choice=None
        self.selected={}
        self.close_requested=False
        self.sequence=None
        self.last_search=None
        self.prior_search=None
        self.revise_window=None
        self.advance=""
        self.native_complete=""
        self.recovery=Recovery()
        self.click_guard=None

    def begin(self,dialog,msg):
        incoming=msg.get("text","").strip()
        spoken=bool(msg.get("spoken"))
        status=dialog.status
        previous=self.goal
        recovery=self.recovery
        hint,self.close_hint=self.close_hint,None
        if (hint and status=="asked" and not dialog.restored and dialog.live and msg.get("live") is True
                and not msg.get("point") and previous==hint[0] and 0<=time.monotonic()-hint[1]<=30):
            import app_windows
            incoming=app_windows.complete_close(previous,incoming) or incoming
        self.utterance=incoming
        self.mode=command(incoming) if incoming else "continue"
        if self.field_offer or self.field_reply or status in {"partial","asked"}:
            import field_choice
            if field_choice.respond(self,dialog,msg):
                return
        if (self.field_session and not self.mode and incoming and dialog.live and msg.get("live") is True
                and status in {"partial","paused","unverified"} and not dialog.restored
                and not msg.get("point") and not self.local_choice and not dialog.after_stop):
            import field_action
            if updated:=field_action.revision(self,incoming):
                self.goal=updated
                self.mode="continue"
                self.recovery=Recovery()
                recovery=self.recovery
                self.click_guard=None
        self.rejoining=(self.mode in {"continue","retry"} and status in {"paused","partial","unverified","error","limit"}
                        and not dialog.restored and not msg.get("point") and dialog.live and msg.get("live") is True)
        if not self.rejoining:
            self.planning=None
            self.field_session=None
        self.revise_window=None
        if status=="stopped" or dialog.restored or msg.get("live") is not True or msg.get("point"):
            self.last_search=None
        self.prior_search=None
        if self.last_search and incoming and not self.mode:
            query,hwnd,browser,stamp=self.last_search
            self.last_search=None
            if status in {"done","paused","running","unverified"} and time.monotonic()-stamp<=75:
                from pilot import revise_search
                revised=revise_search(incoming,query)
                if revised:
                    self.revise_window=hwnd,browser
                    incoming=revised
                elif status=="done":
                    self.prior_search=(query,hwnd,browser,stamp)
        self.advance=""
        self.native_complete=""
        technical_wait=bool(recovery.allow_handoff or (recovery.blocked and recovery.delivered) or technical(dialog.reply))
        if msg.get("_handback"):
            self.mode="handled"
        if status=="stopped" and incoming:
            previous=""
            self.sequence=None
            self.click_guard=None
            self.local_choice=None
            self.recovery=Recovery()
        if self.local_choice and status=="asked":
            kind,choices,values=self.local_choice
            pick=choose(incoming,choices)
            if pick is None and self.mode in {"retry","continue"}:
                if len(values)==1 and kind=="browser" and self.mode=="retry":
                    pick=0
                else:
                    self.mode="clarify"
                    return
            if pick is not None and previous:
                self.selected[kind]=values[pick]
                if kind=="browser" and self.action:
                    self.action=replace(self.action,name=values[pick])
                self.local_choice=None
                self.mode="choice"
                return
        if previous and status in ("paused","asked","error","stopped","unverified","limit","running","done","partial"):
            if self.mode=="handled" and (technical_wait or status in ("paused","running","unverified")):
                recovery.manual_target=recovery.blocked or "刚才那一步"
                self.click_guard=None
                recovery.manual_point=recovery.point
                recovery.allow_handoff=False
                recovery.attempts=0
                recovery.zooms.clear()
                self.advance="用户已处理当前步骤，正在核对新状态"
                return
            if self.mode in ("retry","continue") and (status!="asked" or technical_wait):
                recovery.allow_handoff=False
                if self.mode=="retry":
                    self.advance="我会换一种方式继续"
                return
        if not incoming:
            return
        request=(device_request(incoming,spoken=spoken,android_context=self.android) or
                 parse(incoming,spoken=spoken,android_context=self.android))
        if not request and spoken and len(incoming)<65 and self.android and re.fullmatch(
                r"(?:你自己|请|帮我|你|先|直接|把它)*(?:开机|启动|打开|开|开起来)(?:吧|啊|它|一下)*",key(incoming)):
            request=parse("打开MuMu模拟器")
        self.mode="new"
        self.bound_app=None
        self.field_stamp=0
        self.strategy=None
        self.planning=None
        self.field_session=None
        self.pending_write=None
        self.last_write=None
        self.rejoining=False
        self.effect=""
        self.effect_app=""
        self.effect_time=0
        self.effect_view=None
        self.local_choice=None
        self.selected={}
        self.goal=incoming
        self.action=request
        self.sequence=None
        if msg.get("live") is True and not msg.get("point") and not self.local_choice:
            from sequence import compile_steps
            self.sequence=compile_steps(incoming,spoken)
            if self.sequence:
                self.action=request=None
                self.android=False
        if status=="done" or key(incoming)!=key(previous):
            self.click_guard=None
        self.close_requested=bool(request and request.kind=="emu_close" and msg.get("live") is True)
        if request:
            self.android=request.kind in {"android","focus","emu_status","emu_close"} and request.name==launch.MUMU
            if request.kind=="android":
                self.goal="启动 MuMu 模拟器"+(" 并打开 FGO" if request.app else "")+("，"+request.tail if request.tail else "")
        elif launch.app_request(incoming):
            self.android=False
        if request or status in ("done","stopped") or self.recovery.manual_target:
            self.recovery=Recovery()
        elif self.recovery.blocked and command(incoming)=="" and status=="asked":
            # A new explicit goal can replace a failed action. A mere "try
            # again" never resets the retry ledger.
            if len(incoming)>3 and not blocked_name(self.recovery.blocked) in key(incoming):
                self.recovery=Recovery()

    def remember_choice(self,kind,labels,values):
        self.local_choice=(kind,tuple(labels),tuple(values))

    def restore(self,dialog,obj):
        self.goal=str(obj.get("working_goal") or "")
        if not self.goal:
            self.goal=next((x for x in reversed(dialog.requests) if not command(x)),dialog.requests[0])
        self.action=(device_request(self.goal,spoken=bool(obj.get("spoken_goal",False))) or
                     parse(self.goal,spoken=bool(obj.get("spoken_goal",False))))
        self.android=bool(self.action and self.action.kind in {"android","focus","emu_status","emu_close"})
        # A restored goal never supplies a fresh close instruction.
        self.close_requested=False
        if obj.get("unverified_input") is True:
            # A restart cannot recover a field identity or an editing capability.
            self.pending_write=True
        if obj.get("sequence") is not None and dialog.live:
            from sequence import compile_steps
            seq=compile_steps(self.goal,spoken=bool(obj.get("spoken_goal")))
            if seq and [s.text[:64] for s in seq.steps]==dialog.plan.steps:
                seq.index=max(0,min(int(obj["sequence"]),len(seq.steps)))
                seq.awaiting_field=bool(obj.get("pending_input"))
                seq.delivered=bool(seq.index)
                seq.restored=True
                self.sequence=seq
                self.action=None
        if dialog.status=="asked" and technical(dialog.reply):
            target=re.search(r"「([^」]{1,60})」",dialog.reply)
            self.recovery.blocked=target[1] if target else "上一步"
