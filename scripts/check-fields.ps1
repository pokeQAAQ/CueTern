# Optional offline regression on a temporary WPF surface. Requires scripts/build.ps1.
$ErrorActionPreference='Stop'
$root=(Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$fx="$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319"
$bin=Join-Path $root '.build\FieldSurface.exe'
if (!(Test-Path -LiteralPath "$root\.build\bin\Locate.exe")) { throw 'Run scripts/build.ps1 first.' }
$wpf=@('PresentationCore','PresentationFramework','WindowsBase') | ForEach-Object {"/reference:$fx\WPF\$_.dll"}
& "$fx\csc.exe" /nologo /platform:x64 /codepage:65001 /target:exe "/out:$bin" @wpf /reference:System.Xaml.dll /reference:System.Web.Extensions.dll "$root\tests\FieldSurface.cs"
if ($LASTEXITCODE -ne 0) { throw 'Fixture did not compile.' }
& $bin
if ($LASTEXITCODE -ne 0) { throw 'Window helper check failed.' }
