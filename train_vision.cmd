@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  echo Python 3.10 or newer with the Windows launcher is required.
  pause
  exit /b 1
)
py -3 -c "import torch, numpy, PIL" >nul 2>nul
if errorlevel 1 (
  echo Installing CPU PyTorch and local image libraries.
  py -3 -m pip install torch --index-url https://download.pytorch.org/whl/cpu
  if errorlevel 1 (echo PyTorch install failed.& pause& exit /b 1)
  py -3 -m pip install numpy pillow
  if errorlevel 1 (echo Image library install failed.& pause& exit /b 1)
)
echo Preparing the 5,000-image CC BY 4.0 subset. Only selected image files are downloaded; the full 11 GB ZIP is not.
py -3 prepare_vizwiz_subset.py --count 5000 --workers 4
if errorlevel 1 (echo Dataset preparation failed.& pause& exit /b 1)
echo Training three independent, randomly initialized vision captioners. Windows priority is below normal.
start "Stellar local vision training" /belownormal /wait py -3 -u train_vision.py
if errorlevel 1 (echo Vision training failed.& pause& exit /b 1)
echo Finished. Separate best checkpoints are in vision_models\celeron, vision_models\basite, and vision_models\cerix.
pause
