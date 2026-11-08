@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (echo Python 3.10+ is required.& pause& exit /b 1)
py -3 -c "import torch, numpy, PIL" >nul 2>nul
if errorlevel 1 (
  echo Installing CPU PyTorch and local image libraries.
  py -3 -m pip install torch --index-url https://download.pytorch.org/whl/cpu
  if errorlevel 1 (echo PyTorch install failed.& pause& exit /b 1)
  py -3 -m pip install numpy pillow
  if errorlevel 1 (echo Image library install failed.& pause& exit /b 1)
)
echo Continuing all three profiles from their own checkpoints for 90 minutes.
echo Training runs below normal priority and pauses while Roblox Player or Studio is open.
start "Stellar vision continuation" /belownormal /wait py -3 -u train_vision_v2.py --plan --resume --minutes 90
if errorlevel 1 (echo Continuation failed.& pause& exit /b 1)
echo Finished. Review VISION_TRAINING_REPORT.md and run: py -3 evaluate_vision_v2.py
pause
