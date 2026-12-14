"""초록누리 색인 만들기 — 제품·함유성분·위반제품을 받아 app/data/ecolife_index.json 에 쌓는다.

API 에 "이 CAS 가 들어간 제품" 검색이 없어서, 전체 제품 목록 → 제품별 함유성분을 받아
CAS 로 거꾸로 찾을 수 있게 만든다. 위반제품은 목록 + 상세(위반내용)를 받는다.

  · 이어받기: 받은 만큼 수시로 저장하고, 다음 실행은 빠진 것부터 이어서 받는다.
  · --max-calls 로 하루 호출 수를 제한한다(초록누리 호출 한도 대비).
  · 함유성분·위반 상세는 --refresh-days 가 지나면 다시 받는다.

사용:
  python scripts/ecolife_index.py                # 기본: 최대 4000회 호출
  python scripts/ecolife_index.py --max-calls 500
  python scripts/ecolife_index.py --status       # 현재 색인 현황만 출력
"""
from __future__ import annotations

import argparse, datetime as dt, json, os, pathlib, sys, time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:
    pass

import httpx
from app import ecolife as eco

PAGE = 20                        # 매뉴얼: PageCount 1~20
PRODUCT_CODES = [f"{i:02d}" for i in range(1, 21)]   # 매뉴얼엔 01만 명시 — 01~20 중 결과 있는 것만 쓴다
VIOLATION_CODES = ["07", "08"]   # 07 국내위반제품, 08 해외위반제품


def now() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M")


def today() -> str:
    return dt.date.today().isoformat()


class Budget(Exception):
    pass


