<#
.SYNOPSIS
  Register the faceless-YouTube autopilot with Windows Task Scheduler.

.DESCRIPTION
  Creates a scheduled task with one trigger per time-slot. Each trigger runs
  run.py --upload (one fresh video), so your 3 daily videos are spread across
  the day (better for the algorithm than posting all at once).

  Your PC must be powered on at these times. For always-on posting even when the
  PC is off, use the GitHub Actions option instead (.github/workflows/daily.yml).

.EXAMPLE
  # From the project folder, in an ADMIN PowerShell:
  ./register_task.ps1

.EXAMPLE
  ./register_task.ps1 -Times "08:00","13:00","18:00" -TaskName "MyChannel"
#>
param(
  [string[]]$Times = @("09:00", "14:00", "19:00"),
  [string]$TaskName = "FacelessYouTubeAutopilot"
)

$ErrorActionPreference = "Stop"
$projectDir = $PSScriptRoot
$python = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $python) { $python = (Get-Command py -ErrorAction SilentlyContinue).Source }
if (-not $python) { throw "Python not found on PATH." }

Write-Host "Project : $projectDir"
Write-Host "Python  : $python"
Write-Host "Times   : $($Times -join ', ')"

$action = New-ScheduledTaskAction -Execute $python `
  -Argument "run.py --upload" -WorkingDirectory $projectDir

$triggers = foreach ($t in $Times) {
  New-ScheduledTaskTrigger -Daily -At ([datetime]::ParseExact($t, "HH:mm", $null))
}

$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable `
  -DontStopOnIdleEnd -ExecutionTimeLimit (New-TimeSpan -Hours 2) `
  -RestartCount 2 -RestartInterval (New-TimeSpan -Minutes 5)

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $triggers `
  -Settings $settings -Description "Auto-generate & upload faceless YouTube videos" `
  -Force | Out-Null

Write-Host ""
Write-Host "Registered task '$TaskName'." -ForegroundColor Green
Write-Host "Test it now with:  Start-ScheduledTask -TaskName '$TaskName'"
Write-Host "Remove it with:    Unregister-ScheduledTask -TaskName '$TaskName' -Confirm:`$false"
