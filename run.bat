@echo off
cd /d "%~dp0.."
python -m assist_hearing
if errorlevel 1 pause
