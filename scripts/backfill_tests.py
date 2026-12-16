"""이미 수집한 물질에 시험값(물성 실험값·독성·생태독성)만 덧붙인다 — 전체 재수집 없이.

PubChem CID 가 있는 물질만 대상. 매일 크롤과 겹치지 않게 같은 잠금(logs/.crawl.lock)을 쓴다.
이후 새로 수집되는 물질은 crawl_chem.py 가 시험값까지 함께 수집한다.

    .venv/bin/python scripts/backfill_tests.py            # 아직 시험값을 안 받은 물질만
    .venv/bin/python scripts/backfill_tests.py --all      # 전부 다시
"""
import argparse, asyncio, json, os, pathlib, sys, time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import main as m, crawl_store as store  # noqa: E402

LOCK = ROOT / "logs" / ".crawl.lock"
TEST_ITEMS = set(store.TEST_LABELS.values())
MARK = "_tests_at"


def save(data):
    data["_meta"] = {"version": 1, "updated_at": store.now_kst()}
    tmp = store.STORE_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(store.STORE_PATH)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()

    pidf = LOCK / "pid"
    if LOCK.exists():
        pid = pidf.read_text().strip() if pidf.exists() else ""
        if pid and os.system(f"kill -0 {pid} 2>/dev/null") == 0:
            sys.exit(f"크롤이 실행 중(pid {pid}) — 끝난 뒤 다시 실행하세요")
    LOCK.mkdir(parents=True, exist_ok=True)
    (LOCK / "pid").write_text(str(os.getpid()))
    try:
        data = json.loads(store.STORE_PATH.read_text(encoding="utf-8"))
        todo = []
        for cas, rec in data.items():
            if cas.startswith("_") or (rec.get(MARK) and not a.all):
                continue
            cid = next((r["content"] for r in rec.get("rows", []) if r.get("item") == "PubChem CID"), "")
            if cid:
                todo.append((cas, cid))
        if a.limit:
            todo = todo[:a.limit]
        print(f"{store.now_kst()}  시험값 보충 시작: {len(todo)}건", flush=True)
        t0, got_any = time.time(), 0
        for i, (cas, cid) in enumerate(todo, 1):
            try:
                tests = await m.fetch_test_values(cid)
            except Exception as e:
                print(f"  {cas}: 실패 {type(e).__name__}", flush=True)
                continue
            rec = data[cas]
            at = store.now_kst()
            rows = [r for r in rec.get("rows", [])
                    if not (r.get("tab") == "독성시험값" or (r.get("tab") == "물리화학" and r.get("item") in TEST_ITEMS))]
            new = store.test_rows(tests, at)
            rec["rows"] = rows + new
            rec[MARK] = at
            got_any += bool(new)
            if i % 20 == 0 or i == len(todo):
                save(data)
                rate = (time.time() - t0) / i
                print(f"  {i}/{len(todo)}  값 있음 {got_any}  남은 시간 약 {int(rate * (len(todo) - i) / 60)}분",
                      flush=True)
        print(f"{store.now_kst()}  시험값 보충 끝: {len(todo)}건 중 {got_any}건에 값 추가", flush=True)
    finally:
        for p in (LOCK / "pid",):
            try:
                p.unlink()
            except FileNotFoundError:
                pass
        try:
            LOCK.rmdir()
        except OSError:
            pass


if __name__ == "__main__":
    asyncio.run(main())
