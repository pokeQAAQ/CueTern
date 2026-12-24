"""A private Edge/Chrome window, driven exclusively over inherited OS pipes.

No debugger port, extension, existing browser profile, page-supplied script,
or connection to an already running browser. One worker owns one window.
"""
import asyncio
import json
import msvcrt
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
from urllib.parse import urlsplit

import win32gui
import win32process
import launch
from intents import BROWSERS


class WebError(Exception):
    """A bounded, user-readable failure. Never put browser diagnostics in IPC."""


class PageChanged(WebError):
    pass


def public_url(url):
    """Only ordinary web links. In particular never pass local files to Edge."""
    try:
        uri=urlsplit(url)
        host=uri.hostname or ""
        if (not 1<=len(url)<=2048 or uri.scheme not in {"https","http"} or uri.username is not None
                or uri.port not in {None,443 if uri.scheme=="https" else 80}
                or re.search(r"[\x00-\x20\\\x7f]",url)
                or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,32}",host)
                or host.endswith((".local",".localhost",".internal",".lan",".home",".onion",".test",".invalid"))
                or re.search(r"\.(?:exe|msi|zip|rar|7z|apk|cmd|bat|scr|ps1|vbs|reg|lnk|iso|dmg|jar|msix|application)$",uri.path,re.I)):
            return False
        return True
    except (ValueError,TypeError,UnicodeError):
        return False


_LOST="独立网页窗口已关闭。"
_CHANGED="页面已切换，旧页面的操作已作废。"


