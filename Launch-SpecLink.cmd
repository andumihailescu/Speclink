@echo off
setlocal
pushd "%~dp0"
if errorlevel 1 exit /b 1
set "speclink_python=.venv\Scripts\python.exe"
if not exist "%speclink_python%" set "speclink_python=..\Simlink\.venv\Scripts\python.exe"
if not exist "%speclink_python%" (
    echo No local Python environment found. Follow setup in SpecLink README.md.
    pause
    popd
    exit /b 1
)
"%speclink_python%" "main.py"
set "speclink_exit_code=%errorlevel%"
if not "%speclink_exit_code%"=="0" (
    echo SpecLink stopped with error code %speclink_exit_code%.
    pause
)
popd
exit /b %speclink_exit_code%
