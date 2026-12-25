[CmdletBinding()]
param(
    [string]$Python='python.exe',
    [string]$AudioFixtures='',
    [switch]$ReuseBuild
)

$ErrorActionPreference='Stop'
$root=(Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$build=Join-Path $root '.build'
$validation=Join-Path $build 'validation'

function Invoke-ValidationProgram {
    param([string]$Path,[string]$Options,[int]$Timeout)
    $process=Start-Process -FilePath $Path -ArgumentList $Options -WorkingDirectory (Split-Path -Parent $Path) -PassThru -WindowStyle Hidden
    try {
        if (!$process.WaitForExit($Timeout)) { throw "Validation timed out. Inspect process $($process.Id)." }
        if ($process.ExitCode -ne 0) { throw "Validation failed for $(Split-Path -Leaf $Path) with exit code $($process.ExitCode)." }
    } finally { $process.Dispose() }
}

if ($AudioFixtures) { $AudioFixtures=(Resolve-Path -LiteralPath $AudioFixtures).Path }
Push-Location -LiteralPath $root
try {
    if (!$ReuseBuild) { & "$PSScriptRoot\build.ps1" -Python $Python }
    & "$PSScriptRoot\check-layout.ps1"
    New-Item -ItemType Directory -Path $validation -Force | Out-Null
    try {
        Invoke-ValidationProgram "$build\CueTern-Setup-x64.exe" ('--verify-install "' + $validation + '"') 1800000
    } catch {
        $message=Join-Path $validation 'setup-error.txt'
        if (Test-Path -LiteralPath $message) { Write-Warning (Get-Content -Raw -Encoding UTF8 -LiteralPath $message) }
        throw
    }
    $leaf=(Get-Content -Encoding UTF8 -LiteralPath "$validation\verified.txt" -Raw).Trim()
    if ($leaf -notmatch '^app-[0-9]+\.[0-9]+\.[0-9]+-[a-f0-9]{8}$') { throw 'Unexpected installation path' }
    $app=Join-Path $validation $leaf
    Set-Location -LiteralPath $app
    & .\python\python.exe -I -X utf8 -B scripts\bootstrap.py --check --cache "$validation\.cuetern-cache"
    if ($LASTEXITCODE -ne 0) { throw 'Runtime verification failed' }
    if ($AudioFixtures) {
        Copy-Item -LiteralPath "$root\tests\fixture_audio.py" -Destination "$app\panel"
        New-Item -ItemType Directory -Path "$app\panel\qa" -Force | Out-Null
        foreach($name in @('callqa','calltest','firststep','gg','interrupt','launcher','simulation','steer','testzh','voice2')) {
            Copy-Item -LiteralPath (Join-Path $AudioFixtures "$name.wav") -Destination "$app\panel\qa"
        }
    }
    Invoke-ValidationProgram "$app\CueTern.exe" '--check' 150000
    $result=Get-Content -LiteralPath "$app\panel\qa\result.txt" -Encoding UTF8 -First 1
    if ($result -notmatch '^\d+ ok$') { throw 'UI verification failed' }
    Write-Output "WPF self-check $result"
    Get-ChildItem -Path "$root\tests\*.py" -File | Copy-Item -Destination "$app\panel"
    & .\python\python.exe -E -s -B -X utf8 -m unittest discover -s panel -q
    if ($LASTEXITCODE -ne 0) { throw 'Test suite failed' }
    Write-Output "Validated $leaf"
} finally {
    Pop-Location
}
