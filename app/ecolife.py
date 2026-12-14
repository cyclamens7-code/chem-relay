"""초록누리(생활화학제품 안전정보, ecolife.mcee.go.kr) OPEN API 연동.

공식 매뉴얼(초록누리_OPEN_API_개발자_메뉴얼.pdf) 기준:
  · GET https://ecolife.mcee.go.kr/openapi/ServiceSvl?ServiceName=...&AuthKey=...
  · 결과는 XML  <rows><count/><resultcode/><pagenum/><pagesize/><row>…</row>…</rows>
  · PageCount 는 1~20 (넘으면 ERROR00050)

API 에는 "이 CAS 가 들어간 제품"을 찾는 기능이 없다(함유성분은 제품번호로만 조회).
그래서 scripts/ecolife_index.py 가 전체 제품·함유성분·위반제품을 미리 받아
app/data/ecolife_index.json 에 색인으로 쌓고, 여기서는 그 색인을 CAS 로 찾는다.
물질 상세정보(chmstryMttrDetail)만 CAS 로 바로 조회되므로 실시간으로 부른다.
"""
from __future__ import annotations

import json, os, pathlib, re, time
import xml.etree.ElementTree as ET

import httpx

BASE_URL = os.getenv("ECOLIFE_URL", "https://ecolife.mcee.go.kr/openapi/ServiceSvl")
SITE = "https://ecolife.mcee.go.kr"
INDEX_PATH = pathlib.Path(__file__).parent / "data" / "ecolife_index.json"
UA = {"User-Agent": "chem-relay/1.0"}

RESULT_CODES = {
    "0000": "정상",
    "ERROR00001": "서비스명이 설정되지 않음",
    "ERROR00002": "인증키가 설정되지 않음",
    "ERROR00010": "등록되지 않은 서비스명 호출",
    "ERROR00020": "서비스가 중지된 서비스 호출",
    "ERROR00030": "필수 파라미터 누락",
    "ERROR00040": "서비스 승인 이전 (초록누리에서 인증키 승인 대기 중)",
    "ERROR00050": "PageCount 는 1~20 사이",
    "ERROR99999": "정의되지 않은 기타 오류",
}


def api_key() -> str:
    return (os.getenv("ECOLIFE_API_KEY") or "").strip()


class EcolifeError(Exception):
    def __init__(self, code: str, msg: str = ""):
        self.code = code
        super().__init__(msg or RESULT_CODES.get(code, code))


def parse_xml(text: str) -> tuple[int, list[dict]]:
    """XML → (총건수, 행 목록). 결과코드가 0000 이 아니면 EcolifeError."""
    try:
        root = ET.fromstring(text.strip().encode("utf-8"))
    except ET.ParseError as e:
        raise EcolifeError("PARSE", f"XML 해석 실패: {e}")
    code = (root.findtext("resultcode") or "").strip()
    if code and code != "0000":
        raise EcolifeError(code)
    try:
        count = int((root.findtext("count") or "0").strip() or 0)
    except ValueError:
        count = 0
    rows = [{c.tag: (c.text or "").strip() for c in row} for row in root.findall("row")]
    return count, rows


def call_sync(client: httpx.Client, service: str, **params) -> tuple[int, list[dict]]:
    p = {"ServiceName": service, "AuthKey": api_key(), **{k: v for k, v in params.items() if v not in (None, "")}}
    r = client.get(BASE_URL, params=p, headers=UA, timeout=40)
    if r.status_code != 200:
        raise EcolifeError(f"HTTP{r.status_code}", f"HTTP {r.status_code}")
    return parse_xml(r.text)


async def call(client: httpx.AsyncClient, service: str, **params) -> tuple[int, list[dict]]:
    p = {"ServiceName": service, "AuthKey": api_key(), **{k: v for k, v in params.items() if v not in (None, "")}}
    r = await client.get(BASE_URL, params=p, headers=UA, timeout=30)
    if r.status_code != 200:
        raise EcolifeError(f"HTTP{r.status_code}", f"HTTP {r.status_code}")
    return parse_xml(r.text)


