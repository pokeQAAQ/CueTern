"""Find ordinary Windows apps by executable identity, never by document titles.

Only a named, registered, locally signed GUI can be started. Registry entries
are hints to files, never command lines. No window text or user data is read.
"""
import asyncio
import ctypes
from ctypes import wintypes as wt
from functools import lru_cache
import os
from pathlib import Path
import re
import stat
import subprocess
import time
import unicodedata
import uuid
import winreg

import win32api
import win32gui
import win32process
import launch


_DANGEROUS=re.compile(
    r"^(?:cmd|wt|conhost|pwsh|mmc|control|reg|rundll32|regsvr32|explorer|runas|mshta|mstsc|"
    r"wsl|bash|zsh|sh|pythonw?\d*|javaw?|node|ruby|perl|cscript|wscript|py|schtasks|sc|net|at|"
    r"taskmgr|regedit|services|eventvwr|msiexec|certutil|msconfig|diskpart|taskschd|compmgmt|powershellise|"
    r"msbuild|winget|adb|putty|ssh|curl|wget|rmdir|dism|执行|运行|设置)$|"
    r"powershell|terminal|commandprompt|commandprocessor|commandline|wscript|scripthost|"
    r"setup|unins|install|updat(?:e|er)|elevat|administrator|managementconsole|controlpanel|"
    r"registryeditor|taskmanager|consolehost|命令提示符|命令行|管理工具|管理员|任务管理器|"
    r"注册表|控制面板|终端|脚本|安装|卸载|升级|更新|系统设置|磁盘管理|计算机管理|资源管理器|控制台")
_NAME=re.compile(r"[\w\u3400-\u9fff .+()#&-]{1,80}")
_EXPLICIT=re.compile(r"(?:打开|启动|调出|开启|切换到|切到|进入|运行)(?:一下|一个|我的|电脑版|软件|应用)?$")
_DENY=re.compile(r"别(?:再|打|启|切|进|用|去|在|给|帮)|不要|不用|不许|无需|不想|禁止|取消|停止|假如|如果|否则|"
                 r"怎么|如何|为什么|是否|能否|等我|先不|暂不|只是|示例|输入|搜索|查找|复制|粘贴|打字|[?？]")
_AT=re.compile(r"(?:在|到|用|从|回到|去|把|通过|查看|帮我|给我|请|[,。!、;])(?:我的|电脑版|软件|应用)?$")
_QUOTED=re.compile(r"""「[^」]*」|『[^』]*』|“[^”]*”|‘[^’]*’|"[^"]*"|'[^']*'""")
_NEXT=re.compile(r"^(?:[,。!、;]|然后|并|之后|接着|里面|中|里|内|上|的|帮我|请|吧|一下|"
                 r"查找|搜索|搜一下|查看|找到|打开|选择|点击|看看|给|群|聊天|消息|窗口|切换|告诉我)")
_GENERIC={"应用","软件","程序","窗口","浏览器","网页","游戏","文件","文件夹","桌面","消息","联系人",
          "聊天","群聊","项目","记录","列表","小组","表格","文档","main","client","app","desktop","browser"}
_APPS=r"Software\Microsoft\Windows\CurrentVersion"


def _normal(value):
    return re.sub(r"\s+","",unicodedata.normalize("NFKC",value).casefold()).removesuffix(".exe")


def _name(value):
    if (not isinstance(value,str) or not _NAME.fullmatch(value.strip())
            or re.search(r"(?:^|\s)--?\w|[.]exe\s|[.](?:cmd|bat|vbs|js|ps1|msi|msc|lnk)\s*$",value,re.I)):
        return ""
    name=_normal(value)
    if not name or not re.search(r"\w",name) or _DANGEROUS.search(name):
        return ""
    return name


def _file(value,*,icon=False):
    if not isinstance(value,str) or not value or len(value)>1024:
        return None
    raw=os.path.expandvars(value.strip())
    if icon:
        raw=re.sub(r",\s*-?\d+$","",raw).strip()
    if raw.startswith('"') and raw.endswith('"'):
        raw=raw[1:-1]
    if (not re.fullmatch(r'[A-Za-z]:\\[^:\x00-\x1f"<>|*?]+\.exe',raw,re.I)
            or re.search(r"\.exe(?:\s|,)|(?:^|\\)\.{1,2}\\",raw,re.I)):
        return None
    path=Path(raw)
    if (not _name(path.stem) or path.is_relative_to(launch.SYSTEM.parent)
            or any(part.lower() in {"temp","tmp","downloads","$recycle.bin"} for part in path.parts)):
        return None
    return path


