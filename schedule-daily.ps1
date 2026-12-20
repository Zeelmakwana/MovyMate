# Replace the existing task. A missed evening run should never start at sign-in.
$ErrorActionPreference = "Stop"
$python = (Resolve-Path (Join-Path $PSScriptRoot ".venv\Scripts\pythonw.exe")).Path
$script = Join-Path $PSScriptRoot "update_project.py"
$action = New-ScheduledTaskAction -Execute $python -Argument ('-B "{0}"' -f $script) -WorkingDirectory $PSScriptRoot
$trigger = New-ScheduledTaskTrigger -Daily -At ([datetime]::Today.AddHours(19))
# Start only on AC power and while idle. Let an active SQLite/CSV publication finish.
$settings = New-ScheduledTaskSettingsSet -RunOnlyIfIdle -IdleDuration (New-TimeSpan -Minutes 10) `
    -IdleWaitTimeout (New-TimeSpan -Hours 2) -DontStopOnIdleEnd -DontStopIfGoingOnBatteries `
    -RunOnlyIfNetworkAvailable -Priority 10 -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 2)
Register-ScheduledTask -TaskName "MovyMate Daily Sync" -Action $action -Trigger $trigger `
    -Settings $settings -Force -Description "Silent MovyMate check daily at 19:00 local time when idle, online and plugged in. Log in data\film_catalog.log."
