@echo off
title ATEM Tally
where py >nul 2>nul
if errorlevel 1 (
    echo Python was not found.
    echo Install Python 3.10 or newer from https://www.python.org/downloads/
    echo During installation, enable the Python launcher option.
    pause
    exit /b 1
)

py -3 "%~dp0launch.py"
if errorlevel 1 pause
