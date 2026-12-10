@echo off
rem Scheduled entry point for scripts/rotate_worker_tokens.py (see runbooks/rotate-worker-tokens.md).
rem Kept as a .cmd so Task Scheduler does not have to parse nested PowerShell quoting.
cd /d D:\MyWorkspace\agent-platform
if not exist logs\token-rotate mkdir logs\token-rotate
python scripts\rotate_worker_tokens.py --apply --force --threshold 2400 --busy-floor 900 --max-per-run 2 --output logs\token-rotate\last.json >> logs\token-rotate\token-rotation.log 2>&1
