$ErrorActionPreference = "Stop"

if (-not (Test-Path "requirements-build.txt")) {
    throw "请在 handwrite-notes 仓库根目录运行此脚本。"
}

python -m pip install --upgrade pip
python -m pip install -r requirements-build.txt
python -m PyInstaller --clean --noconfirm packaging/HandwriteNotes.spec

Write-Host ""
Write-Host "构建完成：dist/HandwriteNotes.exe"
Write-Host "公开分发前必须确认 fonts/ 中所有字体允许软件嵌入和再分发。"