def _launch(binary,profile,headless,silent=False):
    # Edge otherwise relaunches itself on some Windows builds and loses both
    # inherited handles. Keep Chromium's sandbox and normal certificate checks.
    flags=["--edge-skip-compat-layer-relaunch","--inprivate"] if binary.name.lower()=="msedge.exe" else ["--incognito"]
    if headless:
        flags+=["--headless=new"]
    if silent or headless:
        flags+=["--mute-audio"]
    incoming,writer=os.pipe()
    reader,outgoing=os.pipe()
    try:
        handles=[msvcrt.get_osfhandle(fd) for fd in (incoming,outgoing)]
        info=subprocess.STARTUPINFO()
        info.lpAttributeList={"handle_list":handles}
        args=[str(binary),*flags,"--remote-debugging-pipe",
              "--remote-debugging-io-pipes=%d,%d"%tuple(handles),"--user-data-dir="+str(profile),
              "--no-first-run","--no-default-browser-check","--disable-sync","--disable-extensions",
              "--window-size=1180,850","--no-startup-window"]
        # No provider credentials, Python bindings or packet capture settings
        # belong in the browser environment.
        env={k:v for k,v in os.environ.items() if k.upper() in {
            "ALLUSERSPROFILE","APPDATA","COMMONPROGRAMFILES","COMMONPROGRAMFILES(X86)",
            "COMMONPROGRAMW6432","COMPUTERNAME","HOMEDRIVE","HOMEPATH","LOCALAPPDATA",
            "NUMBER_OF_PROCESSORS","OS","PATH","PATHEXT","PROCESSOR_ARCHITECTURE","PROGRAMDATA",
            "PROGRAMFILES","PROGRAMFILES(X86)","PROGRAMW6432","PUBLIC","SYSTEMDRIVE","SYSTEMROOT",
            "TEMP","TMP","USERDOMAIN","USERNAME","USERPROFILE","WINDIR"}}
        for handle in handles:
            os.set_handle_inheritable(handle,True)
        process=subprocess.Popen(args,cwd=str(binary.parent),env=env,close_fds=True,
            startupinfo=info,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        return process,reader,writer
    except BaseException:
        os.close(reader)
        os.close(writer)
        raise
    finally:
        os.close(incoming)
        os.close(outgoing)


class _Pipe:
    def __init__(self,process,reader,writer):
        self.process=process
        self.writer=writer
        self.loop=asyncio.get_running_loop()
        self.seq=0
        self.waiters={}
        self.on_cast=None
        self.closed=False
        threading.Thread(target=self._read,args=(reader,),daemon=True,name="CueTern-web").start()

    def _read(self,reader):
        buf=b""
        try:
            while True:
                chunk=os.read(reader,65536)
                if not chunk or len(buf)>4_194_304:
                    break
                parts=(buf+chunk).split(b"\0")
                buf=parts.pop()
                for part in parts:
                    reply=json.loads(part)
                    if "id" in reply:
                        self.loop.call_soon_threadsafe(self._reply,reply)
                    elif reply.get("method")=="Page.screencastFrame":
                        callback=self.on_cast
                        if callback:
                            self.loop.call_soon_threadsafe(callback,reply)
        except (OSError,ValueError,RuntimeError):
            pass
        finally:
            os.close(reader)
            if not self.loop.is_closed():
                self.loop.call_soon_threadsafe(self._disconnect)

    def _reply(self,reply):
        pending=self.waiters.get(reply["id"])
        if pending and not pending.done():
            pending.set_result(reply)

    def _disconnect(self):
        if not self.closed:
            self.closed=True
            os.close(self.writer)
        for pending in self.waiters.values():
            if not pending.done():
                pending.set_exception(WebError(_LOST))

    async def send(self,method,params,session="",timeout=4):
        if self.closed or self.process.poll() is not None:
            raise WebError(_LOST)
        self.seq+=1
        no=self.seq
        msg={"method":method,"id":no,"params":params}
        if session:
            msg["sessionId"]=session
        pending=self.waiters[no]=self.loop.create_future()
        try:
            data=json.dumps(msg,ensure_ascii=False).encode("utf-8")+b"\0"
            if len(data)>16384:
                raise WebError("网页请求过长。")
            while data:
                data=data[os.write(self.writer,data):]
            reply=await asyncio.wait_for(pending,timeout)
            if "error" in reply:
                raise PageChanged(_CHANGED)
            return reply["result"]
        except TimeoutError:
            raise WebError("网页响应超时。") from None
        except OSError:
            raise WebError(_LOST) from None
        finally:
            self.waiters.pop(no,None)


class Browser:
    def __init__(self,base,*,headless=False,silent=False):
        self.base=Path(base).resolve()
        self.headless=headless
        self.silent=silent
        self.pipe=self.profile=None
        self.name=self.session=self.target=self.document=""
        self.incognito=""
        self.context=None
        self.navigation=0
        self.destination=""

    @property
    def alive(self):
        return bool(self.pipe and not self.pipe.closed and self.pipe.process.poll() is None)

    def window(self):
        if self.headless or not self.alive:
            return 0
        pid=self.pipe.process.pid
        candidates=[]
        def collect(hwnd,_):
            if (win32gui.IsWindowVisible(hwnd) and win32gui.GetClassName(hwnd)=="Chrome_WidgetWin_1"
                    and win32process.GetWindowThreadProcessId(hwnd)[1]==pid
                    and not win32gui.GetWindow(hwnd,4) and not win32gui.GetWindowLong(hwnd,-20)&(0x80|0x08000000)
                    and launch.identity(hwnd)==launch.TARGETS[self.name][0]):
                candidates.append(hwnd)
        win32gui.EnumWindows(collect,None)
        return candidates[0] if len(candidates)==1 else 0

    async def call(self,method,timeout=4,**params):
        if not self.pipe:
            raise WebError(_LOST)
        session="" if method.startswith(("Target.","Browser.")) else self.session
        return await self.pipe.send(method,params,session,timeout)

    async def start(self,preferred=""):
        names=(preferred,) if preferred else ("Edge","Chrome")
        if self.alive and self.name in names:
            try:
                await self._tab()
                return
            except WebError:
                await self.close()
        if self.pipe:
            await self.close()
        for name in names:
            if name not in ("Edge","Chrome") or name not in BROWSERS or name not in launch.TARGETS:
                continue
            binary=launch.TARGETS[name][0]
            if not binary.is_file():
                continue
            self.name=name
            try:
                self.base.mkdir(parents=True,exist_ok=True)
                self.profile=Path(tempfile.mkdtemp(prefix="window-",dir=self.base))
                self.pipe=_Pipe(*_launch(binary,self.profile,self.headless,self.silent))
                await self.call("Browser.getVersion",timeout=9)
                # A new tab without an explicit context can leave InPrivate.
                self.incognito=(await self.call("Target.createBrowserContext",
                                                 disposeOnDetach=True))["browserContextId"]
                await self.call("Browser.setDownloadBehavior",behavior="deny",browserContextId=self.incognito)
                await self._tab()
                return
            except (OSError,WebError,ValueError):
                pass
            except asyncio.CancelledError:
                await self.close()
                raise
            await self.close()
        raise WebError("未能启动独立浏览器。")

    async def _tab(self):
        page=await self.call("Target.createTarget",url="about:blank",browserContextId=self.incognito)
        target=page["targetId"]
        info=(await self.call("Target.getTargetInfo",targetId=target))["targetInfo"]
        if info.get("browserContextId")!=self.incognito or info.get("type")!="page":
            raise WebError("未能核实独立网页窗口。")
        if self.session:
            try:
                await self.call("Target.detachFromTarget",sessionId=self.session)
            except PageChanged:
                pass
        self.target=target
        self.session=(await self.call("Target.attachToTarget",targetId=target,flatten=True))["sessionId"]
        self.document=""
        self.context=None
        await self.call("Page.bringToFront")

    async def navigate(self,url):
        if not public_url(url):
            raise WebError("没有找到可直接浏览的公开网页。")
        self.navigation+=1
        self.destination=url
        self.context=None
        self.document=""
        result=await self.call("Page.navigate",url=url,timeout=14)
        if result.get("errorText") or result.get("isDownload"):
            raise WebError("网页暂时没有打开。")
        return result.get("loaderId","")

    async def frame(self):
        return (await self.call("Page.getFrameTree"))["frameTree"]["frame"]

    async def read(self,script,*,fresh=False,argument=None):
        """Run a fixed reader in an isolated JS world of the top document.

        Never interpolate model output, user phrases or page text into script.
        A new navigation invalidates the old JS context and any pending hit.
        """
        if fresh or self.context is None:
            frame=await self.frame()
            if not public_url(frame.get("url","")):
                raise PageChanged(_CHANGED)
            if not fresh and self.document and frame["loaderId"]!=self.document:
                raise PageChanged(_CHANGED)
            self.document=frame["loaderId"]
            result=await self.call("Page.createIsolatedWorld",frameId=frame["id"],worldName="CueTern")
            self.context=result["executionContextId"]
        if argument is None:
            result=await self.call("Runtime.evaluate",expression=script,contextId=self.context,
                                   returnByValue=True,timeout=3)
        else:
            # Keep user text in a serialized value, never in the function body.
            result=await self.call("Runtime.callFunctionOn",functionDeclaration=script,
                                   arguments=[{"value":argument}],executionContextId=self.context,
                                   returnByValue=True,timeout=3)
        if "exceptionDetails" in result:
            raise PageChanged(_CHANGED)
        return result["result"].get("value")

    async def click(self,x,y,check):
        """Coordinates come from a fresh, unobstructed, visible grid button."""
        if (await self.frame())["loaderId"]!=self.document:
            raise PageChanged(_CHANGED)
        check()
        params=dict(x=x,y=y,button="left",clickCount=1)
        # Never strand a down event if speech arrives between press and release.
        try:
            await self.call("Input.dispatchMouseEvent",type="mousePressed",buttons=1,**params)
        finally:
            await self.call("Input.dispatchMouseEvent",type="mouseReleased",buttons=0,**params)

    async def close(self):
        pipe,self.pipe=self.pipe,None
        profile,self.profile=self.profile,None
        self.session=self.target=self.document=self.incognito=""
        self.context=None
        if pipe:
            try:
                await pipe.send("Browser.close",{},timeout=1)
            except WebError:
                pass
            finally:
                pipe._disconnect()
            try:
                await asyncio.to_thread(pipe.process.wait,3)
            except subprocess.TimeoutExpired:
                return  # Never terminate an unrelated process or delete a live profile.
        if profile and profile.parent==self.base and profile.name.startswith("window-"):
            for delay in (.08,.25,.6):
                # Edge helpers can hold a file lock just past the main exit.
                await asyncio.sleep(delay)
                await asyncio.to_thread(shutil.rmtree,profile,ignore_errors=True)
                if not profile.exists():
                    break
