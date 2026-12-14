#!/bin/bash
# 매일 자동 크롤 — cron 이 이 파일을 부른다.
#   · 수집 대상(app/data/watchlist.txt, 대상물질 엑셀)에서 CAS 를 모두 모아
#   · 새로 추가된 물질 + 30일 지난 자료를 다시 수집한다
#   · 결과는 app/data/crawled.json, 기록은 logs/crawl-날짜.log
#   · 초록누리 색인은 app/data/ecolife_index.json, 기록은 logs/ecolife-날짜.log
#
# 직접 돌려보려면:  bash scripts/macos_daily_crawl.sh
set -e
cd "$(dirname "$0")/.."

source .venv/bin/activate
if [ -f .env ]; then set -a; . ./.env; set +a; fi

mkdir -p logs
LOG="logs/crawl-$(date +%Y%m%d).log"
TMP="$(mktemp -t chemlist)"
trap 'rm -f "$TMP"' EXIT

# 초록누리 색인(함유 제품·위반제품) — 이어받기 방식, 하루 호출 수 제한
if [ -n "$ECOLIFE_API_KEY" ]; then
  {
    echo "$(date '+%F %T')  초록누리 색인 시작"
    python scripts/ecolife_index.py || echo "초록누리 색인 실패"
  } >> "logs/ecolife-$(date +%Y%m%d).log" 2>&1
  find logs -name 'ecolife-*.log' -mtime +30 -delete 2>/dev/null || true
fi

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

if [ "$FOUND" -eq 0 ]; then
  echo "$(date '+%F %T')  대상 목록 없음 (app/data/watchlist.txt 또는 대상물질.xlsx)" >> "$LOG"
  exit 0
fi

{
  echo "──────────────────────────────────────────"
  echo "$(date '+%F %T')  크롤 시작"
  python scripts/crawl_chem.py --file "$TMP" --stale 30 --retry-failed
  echo "$(date '+%F %T')  크롤 끝"
} >> "$LOG" 2>&1

# 로그는 30일치만 남긴다
find logs -name 'crawl-*.log' -mtime +30 -delete 2>/dev/null || true
