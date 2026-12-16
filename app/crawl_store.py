"""사전 크롤 결과 저장소.

조회할 때마다 13개 소스를 실시간으로 긁으면 한 물질에 40초 이상 걸린다.
그래서 PC에서 미리 크롤해 파일로 만들어 두고(scripts/crawl_chem.py),
서버는 그 파일을 읽어 즉시 뿌린다.

화면은 참고 사이트와 같은 형태로 만든다.
  소스별 탭  +  표(구분 | 결과 | 조회시간 | 링크 | 내용)

크롤러와 서버가 같은 형식을 써야 하므로 '원본 조회결과 → 표의 행' 변환을
이 파일 한 곳에만 둔다.
"""
import json
import pathlib
from datetime import datetime, timezone, timedelta

DATA = pathlib.Path(__file__).parent / "data"
STORE_PATH = DATA / "crawled.json"
KST = timezone(timedelta(hours=9))

# 탭 순서 = 화면에 보일 순서. key 는 flatten() 이 만드는 row["tab"] 과 같아야 한다.
TABS = [
    ("일반정보",   "PubChem · CAS Common Chemistry"),
    ("국내고시",   "기존화학물질 · 유해성심사 · 지정물질"),
    ("KREACH",     "화학물질정보처리시스템 신고·등록"),
    ("환경공단API", "한국환경공단 화학물질 정보 조회"),
    ("ECHA CHEM",  "EU CLP 조화분류·산업계 신고분류"),
    ("US NTP",     "발암성 보고서(RoC)"),
    ("IARC",       "Monographs 발암성 분류"),
    ("덴마크 CLP",  "자가분류 목록"),
    ("일본 NITE",   "CHRIP 등재 · 통합 GHS 분류"),
    ("US ATSDR",   "독성 프로파일"),
    ("KOSHA",      "안전보건공단 MSDS 분류·시험값"),
    ("호주 HCIS",   "GHS 분류"),
    ("물리화학",    "PubChem 실험값 · EPA EPI Suite"),
    ("독성시험값",  "PubChem(HSDB 등) 급성독성·생태독성 시험값"),
]
TAB_KEYS = [t[0] for t in TABS]


def now_kst() -> str:
    return datetime.now(KST).strftime("%Y-%m-%d %H:%M")


def _row(tab, item, source, result, url="", content="", at=""):
    return {"tab": tab, "item": item, "source": source,
            "result": result, "url": url or "", "content": content or "", "at": at}


def _txt(v, limit=400):
    if v is None:
        return ""
    s = str(v).replace("\r", " ").strip()
    return s[:limit] + ("…" if len(s) > limit else "")


def fail_reason(key: str, v) -> str:
    """소스 결과가 '조회 실패'인지 판단해 사유를 돌려준다('결과 없음'이면 빈 문자열).

    조회 함수는 실패 시 {"error": ...} 를 붙이고, KREACH·환경공단은 reason="error:..." 를,
    ECHA 는 일부 하위 요청 실패를 partial=[...] 로 알린다.
    """
    if not isinstance(v, dict):
        return ""
    if v.get("error"):
        return str(v["error"])[:200]
    if str(v.get("reason") or "").startswith("error"):
        return str(v["reason"])[:200]
    if key == "echa_clp" and v.get("partial"):
        return "일부 하위 조회 실패: " + ", ".join(v["partial"])
    return ""


FAIL = "조회 실패"


