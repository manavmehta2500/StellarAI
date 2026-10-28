@echo off
cd /d "%~dp0"
echo Continuing the Stellar text checkpoint. The shipped model.pt is backed up first.
if not exist model.pt (
  echo No model.pt found. Run train_model.cmd first.
  pause
  exit /b 1
)
copy /y model.pt model.before-continue.pt >nul
py -3 build_vocab.py
py -3 train.py --resume --steps 14400 --batch-size 4 --context 512 --qa-repeats 60 --lr 0.0001
if errorlevel 1 pause
