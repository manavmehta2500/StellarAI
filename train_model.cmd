@echo off
cd /d "%~dp0"
echo Training the Stellar text model from random weights on this machine.
py -3 build_vocab.py
py -3 train.py --steps 14400 --batch-size 4 --context 512 --qa-repeats 60
if errorlevel 1 pause
