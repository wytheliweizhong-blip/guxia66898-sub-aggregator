# 一次性安装：注册 Windows 计划任务，每 6 小时自动运行 run_local.ps1
# 用法：在仓库目录上用【管理员】PowerShell 执行：  .\setup_schedule.ps1
# 卸载：  Unregister-ScheduledTask -TaskName "SubAggregatorUpdate" -Confirm:$false
$ErrorActionPreference = "Stop"

$exe  = Join-Path $PSScriptRoot "run_local.ps1"
$log  = Join-Path $PSScriptRoot "work\schedule.log"
New-Item -ItemType Directory -Force -Path (Split-Path $log) | Out-Null

$action  = New-ScheduledTaskAction -Execute "powershell.exe" `
  -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$exe`" >> `"$log`" 2>&1"
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(2) `
  -RepetitionInterval (New-TimeSpan -Hours 6)
$setting = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew `
  -ExecutionTimeLimit (New-TimeSpan -Hours 1)

Register-ScheduledTask -TaskName "SubAggregatorUpdate" -Action $action -Trigger $trigger `
  -Settings $setting -Description "免费节点聚合+本地测速 每6小时更新" -Force | Out-Null

Write-Host "已注册计划任务 SubAggregatorUpdate（每 6 小时一次，日志：work\schedule.log）"
Write-Host "立即手动测试可运行：  Start-ScheduledTask -TaskName SubAggregatorUpdate"