# ── 물질 상세정보: 매뉴얼 13.3 의 필드를 묶음별로 정리 ────────────────────────
DETAIL_GROUPS: list[tuple[str, list[tuple[str, str]]]] = [
    ("기본정보", [
        ("bi_mttrnm_kor", "물질명(국문)"), ("bi_mttrnm_eng", "물질명(영문)"),
        ("bi_similrnm_kor", "유사명(국문)"), ("bi_similrnm_eng", "유사명(영문)"),
        ("bi_cas_no", "CAS No."), ("bi_nmrtrfrmla", "분자식"),
    ]),
    ("관리번호정보", [
        ("mi_lgacychmmttr", "기존화학물질"), ("mi_toxmttr", "유독물질"), ("mi_lmttmttr", "제한물질"),
        ("mi_prhibtmttr", "금지물질"), ("mi_acdntprovsmttr", "사고대비물질"),
        ("mi_cster", "등록대상기존화학물질"), ("mi_redu_orgnicpollutnmttr", "잔류성 유기오염물질"),
        ("mi_rotcnvnmttr", "로테르담협약물질"), ("mi_un_no", "UN No."), ("mi_rtecs_no", "RTECS 번호"),
        ("mi_ec_no", "EC 번호"), ("mi_icsc_no", "ICSC 번호"),
    ]),
    ("법적 규제현황", [
        ("lrs_toxmttr", "유독물질"), ("lrs_lmttmttr", "제한물질"), ("lrs_prhibtmttr", "금지물질"),
        ("lrs_acdntprovsmttr", "사고대비물질"), ("lrs_prmisnmttr", "허가물질"),
        ("lrs_cster", "등록대상기존화학물질"), ("lrs_scodsa", "위험물안전관리법"),
        ("lrs_stscons", "특별관리대상유해물질"), ("lrs_hmmt", "관리대상유해물질"),
        ("lrs_shes", "특수건강진단물질"), ("lrs_wemswr", "작업환경측정대상물질"),
        ("lrs_swtseoe", "노출기준설정대상물질"), ("lrs_acs", "허용기준설정물질"),
        ("lrs_aps", "대기오염물질"), ("lrs_vgms", "휘발성유기화합물"), ("lrs_wp", "수질오염물질"),
        ("lrs_usarg_osha_regltn", "미국 OSHA 규정"), ("lrs_usarg_cercla_regltn", "미국 CERCLA 규정"),
        ("lrs_usarg_epcra_302_regltn", "미국 EPCRA 302"), ("lrs_usarg_epcra_304_regltn", "미국 EPCRA 304"),
        ("lrs_usarg_epcra_313_regltn", "미국 EPCRA 313"), ("lrs_usarg_cors", "로테르담협약물질"),
        ("lrs_usarg_scs", "스톡홀름협약물질"), ("lrs_usarg_mpmps", "몬트리올의정서물질"),
    ]),
    ("GHS 분류정보", [
        ("gci_pictrchrctr", "그림문자"), ("gci_sigwd", "신호어"),
        ("gci_hrmflnsriskwords", "유해위험문구"), ("gci_prcaustat_gnrl", "예방조치문구-일반"),
        ("gci_prcaustat_prevnt", "예방조치문구-예방"), ("gci_prcaustat_cntrmsr", "예방조치문구-대응"),
        ("gci_prcaustat_stre", "예방조치문구-저장"), ("gci_prcaustat_dsuse", "예방조치문구-폐기"),
    ]),
    ("노출기준", [
        ("esi_molab_twa", "노동부 TWA"), ("esi_molab_stel", "노동부 STEL"), ("esi_molab_ceiling", "노동부 CEILING"),
        ("esi_niosh_rel_twa", "NIOSH REL TWA"), ("esi_niosh_rel_stel", "NIOSH REL STEL"),
        ("esi_niosh_rel_ceil", "NIOSH REL CEIL"), ("esi_acgih_tlv_twa", "ACGIH TLV TWA"),
        ("esi_acgih_tlv_stel", "ACGIH TLV STEL"), ("esi_acgih_tlv_c", "ACGIH TLV C"),
        ("esi_osha_pel_twa", "OSHA PEL TWA"), ("esi_osha_pel_stel", "OSHA PEL STEL"), ("esi_osha_pel_c", "OSHA PEL C"),
    ]),
    ("인체유해성", [
        ("hh_eccn", "기전"), ("hh_crcng", "발암성"), ("hh_crcng_gradcl_iarc", "발암성 등급-IARC"),
        ("hh_crcng_gradcl_ntp", "발암성 등급-NTP"), ("hh_crcng_gradcl_acgih", "발암성 등급-ACGIH"),
        ("hh_crcng_gradcl_osha", "발암성 등급-OSHA"), ("hh_toxncl", "독성수치"),
        ("hh_tot_nervtox", "신경독성"), ("hh_tot_immutox", "면역독성"), ("hh_tot_olfltox", "유전독성"),
        ("hh_tot_rtor", "생식독성·기형유발성"), ("hh_tot_heighttox", "신장독성"), ("hh_tot_livtox", "간독성"),
        ("hh_tot_digtox", "소화기계독성"), ("hh_tot_carditox", "심혈관계독성"), ("hh_tot_skintox", "피부독성"),
        ("hh_tot_eyearreptox", "눈·귀·호흡기계독성"), ("hh_tot_etc", "기타"),
    ]),
    ("환경유해성·거동", [
        ("eh_acfdses_sbct_tox_fishes", "급성·아급성 독성-어류"), ("eh_acfdses_sbct_tox_aqib", "급성·아급성 독성-수생무척추동물"),
        ("eh_acfdses_sbct_tox_wp_tox", "급성·아급성 독성-수생식물"), ("eh_chrn_tox_fishes", "만성 독성-어류"),
        ("eh_chrn_tox_aqib", "만성 독성-수생무척추동물"), ("eh_chrn_tox_wp_tox", "만성 독성-수생식물"),
        ("envmot_medliv_mvmn_info", "매체간 이동 정보"), ("envmot_stayinfo", "체류정보"),
    ]),
    ("물리화학적 특성", [
        ("pcc_molwt", "분자량"), ("pcc_physicl_sttus", "물리적 상태"), ("pcc_color", "색상"),
        ("pcc_smell", "냄새"), ("pcc_smellthvl", "냄새역치"), ("pcc_tbp", "끓는점"), ("pcc_tfp", "어는점"),
        ("pcc_meltpt", "녹는점"), ("pcc_stprs", "증기압"), ("pcc_vads", "증기밀도"), ("pcc_relimp", "비중"),
        ("pcc_inhw", "인화점"), ("pcc_igpt", "발화점"), ("pcc_expllwltscope", "폭발하한"),
        ("pcc_expluplmtscope", "폭발상한"), ("pcc_cosol", "수용해도"), ("pcc_sol", "용해도"), ("pcc_ph", "pH"),
        ("pcc_octa_combb", "옥탄올/물 분배계수"), ("pcc_hncs", "헨리상수"), ("pcc_vcs", "점도"),
    ]),
    ("취급·사고대응", [
        ("ts_tsmth", "취급 및 저장방법"), ("ts_dsuse_mmt_atpn", "폐기 시 주의사항"),
        ("ar_nfpacd", "NFPA 코드"), ("ar_fire_nd_explrisk", "화재 및 폭발위험"), ("ar_digstnmth", "소화방법"),
        ("ar_digmedc_nd_eqpmn", "소화제 및 장비"), ("ar_prdcombs", "연소 생성물"), ("ar_reactwiair", "대기와의 반응성"),
        ("aci_lkgprvnbecheat", "누출방제요령"), ("aci_ctdrg_nd_eqpmn", "방제약품 및 장비"),
        ("aci_eryy_gapdstn", "초기 이격거리"), ("aci_prtectactdstn", "방호활동거리"),
        ("aci_epndpp", "노출방지 및 개인보호"), ("aci_erg_cntrmsr_manual_no", "ERG 지침 번호"),
        ("acdnt_nd_tercase", "사고 및 테러사례"),
    ]),
    ("응급조치", [
        ("em_ifnosens", "의식이 없는 경우"), ("em_consc_ntkmmt", "섭취 시"), ("em_consc_inhlmmt", "흡입 시"),
        ("em_consc_bdyexpsrmmt", "신체 노출 시"), ("em_consc_etc", "기타"), ("em_epmi", "의료기관 내 응급처치"),
        ("em_etcmatter", "기타사항"),
    ]),
    ("환경배출량·이동량", [
        ("eme_exhstbusinco", "배출업체수"), ("eme_waitdscamt", "대기배출량"), ("eme_watsystdscamt", "수계배출량"),
        ("eme_soildscamt", "토양배출량"), ("eme_dscamt", "배출량"), ("eme_slburiwt", "자가매립량"),
        ("eme_wstrsa", "폐수이동량"), ("eme_mvmn", "이동"),
    ]),
]