def _value(key,field):
    try:
        value,kind=winreg.QueryValueEx(key,field)
        return value if kind in (winreg.REG_SZ,winreg.REG_EXPAND_SZ) else ""
    except OSError:
        return ""


@lru_cache(maxsize=2)
def _registered(period):
    records={}
    for hive in (winreg.HKEY_LOCAL_MACHINE,winreg.HKEY_CURRENT_USER):
        for view in (winreg.KEY_WOW64_64KEY,winreg.KEY_WOW64_32KEY):
            for source in ("App Paths","Uninstall"):
                try:
                    with winreg.OpenKey(hive,_APPS+"\\"+source,0,winreg.KEY_READ|view) as root:
                        for i in range(winreg.QueryInfoKey(root)[0]):
                            try:
                                name=winreg.EnumKey(root,i)
                                with winreg.OpenKey(root,name) as key:
                                    if source=="App Paths":
                                        path=_file(_value(key,""))
                                        if not path or path.name.casefold()!=name.casefold():
                                            continue
                                        title=path.stem
                                    else:
                                        path=_file(_value(key,"DisplayIcon"),icon=True)
                                        title=_value(key,"DisplayName")
                                        if not path or not _name(title):
                                            continue
                                    path=_local(path)
                                    if path:
                                        records.setdefault(path,set()).update((_name(title),_name(path.stem)))
                            except OSError:
                                continue
                except OSError:
                    continue
    return records


def _catalog():
    return _registered(int(time.monotonic()/30))


_drive=ctypes.WinDLL("kernel32").GetDriveTypeW
_drive.argtypes=(wt.LPCWSTR,)
_drive.restype=wt.UINT
_dwm=ctypes.WinDLL("dwmapi").DwmGetWindowAttribute
_dwm.argtypes=(wt.HWND,wt.DWORD,ctypes.c_void_p,wt.DWORD)
_dwm.restype=ctypes.c_long


def _local(path,hops=0):
    """Resolve local installation junctions without traversing a UNC target."""
    if hops>4 or _file(str(path))!=path or _drive(path.anchor)!=3:  # DRIVE_FIXED
        return None
    try:
        for part in (*reversed(path.parents),path):
            info=part.lstat()
            if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                if part==path or info.st_reparse_tag!=stat.IO_REPARSE_TAG_MOUNT_POINT:
                    return None
                target=str(part.readlink()).removeprefix("\\\\?\\")
                if not re.match(r"^[A-Za-z]:\\",target):
                    return None
                return _local(Path(target)/path.relative_to(part),hops+1)
        if stat.S_ISREG(info.st_mode):
            return path
    except (OSError,ValueError):
        pass
    return None


def _stamp(path):
    if _local(path)!=path:
        return None
    try:
        info=path.lstat()
        return info.st_dev,info.st_ino,info.st_mtime_ns,info.st_size
    except OSError:
        return None


@lru_cache(maxsize=128)
def _metadata(path,stamp):
    """A console program or elevated tool is not a chat or document target."""
    if not stamp:
        return ()
    try:
        with path.open("rb") as file:
            header=file.read(64)
            if len(header)!=64 or header[:2]!=b"MZ":
                return ()
            file.seek(int.from_bytes(header[60:64],"little"))
            pe=file.read(94)
            if (len(pe)!=94 or pe[:4]!=b"PE\0\0" or pe[23]&0x20 or pe[92:94]!=b"\x02\0"):
                return ()
        names={_name(path.stem)}
        for lang,cp in win32api.GetFileVersionInfo(str(path),r"\VarFileInfo\Translation"):
            for field in ("ProductName","FileDescription","OriginalFilename"):
                value=win32api.GetFileVersionInfo(str(path),fr"\StringFileInfo\{lang:04x}{cp:04x}\{field}")
                if value and _DANGEROUS.search(_normal(value)):
                    return ()
                if field!="OriginalFilename" and value and _name(value):
                    names.add(_name(value))
        resource=win32api.LoadLibraryEx(str(path),0,0x22)  # data and image resources only
        try:
            manifest=win32api.LoadResource(resource,24,1).replace(b"\x00",b"").lower()
            if (not re.search(rb"""<requestedexecutionlevel\b[^>]*\blevel\s*=\s*["']asinvoker["']""",manifest)
                    or re.search(rb"""requireadministrator|highestavailable|uiaccess\s*=\s*["']true""",manifest)):
                return ()
        finally:
            win32api.FreeLibrary(resource)
        return tuple(names)
    except (OSError,ValueError,TypeError,OverflowError,win32api.error):
        return ()


