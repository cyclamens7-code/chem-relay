"""초록누리(생활화학제품 안전정보, ecolife.mcee.go.kr) OPEN API — 실시간 조회 전용.

공식 매뉴얼(초록누리_OPEN_API_개발자_메뉴얼.pdf) 기준:
  · GET https://ecolife.mcee.go.kr/openapi/ServiceSvl?ServiceName=...&AuthKey=...
  · 결과는 XML  <rows><count/><resultcode/><pagenum/><pagesize/><row>…</row>…</rows>
  · PageCount 는 1~20 (넘으면 ERROR00050)

초록누리는 일괄 수집(크롤링)을 제한하므로 색인을 만들지 않고, 화면에서 요청할 때만
필요한 만큼 부른다(조회 1번에 호출 1~5회, 같은 요청은 6시간 캐시).
API 에는 "CAS → 함유 제품" 검색이 없어서, 제품은 제품명·업체명으로 찾고
제품을 열 때 함유성분을 불러와 지금 보고 있는 물질이 들었는지 표시한다.
"""
from __future__ import annotations

import asyncio, os, re, time
import xml.etree.ElementTree as ET

import httpx

BASE_URL = os.getenv("ECOLIFE_URL", "https://ecolife.mcee.go.kr/openapi/ServiceSvl")
SITE = "https://ecolife.mcee.go.kr"
UA = {"User-Agent": "chem-relay/1.0"}

