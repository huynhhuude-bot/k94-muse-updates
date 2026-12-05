@echo off
chcp 65001 >nul
title HHD Muse AI Studio Pro - Cong ty Truyen thong K94
cd /d "%~dp0"

set "PATH=%~dp0ffmpeg\bin;%~dp0runtime;%~dp0pro_engine\chrome;%PATH%"
set "PYTHONPATH=%~dp0"
set "PYTHONUTF8=1"

if exist "%~dp0runtime\pythonw.exe" (
    start "" "%~dp0runtime\pythonw.exe" -X utf8 "%~dp0hhd_main.py"
) else (
    start "" pythonw.exe -X utf8 "%~dp0hhd_main.py"
)
exit