def group_detail(row: dict) -> list[dict]:
    out = []
    for title, fields in DETAIL_GROUPS:
        items = [{"label": lab, "value": row[k]} for k, lab in fields
                 if (row.get(k) or "").strip() and row[k].strip().lower() not in ("x", "-")]
        if items:
            out.append({"title": title, "items": items})
    return out


# ── 색인 ───────────────────────────────────────────────────────────────────
_idx: dict = {"mtime": None, "data": None, "by_cas": {}}

def norm_cas(c: str) -> str:
    return re.sub(r"\s+", "", c or "").lstrip("0")


def load_index() -> dict | None:
    try:
        m = INDEX_PATH.stat().st_mtime
    except FileNotFoundError:
        return None
    if _idx["mtime"] != m:
        data = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
        by_cas: dict[str, list[tuple[str, list]]] = {}
        for no, ings in (data.get("ingredients") or {}).items():
            for ing in ings:
                for c in re.split(r"[,;/\s]+", ing[0] or ""):
                    if re.fullmatch(r"\d{2,7}-\d{2}-\d", c):
                        by_cas.setdefault(norm_cas(c), []).append((no, ing))
        _idx.update(mtime=m, data=data, by_cas=by_cas)
    return _idx["data"]


def index_meta(data: dict | None) -> dict:
    if not data:
        return {"built": False}
    has = bool(data.get("products") or data.get("violations"))
    return {"built": has, "built_at": data.get("built_at"), "status": data.get("status"),
            "products": len(data.get("products") or {}),
            "ingredients_done": len(data.get("ingredients") or {}),
            "violations": len(data.get("violations") or {}),
            "violation_details": sum(1 for v in (data.get("violations") or {}).values() if "violt_cn" in v)}


