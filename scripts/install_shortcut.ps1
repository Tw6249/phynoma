# 在桌面创建「Multi-Agent Studio」快捷方式（双击即 launch.ps1）。删除快捷方式即可撤销。
$Launch = Join-Path $PSScriptRoot 'launch.ps1'
$Lnk = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Phynoma.lnk'
$s = (New-Object -ComObject WScript.Shell).CreateShortcut($Lnk)
$s.TargetPath = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
$s.Arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$Launch`""
$s.WorkingDirectory = Split-Path -Parent $PSScriptRoot
$icon = Join-Path (Split-Path -Parent $PSScriptRoot) 'desktop\icon.ico'
if (Test-Path $icon) { $s.IconLocation = "$icon,0" }
$s.Description = 'Phynoma — 自然智能探索工作台'
$s.Save()
Write-Host "已创建 $Lnk"
