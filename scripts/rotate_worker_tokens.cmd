@echo off
rem Scheduled entry point for scripts/rotate_worker_tokens.py (see runbooks/rotate-worker-tokens.md).
rem Kept as a .cmd so Task Scheduler does not have to parse nested PowerShell quoting.
cd /d D:\MyWorkspace\agent-platform
python scripts\rotate_worker_tokens.py --apply --threshold 900 --max-per-run 2 --output .tmp\token-rotation-last.json >> .tmp\token-rotation.log 2>&1
