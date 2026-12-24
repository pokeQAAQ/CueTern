"""Opt-in, offline Windows smoke test for the installed Locate.exe editor API.

Only this script's own WPF window is used. Its Dispatcher writes the sample
values and changes focus between its own controls. No OS input is generated.
"""
import argparse
import asyncio
import base64
import json
import os
import subprocess
import time
from types import SimpleNamespace as NS

import win32gui
import win32process

import field_proof
import locator


_TEXT="  验收 ＡＢ 007，OK！  "
_FORM=r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName PresentationFramework,PresentationCore,WindowsBase
$window=New-Object Windows.Window
$window.Title='CueTern · 输入回读校验'
$window.Width=320
$window.SizeToContent='Height'
$window.WindowStartupLocation='CenterScreen'
$window.ShowInTaskbar=$false
$window.ShowActivated=$true
$window.Topmost=$true
$window.ResizeMode='NoResize'
$panel=New-Object Windows.Controls.StackPanel
$panel.Margin=[Windows.Thickness]::new(14)
$note=New-Object Windows.Controls.TextBlock
$note.Text='正在校验临时输入框，完成后自动关闭。'
[void]$panel.Children.Add($note)
$first=New-Object Windows.Controls.TextBox
[Windows.Automation.AutomationProperties]::SetAutomationId($first,'InitialEditor')
$second=New-Object Windows.Controls.TextBox
$locked=New-Object Windows.Controls.TextBox
$locked.IsReadOnly=$true
$password=New-Object Windows.Controls.PasswordBox
$password.Password='synthetic-only'
foreach($item in @($first,$second,$locked,$password)){
    $item.Margin=[Windows.Thickness]::new(0,5,0,0)
    $item.Height=26
    [void]$panel.Children.Add($item)
}
$window.Content=$panel
$sample='  验收 ＡＢ 007，OK！  '
$second.Text=$sample
$script:stream=[IO.StreamReader]::new([Console]::OpenStandardInput(),[Text.Encoding]::UTF8)
$timer=New-Object Windows.Threading.DispatcherTimer
$timer.Interval=[TimeSpan]::FromMilliseconds(35)
$life=[Diagnostics.Stopwatch]::StartNew()
$window.Add_ContentRendered({
    [void]$window.Activate()
    [void]$first.Focus()
    $hwnd=[Windows.Interop.WindowInteropHelper]::new($window).Handle.ToInt64()
    [Console]::WriteLine("$hwnd")
    $script:pending=$script:stream.ReadLineAsync()
    $timer.Start()
})
$window.Add_Closing({$script:closing=$true;$timer.Stop()})
$window.Add_Deactivated({if(!$script:closing){$window.Close()}})
$timer.Add_Tick({
    if($life.Elapsed.TotalSeconds -gt 25){$timer.Stop();$window.Close();return}
    if(!$script:pending.IsCompleted){return}
    $action=$script:pending.Result
    if(!$window.IsActive -or !$action -or $action -eq 'quit'){$timer.Stop();$window.Close();return}
    switch($action) {
        'exact'    {$first.Text=$sample;$field=$first}
        'mismatch' {$first.Text=$sample.Trim();$field=$first}
        'second'   {$field=$second}
        'locked'   {$field=$locked}
        'password' {$field=$password}
        default    {$timer.Stop();$window.Close();return}
    }
    [void]$field.Focus()
    if(!$field.IsKeyboardFocused){$timer.Stop();$window.Close();return}
    [Console]::WriteLine($action)
    $script:pending=$script:stream.ReadLineAsync()
})
[void]$window.ShowDialog()
$timer.Stop()
"""


async def initial_focus(shell,hwnd,pid):
    # A detached console may not have activation rights. This one-time UIA
    # request is scoped to the still-open fixture and its original process.
    code=f"""Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$root=[Windows.Automation.AutomationElement]::FromHandle([intptr]{hwnd})
