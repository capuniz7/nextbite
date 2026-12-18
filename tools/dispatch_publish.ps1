# Nextbite publish backup trigger (runs from Windows Task Scheduler, 08:1x/09:3x and 18:1x/19:3x KST).
# GitHub scheduled runs can be late or missing, so this PC also starts the publish workflow by hand
# (workflow_dispatch, mode=run) when today's item for this window is still waiting in queue.json.
# Running twice is harmless: publish.py posts one approved, due item per run and skips posted ones.

$ErrorActionPreference = 'Continue'
$ch     = Split-Path -Parent $PSScriptRoot
$gh     = 'C:\Program Files\GitHub CLI\gh.exe'
$repo   = 'capuniz7/nextbite'
$logDir = Join-Path $ch 'logs'
$log    = Join-Path $logDir 'publish-dispatch.log'
New-Item -ItemType Directory -Force $logDir | Out-Null
function Write-Log([string]$m) {
    $line = '{0} {1}' -f (Get-Date -Format s), $m
    Add-Content -Path $log -Value $line -Encoding UTF8
    Write-Output $line
}

$slot = if ((Get-Date).Hour -lt 14) { 'am' } else { 'reel' }   # 2026-12-18: 저녁 칸은 릴스(reel)
$id   = 'NB{0}-{1}' -f (Get-Date -Format 'yyyyMMdd'), $slot

Set-Location $ch
git fetch -q origin main 2>$null
$raw = git show origin/main:publisher/queue.json 2>$null
if (-not $raw) { Write-Log "$id queue.json 읽기 실패(네트워크?) - 그래도 실행 시도"; $item = $null; $force = $true }
else {
    $q = ($raw -join "`n") | ConvertFrom-Json
    $item = $q.items | Where-Object { $_.id -eq $id } | Select-Object -First 1
    $force = $false
}
if (-not $force) {
    if (-not $item) { Write-Log "$id 대기열에 없음 - 건너뜀(제작 누락이면 nextbite-make-backup 확인)"; exit 0 }
    if (-not $item.approved) { Write-Log "$id 승인 전 - 건너뜀"; exit 0 }
    if ($item.status -notin @('pending', 'partial')) { Write-Log "$id 상태 $($item.status) - 건너뜀"; exit 0 }
}

$busy = & $gh run list --repo $repo --workflow publish.yml --limit 5 --json status --jq '[.[] | select(.status != "completed")] | length' 2>$null
if ($busy -and [int]$busy -gt 0) { Write-Log "$id 이미 실행 중인 게시 작업 $busy 개 - 건너뜀"; exit 0 }

& $gh workflow run publish.yml --repo $repo -f mode=run 2>&1 | Out-Null
if ($LASTEXITCODE -eq 0) { Write-Log "$id 게시 작업 시작(workflow_dispatch, 예정 $($item.publish_at))" }
else { Write-Log "$id 게시 작업 시작 실패(gh 종료 코드 $LASTEXITCODE)"; exit 1 }
