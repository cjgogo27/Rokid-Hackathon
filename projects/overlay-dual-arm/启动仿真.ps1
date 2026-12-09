param([string]$Python, [string]$Cloudflared)
$ErrorActionPreference='Stop'
$runtime=Join-Path $PSScriptRoot '.runtime'
$agent=Join-Path $PSScriptRoot '叠影双臂_Agent'
$config=Join-Path $agent 'lib\connection.js'
$env:PYTHONUTF8='1'
$env:PYTHONDONTWRITEBYTECODE='1'
$health='http://127.0.0.1:8772/health'
$token=[IO.File]::ReadAllText((Join-Path $PSScriptRoot 'sim/access.key')).Trim()
$headers=@{Authorization="Bearer $token"}
if ([Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port -contains 8772) {
    $info=Invoke-RestMethod -Uri $health -Method Post -Headers $headers -TimeoutSec 8
    if ($info.service -ne 'ehr21g-tag-path-v1') {throw '8772 已有其他服务'}
    $url=[regex]::Match([IO.File]::ReadAllText($config),'https://[A-Za-z0-9.-]+').Value
    if ($url -and $url -notmatch 'localhost') {
        try {
            $check=Invoke-WebRequest -UseBasicParsing -Uri ($url+'/health') -Method Options -TimeoutSec 12
            if ($check.StatusCode -eq 204) {Write-Host '叠影双臂仿真服务和隧道已在线。';return}
        } catch { Write-Host '旧隧道未响应，准备为当前服务生成新地址。' }
    }
    $reuse=$true
} else {$reuse=$false}
New-Item -Path $runtime -ItemType Directory -Force | Out-Null
if (!$Python) {
    $known=Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Codex\2026-11-20\e-eir-intern-dsh-session-session-2\work\enpire311\Scripts\python.exe'
    if (Test-Path -LiteralPath $known) {$Python=$known} else {$Python=(Get-Command python).Source}
}
if (!$reuse) {
    & $Python -c "import mujoco,cv2,numpy,scipy,PIL; assert mujoco.__version__=='3.3.7'" 2>$null
    if ($LASTEXITCODE) {
        $venv=Join-Path $runtime 'venv'
        & $Python -m venv $venv
        if ($LASTEXITCODE){throw '请使用 Python 3.11 或 3.12'}
        $Python=Join-Path $venv 'Scripts/python.exe'
        & $Python -m pip install -r (Join-Path $PSScriptRoot 'requirements.txt')
        if ($LASTEXITCODE){throw 'MuJoCo 环境安装失败'}
    }
    if (!(Get-Command ffmpeg -ErrorAction SilentlyContinue) -and !$env:STACK_FFMPEG) {
        $ff=& $Python -c "import imageio_ffmpeg as f; print(f.get_ffmpeg_exe())" 2>$null
        if ($LASTEXITCODE){$ff=& python -c "import imageio_ffmpeg as f; print(f.get_ffmpeg_exe())" 2>$null}
        if (!$ff -or !(Test-Path -LiteralPath $ff)){throw '请安装 requirements.txt 中的 imageio-ffmpeg 或添加 ffmpeg 到 PATH'}
        $env:STACK_FFMPEG=$ff
    }
}
if (!$Cloudflared){
    $bin=Get-Command cloudflared -ErrorAction SilentlyContinue
    if ($bin){$Cloudflared=$bin.Source} else {
        $Cloudflared=Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Codex\2026-12-05\e-rokid-dsh-session-session-8c0461fa\work\cloudflared.exe'
    }
}
if (!(Test-Path -LiteralPath $Cloudflared)){throw '请安装 cloudflared 或用 -Cloudflared 指定程序路径'}
$svc=$null
$tunnel=$null
try {
    if (!$reuse) {
        $path=Join-Path $PSScriptRoot 'sim/server.py'
        $svc=Start-Process -WindowStyle Hidden -FilePath $Python -ArgumentList @('-u',('"'+$path+'"')) -RedirectStandardError (Join-Path $runtime 'server.err') -RedirectStandardOutput (Join-Path $runtime 'server.log') -PassThru
        $ok=$false
        for($i=0;$i -lt 25;$i++){
            if ($svc.HasExited){throw '服务启动失败，请看 .runtime/server.err'}
            try {$ok=(Invoke-RestMethod -Uri $health -Headers $headers -Method Post -TimeoutSec 1).service -eq 'ehr21g-tag-path-v1'} catch {}
            if ($ok){break}
            Start-Sleep -Seconds 1
        }
        if(!$ok){throw '服务启动超时'}
    }
    $log=Join-Path $runtime 'tunnel.err'
    $tunnel=Start-Process -WindowStyle Hidden -FilePath $Cloudflared -ArgumentList @('tunnel','--no-autoupdate','--protocol','http2','--url','http://127.0.0.1:8772') -PassThru -RedirectStandardError $log
    $url=''
    for($i=0;$i -lt 60;$i++){
        if($tunnel.HasExited){throw '隧道启动失败，请看 .runtime/tunnel.err'}
        $raw=Get-Content -LiteralPath $log -Raw -ErrorAction SilentlyContinue
        if ($raw -match '(https://[a-z0-9-]+\.trycloudflare\.com)') {$url=$Matches[1];break}
        Start-Sleep -Seconds 1
    }
    if (!$url){throw '没有获取到隧道地址'}
    & $Python (Join-Path $PSScriptRoot 'configure.py') $url
    if ($LASTEXITCODE){throw '更新隧道配置失败'}
    $bin=Get-Command aix.cmd -ErrorAction SilentlyContinue
    $cli=if ($bin){$bin.Source}else{'E:\EIR intern\.npm-global\aix.cmd'}
    if (Test-Path -LiteralPath $cli){
        & $cli pack $agent -o (Join-Path $PSScriptRoot '叠影双臂-标签轨迹版.aix')
        if ($LASTEXITCODE){throw '打包失败'}
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot '叠影双臂-标签轨迹版.aix') -Destination (Join-Path $PSScriptRoot '叠影双臂-单次示范.aix') -Force
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot '叠影双臂-标签轨迹版.aix') -Destination (Join-Path $PSScriptRoot '叠影双臂-比赛录屏.aix') -Force
    }
    Write-Host '地址已变更。请在 Studio 重新导入 叠影双臂_Agent 并更新眼镜。'
    [void](Read-Host '使用期间保持窗口开启，按 Enter 停止本次启动的服务')
} finally {
    if ($tunnel -and !$tunnel.HasExited){$tunnel.Kill()}
    if ($svc -and !$svc.HasExited){$svc.Kill()}
}