class _FileInfo(ctypes.Structure):
    _fields_=[("size",wt.DWORD),("path",wt.LPCWSTR),("file",wt.HANDLE),("subject",ctypes.c_void_p)]


class _TrustData(ctypes.Structure):
    _fields_=[("size",wt.DWORD),("policy",ctypes.c_void_p),("sip",ctypes.c_void_p),
              ("ui",wt.DWORD),("revoke",wt.DWORD),("choice",wt.DWORD),
              ("info",ctypes.POINTER(_FileInfo)),("action",wt.DWORD),("state",wt.HANDLE),
              ("url",wt.LPWSTR),("flags",wt.DWORD),("context",wt.DWORD),("signature",ctypes.c_void_p)]


_verify=ctypes.WinDLL("wintrust").WinVerifyTrust
_verify.argtypes=(wt.HWND,ctypes.c_void_p,ctypes.POINTER(_TrustData))
_verify.restype=ctypes.c_long
_policy=ctypes.create_string_buffer(uuid.UUID("00AAC56B-CD44-11D0-8CC2-00C04FC295EE").bytes_le)


@lru_cache(maxsize=128)
def _signed(path,stamp):
    # GENERIC_VERIFY_V2. WTD_UI_NONE and CACHE_ONLY_URL_RETRIEVAL avoid a
    # network lookup or certificate dialog. Never add a trust exception.
    info=_FileInfo(ctypes.sizeof(_FileInfo),str(path))
    data=_TrustData(size=ctypes.sizeof(_TrustData),ui=2,choice=1,info=ctypes.pointer(info),flags=0x1010)
    return bool(stamp and _verify(-1,_policy,ctypes.byref(data))==0)


def _identity(path,name,*,starting=False):
    stamp=_stamp(path)
    labels=_metadata(path,stamp)
    registered=_catalog().get(path,())
    exact=name in registered or (not starting and name in labels)
    return bool(labels and exact and _signed(path,stamp))


def _box(hwnd):
    if not win32gui.IsWindow(hwnd) or not win32gui.IsWindowVisible(hwnd):
        return 0
    if (win32gui.GetWindow(hwnd,4) or win32gui.GetWindowLong(hwnd,-16)&0x40000000
            or win32gui.GetWindowLong(hwnd,-20)&(0x80|0x08000000)):
        return 0
    cloaked=wt.DWORD()
    if not _dwm(hwnd,14,ctypes.byref(cloaked),ctypes.sizeof(cloaked)) and cloaked.value:
        return 0
    l,t,r,b=win32gui.GetWindowPlacement(hwnd)[-1] if win32gui.IsIconic(hwnd) else win32gui.GetWindowRect(hwnd)
    return (r-l)*(b-t) if r-l>=180 and b-t>=120 else 0


def matches(hwnd:int,app:str)->bool:
    """The handle still belongs to a matching ordinary desktop application."""
    name=_name(app)
    if not hwnd or not name:
        return False
    try:
        path=launch.identity(hwnd) if _box(hwnd) else None
        return bool(path and _identity(path,name) and launch.identity(hwnd)==path)
    except (OSError,ValueError,win32gui.error):
        return False


def _visible():
    front=win32gui.GetForegroundWindow()
    results=[]
    def visit(hwnd,_):
        try:
            area=_box(hwnd)
            if area:
                path=launch.identity(hwnd)
                if path:
                    results.append((hwnd==front,not win32gui.IsIconic(hwnd),area,hwnd,path))
        except (OSError,ValueError,win32gui.error):
            pass
    try:
        win32gui.EnumWindows(visit,None)
    except (OSError,win32gui.error):
        return []
    return [(h,path) for *_,h,path in sorted(results,reverse=True)]


