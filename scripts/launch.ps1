# 一键启动：检查 Magpie → 需要时构建前端 → 后台启动后端 → 用 Edge 应用模式打开独立窗口
# 用法： powershell -ExecutionPolicy Bypass -File scripts\launch.ps1 [-Port 8765] [-Rebuild]
param([int]$Port = 8765, [switch]$Rebuild, [switch]$Browser)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root 'backend'
$Frontend = Join-Path $Root 'frontend'
$Desktop = Join-Path $Root 'desktop'
$Python = Join-Path $Backend '.venv\Scripts\python.exe'
$ElectronExe = Join-Path $Desktop 'node_modules\electron\dist\electron.exe'
$PidFile = Join-Path $Root 'data\server.pid'
$Url = "http://127.0.0.1:$Port"

function Test-Url($u) {
    try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 $u | Out-Null; return $true } catch { return $false }
}

# 1. 网关已内置于 Studio 后端，无需强制启动外部 Magpie（仍可在应用内切换外部 Magpie 或一键导入其配置）

# 2. Python 环境
if (-not (Test-Path $Python)) {
    Write-Host '首次运行：创建 Python 虚拟环境并安装依赖…'
    python -m venv (Join-Path $Backend '.venv')
    & $Python -m pip install -q -r (Join-Path $Backend 'requirements.txt')
}

# 3. 前端构建产物
if ($Rebuild -or -not (Test-Path (Join-Path $Frontend 'dist\index.html'))) {
    Write-Host '构建前端…'
    Push-Location $Frontend
    try {
        if (-not (Test-Path 'node_modules')) { npm ci --no-audit --no-fund }
        npm run build
    } finally { Pop-Location }
}

# 4. 默认启动独立 Electron 桌面端（自动托管后端，不依赖 Edge）
if (-not $Browser) {
    if (-not (Test-Path $ElectronExe)) {
        Write-Host '首次启动桌面端：安装 Electron 运行时…'
        Push-Location $Desktop
        try { npm install --no-audit --no-fund } finally { Pop-Location }
    }
    if (Test-Path $ElectronExe) {
        Remove-Item Env:ELECTRON_RUN_AS_NODE -ErrorAction SilentlyContinue
        Start-Process -FilePath $ElectronExe -ArgumentList $Desktop, '--port', $Port -WorkingDirectory $Desktop
        exit 0
    }
    Write-Warning '未找到 Electron，将回退到浏览器打开。'
}

# 5. 浏览器回退模式（传入 -Browser 时使用）
$restart = $false
try {
    $h = Invoke-RestMethod -TimeoutSec 3 "$Url/api/health"
    if (-not $h.api_version -or $h.api_version -lt 2 -or $h.stale) { $restart = $true }
} catch { }
if ($restart) {
    Write-Host '后端运行的是旧代码，正在重启…'
    Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
    for ($i = 0; $i -lt 20 -and (Test-Url "$Url/api/health"); $i++) { Start-Sleep -Milliseconds 250 }
}
if (-not (Test-Url "$Url/api/health")) {
    New-Item -ItemType Directory -Force (Split-Path $PidFile) | Out-Null
    $proc = Start-Process -FilePath $Python -ArgumentList '-m', 'studio.api.server', '--port', $Port `
        -WorkingDirectory $Backend -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $Root 'data\server.out.log') `
        -RedirectStandardError (Join-Path $Root 'data\server.log')
    $proc.Id | Out-File -Encoding ascii $PidFile
    for ($i = 0; $i -lt 40 -and -not (Test-Url "$Url/api/health"); $i++) { Start-Sleep -Milliseconds 250 }
    if (-not (Test-Url "$Url/api/health")) { throw "后端没有启动成功，查看 data\server.log" }
}
Start-Process $Url
