# 开发模式：后端（自动重载，8765）+ Vite 开发服务器（5173，热更新，/api 代理到后端）
# 用法： powershell -ExecutionPolicy Bypass -File scripts\dev.ps1
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root 'backend'
$be = Start-Process -FilePath (Join-Path $Backend '.venv\Scripts\python.exe') `
    -ArgumentList '-m', 'studio.api.server', '--reload' -WorkingDirectory $Backend -PassThru -NoNewWindow
try {
    Push-Location (Join-Path $Root 'frontend')
    npm run dev
} finally {
    Pop-Location
    Stop-Process -Id $be.Id -Force -ErrorAction SilentlyContinue
}
