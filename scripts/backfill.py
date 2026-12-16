"""이미 수집한 물질에 특정 소스만 덧붙인다 — 전체 재수집(15초/건) 없이.

    .venv/bin/python scripts/backfill.py tests        # PubChem 시험값(물성·독성·생태독성)
    .venv/bin/python scripts/backfill.py kosha        # 안전보건공단 MSDS 분류·국내 시험값
    .venv/bin/python scripts/backfill.py nite         # 일본 NITE 통합 GHS 분류(내장 목록 대조, 빠름)
    .venv/bin/python scripts/backfill.py kosha nite --all

--all 이 없으면 아직 받지 않은 물질만 한다. 매일 크롤과 겹치지 않게 같은 잠금(logs/.crawl.lock)을 쓴다.
새로 수집되는 물질은 scripts/crawl_chem.py 가 처음부터 함께 수집하므로 이 스크립트는 기존 자료 보충용이다.
"""
import argparse, asyncio, json, os, pathlib, sys, time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import main as m, crawl_store as store  # noqa: E402

LOCK = ROOT / "logs" / ".crawl.lock"
PHYS_TEST_ITEMS = set(store.TEST_LABELS.values())


def _save(data):
    data["_meta"] = {"version": 1, "updated_at": store.now_kst()}
    tmp = store.STORE_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(store.STORE_PATH)


def _cid(rec):
    return next((r["content"] for r in rec.get("rows", []) if r.get("item") == "PubChem CID"), "")


# 소스별: (저장 표시, 이 소스가 만든 기존 행을 지우는 조건, 새 행 만들기)
def _tests_rows(rec, got):
    return store.test_rows(got, store.now_kst())


def _kosha_rows(rec, got):
    rows = store.flatten(rec["_cas"], {"kosha": got}, store.now_kst())
    return [r for r in rows if r["tab"] == "KOSHA"]


def _nite_rows(rec, got):
    rows = store.flatten(rec["_cas"], {"nite_ghs": got}, store.now_kst())
    return [r for r in rows if r["tab"] == "일본 NITE" and r["item"] == "통합 GHS 분류"]


SOURCES = {
    "tests": {
        "mark": "_tests_at", "needs_cid": True,
        "fetch": lambda cas, rec: m.fetch_test_values(_cid(rec)),
        "drop": lambda r: r["tab"] == "독성시험값" or (r["tab"] == "물리화학" and r["item"] in PHYS_TEST_ITEMS),
        "rows": _tests_rows, "pace": 0,
    },
    "kosha": {
        "mark": "_kosha_at", "needs_cid": False,
        "fetch": lambda cas, rec: m.fetch_kosha(cas),
        "drop": lambda r: r["tab"] == "KOSHA",
        "rows": _kosha_rows, "pace": 0.5,          # 공공 사이트라 간격을 둔다
    },
    "nite": {
        "mark": "_nite_at", "needs_cid": False,
        "fetch": lambda cas, rec: _as_coro(m.nite_ghs_lookup(cas)),
        "drop": lambda r: r["tab"] == "일본 NITE" and r["item"] == "통합 GHS 분류",
        "rows": _nite_rows, "pace": 0,             # 내장 목록 대조라 즉시
    },
}


async def _as_coro(v):
    return v


async def run_one(name, data, redo, limit):
    cfg = SOURCES[name]
    todo = []
    for cas, rec in data.items():
        if cas.startswith("_") or (rec.get(cfg["mark"]) and not redo):
            continue
        if cfg["needs_cid"] and not _cid(rec):
            continue
        todo.append(cas)
    if limit:
        todo = todo[:limit]
    print(f"{store.now_kst()}  [{name}] 보충 시작: {len(todo)}건", flush=True)
    t0, got_any, failed = time.time(), 0, 0
    for i, cas in enumerate(todo, 1):
        rec = data[cas]
        rec["_cas"] = cas
        try:
            got = await cfg["fetch"](cas, rec)
        except Exception as e:
            failed += 1
            print(f"  {cas}: 실패 {type(e).__name__}", flush=True)
            rec.pop("_cas", None)
            continue
        why = store.fail_reason(name if name != "tests" else "", got)
        new = cfg["rows"](rec, got)
        rec.pop("_cas", None)
        if why and not new:                 # 조회 실패면 기존 행을 지우지 않고 다음에 다시 시도
            failed += 1
            continue
        rec["rows"] = [r for r in rec.get("rows", []) if not cfg["drop"](r)] + new
        rec[cfg["mark"]] = store.now_kst()
        got_any += bool(new)
        if cfg["pace"]:
            await asyncio.sleep(cfg["pace"])
        if i % 20 == 0 or i == len(todo):
            _save(data)
            rate = (time.time() - t0) / i
            print(f"  [{name}] {i}/{len(todo)}  값 있음 {got_any}  실패 {failed}  "
                  f"남은 시간 약 {int(rate * (len(todo) - i) / 60)}분", flush=True)
    _save(data)
    print(f"{store.now_kst()}  [{name}] 끝: {len(todo)}건 중 {got_any}건에 값 추가, 실패 {failed}", flush=True)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("what", nargs="+", choices=list(SOURCES), help="보충할 소스")
    ap.add_argument("--all", action="store_true", help="이미 받은 물질도 다시")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()

    pidf = LOCK / "pid"
    if LOCK.exists():
        pid = pidf.read_text().strip() if pidf.exists() else ""
        if pid and os.system(f"kill -0 {pid} 2>/dev/null") == 0:
            sys.exit(f"크롤이 실행 중(pid {pid}) — 끝난 뒤 다시 실행하세요")
    LOCK.mkdir(parents=True, exist_ok=True)
    pidf.write_text(str(os.getpid()))
    try:
        data = json.loads(store.STORE_PATH.read_text(encoding="utf-8"))
        for name in a.what:
            await run_one(name, data, a.all, a.limit)
    finally:
        try:
            pidf.unlink()
        except FileNotFoundError:
            pass
        try:
            LOCK.rmdir()
        except OSError:
            pass


if __name__ == "__main__":
    asyncio.run(main())
