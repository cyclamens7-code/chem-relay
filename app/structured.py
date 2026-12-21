"""수집 자료(crawled.json 의 행)를 DB결과물 '(참고) 분류표시' 시트 형식으로 정리한다.

  · 분류표시: 구분(물리적 위험성/건강유해성/환경유해성) × 분류 항목 × DB → 구분(예: '구분 1B')
      H코드가 있으면 H코드로, 없으면 CLP 약어(Carc. 1B)나 국내 고시 절 번호(발암성(3.6))로 항목을 정한다.
  · 시험값: 물리화학 실험값, 급성·반복독성(LD50·LC50 …), 생태독성(LC50·EC50 …)을
      종·경로·값·단위·시간으로 나눈다. 나누지 못한 값도 원문(raw)은 그대로 남긴다.

새로 수집하지 않고, 이미 저장된 행을 읽을 때마다 계산한다(정리 규칙을 고치면 바로 전체에 반영).
"""
import ast, json, pathlib, re
from . import crawl_store

# ── 미국 EPA ECOTOX Knowledgebase (내장 대조) ────────────────────
#   공개된 전체 자료를 scripts/build_ecotox.py 로 추려 둔 것. 사이트 조회 없음.
_ECOTOX_PATH = pathlib.Path(__file__).resolve().parent / "data" / "ecotox.json"
ECOTOX_URL = "https://cfpub.epa.gov/ecotox/"
_ECOTOX = None


def ecotox_lookup(cas: str) -> list:
    """CAS 로 ECOTOX 생태독성 시험값을 찾는다. 파일이 없으면 빈 목록."""
    global _ECOTOX
    if _ECOTOX is None:
        try:
            _ECOTOX = json.loads(_ECOTOX_PATH.read_text(encoding="utf-8")).get("data", {})
        except Exception:
            _ECOTOX = {}
    out = []
    for e in _ECOTOX.get((cas or "").strip(), []):
        sp = e.get("species", "")
        if e.get("common") and e["common"].lower() not in sp.lower():
            sp = f"{sp} ({e['common']})"
        cond = " · ".join(x for x in (e.get("group"), e.get("effect")) if x)
        out.append({"endpoint": e["endpoint"], "species": sp, "value": e["value"],
                    "unit": e["unit"], "duration": e.get("duration", ""),
                    "conditions": cond, "raw": "", "parsed": True,
                    "source": "US EPA ECOTOX", "url": ECOTOX_URL})
    return out


# ── ECHA 등록자료(REACH dossier) 핵심값 (내장 대조) ───────────────
#   scripts/build_echa_dossier.py 로 받아 둔 것. 등록자가 대표값으로 고른
#   'Key value for assessment' 만 담겨 있다. 조회 시점에 ECHA 를 치지 않는다.
_ECHAD_PATH = pathlib.Path(__file__).resolve().parent / "data" / "echa_dossier.json"
ECHAD_SRC = "ECHA 등록자료"
_ECHAD = None


def echa_dossier_lookup(cas: str) -> dict:
    """CAS → {'phys': [...], 'tox': [...], 'eco': [...], 'url': ...}"""
    global _ECHAD
    if _ECHAD is None:
        try:
            _ECHAD = json.loads(_ECHAD_PATH.read_text(encoding="utf-8")).get("data", {})
        except Exception:
            _ECHAD = {}
    got = _ECHAD.get((cas or "").strip())
    out = {"phys": [], "tox": [], "eco": [], "url": (got or {}).get("url", "")}
    if not got:
        return out
    url = out["url"]
    for e in got.get("rows", []):
        base = {"source": ECHAD_SRC, "url": url}
        if e.get("kind") == "phys":
            out["phys"].append({"item": e["item"], "value": e["value"], **base})
            continue
        sec = _sec_ko(e.get("section", ""))
        if e["kind"] == "tox":
            # 독성 표는 '경로' 열이 따로 있다. 등록자료의 구분(경구·경피·흡입)이 곧 경로다.
            note = " · ".join(x for x in (sec, _concl_ko(e.get("effect"))) if x)
            out["tox"].append({"endpoint": e.get("endpoint", ""),
                               "species": e.get("species", "") or "-",
                               "route": e.get("group", ""), "value": e.get("value", ""),
                               "unit": e.get("unit", ""), "duration": e.get("duration", ""),
                               "note": note, "raw": "", "parsed": True, **base})
            continue
        cond = " · ".join(x for x in (e.get("group"), sec, _concl_ko(e.get("effect"))) if x)
        out["eco"].append({"endpoint": e.get("endpoint", ""),
                           "species": e.get("species", ""),
                           "value": e.get("value", ""), "unit": e.get("unit", ""),
                           "duration": e.get("duration", ""), "conditions": cond,
                           "raw": "", "parsed": True, **base})
    return out


# 절 번호 뒤 영문 제목은 길어서, 쓰임새만 짧게 한글로 붙인다.
_SEC_KO = [("Short-term toxicity", "단기"), ("Long-term toxicity", "장기"),
           ("Acute Toxicity", "급성"), ("Repeated dose", "반복투여"),
           ("Carcinogenicity", "발암성"),
           ("Developmental toxicity", "발생독성"),        # 7.8.2 — 7.8.1 보다 먼저 본다
           ("Toxicity to reproduction", "생식독성"),
           ("Sediment", "저서"), ("Terrestrial", "육상")]


def _sec_ko(section: str) -> str:
    for en, ko in _SEC_KO:
        if en.lower() in section.lower():
            return ko
    return ""


# 등록자료의 결론 문구(EndpointConclusion)는 정해진 몇 가지뿐이라 그대로 옮긴다.
_CONCL_KO = {
    "no adverse effect observed": "유해영향 없음",
    "adverse effect observed": "유해영향 있음",
    "adverse effect observed (irritating)": "유해영향 있음(자극성)",
    "no effects": "영향 없음",
    "effects": "영향 있음",
    "carcinogenic effect observed": "발암영향 있음",
    "no carcinogenic effect observed": "발암영향 없음",
    "no information available": "자료 없음",
    "not specified": "명시 없음",
}


def _concl_ko(v: str) -> str:
    return _CONCL_KO.get((v or "").strip().lower(), v or "")

PHYS, HEALTH, ENV, EU_NEW = "물리적 위험성", "건강유해성", "환경유해성", "기타(EU 신규 유해성)"

