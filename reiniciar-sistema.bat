@echo off
rem Reinicia o sistema: encerra o servidor que estiver usando a porta e liga de novo com a versao atual do codigo.
rem Use sempre que o sistema for atualizado (novas funcoes so aparecem depois de reiniciar).
title Reiniciar Auditoria
cd /d "%~dp0"
set PORTA=3000
for /f "tokens=2 delims==" %%a in ('findstr /b "PORT=" .env 2^>nul') do set PORTA=%%a
echo Encerrando o servidor na porta %PORTA%...
for /f "tokens=5" %%p in ('netstat -ano ^| findstr /r /c:":%PORTA% .*LISTENING"') do taskkill /PID %%p /F >nul 2>&1
timeout /t 2 /nobreak >nul
echo Ligando o sistema...
start "Auditoria - servidor" /min cmd /c iniciar-auditoria.bat
echo.
echo Pronto. Abra http://localhost:%PORTA% e recarregue a pagina com Ctrl+F5.
timeout /t 6 >nul
