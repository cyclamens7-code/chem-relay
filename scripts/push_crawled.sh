#!/bin/bash
# 수집 자료(app/data/crawled.json)를 GitHub 에 올린다 → Render 가 자동으로 다시 배포한다.
#   · crawled.json 과 함께 갱신되는 echa_dossier.json 만 커밋한다(작업 중인 다른 파일은 건드리지 않음)
#   · 바뀐 게 없으면 아무것도 하지 않는다
#   · macos_daily_crawl.sh 가 크롤 끝에 부른다. 직접 돌려도 된다:  bash scripts/push_crawled.sh
cd "$(dirname "$0")/.."
export PATH="$HOME/.local/bin:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:$PATH"

F="app/data/crawled.json"
say() { echo "$(date '+%F %T')  [push] $*"; }

# 깨진 JSON 은 올리지 않는다
N=$(python3 -c "import json,sys;print(len(json.load(open(sys.argv[1]))))" "$F" 2>/dev/null) || {
  say "crawled.json 을 읽을 수 없음 — 올리지 않음"; exit 1; }

# ECHA 등록자료 대조표도 크롤과 함께 늘어난다(없으면 건너뜀)
D="app/data/echa_dossier.json"
FILES=("$F")
[ -f "$D" ] && python3 -c "import json,sys;json.load(open(sys.argv[1]))" "$D" 2>/dev/null && FILES+=("$D")

if ! git diff --quiet -- "${FILES[@]}" || ! git diff --cached --quiet -- "${FILES[@]}"; then
  git commit -q -m "수집 자료 자동 갱신 ($(date '+%Y-%m-%d'), ${N}건)" -- "${FILES[@]}" || { say "커밋 실패"; exit 1; }
fi

# 올릴 커밋이 없으면 끝(지난번 push 가 실패해 남은 커밋도 여기서 같이 올라간다)
git fetch -q origin main 2>/dev/null
if [ "$(git rev-list --count origin/main..HEAD 2>/dev/null || echo 1)" = "0" ]; then
  say "바뀐 자료 없음 — 건너뜀"; exit 0
fi

if ! git push -q origin main 2>&1; then
  say "push 거절 — 원격 변경을 받아서 다시 시도"
  git pull -q --rebase --autostash origin main && git push -q origin main 2>&1 \
    || { say "push 실패 — 다음 회차에 다시 시도"; exit 1; }
fi
say "올림: ${N}건 ($(git rev-parse --short HEAD))"