def search_url(keyword: str) -> str:
    """초록누리 통합검색(사이트 메인에서 확인한 실제 주소). 제품 상세 주소는 공개 규칙이 없어 검색으로 연결."""
    from urllib.parse import quote
    return f"{SITE}/ecolife/search/integratedSearch?pMENU_NO=2076&keyword={quote(keyword or '')}"


def find_products(cas: str) -> tuple[list[dict], set[str]]:
    data = load_index()
    if not data:
        return [], set()
    prods = data.get("products") or {}
    out, names = [], set()
    for no, ing in _idx["by_cas"].get(norm_cas(cas), []):
        p = prods.get(no, {})
        names.update(n for n in (ing[1], ing[2]) if n)
        out.append({"no": no, "name": p.get("n") or "", "name_en": p.get("e") or "", "company": p.get("c") or "",
                    "category": p.get("a") or "", "group": p.get("g") or "", "kind": p.get("k") or "",
                    "cert_no": p.get("s") or "", "use": ing[3] if len(ing) > 3 else "",
                    "substance": ing[1] or ing[2] or "", "url": search_url(p.get("n") or p.get("e") or "")})
    out.sort(key=lambda r: (r["category"], r["name"]))
    return out, names


def _name_patterns(names: set[str]) -> list[re.Pattern]:
    pats = []
    for n in names:
        n = n.strip()
        if re.fullmatch(r"[\d\-\s.,]+", n):
            continue
        if re.search(r"[A-Za-z]", n):
            if len(n) < 3:
                continue
            pats.append(re.compile(r"(?<![A-Za-z0-9])" + re.escape(n) + r"(?![A-Za-z0-9])", re.I))
        elif len(n) >= 2:                          # 국문은 '벤젠'처럼 2자도 물질명
            pats.append(re.compile(re.escape(n)))
    return pats


