# 在桌面创建「Codex 会话管家」快捷方式。
# 用法: powershell -ExecutionPolicy Bypass -File install.ps1

$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$gui  = Join-Path $here 'codex_manager_gui.py'

if (-not (Test-Path -LiteralPath $gui)) {
    Write-Host "找不到 codex_manager_gui.py，请在项目目录里运行本脚本。" -ForegroundColor Red
    exit 1
}

# --- 找一个自带 tkinter 的 pythonw ---
$candidates = @()
foreach ($n in @('pythonw', 'python')) {
    Get-Command $n -ErrorAction SilentlyContinue | ForEach-Object { $candidates += $_.Source }
}
$candidates += @(
    "$env:LOCALAPPDATA\Programs\Python\Python313\pythonw.exe",
    "$env:LOCALAPPDATA\Programs\Python\Python312\pythonw.exe",
    "C:\Python314\pythonw.exe", "C:\Python313\pythonw.exe", "C:\Python312\pythonw.exe"
)

$py = $null
foreach ($c in $candidates) {
    if (-not $c -or -not (Test-Path -LiteralPath $c)) { continue }
    $w = $c -replace 'python\.exe$', 'pythonw.exe'
    if (-not (Test-Path -LiteralPath $w)) { $w = $c }
    # 确认这个解释器带 tkinter
    $probe = $w -replace 'pythonw\.exe$', 'python.exe'
    if (-not (Test-Path -LiteralPath $probe)) { $probe = $w }
    & $probe -c "import tkinter" 2>$null
    if ($LASTEXITCODE -eq 0) { $py = $w; break }
}

if (-not $py) {
    Write-Host "没找到带 tkinter 的 Python。请先安装 Python 3.11+ 并勾选 tcl/tk。" -ForegroundColor Red
    Write-Host "下载地址: https://www.python.org/downloads/"
    exit 1
}
Write-Host "使用解释器: $py" -ForegroundColor Cyan

$lnk = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Codex 会话管家.lnk'
$ws  = New-Object -ComObject WScript.Shell
$s   = $ws.CreateShortcut($lnk)
$s.TargetPath       = $py
$s.Arguments        = "`"$gui`""
$s.WorkingDirectory = $here
$s.IconLocation     = 'C:\Windows\System32\imageres.dll,109'
$s.Description      = 'Codex 会话管家 — 体检 / 修复 / 清理 / 交接'
$s.Save()

if (Test-Path -LiteralPath $lnk) {
    Write-Host "`n✅ 安装完成！桌面上已出现「Codex 会话管家」，双击即可打开。" -ForegroundColor Green
} else {
    Write-Host "快捷方式创建失败，你也可以直接运行: python codex_manager_gui.py" -ForegroundColor Yellow
    exit 1
}
