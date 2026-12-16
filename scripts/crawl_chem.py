"""CAS 목록을 받아 13개 소스를 미리 크롤해 app/data/crawled.json 에 쌓는다.

조회할 때마다 실시간으로 긁으면 한 물질에 40초 이상 걸린다. 그래서 이 스크립트로
PC에서 미리 모아 두고, 서버는 그 파일을 읽어 즉시 뿌린다(app/crawl_store.py).

사용 예:
  py scripts/crawl_chem.py --file "D:\\받은파일함\\대상물질.xlsx"
  py scripts/crawl_chem.py --cas 71-43-2 108-88-3
  py scripts/crawl_chem.py --file 목록.xlsx --refresh      # 이미 모은 것도 다시
  py scripts/crawl_chem.py --file 목록.txt --stale 30      # 새 물질 + 30일 지난 자료만 (매일 루틴용)
  py scripts/crawl_chem.py --file 목록.xlsx --limit 20     # 앞 20건만(시험용)

특징:
  · 이어하기 — 이미 수집된 CAS 는 건너뛴다(--refresh 로 강제 재수집)
  · 중간 저장 — 몇 건마다 파일에 쓰므로 도중에 끊겨도 앞선 결과가 남는다
  · 예의 — 물질 사이에 쉬어 간다(--delay, 기본 1.5초). 정부 사이트를 때리지 않도록.
"""
import argparse
import asyncio
import json
import pathlib
import re
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import crawl_store as store   # noqa: E402
import app.main as m                   # noqa: E402

CAS_RE = re.compile(r"\b\d{2,7}-\d{2}-\d\b")
SAVE_EVERY = 5


def read_cas_list(path: pathlib.Path):
    """엑셀(.xlsx/.xlsm) · CSV · 텍스트 어디서든 CAS 처럼 생긴 것을 모두 뽑는다."""
    found, seen = [], set()

    def take(v):
        for c in CAS_RE.findall(str(v or "")):
            if c not in seen:
                seen.add(c)
                found.append(c)

    suf = path.suffix.lower()
    if suf in (".xlsx", ".xlsm", ".xltx"):
        import openpyxl
        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
        for ws in wb.worksheets:
            for row in ws.iter_rows(values_only=True):
                for v in row:
                    take(v)
        wb.close()
    else:
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            take(line)
    return found


async def crawl_one(cas: str) -> tuple:
    """한 물질에 대해 모든 소스를 조회한다. 실패한 소스는 errors 에 남기고 계속 간다."""
    casc, pub = await asyncio.gather(m.fetch_cas_cc(cas), m.fetch_pubchem(cas),
                                     return_exceptions=True)
    ident_err = None
    if isinstance(casc, Exception):
        casc = {}
    if isinstance(pub, Exception):
        ident_err = f"pubchem {type(pub).__name__}: {pub}"
        pub = {}
    casc = casc if isinstance(casc, dict) else {}
    pub = pub if isinstance(pub, dict) else {}
    identity = m.merge_identity(casc, pub)
    # 기본정보가 비면 물성(cid 필요)까지 연쇄로 비므로, 조용히 넘어가지 말고 남긴다.
    # PubChem 속도제한(503 PUGREST.ServerBusy)에 걸렸을 때가 대표적이다.
    # PubChem 에 아예 없는 물질(404)은 실패가 아니다 — 신규·특수 물질에 흔하다.
    if not identity.get("cid") and not identity.get("title") and pub.get("error"):
        ident_err = ident_err or f"기본정보 조회 실패(PubChem {pub['error']})"

    jobs = {
        "kreach":      m.fetch_kreach(cas=cas),
        "echa_clp":    m.fetch_echa_clp(cas),
        "denmark_clp": m.fetch_denmark_clp(cas),
        "iarc":        m.fetch_iarc_group(cas),
        "nite":        m.fetch_nite_chrip(cas),
        "atsdr":       m.fetch_atsdr(cas),
        "kosha":       m.fetch_kosha(cas),
        "hcis":        m.fetch_hcis(cas),
        "keco":        m.fetch_keco_ncis(cas=cas),
        "phys":        m.fetch_phys_props(identity.get("cid"), cas),
        "tests":       m.fetch_test_values(identity.get("cid")),
    }
    done = await asyncio.gather(*jobs.values(), return_exceptions=True)

    got, errors = {"identity": identity, "record_url": pub.get("record_url")}, {}
    for key, val in zip(jobs.keys(), done):
        if isinstance(val, Exception):
            errors[key] = f"{type(val).__name__}: {val}"
            got[key] = {}
        else:
            got[key] = val
            # 예외 없이 끝났더라도 '조회 실패'(접속 불가·HTTP 오류·일부 하위 요청 실패)면 오류로 남긴다.
            why = store.fail_reason(key, val)
            if why:
                errors[key] = why
    got["ntp"] = m.ntp_lookup(cas)
    got["nite_ghs"] = m.nite_ghs_lookup(cas)
    got["notice"] = m.korea_notice_lookup(cas)
    if ident_err:
        errors["identity"] = ident_err
    return got, errors


