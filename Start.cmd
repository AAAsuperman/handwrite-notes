@echo off
cd /d "%~dp0"
python scripts\gui_entry.py
if errorlevel 1 pause
