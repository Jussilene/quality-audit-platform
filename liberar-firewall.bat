@echo off
rem Libera a porta do sistema de Auditoria no Firewall do Windows (somente redes privadas/domínio).
rem Execute com o botão direito > "Executar como administrador".
net session >nul 2>&1
if errorlevel 1 (
  echo Este arquivo precisa ser executado como administrador.
  pause
  exit /b 1
)
netsh advfirewall firewall delete rule name="Auditoria (porta 3000)" >nul 2>&1
netsh advfirewall firewall add rule name="Auditoria (porta 3000)" dir=in action=allow protocol=TCP localport=3000 profile=private,domain
echo.
echo Porta 3000 liberada para a rede da empresa.
pause