# ── 분류 항목 ─────────────────────────────────────────────────────
# 키: 항목 식별자 → (구분, 항목, 세부)
ITEMS = {
    "expl":   (PHYS, "폭발성_물질", ""),
    "fgas":   (PHYS, "인화성_물질", "인화성_가스"),
    "aero":   (PHYS, "인화성_물질", "에어로졸"),
    "flliq":  (PHYS, "인화성_물질", "인화성_액체"),
    "flsol":  (PHYS, "인화성_물질", "인화성_고체"),
    "oxgas":  (PHYS, "산화성_물질", "산화성_가스"),
    "oxliq":  (PHYS, "산화성_물질", "산화성_액체"),
    "oxsol":  (PHYS, "산화성_물질", "산화성_고체"),
    "press":  (PHYS, "고압가스", ""),
    "selfr":  (PHYS, "자기반응성_물질", ""),
    "pyrliq": (PHYS, "자연발화성_물질", "자연발화성_액체"),
    "pyrsol": (PHYS, "자연발화성_물질", "자연발화성_고체"),
    "pyrgas": (PHYS, "자연발화성_물질", "자연발화성_가스"),
    "selfh":  (PHYS, "자기발열성_물질", ""),
    "water":  (PHYS, "물반응성_물질", ""),
    "perox":  (PHYS, "유기과산화물", ""),
    "metcor": (PHYS, "금속부식성_물질", ""),
    "desen":  (PHYS, "둔감화된_폭발성_물질", ""),
    "unstab": (PHYS, "화학적_불안정성_가스", ""),
    "at_o":   (HEALTH, "급성독성", "급성독성_경구"),
    "at_d":   (HEALTH, "급성독성", "급성독성_경피"),
    "at_i":   (HEALTH, "급성독성", "급성독성_흡입"),
    "at":     (HEALTH, "급성독성", ""),
    "skin":   (HEALTH, "피부_부식성_자극성", ""),
    "eye":    (HEALTH, "심한_눈_손상_눈_자극성", ""),
    "resp":   (HEALTH, "호흡기_또는_피부_과민성", "호흡기_과민성"),
    "sens":   (HEALTH, "호흡기_또는_피부_과민성", "피부_과민성"),
    "muta":   (HEALTH, "생식세포_변이원성", ""),
    "carc":   (HEALTH, "발암성", ""),
    "repr":   (HEALTH, "생식독성", ""),
    "lact":   (HEALTH, "생식독성", "수유독성"),
    "se":     (HEALTH, "특정표적장기_독성", "특정표적장기독성_1회노출"),
    "re":     (HEALTH, "특정표적장기_독성", "특정표적장기독성_반복노출"),
    "asp":    (HEALTH, "흡인_유해성", ""),
    "aqa":    (ENV, "수생환경유해성", "급성"),
    "aqc":    (ENV, "수생환경유해성", "만성"),
    "ozone":  (ENV, "오존층_유해성", ""),
    "edhh":   (EU_NEW, "내분비계_장애(인체)", ""),
    "edenv":  (EU_NEW, "내분비계_장애(환경)", ""),
    "pbt":    (EU_NEW, "PBT·vPvB", ""),
    "pmt":    (EU_NEW, "PMT·vPvM", ""),
}
ITEM_ORDER = list(ITEMS)

# H코드 → (항목, 기본 구분). 구분이 H코드만으로 정해지지 않는 것(1A/1B 등)은 본문에서 읽는다.
H_MAP = {
    "H200": ("expl", ""), "H201": ("expl", "1.1"), "H202": ("expl", "1.2"), "H203": ("expl", "1.3"),
    "H204": ("expl", "1.4"), "H205": ("expl", "1.5"), "H206": ("desen", "1"), "H207": ("desen", ""),
    "H208": ("desen", "4"), "H209": ("expl", ""), "H210": ("expl", ""), "H211": ("expl", ""),
    "H220": ("fgas", "1"), "H221": ("fgas", "2"), "H222": ("aero", "1"), "H223": ("aero", "2"),
    "H224": ("flliq", "1"), "H225": ("flliq", "2"), "H226": ("flliq", "3"), "H227": ("flliq", "4"),
    "H228": ("flsol", ""), "H229": ("aero", ""), "H230": ("unstab", "A"), "H231": ("unstab", "B"),
    "H232": ("pyrgas", "1"), "H240": ("selfr", ""), "H241": ("selfr", ""), "H242": ("selfr", ""),
    "H250": ("pyrliq", "1"), "H251": ("selfh", "1"), "H252": ("selfh", "2"),
    "H260": ("water", "1"), "H261": ("water", ""), "H270": ("oxgas", "1"),
    "H271": ("oxliq", "1"), "H272": ("oxliq", ""), "H280": ("press", ""), "H281": ("press", ""),
    "H290": ("metcor", "1"),
    "H300": ("at_o", ""), "H301": ("at_o", "3"), "H302": ("at_o", "4"), "H303": ("at_o", "5"),
    "H304": ("asp", "1"), "H305": ("asp", "2"),
    "H310": ("at_d", ""), "H311": ("at_d", "3"), "H312": ("at_d", "4"), "H313": ("at_d", "5"),
    "H314": ("skin", "1"), "H315": ("skin", "2"), "H316": ("skin", "3"),
    "H317": ("sens", "1"), "H318": ("eye", "1"), "H319": ("eye", "2"), "H320": ("eye", "2B"),
    "H330": ("at_i", ""), "H331": ("at_i", "3"), "H332": ("at_i", "4"), "H333": ("at_i", "5"),
    "H334": ("resp", "1"), "H335": ("se", "3"), "H336": ("se", "3"),
    "H340": ("muta", "1"), "H341": ("muta", "2"), "H350": ("carc", "1"), "H351": ("carc", "2"),
    "H360": ("repr", "1"), "H361": ("repr", "2"), "H362": ("lact", "수유독성"),
    "H370": ("se", "1"), "H371": ("se", "2"), "H372": ("re", "1"), "H373": ("re", "2"),
    "H400": ("aqa", "1"), "H401": ("aqa", "2"), "H402": ("aqa", "3"),
    "H410": ("aqc", "1"), "H411": ("aqc", "2"), "H412": ("aqc", "3"), "H413": ("aqc", "4"),
    "H420": ("ozone", "1"), "H59": ("ozone", "1"),
    "EUH380": ("edhh", "1"), "EUH381": ("edhh", "2"), "EUH430": ("edenv", "1"), "EUH431": ("edenv", "2"),
    "EUH440": ("pbt", "PBT"), "EUH441": ("pbt", "vPvB"), "EUH450": ("pmt", "PMT"), "EUH451": ("pmt", "vPvM"),
}

