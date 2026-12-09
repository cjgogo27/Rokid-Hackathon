param([string]$SerialPort = 'COM8')
$ErrorActionPreference = 'Stop'
$controller = Join-Path $PSScriptRoot '控制端'
$agent = Join-Path $PSScriptRoot '神来一手_Agent'
$connection = Join-Path $agent 'lib/connection.js'
$bin = Join-Path $PSScriptRoot '.runtime'
$state = Join-Path $bin 'live.json'
New-Item -ItemType Directory -Force -Path $bin | Out-Null

$python = (Get-Command python -ErrorAction Stop).Source
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$configure = Join-Path $controller 'configure_agent.py'
$reuse = $false
try {
    $credential = [IO.File]::ReadAllText((Join-Path $env:LOCALAPPDATA 'RokidDexH13/controller.key')).Trim()
    $probe = Invoke-RestMethod -TimeoutSec 4 -Uri 'http://127.0.0.1:8765/v1/status' -Method Post -MaximumRedirection 0 -Headers @{ Authorization = 'Bearer ' + $credential }
    $reuse = ($probe.modes -contains 'rps') -and ($probe.modes -contains 'follow')
} catch { Write-Verbose '本机控制端未通过状态检查。' }
if ($reuse) {
    $url = [regex]::Match([IO.File]::ReadAllText($connection), 'https://[a-zA-Z0-9.-]+(?::[0-9]+)?').Value
    if ($url) {
        & $python $configure $url --check
        if ($LASTEXITCODE -eq 0) {
            Write-Host '当前隧道与灵巧手控制端在线，可以打开眼镜使用。'
            return
        }
    }
    Write-Host '复用已运行的灵巧手控制端，正在更换临时隧道。'
} elseif ([Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port -contains 8765) {
    throw '8765 端口已被占用，无法确认为本机灵巧手控制端。'
}
$tested = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Codex\2026-12-05\e-rokid-dsh-session-session-8c0461fa\work\rps-ready'
if (Test-Path -LiteralPath (Join-Path $tested 'mediapipe')) { $env:PYTHONPATH = $tested }
if (!$reuse) { & $python -c 'import mediapipe,cv2,serial,PIL' 2>$null }
if (!$reuse -and $LASTEXITCODE) {
    $venv = Join-Path $bin 'venv'
    & $python -m venv --system-site-packages $venv
    if ($LASTEXITCODE) { throw '无法创建 Python 环境' }
    $python = Join-Path $venv 'Scripts\python.exe'
    & $python -m pip install -r (Join-Path $controller 'requirements.txt')
    if ($LASTEXITCODE) { throw '控制端依赖安装失败' }
}
$tunnel = Join-Path $bin 'cloudflared.exe'
if (!(Test-Path -LiteralPath $tunnel)) {
    $existing = Join-Path (Split-Path $tested) 'cloudflared.exe'
    if (Test-Path -LiteralPath $existing) { Copy-Item -LiteralPath $existing -Destination $tunnel }
    else { Invoke-WebRequest -UseBasicParsing -Uri 'https://github.com/cloudflare/cloudflared/releases/download/2026.12.0/cloudflared-windows-amd64.exe' -OutFile $tunnel }
}
if ((Get-FileHash -LiteralPath $tunnel).Hash -ne 'D0E5EA55D46D0D28E5B55029F5A960B08751594634EB75E43652AEEB0082BCBA') {
    throw '隧道程序的 SHA-256 校验失败'
}
$serverLog = Join-Path $bin 'controller.log'
$serverArgs = @('-u',('"'+(Join-Path $controller 'server.py')+'"'),'--backend','modbus','--serial',$SerialPort,'--baud','4000000')
$server = $null
if (!$reuse) {
    $server = Start-Process -WindowStyle Hidden -FilePath $python -ArgumentList $serverArgs -PassThru -RedirectStandardOutput $serverLog -RedirectStandardError (Join-Path $bin 'controller.err')
}
$bridge = $null
try {
    $ready = $reuse
    for ($i=0; !$ready -and $i -lt 30; $i++) {
        if ($server.HasExited) { throw ('控制端启动失败，见 ' + (Join-Path $bin 'controller.err')) }
        if ((Get-Content $serverLog -Encoding UTF8 -Raw) -match 'CPU 识别就绪') { $ready = $true; break }
        Start-Sleep -Seconds 1
    }
    if (!$ready) { throw '控制端启动超时' }
    $log = Join-Path $bin 'tunnel.err'
    $bridge = Start-Process -WindowStyle Hidden -FilePath $tunnel -ArgumentList @('tunnel','--no-autoupdate','--protocol','http2','--url','http://127.0.0.1:8765') -PassThru -RedirectStandardError $log
    $url = ''
    for ($i=0; $i -lt 60; $i++) {
        $content = Get-Content $log -Raw
        if ($content -and $content -match '(https://[a-z0-9-]+\.trycloudflare\.com)') { $url=$Matches[1]; break }
        if ($bridge.HasExited) { break }
        Start-Sleep -Seconds 1
    }
    if (!$url) { throw '临时 HTTPS 地址创建失败，请查看 .runtime/tunnel.err' }
    $reachable = $false
    for ($i=0; $i -lt 10; $i++) {
        & $python $configure $url --check
        if ($LASTEXITCODE -eq 0) { $reachable = $true; break }
        if ($bridge.HasExited) { break }
        Start-Sleep -Seconds 2
    }
    if (!$reachable) { throw '新地址还不能访问灵巧手控制端。' }
    & $python $configure $url --pack
    if ($LASTEXITCODE) { throw '新地址校验或 AIX 打包失败。' }
    @{ server=$server.Id; tunnel=$bridge.Id } | ConvertTo-Json | Set-Content $state
    Write-Host '新地址已写入神来一手_Agent，请在 Studio 重新构建并更新眼镜。'
    Write-Host '保持本窗口开启。按 Enter 结束本次服务。'
    [void](Read-Host)
} finally {
    if ($bridge -and !$bridge.HasExited) { Stop-Process -InputObject $bridge }
    # The service releases motor enable after seven seconds without a submitted frame.
    if ($server -and !$server.HasExited) { Start-Sleep -Seconds 8; Stop-Process -InputObject $server }
    if (Test-Path -LiteralPath $state) { Remove-Item -LiteralPath $state }
}