def flatten(cas: str, got: dict, at: str = "") -> list:
    """크롤해 온 원본 결과(got)를 화면 표의 행 목록으로 바꾼다.

    got 의 키는 scripts/crawl_chem.py 가 채워 넣는 소스 이름이다.
    각 소스는 실패했을 수도 있으므로(None/예외) 항상 방어적으로 읽는다.
    """
    at = at or now_kst()
    R = lambda *a, **k: _row(*a, at=at, **k)
    rows = []

    def ok(flag):
        return "있음" if flag else "없음"

    # ── 일반정보 (PubChem / CAS Common Chemistry) ──────────────────
    ident = (got.get("identity") or {})
    if ident:
        src = ident.get("source_label") or "PubChem"
        rec = got.get("record_url") or ident.get("cas_cc_url") or ""
        pairs = [("물질명", ident.get("title")), ("이명", " · ".join(ident.get("other_names") or [])),
                 ("IUPAC명", ident.get("iupac")), ("화학식", ident.get("formula")),
                 ("분자량", ident.get("mw")), ("EC No.", ident.get("ec")),
                 ("SMILES", ident.get("smiles")), ("InChIKey", ident.get("inchikey")),
                 ("PubChem CID", ident.get("cid"))]
        for label, val in pairs:
            if val:
                rows.append(R("일반정보", label, src, "있음", rec, _txt(val)))
    else:
        rows.append(R("일반정보", "기본정보", "PubChem", "없음", "", "개별 레코드 없음(UVCB·혼합물 가능)"))

    # ── 국내 고시 (내장 파일 대조) ─────────────────────────────────
    nt = got.get("notice") or {}
    ex = nt.get("existing") or {}
    if ex.get("is_existing"):
        rows.append(R("국내고시", "기존/신규", "기존화학물질 고시", "기존화학물질", "",
                      f"KE-No. {ex.get('keno','')} ({ex.get('table','')}) {ex.get('name','')}"))
    elif ex.get("is_existing") is False:
        rows.append(R("국내고시", "기존/신규", "기존화학물질 고시", "미검색", "",
                      "목록에 없음 — 고시 제3조(수화물·이성질체 등) 해당 여부 확인 필요"))
    rv = nt.get("review") or {}
    if rv.get("reviewed"):
        rows.append(R("국내고시", "유해성심사", "유해성심사결과 고시", "있음", "",
                      f"[{rv.get('no','')}] {rv.get('result','')} / {_txt(rv.get('classification'))}"))
    for d in (nt.get("designated") or []):
        rows.append(R("국내고시", "지정물질", d.get("source") or "지정 마스터", "해당", "",
                      f"{d.get('label','')} {d.get('note','') or ''}".strip()))
    if nt.get("designated_detail"):
        rows.append(R("국내고시", "지정 상세", "고시 대조", "있음", "", _txt(nt["designated_detail"])))

    # ── KREACH 신고·등록 ──────────────────────────────────────────
    kr = got.get("kreach") or {}
    kurl = kr.get("detail_url") or ""
    if kr.get("found"):
        for h in (kr.get("hazard") or []):
            rows.append(R("KREACH", f"{h.get('tab','')} 유해성분류", "화학물질정보처리시스템", "있음", kurl,
                          f"{h.get('item','')} / {h.get('grade','')} / {h.get('hcode_text','')}"))
        for u in (kr.get("uses") or []):
            rows.append(R("KREACH", f"{u.get('tab','')} 용도", "화학물질정보처리시스템", "있음", kurl,
                          _txt(u.get("use"))))
        if not (kr.get("hazard") or kr.get("uses")):
            rows.append(R("KREACH", "신고·등록", "화학물질정보처리시스템", "검색됨", kurl,
                          "상세 유해성분류·용도 정보 없음"))
    elif fail_reason("kreach", kr):
        rows.append(R("KREACH", "신고·등록", "화학물질정보처리시스템", FAIL, kurl, fail_reason("kreach", kr)))
    else:
        rows.append(R("KREACH", "신고·등록", "화학물질정보처리시스템", "없음", kurl, ""))

    # ── 한국환경공단 공식 API ──────────────────────────────────────
    kc = got.get("keco") or {}
    if kc.get("found"):
        for label, key in [("KE번호", "keno"), ("기존물질 구분", "korexst"), ("물질명(국문)", "name_ko"),
                           ("물질명(영문)", "name_en"), ("유사명(국문)", "syn_ko"), ("유사명(영문)", "syn_en"),
                           ("분자식", "formula"), ("분자량", "mw")]:
            if kc.get(key) and not (key == "korexst" and kc.get("keno")):
                rows.append(R("환경공단API", label, "한국환경공단", "있음", kc.get("portal_url", ""), _txt(kc[key])))
        for t in (kc.get("types") or []):
            parts = [f"고유번호 {t['unq_no']}" if t.get("unq_no") else "",
                     f"함량 {t['content']}" if t.get("content") else "",
                     f"예외 {t['exception']}" if t.get("exception") else "",
                     f"고시 {t['date']}" if t.get("date") else ""]
            rows.append(R("환경공단API", f"물질분류: {t.get('type') or '-'}", "한국환경공단", "해당",
                          kc.get("portal_url", ""), _txt(" / ".join(x for x in parts if x))))
    elif kc.get("enabled"):
        rows.append(R("환경공단API", "조회", "한국환경공단", FAIL if fail_reason("keco", kc) else "없음",
                      kc.get("portal_url", ""), _txt(kc.get("reason"))))

    # ── ECHA CHEM (EU CLP) ────────────────────────────────────────
    ec = got.get("echa_clp") or {}
    eurl = ec.get("record_url") or ""
    # fetch_echa_clp 는 {item, h, text} 형태로 돌려준다(분류·H코드·문구).
    for h in (ec.get("harmonised") or []):
        rows.append(R("ECHA CHEM", "조화분류(CLH)", "ECHA CHEM", "있음", eurl,
                      f"{h.get('item','')} · {h.get('h','')} · {h.get('text','')}".strip(" ·")))
    for i in (ec.get("industry") or [])[:20]:
        rows.append(R("ECHA CHEM", "산업계 신고분류", "ECHA CHEM", "있음", eurl,
                      f"{i.get('item','')} · {i.get('h','')} · {i.get('text','')}".strip(" ·")))
    ef = fail_reason("echa_clp", ec)
    if ef:
        # 일부만 실패해도 남긴다 — 받아온 분류가 전부라고 오해하지 않도록.
        rows.append(R("ECHA CHEM", "분류", "ECHA CHEM", FAIL, eurl or "https://chem.echa.europa.eu/", ef))
    elif not (ec.get("harmonised") or ec.get("industry")):
        rows.append(R("ECHA CHEM", "분류", "ECHA CHEM", "없음", eurl, ""))

    # ── 단순 등재형 소스들 ────────────────────────────────────────
    nt_ = got.get("ntp") or {}
    rows.append(R("US NTP", "발암성 등재", "NTP RoC 15th", ok(nt_.get("listed")),
                  "https://ntp.niehs.nih.gov/whatwestudy/assessments/cancer/roc",
                  _txt(nt_.get("listing_ko") or "")))

    ia = got.get("iarc") or {}
    rows.append(R("IARC", "발암성 분류", "IARC Monographs",
                  FAIL if fail_reason("iarc", ia) else ok(ia.get("listed")), ia.get("record_url", ""),
                  f"Group {ia.get('group','')} {ia.get('name','')}".strip() if ia.get("listed")
                  else fail_reason("iarc", ia)))

    dk = got.get("denmark_clp") or {}
    for it in (dk.get("items") or [])[:20]:
        rows.append(R("덴마크 CLP", "자가분류", "Danish EPA", "있음", dk.get("record_url", ""), _txt(it)))
    if not (dk.get("items") or []):
        rows.append(R("덴마크 CLP", "자가분류", "Danish EPA",
                      FAIL if fail_reason("denmark_clp", dk) else "없음",
                      dk.get("record_url", ""), fail_reason("denmark_clp", dk)))

    ni = got.get("nite") or {}
    rows.append(R("일본 NITE", "CHRIP 등재", "NITE CHRIP",
                  FAIL if fail_reason("nite", ni) else ok(ni.get("found")), ni.get("record_url", ""),
                  f"{ni.get('chrip_id','')} {ni.get('name_en','')} {ni.get('formula','')}".strip()
                  or fail_reason("nite", ni)))

    at_ = got.get("atsdr") or {}
    rows.append(R("US ATSDR", "독성 프로파일", "ATSDR",
                  FAIL if fail_reason("atsdr", at_) else ok(at_.get("found")), at_.get("record_url", ""),
                  _txt(at_.get("name")) or fail_reason("atsdr", at_)))

    ko = got.get("kosha") or {}
    kurl2 = ko.get("detail_url") or ko.get("record_url", "")
    rows.append(R("KOSHA", "MSDS 등재", "안전보건공단",
                  FAIL if fail_reason("kosha", ko) else ok(ko.get("found")), ko.get("record_url", ""),
                  _txt(ko.get("name")) or fail_reason("kosha", ko)))
    for item, grade in (ko.get("classification") or {}).items():
        rows.append(R("KOSHA", "GHS 분류", "안전보건공단 MSDS", "있음", kurl2, _txt(f"{item} : {grade}")))
    for e in (ko.get("tox") or []):
        rows.append(R("KOSHA", f"독성시험값({e.get('label') or '-'})", e.get("source") or "안전보건공단 MSDS",
                      "있음", kurl2, _txt(e.get("value"))))
    for e in (ko.get("ecotox") or []):
        rows.append(R("KOSHA", f"생태독성({e.get('label') or '-'})", e.get("source") or "안전보건공단 MSDS",
                      "있음", kurl2, _txt(e.get("value"))))
    if ko.get("detail_error"):
        rows.append(R("KOSHA", "MSDS 상세", "안전보건공단", FAIL, kurl2, _txt(ko["detail_error"])))

    ng = got.get("nite_ghs") or {}
    for item, grade in (ng.get("items") or {}).items():
        rows.append(R("일본 NITE", "통합 GHS 분류", "NITE 통합 GHS", "있음", ng.get("record_url", ""),
                      _txt(f"{item} : {grade}")))

    hc = got.get("hcis") or {}
    # fetch_hcis 도 {item, h, text} 형태다.
    for it in (hc.get("items") or [])[:20]:
        rows.append(R("호주 HCIS", "GHS 분류", "Safe Work Australia", "있음", hc.get("record_url", ""),
                      _txt(it if isinstance(it, str) else
                           f"{it.get('item','')} · {it.get('h','')} · {it.get('text','')}".strip(" ·"))))
    if not (hc.get("items") or []):
        rows.append(R("호주 HCIS", "GHS 분류", "Safe Work Australia",
                      FAIL if fail_reason("hcis", hc) else ok(hc.get("found")),
                      hc.get("record_url", ""), fail_reason("hcis", hc)))

    # ── 물리화학적 특성 ───────────────────────────────────────────
    ph = got.get("phys") or {}
    labels = {"logkow": "옥탄올-물 분배계수", "boiling_point": "끓는점", "vapor_pressure": "증기압"}
    pc = ph.get("pubchem") or {}
    _cid = ((got.get("identity") or {}).get("cid") or "")
    pc_url = (f"https://pubchem.ncbi.nlm.nih.gov/compound/{_cid}#section=Chemical-and-Physical-Properties"
              if _cid else "https://pubchem.ncbi.nlm.nih.gov/")
    for key, label in labels.items():
        for e in (pc.get(key) or [])[:3]:
            rows.append(R("물리화학", label, e.get("source", "PubChem"), "있음",
                          pc_url, _txt(e.get("value"))))
    epi = (ph.get("episuite") or {}).get("props") or {}
    for key, label in labels.items():
        e = epi.get(key)
        if e:
            rows.append(R("물리화학", label, f"EPI Suite({e.get('kind','')})", "있음",
                          ph.get("episuite_url", "https://episuite.dev/"),
                          _txt(e.get("value")) + (f" (모델추정 {e['estimated']})" if e.get("estimated") else "")))

    rows.extend(test_rows(got.get("tests") or {}, at))
    return rows


