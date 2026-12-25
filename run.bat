@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Запуск ArchiOrg_bot (курс «Архитектура организации»)...
python bot.py
pause
