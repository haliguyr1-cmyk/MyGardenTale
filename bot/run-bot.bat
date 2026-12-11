@echo off
rem Called by ..\start-bot.bat each time the bot starts: checks Python, installs any new
rem packages, then runs the bot once. Exit code 3 means a setup problem (don't restart).
cd /d "%~dp0"


set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
  echo Python was not found. Install it from python.org and tick "Add python.exe to PATH".
  pause
  exit /b 3
)
for /f "delims=" %%V in ('%PY% --version 2^>^&1') do echo Using %%V

if not exist .venv\Scripts\python.exe (
  echo First run: making the bot's own package folder...
  %PY% -m venv .venv
  if errorlevel 1 (
    echo Could not make bot\.venv. Send this window's text to Claude.
    pause
    exit /b 3
  )
)
rem Install packages on the first run, and again whenever requirements.txt changes (after an update).
set "NEEDINSTALL="
if not exist .venv\installed-requirements.txt set "NEEDINSTALL=1"
if not defined NEEDINSTALL (
  fc /b requirements.txt .venv\installed-requirements.txt >nul 2>nul || set "NEEDINSTALL=1"
)
if defined NEEDINSTALL (
  echo Installing the bot's packages...
  .venv\Scripts\python -m pip install --upgrade pip >nul
  .venv\Scripts\python -m pip install -r requirements.txt
  if errorlevel 1 (
    echo.
    echo The bot's packages did not install. Send this window's text to Claude.
    pause
    exit /b 3
  )
  copy /y requirements.txt .venv\installed-requirements.txt >nul
)
set "NEEDSCREENS="
if not exist .venv\installed-screens.txt set "NEEDSCREENS=1"
if not defined NEEDSCREENS (
  fc /b requirements-screens.txt .venv\installed-screens.txt >nul 2>nul || set "NEEDSCREENS=1"
)
rem Also retry whenever the reader can't load (an earlier install failed or was skipped).
if not defined NEEDSCREENS (
  .venv\Scripts\python -c "import rapidocr_onnxruntime" >nul 2>nul || set "NEEDSCREENS=1"
)
if defined NEEDSCREENS (
  echo Installing the screenshot reader ^(optional, can take a few minutes^)...
  .venv\Scripts\python -m pip install -r requirements-screens.txt
  if errorlevel 1 (
    echo.
    echo The screenshot reader did not install, so the bot will run without it.
    echo Send this window's text to Claude if you want it.
    echo.
  ) else (
    copy /y requirements-screens.txt .venv\installed-screens.txt >nul
  )
)

if not exist .env (
  copy .env.example .env >nul
  echo Fill in bot\.env, save it, then run this again.
  notepad .env
  pause
  exit /b 3
)

.venv\Scripts\python bot.py
