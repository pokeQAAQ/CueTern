# Exercise the real XAML without showing a window, opening a device or starting the worker.
[CmdletBinding()]
param([switch]$Render)
$ErrorActionPreference='Stop'
$root=(Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$build=Join-Path $root '.build'
New-Item -ItemType Directory -Path $build -Force | Out-Null
$fx="$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319"
$bin=Join-Path $build 'PanelLayouts.exe'
$wpf=@('PresentationCore','PresentationFramework','WindowsBase') | ForEach-Object {"/reference:$fx\WPF\$_.dll"}
Push-Location -LiteralPath $root
try {
    & "$fx\csc.exe" /nologo /platform:x64 /codepage:65001 /target:exe /main:PanelLayouts "/out:$bin" @wpf `
        /reference:System.Xaml.dll /reference:System.Security.dll /reference:System.Web.Extensions.dll `
        /resource:assets\cuetern.png,cuetern.png /resource:src\ui\Panel.xaml,Panel.xaml /resource:src\ui\Fluent.xaml,Fluent.xaml `
        src\ui\Panel.cs src\ui\PanelView.cs src\ui\Preferences.cs src\ui\Fluent.cs tests\PanelLayouts.cs
    if ($LASTEXITCODE -ne 0) { throw 'Layout checks did not compile.' }
    foreach ($theme in 'light','dark') {
        $params=@($theme)
        if ($Render) { $params+=Join-Path $build 'layouts' }
        & $bin @params
        if ($LASTEXITCODE -ne 0) { throw "Failed $theme layout check." }
    }
} finally { Pop-Location }
