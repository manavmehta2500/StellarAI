@echo off
setlocal
cd /d "%~dp0"
echo ============================================================
echo  Stellar vision training (architecture v2)
echo  Runs locally on CPU at below-normal priority. No downloads,
echo  no pretrained weights, no cloud. Pauses while Roblox runs.
echo ============================================================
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
echo.
echo Choose a run:
echo   [1] Balanced release schedule, all three profiles (long)
echo   [2] Cerix only, biggest budget (recommended for the best profile)
echo   [3] Continue from the saved checkpoints for 60 more minutes
echo   [4] Celeron only, quick pass
set /p CHOICE=Enter 1-4 and press Enter: 
if "%CHOICE%"=="2" goto cerix
if "%CHOICE%"=="3" goto continue60
if "%CHOICE%"=="4" goto celeron
goto balanced

:balanced
echo Training Celeron 5.5, then Basite 5.5, then Cerix 5.5. Leave this window open.
start "Stellar vision training" /belownormal /wait py -3 -u train_vision_v2.py --plan --resume
if errorlevel 1 (echo Training failed.& pause& exit /b 1)
goto done

:cerix
echo Training Cerix 5.5, the largest profile. This is the longest run; you can stop with Ctrl+C.
start "Stellar vision training - Cerix" /belownormal /wait py -3 -u train_vision_v2.py --profile cerix --resume --steps 6000
if errorlevel 1 (echo Training failed.& pause& exit /b 1)
goto done

:continue60
echo Continuing every profile from its own checkpoint for 60 minutes total.
start "Stellar vision training - continue" /belownormal /wait py -3 -u train_vision_v2.py --plan --resume --minutes 60
if errorlevel 1 (echo Training failed.& pause& exit /b 1)
goto done

:celeron
echo Training Celeron 5.5 only.
start "Stellar vision training - Celeron" /belownormal /wait py -3 -u train_vision_v2.py --profile celeron --resume
if errorlevel 1 (echo Training failed.& pause& exit /b 1)
goto done

:done
echo.
echo Finished. Checkpoints and logs are in vision_models\celeron, \basite and \cerix.
echo Run evaluate_vision_v2.py to see held-out samples before trusting any caption.
echo Training is safe to interrupt: re-running continues from last.pt.
pause
