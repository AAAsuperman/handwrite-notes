@echo off
setlocal
pushd "%~dp0"
if "%~1"=="" (
    python -m PyInstaller --noconfirm --clean HandwriteNotes.spec
) else (
    "%~1" -m PyInstaller --noconfirm --clean HandwriteNotes.spec
)
set "build_exit=%errorlevel%"
if "%build_exit%"=="0" echo Built dist\HandwriteNotes-v2.1.4-win-x64.exe
popd
exit /b %build_exit%
