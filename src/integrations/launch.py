"""Direct launch for a short allowlist. Never pass speech, screen text or model output to a shell."""
import asyncio
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
import os
import re
import subprocess
import time
import win32gui
import win32process
import winreg

SYSTEM=Path(os.environ["WINDIR"])/"System32"
MUMU="MuMu模拟器"


def installations():
    """Read product locations, never execute uninstall strings or shortcuts."""
    products={}
    for hive in (winreg.HKEY_LOCAL_MACHINE,winreg.HKEY_CURRENT_USER):
        for view in (winreg.KEY_WOW64_64KEY,winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive,r"Software\Microsoft\Windows\CurrentVersion\Uninstall",
                                    0,winreg.KEY_READ|view) as base:
                    for i in range(winreg.QueryInfoKey(base)[0]):
                        try:
                            with winreg.OpenKey(base,winreg.EnumKey(base,i)) as item:
                                title=str(winreg.QueryValueEx(item,"DisplayName")[0]).strip()
                                if not re.fullmatch(r"(?:网易)?(?:MuMu(?:模拟器|Player)(?: [0-9.]+)?|UU远程|UU加速器|MEmu(?: Play)?)",title,re.I):
                                    continue
                                for field in ("InstallLocation","DisplayIcon"):
                                    try:
                                        raw=str(winreg.QueryValueEx(item,field)[0])
                                        p=Path(os.path.expandvars(re.sub(r",\s*-?\d+$","",raw).strip(' "')))
                                        if not p.is_absolute() or not re.fullmatch(r"[A-Za-z]:",p.drive):
                                            continue
                                        folder=p if field=="InstallLocation" else p.parent
                                        products.setdefault(title.casefold().removeprefix("网易"),[]).append(folder)
                                    except OSError:
                                        pass
                        except OSError:
                            continue
            except OSError:
                continue
    return products


PRODUCTS=installations()


def product(prefix,folder,exe):
    for title,dirs in PRODUCTS.items():
        if title.startswith(prefix.casefold()):
            for base in dirs:
                for candidate in (base/exe,base/Path(exe).name):
                    if candidate.is_file():
                        return candidate
    locations=[Path(os.environ[k])/folder/exe for k in ("ProgramFiles","ProgramFiles(x86)","LOCALAPPDATA") if k in os.environ]
    return next((x for x in locations if x.is_file()),locations[0])


TARGETS={
    "记事本":(SYSTEM/"notepad.exe",("notepad.exe",)),
    "计算器":(SYSTEM/"calc.exe",("calculatorapp.exe","calculator.exe","calc.exe")),
    "画图":(SYSTEM/"mspaint.exe",("mspaint.exe",)),
    MUMU:(product("mumu","MuMuPlayer","nx_main/MuMuNxMain.exe"),("mumunxmain.exe","mumunxlauncher.exe")),
    "UU加速器":(product("uu加速器","Netease/UU","uu_launcher.exe"),("uu_launcher.exe","uu.exe")),
    "UU远程":(product("uu远程","GameViewer","GameViewer.exe"),("gameviewer.exe",)),
}
EARLY={"记事本","计算器","画图"}
REFOCUS_ONLY={MUMU}
OPEN=re.compile(r"^(?:好的?[，,。 ]*)?(?:请|先|帮我|麻烦|给我|你|现在|直接|再|把|去|就)*(?:打开|启动|运行|切换到|切到)(?:一下|这个|我的|一个|Windows|网易|\s)*",re.I)
NEXT=re.compile(r"^[，,。；、\s]*(?:然后|接着|并且|再帮我|之后|并|再|接下来|顺便|输入|写下|写入|搜索|查找|点开|在里面|把|帮我|启动|打开|新建|在里边|将|用它)")
AMBIGUOUS=re.compile(r"(?:悠悠|优优|呦呦|U\s*U|有有|游游|游戏)(?:\s*[,，、]\s*流?)?\s*模拟器",re.I)
PREFIX=re.compile(r"^(?:打开|启动|运行)?(记事本|计算器|画图|MuMu模拟器|MuMu|UU加速器|UU远程)",re.I)


def app_request(text,early=False):
    """Only a complete launch request or a fully spoken first clause is executable."""
    text=text.strip()
    opened=OPEN.match(text)
    if not opened:
        return None
    part=text[opened.end():]
    m=PREFIX.match(part)
    if not m:
        return None
    name=next((key for key in TARGETS if m[1].lower()==key.lower()),MUMU)
    remainder=part[m.end():].strip(" \t\r\n。！？!，,；;、")
    # The ASR may produce a complete, punctuated name well before the next
    # verb. Only existing emulator windows may be focused on such a boundary.
    if (early and name in REFOCUS_ONLY and not remainder and
            re.fullmatch(r"MuMu模拟器\s*[,，、]",part,re.I)):
        return name,""
    if remainder in {"吧","就行","即可","谢谢","就可以了","好么","好吗"}:
        remainder=""
    if remainder and not NEXT.match(remainder):
        return None
    if early and (name not in EARLY|REFOCUS_ONLY or not remainder or not re.match(r"^(?:然后|接着|再|之后|并且|启动|输入|写下|写入).+",remainder)
                  or re.search(r"不要|取消|不用|不对|别|算了|是说|而是|错了",remainder)):
        return None
    return name,remainder


