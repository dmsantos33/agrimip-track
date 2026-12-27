@echo off
chcp 65001 >nul
cd /d "%~dp0"
REM Abre a janela do AGRIMIP Track. A janela de texto fica aberta de proposito:
REM se o programa nao abrir, a mensagem de erro aparece nela.
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 interface\agrimip_track.py
) else (
  python interface\agrimip_track.py
)
if errorlevel 1 pause
