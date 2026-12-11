#!/usr/bin/env bash
# Mac/Linux version of start-bot.bat: installs packages into bot/.venv, then runs the bot and restarts it if it stops.
main() {
  cd "$(dirname "$0")/bot" || exit 1
  python3 --version
  export MGT_SUPERVISED=1
  while true; do
    if command -v git >/dev/null && git -C .. rev-parse -q --verify HEAD >/dev/null 2>&1; then
      echo "Getting the latest bot from GitHub..."
      GIT_TERMINAL_PROMPT=0 git -C .. fetch -q origin main && git -C .. checkout -q -f -B main origin/main \
        || echo "Could not update; starting with the files it has."
    fi
    [ -x .venv/bin/python ] || python3 -m venv .venv || exit 1
    if ! cmp -s requirements.txt .venv/installed-requirements.txt; then
      .venv/bin/pip install -r requirements.txt || { echo "The bot's packages did not install."; exit 1; }
      cp requirements.txt .venv/installed-requirements.txt
    fi
    if ! cmp -s requirements-screens.txt .venv/installed-screens.txt; then
      .venv/bin/pip install -r requirements-screens.txt && cp requirements-screens.txt .venv/installed-screens.txt \
        || echo "Screenshot reader did not install; the bot runs without it."
    fi
    [ -f .env ] || { cp .env.example .env; echo "Fill in bot/.env, then run again."; exit 1; }
    .venv/bin/python bot.py
    echo "Restarting in 5s..."
    sleep 5
  done
}
main "$@"
exit