# CLP 약어(ECHA·덴마크) → 항목. 긴 것부터 맞춘다.
ABBR = [
    ("Aquatic Chronic", "aqc"), ("Aquatic Acute", "aqa"), ("Desen. Expl.", "desen"), ("Water-react.", "water"),
    ("Self-react.", "selfr"), ("Self-heat.", "selfh"), ("Org. Perox.", "perox"), ("Met. Corr.", "metcor"),
    ("Press. Gas", "press"), ("Flam. Liq.", "flliq"), ("Flam. Sol.", "flsol"), ("Flam. Gas", "fgas"),
    ("Pyr. Liq.", "pyrliq"), ("Pyr. Sol.", "pyrsol"), ("Pyr. Gas", "pyrgas"), ("Ox. Liq.", "oxliq"),
    ("Ox. Sol.", "oxsol"), ("Ox. Gas", "oxgas"), ("Aerosol", "aero"), ("Expl.", "expl"),
    ("Acute Tox.", "at"), ("Skin Corr.", "skin"), ("Skin Irrit.", "skin"), ("Eye Dam.", "eye"),
    ("Eye Irrit.", "eye"), ("Resp. Sens.", "resp"), ("Skin Sens.", "sens"), ("Muta.", "muta"),
    ("Carc.", "carc"), ("Repr.", "repr"), ("Lact.", "lact"), ("STOT SE", "se"), ("STOT RE", "re"),
    ("Asp. Tox.", "asp"), ("Ozone", "ozone"), ("ED HH", "edhh"), ("ED ENV", "edenv"),
    ("vPvB", "pbt"), ("PBT", "pbt"), ("vPvM", "pmt"), ("PMT", "pmt"),
]

# 국내 고시(화학물질 분류·표시 기준) 절 번호 → 항목
KR_SECTION = {
    "2.1": "expl", "2.2": "fgas", "2.3": "aero", "2.4": "oxgas", "2.5": "press", "2.6": "flliq",
    "2.7": "flsol", "2.8": "selfr", "2.9": "pyrliq", "2.10": "pyrsol", "2.11": "selfh", "2.12": "water",
    "2.13": "oxliq", "2.14": "oxsol", "2.15": "perox", "2.16": "metcor", "2.17": "desen",
    "3.1": "at", "3.2": "skin", "3.3": "eye", "3.4": "sens", "3.5": "muta", "3.6": "carc",
    "3.7": "repr", "3.8": "se", "3.9": "re", "3.10": "asp", "4.1": "aqa", "4.2": "ozone",
}

# 정리표의 DB 열(순서대로). 원래 행의 탭·항목으로 어느 열인지 정한다.
DB_EU_CLH = "EU CLP 조화분류 (ECHA CHEM)"
DB_EU_NOT = "EU CLP 신고분류 (ECHA CHEM)"
DB_KR_REV = "기후부 유해성심사 고시"
DB_KREACH = "K-REACH 신고·등록"
DB_HCIS   = "호주 HCIS"
DB_DK     = "덴마크 CLP"
DB_KOSHA  = "안전보건공단 MSDS"
DB_NITE   = "일본 NITE 통합 GHS"
DB_IARC   = "IARC"
DB_NTP    = "US NTP RoC"
DB_ORDER = [DB_KR_REV, DB_KREACH, DB_KOSHA, DB_EU_CLH, DB_EU_NOT, DB_HCIS, DB_DK, DB_NITE, DB_IARC, DB_NTP]

H_RE = re.compile(r"\b(EUH\d{3}|H\d{3})([A-Za-z]{0,2})\b")


def _grade_text(g: str) -> str:
    g = re.sub(r"\s+", " ", (g or "").strip())
    if re.fullmatch(r"[0-9][a-cA-C]?", g):
        g = g.upper()
    return f"구분 {g}" if g else ""


def _item_from_h(h: str, suffix: str, text: str):
    """H코드 → (항목키, 구분 문자열). 본문의 구분 표기를 우선한다."""
    key, default = H_MAP.get(h, (None, ""))
    if not key:
        return None, ""
    m = (re.search(r"category\s*([0-9][A-C]?|[A-G]\b)", text, re.I)
         or re.search(r"구분\s*([0-9][A-C]?|[A-G]\b)", text)
         or re.search(r"(?:^|\s|/)\s*([1-5][A-C]?)\s*(?:/|·|$)", text))
    g = m.group(1) if m else default
    # 같은 H코드라도 CLP 약어가 다른 경우(H240~H242: 자기반응성/유기과산화물, H228: 고체 …)
    if h in ("H240", "H241", "H242") and re.search(r"Org\. Perox|유기과산화|organic peroxide", text, re.I):
        key = "perox"
    if h == "H250" and re.search(r"Pyr\. Sol|고체|solid", text, re.I):
        key = "pyrsol"
    if h == "H272" and re.search(r"Ox\. Sol|고체|solid", text, re.I):
        key = "oxsol"
    if h == "H200":
        return key, "불안정한 폭발성 물질"
    if h == "H261" and not g:
        g = "2"
    return key, _grade(key, g)


def _grade(key: str, g: str) -> str:
    if key == "aqa":
        return f"급성 {g}".strip()
    if key == "aqc":
        return f"만성 {g}".strip()
    if key in ("lact",) or g in ("PBT", "vPvB", "PMT", "vPvM", "수유독성"):
        return g
    return _grade_text(g)


GAS_KIND = {"Comp.": "압축가스", "Liq.": "액화가스", "Ref. Liq.": "냉동액화가스", "Diss.": "용해가스"}


