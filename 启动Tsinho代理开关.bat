@echo off
rem ============================================
rem  Proxy Switch - launcher (no console window)
rem  Uses the system Python at C:\Python314
rem ============================================
set "PYW=C:\Python314\pythonw.exe"
if not exist "%PYW%" set "PYW=pythonw.exe"
start "" "%PYW%" "%~dp0proxy_switch.py"
