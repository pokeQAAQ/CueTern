param(
    [string]$Python = 'python.exe',
    [string]$Output = '',
    [switch]$AppOnly
)
$ErrorActionPreference='Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
Set-Location -LiteralPath $root
if (-not $Output) { $Output=Join-Path $root '.build' }
$bin=Join-Path $Output 'bin'
New-Item -ItemType Directory -Force -Path $bin | Out-Null
$bin=(Resolve-Path -LiteralPath $bin).Path
$fx="$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319"
$sdkRoot="${env:ProgramFiles(x86)}\Windows Kits\10\UnionMetadata"
$sdk=Get-ChildItem -Path "$sdkRoot\*\Windows.winmd" -File | Sort-Object FullName -Descending | Select-Object -First 1
$facades="${env:ProgramFiles(x86)}\Reference Assemblies\Microsoft\Framework\.NETFramework\v4.8\Facades"
if (!$sdk -or !(Test-Path -LiteralPath "$facades\System.Runtime.dll")) {
    throw 'Install the Windows 10/11 SDK and the .NET Framework 4.8 Developer Pack first.'
}
$wpf = @('PresentationCore','PresentationFramework','WindowsBase','System.Speech') | ForEach-Object {"/reference:$fx\WPF\$_.dll"}
$uia = @('WindowsBase','UIAutomationClient','UIAutomationTypes') | ForEach-Object {"/reference:$fx\WPF\$_.dll"}
$common=@('/nologo','/platform:x64','/codepage:65001','/optimize+','/reference:System.Web.Extensions.dll')
& "$fx\csc.exe" @common /target:exe "/out:$bin\Locate.exe" /reference:System.Runtime.WindowsRuntime.dll "/reference:$($sdk.FullName)" "/reference:$facades\System.Runtime.dll" "/reference:$facades\System.Runtime.InteropServices.WindowsRuntime.dll" @uia src\vision\Locate.cs
if ($LASTEXITCODE -ne 0) { throw 'Locator build failed' }

# Package the original PNG in the standard set of Windows icon sizes.
Add-Type -AssemblyName System.Drawing
$source=[System.Drawing.Image]::FromFile("$root\assets\cuetern.png")
$writer=[IO.BinaryWriter]::new([IO.File]::Create("$bin\CueTern.ico"))
try {
    $sizes=@(16,20,24,32,40,48,64,96,128,256)
    $writer.Write([uint16]0)
    $writer.Write([uint16]1)
    $writer.Write([uint16]$sizes.Count)
    $offset=6+16*$sizes.Count
    $images=[Collections.Generic.List[byte[]]]::new()
    foreach($size in $sizes) {
        $bitmap=[Drawing.Bitmap]::new($size,$size,[Drawing.Imaging.PixelFormat]::Format32bppArgb)
        $canvas=[Drawing.Graphics]::FromImage($bitmap)
        $canvas.InterpolationMode=[Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
        $canvas.PixelOffsetMode=[Drawing.Drawing2D.PixelOffsetMode]::HighQuality
        $canvas.DrawImage($source,0,0,$size,$size)
        $buffer=[IO.MemoryStream]::new()
        $bitmap.Save($buffer,[Drawing.Imaging.ImageFormat]::Png)
        $data=$buffer.ToArray()
        $buffer.Dispose()
        $canvas.Dispose()
        $bitmap.Dispose()
        $images.Add($data)
        $writer.Write([byte]($size%256))
        $writer.Write([byte]($size%256))
        $writer.Write([uint16]0)
        $writer.Write([uint16]1)
        $writer.Write([uint16]32)
        $writer.Write([uint32]$data.Length)
        $writer.Write([uint32]$offset)
        $offset+=$data.Length
    }
    foreach ($image in $images) { $writer.Write($image) }
} finally {
    $writer.Dispose()
    $source.Dispose()
}
$composition=@('/reference:System.Runtime.WindowsRuntime.dll',"/reference:$($sdk.FullName)",
    "/reference:$facades\System.Runtime.dll","/reference:$facades\System.Runtime.InteropServices.WindowsRuntime.dll",
    "/reference:$fx\System.Numerics.dll","/reference:$fx\System.Numerics.Vectors.dll")
$gui=@('/target:winexe','/reference:System.Xaml.dll','/reference:System.Security.dll',"/win32icon:$bin\CueTern.ico",'/resource:assets\cuetern.png,cuetern.png','/resource:src\ui\Glass.xaml,Glass.xaml')
& "$fx\csc.exe" @common @wpf @gui "/out:$bin\CueTern.exe" @composition /resource:assets\flight.png,flight.png /resource:src\ui\Panel.xaml,Panel.xaml src\ui\Panel.cs src\ui\PanelView.cs src\ui\Backdrop.cs src\ui\PanelMotion.cs src\ui\Preferences.cs src\ui\GlassTheme.cs src\ui\Version.cs
if ($LASTEXITCODE -ne 0) {throw 'CueTern build failed'}
if ($AppOnly) { return }
& $Python -X utf8 scripts\package.py --bin $bin --out "$Output\payload.zip"
if ($LASTEXITCODE -ne 0) {throw 'Payload build failed'}
& "$fx\csc.exe" @common @wpf @gui /reference:System.IO.Compression.dll /reference:System.IO.Compression.FileSystem.dll /reference:System.Net.Http.dll /reference:System.Windows.Forms.dll "/out:$Output\CueTern-Setup-x64.exe" "/resource:$Output\payload.zip,payload.zip" /resource:scripts\assets.lock.json,assets.lock.json /resource:src\ui\Setup.xaml,Setup.xaml src\ui\Setup.cs src\ui\GlassTheme.cs src\ui\Version.cs
if ($LASTEXITCODE -ne 0) {throw 'Installer build failed'}
Get-FileHash -LiteralPath "$Output\CueTern-Setup-x64.exe"
