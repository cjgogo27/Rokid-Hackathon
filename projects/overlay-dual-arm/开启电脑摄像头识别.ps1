param([int]$Camera=0,[string]$Python)
$ErrorActionPreference='Stop'
$env:PYTHONUTF8='1'
if(!$Python){
    $known=Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Codex/2026-11-20/e-eir-intern-dsh-session-session-2/work/enpire311/Scripts/python.exe'
    $venv=Join-Path $PSScriptRoot '.runtime/venv/Scripts/python.exe'
    if(Test-Path -LiteralPath $venv){$Python=$venv}elseif(Test-Path -LiteralPath $known){$Python=$known}else{$Python=(Get-Command python).Source}
}
& $Python (Join-Path $PSScriptRoot 'sim/desk_camera.py') --camera $Camera
exit $LASTEXITCODE
