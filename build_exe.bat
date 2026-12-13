@echo off
REM Build the standalone GUI exe from this source tree (Windows).
REM Prereq: pip install pillow numpy opencv-python matplotlib fonttools pyinstaller
REM Run this file from the repository root.

pyinstaller --noconfirm --onefile --name handwrite-notes-gui --noconsole --add-data "fonts;fonts" --add-data "examples;examples" --hidden-import tkinter --hidden-import ttk --hidden-import fontTools.ttLib scripts/gui_entry.py

echo.
echo Build finished. Output: dist\handwrite-notes-gui.exe
pause