def _from_abbr(text: str):
    """'Carc. 1B', 'Acute Tox. 4 *', 'Aquatic Chronic 2' → (항목키, 구분)."""
    t = text.strip()
    if t.startswith("Press. Gas"):
        m = re.search(r"\(([^)]+)\)", t)
        return "press", GAS_KIND.get(m.group(1).strip(), m.group(1)) if m else ""
    if t.startswith("Unst. Expl."):
        return "expl", "불안정한 폭발성 물질"
    for ab, key in ABBR:
        if t.startswith(ab):
            rest = t[len(ab):].strip()
            m = re.match(r"([0-9][A-C]?|[A-G])\b", rest)
            g = m.group(1) if m else ""
            hm = H_RE.search(t)
            if key == "at" and hm:          # 급성독성 경로는 H코드에서
                key = H_MAP.get(hm.group(1), (key,))[0] or key
            return key, _grade(key, g)
    return None, ""


KR_NAMES = [
    ("오존층", "ozone"), ("급성 수생환경", "aqa"), ("만성 수생환경", "aqc"),
    ("수생환경 유해성 급성", "aqa"), ("수생환경 유해성 만성", "aqc"),
    ("급성독성(경구)", "at_o"), ("급성독성(경피)", "at_d"), ("급성독성(흡입", "at_i"),
    ("급성 독성(경구)", "at_o"), ("급성 독성(경피)", "at_d"), ("급성 독성(흡입", "at_i"),
    ("피부 부식성/피부 자극성", "skin"), ("심한 눈 손상성", "eye"),
    ("특정표적장기 독성(1회", "se"), ("특정표적장기 독성(반복", "re"),
    ("특정 표적장기 독성(1회", "se"), ("특정 표적장기 독성(반복", "re"),
    ("자기발열성", "selfh"), ("자연발화성 액체", "pyrliq"), ("자연발화성 고체", "pyrsol"),
    ("물반응성", "water"), ("둔감화된 폭발성", "desen"), ("에어로졸", "aero"), ("수생환경 유해성-급성", "aqa"), ("수생환경 유해성-만성", "aqc"), ("수생환경", "aqa"),
    ("급성 독성-경구", "at_o"), ("급성독성-경구", "at_o"), ("급성 독성-경피", "at_d"), ("급성독성-경피", "at_d"),
    ("급성 독성-흡입", "at_i"), ("급성독성-흡입", "at_i"), ("급성", "at"),
    ("피부 부식성", "skin"), ("심한 눈", "eye"), ("호흡기 과민성", "resp"), ("피부 과민성", "sens"),
    ("생식세포", "muta"), ("발암성", "carc"), ("수유", "lact"), ("생식독성", "repr"),
    ("1회 노출", "se"), ("반복 노출", "re"), ("흡인", "asp"),
    ("둔감화", "desen"), ("폭발성", "expl"), ("인화성 가스", "fgas"), ("에어로졸", "aero"),
    ("인화성 액체", "flliq"), ("인화성 고체", "flsol"), ("산화성 가스", "oxgas"), ("산화성 액체", "oxliq"),
    ("산화성 고체", "oxsol"), ("고압가스", "press"), ("자기반응성", "selfr"), ("자연발화성 액체", "pyrliq"),
    ("자연발화성 고체", "pyrsol"), ("자기발열성", "selfh"), ("물반응성", "water"), ("유기과산화물", "perox"),
    ("금속부식성", "metcor"),
]


def _from_korean(text: str):
    """K-REACH '급성 독성-경구 / 분류되지 않음 / ' · '인화성 액체 / 2 / H225'"""
    parts = [p.strip() for p in text.split(" / ")]
    name = parts[0] if parts else ""
    key = next((k for n, k in KR_NAMES if n in name), None)
    if not key:
        return None, ""
    g = parts[1] if len(parts) > 1 else ""
    if "분류되지 않음" in g or "분류 안 됨" in g:
        return key, "분류되지 않음"
    if "자료없음" in g.replace(" ", "") or "분류불가" in g.replace(" ", ""):
        return key, g
    g = re.sub(r"^구분\s*", "", g)
    return key, _grade(key, g)


def _entry(db, key, grade, url, h="", raw=""):
    cat, item, detail = ITEMS[key]
    return {"category": cat, "item": item, "detail": detail, "grade": grade,
            "h_code": h, "db": db, "url": url or "", "raw": raw, "_k": key}


def _parse_h_line(db, content, url):
    """'Carc. 1A · H350 · …' / 'Carcinogenicity - category 1A · H350 · …' / '인화성 액체 / 2 / H225'"""
    hm = H_RE.search(content)
    if hm:
        key, grade = _item_from_h(hm.group(1), hm.group(2), content)
        k2, g2 = _from_abbr(content)          # 'Acute Tox. 2 (Inhalation)' 처럼 약어에 구분이 있으면 그걸 쓴다
        if not key:
            key, grade = k2, g2
        elif k2 and re.fullmatch(r"(구분|급성|만성) ([0-9][A-C]?|[A-G])", g2 or ""):
            grade = _grade(key, g2.split()[-1])
        elif k2 == "press" and g2:
            grade = g2
        if key:
            return _entry(db, key, grade, url, hm.group(1) + hm.group(2), content)
    key, grade = _from_abbr(content)
    if not key:
        key, grade = _from_korean(content)
    if key:
        return _entry(db, key, grade, url, "", content)
    return None


def _parse_kv(db, content, url):
    """'발암성 : 구분1A' / '수생환경 유해성 만성 : 구분 3' (KOSHA·NITE 표기)"""
    name, sep, grade = content.rpartition(" : ")
    if not sep:
        return None
    key = next((k for n, k in KR_NAMES if n in name), None)
    if not key:
        return None
    g = re.sub(r"^구분\s*", "", grade.strip())
    if key == "at" and "흡입" in name:
        key = "at_i"
    return _entry(db, key, _grade(key, g) if re.match(r"^[0-9]", g) else g, url, "", content)


def _parse_korean_review(content, url):
    """유해성심사 결과 본문의 '- 급성독성-경구(3.1) 구분 4' 줄들."""
    out = []
    for line in content.splitlines():
        m = re.search(r"-\s*([^()\n]+?)\s*\((\d\.\d{1,2})\)\s*(?:급성|만성)?\s*(?:구분\s*([0-9][A-C]?|[A-G]))?", line)
        if not m:
            continue
        name, sec, g = m.group(1), m.group(2), (m.group(3) or "")
        key = KR_SECTION.get(sec)
        if not key:
            continue
        if key == "at":
            key = "at_o" if "경구" in name else "at_d" if "경피" in name else "at_i" if "흡입" in name else "at"
        if key == "sens" and "호흡기" in name:
            key = "resp"
        if key == "aqa" and "만성" in line:
            key = "aqc"
        if key == "repr" and "수유" in name:
            key = "lact"
        out.append(_entry(DB_KR_REV, key, _grade(key, g), url, "", line.strip(" -")))
    return out