RESULT_CODES = {
    "0000": "정상",
    "ERROR00001": "서비스명이 설정되지 않음",
    "ERROR00002": "인증키가 설정되지 않음",
    "ERROR00010": "등록되지 않은 서비스명 호출",
    "ERROR00020": "서비스가 중지된 서비스 호출",
    "ERROR00030": "필수 파라미터 누락",
    "ERROR00040": "서비스 승인 이전 — 초록누리 신청정보의 승인 상태·신청항목·등록 IP 를 확인하세요",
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


# ── 공통 ───────────────────────────────────────────────────────────────────
_cache: dict[tuple, tuple[float, object]] = {}
CACHE_SEC = 6 * 3600


async def cached_call(service: str, **params) -> tuple[int, list[dict]]:
    key = (service, tuple(sorted((k, str(v)) for k, v in params.items() if v not in (None, ""))))
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_SEC:
        return hit[1]
    async with httpx.AsyncClient(follow_redirects=True) as client:
        res = await call(client, service, **params)
    if len(_cache) > 2000:
        _cache.clear()
    _cache[key] = (time.time(), res)
    return res


def err(e: Exception) -> dict:
    if isinstance(e, EcolifeError):
        return {"error": str(e), "code": e.code}
    return {"error": f"{type(e).__name__}: {e}".rstrip(": ")[:200]}


def search_url(keyword: str) -> str:
    from urllib.parse import quote
    return f"{SITE}/ecolife/search/integratedSearch?pMENU_NO=2076&keyword={quote(keyword or '')}"


VIOLATION_PAGE = f"{SITE}/ecolife/chemiProd/violatePrd?pMENU_NO=600"
CAS_RE = re.compile(r"^\d{2,7}-\d{2}-\d$")


def _need_key() -> dict | None:
    return None if api_key() else {"error": "ECOLIFE_API_KEY 미설정", "code": "NOKEY"}


# ── 1) 물질정보 (CAS) ───────────────────────────────────────────────────────
def _split_names(s: str) -> list[str]:
    return [x.strip() for x in re.split(r"[;|\n]|,\s", s or "") if x.strip()]


async def substance(cas: str) -> dict:
    cas = (cas or "").strip()
    res = {"enabled": bool(api_key()), "cas": cas, "search_url": search_url(cas), "violation_url": VIOLATION_PAGE}
    if not CAS_RE.match(cas):
        return {**res, "found": False, "reason": "CAS No. 로만 조회할 수 있습니다."}
    if (e := _need_key()):
        return {**res, "found": False, **e}
    try:
        _, rows = await cached_call("chmstryMttrDetail", casNo=cas)
    except Exception as e:
        return {**res, "found": False, **err(e)}
    if not rows:
        return {**res, "found": False}
    row = rows[0]
    names = [row.get("bi_mttrnm_kor", ""), row.get("bi_mttrnm_eng", "")]
    names += _split_names(row.get("bi_similrnm_kor")) + _split_names(row.get("bi_similrnm_eng"))
    return {**res, "found": True, "name_ko": row.get("bi_mttrnm_kor", ""), "name_en": row.get("bi_mttrnm_eng", ""),
            "names": [n for n in dict.fromkeys(names) if n], "groups": group_detail(row)}


# ── 2) 제품 검색 (제품명·업체명) ────────────────────────────────────────────
#   chm  : 생활화학제품(위해우려제품, 제품군 01)   — 함유성분 목록 API 있음
#   full : 전성분공개제품                          — 함유성분 목록 API 있음
#   dclr : 신고대상 안전확인대상 생활화학제품      — 상세에 주요물질·보존제 등
#   aprv : 승인대상 안전확인대상 생활화학제품      — 상세에 함유물질 주성분·부성분
SOURCES = {"chm": "생활화학제품", "full": "전성분공개제품", "dclr": "안전확인대상(신고)", "aprv": "안전확인대상(승인)"}


async def search_products(q: str, field: str = "name", page: int = 1) -> dict:
    q = (q or "").strip()
    if len(q) < 2:
        return {"error": "검색어를 2자 이상 입력하세요.", "code": "SHORT"}
    if (e := _need_key()):
        return e
    pg = {"PageCount": "20", "PageNum": str(max(1, page))}
    jobs = {}
    if field == "company":
        jobs["dclr"] = cached_call("slfsfcfst02List", compNm=q, **pg)
        jobs["aprv"] = cached_call("slfsfcfst03List", compNm=q, **pg)
    else:
        jobs["chm"] = cached_call("chmstryProductList", prdtarmCd="01", prdtnmKor=q, **pg)
        jobs["full"] = cached_call("irdntChmstryProductList", prdtnmKor=q, **pg)
        jobs["dclr"] = cached_call("slfsfcfst02List", prdtNm=q, **pg)
        jobs["aprv"] = cached_call("slfsfcfst03List", prdtNm=q, **pg)
    results = await asyncio.gather(*jobs.values(), return_exceptions=True)
    out = {"q": q, "field": field, "page": page, "groups": []}
    for src, r in zip(jobs, results):
        g = {"source": src, "label": SOURCES[src]}
        if isinstance(r, Exception):
            g.update(err(r)); g["items"] = []; g["count"] = 0
        else:
            count, rows = r
            g["count"] = count
            g["items"] = [_product_item(src, x) for x in rows]
        out["groups"].append(g)
    return out


def _product_item(src: str, r: dict) -> dict:
    if src in ("chm", "full"):
        return {"source": src, "id": r.get("prdt_mstr_no", ""), "cd": r.get("prdtarm_cd", ""),
                "name": r.get("prdtnm_kor") or r.get("prdtnm_eng", ""), "name_en": r.get("prdtnm_eng", ""),
                "company": r.get("prdtn_incme_cmpnynm", ""), "category": r.get("prdtarm", ""),
                "kind": r.get("knd", ""), "cert_no": r.get("slfsfcfst_no", "")}
    if src == "dclr":
        return {"source": src, "id": r.get("mst_id", ""), "id2": r.get("est_no", ""), "name": r.get("prdt_nm", ""),
                "company": r.get("comp_nm", ""), "category": r.get("item", ""), "cert_no": r.get("slfsfcfst_no", ""),
                "date": r.get("reg_date", "")}
    return {"source": src, "id": r.get("prdt_no", ""), "name": r.get("prdt_nm", ""), "company": r.get("comp_nm", ""),
            "category": r.get("item", ""), "cert_no": r.get("slfsfcfst_no", ""), "date": r.get("reg_date", ""),
            "open": r.get("open_yn", "")}


def _kv(row: dict, fields: list[tuple[str, str]]) -> list[dict]:
    return [{"label": lab, "value": row[k]} for k, lab in fields if (row.get(k) or "").strip()]


async def product_detail(src: str, pid: str, id2: str = "", cd: str = "") -> dict:
    if (e := _need_key()):
        return e
    try:
        if src in ("chm", "full"):
            info, ings = await asyncio.gather(
                cached_call("chmstryProductDetail", prdtMstrNo=pid, prdtarmCd=cd or "01"),
                _all_ingredients(pid), return_exceptions=True)
            out = {"source": src, "id": pid}
            if isinstance(info, Exception):
                out["info_error"] = err(info)["error"]; out["info"] = []
            else:
                row = info[1][0] if info[1] else {}
                out["info"] = _kv(row, [("prdtnm_kor", "제품명"), ("prdtnm_eng", "제품명(영문)"),
                    ("prdtarm_middlcl_nm", "제품분류"), ("knd", "종류"), ("wt", "중량"),
                    ("prdtn_incme_cmpnynm", "업체명"), ("adres", "업체 주소"), ("cttpc", "업체 연락처"),
                    ("stdusewt", "표준사용량"), ("childprtcpackng_trget_no", "어린이보호포장 대상"),
                    ("slfsfcfst_no", "안전 인증 정보"), ("useuppt_atpn", "사용상 주의사항"),
                    ("barcd_info", "바코드"), ("etc_info", "기타")])
                out["photo"] = row.get("prdt_photo_url", "")
            if isinstance(ings, Exception):
                out["ingredients_error"] = err(ings)["error"]; out["ingredients"] = []
            else:
                out["ingredients"] = [{"cas": r.get("cas_no", ""), "name_ko": r.get("bi_mttrnm_kor", ""),
                                       "name_en": r.get("bi_mttrnm_eng", ""), "use": r.get("chm_mttr_fnc", ""),
                                       "h": r.get("gci_hrmflnsriskwords", "")} for r in ings]
            return out
        if src == "dclr":
            _, rows = await cached_call("slfsfcfst02Detail", mstId=pid, estNo=id2)
            row = rows[0] if rows else {}
            return {"source": src, "id": pid, "info": _kv(row, [
                ("prdt_nm", "제품명"), ("slfsfcfst_no", "신고번호"), ("upper_item", "품목군"), ("item", "품목"),
                ("prdt_type", "대표/파생"), ("issu_date", "신고증명서 발급일"), ("expr_date", "시험성적서 만료일"),
                ("inspct_org", "시험검사기관"), ("safe_sd", "검사기준"), ("df", "제형"), ("propos", "용도"),
                ("wt_bulk", "중량/용량"), ("kid_prt_pkg", "어린이보호포장 대상"), ("usmtd", "사용방법"),
                ("us_atnrpt", "사용상 주의사항"), ("frsaid", "응급처치"), ("mf_icm", "제조/수입"),
                ("mf_nation", "제조국"), ("comp_nm", "제조업체"), ("in_comp_nm", "수입업체"), ("odm_comp_nm", "판매업체")]),
                "substances": _kv(row, [("sum1", "주요물질"), ("sum2", "보존제"), ("sum3", "알레르기반응가능물질"),
                                        ("sum4", "계면활성제"), ("sum6", "형광증백제"), ("sum5", "기타물질")])}
        if src == "aprv":
            _, rows = await cached_call("slfsfcfst03Detail", prdtNo=pid)
            row = rows[0] if rows else {}
            return {"source": src, "id": pid, "info": _kv(row, [
                ("prdt_nm", "제품명"), ("slfsfcfst_no", "승인번호"), ("cns_date", "승인일자"), ("sts", "승인상태"),
                ("item", "품목"), ("df", "제형"), ("sttus", "성상"), ("pkg_unt", "포장단위"), ("eff_prd", "유통기한"),
                ("mf_icm", "제조/수입"), ("comp_nm", "업체명"), ("item_seq", "허가번호(식약처)"),
                ("permit_date", "허가일자(식약처)")]),
                "substances": _kv(row, [("mttr_data", "함유물질 주성분"), ("mttr_sub_data", "함유물질 부성분")])}
    except Exception as e:
        return {"source": src, "id": pid, **err(e)}
    return {"error": "알 수 없는 제품 구분", "code": "SRC"}


async def _all_ingredients(pid: str, max_pages: int = 5) -> list[dict]:
    rows, page = [], 1
    while page <= max_pages:
        count, part = await cached_call("chmstryProductCntnIrdntList", prdtMstrNo=pid,
                                        PageCount="20", PageNum=str(page))
        rows += part
        if not part or page * 20 >= count:
            break
        page += 1
    return rows


# ── 3) 위반제품 검색 (제품명) ───────────────────────────────────────────────
VIOLATION_CODES = {"07": "국내위반제품", "08": "해외위반제품"}


async def search_violations(q: str, page: int = 1) -> dict:
    q = (q or "").strip()
    if (e := _need_key()):
        return e
    pg = {"PageCount": "20", "PageNum": str(max(1, page))}
    codes = list(VIOLATION_CODES)
    results = await asyncio.gather(*[cached_call("violtProductList", prdtarmCd=cd, prdtnmKor=q, **pg) for cd in codes],
                                   return_exceptions=True)
    out = {"q": q, "page": page, "groups": []}
    for cd, r in zip(codes, results):
        g = {"cd": cd, "label": VIOLATION_CODES[cd]}
        if isinstance(r, Exception):
            g.update(err(r)); g["items"] = []; g["count"] = 0
        else:
            g["count"], rows = r
            g["items"] = [{"cd": cd, "id": x.get("prdt_mstr_no", ""), "name": x.get("prdt_nm", ""),
                           "model": x.get("modl_nm", ""), "category": x.get("prdtarm", ""),
                           "company": x.get("mnfctur_nm", ""), "origin": x.get("origin_instt", ""),
                           "date": x.get("action_de", "")} for x in rows]
        out["groups"].append(g)
    return out


async def violation_detail(cd: str, pid: str) -> dict:
    if (e := _need_key()):
        return e
    try:
        _, rows = await cached_call("violtProductDetail", prdtMstrNo=pid, prdtarmCd=cd)
    except Exception as e:
        return err(e)
    row = rows[0] if rows else {}
    return {"cd": cd, "id": pid, "violation": row.get("violt_cn", ""), "action": row.get("action_cn", ""),
            "info": _kv(row, [("prdt_nm", "제품명"), ("modl_nm", "모델명"), ("prdtarm", "제품분류"),
                              ("mnfctur_nm", "업체명"), ("mnfctur_addr", "업체주소"), ("prdtn_mnfctur", "생산지"),
                              ("act_org", "처분권자"), ("action_cn", "조치"), ("action_de", "조치일자"),
                              ("origin_instt", "관련법령 및 출처")]),
            "photos": [u for u in (row.get("prdt_photo_url") or "").split("||") if u.strip()],
            "files": [u for u in (row.get("file_download_url") or "").split("||") if u.strip()]}
