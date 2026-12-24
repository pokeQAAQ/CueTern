"""Local, typed adapter for the installed MuMu manager.

Only enumerating instances, starting, showing or stopping one identified instance and
checking/launching a named, already installed game are exposed. No shell,
ADB, arbitrary package ID, coordinate clicks, account actions or installs.
"""
import asyncio
from dataclasses import dataclass
import json
from pathlib import Path
import re
import subprocess
import time
import win32gui
import win32process
import launch

HOME=launch.TARGETS[launch.MUMU][0].parent
CLI=HOME/"mumu-cli.exe"
DEVICE=HOME.parent/"nx_device"
GAME_IDS={"com.bilibili.fatego","com.aniplex.fategrandorder",
          "com.aniplex.fategrandorder.en","com.xd.fategrandorder"}
MAX_START=90


class DeviceError(RuntimeError):
    pass


@dataclass(frozen=True)
class Instance:
    index:str
    name:str
    running:bool
    ready:bool
    pid:int=0
    hwnd:int=0
    main:bool=False


def number(value):
    try:
        return int(str(value or "0"),0)
    except (TypeError,ValueError):
        return 0


def main_handle(item):
    h=item.get("main_wnd")
    if isinstance(h,str) and re.fullmatch("[0-9a-fA-F]{1,16}",h):
        return int(h,16)
    return number(h or item.get("main_window_handle") or item.get("win_handle") or item.get("player_window"))


def instances(doc):
    if "index" in doc:
        doc={str(doc["index"]):doc}
    result=[]
    for key,item in doc.items():
        if not isinstance(item,dict) or not str(key).isascii() or not str(key).isdigit():
            continue
        index=str(item.get("index",key))
        if index!=str(key) or not re.fullmatch(r"[0-9]{1,4}",index) or item.get("error_code",0):
            continue
        name=re.sub(r"[\r\n|｜]","",str(item.get("name") or "安卓设备"))[:36]
        result.append(Instance(index,name,item.get("is_process_started") is True,
                              item.get("is_android_started") is True,
                              number(item.get("pid") or item.get("process_id") or item.get("player_pid")),
                              main_handle(item),
                              item.get("is_main") is True))
    return sorted(result,key=lambda d:int(d.index))