def _dk_items(content):
    try:
        d = ast.literal_eval(content)
        return d.get("classification") or []
    except Exception:
        return re.findall(r"'([A-Z][^']*\d[A-C]?[^']*)'", content)


NTP_GRADE = {"Known": "K (인체 발암물질)", "Reasonably": "R (발암 추정)"}


def classification(rows: list) -> list:
    out = []
    for r in rows:
        tab, item, c, url = r.get("tab"), r.get("item", ""), r.get("content") or "", r.get("url", "")
        if r.get("result") in ("없음", "미검색", "조회 실패") or not c:
            continue
        if tab == "ECHA CHEM" and item.startswith("조화분류"):
            e = _parse_h_line(DB_EU_CLH, c, url); e and out.append(e)
        elif tab == "ECHA CHEM" and item.startswith("산업계"):
            e = _parse_h_line(DB_EU_NOT, c, url); e and out.append(e)
        elif tab == "호주 HCIS":
            e = _parse_h_line(DB_HCIS, c, url); e and out.append(e)
        elif tab == "KREACH" and "유해성분류" in item:
            e = _parse_h_line(DB_KREACH, c, url); e and out.append(e)
        elif tab == "KOSHA" and item == "GHS 분류":
            e = _parse_kv(DB_KOSHA, c, url); e and out.append(e)
        elif tab == "일본 NITE" and item == "통합 GHS 분류":
            e = _parse_kv(DB_NITE, c, url); e and out.append(e)
        elif tab == "국내고시" and item == "유해성심사":
            out.extend(_parse_korean_review(c, url or "https://kreach.mcee.go.kr/"))
        elif tab == "덴마크 CLP":
            for t in _dk_items(c):
                k, g = _from_abbr(t)
                if k:
                    out.append(_entry(DB_DK, k, g, url, "", t))
        elif tab == "IARC":
            m = re.match(r"Group\s+([0-9][AB]?)\b", c)
            if m:
                out.append(_entry(DB_IARC, "carc", f"Group {m.group(1)}", url, "", c))
        elif tab == "US NTP":
            g = next((v for k, v in NTP_GRADE.items() if k in c), c)
            out.append(_entry(DB_NTP, "carc", g, url, "", c))
    # 같은 DB·항목·구분 중복(ECHA 신고분류 여러 건 등) 제거
    seen, uniq = set(), []
    for e in out:
        k = (e["db"], e["_k"], e["grade"], e["h_code"][:4])
        if k not in seen:
            seen.add(k); uniq.append(e)
    return uniq


def matrix(entries: list) -> dict:
    """화면·엑셀용 표: 행 = (구분, 항목, 세부), 열 = DB."""
    cols = [db for db in DB_ORDER if any(e["db"] == db for e in entries)]
    rowmap = {}
    for e in entries:
        rk = (e["_k"],)
        row = rowmap.setdefault(rk, {"category": e["category"], "item": e["item"], "detail": e["detail"],
                                     "cells": {}})
        cell = row["cells"].setdefault(e["db"], [])
        label = e["grade"] or "해당"
        if label not in cell:
            cell.append(label)
        # 같은 칸의 원문(H코드·CLP 약어·고시 원문)을 함께 들고 간다 — 화면에서 정리값 밑에 보여 준다.
        det = row.setdefault("raws", {}).setdefault(e["db"], [])
        txt = (e.get("raw") or "").strip()
        if txt and txt not in det:
            det.append(txt)
        if e.get("h_code") and e["h_code"] not in row.setdefault("h_codes", []):
            row["h_codes"].append(e["h_code"])
    rows = sorted(rowmap.items(), key=lambda kv: ITEM_ORDER.index(kv[0][0]))
    return {"columns": cols, "rows": [v for _, v in rows],
            "urls": {e["db"]: e["url"] for e in entries if e["url"]}}


# ── 시험값 ───────────────────────────────────────────────────────
SPECIES = {"rat": "랫드", "mouse": "마우스", "mice": "마우스", "rabbit": "토끼", "guinea pig": "기니피그",
           "dog": "개", "cat": "고양이", "hamster": "햄스터", "monkey": "원숭이", "human": "사람",
           "man": "사람", "woman": "사람", "chicken": "닭", "quail": "메추라기", "bird": "조류", "frog": "개구리"}
ROUTES = {"oral": "경구", "gavage": "경구", "dermal": "경피", "skin": "경피", "ihl": "흡입", "inhalation": "흡입",
          "ip": "복강", "intraperitoneal": "복강", "iv": "정맥", "intravenous": "정맥", "sc": "피하",
          "subcutaneous": "피하", "im": "근육", "intramuscular": "근육", "eye": "안구", "unreported": "미기재",
          "parenteral": "비경구", "intratracheal": "기관내"}
TOX_EP = r"LD50|LC50|LDLo|LCLo|LD0|LC0|LD100|LC100|TDLo|TCLo|TD50|NOAEL|LOAEL|NOEL|LOEL|EC50|IC50|ED50|NOEC|LOEC|EC10|LC10"
SPECIES_RE = re.compile(r"^(guinea pig|rats?|mouse|mice|rabbits?|dogs?|cats?|hamsters?|monkeys?|humans?|man|woman|"
                        r"chickens?|quail|birds?|frogs?|pigs?|cattle|sheep|goats?|ferrets?)\b", re.I)
VAL_RE = re.compile(r"([<>≥≤~]?\s*[\d][\d.,]*(?:\s*[xX×]\s*10\s*[-+]?\d+)?(?:\s*(?:-|–|to)\s*[\d][\d.,]*)?)\s*"
                    r"((?:[a-zA-Zµ%]+)(?:\s*/\s*(?:cu m|m3|m\^3|kg bw/day|kg/day|kg|L|l|day|g)(?:\s*air)?)*)?")
DUR_RE = re.compile(r"\b(\d+(?:\.\d+)?\s*(?:-\s*\d+\s*)?(?:hr|hrs|h|hours?|min|minutes?|days?|d|wk|weeks?|months?|mo))\b", re.I)
ROUTES.update({"percutaneous": "경피", "dermally": "경피", "orally": "경구", "diet": "경구(사료)",
               "drinking water": "경구(음수)", "ihl/vapor": "흡입"})


