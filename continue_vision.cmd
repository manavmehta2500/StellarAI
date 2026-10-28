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
echo Ensuring the 5,000-image CC BY 4.0 subset is available.
py -3 prepare_vizwiz_subset.py --count 5000 --workers 4
if errorlevel 1 (echo Dataset preparation failed.& pause& exit /b 1)
echo Resuming each profile from its own best vision checkpoint at below-normal priority; Roblox processes pause training.
start "Stellar local vision continuation" /belownormal /wait py -3 -u train_vision.py --resume --continue-epochs celeron=4,basite=8,cerix=24
if errorlevel 1 (echo Vision continuation failed.& pause& exit /b 1)
echo Finished. Review VISION_TRAINING_REPORT.md and run evaluate_vision.py.
pause