def windows(app:str)->list[int]:
    name=_name(app)
    if not name:
        return []
    return [h for h,path in _visible() if _identity(path,name)]


def work_window(job,app,found):
    """A small same-title utility window can out-rank a minimized workspace."""
    first=found[0]
    if len(found)<2 or job.dialog.work.mode!="new":
        return first
    from field_action import literal
    if not literal(job.dialog.work.utterance,app):
        return first
    try:
        if not all(_name(win32gui.GetWindowText(h))==_name(app) for h in found):
            return first
        candidates=[]
        for h in found:
            l,t,r,b=win32gui.GetWindowPlacement(h)[-1] if win32gui.IsIconic(h) else win32gui.GetWindowRect(h)
            candidates.append(((r-l)*(b-t),r-l,b-t,h))
        candidates.sort(reverse=True)
        area,w,h,main=candidates[0]
        if (w>=480 and h>=300 and w>=1.15*h and area>2*candidates[1][0]
                and all(width<=height*1.04 for _,width,height,_ in candidates[1:])):
            return main
    except (OSError,ValueError,win32gui.error):
        pass
    return first


def open_only(source,app):
    return bool(app and re.fullmatch(
        r"(?:麻烦你?|帮我|请|你|给我|先|现在|直接)*(?:启动|切到|打开|切换到|进入|调出)\s*"+
        re.escape(app)+r"(?:吧|一下)?[。！! ]*",source.strip(),re.I))


def close_name(source):
    """One literal application, never an example, a title or a window guess."""
    raw=unicodedata.normalize("NFKC",source).strip(" 。!")
    if not raw or len(raw)>86 or _DENY.search(raw) or re.search(
            r"[\r\n\t]|然后|之后|并且|同时|再去|所有|全部|不|别|强制|进程|后台|当前|前台|这个|广告|弹窗|"
            r"对话框|弹框|页面|选项卡|标签页|开关|提示|通知|按钮|设置|声音|蓝牙|麦克风|通话|模拟器",raw):
        return ""
    prefix=r"(?:请|麻烦你?|帮我|给我|直接|现在|先)*"
    m=re.fullmatch(prefix+r"(?:(?:关闭|关掉)(?:一下)?\s*(.+?)|把\s*(.+?)\s*(?:关闭|关掉|关了))(?:吧|一下)?",raw)
    if not m:
        return ""
    label=re.sub(r"(?:的?窗口)$","",(m[1] or m[2]).strip()).strip()
    name=_name(label)
    if (not name or name in _GENERIC or name in {"mumu","memu","应用程序","程序","输入法","任务","快捷键","系统","电脑"}
            or not re.fullmatch(r"[\w\u3400-\u9fff .+#-]+",label) or re.search("关闭|关掉|打开|切换|启动",label)):
        return ""
    return label


def complete_close(previous,answer):
    """One immediate clarification of a single letter. Never expand an initial."""
    initial=_name(close_name(previous))
    full=unicodedata.normalize("NFKC",answer).strip(" 。!")
    if not re.fullmatch("[a-z]",initial) or not re.fullmatch("[A-Za-z][A-Za-z0-9. +_-]{1,35}",full):
        return ""
    name=_name(full)
    return "关闭 "+full if len(name)>1 and name.startswith(initial) and close_name("关闭 "+full)==full else ""


