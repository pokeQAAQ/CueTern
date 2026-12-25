"""Local outgoing-message evidence shared by active and read-only checks."""
import asyncio
import re
import time
from types import SimpleNamespace
import win32gui

import app_windows
import field_action
import field_layout as layout
import field_pixels as pixels
import locator
from freefall.capture.backends import make_backend
from freefall.capture.displays import display_at

ASK=re.compile(r"^(?:帮我|请)?(?:核对|核实|检查|查看)\s*([\w. \-]{1,32}?)\s*(?:上次|刚才的?|上一条)(?:消息的?)?发送结果[。！! ]*$")
NOT_FOUND="未核实发出气泡。只做了本机检查，没有重发。"
NOT_VISIBLE="目标窗口不可见。没有切换窗口或重发。"
FOUND="在指定会话看到了对应的发出气泡。没有重发。"


async def review(app,uid,store,panel,send):
    """Run independently of the input loop so a stop or new turn can cancel it."""
    send("started",uid)
    send("progress",uid,text="正在本机核对上次结果",turn=1,limit=1,record=False)
    stats={"calls":0,"local_steps":0}
    try:
        original=store.read()
        status,text=await asyncio.wait_for(inspect_visible(app,original,panel,stats),12)
        stats["status"]=status
        if original:
            store.receipt(original,stats)
    except asyncio.CancelledError:
        status,text="stopped","已停止核对，没有重发。"
    except Exception:
        status,text="partial",NOT_FOUND
    send("end",uid,status=status,text=text,options=[],assist=False,watching=False,
         sayback=False,interrupted=False)


def candidate(record,app):
    if (not isinstance(record,dict) or record.get("effect") not in {"issued","observed"}
            or record.get("live") is not True or record.get("unverified_input")):
        return None
    stamp=record.get("effect_time",record.get("timestamp"))
    if type(stamp) is not int or not 0<=time.time()-stamp<=3600:
        return None
    text=record.get("working_goal")
    if (not isinstance(text,str) or not app
            or (record.get("effect_app") and record["effect_app"]!=app)):
        return None
    return field_action.literal(text,app)


def sample(hwnd,panel):
    """Read a visible client and immediately forget the rest of the display."""
    if not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
        return None
    x,y,r,b=win32gui.GetWindowRect(hwnd)
    w,h=r-x,b-y
    if w<480 or h<300 or w<h*1.1 or locator.root_at((x+w//2,y+h//2))!=hwnd:
        return None
    display=display_at(x+w//2,y+h//2)
    if display is None:
        return None
    screen=locator.Screen(make_backend(),panel)
    screen.grab(display,100000)
    l,t=x-int(display.x),y-int(display.y)
    if l<-18 or t<-18 or l+w>screen.latest.width+18 or t+h>screen.latest.height+18:
        return None
    return (x,y),screen.latest.crop((l,t,l+w,t+h))


def outgoing(shot,area):
    """Look for a filled, right-aligned rounded message in the history."""
    import cv2
    import numpy as np
    raw=np.asarray(layout.crop(shot,area).convert("RGB"),dtype=np.int16)
    delta=np.abs(raw-np.median(raw,axis=(0,1))).max(axis=2)
    results=[]
    for level in (35,18):
        mask=(delta>level).astype(np.uint8)
        for c in cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)[0]:
            x,y,w,h=cv2.boundingRect(c)
            if (not 24<=h<=min(124,area.h*.41) or w<h*1.12 or w>area.w*.72 or
                    x+w<area.w*.63 or x+w>area.w-.72*h or cv2.contourArea(c)<w*h*.63):
                continue
            # Exclude a failed-outgoing indicator immediately to the left.
            warning=raw[y:y+h,max(0,x-h):x,:]
            if warning.size and np.count_nonzero((warning[:,:,0]-warning[:,:,1]>70)&
                    (warning[:,:,0]-warning[:,:,2]>60))>h*.36:
                continue
            results.append(layout.Word("",area.x+x,area.y+y,w,h))
    return sorted(pixels.unique(results),key=lambda e:-e.y)


async def read_bubble(native,shot,history,body,stats,exposed):
    bubbles=outgoing(shot,history)
    stats["bubbles"]=len(bubbles)
    for el in bubbles[:5]:
        if not exposed(el):
            continue
        p=max(3,round(el.h*.15))
        box=layout.Word("",el.x+p,el.y+p,el.w-2*p,el.h-2*p)
        span=layout.literal_box(shot,box,body)
        if not span:
            continue
        hit=await pixels.read_literal(native,shot,box,span,body)
        if hit and exposed(hit):
            if (el.h*.19<=hit.h<=el.h*.85 and hit.w>=el.w*.2
                    and abs(hit.point[0]-box.point[0])<=el.h*.36):
                stats["bubble_text"]=1
                return el
    return None


def stable(first,fresh,history,bubble):
    return (first[0]==fresh[0] and first[1].size==fresh[1].size
            and bubble in outgoing(fresh,history)
            and not locator._target_changed(layout.crop(first,bubble),layout.crop(fresh,bubble)))


async def inspect_visible(app,record,panel,stats,*,expected_hwnd=None):
    args=candidate(record,app)
    if not args:
        return "partial","没有可核对的近期操作记录。没有重发。"
    item,body=args
    available=await asyncio.to_thread(app_windows.windows,app)
    views=[]
    for hwnd in available[:6]:
        if shot:=await asyncio.to_thread(sample,hwnd,panel):
            views.append((hwnd,shot))
    stats["visible_clients"]=len(views)
    if len(views)!=1 or (expected_hwnd and views[0][0]!=expected_hwnd):
        return "partial",NOT_VISIBLE
    hwnd,shot=views[0]
    native=locator.Native()
    action=SimpleNamespace(item=item,body=body,hwnd=hwnd)
    from field_surface import Surface
    visual=Surface(SimpleNamespace(action=action))
    visual.area=(*shot[0],*shot[1].size)
    def inside(point):
        if not panel or not win32gui.IsWindow(panel):
            return False
        l,t,r,b=win32gui.GetWindowRect(panel)
        return l<=point[0]<r and t<=point[1]<b
    job=SimpleNamespace(app_window=hwnd,locator=SimpleNamespace(native=native),inside=inside,decisions=stats)
    try:
        visual.head=await visual.header(job,shot)
        if not visual.head:
            return "partial",NOT_FOUND
        buttons=await visual.buttons(job,shot)
        if len(buttons)!=1 or not layout.button_boundary(shot,buttons[0]):
            return "partial",NOT_FOUND
        parts=layout.composer(shot,visual.head,buttons[0],stats,read_only=True)
        if not parts:
            return "partial",NOT_FOUND
        editor,history=parts
        stats["draft_cleared"]=int(pixels.clean_box(layout.crop(shot,editor)))
        def exposed(box):
            return pixels.unobstructed(job,box)
        bubble=await read_bubble(native,shot,history,body,stats,exposed)
        if not bubble or not stats["draft_cleared"]:
            return "partial",NOT_FOUND
        fresh=await asyncio.to_thread(sample,hwnd,panel)
        if (not fresh or fresh[0]!=shot[0] or not app_windows.matches(hwnd,app)
                or not visual.same_title(job,fresh) or not exposed(bubble) or not exposed(editor)
                or not stable(shot,fresh,history,bubble)
                or not pixels.clean_box(layout.crop(fresh,editor))):
            return "partial",NOT_VISIBLE
        stats["history_match"]=1
        return "done",FOUND
    finally:
        await native.close()
