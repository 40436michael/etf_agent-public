# Scheduled runs against the production worktree (design 5.7).
#
#   powershell -ExecutionPolicy Bypass -File scripts\register_tasks.ps1
#
# The program itself decides whether a day needs a D-Plan (agent.run_daily.scheduled_trade_date), so the
# triggers stay simple. pythonw.exe keeps a console window from sitting open while the evening run waits
# for the DataPack; every run leaves a line in C:\etf_agent_data\runs\runs.log.
# Interactive logon is required for the Windows notifications: the PC must stay logged on (locking is fine).
#
# ASCII only: Windows PowerShell 5.1 reads a BOM-less script in the ANSI code page.
param([string]$Prod = "C:\etf_agent_prod")
$ErrorActionPreference = "Stop"

$pyw = Join-Path $Prod ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $pyw)) { throw "missing $pyw - run scripts\setup_prod.ps1 first" }
$user = "$env:USERDOMAIN\$env:USERNAME"
$sunThu = @("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday")
$monFri = @("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")

function Register-EtfTask([string]$name, [string]$mode, $triggers, [TimeSpan]$limit) {
    $action = New-ScheduledTaskAction -Execute $pyw -Argument "-m agent.run_daily --mode $mode" -WorkingDirectory $Prod
    $settings = New-ScheduledTaskSettingsSet -WakeToRun -StartWhenAvailable -MultipleInstances IgnoreNew `
        -RestartInterval (New-TimeSpan -Minutes 10) -RestartCount 3 -ExecutionTimeLimit $limit `
        -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $triggers -Settings $settings `
        -Principal $principal -Force | Out-Null
}

# The evening run retries every 10 minutes until 23:00 and the morning run until 08:30, so their time limits
# cover the whole wait instead of one hour.
Register-EtfTask "ETF-Agent-Prelim" "prelim" (New-ScheduledTaskTrigger -Weekly -DaysOfWeek $sunThu -At "19:30") `
    (New-TimeSpan -Hours 4)
# From 11/13 the morning runs at 07:30 (it sees 2.5 hours of US after-hours trading) and the checks at 08:15 and
# 08:40 (the user's 11/12 choice; before, 05:30 and 07:30 / 08:15).
Register-EtfTask "ETF-Agent-Final" "final" (New-ScheduledTaskTrigger -Weekly -DaysOfWeek $monFri -At "07:30") `
    (New-TimeSpan -Hours 1 -Minutes 30)
Register-EtfTask "ETF-Agent-Check" "check" @(
    (New-ScheduledTaskTrigger -Weekly -DaysOfWeek $monFri -At "08:15"),
    (New-ScheduledTaskTrigger -Weekly -DaysOfWeek $monFri -At "08:40")) (New-TimeSpan -Minutes 15)
# Saturday 06:00, an hour after the US Friday close (05:00 Taipei from 11/1): the week's review a day before the
# Sunday evening run. It submits nothing.
Register-EtfTask "ETF-Agent-Review" "review" (New-ScheduledTaskTrigger -Weekly -DaysOfWeek Saturday -At "06:00") `
    (New-TimeSpan -Hours 1)

# Never sleep or hibernate on AC power, so the 19:30 and 07:30 runs find the PC awake.
powercfg /change standby-timeout-ac 0
powercfg /change hibernate-timeout-ac 0

Get-ScheduledTask -TaskName "ETF-Agent-*" | ForEach-Object {
    $info = $_ | Get-ScheduledTaskInfo
    "{0,-18} {1,-8} next {2}" -f $_.TaskName, $_.State, $info.NextRunTime
}
