$ErrorActionPreference='Stop'
$root=(Resolve-Path (Join-Path $PSScriptRoot '..')).Path
# Workday serves this PC's home connection; runs only while the owner is signed in.
$python=Join-Path $root '.venv/Scripts/pythonw.exe'
$worker=Join-Path $root 'scripts/internships_workday_relay.py'
if(-not (Test-Path -LiteralPath $python) -or -not (Test-Path -LiteralPath $worker)){
 throw 'Workday relay runtime unavailable'
}
$identity=[Security.Principal.WindowsIdentity]::GetCurrent().Name
$action=New-ScheduledTaskAction -Execute $python -Argument ('"'+$worker+'"') -WorkingDirectory $root
$interval=New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(2) -RepetitionInterval (New-TimeSpan -Hours 2)
$logon=New-ScheduledTaskTrigger -AtLogOn -User $identity
$principal=New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
$settings=New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 40) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName 'MarketDesk Internships Workday Relay' -Action $action -Trigger @($interval,$logon) -Principal $principal -Settings $settings -Force | Out-Null
Write-Output 'Workday relay installed: every 2 hours while signed in.'
