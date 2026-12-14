#!/bin/bash
# 서버 실행.  사용:  bash scripts/macos_run.sh
# 멈출 때는 Ctrl+C.  항상 켜두려면 아래 '부팅 시 자동 실행' 참고.
set -e
cd "$(dirname "$0")/.."

[ -d .venv ] || { echo "먼저 'bash scripts/macos_setup.sh' 를 실행하세요."; exit 1; }
source .venv/bin/activate

# .env 를 환경변수로 읽어들인다(주석·빈 줄 무시)
if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  . ./.env
  set +a
fi

PORT="${PORT:-8000}"
if [ -z "$AUTH_USER" ] || [ -z "$AUTH_PASS" ]; then
  echo "경고: AUTH_USER/AUTH_PASS 가 비어 있어 '잠금 없이' 열립니다."
  echo "      집 밖에서 접속하실 거면 .env 에 값을 채우세요."
  echo
fi

echo "서버 시작 — http://localhost:$PORT"
echo "  (Tailscale 연결 후에는 다른 기기에서 http://<맥미니이름>:$PORT 로 접속)"
echo
# 0.0.0.0 으로 열어야 폰·아이패드에서 접속된다.
exec python -m uvicorn app.main:app --host 0.0.0.0 --port "$PORT"
