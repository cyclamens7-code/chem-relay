"""수집 대상 공용 목록 — 누가 어디서(Render·맥미니) '＋ 수집 대상에 추가'를 눌러도 한곳에 모인다.

Render 무료 플랜은 디스크가 재배포·잠듦 때마다 지워져서 서버 파일에 쌓을 수 없다.
그래서 덴마크 CLP 중계용 Cloudflare Worker 의 /watchlist (D1 데이터베이스)에 저장한다.
같은 주소·토큰(DENMARK_RELAY_URL / DENMARK_RELAY_TOKEN)을 쓰므로 환경변수를 더 넣을 필요가 없다.
매일 크롤(scripts/macos_daily_crawl.sh)이 이 목록을 읽어 수집 대상에 더한다.

중계 설정이 없으면(로컬 개발) app/data/watchlist_shared.json 파일을 쓴다.
"""
import json, os, re, pathlib, asyncio
import httpx
from . import crawl_store

RELAY_URL   = os.getenv("DENMARK_RELAY_URL", "").strip().rstrip("/")
RELAY_TOKEN = os.getenv("DENMARK_RELAY_TOKEN", "").strip()
LOCAL_FILE  = pathlib.Path(__file__).parent / "data" / "watchlist_shared.json"
CAS_RE      = re.compile(r"^\d{2,7}-\d{2}-\d$")
ORIGIN      = "Render" if os.getenv("RENDER") else "맥미니"
_lock       = asyncio.Lock()


class WatchlistError(Exception):
    pass


def valid_cas(cas: str) -> bool:
    """형식 + 검사숫자까지 맞아야 한다(오타로 엉뚱한 물질이 쌓이지 않게)."""
    if not CAS_RE.match(cas):
        return False
    digits = cas.replace("-", "")
    body, check = digits[:-1], int(digits[-1])
    return sum(int(d) * (i + 1) for i, d in enumerate(reversed(body))) % 10 == check


def remote() -> bool:
    return bool(RELAY_URL and RELAY_TOKEN)


async def _req(method: str, **kw) -> dict:
    try:
        async with httpx.AsyncClient(timeout=15, headers={"X-Relay-Token": RELAY_TOKEN}) as c:
            r = await c.request(method, RELAY_URL + "/watchlist", **kw)
    except httpx.HTTPError as e:
        raise WatchlistError(f"공용 목록 서버 연결 실패: {type(e).__name__}")
    try:
        d = r.json()
    except ValueError:
        raise WatchlistError(f"공용 목록 서버 응답 오류(HTTP {r.status_code})")
    if r.status_code >= 400:
        raise WatchlistError(d.get("error") or f"HTTP {r.status_code}")
    return d


def _local_read() -> list:
    try:
        return json.loads(LOCAL_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return []


def _local_write(items: list):
    tmp = LOCAL_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(LOCAL_FILE)


def _with_status(items: list) -> list:
    """수집됐는지(crawled.json 에 있는지) 같이 알려 준다."""
    store = crawl_store.load()
    out = []
    for it in items:
        rec = store.get(it.get("cas")) or {}
        out.append({**it, "collected_at": rec.get("collected_at", "")})
    return out


async def list_items() -> dict:
    items = (await _req("GET")).get("items", []) if remote() else _local_read()
    return {"items": _with_status(items), "shared": True, "storage": "cloudflare" if remote() else "local"}


async def add(cas: str, name: str = "") -> dict:
    cas = cas.strip()
    if not valid_cas(cas):
        raise WatchlistError("CAS No. 형식이 맞지 않습니다")
    name = (name or "").strip()[:200]
    if remote():
        d = await _req("POST", json={"cas": cas, "name": name, "from": ORIGIN})
        return {"ok": True, "added": d.get("added", False)}
    async with _lock:
        items = _local_read()
        if any(x["cas"] == cas for x in items):
            return {"ok": True, "added": False}
        items.append({"cas": cas, "name": name, "added_at": crawl_store.now_kst(), "added_from": ORIGIN})
        _local_write(items)
    return {"ok": True, "added": True}


async def remove(cas: str) -> dict:
    cas = cas.strip()
    if not CAS_RE.match(cas):
        raise WatchlistError("CAS No. 형식이 맞지 않습니다")
    if remote():
        await _req("DELETE", params={"cas": cas})
        return {"ok": True}
    async with _lock:
        _local_write([x for x in _local_read() if x["cas"] != cas])
    return {"ok": True}
