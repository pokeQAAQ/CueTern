"""Execute high-confidence, reversible local steps; visual planning handles the rest."""
import asyncio
import time
import win32gui
from freefall.act.interrupt import UserInputMonitor
import launch
import mumu
from intents import BROWSERS


def game_name(package):
    return {"com.bilibili.fatego":"FGO 国服","com.aniplex.fategrandorder":"FGO 日服",
            "com.aniplex.fategrandorder.en":"FGO 英文版","com.xd.fategrandorder":"FGO 繁中版"}.get(package,"FGO")


def local_plan(job,steps):
    p=job.dialog.plan
    if p.steps!=steps:
        p.steps=list(steps)
        p.done=0
        p.notes=[]
    job.publish()


def completed(job,n,summary):
    job.dialog.plan.done=n
    job.dialog.work.native_complete=summary
    job.dialog.work.recovery.progressed()
    job.publish()


class LocalRunner:
    def __init__(self,job):
        self.job=job
        self.flow=job.dialog.work
        self.device=mumu.MuMu(job)

    def check(self):
        if self.job.kill.stopped or not self.job.panel or not win32gui.IsWindow(self.job.panel):
            raise asyncio.CancelledError()

    async def execute(self,request):
        job=self.job
        self.check()
        monitor=None
        if not job.by_call:
            monitor=UserInputMonitor(job.kill,on_kill=lambda:job.loop.call_soon_threadsafe(
                job.abort,"stopped","已通过双击 Esc 停止。")).start()
            if monitor.error:
                monitor.stop()
                return "paused","无法接收紧急停止按键，已暂停。"
        try:
            if request.kind in {"android","focus","emu_status","emu_close"}:
                return await self.android(request)
            return await self.desktop(request)
        except mumu.DeviceError as exc:
            return "paused",str(exc)
        except (OSError,TimeoutError):
            return "paused",request.name+" 暂时没有响应。说「继续」可以重新检查。"
        finally:
            if monitor:
                monitor.stop()

    async def desktop(self,request):
        job=self.job
        name=request.name
        if not launch.TARGETS[name][0].is_file():
            alternatives=[n for n in BROWSERS if n!=name and launch.TARGETS[n][0].is_file()]
            if request.kind=="browser" and alternatives:
                self.flow.remember_choice("browser",alternatives,alternatives)
                return "asked","没有找到 "+name+"，要换哪个浏览器？｜"+"｜".join(alternatives)
            return "paused","没有在已知安装位置找到 "+name+"。"
        local_plan(job,["打开 "+name,"确认窗口可用"]+(["继续后面的要求"] if request.tail else []))
        job.progress("正在打开 "+name,True)
        ticket=job.started_app
        if not ticket or ticket.name!=name:
            ticket=await asyncio.to_thread(launch.begin,name,cancelled=lambda:job.kill.stopped)
        self.check()
        if not ticket:
            return "paused","暂时无法启动 "+name+"。"
        completed(job,1,"已找到 "+name)
        hwnd=await launch.verify(ticket,job,job.focus_target,timeout=7)
        self.check()
        if not hwnd:
            choices=await asyncio.to_thread(launch.windows,name)
            if not choices:
                return "paused","尚未看到 "+name+" 的窗口。说「继续」会重新检查。"
            if request.tail:
                return "paused",name+" 已打开，暂时无法切到前台。说「继续」会重新核对窗口。"
            completed(job,2,name+" 的窗口已打开")
            return "done",name+" 已打开，窗口在后台。"
        job.opened=name
        completed(job,2,name+" 的可见窗口已在前台")
        job.progress("已核对 "+name+" 的窗口",True)
        return None if request.tail else ("done",name+" 已打开。")

    async def android(self,request):
        job=self.job
        flow=self.flow
        if not mumu.CLI.is_file():
            return "paused","没有找到本机的 MuMu 管理工具，未尝试点击未知的设备。"
        focus_only=request.kind=="focus"
        management=request.kind in {"emu_status","emu_close"}
        if management:
            local_plan(job,["核对设备状态"]+(["关闭并检查设备"] if request.kind=="emu_close" else []))
            job.progress("正在本机检查 MuMu",True)
            devices=await mumu.devices()
            self.check()
            if not devices:
                return "paused","没有找到 MuMu 安卓设备。"
            active=[d for d in devices if d.running or d.ready]
            completed(job,1,"已核对 MuMu 设备状态")
            if request.kind=="emu_status":
                if not active:
                    return "done","MuMu 模拟器已关闭。"
                ready=sum(d.ready for d in active)
                return "done",("MuMu 模拟器已开机。" if ready==len(devices)==1 else
                               f"MuMu 有 {len(active)} 台正在运行，其中 {ready} 台安卓系统已就绪。")
            wanted=flow.selected.get("device",request.instance)
            if wanted and not any(d.index==wanted for d in devices):
                return "paused","没有找到指定编号的模拟器，未关闭任何设备。"
            devices=[d for d in active if not wanted or d.index==wanted]
            if not devices:
                flow.close_requested=False
                completed(job,2,"确认目标设备已关闭")
                return "done","MuMu 模拟器已经关闭。"
            if not flow.close_requested or flow.mode not in {"new","choice"} or job.dialog.restored:
                flow.close_requested=False
                return "paused","模拟器还在运行。如需关闭，请直接说「关闭 MuMu 模拟器」。"
            if len(devices)>1:
                labels=[d.name[:26]+"（编号"+d.index+"）" for d in devices[:3]]
                flow.remember_choice("device",labels,[d.index for d in devices[:3]])
                flow.close_candidates={d.index:d for d in devices[:3]}
                return "asked","有多台设备在运行，只关闭哪台？｜"+"｜".join(labels)
            device=devices[0]
            flow.close_requested=False
            if flow.mode=="choice":
                old=getattr(flow,"close_candidates",{}).get(device.index)
                if not old or not mumu.same_device(old,device):
                    return "paused","刚才选择的设备已变化，请重新指定。"
            await mumu.close_device(device,self.check,job.progress)
            self.check()
            completed(job,2,"已核实设备停止运行")
            return "done","MuMu 安卓设备已关闭。"
        local_plan(job,["识别已运行设备","切换并核对窗口"] if focus_only else ["识别 MuMu 设备","启动安卓系统","核对设备窗口"]+
                   (["启动并核对 FGO"] if request.app else [])+(["继续后面的要求"] if request.tail else []))
        job.progress("正在检查设备是否已经开机",True)
        devices=await mumu.devices()
        self.check()
        if focus_only:
            devices=[d for d in devices if d.running or d.ready]
            if not devices:
                return "paused","没有已运行的模拟器窗口。可以直接说「把模拟器开机」。"
        if not devices:
            return "paused","MuMu 没有可用的安卓设备。未创建新设备。"
        wanted=flow.selected.get("device",request.instance)
        if wanted:
            device=next((d for d in devices if d.index==wanted),None)
            if not device:
                return "paused","指定的 MuMu 设备已经变化，请重新说设备名称。"
        elif len(devices)>1:
            matching=[d for d in devices if d.hwnd and d.hwnd==win32gui.GetForegroundWindow() and d.ready]
            if len(matching)==1:
                device=matching[0]
            else:
                pick=devices[:3]
                labels=[d.name[:26]+"（编号"+d.index+"）" for d in pick]
                flow.remember_choice("device",labels,[d.index for d in pick])
                return "asked","有多台安卓设备，要打开哪台？｜"+"｜".join(labels)
        else:
            device=devices[0]
        flow.selected["device"]=device.index
        completed(job,1,"已定位设备 "+device.name)
        if focus_only:
            self.check()
            if not await self.device.foreground(device):
                return "paused","窗口还没切到前台，已暂停。"
            self.check()
            completed(job,2,"已核对 MuMu 设备窗口在前台")
            return "done","MuMu 模拟器已切到前台。"
        device=await self.device.boot(device)
        self.check()
        completed(job,2,"已验证安卓系统开机")
        shown=await self.device.foreground(device)
        self.check()
        if not shown and not await asyncio.to_thread(mumu.window,device):
            return "paused","安卓已开机，但还没有找到对应的设备窗口。说「继续」会重新检查。"
        job.opened=launch.MUMU+" 安卓设备"
        completed(job,3,"已核对 MuMu 设备进程与窗口")
        if request.app:
            job.progress("正在本机核对已安装的 FGO",True)
            packages=await mumu.installed_games(device.index)
            self.check()
            chosen=flow.selected.get("game","")
            if not packages:
                return "paused","安卓已开机，这台设备没有识别到已安装的 FGO。没有下载或安装应用。"
            if len(packages)>1 and chosen not in packages:
                labels=[game_name(p) for p in packages[:3]]
                flow.remember_choice("game",labels,packages[:3])
                return "asked","检测到多个版本，要打开哪一个？｜"+"｜".join(labels)
            pkg=chosen if chosen in packages else packages[0]
            self.check()
            await self.device.game(device,pkg)
            self.check()
            job.opened=game_name(pkg)
            completed(job,4,"已确认 "+job.opened+" 正在运行")
            if not request.tail:
                return "done","安卓已开机，"+job.opened+" 正在运行。"
        if request.tail:
            if not shown:
                return "paused","安卓已开机，设备窗口还不在前台。说「继续」会重新检查。"
            return None
        return "done","MuMu 安卓设备已开机"+("，窗口已在前台。" if shown else "，窗口在后台。")
