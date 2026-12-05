# Registers a Windows scheduled task that runs the checker every N minutes, silently.
# Usage:  .\install_task.ps1            (every 15 minutes)
#         .\install_task.ps1 -Minutes 5
param([int]$Minutes = 15)

$ErrorActionPreference = "Stop"
$TaskName = "YTAutoComment"
$pythonw  = Join-Path $PSScriptRoot ".venv\Scripts\pythonw.exe"
$script   = Join-Path $PSScriptRoot "yt_autocomment.py"

if (-not (Test-Path $pythonw)) { throw "Run .\setup.ps1 first (no .venv found)." }
if (-not (Test-Path (Join-Path $PSScriptRoot "token.json"))) { throw "Sign in first:  .venv\Scripts\python.exe yt_autocomment.py --auth" }

$action   = New-ScheduledTaskAction -Execute $pythonw -Argument "`"$script`"" -WorkingDirectory $PSScriptRoot
$trigger  = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) `
            -RepetitionInterval (New-TimeSpan -Minutes $Minutes)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries `
            -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew `
            -ExecutionTimeLimit (New-TimeSpan -Minutes 10)

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Description "Posts a comment on every new upload to my YouTube channel." -Force | Out-Null

Write-Host "Scheduled task '$TaskName' installed: runs every $Minutes minutes while you're logged in."
Write-Host "Log file: $(Join-Path $PSScriptRoot 'yt_autocomment.log')"
