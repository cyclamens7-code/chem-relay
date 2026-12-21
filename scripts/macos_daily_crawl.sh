#!/bin/bash
# 매일 자동 크롤 — cron 이 이 파일을 부른다.
#   · 수집 대상(app/data/watchlist.txt, 대상물질 엑셀, 화면의 공용 목록)에서 CAS 를 모두 모아
#   · 새로 추가된 물질 + 30일 지난 자료를 다시 수집한다
#   · 결과는 app/data/crawled.json, 기록은 logs/crawl-날짜.log
#   · 끝나면 crawled.json 을 GitHub 에 올린다(scripts/push_crawled.sh)
#
# 직접 돌려보려면:  bash scripts/macos_daily_crawl.sh
set -e
cd "$(dirname "$0")/.."

source .venv/bin/activate
if [ -f .env ]; then set -a; . ./.env; set +a; fi

mkdir -p logs
LOG="logs/crawl-$(date +%Y%m%d).log"

# 동시에 두 번 돌지 않게 잠금(긴 수집이 다음 날 cron 과 겹치면 crawled.json 을 서로 덮어쓴다)
LOCK="logs/.crawl.lock"
if ! mkdir "$LOCK" 2>/dev/null; then
  if [ -f "$LOCK/pid" ] && kill -0 "$(cat "$LOCK/pid")" 2>/dev/null; then
    echo "$(date '+%F %T')  이전 크롤이 아직 실행 중(pid $(cat "$LOCK/pid")) — 이번 회차 건너뜀" >> "$LOG"
    exit 0
  fi
  rm -rf "$LOCK"; mkdir "$LOCK"          # 남은 잠금(비정상 종료) 정리
fi
echo $$ > "$LOCK/pid"
TMP="$(mktemp -t chemlist)"
trap 'rm -f "$TMP"; rm -rf "$LOCK"' EXIT

# 대상 목록을 한 파일로 합친다. 엑셀은 CAS 만 뽑아서 붙인다.
FOUND=0
for f in app/data/watchlist.txt 대상물질.xlsx; do
  [ -f "$f" ] || continue
  FOUND=1
  case "$f" in
    *.xlsx|*.xlsm)
      python - "$f" >> "$TMP" <<'PY'
import sys, re, openpyxl
wb = openpyxl.load_workbook(sys.argv[1], data_only=True, read_only=True)
pat, seen = re.compile(r"\b\d{2,7}-\d{2}-\d\b"), set()
for ws in wb.worksheets:
    for row in ws.iter_rows(values_only=True):
        for v in row:
            for c in pat.findall(str(v or "")):
                if c not in seen:
                    seen.add(c); print(c)
wb.close()
PY
      ;;
    *) cat "$f" >> "$TMP" ;;
  esac
done

# 화면에서 여러 사람이 담은 공용 목록(Cloudflare D1)도 더한다
python scripts/fetch_watchlist.py >> "$TMP" 2>> "$LOG" && FOUND=1

if [ "$FOUND" -eq 0 ]; then
  echo "$(date '+%F %T')  대상 목록 없음 (app/data/watchlist.txt 또는 대상물질.xlsx)" >> "$LOG"
  exit 0
fi

{
  echo "──────────────────────────────────────────"
  echo "$(date '+%F %T')  크롤 시작"
  BEFORE=$(python -c "import json;print(len(json.load(open('app/data/crawled.json'))))" 2>/dev/null || echo 0)
  python scripts/crawl_chem.py --file "$TMP" --stale 30 --retry-failed \
    || echo "$(date '+%F %T')  크롤이 오류로 끝남 — 그때까지 모은 자료는 올린다"
  echo "$(date '+%F %T')  크롤 끝"
  # 새로 들어온 물질만 ECHA 등록자료에서 핵심값을 받아 둔다(이미 본 CAS 는 건너뛴다)
  python scripts/build_echa_dossier.py --resume --workers 3 || true
  # 수집 자료를 GitHub 에 올린다 → Render 가 자동 재배포 (끄려면 .env 에 AUTO_PUSH=0)
  if [ "${AUTO_PUSH:-1}" != "0" ]; then bash scripts/push_crawled.sh || true; fi
  # 휴대폰 알림(카카오톡 나에게 보내기) — 설정 전이면 건너뜀. scripts/notify.py --setup
  python scripts/notify.py --before "$BEFORE" --log "$LOG" || true
} >> "$LOG" 2>&1

# 로그는 30일치만 남긴다
find logs -name 'crawl-*.log' -mtime +30 -delete 2>/dev/null || true
