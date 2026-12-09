<#
.SYNOPSIS
  Report completed AgentTeams tasks that still have no business-repo PR.

.DESCRIPTION
  Wraps `scripts/task_to_pr.py --poll`. This script is intentionally read-only:
  it never creates branches or PRs. Its job is to make the backlog of
  "completed but not delivered" tasks visible on a schedule, so a human can run
  `task_to_pr.py --task <id> --apply` (or a dedicated agent can) on purpose.

  Register it next to the intake poll task; see runbooks/task-to-pr.md.

.NOTES
  Exit 0 = poll completed. Exit 1 = at least one app failed.
#>
[CmdletBinding()]
param([switch]$DryRun)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$apps = @("chipdeep", "tradingagents")
$logDir = Join-Path $root "logs\task-to-pr"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir ("{0}.log" -f (Get-Date -Format "yyyy-MM-dd"))

function Log([string]$line) {
  $stamp = (Get-Date).ToString("yyyy-MM-ddTHH:mm:ssK")
  "$stamp $line" | Tee-Object -FilePath $log -Append
}

$failed = 0
foreach ($app in $apps) {
  Log "poll $app"
  & python scripts/task_to_pr.py --poll --app $app *>&1 |
    Tee-Object -FilePath $log -Append | Select-Object -Last 10
  if ($LASTEXITCODE -ne 0) { $failed++; Log "poll failed app=$app rc=$LASTEXITCODE" }
}

if ($failed -gt 0) { Log "poll finished with $failed failure(s)"; exit 1 }
Log "poll finished clean"
exit 0