def _species(sp: str) -> str:
    s = (sp or "").strip()
    k = s.lower().rstrip("s") if s.lower() not in ("mice", "guinea pigs") else s.lower()
    return SPECIES.get(s.lower(), SPECIES.get(k, s))


def _split_value(text: str):
    """'3306 mg/kg/24 hr /SRP: …/' → (값, 단위, 시간, 비고)"""
    m = VAL_RE.search(text)
    if not m:
        return "", "", "", text.strip()
    val, unit = re.sub(r"\s+", "", m.group(1)), (m.group(2) or "").replace(" / ", "/").strip()
    rest = text[m.end():]
    d = DUR_RE.search(rest) or DUR_RE.search(text[:m.start()])
    dur = d.group(1) if d else ""
    note = re.sub(r"\s+", " ", re.sub(r"^[\s/]+|[\s/]+$", "", rest.replace(dur, "", 1) if dur else rest))
    note = re.sub(r"^for\b\s*/?", "", note).strip(" /")
    return val, unit, dur, note


def parse_tox(raw: str) -> dict:
    t = raw.strip()
    m = re.match(rf"^({TOX_EP})\b[\s:;,-]*(.*)$", t, re.I)
    if not m:
        return {"raw": raw, "parsed": False}
    ep, rest = m.group(1), m.group(2)
    sp = SPECIES_RE.match(rest)
    species = ""
    if sp:
        species, rest = sp.group(1), rest[sp.end():].strip()
    else:
        w = rest.split(" ", 1)
        species, rest = w[0], (w[1] if len(w) > 1 else "")
    sex = ""
    ms = re.match(r"^\(([^)]*)\)\s*", rest)
    if ms:
        sex, rest = ms.group(1), rest[ms.end():]
    route = ""
    for k in sorted(ROUTES, key=len, reverse=True):
        if rest.lower().startswith(k + " ") or rest.lower() == k:
            route, rest = ROUTES[k], rest[len(k):].strip()
            break
    val, unit, dur, note = _split_value(rest)
    if not val:
        return {"raw": raw, "parsed": False}
    return {"endpoint": ep, "species": _species(species) + (f" ({sex})" if sex else ""), "route": route,
            "value": val, "unit": unit, "duration": dur, "note": note, "raw": raw, "parsed": True}


def parse_ecotox(raw: str) -> dict:
    """'LC50; Species: …; Conditions: …; Concentration: 27 ppm for 96 hr /…/' (필드 순서는 제각각)"""
    parts = [p.strip() for p in raw.split(";")]
    ep = parts[0] if parts and re.match(r"^[A-Z][A-Za-z0-9]*$", parts[0]) else ""
    f = {}
    loose = ""
    for p in parts[1:]:
        k, sep, v = p.partition(":")
        if sep and len(k) < 20:
            f[k.strip().lower()] = v.strip()
        elif not loose and VAL_RE.search(p):            # 'diet >5900 ppm for 8 days' 처럼 이름표 없는 칸
            loose = re.sub(r"^(?:diet|oral(?: via \w+)?|dermal|dipped or soaked[^>\d]*)\s*", "", p.strip())
    species = f.get("species", "")
    conc = f.get("concentration") or f.get("conc.") or f.get("conc", "") or loose
    if not conc and species:                                # 조류 사료시험: 'Species: … oral >5,000 ppm (5 day diet)'
        mm = re.search(r"\b(oral|diet|dermal)\b\s*(.*)$", species)
        if mm:
            conc, species = mm.group(2), species[:mm.start()].strip()
    if not (ep and species and conc):
        return {"raw": raw, "parsed": False}
    species = re.sub(r"^/|/(?=\s|\()", "", species).strip()
    val, unit, dur, note = _split_value(conc)
    if not val:
        return {"raw": raw, "parsed": False}
    return {"endpoint": ep, "species": species, "value": val, "unit": unit, "duration": dur,
            "conditions": f.get("conditions", "") or note, "raw": raw, "parsed": True}


PHYS_ORDER = ["녹는점", "끓는점", "인화점", "밀도", "증기압", "용해도", "옥탄올-물 분배계수", "헨리상수", "해리상수(pKa)"]


KOSHA_TOX_RE = re.compile(r"^(?P<ep>LD50|LC50|LDLo|LCLo|EC50|ErC50|EyC50|NOEC|NOAEL|LOAEL|TDLo|IC50)\s*"
                          r"(?P<val>[<>≥≤~]?\s*[\d][\d.,]*)\s*(?P<unit>[^\s]+)?"
                          r"(?:\s*(?P<dur>\d+(?:\.\d+)?\s*(?:hr|h|d|일|시간|days?)))?"
                          r"(?:\s*(?:실험종\s*[:：]\s*)?(?P<sp>[A-Za-z][A-Za-z .]*))?(?P<rest>.*)$", re.I)
UNIT_KO = {"㎎/㎏": "mg/kg", "㎎/ℓ": "mg/L", "㎍/ℓ": "ug/L", "㎎/㎥": "mg/m3", "㎖/㎏": "mL/kg"}


