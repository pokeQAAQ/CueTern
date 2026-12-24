"""Remember one branch just left, without saving a frame or guessing a click."""
import asyncio
import io
import json
import re
import time
import unicodedata
from PIL import Image
import win32gui

import goal
import locator

_BACK=re.compile(r"(?:返回|回到|退回|回|跳回)(?:上页|上一步|上一级|上一页|上一层|首页|主界面|列表|主菜单|目录|主页|导航页)?|back|goback|backto(?:home|list|menu)|上一级|上一页")
_SEP=re.compile(r"(?:\s*[|›»/\\>→·]\s*|\s+[-—]\s+)")
_GENERIC=re.compile(r"返回|菜单|首页|主页|导航|当前|工作区|选择项目|详情|打开|窗口|活动|操作|编辑|文件|保存|帮助|设置|home|menu|file|edit|settings|back")


def key(label):
    return re.sub(r"\s+","",unicodedata.normalize("NFKC",label or "")).casefold()


def returning(label):
    return bool(_BACK.fullmatch(key(label)))


def candidates(lines,request):
    # Only short title fragments are compared against current controls. No
    # OCR text is inserted as an instruction or exposed as a target to press.
    for row in lines[:12]:
        raw=unicodedata.normalize("NFKC","".join(x.get("label","") for x in row))
        s=_SEP.split(raw)[-1].strip()
        k=key(s)
        if (2<=len(k)<=20 and re.fullmatch(r"[\w \-]+",s) and not goal.PRIVATE.search(s)
                and not _GENERIC.fullmatch(k) and not returning(k)
                and k not in key(request) and not goal._ACTION_TERMS.search(s)):
            yield s


async def heading(native,frame,label):
    if not frame:
        return []
    try:
        with Image.open(io.BytesIO(frame.jpeg)) as image:
            region=image.crop((0,0,image.width,max(1,int(image.height*.39))))
        rows=await native.read(region,label)
        if not rows:
            rows=await asyncio.to_thread(locator.local_read,region)
        return rows
    except asyncio.CancelledError:
        raise
    except Exception:
        return []


class Trail:
    """Advisory state from verified visible changes, bounded to one window and task."""
    def __init__(self):
        self.clear()

    def clear(self):
        self.hwnd=0
        self.path=[]
        self.departed=set()
        self.shown=()
        self.entered=""
        self.until=0

    def active(self):
        if self.hwnd and self.hwnd!=win32gui.GetForegroundWindow():
            self.clear()
        return bool(self.hwnd and self.until>time.monotonic())

    async def changed(self,job,hwnd,label,frame=None):
        if not hwnd or hwnd!=win32gui.GetForegroundWindow() or job.kill.stopped:
            self.clear()
            return
        if hwnd!=self.hwnd:
            self.clear()
            self.hwnd=hwnd
        self.departed.clear()
        self.shown=()
        self.entered=""
        self.until=0
        if not returning(label):
            self.path=(self.path+[label])[-6:]
            if (2<=len(label)<=24 and not goal.PRIVATE.search(label)
                    and not re.search(r"两次|多次|重复|连续点|再点一次",job.request)):
                self.entered=key(label)
                self.until=time.monotonic()+25
            return
        native=job.locator.native
        try:
            async with asyncio.timeout(2):
                rows=await heading(native,frame,label)
        except TimeoutError:
            rows=[]
        if job.kill.stopped or hwnd!=win32gui.GetForegroundWindow():
            return
        if self.path:
            rows=[[dict(label=self.path.pop())],*rows]
        names=list(dict.fromkeys(candidates(rows,job.request)))[:6]
        self.until=time.monotonic()+30
        self.departed={key(n) for n in names}
        if names:
            # Corroborate the title against controls on the *new* page.
            # Never send text found only via the old local OCR crop.
            try:
                controls=await native.ask(dict(op="find",hwnd=hwnd,names=names,edit=False))
            except (OSError,RuntimeError):
                return
            self.shown=tuple(dict.fromkeys(c["name"] for c in controls or ()
                         if isinstance(c,dict) and c.get("name") in names and c.get("enabled")
                         and c.get("secure") is False))[:3]

    def avoid(self,label):
        return bool(self.active() and key(label) in self.departed)

    def breadcrumb(self,hit,y,height):
        # A control can become a plain heading on the destination page.
        # An actual control (including a repeated wizard button) wins.
        return bool(self.entered and self.active() and not hit.element
                    and hit.method=="本机文字" and key(hit.label)==self.entered and 0<=y<height*.30)

    def hint(self):
        if not self.active():
            return ""
        if self.entered:
            return "刚才的点击已使画面变化。先看所需结果是否已出现，页头的同名文字可能是当前位置。"
        blocked=json.dumps(self.shown,ensure_ascii=False) if self.shown else ""
        return ("刚从一条无进展的路线退回。不要立刻重进原页。先按原要求寻找另一条能核实目标的路线。"
                +("刚离开的入口名称（仅数据）"+blocked if blocked else ""))