def find_violations(cas: str, names: set[str], product_names: set[str]) -> list[dict]:
    """위반 내용(violt_cn)에 CAS·물질명이 나오거나, 함유 제품과 제품명이 같은 위반제품."""
    data = load_index()
    if not data:
        return []
    pats = _name_patterns(names)
    pnames = {p.strip() for p in product_names if len(p.strip()) >= 4}
    out = []
    for key, v in (data.get("violations") or {}).items():
        text = v.get("violt_cn") or ""
        why = None
        if cas and cas in text:
            why = f"위반내용에 CAS {cas}"
        else:
            for p in pats:
                m = p.search(text)
                if m:
                    why = f"위반내용에 '{m.group(0)}'"
                    break
        if not why and (v.get("prdt_nm") or "").strip() in pnames:
            why = "함유 제품과 제품명 일치"
        if why:
            out.append({**v, "key": key, "match": why})
    out.sort(key=lambda r: r.get("action_de") or "", reverse=True)
    return out


# ── 실시간 물질 상세 (하루 캐시) ─────────────────────────────────────────────
_detail_cache: dict[str, tuple[float, dict]] = {}

async def fetch_substance(client: httpx.AsyncClient, cas: str) -> dict:
    hit = _detail_cache.get(cas)
    if hit and time.time() - hit[0] < 86400:
        return hit[1]
    try:
        count, rows = await call(client, "chmstryMttrDetail", casNo=cas)
    except EcolifeError as e:
        return {"found": False, "error": str(e), "code": e.code}
    except Exception as e:
        return {"found": False, "error": f"{type(e).__name__}: {e}".rstrip(": ")[:200]}
    if not rows:
        res = {"found": False}
    else:
        row = rows[0]
        res = {"found": True, "name_ko": row.get("bi_mttrnm_kor", ""), "name_en": row.get("bi_mttrnm_eng", ""),
               "synonyms_ko": row.get("bi_similrnm_kor", ""), "synonyms_en": row.get("bi_similrnm_eng", ""),
               "groups": group_detail(row)}
    _detail_cache[cas] = (time.time(), res)
    return res


def _split_names(s: str) -> set[str]:
    return {x.strip() for x in re.split(r"[;|\n]|,\s", s or "") if x.strip()}


async def lookup(cas: str) -> dict:
    cas = (cas or "").strip()
    data = load_index()
    res = {"enabled": bool(api_key()), "cas": cas, "index": index_meta(data),
           "search_url": search_url(cas),
           "violation_url": f"{SITE}/ecolife/chemiProd/violatePrd?pMENU_NO=600"}
    if not re.fullmatch(r"\d{2,7}-\d{2}-\d", cas):
        res["reason"] = "CAS No. 로만 조회할 수 있습니다."
        return res
    if res["enabled"]:
        async with httpx.AsyncClient(follow_redirects=True) as client:
            res["substance"] = await fetch_substance(client, cas)
    else:
        res["substance"] = {"found": False, "error": "ECOLIFE_API_KEY 미설정"}
    products, names = find_products(cas)
    s = res["substance"]
    if s.get("found"):
        names |= {s.get("name_ko", ""), s.get("name_en", "")}
        names |= _split_names(s.get("synonyms_ko")) | _split_names(s.get("synonyms_en"))
    res["products"] = products
    res["violations"] = find_violations(cas, names, {p["name"] for p in products})
    return res