async def cli(*args):
    p=await asyncio.create_subprocess_exec(str(CLI),*args,cwd=str(HOME),
        stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
        creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        async with asyncio.timeout(8):
            raw,_=await p.communicate()
    finally:
        if p.returncode is None:
            try:
                p.kill()
            except ProcessLookupError:
                pass
            await p.wait()
    if len(raw)>4000000:
        raise DeviceError("MuMu 返回的状态过大。")
    try:
        s=raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        s=raw.decode("gb18030",errors="replace")
    try:
        doc=json.loads(s.strip() or "{}")
    except ValueError:
        raise DeviceError("无法读取 MuMu 的设备状态。")
    if not isinstance(doc,dict):
        raise DeviceError("MuMu 的设备状态格式发生了变化。")
    if p.returncode or doc.get("errcode",0) or doc.get("error_code",0):
        code=number(doc.get("errcode") or doc.get("error_code") or p.returncode)
        raise DeviceError("MuMu 暂时无法完成此操作（错误 "+str(code)+"）。")
    return doc


async def devices():
    return instances(await cli("info","-v","all"))


async def state(index):
    if not re.fullmatch(r"[0-9]{1,4}",index):
        raise DeviceError("没有匹配的 MuMu 设备。")
    found=instances(await cli("info","-v",index))
    if len(found)!=1 or found[0].index!=index:
        raise DeviceError("MuMu 设备已经变化，请重新指定。")
    return found[0]


def same_device(device,latest):
    """Index reuse and a restarted instance both invalidate a pending close."""
    return (device.index==latest.index and device.name==latest.name and
            (not device.pid or device.pid==latest.pid) and
            (not device.hwnd or device.hwnd==latest.hwnd))


async def close_device(device,check,progress,*,grace=1.6,timeout=22):
    """One native shutdown after an explicit request. Never kill an emulator process."""
    check()
    latest=await state(device.index)
    if not (latest.ready or latest.running):
        return False
    if not same_device(device,latest) or not (latest.hwnd or latest.pid):
        raise DeviceError("这台模拟器的进程已经变化。请重新指定要关闭的模拟器。")
    # Allow a spoken correction right up to dispatch, including ASR onset.
    progress("即将关闭 "+device.name+"，可随时说「取消」",True)
    until=time.monotonic()+grace
    while time.monotonic()<until:
        check()
        await asyncio.sleep(min(.06,max(0,until-time.monotonic())))
    check()
    before=await state(device.index)
    if not (before.ready or before.running):
        return False
    if not same_device(latest,before) or not re.fullmatch(r"[0-9]{1,4}",before.index):
        raise DeviceError("设备已更换，已放弃关闭。")
    check()
    await cli("control","-v",before.index,"shutdown")
    end=time.monotonic()+timeout
    progress("正在核实模拟器是否关闭",True)
    while True:
        check()
        after=await state(before.index)
        check()
        if after.name!=before.name:
            raise DeviceError("设备发生变化，无法核实刚才的关闭结果。")
        if not (after.running or after.ready):
            return True
        if time.monotonic()>=end:
            raise DeviceError("已发送关闭请求，模拟器还在运行。可以说「查看模拟器状态」。")
        await asyncio.sleep(.45)


async def control(index,kind,game=""):
    if not re.fullmatch(r"[0-9]{1,4}",index):
        raise DeviceError("没有匹配的 MuMu 设备。")
    if kind in ("show_window","launch") and not game:
        return await cli("control","-v",index,kind)
    if kind in ("info","launch") and game in GAME_IDS:
        return await cli("control","-v",index,"app",kind,"-pkg",game)
    raise DeviceError("不支持这项模拟器操作。")


async def installed_games(index):
    if not re.fullmatch(r"[0-9]{1,4}",index):
        raise DeviceError("未选中有效设备。")
    apps=await cli("control","-v",index,"app","info","--installed")
    # Inspect locally and drop unrelated app names immediately.
    return sorted(pkg for pkg in GAME_IDS if pkg in apps)


def window(device):
    """Select the Android device shell, never the management window."""
    candidates=[]
    def visit(hwnd,_):
        try:
            if not win32gui.IsWindowVisible(hwnd):
                return
            pid=win32process.GetWindowThreadProcessId(hwnd)[1]
            if device.pid and pid!=device.pid and device.hwnd!=hwnd:
                return
            path=launch.identity(hwnd)
            if not path or not path.is_relative_to(DEVICE) or path.name.lower()!="mumunxdevice.exe":
                return
            l,t,r,b=win32gui.GetWindowRect(hwnd)
            if not win32gui.GetWindowTextLength(hwnd) or win32gui.GetWindowLong(hwnd,-20)&(0x80|0x08000000):
                return
            if not (device.pid or device.hwnd==hwnd) and device.name not in win32gui.GetWindowText(hwnd):
                return
            candidates.append((hwnd==device.hwnd,(r-l)*(b-t),hwnd))
        except Exception:
            return
    win32gui.EnumWindows(visit,None)
    return max(candidates)[-1] if candidates else 0


class MuMu:
    def __init__(self,job):
        self.job=job

    def check(self):
        if self.job.kill.stopped:
            raise asyncio.CancelledError()

    async def boot(self,device,timeout=MAX_START):
        self.check()
        latest=await state(device.index)
        if latest.name!=device.name:
            raise DeviceError("设备已更改，请重新核对。")
        self.check()
        if not latest.running and not latest.ready:
            self.job.progress("正在给 "+latest.name+" 开机",True)
            await control(latest.index,"launch")
        started=time.monotonic()
        announced=-1
        while True:
            self.check()
            if latest.ready:
                self.job.progress("已核实安卓系统启动完成",True)
                return latest
            elapsed=time.monotonic()-started
            if elapsed>=timeout:
                raise DeviceError("安卓系统还没准备好。说「继续」会重新检查开机状态。")
            if int(elapsed)//3!=announced:
                announced=int(elapsed)//3
                self.job.progress(("安卓正在启动" if latest.running else "正在等待设备启动")+" · "+str(int(elapsed))+" 秒")
            await asyncio.sleep(.55 if elapsed<6 else 1)
            self.check()
            latest=await state(device.index)
            if latest.name!=device.name:
                raise DeviceError("设备已更改，请重新核对。")

    async def foreground(self,device):
        self.check()
        handle=await asyncio.to_thread(window,device)
        self.check()
        if handle and win32gui.GetForegroundWindow()==handle and not win32gui.IsIconic(handle):
            return True
        try:
            await control(device.index,"show_window")
        except DeviceError:
            pass
        for i in range(14):
            self.check()
            hwnd=await asyncio.to_thread(window,device)
            self.check()
            if hwnd:
                if win32gui.GetForegroundWindow()==hwnd and not win32gui.IsIconic(hwnd):
                    return True
                if i in (0,2,6,10):
                    self.job.focus_target(hwnd)
            await asyncio.sleep(.17)
        return False

    async def game(self,device,package):
        self.check()
        if package not in GAME_IDS:
            raise DeviceError("没有匹配的应用。")
        async def status():
            self.check()
            return (await control(device.index,"info",package)).get("state","")
        before=await status()
        if before in ("not_installed",""):
            raise DeviceError("这个设备上找不到已安装的 FGO。")
        self.check()
        if before not in ("foreground","in_foreground","active","running","started"):
            self.job.progress("正在启动 FGO",True)
            await control(device.index,"launch",package)
        last=""
        for _ in range(15):
            self.check()
            last=await status()
            if last in ("foreground","in_foreground","active","running","started"):
                self.job.progress("MuMu 已报告 FGO 正在运行",True)
                return last
            await asyncio.sleep(.65)
        raise DeviceError("已发出启动请求，但 MuMu 还没有确认 FGO 正在运行。")
