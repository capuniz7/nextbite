# Nextbite weekly local token refresh (runs from Windows Task Scheduler).
# Refreshes the Instagram/Threads long-lived tokens, writes them back to .env
# and to this repo's GitHub Secrets using the local `gh` login.
# No GitHub PAT is needed. Token values are never printed or logged.
param([switch]$NoSecrets)

$ErrorActionPreference = 'Continue'
$ch      = Split-Path -Parent $PSScriptRoot
$py      = Join-Path $ch '.venv\Scripts\python.exe'
$gh      = 'C:\Program Files\GitHub CLI\gh.exe'
$repo    = 'capuniz7/nextbite'
$envFile = Join-Path $ch '.env'
$logDir  = Join-Path $ch 'logs'
$log     = Join-Path $logDir 'token-refresh-local.log'
$tmp     = Join-Path $env:TEMP ('nb_tok_' + [guid]::NewGuid().ToString('N'))
$env:PYTHONUTF8 = '1'
# PowerShell can prepend a UTF-8 BOM when piping to native programs; secrets must not get one.
$OutputEncoding = New-Object System.Text.UTF8Encoding $false

New-Item -ItemType Directory -Force $logDir, $tmp | Out-Null
function Write-Log([string]$m) {
    $line = '{0} {1}' -f (Get-Date -Format s), $m
    Add-Content -Path $log -Value $line -Encoding UTF8
    Write-Output $line
}

$failed = $false
try {
    # .env -> this process only
    Get-Content $envFile -Encoding UTF8 | ForEach-Object {
        if ($_ -match '^\s*([A-Z_]+)=(.*)$') { [Environment]::SetEnvironmentVariable($matches[1], $matches[2].Trim(), 'Process') }
    }
    $out = & $py (Join-Path $ch 'tools\refresh_tokens.py') --out $tmp 2>&1
    if ($LASTEXITCODE -ne 0) { $failed = $true }
    $out | ForEach-Object { Write-Log ('refresh: ' + $_) }

    $map = [ordered]@{ 'ig' = 'IG_TOKEN_NEXTBITE'; 'threads' = 'THREADS_TOKEN_NEXTBITE' }
    foreach ($k in $map.Keys) {
        $f = Join-Path $tmp $k
        if (-not ((Test-Path $f) -and (Get-Item $f).Length -gt 0)) { continue }
        $name = $map[$k]
        $val  = (Get-Content $f -Raw).Trim()
        $lines = Get-Content $envFile -Encoding UTF8 | ForEach-Object { if ($_ -match ('^' + $name + '=')) { $name + '=' + $val } else { $_ } }
        [IO.File]::WriteAllLines($envFile, [string[]]$lines, (New-Object Text.UTF8Encoding $false))
        Write-Log ($name + ': .env updated')
        if (-not $NoSecrets) {
            $val | & $gh secret set $name --repo $repo 2>&1 | Out-Null
            if ($LASTEXITCODE -eq 0) { Write-Log ($name + ': GitHub secret updated') }
            else { Write-Log ($name + ': GitHub secret update FAILED (exit ' + $LASTEXITCODE + ')'); $failed = $true }
        }
        Remove-Variable val
    }
}
finally {
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
}
if ($failed) { exit 1 } else { exit 0 }
