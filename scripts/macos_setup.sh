#!/bin/bash
# 맥미니 최초 설치 — 한 번만 실행한다.
#   사용:  bash scripts/macos_setup.sh
#
# 하는 일: 파이썬 가상환경 생성 → 라이브러리 설치 → 설정파일(.env) 틀 만들기
set -e
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
echo "프로젝트 위치: $ROOT"
echo

# ── 파이썬 확인 ────────────────────────────────────────────────
if ! command -v python3 >/dev/null 2>&1; then
  echo "python3 가 없습니다. 아래 중 하나로 설치하세요."
  echo "   · 터미널에서:  xcode-select --install"
  echo "   · 또는 https://www.python.org 에서 내려받기"
  exit 1
fi
echo "파이썬: $(python3 --version)"

# ── 가상환경 ──────────────────────────────────────────────────
if [ ! -d .venv ]; then
  echo "가상환경 만드는 중…"
  python3 -m venv .venv
fi
source .venv/bin/activate
python -m pip install --quiet --upgrade pip
echo "라이브러리 설치 중… (1~2분)"
python -m pip install --quiet -r requirements.txt
echo "설치 완료"

# ── 설정파일 ──────────────────────────────────────────────────
if [ ! -f .env ]; then
  cat > .env <<'EOF'
# 맥미니 설정. 값을 채운 뒤 저장하세요. (이 파일은 git 에 올라가지 않습니다)

# 접속 잠금 — 집 밖에서도 접속할 것이므로 반드시 채우세요.
AUTH_USER=
AUTH_PASS=

# Gemini (2·5번 AI 생성, 구조식 이미지 판독, 총칭명 AI 검토)
# https://aistudio.google.com 에서 무료 발급
GEMINI_API_KEY=
GEMINI_MODEL=gemini-flash-latest

# 선택 — 없어도 동작합니다
CAS_CC_API_KEY=
KECO_API_KEY=
KECO_NCIS_URL=https://apis.data.go.kr/B552584/kecoapi/ncissbstn

# 수집 자료·캐시 저장 위치
CACHE_DIR=./cache
EOF
  echo
  echo "  .env 파일을 만들었습니다. 편집기로 열어 값을 채우세요:"
  echo "     open -e \"$ROOT/.env\""
else
  echo ".env 가 이미 있습니다 (그대로 둡니다)"
fi

echo
echo "────────────────────────────────────────────"
echo "설치가 끝났습니다. 다음 순서로 진행하세요."
echo
echo " 1) .env 에 AUTH_USER / AUTH_PASS / GEMINI_API_KEY 채우기"
echo " 2) 서버 실행:        bash scripts/macos_run.sh"
echo " 3) 브라우저 확인:     http://localhost:8000"
echo " 4) 매일 자동 크롤:    bash scripts/macos_cron.sh 설치"
echo "────────────────────────────────────────────"
