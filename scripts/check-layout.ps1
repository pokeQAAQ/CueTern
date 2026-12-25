# Exercise the real XAML without showing a window, opening a device or starting the worker.
[CmdletBinding()]
param([switch]$Render,[ValidateSet('bar','panel','all')][string]$Motion)
$ErrorActionPreference='Stop'
$root=(Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$build=Join-Path $root '.build'
New-Item -ItemType Directory -Path $build -Force | Out-Null
$fx="$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319"
$sdkRoot="${env:ProgramFiles(x86)}\Windows Kits\10\UnionMetadata"
$sdk=Get-ChildItem -Path "$sdkRoot\*\Windows.winmd" -File | Sort-Object FullName -Descending | Select-Object -First 1
$facades="${env:ProgramFiles(x86)}\Reference Assemblies\Microsoft\Framework\.NETFramework\v4.8\Facades"
$composition=@('/reference:System.Runtime.WindowsRuntime.dll',"/reference:$($sdk.FullName)",
    "/reference:$facades\System.Runtime.dll","/reference:$facades\System.Runtime.InteropServices.WindowsRuntime.dll",
    "/reference:$fx\System.Numerics.dll","/reference:$fx\System.Numerics.Vectors.dll")
$bin=Join-Path $build $(if ($Motion) { 'PanelReel.exe' } else { 'PanelLayouts.exe' })
$wpf=@('PresentationCore','PresentationFramework','WindowsBase') | ForEach-Object {"/reference:$fx\WPF\$_.dll"}
Push-Location -LiteralPath $root
try {
    & "$fx\csc.exe" /nologo /platform:x64 /codepage:65001 /target:exe /main:PanelLayouts "/out:$bin" @wpf `
        /reference:System.Xaml.dll /reference:System.Security.dll /reference:System.Web.Extensions.dll `
        /resource:assets\cuetern.png,cuetern.png @composition /resource:assets\flight.png,flight.png /resource:src\ui\Panel.xaml,Panel.xaml /resource:src\ui\Glass.xaml,Glass.xaml `
        src\ui\Panel.cs src\ui\PanelView.cs src\ui\Backdrop.cs src\ui\PanelMotion.cs src\ui\Preferences.cs src\ui\GlassTheme.cs tests\PanelLayouts.cs tests\PanelMotionChecks.cs tests\PanelReel.cs
    if ($LASTEXITCODE -ne 0) { throw 'Layout checks did not compile.' }
    foreach ($theme in 'light','dark') {
        $params=@($theme)
        if ($Render -or $Motion) { $params+=Join-Path $build 'layouts' }
        if ($Motion) { $params+=@($Motion,(Join-Path $build 'motion')) }
        & $bin @params
        if ($LASTEXITCODE -ne 0) { throw "Failed $theme layout check." }
    }
} finally { Pop-Location }
