# Schedule "python -m ops.refresh" with Windows Task Scheduler: 02:00, 08:00, 14:00 and 20:00.
#
#   powershell -ExecutionPolicy Bypass -File scripts\schedule_refresh.ps1           # create or update
#   powershell -ExecutionPolicy Bypass -File scripts\schedule_refresh.ps1 -Remove   # delete the task
#
# Every 6 hours because the shortest feed (Hypebeast) keeps about 15 hours of articles:
# even if one run is missed, nothing is lost. Cost does not depend on frequency: each
# article is tagged once, whenever it first appears.
#
# Runs only while you are logged on, so no Windows password is stored. A missed run
# (laptop off or asleep) starts as soon as possible afterwards. Output: logs\refresh.log
param([switch]$Remove)

$TaskName = "Fashion Brief refresh"
$Root = Split-Path -Parent $PSScriptRoot

if ($Remove) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Output "Removed task '$TaskName'."
    return
}

# pythonw.exe runs without opening a console window every 6 hours.
$Python = Join-Path $Root ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $Python)) { throw "Not found: $Python. Create the virtual environment first." }

$Action = New-ScheduledTaskAction -Execute $Python -Argument "-m ops.refresh" -WorkingDirectory $Root
$Triggers = "02:00", "08:00", "14:00", "20:00" | ForEach-Object { New-ScheduledTaskTrigger -Daily -At $_ }
$Settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -RunOnlyIfNetworkAvailable `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Hours 1) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$Principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Triggers -Settings $Settings `
    -Principal $Principal -Description "Fashion Brief: ingest, tag, dbt build, weekly brief when due." -Force | Out-Null

$Info = Get-ScheduledTaskInfo -TaskName $TaskName
Write-Output "Task '$TaskName' registered. Next run: $($Info.NextRunTime)"
