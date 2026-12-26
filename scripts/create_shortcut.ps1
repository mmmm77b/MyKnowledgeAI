# 在桌面创建 MyKnowledgeAI 快捷方式（指向项目根目录的「桌面启动.bat」）
# 用法：在项目根目录执行  powershell -ExecutionPolicy Bypass -File scripts\create_shortcut.ps1

$root = Split-Path -Parent $PSScriptRoot
$bat = Join-Path $root '桌面启动.bat'

if (-not (Test-Path $bat)) {
    Write-Host "找不到 $bat" -ForegroundColor Red
    exit 1
}

$desktop = [Environment]::GetFolderPath('Desktop')
$lnkPath = Join-Path $desktop 'MyKnowledgeAI.lnk'
$python = Join-Path $root '.venv\Scripts\python.exe'

$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($lnkPath)
$shortcut.TargetPath = $bat
$shortcut.WorkingDirectory = $root
$shortcut.Description = 'MyKnowledgeAI 新前端工作台（React）'
$shortcut.WindowStyle = 1
if (Test-Path $python) {
    $shortcut.IconLocation = "$python,0"
}
$shortcut.Save()

Write-Host "已创建桌面快捷方式：$lnkPath" -ForegroundColor Green
Write-Host "双击即可启动后端和前端，并打开新前端工作台。"
