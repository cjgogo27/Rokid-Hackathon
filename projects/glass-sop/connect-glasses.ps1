# GlassSOP - put the current tunnel URL into the glasses app and (optionally) install it
#
#   .\connect-glasses.ps1                 # read tunnel URL -> patch -> pack -> install -> launch
#   .\connect-glasses.ps1 -Rebake         # read tunnel URL -> patch -> pack only (no device needed)
#   .\connect-glasses.ps1 -Url wss://xxx.trycloudflare.com/ws/glasses
#
# ASCII only: Windows PowerShell 5.1 reads non-BOM scripts as GBK.
param(
    [switch]$Rebake,
    [switch]$NoLaunch,
    [string]$Url = ""
)

$ErrorActionPreference = 'Continue'
Set-Location -LiteralPath $PSScriptRoot

$adbPath = 'E:\EIR intern\.tools\platform-tools\adb.exe'
$aix     = 'E:\EIR intern\.npm-global\aix.cmd'
$tunLog  = Join-Path $env:TEMP 'glasssop_tunnel.log'
$settings = Join-Path $PSScriptRoot 'glasses\lib\settings.js'
$outAix  = Join-Path $PSScriptRoot 'glasssop.aix'

# ---- 1. work out the wss URL
if ($Url) {
    $wss = $Url
}
else {
    $https = $null
    foreach ($log in @($tunLog, 'E:\EIR intern\.tmp\tunnel.log')) {
        if (Test-Path $log) {
            $m = Select-String -Path $log -Pattern 'https://[a-z0-9-]+\.trycloudflare\.com' -AllMatches
            if ($m) { $https = $m.Matches[0].Value; break }
        }
    }
    if (-not $https) {
        Write-Host "[ERR] no tunnel URL found. Start one first:" -ForegroundColor Red
        Write-Host '      E:\EIR intern\.tools\cloudflared.exe tunnel --url http://127.0.0.1:8765'
        Write-Host '      or pass -Url wss://xxx.trycloudflare.com/ws/glasses'
        exit 1
    }
    $wss = ($https -replace '^https', 'wss') + '/ws/glasses'
}
Write-Host "[url] $wss"

# ---- 2. bake it into settings.js
$txt = Get-Content -LiteralPath $settings -Raw -Encoding UTF8
$new = [regex]::Replace($txt, "export const DEFAULT_SERVER_URL = '[^']*';",
    "export const DEFAULT_SERVER_URL = '$wss';")
if ($new -eq $txt -and $txt -notmatch [regex]::Escape($wss)) {
    Write-Host '[ERR] could not patch settings.js' -ForegroundColor Red
    exit 1
}
[System.IO.File]::WriteAllText($settings, $new, (New-Object System.Text.UTF8Encoding($false)))
Write-Host '[ok] settings.js patched'

# ---- 3. pack
$env:AIX_NPM_REGISTRY = 'npmmirror'
& $aix check .\glasses 2>&1 | Select-String -Pattern 'warning|error|passed' | ForEach-Object { '     ' + $_.Line }
& $aix pack .\glasses -o $outAix 2>&1 | Select-String -Pattern 'Package created|error' | ForEach-Object { '     ' + $_.Line }

if ($Rebake) {
    Write-Host '[done] repacked. Run this script without -Rebake to install.'
    exit 0
}

# ---- 4. device
if (-not (Test-Path $adbPath)) { Write-Host "[ERR] adb not found at $adbPath" -ForegroundColor Red; exit 1 }
$env:PATH = "E:\EIR intern\.tools\platform-tools;$env:PATH"

& $adbPath devices -l 2>&1 | ForEach-Object { '     ' + $_ }
$dev = (& $adbPath devices 2>&1) -split "`n" | Where-Object { $_ -match '\tdevice$' }
if (-not $dev) {
    Write-Host '[ERR] no authorised device. Plug the glasses in, allow USB debugging, then rerun.' -ForegroundColor Red
    exit 1
}

# ---- 5. install + launch
& $aix device set-dev 2>&1 | ForEach-Object { '     ' + $_ }
& $aix install $outAix 2>&1 | ForEach-Object { '     ' + $_ }

if (-not $NoLaunch) {
    & $aix launch-page $outAix pages/index/index 2>&1 | ForEach-Object { '     ' + $_ }
}

Write-Host ''
Write-Host 'Next: on the glasses, the index page already shows the tunnel URL.' -ForegroundColor Green
Write-Host 'Temple tap = start recording. Watch the dashboard at http://127.0.0.1:8765/' -ForegroundColor Green
