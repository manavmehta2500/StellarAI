@echo off
setlocal
cd /d "%~dp0"
echo Building Stellar 5.5 for Windows. This machine cannot produce a signed release; the
echo output is an unsigned local build. Keep each output folder together.
if not exist model.pt (
  echo No trained model.pt. Run train_model.cmd first.
  pause
  exit /b 1
)
for %%P in (celeron basite cerix) do if not exist "vision_models\%%P\best.pt" (
  echo Missing vision model %%P. Run train_vision.cmd first.
  pause
  exit /b 1
)
py -3 -m pip install --upgrade pip
py -3 -m pip install -r requirements.txt
if errorlevel 1 (echo Dependency install failed.& pause& exit /b 1)

rem Stellar: browser UI + local bridge.
py -3 -m PyInstaller --noconfirm --clean --onedir --windowed --name Stellar --collect-all torch --collect-all mcp --add-data "data;data" --add-data "ui;ui" --add-data "vision_models\celeron\best.pt;vision_models\celeron" --add-data "vision_models\basite\best.pt;vision_models\basite" --add-data "vision_models\cerix\best.pt;vision_models\cerix" --add-data "model.pt;." --add-data "settings.json;." desktop_app.py
if errorlevel 1 (echo Desktop build failed.& pause& exit /b 1)

rem Stellar MCP server for MCP clients such as Claude Desktop or an IDE agent.
py -3 -m PyInstaller --noconfirm --clean --onedir --console --name StellarMCP --collect-all torch --collect-all mcp --add-data "data;data" --add-data "vision_models\celeron\best.pt;vision_models\celeron" --add-data "vision_models\basite\best.pt;vision_models\basite" --add-data "vision_models\cerix\best.pt;vision_models\cerix" --add-data "model.pt;." --add-data "settings.json;." mcp_server.py
if errorlevel 1 (echo MCP build failed.& pause& exit /b 1)

for %%D in (Stellar StellarMCP) do (
  copy /y model.pt "dist\%%D\model.pt" >nul
  copy /y settings.json "dist\%%D\settings.json" >nul
  copy /y RobloxStudioPlugin.lua "dist\%%D\RobloxStudioPlugin.lua" >nul
  copy /y README.md "dist\%%D\README.md" >nul
  copy /y MODEL_CARD.md "dist\%%D\MODEL_CARD.md" >nul
  copy /y DATA_LICENSES.md "dist\%%D\DATA_LICENSES.md" >nul
  copy /y VISION_TRAINING_REPORT.md "dist\%%D\VISION_TRAINING_REPORT.md" >nul
)
echo.
echo Built dist\Stellar\Stellar.exe        (local assistant UI)
echo Built dist\StellarMCP\StellarMCP.exe (MCP server over stdio)
echo Keep each folder together. No external model weights or cloud API are used.
pause