if($root.Current.ProcessId -ne {pid}){{exit 1}}
$key=[Windows.Automation.AutomationElement]::AutomationIdProperty
$match=[Windows.Automation.PropertyCondition]::new($key,'InitialEditor')
$edit=$root.FindFirst([Windows.Automation.TreeScope]::Descendants,$match)
if(!$edit -or $edit.Current.ProcessId -ne {pid}){{exit 1}}
$edit.SetFocus()"""
    helper=await asyncio.create_subprocess_exec(shell,"-NonInteractive","-NoProfile","-Command",code,
             creationflags=subprocess.CREATE_NO_WINDOW,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        await asyncio.wait_for(helper.wait(),4)
    finally:
        if helper.returncode is None:
            helper.terminate()
            await helper.wait()


async def run():
    if not locator.NATIVE.is_file():
        raise RuntimeError("Run this check in a build containing Locate.exe")
    shell=os.environ["WINDIR"]+r"\System32\WindowsPowerShell\v1.0\powershell.exe"
    code=base64.b64encode(_FORM.encode("utf-16-le")).decode("ascii")
    started=time.monotonic()
    initial=win32gui.GetForegroundWindow()
    child=await asyncio.create_subprocess_exec(shell,"-STA","-NonInteractive","-NoProfile",
        "-EncodedCommand",code,creationflags=subprocess.CREATE_NO_WINDOW,stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,stderr=subprocess.DEVNULL)
    native=locator.Native()
    try:
        line=await asyncio.wait_for(child.stdout.readline(),7)
        if not line.strip().isdigit():
            raise RuntimeError("The temporary editor window did not start")
        hwnd=int(line)
        # The first render may be reported before the activation is delivered.
        # Never refocus a fixture after the user has switched away.
        for _ in range(6):
            current=win32gui.GetForegroundWindow()
            if child.returncode is not None or current==hwnd:
                break
            if current!=initial:
                raise RuntimeError("The foreground changed during fixture setup")
            await asyncio.sleep(.04)
        else:
            if (win32gui.IsWindow(hwnd) and win32process.GetWindowThreadProcessId(hwnd)[1]==child.pid
                    and win32gui.GetForegroundWindow()==initial):
                await initial_focus(shell,hwnd,child.pid)

        def check():
            if (child.returncode is not None or not win32gui.IsWindow(hwnd)
                    or win32process.GetWindowThreadProcessId(hwnd)[1]!=child.pid
                    or win32gui.GetForegroundWindow()!=hwnd):
                raise RuntimeError("The test window lost focus")

        async def change(action):
            check()
            child.stdin.write((action+"\n").encode("ascii"))
            await child.stdin.drain()
            reply=await asyncio.wait_for(child.stdout.readline(),3)
            check()
            if reply.strip()!=action.encode("ascii"):
                raise RuntimeError("The requested test control did not receive focus")

        calls=[]
        async def observe(request):
            check()
            op=request.get("op")
            if request.get("hwnd")!=hwnd or op not in ("fieldFocus","sameField"):
                raise RuntimeError("Unexpected operation")
            data=await native.ask(request)
            check()
            if not native.p or native.p.returncode is not None:
                raise RuntimeError("The editor helper was unavailable")
            if data:
                identity=(op=="fieldFocus" and len(data)==1 and isinstance(data[0],dict)
                          and set(data[0])=={"runtime","pid","token"} and data[0]["pid"]==child.pid)
                comparison=op=="sameField" and len(data)==1 and type(data[0]) is bool
                if not (identity or comparison):
                    raise RuntimeError("Unexpected data returned by the editor helper")
            calls.append((op,bool(data)))
            return data

        job=NS(live=True,demo=False,panel=0,kill=NS(stopped=False),locator=NS(native=NS(ask=observe)))

        async def bind():
            check()
            ticket=await field_proof.before(job,_TEXT)
            if not ticket or ticket.hwnd!=hwnd or ticket.pid!=child.pid:
                raise AssertionError("The test editor was not bound")
            return ticket

        async def verify(ticket,expected,label):
            count=len(calls)
            result=await field_proof.after(job,ticket)
            if result is not expected or calls[count:]!=[("sameField",expected is not None)]:
                raise AssertionError(label)

        first=await bind()
        await change("exact")
        await verify(first,True,"Literal text did not match")
        await change("mismatch")
        await verify(first,False,"Trimmed text was accepted")
        await change("exact")
        await change("second")
        await verify(first,None,"Old ticket survived a focus change")
        second=await bind()
        if first.runtime==second.runtime:
            raise AssertionError("Two fields had the same UIA identity")
        await verify(second,True,"The second control was not independently verified")
        for role in ("password","locked"):
            await change(role)
            if role=="password":
                await verify(second,None,"A password field returned a comparison")
            count=len(calls)
            if await field_proof.before(job,_TEXT) is not None or calls[count:]!=[("fieldFocus",False)]:
                raise AssertionError("Protected or read-only editor returned data")
        await change("mismatch")
        last=await bind()
        await verify(last,False,"The original field was not read again")
        last.retire()
        check()
        return dict(status="done",editors=2,exact=2,mismatches=2,focus_change="unknown",
                    password="no data",read_only="no data",checks=len(calls),
                    seconds=round(time.monotonic()-started,2))
    finally:
        if child.stdin:
            try:
                if child.returncode is None:
                    child.stdin.write(b"quit\n")
                    await child.stdin.drain()
            except (BrokenPipeError,ConnectionResetError):
                pass
            child.stdin.close()
        await native.close()
        try:
            await asyncio.wait_for(child.wait(),3)
        except TimeoutError:
            if child.returncode is None:
                child.terminate()
            await child.wait()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--wpf",action="store_true",help="open and check a temporary WPF editor")
    if not parser.parse_args().wpf:
        parser.error("Pass --wpf to run the foreground-only editor check.")
    print(json.dumps(asyncio.run(run()),ensure_ascii=False))