async def close_window(job,app):
    """Request normal window close exactly once. Leave save dialogs untouched."""
    flow=job.dialog.work
    if (not job.live or job.demo or job.point or job.dialog.restored or flow.mode!="new"
            or flow.effect or flow.action or flow.sequence or flow.pending_write or not app
            or close_name(flow.utterance)!=app or job.request!=flow.utterance):
        return None

    def check():
        if job.kill.stopped or job.reason or not job.panel or not win32gui.IsWindow(job.panel):
            raise asyncio.CancelledError

    check()
    job.phase="close"
    if len(_name(app))<2:
        if re.fullmatch("[a-z]",_name(app)):
            flow.close_hint=(flow.utterance,time.monotonic())
            return "asked","只听到「"+app+"」，要关闭哪个应用？请说完整应用名。"
        return "asked","请说「关闭」加应用全名。"
    found=await asyncio.to_thread(windows,app)
    check()
    if not found:
        # No precise match means no permission to close the foreground window.
        # Preserve ordinary UI requests (e.g. closing a popover) for the planner.
        registered=await asyncio.to_thread(lambda:any(_name(app) in v for v in _catalog().values()))
        check()
        if registered or re.fullmatch(r"[A-Za-z][A-Za-z0-9 .-]*",app):
            return "partial","没有找到 "+app+" 的可核实窗口，未关闭其他窗口。"
        return None
    if len(found)!=1:
        return "asked",app+" 有多个窗口，请指定要关闭的窗口。"
    hwnd=found[0]
    changed="目标窗口已变化，未关闭其他窗口。"
    if hwnd==job.panel or not matches(hwnd,app):
        return "partial",changed
    job.caption=job.dialog.caption=("关闭 "+app)[:32]
    job.dialog.plan.steps=["核实目标窗口","请求关闭并检查结果"]
    job.dialog.plan.done=0
    job.dialog.plan.notes=[]
    job.publish()
    job.progress("正在核实 "+app+" 的窗口",True)
    try:
        identity=win32process.GetWindowThreadProcessId(hwnd)
        if win32gui.GetForegroundWindow()!=hwnd or win32gui.IsIconic(hwnd):
            job.focus_target(hwnd)
            for _ in range(16):
                await asyncio.sleep(.075)
                check()
                if win32gui.GetForegroundWindow()==hwnd and not win32gui.IsIconic(hwnd):
                    break
        current=await asyncio.to_thread(windows,app)
        check()
        if (current!=[hwnd] or not matches(hwnd,app) or not win32gui.IsWindowEnabled(hwnd)
                or win32gui.IsIconic(hwnd) or win32gui.GetForegroundWindow()!=hwnd
                or win32process.GetWindowThreadProcessId(hwnd)!=identity):
            return "partial",changed
        job.dialog.plan.done=1
        flow.effect="issued"
        job.publish()
        check()
        if (win32gui.GetForegroundWindow()!=hwnd or not win32gui.IsWindowEnabled(hwnd)
                or win32process.GetWindowThreadProcessId(hwnd)!=identity):
            flow.effect=""
            job.save()
            return "partial",changed
        win32gui.PostMessage(hwnd,0x0010,0,0)  # WM_CLOSE, never terminate a process.
        job.decisions["local_steps"]+=1
        job.progress("已请求关闭，正在核实结果",True)
        for _ in range(20):
            await asyncio.sleep(.075)
            check()
            gone=not win32gui.IsWindow(hwnd) or win32process.GetWindowThreadProcessId(hwnd)!=identity
            if gone or not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
                job.dialog.foreground_app=None
                job.dialog.plan.done=2
                flow.effect="observed"
                job.publish()
                return "done",app+(" 窗口已关闭。" if gone else " 窗口已收起，应用可能仍在后台运行。")
            if not win32gui.IsWindowEnabled(hwnd):
                break
        return "partial","应用还未关闭，可能在等待保存或其他选择。没有丢弃内容或强制退出。"
    except (OSError,ValueError,win32gui.error):
        return "partial","未能核实关闭结果，没有重复操作。" if flow.effect else changed


def _launchable(name):
    candidates=[path for path,labels in _catalog().items() if name in labels]
    if len(candidates)!=1:
        return None
    path=candidates[0]
    stamp=_stamp(path)
    if not stamp or not _identity(path,name,starting=True):
        return None
    return path,stamp


def _source(job):
    flow=job.dialog.work
    return (flow.goal if flow.mode in {"retry","continue"} else flow.utterance).strip()


def _instructions(source):
    # Quoted text may name another application or contain a question. Keep
    # character offsets intact, but do not infer any target from its contents.
    return _QUOTED.sub(lambda m:"\x00"*len(m[0]),unicodedata.normalize("NFKC",source).casefold())


def _span(raw,label):
    # Speech may split initialisms, or join an application and a Chinese
    # object name with no pause. A Latin substring inside a word is not a match.
    exact=r"\s*".join(map(re.escape,label))
    return re.search(r"(?<![a-z0-9_])"+exact+r"(?![a-z0-9_])",raw)


