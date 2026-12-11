@echo off
rem My Garden Tale bot: double-click to run. Restarts automatically if it stops.
rem Each start it first gets the latest bot from GitHub (the first time it sets that up and may ask
rem you to sign in to GitHub). If that fails (offline, no Git) it starts with the files it has.
rem Uses the Python you already have; the bot gets its own package folder (bot\.venv),
rem so it doesn't change anything for your other bots.
rem Everything below the label is one block, so an update to this file can't break the run.
cd /d "%~dp0"
rem Git may be installed but not on PATH yet (Explorer keeps the old PATH until sign-out).
where git >nul 2>nul || if exist "%ProgramFiles%\Git\cmd\git.exe" set "PATH=%ProgramFiles%\Git\cmd;%PATH%"
where git >nul 2>nul || if exist "%LOCALAPPDATA%\Programs\Git\cmd\git.exe" set "PATH=%LOCALAPPDATA%\Programs\Git\cmd;%PATH%"
set "PF86=%ProgramFiles(x86)%"
where git >nul 2>nul || if exist "%PF86%\Git\cmd\git.exe" set "PATH=%PF86%\Git\cmd;%PATH%"
set "FIRSTRUN=1"
rem Tells the bot it's run by this script, so it knows it is supervised.
set "MGT_SUPERVISED=1"
:loop
(
  where git >nul 2>nul
  if errorlevel 1 (
    echo Git is not installed, so the bot can't update itself. Starting with the files it has.
  ) else (
    rem Only the start you launched yourself may ask you to sign in; automatic restarts never wait.
    if not defined FIRSTRUN (
      set "GIT_TERMINAL_PROMPT=0"
      set "GCM_INTERACTIVE=never"
    )
    git rev-parse -q --verify HEAD >nul 2>nul
    if errorlevel 1 (
      echo Setting up updates from GitHub. If a window opens, choose "Sign in with your browser"
      echo and sign in with the GitHub account that owns the MyGardenTale repo.
      if not exist bot-backup robocopy bot bot-backup /E /XD .venv __pycache__ /NFL /NDL /NJH /NJS /NP >nul
      if not exist .git git init -q
      git remote remove origin >nul 2>nul
      git remote add origin https://github.com/haliguyr1-cmyk/MyGardenTale.git
      git fetch origin main
      if errorlevel 1 (
        echo Could not reach GitHub ^(sign-in needed, or offline^). Starting with the files it has.
        echo To try again, close this window and start the bot again.
      ) else (
        git checkout -q -f -B main origin/main
        git branch -q -u origin/main
        echo Updates from GitHub are set up. Your bot\.env and database were kept.
      )
    ) else (
      echo Getting the latest bot from GitHub...
      rem Files from GitHub always win, so a hand-copied file can't block updates. Files GitHub
      rem doesn't have (bot\.env, bot\.venv, bot\data) are never touched.
      git fetch origin main
      if errorlevel 1 (
        echo Could not update ^(offline, or GitHub sign-in needed: close this window and start the bot again^). Starting with the files it has.
      ) else (
        git checkout -q -f -B main origin/main
        git branch -q -u origin/main
      )
    )
  )
  set "FIRSTRUN="
  if exist "%~dp0bot\run-bot.bat" (
    call "%~dp0bot\run-bot.bat"
  ) else (
    "%~dp0bot\.venv\Scripts\python.exe" "%~dp0bot\bot.py"
  )
  if errorlevel 3 exit /b
  if errorlevel 1 (
    echo.
    echo The bot stopped with an error ^(see above^). Restarting in 15 seconds... close this window to stop it.
    timeout /t 15 >nul
  ) else (
    echo Bot stopped, restarting in 5 seconds... close this window to stop it.
    timeout /t 5 >nul
  )
  goto loop
)