TEST_LABELS = {"melting_point": "녹는점", "flash_point": "인화점", "solubility": "용해도",
               "density": "밀도", "henry": "헨리상수", "pka": "해리상수(pKa)"}
TOX_LABELS = {"tox": "급성·반복독성 시험값", "ecotox": "생태독성 시험값"}


def test_rows(tests: dict, at: str = "") -> list:
    """fetch_test_values 결과 → 행. 물성은 '물리화학' 탭, 독성은 '독성시험값' 탭."""
    at = at or now_kst()
    vals = tests.get("values") or {}
    url = tests.get("record_url") or "https://pubchem.ncbi.nlm.nih.gov/"
    rows = []
    for key, label in TEST_LABELS.items():
        for e in vals.get(key) or []:
            rows.append(_row("물리화학", label, e.get("source", "PubChem"), "있음", url, _txt(e.get("value")), at=at))
    for key, label in TOX_LABELS.items():
        for e in vals.get(key) or []:
            rows.append(_row("독성시험값", label, e.get("source", "PubChem"), "있음", url, _txt(e.get("value")), at=at))
    return rows


# ── 서버 쪽 읽기 ──────────────────────────────────────────────────
_cache = {"mtime": None, "data": {}}


def load() -> dict:
    """저장 파일을 읽어 둔다(파일이 바뀌면 자동 재적재)."""
    try:
        st = STORE_PATH.stat()
    except FileNotFoundError:
        _cache["mtime"], _cache["data"] = None, {}
        return _cache["data"]
    if _cache["mtime"] != st.st_mtime:
        try:
            _cache["data"] = json.loads(STORE_PATH.read_text(encoding="utf-8"))
            _cache["mtime"] = st.st_mtime
        except Exception:
            _cache["data"] = {}
    return _cache["data"]


def get(cas: str) -> dict:
    """한 물질의 수집 결과. 없으면 collected=False."""
    d = load()
    rec = d.get((cas or "").strip())
    if not rec:
        return {"collected": False, "cas": cas, "tabs": TABS,
                "total": len([k for k in d if not k.startswith("_")])}
    return {"collected": True, "cas": cas, "tabs": TABS,
            "collected_at": rec.get("collected_at", ""),
            "rows": rec.get("rows", []),
            "errors": rec.get("errors", {})}


def stats() -> dict:
    d = load()
    keys = [k for k in d if not k.startswith("_")]
    meta = d.get("_meta") or {}
    return {"count": len(keys), "updated_at": meta.get("updated_at", ""),
            "path": str(STORE_PATH)}