def parse_kosha_value(raw: str, label: str = "") -> dict:
    """'LD50 100 ㎎/㎏ 실험종 : Rat (…)' / 'LC50 5.3 ㎎/ℓ 96 hr Oncorhynchus mykiss(…)'"""
    t = re.sub(r"\s+", " ", raw.replace("\xa0", " ")).strip()
    if not re.search(r"\d", t):          # 'LC50 > hr' 처럼 수치가 아예 없는 줄은 버린다
        return {"raw": raw, "parsed": False, "empty": True}
    pre = re.match(r"^(증기|가스|분진|미스트|고체|액체)\s+(?=[A-Z])", t)   # '증기 LC50 …'
    if pre:
        label = f"{label} {pre.group(1)}".strip()
        t = t[pre.end():]
    if not re.match(r"^[A-Za-z]{2,4}(?:50|Lo|OEC|OAEL)\b", t):
        # '생태독성(조류) : ErC50=1.76mg/L' · '어류Pimephales promelas: NOEC=0.8mg/L 32d'
        # 지표와 값 사이에 '(P, F1)' · '(모체독성)' 같은 설명이 끼어드는 경우까지 받는다.
        mm = re.search(r"\b(LD50|LC50|LDLo|LCLo|ErC50|EyC50|EC50|IC50|NOEC|NOAEL|LOAEL|TDLo)"
                       r"(?:\s*\([^)]{0,30}\))?\s*[=:]?\s*"
                       r"([<>≥≤~]?\s*[\d][\d.,]*)", t, re.I)
        if not mm:
            return {"raw": raw, "parsed": False}
        sp = re.sub(r"^[가-힣()\s]*", "", t[:mm.start()]).strip(" :().")   # 값 앞부분은 보통 시험종
        t = f"{mm.group(1)} {mm.group(2)}{t[mm.end():]}"
        if sp and not re.search(r"실험종|기타", sp):
            t += f" 실험종 : {sp}"
    t = re.sub(r"(?<=[\d])(?=[a-zA-Zµ㎎㎍])", " ", t, count=1)             # '1.76mg/L' → '1.76 mg/L'
    m = KOSHA_TOX_RE.match(t)
    if not m:
        return {"raw": raw, "parsed": False}
    unit = UNIT_KO.get(m.group("unit") or "", m.group("unit") or "")
    sp = (m.group("sp") or "").strip(" .")
    if re.fullmatch(r"(?:E[a-z]?C|LC|LD|NOEC|IC|TD)\d*", sp):   # 한 줄에 값이 여러 개일 때 끼어든 조각
        sp = ""
    if re.fullmatch(r"(?i)(bw|bw/day|day|d|hr?|kg|g|L|ℓ|m3|㎥|ppm|%|/day)", sp):   # 단위 꼬리는 시험종이 아니다
        sp = ""
    rest = (m.group("rest") or "").strip(" ()")
    if not sp:
        ms = re.search(r"\(([A-Z][a-z]+ [a-z]+)", rest)
        sp = ms.group(1) if ms else ""
    return {"endpoint": m.group("ep").upper().replace("RC50", "rC50").replace("YC50", "yC50"),
            "species": _species(sp), "route": label, "value": re.sub(r"\s+", "", m.group("val")),
            "unit": re.sub(r"\(.*$", "", unit).rstrip(","),
            "duration": (m.group("dur") or "").strip() or (re.search(r"\((\d+\s*(?:hr|HR|h|d|일|시간))\)", unit or "") or ["",""])[1],
            "note": rest[:200],
            "raw": raw, "parsed": True}


def test_values(rows: list) -> dict:
    phys, tox, eco = [], [], []
    for r in rows:
        if r.get("result") != "있음" or not r.get("content"):
            continue
        base = {"source": r.get("source", ""), "url": r.get("url", "")}
        item = r.get("item", "")
        if r.get("tab") == "KOSHA" and item.startswith(("독성시험값", "생태독성")):
            lab = (re.search(r"\((.*)\)$", item) or [None, ""])[1]
            e = {**parse_kosha_value(r["content"], lab), **base}
            if not e.pop("empty", False):
                (tox if item.startswith("독성") else eco).append(e)
            continue
        if r.get("tab") == "물리화학":
            phys.append({"item": r["item"], "value": r["content"], **base})
        elif r.get("tab") == "독성시험값" and r.get("item", "").startswith("생태"):
            eco.append({**parse_ecotox(r["content"]), **base})
        elif r.get("tab") == "독성시험값":
            tox.append({**parse_tox(r["content"]), **base})
    phys.sort(key=lambda x: PHYS_ORDER.index(x["item"]) if x["item"] in PHYS_ORDER else 99)
    return {"physchem": phys, "toxicity": tox, "ecotoxicity": eco}


def identity(rows: list) -> dict:
    g = {r["item"]: r["content"] for r in rows if r.get("tab") == "일반정보" and r.get("result") == "있음"}
    k = {r["item"]: r["content"] for r in rows if r.get("tab") == "환경공단API" and r.get("result") == "있음"}
    return {"name": g.get("물질명", ""), "name_ko": k.get("물질명(국문)", ""), "formula": g.get("화학식", ""),
            "mw": g.get("분자량", ""), "ec": g.get("EC No.", ""), "ke": k.get("KE번호", ""),
            "pubchem_cid": g.get("PubChem CID", "")}


NOHIT = ("없음", "미검색", "조회 실패")
# 분류표시 표에 이미 녹아든 탭 / 시험값 표로 가는 탭 — '그 밖의 수집 항목'에서는 뺀다.
_CLS_TABS = {"국내고시", "KREACH", "KOSHA", "ECHA CHEM", "호주 HCIS", "덴마크 CLP",
             "일본 NITE", "IARC", "US NTP"}
_TEST_TABS = {"물리화학", "독성시험값"}


def sources(rows: list, tabs: list, errors: dict) -> list:
    """소스별 등재 여부·건수·링크 한 줄 요약. 분류표시 탭 머리에 띠로 보여 준다."""
    out = []
    for key, desc in tabs:
        cur = [r for r in rows if r.get("tab") == key]
        if not cur:
            continue
        hit = [r for r in cur if r.get("result") not in NOHIT]
        url = next((r.get("url") for r in (hit or cur) if r.get("url")), "")
        failed = any(r.get("result") == "조회 실패" for r in cur)
        out.append({"tab": key, "desc": desc, "n": len(hit), "url": url,
                    "failed": failed, "error": errors.get(key, ""),
                    "state": "실패" if failed and not hit else ("있음" if hit else "없음")})
    return out


def merge_external(tv: dict, cas: str) -> dict:
    """수집 행에서 뽑은 시험값에 내장 대조 자료(ECOTOX·ECHA 등록자료)를 더한다.

    화면과 엑셀이 같은 내용을 보이도록 한 군데에 모아 둔다. 물리화학은
    PubChem·EPI Suite 가 이미 있을 수 있으므로 같은 항목은 덧붙이기만 한다.
    """
    ed = echa_dossier_lookup(cas)
    return {"physchem": _dedup(tv["physchem"] + ed["phys"]),
            "toxicity": _dedup(tv["toxicity"] + ed["tox"]),
            "ecotoxicity": _dedup(tv["ecotoxicity"] + ecotox_lookup(cas) + ed["eco"])}