def ambiguous_apps(text):
    # Use the actual installed names. A phonetic resemblance never selects an app.
    if not AMBIGUOUS.search(text) or MUMU.lower() in text.lower():
        return []
    if re.search(r"不(?:要|用|是)|别(?:打开|启动)|关掉|关闭|卸载|移除|删除",text):
        return []
    if not re.search("打开|启动|运行|我要|切到|模拟器[。 ！!]*$",text):
        return []
    return [n for n in (MUMU,"UU加速器","UU远程") if TARGETS[n][0].is_file()]


def resolve_choice(text,options,previous):
    if not options:
        return text
    pick=re.fullmatch(r"(?:我选|选择|选)?第?([1-3一二两三])(?:个|项)?[。.!！]?",text.strip())
    n=int(pick[1]) if pick and pick[1].isdigit() else ("零一二三".index(pick[1].replace("两","二")) if pick else 0)
    candidate=options[n-1] if 0<n<=len(options) else ""
    value=re.sub(r"^(?:我想要|我说的是|就是|打开|要|我选|选择|选|是|我要)","",text.strip("。!！ ")).lower()
    if not candidate:
        candidate=next((n for n in options if n.lower()==value),"")
    if not candidate:
        return text
    rest=AMBIGUOUS.split(previous,maxsplit=1)[-1].strip(" ，。；,!")
    return "打开"+candidate+("，"+rest if rest and NEXT.match(rest) else "")


_kernel=ctypes.WinDLL("kernel32",use_last_error=True)
_kernel.OpenProcess.argtypes=(wintypes.DWORD,wintypes.BOOL,wintypes.DWORD)
_kernel.OpenProcess.restype=wintypes.HANDLE
_kernel.QueryFullProcessImageNameW.argtypes=(wintypes.HANDLE,wintypes.DWORD,wintypes.LPWSTR,ctypes.POINTER(wintypes.DWORD))
_kernel.CloseHandle.argtypes=(wintypes.HANDLE,)


def identity(hwnd):
    pid=win32process.GetWindowThreadProcessId(hwnd)[1]
    handle=_kernel.OpenProcess(0x1000,False,pid)
    if not handle:
        return None
    try:
        size=wintypes.DWORD(32768)
        buf=ctypes.create_unicode_buffer(size.value)
        if _kernel.QueryFullProcessImageNameW(handle,0,buf,ctypes.byref(size)):
            return Path(buf.value)
    finally:
        _kernel.CloseHandle(handle)


def windows(name):
    binary,names=TARGETS[name]
    matches=[]
    def check(hwnd,_):
        try:
            if (not win32gui.IsWindowVisible(hwnd) or not win32gui.GetWindowTextLength(hwnd)
                    or win32gui.GetWindowLong(hwnd,-20) & (0x80|0x08000000)):
                return
            if name=="文件资源管理器" and win32gui.GetClassName(hwnd) not in {"CabinetWClass","ExploreWClass"}:
                return
            path=identity(hwnd)
            if path and path.name.lower() in names:
                # Reject an unrelated program that merely adopted the same file name.
                if name in EARLY:
                    if not any(path.is_relative_to(base) for base in (SYSTEM,Path(os.environ["ProgramFiles"])/"WindowsApps")):
                        return
                elif not path.is_relative_to(binary.parent):
                    return
                matches.append(hwnd)
        except Exception:
            return
    win32gui.EnumWindows(check,None)
    def area(h):
        try:
            l,t,r,b=win32gui.GetWindowRect(h)
            return (r-l)*(b-t)
        except Exception:
            return 0
    return sorted(matches,key=area,reverse=True)


@dataclass
class Launch:
    name:str
    started:float
    existing:int=0


def begin(name, *, cancelled=lambda:False,existing_only=False):
    path,_=TARGETS[name]
    if not path.is_file() or cancelled():
        return None
    found=windows(name)
    if cancelled():
        return None
    if found:
        return Launch(name,time.monotonic(),found[0])
    if existing_only:
        return None
    args=[str(path)]
    if name in {"Edge","Chrome","Firefox"}:
        args.append("about:blank")
    subprocess.Popen(args,cwd=str(path.parent),stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,close_fds=True)
    return Launch(name,time.monotonic())


async def verify(ticket,job,focus,timeout=None):
    deadline=ticket.started+(timeout if timeout is not None else 16 if ticket.name==MUMU else 6)
    last_focus=0
    while not job.kill.stopped:
        candidates=await asyncio.to_thread(windows,ticket.name)
        if job.kill.stopped:
            break
        if candidates:
            front=win32gui.GetForegroundWindow()
            if front in candidates and not win32gui.IsIconic(front):
                return front
            if time.monotonic()-last_focus>.65:
                focus(candidates[0])
                last_focus=time.monotonic()
        if time.monotonic()>=deadline:
            return None
        await asyncio.sleep(.15)
    raise asyncio.CancelledError()


async def wait_for_target(panel,kill,request_focus,timeout=.95):
    """WPF may still own the foreground when a spoken or typed command arrives."""
    started=time.monotonic()
    retried=False
    while not kill.stopped:
        foreground=win32gui.GetForegroundWindow()
        if foreground and foreground!=panel and win32gui.IsWindow(foreground) and not win32gui.IsIconic(foreground):
            return foreground
        elapsed=time.monotonic()-started
        if elapsed>timeout:
            return None
        if not retried and elapsed>.12:
            retried=True
            request_focus(0)
        await asyncio.sleep(.025)
    raise asyncio.CancelledError()
