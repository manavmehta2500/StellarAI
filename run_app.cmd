@echo off
setlocal
cd /d "%~dp0"
echo Starting Stellar, your local assistant. Everything stays on this machine.
where py >nul 2>nul
if errorlevel 1 (
  echo Python 3 was not found. Install Python 3.10 or newer with the Python launcher, then retry.
  pause
  exit /b 1
)
py -3 -c "import torch" >nul 2>nul
if errorlevel 1 (
  echo First launch: installing the CPU-only PyTorch runtime. This download may take a while.
  py -3 -m pip install --upgrade pip
  if errorlevel 1 goto install_failed
  py -3 -m pip install torch --index-url https://download.pytorch.org/whl/cpu
  if errorlevel 1 goto install_failed
)
py -3 -c "import PIL, numpy" >nul 2>nul
if errorlevel 1 (
  echo Installing local image-processing libraries.
  py -3 -m pip install numpy pillow
  if errorlevel 1 goto install_failed
)
REM GitHub is source of truth — check for updates on open (like Claude) without blocking
py -3 -c "import updater; print(updater.check_remote_version())" 2>nul
py -3 desktop_app.py
if errorlevel 1 pause
exit /b
:install_failed
echo Dependency setup failed. Check your internet connection and try again, or run the install command in README.md.
pause
exit /b 1
