@echo off
rem Faz o sistema de Auditoria ligar sozinho sempre que este usuário entrar no Windows.
rem Cria um atalho minimizado do iniciar-auditoria.bat na pasta Inicializar (não precisa de administrador).
rem Para desfazer: apague o atalho "Auditoria" em shell:startup.
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Startup')+'\Auditoria.lnk');$s.TargetPath='%~dp0iniciar-auditoria.bat';$s.WorkingDirectory='%~dp0';$s.WindowStyle=7;$s.Save()"
echo Pronto: o sistema vai iniciar junto com o Windows (janela minimizada "Auditoria - servidor").
pause