def _dedup(lst: list) -> list:
    """한 소스 안에서 똑같은 줄이 겹치는 경우를 지운다.

    ECHA 등록자료는 절이 달라도 같은 대표값을 다시 싣는 때가 있다
    (예: 7.8.1 생식독성과 7.8.2 발생독성이 같은 NOAEL 을 가리킴).
    다른 소스끼리 값이 같은 것은 교차확인이 되므로 남긴다.
    """
    out, seen = [], set()
    for e in lst:
        k = (e.get("source", ""), e.get("endpoint", ""), e.get("item", ""),
             e.get("value", ""), e.get("unit", ""), e.get("species", ""),
             e.get("route", ""), e.get("duration", ""),
             e.get("note", ""), e.get("conditions", ""))
        if k in seen:
            continue
        seen.add(k)
        out.append(e)
    return out


def _ecotox_source(cas: str) -> dict:
    n = len(ecotox_lookup(cas))
    return {"tab": "US EPA ECOTOX", "desc": "생태독성 시험값(공개 전체자료 내장 대조)",
            "n": n, "url": ECOTOX_URL, "failed": False, "error": "",
            "state": "있음" if n else "없음"}


def _echad_source(cas: str) -> dict:
    d = echa_dossier_lookup(cas)
    n = len(d["phys"]) + len(d["tox"]) + len(d["eco"])
    return {"tab": "ECHA 등록자료", "desc": "REACH 등록자료 핵심값(물리화학·독성·생태독성)",
            "n": n, "url": d["url"] or "https://chem.echa.europa.eu/",
            "failed": False, "error": "", "state": "있음" if n else "없음"}


def other_rows(rows: list) -> list:
    """분류표시·시험값 어디에도 안 들어가는 나머지(등재 여부·일반정보 등)."""
    out = []
    for r in rows:
        tab = r.get("tab")
        if tab in _TEST_TABS or not r.get("content"):
            continue
        item = r.get("item", "")
        if tab in _CLS_TABS and (item in ("GHS 분류", "통합 GHS 분류", "유해성심사")
                                 or item.startswith(("조화분류", "산업계"))):
            continue
        if tab == "KOSHA" and item.startswith(("독성시험값", "생태독성")):
            continue                                   # 시험값 탭에서 보여 준다
        out.append({"tab": tab, "item": r.get("item", ""), "source": r.get("source", ""),
                    "result": r.get("result", ""), "url": r.get("url", ""),
                    "content": r.get("content", "")})
    return out


def build(cas: str) -> dict:
    d = crawl_store.get(cas)
    if not d.get("collected"):
        return {"collected": False, "cas": cas}
    rows = d.get("rows", [])
    cls = classification(rows)
    errors = d.get("errors", {})
    tv = merge_external(test_values(rows), cas)
    return {"collected": True, "cas": cas, "collected_at": d.get("collected_at", ""),
            "identity": identity(rows),
            "classification": [{k: v for k, v in e.items() if k != "_k"} for e in cls],
            "matrix": matrix(cls), "test_values": tv,
            "sources": (sources(rows, d.get("tabs", crawl_store.TABS), errors)
                        + [_ecotox_source(cas), _echad_source(cas)]),
            "other": other_rows(rows),
            "errors": errors}


# ── 엑셀 내보내기 ─────────────────────────────────────────────────
def export_xlsx(cas_list=None) -> bytes:
    """'(참고) 분류표시' 형식(물질별 행 × DB 열)과 시험값을 시트로 만든다. cas_list 가 없으면 전체."""
    import io, openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter
    data = crawl_store.load()
    keys = cas_list or sorted(k for k in data if not k.startswith("_"))
    wb = openpyxl.Workbook()
    head = Font(bold=True, color="FFFFFF"); fill = PatternFill("solid", fgColor="3B4A5A")
    wrap = Alignment(wrap_text=True, vertical="top")

    ws = wb.active; ws.title = "분류표시"
    cols = ["CAS No.", "물질명", "구분", "분류 항목", "세부"] + DB_ORDER
    ws.append(cols)
    ws2 = wb.create_sheet("분류표시(원문)")
    ws2.append(["CAS No.", "물질명", "구분", "분류 항목", "세부", "분류", "H코드", "DB", "원문", "링크"])
    ws3 = wb.create_sheet("독성시험값")
    ws3.append(["CAS No.", "물질명", "종류", "시험종", "경로", "값", "단위", "시간·조건", "원문", "출처"])
    ws4 = wb.create_sheet("생태독성시험값")
    ws4.append(["CAS No.", "물질명", "종류", "시험종", "값", "단위", "노출시간", "조건", "원문", "출처"])
    ws5 = wb.create_sheet("물리화학")
    ws5.append(["CAS No.", "물질명", "항목", "값", "출처"])

    for cas in keys:
        rec = data.get(cas)
        if not rec:
            continue
        rows = rec.get("rows", [])
        name = identity(rows)["name"]
        cls = classification(rows)
        for r in matrix(cls)["rows"]:
            ws.append([cas, name, r["category"], r["item"], r["detail"]]
                      + [", ".join(r["cells"].get(db, [])) for db in DB_ORDER])
        for e in cls:
            ws2.append([cas, name, e["category"], e["item"], e["detail"], e["grade"], e["h_code"],
                        e["db"], e["raw"], e["url"]])
        tv = merge_external(test_values(rows), cas)
        for t in tv["toxicity"]:
            ws3.append([cas, name, t.get("endpoint", ""), t.get("species", ""), t.get("route", ""),
                        t.get("value", ""), t.get("unit", ""), t.get("duration", ""), t["raw"], t["source"]])
        for t in tv["ecotoxicity"]:
            ws4.append([cas, name, t.get("endpoint", ""), t.get("species", ""), t.get("value", ""),
                        t.get("unit", ""), t.get("duration", ""), t.get("conditions", ""), t["raw"], t["source"]])
        for t in tv["physchem"]:
            ws5.append([cas, name, t["item"], t["value"], t["source"]])

    for sh in wb.worksheets:
        for c in sh[1]:
            c.font, c.fill = head, fill
        sh.freeze_panes = "C2"
        sh.auto_filter.ref = sh.dimensions
        for i, col in enumerate(sh.iter_cols(min_row=1, max_row=min(sh.max_row, 200)), 1):
            w = max((len(str(c.value or "")) for c in col), default=8)
            sh.column_dimensions[get_column_letter(i)].width = min(max(10, w * 1.1), 60)
    buf = io.BytesIO(); wb.save(buf)
    return buf.getvalue()
