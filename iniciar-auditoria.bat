@echo off
rem Liga o sistema de Auditoria (painel + busca automática no Drive a cada 5 minutos).
rem Deixe esta janela aberta (pode minimizar). Fechar a janela desliga o sistema.
title Auditoria - servidor
cd /d "%~dp0"
:inicio
python server.py
echo.
echo O servidor parou. Reiniciando em 10 segundos (feche a janela para desligar)...
timeout /t 10 /nobreak >nul
goto inicio
