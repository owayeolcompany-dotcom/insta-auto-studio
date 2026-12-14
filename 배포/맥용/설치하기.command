#!/bin/bash
# 인스타 오토 스튜디오 — 맥 첫 설치(한 번만). 파이썬 가상환경을 만들고 필요한 부품을 받는다.
cd "$(dirname "$0")"
PY=""
for c in python3.12 python3.11 python3; do
  if command -v "$c" >/dev/null 2>&1; then PY="$c"; break; fi
done
if [ -z "$PY" ]; then
  echo "파이썬이 없습니다. https://www.python.org/downloads/macos/ 에서 설치한 뒤 다시 실행해 주세요."
  read -n 1 -s -r -p "아무 키나 누르면 닫힙니다"; exit 1
fi
echo "[1/3] 가상환경 만드는 중 ($PY)"
"$PY" -m venv .venv || { echo "가상환경 만들기 실패"; read -n 1 -s -r; exit 1; }
echo "[2/3] 필요한 부품 설치 중 (몇 분 걸릴 수 있어요)"
.venv/bin/python -m pip install --upgrade pip >/dev/null
.venv/bin/python -m pip install -r 프로그램/requirements_mac.txt || { echo "부품 설치 실패 — 위 오류를 캡처해 보내 주세요"; read -n 1 -s -r; exit 1; }
chmod +x 실행하기.command
echo "[3/3] 설치 끝. 이제 «실행하기.command» 를 두 번 누르면 켜집니다."
echo "(선택) 영상·휴대폰 기능: 터미널에서  brew install ffmpeg android-platform-tools"
read -n 1 -s -r -p "아무 키나 누르면 닫힙니다"