class Builder:
    def __init__(self, max_calls: int, delay: float, refresh_days: int):
        self.max_calls, self.delay, self.refresh_days = max_calls, delay, refresh_days
        self.calls = 0
        self.client = httpx.Client(follow_redirects=True)
        self.data = self._load()
        self._last_save = time.time()

    def _load(self) -> dict:
        if eco.INDEX_PATH.exists():
            d = json.loads(eco.INDEX_PATH.read_text(encoding="utf-8"))
        else:
            d = {}
        for k in ("products", "ingredients", "ing_checked", "violations"):
            d.setdefault(k, {})
        d.setdefault("product_codes", None)
        d.setdefault("status", {})
        return d

    def save(self, final: bool = False):
        self.data["built_at"] = now()
        tmp = eco.INDEX_PATH.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        tmp.replace(eco.INDEX_PATH)
        self._last_save = time.time()

    def maybe_save(self):
        if time.time() - self._last_save > 60:
            self.save()

    def call(self, service: str, **params):
        if self.calls >= self.max_calls:
            raise Budget()
        self.calls += 1
        for attempt in range(3):
            try:
                res = eco.call_sync(self.client, service, **params)
                time.sleep(self.delay)
                return res
            except eco.EcolifeError:
                raise
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(3 * (attempt + 1))

    def pages(self, service: str, **params):
        """모든 페이지의 행을 차례로 돌려준다."""
        page = 1
        while True:
            count, rows = self.call(service, PageCount=str(PAGE), PageNum=str(page), **params)
            yield from rows
            if not rows or page * PAGE >= count:
                break
            page += 1

    # ── 단계 1: 제품 목록 ──
    def product_codes(self) -> list[str]:
        if self.data["product_codes"] is None:
            found = []
            for cd in PRODUCT_CODES:
                try:
                    count, _ = self.call("chmstryProductList", prdtarmCd=cd, PageCount="1", PageNum="1")
                except eco.EcolifeError as e:
                    if e.code in ("ERROR00040", "ERROR00002"):
                        raise
                    continue
                if count:
                    found.append(cd)
                    print(f"  제품군 {cd}: {count}건")
            self.data["product_codes"] = found
        return self.data["product_codes"]

    def _put_product(self, r: dict):
        no = r.get("prdt_mstr_no")
        if not no:
            return
        self.data["products"][no] = {
            "n": r.get("prdtnm_kor", ""), "e": r.get("prdtnm_eng", ""), "c": r.get("prdtn_incme_cmpnynm", ""),
            "a": r.get("prdtarm", ""), "g": r.get("prdtarm_cd_nm", ""), "cd": r.get("prdtarm_cd", ""),
            "k": r.get("knd", ""), "s": r.get("slfsfcfst_no", ""), "seen": today()}

    def step_products(self):
        if self.data["status"].get("products_listed") == today():
            return
        for cd in self.product_codes():
            for r in self.pages("chmstryProductList", prdtarmCd=cd):
                self._put_product(r)
                self.maybe_save()
        for r in self.pages("irdntChmstryProductList"):          # 전성분공개제품
            self._put_product(r)
            self.maybe_save()
        self.data["status"]["products_listed"] = today()
        print(f"  제품 {len(self.data['products'])}건")

    # ── 단계 2: 위반제품 목록 ──
    def step_violation_list(self):
        if self.data["status"].get("violations_listed") == today():
            return
        for cd in VIOLATION_CODES:
            for r in self.pages("violtProductList", prdtarmCd=cd):
                no = r.get("prdt_mstr_no")
                if not no:
                    continue
                key = f"{cd}:{no}"
                v = self.data["violations"].setdefault(key, {})
                v.update({k: r.get(k, "") for k in ("prdt_mstr_no", "prdt_nm", "modl_nm", "prdtarm",
                                                    "prdtarm_cd", "prdtarm_cd_nm", "mnfctur_nm",
                                                    "origin_instt", "action_de")})
                self.maybe_save()
        self.data["status"]["violations_listed"] = today()
        print(f"  위반제품 {len(self.data['violations'])}건")

    def _stale(self, checked: str | None) -> bool:
        if not checked:
            return True
        try:
            return (dt.date.today() - dt.date.fromisoformat(checked)).days >= self.refresh_days
        except ValueError:
            return True

    # ── 단계 3: 제품별 함유성분 ──
    def step_ingredients(self):
        todo = [no for no in self.data["products"] if self._stale(self.data["ing_checked"].get(no))]
        todo.sort(key=lambda n: (n in self.data["ing_checked"], int(n) if n.isdigit() else 0))
        print(f"  함유성분 받을 제품 {len(todo)}건")
        for no in todo:
            ings = []
            for r in self.pages("chmstryProductCntnIrdntList", prdtMstrNo=no):
                ings.append([r.get("cas_no", ""), r.get("bi_mttrnm_kor", ""), r.get("bi_mttrnm_eng", ""),
                             r.get("chm_mttr_fnc", ""), r.get("gci_hrmflnsriskwords", "")])
            self.data["ingredients"][no] = ings
            self.data["ing_checked"][no] = today()
            self.maybe_save()

    # ── 단계 4: 위반제품 상세 ──
    def step_violation_details(self):
        todo = [k for k, v in self.data["violations"].items() if self._stale(v.get("checked"))]
        todo.sort(key=lambda k: "checked" in self.data["violations"][k])
        print(f"  위반 상세 받을 건 {len(todo)}건")
        for key in todo:
            cd, no = key.split(":", 1)
            _, rows = self.call("violtProductDetail", prdtMstrNo=no, prdtarmCd=cd)
            v = self.data["violations"][key]
            if rows:
                r = rows[0]
                v.update({k: r.get(k, "") for k in ("violt_cn", "action_cn", "act_org", "mnfctur_addr",
                                                    "prdtn_mnfctur", "origin_instt", "action_de",
                                                    "prdt_photo_url", "file_download_url") if k in r or k == "violt_cn"})
            v["checked"] = today()
            self.maybe_save()

    def run(self):
        try:
            self.step_products()
            self.step_violation_list()
            self.step_violation_details()     # 위반은 5천 건대라 먼저 끝낸다
            self.step_ingredients()
            self.data["status"]["last"] = "complete"
            self.data["status"]["error"] = ""
        except Budget:
            self.data["status"]["last"] = f"호출 한도({self.max_calls}회) 도달 — 다음 실행에서 이어서 받음"
        except eco.EcolifeError as e:
            self.data["status"]["last"] = "error"
            self.data["status"]["error"] = f"{e.code}: {e}"
            print(f"오류: {e.code} {e}")
        finally:
            self.data["status"]["calls"] = self.calls
            self.data["status"]["ran_at"] = now()
            self.save(final=True)
        print(f"{now()}  호출 {self.calls}회 · {self.data['status'].get('last')}")
        print(json.dumps(eco.index_meta(self.data), ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-calls", type=int, default=int(os.getenv("ECOLIFE_MAX_CALLS", "4000")))
    ap.add_argument("--delay", type=float, default=0.3, help="호출 사이 대기(초)")
    ap.add_argument("--refresh-days", type=int, default=30)
    ap.add_argument("--status", action="store_true")
    a = ap.parse_args()
    if a.status:
        print(json.dumps(eco.index_meta(eco.load_index()), ensure_ascii=False, indent=1))
        return
    if not eco.api_key():
        sys.exit("ECOLIFE_API_KEY 가 .env 에 없습니다.")
    Builder(a.max_calls, a.delay, a.refresh_days).run()


if __name__ == "__main__":
    main()
