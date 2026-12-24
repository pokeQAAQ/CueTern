"""Opt-in Windows benchmark. Only the WPF fixture can receive a UIA action.

This exercises the real intent, planner, scrolling, validation and NOCA path.
The screen source is blank. OS input, OCR and model requests are disabled.
Switching to an unrelated window aborts the test.
"""
import argparse
import asyncio
from contextlib import ExitStack,nullcontext
import json
import os
import subprocess
import time
from types import SimpleNamespace as NS
from unittest.mock import patch

from PIL import Image
import win32con
import win32gui as gui
import win32process

from freefall.act.quartz import DryRunBackend
import locator
import worker


_FORM=r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName PresentationFramework,PresentationCore,WindowsBase
$window=New-Object Windows.Window
$window.Title="CueTern · 滚动区域校验"
$window.Width=330
$window.Height=380
$window.WindowStartupLocation='CenterScreen'
$window.ShowInTaskbar=$false
$window.Topmost=$true
$window.ShowActivated=$true
$window.ResizeMode='NoResize'
$panel=New-Object Windows.Controls.StackPanel
$panel.Margin=[Windows.Thickness]::new(12,7,12,5)
$note=New-Object Windows.Controls.TextBlock
$note.Text='列表自动校验，完成后会自行关闭。'
$search=New-Object Windows.Controls.TextBox
$search.Height=29
$search.Margin=[Windows.Thickness]::new(0,4,0,0)
$search.IsReadOnly=$true
$search.Text="周末活动"
[Windows.Automation.AutomationProperties]::SetAutomationId($search,'SearchBox')
[Windows.Automation.AutomationProperties]::SetName($search,'站内搜索框')
[void]$panel.Children.Add($note)
[void]$panel.Children.Add($search)
$scroll=[Windows.Controls.ScrollViewer]::new()
$scroll.Height=244
$scroll.VerticalScrollBarVisibility='Visible'
$scroll.Margin=[Windows.Thickness]::new(8,12,8,2)
$items=[Windows.Controls.StackPanel]::new()
foreach($idx in 1..ROWS){
 $item=New-Object Windows.Controls.Button
 $item.Content="只读资料 $idx"
 $item.Height=36
 [void]$items.Children.Add($item)
}
$scroll.Content=$items;[void]$panel.Children.Add($scroll)
$window.Content=$panel

$items.Children[TARGET].Content="查看详情"
$items.Children[TARGET].Add_Click({$window.Title='CueTern - Verified'})
$window.Add_ContentRendered({
 [void]$window.Activate()
 [void]$search.Focus()
 $hwnd=[Windows.Interop.WindowInteropHelper]::new($window).Handle.ToInt64()
 [Console]::WriteLine("$hwnd")
})
$timer=New-Object Windows.Threading.DispatcherTimer
$timer.Interval=[TimeSpan]::FromSeconds(80)
$timer.add_Tick({$timer.Stop();$window.Close()})
$timer.Start()
[void]$window.ShowDialog()
$timer.Stop()
"""


class NoCloud:
    name="offline"
    coordinate_space="norm1000"

    async def stream(self,*args,**kwargs):
        raise AssertionError("Unexpected model request")
        yield ""


async def run(long=False):
    worker.ensure_dpi_aware()
    count,index=(150,130) if long else (44,30)
    script=_FORM.replace("ROWS",str(count)).replace("TARGET",str(index))
    shell=os.environ["WINDIR"]+r"\System32\WindowsPowerShell\v1.0\powershell.exe"
    child=await asyncio.create_subprocess_exec(shell,"-STA","-NonInteractive","-NoProfile","-Command",script,
            creationflags=subprocess.CREATE_NO_WINDOW,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
    bridge=worker.Bridge()
    hwnd=0
    try:
        await bridge.open()
        if not bridge.ready:
            raise RuntimeError("NOCA is unavailable")
        output=await asyncio.wait_for(child.stdout.readline(),8)
        if not output.strip().isdigit():
            raise RuntimeError("The WPF fixture did not open")
        hwnd=int(output)

        def ours():
            return gui.IsWindow(hwnd) and win32process.GetWindowThreadProcessId(hwnd)[1]==child.pid

        def foreground():
            if not ours() or gui.GetForegroundWindow()!=hwnd:
                raise RuntimeError("The test window lost focus")

        for _ in range(10):
            if gui.GetForegroundWindow()==hwnd:
                break
            await asyncio.sleep(.04)
        if ours() and gui.GetForegroundWindow()!=hwnd:
            # Focus just our own read-only field via UIA. This uses no keystrokes.
            focus=f"""Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$root=[Windows.Automation.AutomationElement]::FromHandle([intptr]{hwnd})
