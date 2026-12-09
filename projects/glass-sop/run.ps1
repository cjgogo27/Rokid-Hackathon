# GlassSOP launcher for Windows
#
#   .\run.ps1                 start server
#   .\run.ps1 -Demo           start server + inject 12 synthetic frames after 4s
#   .\run.ps1 -Tunnel         also open a Cloudflare tunnel, print the wss URL for the glasses
#   .\run.ps1 -Demo -Tunnel   everything (use this for the on-site demo)
#   .\run.ps1 -Port 9000
#
# NOTE: this file is ASCII-only on purpose. Windows PowerShell 5.1 reads
# non-BOM scripts as GBK (cp936) and would mis-parse Chinese text.
param(
    [switch]$Demo,
    [switch]$Tunnel,
    [int]$Port = 8765
)

# 'Continue' on purpose: uvicorn logs to stderr, and 'Stop' would turn every
# log line into a terminating NativeCommandError.
$ErrorActionPreference = 'Continue'
Set-Location -LiteralPath $PSScriptRoot

# ---- env: deps were installed with --target into E:\EIR intern\.pylibs
$libs = Join-Path (Resolve-Path "$PSScriptRoot\..\..").Path '.pylibs'
if (Test-Path $libs) {
    $env:PYTHONPATH = $libs
    Write-Host "[env] PYTHONPATH=$libs"
}

# ---- MuJoCo offscreen backend: project defaults to egl (Linux), Windows needs wgl
if (-not $env:MUJOCO_GL) {
    $env:MUJOCO_GL = 'wgl'
    Write-Host "[env] MUJOCO_GL=wgl"
}

# ---- dependency check
$probe = "import importlib.util as u;print(','.join([m for m in ['mujoco','mink','cv2','fastapi','uvicorn','websockets','scipy','numpy'] if u.find_spec(m) is None]))"
$missing = & python -c $probe
if ($LASTEXITCODE -ne 0) {
    Write-Host "[ERR] python not found" -ForegroundColor Red
    exit 1
}
if ($missing.Trim()) {
    Write-Host "[ERR] missing modules: $missing" -ForegroundColor Red
    Write-Host "      python -m pip install -i https://mirrors.aliyun.com/pypi/simple/ --target `"$libs`" mujoco mink qpsolvers daqp fastapi uvicorn websockets"
    exit 1
}
if (-not (Test-Path 'data/models/piper/piper.xml')) {
    Write-Host "[ERR] missing piper model" -ForegroundColor Red
    exit 1
}

Write-Host "[ok] deps + model ready"
Write-Host "     dashboard http://127.0.0.1:$Port/"
Write-Host "     health    http://127.0.0.1:$Port/api/health"

# ---- Cloudflare quick tunnel
if ($Tunnel) {
    $cf = 'E:\EIR intern\.tools\cloudflared.exe'
    if (-not (Test-Path $cf)) {
        $cmd = Get-Command cloudflared -ErrorAction SilentlyContinue
        if ($cmd) { $cf = $cmd.Source }
    }
    if (-not (Test-Path $cf)) {
        Write-Host "[warn] cloudflared not found, skip tunnel" -ForegroundColor Yellow
    }
    else {
        $log = Join-Path $env:TEMP 'glasssop_tunnel.log'
        Remove-Item $log -ErrorAction SilentlyContinue
        Start-Process -FilePath $cf -ArgumentList @('tunnel', '--url', "http://127.0.0.1:$Port", '--no-autoupdate') -RedirectStandardError $log -WindowStyle Hidden | Out-Null
        Write-Host "[tunnel] waiting for public hostname..."
        $url = $null
        for ($i = 0; $i -lt 40; $i++) {
            Start-Sleep -Milliseconds 800
            if (Test-Path $log) {
                $m = Select-String -Path $log -Pattern 'https://[a-z0-9-]+\.trycloudflare\.com' -AllMatches
                if ($m) { $url = $m.Matches[0].Value; break }
            }
        }
        if ($url) {
            $wss = $url -replace '^https', 'wss'
            Write-Host ""
            Write-Host "  Put this into the glasses app:" -ForegroundColor Green
            Write-Host "  $wss/ws/glasses" -ForegroundColor Green
            Write-Host ""
        }
        else {
            Write-Host "[warn] no hostname, check $log" -ForegroundColor Yellow
        }
    }
}

# ---- demo data
if ($Demo) {
    # no --task: mock_glasses.py defaults to the current demo task (pick up a cup)
    $mock = "Start-Sleep -Seconds 4; python tools/mock_glasses.py --synthetic --frames 10"
    Start-Process -FilePath 'powershell' -ArgumentList @('-NoProfile', '-Command', $mock) -WorkingDirectory $PSScriptRoot -WindowStyle Minimized | Out-Null
    Write-Host "[demo] injecting 12 synthetic frames in 4s"
}

Write-Host "========================================"
& python -m uvicorn server.app:app --host 127.0.0.1 --port $Port
