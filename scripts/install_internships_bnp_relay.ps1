$ErrorActionPreference='Stop'
$root=(Resolve-Path (Join-Path $PSScriptRoot '..')).Path
# The project venv has Playwright; the invisible desktop needs an interactive session.
$python=Join-Path $root '.venv/Scripts/pythonw.exe'
$worker=Join-Path $root 'scripts/internships_bnp_relay.py'
if(-not (Test-Path -LiteralPath $python) -or -not (Test-Path -LiteralPath $worker)){
 throw 'BNP relay runtime unavailable'
}
$identity=[Security.Principal.WindowsIdentity]::GetCurrent().Name
$action=New-ScheduledTaskAction -Execute $python -Argument ('"'+$worker+'"') -WorkingDirectory $root
$interval=New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(2) -RepetitionInterval (New-TimeSpan -Hours 2)
$logon=New-ScheduledTaskTrigger -AtLogOn -User $identity
$principal=New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
$settings=New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 40) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName 'MarketDesk Internships BNP Relay' -Action $action -Trigger @($interval,$logon) -Principal $principal -Settings $settings -Force | Out-Null
Write-Output 'BNP relay installed: every 2 hours while signed in.'
