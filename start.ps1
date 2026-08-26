# ============================================================
#  🎰 赌场游戏模拟器 - Windows 一键启动脚本 (PowerShell)
# ------------------------------------------------------------
#  用法：进入本目录，在 PowerShell 中执行   .\start.ps1
#  作用：自动选解释器 -> 检查/安装依赖 -> 启动服务器 -> 打开浏览器
# ============================================================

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
$probe = & $python -c "import flask" 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Host "[开始] 缺少 Flask，正在安装 requirements.txt......"
    & $python -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[失败] 依赖安装出错，请手动执行: $python -m pip install -r requirements.txt"
        Pause
        exit 1
    }
}

# ---- 启动服务器（独立窗口运行） ----
Write-Host "[开始] 启动服务器......"
Start-Process -FilePath $python -ArgumentList "app.py" -WorkingDirectory $scriptDir
Start-Sleep -Milliseconds 1600

# ---- 打开浏览器 ----
Write-Host "[开始] 打开浏览器 http://127.0.0.1:5000"
Start-Process "http://127.0.0.1:5000"

Write-Host ""
Write-Host "====================================================="
Write-Host "  服务器已启动: http://127.0.0.1:5000"
Write-Host "  本窗口可随时关闭，不影响服务器运行。"
Write-Host "====================================================="
Write-Host ""
Pause