def save(data):
    data["_meta"] = {"version": 1, "updated_at": store.now_kst()}
    store.STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = store.STORE_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(store.STORE_PATH)   # 중간에 끊겨도 기존 파일이 깨지지 않도록


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", help="CAS 가 들어 있는 엑셀/CSV/텍스트 파일")
    ap.add_argument("--cas", nargs="*", default=[], help="CAS 를 직접 나열")
    ap.add_argument("--refresh", action="store_true", help="이미 수집한 것도 다시 수집")
    ap.add_argument("--limit", type=int, default=0, help="앞에서 N 건만")
    ap.add_argument("--delay", type=float, default=1.5, help="물질 사이 대기 초(기본 1.5)")
    ap.add_argument("--retry-failed", action="store_true",
                    help="지난 수집에서 조회 실패가 있던 물질을 다시 수집(접속 불가로 알려진 소스는 제외)")
    ap.add_argument("--stale", type=int, default=0, metavar="일수",
                    help="수집한 지 N일이 지난 물질을 다시 수집(매일 돌리는 루틴용)")
    args = ap.parse_args()

    targets = list(args.cas)
    if args.file:
        p = pathlib.Path(args.file)
        if not p.exists():
            print(f"파일을 찾을 수 없습니다: {p}")
            return 1
        targets += read_cas_list(p)
    targets = [c for i, c in enumerate(dict.fromkeys(targets))]
    if not targets:
        print("대상 CAS 가 없습니다. --file 또는 --cas 를 주세요.")
        return 1

    data = {}
    if store.STORE_PATH.exists():
        try:
            data = json.loads(store.STORE_PATH.read_text(encoding="utf-8"))
        except Exception:
            data = {}

    if args.refresh:
        todo, how = targets, "전체 재수집"
    else:
        todo = [c for c in targets if c not in data]
        how = "새로 추가된 것만"
        if args.stale:                      # 오래된 자료도 함께 다시 받는다
            from datetime import datetime, timedelta
            cutoff = datetime.now(store.KST) - timedelta(days=args.stale)
            old = []
            for c in targets:
                rec = data.get(c)
                if not rec or c in todo:
                    continue
                try:
                    at = datetime.strptime(rec.get("collected_at", ""), "%Y-%m-%d %H:%M").replace(tzinfo=store.KST)
                except Exception:
                    at = None
                if at is None or at < cutoff:
                    old.append(c)
            todo += old
            how = f"새로 추가된 것 + {args.stale}일 지난 것({len(old)}건)"
        if args.retry_failed:               # 지난번에 일부 소스가 실패한 물질을 다시 받는다
            # CRAWL_RETRY_IGNORE 에 적은 소스만 실패한 물질은 제외한다(기본: 없음).
            # 그러지 않으면 모든 물질이 매일 재수집 대상이 된다.
            import os
            ignore = {x.strip() for x in os.getenv("CRAWL_RETRY_IGNORE", "").split(",") if x.strip()}
            failed = [c for c in targets if c in data and c not in todo
                      and set((data[c].get("errors") or {})) - ignore]
            todo += failed
            how += f" + 조회 실패 재시도({len(failed)}건, 제외: {', '.join(sorted(ignore)) or '없음'})"
    if args.limit:
        todo = todo[: args.limit]

    print(f"대상 {len(targets)}건 / 수집할 것 {len(todo)}건 ({how})")
    if not todo:
        print("새로 수집할 물질이 없습니다.")
        return 0

    t0 = time.time()
    ident_fail_streak = 0
    for i, cas in enumerate(todo, 1):
        started = time.time()
        try:
            got, errors = await crawl_one(cas)
            # PubChem 속도제한에 걸리면 기본정보가 연속으로 빈다. 그대로 밀고 가면
            # 밤새 '빈 레코드'만 쌓이므로, 몇 번 연달아 실패하면 길게 쉬었다 간다.
            if errors.get("identity"):
                ident_fail_streak += 1
                if ident_fail_streak >= 3:
                    print(f"      ! 기본정보 {ident_fail_streak}건 연속 실패 — PubChem 속도제한으로 보고 90초 쉽니다")
                    await asyncio.sleep(90)
                    ident_fail_streak = 0
            else:
                ident_fail_streak = 0
            at = store.now_kst()
            rows = store.flatten(cas, got, at)
            data[cas] = {"collected_at": at, "rows": rows, "errors": errors}
            hit = sum(1 for r in rows if r["result"] not in ("없음", "미검색", store.FAIL))
            msg = f"{hit}/{len(rows)}건" + (f" · 실패 {len(errors)}소스" if errors else "")
        except Exception as e:
            data[cas] = {"collected_at": store.now_kst(), "rows": [],
                         "errors": {"_all": f"{type(e).__name__}: {e}"}}
            msg = f"실패 {e}"
        el = time.time() - started
        left = (time.time() - t0) / i * (len(todo) - i)
        print(f"[{i}/{len(todo)}] {cas:14} {msg:28} {el:5.1f}s  남은시간 약 {left/60:.0f}분")

        if i % SAVE_EVERY == 0:
            save(data)
        if i < len(todo) and args.delay:
            await asyncio.sleep(args.delay)

    save(data)
    total = len([k for k in data if not k.startswith("_")])
    print(f"\n완료: 저장소에 총 {total}건  ->  {store.STORE_PATH}")
    print(f"소요 {(time.time()-t0)/60:.1f}분")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
