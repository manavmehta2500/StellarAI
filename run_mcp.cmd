@echo off
cd /d "%~dp0"
echo Starting the Stellar MCP server on stdio. An MCP client must launch this process.
py -3 mcp_server.py
if errorlevel 1 pause
