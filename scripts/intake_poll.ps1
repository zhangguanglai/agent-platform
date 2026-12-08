<#
.SYNOPSIS
  Poll configured business repos for `agent:ready` issues, dispatch them, and
  wake any task that got stuck before its DAG existed.

.DESCRIPTION
  Intended to be registered as a Windows scheduled task (see
  runbooks/intake-automation.md). Each run is appended to logs/intake/YYYY-MM-DD.log.

  Safety: `intake.py` skips issues whose backlog file already exists only when
  `--skip-existing` is passed; we pass it here so a parked issue is not dispatched
  twice by a later poll. Remove issues from the backlog via the normal close path.

.NOTES
  Exit 0 = poll completed (even if nothing ready). Exit 1 = at least one repo failed.
#>
[CmdletBinding()]
param([switch]$DryRun)

$ErrorActionPreference = "Stop"
# 子进程输出是 UTF-8；不设这个会把中文标题按 GBK 解码成乱码写进日志
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$repos = @(
  @{ Repo = "zhangguanglai/chip-deep";     App = "chip-deep" },
  @{ Repo = "zhangguanglai/trading_agents"; App = "tradingagents" }
)

$logDir = Join-Path $root "logs\intake"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir ("{0}.log" -f (Get-Date -Format "yyyy-MM-dd"))

function Log([string]$line) {
  $stamp = (Get-Date).ToString("yyyy-MM-ddTHH:mm:ssK")
  "$stamp $line" | Tee-Object -FilePath $log -Append
}

$failed = 0
foreach ($r in $repos) {
  Log "poll $($r.Repo) -> $($r.App)"
  $intakeArgs = @("scripts/intake.py", "--pull", "--repo", $r.Repo, "--app", $r.App, "--limit", "2", "--skip-dispatched")
  if (-not $DryRun) { $intakeArgs += "--apply" }
  & python @intakeArgs *>&1 | Tee-Object -FilePath $log -Append | Select-Object -Last 8
  if ($LASTEXITCODE -ne 0) { $failed++; Log "intake failed rc=$LASTEXITCODE" }
}

Log "wake stuck tasks (dispatch_watch)"
$watchArgs = @("scripts/dispatch_watch.py", "--minutes", "10")
if (-not $DryRun) { $watchArgs += "--apply" }
& python @watchArgs *>&1 | Tee-Object -FilePath $log -Append | Select-Object -Last 8
if ($LASTEXITCODE -eq 3) { Log "stuck tasks found (see evals/results)" }

if ($failed -gt 0) { Log "poll finished with $failed failure(s)"; exit 1 }
Log "poll finished clean"
exit 0