if ($root.Current.ProcessId -eq {child.pid}){{
    $kind=[Windows.Automation.AutomationElement]::AutomationIdProperty
    $query=[Windows.Automation.PropertyCondition]::new($kind,'SearchBox')
    $field=$root.FindFirst([Windows.Automation.TreeScope]::Descendants,$query)
    if($field){{$field.SetFocus()}}
}}"""
            helper=await asyncio.create_subprocess_exec(shell,"-NonInteractive","-NoProfile","-Command",focus,
                creationflags=subprocess.CREATE_NO_WINDOW,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            await helper.wait()
        foreground()
        l,t,r,b=gui.GetWindowRect(hwnd)
        display=worker.DisplayGeometry(1,l,t,r-l,b-t,1)
        screen=NS(name="blank",grab=lambda *a:Image.new("RGB",(r-l,b-t),"#EEEAFA"))
        monitor=NS(start=lambda:NS(idle_for=lambda:10,error=None,stop=lambda:None))
        events=[]
        positions=[]
        invoked=[]
        dry=DryRunBackend()
        dispatch,scroll=bridge.dispatch,bridge.scroll

        async def owned_click(job,cmd):
            foreground()
            hit=job.locator.checked[2].element
            if (job.locator.bound!=hwnd or hit["pid"]!=child.pid or hit["name"]!="查看详情" or invoked):
                raise RuntimeError("Unverified or repeated target")
            invoked.append(hit["name"])
            return await dispatch(job,cmd)

        async def owned_scroll(job,ticket):
            foreground()
            if ticket.window!=hwnd:
                raise RuntimeError("Unverified list")
            positions.append(ticket.region.percent)
            return await scroll(job,ticket)

        bridge.dispatch=owned_click
        bridge.scroll=owned_scroll
        msg=dict(id=1,live=True,call=1,spoken=True,text="点击查看详情")
        dialog=worker.Conversation()
        dialog.submit(msg)
        job=worker.Job(msg,dialog,NS(panel=gui.GetDesktopWindow(),fixture=False,bridge=bridge))
        job.inside=lambda point:locator.root_at(point)!=hwnd
        start=time.monotonic()
        with ExitStack() as context:
            for module,name,value in (
                (worker,"send",lambda kind,id=0,**data:events.append((kind,data))),
                (worker.PanelBrain,"acting",lambda *a:nullcontext()),
                (worker,"GuardedInput",lambda *a:dry),
                (worker,"credential",lambda:False),
                (worker,"get_provider",lambda *a:NoCloud()),
                (worker,"cursor_position",lambda:((l+r)//2,(t+b)//2)),
                (worker,"display_at",lambda *a:display),
                (worker,"pick_display",lambda:display),
                (locator,"local_read",lambda *a,**kw:[]),
                (worker,"make_backend",lambda:screen),
                (worker,"UserInputMonitor",lambda *a,**kw:monitor),
                (worker.Handoff,"start",lambda *a:asyncio.sleep(0,result=False))):
                context.enter_context(patch.object(module,name,value))
            job.task=asyncio.create_task(job.work())
            await asyncio.wait_for(job.finish(),68)
            await asyncio.sleep(.12)
        verified=ours() and gui.GetWindowText(hwnd)=="CueTern - Verified"
        report=dict(status=dialog.status,row=index+1,scrolls=len(positions),turns=job.turn,
                    requests=len(dialog.requests),clicks=len(invoked),verified=verified,
                    model_calls=dialog.meter.calls,os_inputs=len(dry.posted),
                    renewals=sum("新进度" in d.get("text","") for k,d in events if k=="progress"),
                    seconds=round(time.monotonic()-start,2))
        if (not verified or len(positions)<2 or len(invoked)!=1 or dialog.status!="done"
                or dry.posted or dialog.meter.calls or (long and (job.turn<=12 or not report["renewals"]))):
            raise AssertionError(report)
        return report
    finally:
        await bridge.shutdown()
        if hwnd and gui.IsWindow(hwnd) and win32process.GetWindowThreadProcessId(hwnd)[1]==child.pid:
            gui.PostMessage(hwnd,win32con.WM_CLOSE,0,0)
        try:
            await asyncio.wait_for(child.wait(),4)
        except TimeoutError:
            if child.returncode is None:
                child.terminate()
            await child.wait()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--long",action="store_true")
    print(json.dumps(asyncio.run(run(parser.parse_args().long)),ensure_ascii=False),file=worker.OUT)
