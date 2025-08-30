@echo off
setlocal
cd /d "%~dp0"

set "SCRIPT=screen_recorder.py"

rem --- intenta sin consola primero ---
where pyw >nul 2>&1 && ( pyw -3 "%SCRIPT%" & exit /b )
where pythonw >nul 2>&1 && ( pythonw "%SCRIPT%" & exit /b )

rem --- si no hay lanzadores GUI, usa consola normal ---
where py >nul 2>&1 && ( py -3 "%SCRIPT%" & exit /b )
where python >nul 2>&1 && ( python "%SCRIPT%" & exit /b )

echo No se encontro Python en el sistema (pyw/pythonw/py/python).
echo Instalalo o agregalo al PATH y volve a intentar.
pause
