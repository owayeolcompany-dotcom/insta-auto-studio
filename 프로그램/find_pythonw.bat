@echo off
set "IAS_ROOT=%~1"
set "PYTHONW_EXE="

call :try_py "%IAS_ROOT%\.venv\Scripts\python.exe"
if not "%PYTHONW_EXE%"=="" exit /b 0

call :try_py "%IAS_ROOT%\..\유튜브업로더\.venv\Scripts\python.exe"
if not "%PYTHONW_EXE%"=="" exit /b 0

for /f "delims=" %%I in ('where python.exe 2^>nul') do (
    call :try_py "%%I"
    if not "%PYTHONW_EXE%"=="" exit /b 0
)

for /d %%D in ("%LocalAppData%\Programs\Python\Python3*") do (
    call :try_py "%%D\python.exe"
    if not "%PYTHONW_EXE%"=="" exit /b 0
)

exit /b 1

:try_py
set "CAND=%~1"
if not exist "%CAND%" exit /b 0
"%CAND%" -c "import PySide6, PIL" >nul 2>&1
if errorlevel 1 exit /b 0
for %%F in ("%CAND%") do set "CAND_DIR=%%~dpF"
if exist "%CAND_DIR%pythonw.exe" (
    set "PYTHONW_EXE=%CAND_DIR%pythonw.exe"
) else (
    set "PYTHONW_EXE=%CAND%"
)
exit /b 0
