# ============================================================
#  🎰 赌场游戏模拟器 - 生产模式启动脚本 (PowerShell)
# ------------------------------------------------------------
#  用法：进入本目录，在 PowerShell 中执行
#      .\start-prod.ps1                 # 仅本机可访问
#      .\start-prod.ps1 -Lan            # 局域网内其他设备也能访问
#      .\start-prod.ps1 -Port 8080
#
#  与 start.ps1 的区别：这里用 waitress（正式 WSGI 服务器），
#  关闭 debug，适合放着长时间跑或给同一网络里的人访问。
# ============================================================
param(
    [switch]$Lan,                 # 开放到局域网（监听 0.0.0.0）
    [int]$Port = 5000,
    [int]$Threads = 4
)

# ---- 切换到脚本所在目录（无论从哪里运行） ----
$scriptDir = Split-Path -Parent $PSCommandPath
if ($scriptDir) { Set-Location $scriptDir }

# ---- 优先使用本项目虚拟环境解释器 ----
$python = "python"
$venvPy = Join-Path $scriptDir ".venv\Scripts\python.exe"
if (Test-Path $venvPy) {
    $python = $venvPy
    Write-Host "[开始] 使用虚拟环境解释器：" $python
} else {
    Write-Host "[开始] 未发现 .venv，改用系统 Python。"
}

# ---- 检查依赖，缺失时自动安装 ----
Write-Host "[开始] 检查依赖......"
& $python -c "import flask, waitress" 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host "[开始] 依赖不全，正在安装 requirements.txt......"
    & $python -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[失败] 依赖安装出错，请手动执行: $python -m pip install -r requirements.txt"
        Pause
        exit 1
    }
}

# ---- 组装参数 ----
$bindHost = if ($Lan) { "0.0.0.0" } else { "127.0.0.1" }
$serveArgs = @("serve.py", "--host", $bindHost, "--port", "$Port", "--threads", "$Threads")

if ($Lan) {
    Write-Host ""
    Write-Host "[提示] 已开启局域网访问。注意两点："
    Write-Host "       1) 本项目是单人模拟器，所有访问者共用同一份积分与牌局；"
    Write-Host "       2) Windows 防火墙可能会弹窗询问，需要放行才能被别人访问。"
    Write-Host ""
}

# ---- 前台启动（Ctrl+C 停止，日志直接可见） ----
& $python @serveArgs
