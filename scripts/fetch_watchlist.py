"""수집 대상 공용 목록(Cloudflare D1)의 CAS 를 한 줄에 하나씩 출력한다.

macos_daily_crawl.sh 가 대상 목록에 덧붙인다. 목록 서버에 닿지 못하면
아무것도 출력하지 않고 경고만 남긴다(엑셀·watchlist.txt 수집은 그대로 진행).
"""
import asyncio, sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from app import watchlist  # noqa: E402


async def main():
    try:
        d = await watchlist.list_items()
    except watchlist.WatchlistError as e:
        print(f"[watchlist] 공용 목록을 못 읽음: {e}", file=sys.stderr)
        return
    for it in d["items"]:
        print(it["cas"])
    print(f"[watchlist] 공용 목록 {len(d['items'])}건 ({d['storage']})", file=sys.stderr)


asyncio.run(main())
