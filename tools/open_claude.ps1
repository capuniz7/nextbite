# Opens the Claude desktop app if it is not running, so Nextbite's Claude scheduled tasks
# (nextbite-daily-make 21:25, nextbite-make-backup 06:45/22:45, nextbite-plan-2day 10:50) can run.
# Runs from Windows Task Scheduler a few minutes before each task.
$ch     = Split-Path -Parent $PSScriptRoot
$logDir = Join-Path $ch 'logs'
New-Item -ItemType Directory -Force $logDir | Out-Null
$log = Join-Path $logDir 'open-claude.log'
if (Get-Process -Name claude -ErrorAction SilentlyContinue) {
    Add-Content -Path $log -Value ('{0} 이미 실행 중' -f (Get-Date -Format s)) -Encoding UTF8
    exit 0
}
Start-Process 'explorer.exe' 'shell:AppsFolder\Claude_pzs8sxrjxfjjc!Claude'
Add-Content -Path $log -Value ('{0} Claude 앱 실행' -f (Get-Date -Format s)) -Encoding UTF8
