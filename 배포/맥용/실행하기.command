#!/bin/bash
# 인스타 오토 스튜디오 — 맥 실행
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"
if [ ! -x .venv/bin/python ]; then
  echo "먼저 «설치하기.command» 를 실행해 주세요."; read -n 1 -s -r; exit 1
fi
cd 프로그램
nohup ../.venv/bin/python main.py >/dev/null 2>&1 &
sleep 1
osascript -e 'tell application "Terminal" to close (every window whose name contains "실행하기")' >/dev/null 2>&1 &
exit 0