def _requested(job,app):
    raw=_instructions(_source(job))
    if not raw or re.search(r"[\r\n\t\\|<>]|--\w+|(?:命令行|终端|脚本|管理员)",raw):
        return False,False
    label=re.sub(r"\s+","",unicodedata.normalize("NFKC",app).casefold())
    hit=_span(raw,label)
    if not hit:
        return False,False
    left,right=raw[:hit.start()].rstrip(),raw[hit.end():].lstrip()
    if (_DENY.search(left) or re.search(r"[?？]|(?:吗|嘛)[。! ]*$",right)
            or re.match(r"^(?:[-/.=&]|还是|或|别|不要|取消|不需要|不用)",right)):
        return False,False
    explicit=bool(_EXPLICIT.search(left))
    context=bool(_AT.search(left))
    if left and not explicit and not context:
        return False,False
    if right:
        run=re.sub(r"\s+","",raw[hit.start():])
        if any(other.startswith(label) and len(other)>len(label) and run.startswith(other)
               for aliases in _catalog().values() for other in aliases):
            return False,False
    boundary=not right or bool(_NEXT.match(right))
    # Rich objects are allowed for a running app only. They are never
    # interpreted as a command-line argument or an implicit launch request.
    running=boundary or (len(label)>=2 and (context or explicit))
    return running,boundary and explicit and job.dialog.work.mode=="new"


def mentioned(job)->str:
    """Return only a verified application span copied from the current request.

    Running programs may be identified by their version resources. A closed
    one needs an explicit launch clause and a unique system registration.
    Neither the caller nor a planner receives a list of the user's apps.
    """
    source=_source(job)
    if not (2<=len(source)<=1000) or job.kill.stopped or job.dialog.restored or job.point:
        return ""
    raw=_instructions(source)
    compact=re.sub(r"\s+","",raw)
    active={path for h,path in _visible()}
    registry=_catalog()
    entries=dict(registry) if re.search("打开|启动|调出|开启|切换到|切到|进入|运行",raw) else {}
    for path in active:
        if job.kill.stopped:
            return ""
        entries[path]=set(registry.get(path,())).union(_metadata(path,_stamp(path)))
    found=[]
    for path,names in entries.items():
        for name in names:
            if len(name)<2 or name in _GENERIC or name not in compact or not _name(name):
                continue
            hit=_span(raw,name)
            if not hit:
                continue
            original=source[hit.start():hit.end()]
            if _name(original)!=name:
                continue
            selected,start=_requested(job,original)
            if not selected or path not in active and not start:
                continue
            if _identity(path,name,starting=path not in active):
                found.append((hit.start(),-len(name),original,path))
    if not found or job.kill.stopped:
        return ""
    found.sort()
    offset,_,label,path=found[0]
    if any(p!=path and pos==offset for pos,_,_,p in found):
        return ""
    return label


async def ensure(job,app:str)->int:
    """Focus a user's app. Never launch from model text, an old plan or a URL."""
    def check():
        if job.kill.stopped:
            raise asyncio.CancelledError
    check()
    name=_name(app)
    if not name or not job.live or job.demo or job.point or job.dialog.restored:
        return 0
    requested,can_start=_requested(job,app)
    if not requested:
        return 0
    deadline=time.monotonic()+4
    last_focus=0
    launched=False
    try:
        while True:
            check()
            found=await asyncio.to_thread(windows,app)
            check()
            if found:
                can_start=False
                if len({launch.identity(h) for h in found})!=1:
                    return 0
                hwnd=work_window(job,app,found)
                if not matches(hwnd,app):
                    return 0
                if hwnd==win32gui.GetForegroundWindow() and not win32gui.IsIconic(hwnd):
                    check()
                    return hwnd
                if time.monotonic()-last_focus>=.65:
                    check()
                    job.focus_target(hwnd)
                    last_focus=time.monotonic()
            elif can_start:
                can_start=False
                choice=await asyncio.to_thread(_launchable,name)
                check()
                if not choice:
                    return 0
                path,stamp=choice
                if _stamp(path)!=stamp:
                    return 0
                check()
                subprocess.Popen([str(path)],cwd=str(path.parent),stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,close_fds=True,shell=False)
                launched=True
                deadline=time.monotonic()+10
            elif not launched:
                return 0
            if time.monotonic()>=deadline:
                return 0
            await asyncio.sleep(.15)
    except (OSError,ValueError,win32gui.error):
        check()
        return 0
