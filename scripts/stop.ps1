# 停止后台运行的后端（按 PID 文件；找不到时按端口）
param([int]$Port = 8765)
$PidFile = Join-Path (Split-Path -Parent $PSScriptRoot) 'data\server.pid'
$ids = @()
if (Test-Path $PidFile) { $ids += [int](Get-Content $PidFile); Remove-Item $PidFile }
$ids += Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
    Select-Object -ExpandProperty OwningProcess
$ids = $ids | Sort-Object -Unique
if (-not $ids) { Write-Host '没有找到正在运行的后端'; return }
foreach ($id in $ids) {
    Stop-Process -Id $id -Force -ErrorAction SilentlyContinue
    Write-Host "已停止后端（PID $id）"
}
