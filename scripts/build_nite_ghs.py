"""일본 NITE 통합 GHS 분류 결과(공식 엑셀)를 app/data/nite_ghs.json 으로 만든다.

NITE 는 분류 결과를 물질별 페이지가 아니라 전체 목록 엑셀 하나로 공개한다(약 3,500 물질).
물질마다 사이트를 긁지 않고 이 파일을 받아 내장해 두고 대조한다(국내 고시 파일과 같은 방식).

    .venv/bin/python scripts/build_nite_ghs.py          # 내려받아 다시 만들기
    .venv/bin/python scripts/build_nite_ghs.py 파일.xlsx  # 이미 받아 둔 파일로

분류되지 않음(区分に該当しない)·분류 불가(分類できない)·자료 없음은 저장하지 않는다.
"""
import json, pathlib, re, sys
import httpx
import openpyxl

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "app" / "data" / "nite_ghs.json"
URL = "https://www.chem-info.nite.go.jp/chem/ghs/files/list_nite_all.xlsx"
PAGE = "https://www.chem-info.nite.go.jp/chem/ghs/ghs_nite_download.html"

# 엑셀 열 이름(일본어) → 화면에 쓸 한국어 분류 항목
COLS = {
    "爆発物": "폭발성 물질", "可燃性ガス": "인화성 가스", "エアゾール": "에어로졸",
    "酸化性ガス": "산화성 가스", "高圧ガス": "고압가스", "引火性液体": "인화성 액체",
    "可燃性固体": "인화성 고체", "自己反応性化学品": "자기반응성 물질",
    "自然発火性液体": "자연발화성 액체", "自然発火性固体": "자연발화성 고체",
    "自己発熱性化学品": "자기발열성 물질", "水反応可燃性化学品": "물반응성 물질",
    "酸化性液体": "산화성 액체", "酸化性固体": "산화성 고체", "有機過酸化物": "유기과산화물",
    "金属腐食性化学品": "금속부식성 물질", "鈍性化爆発物": "둔감화된 폭발성 물질",
    "急性毒性（経口）": "급성독성(경구)", "急性毒性（経皮）": "급성독성(경피)",
    "急性毒性（吸入：ガス）": "급성독성(흡입: 가스)", "急性毒性（吸入：蒸気）": "급성독성(흡입: 증기)",
    "急性毒性（吸入：粉塵、ミスト）": "급성독성(흡입: 분진·미스트)",
    "皮膚腐食性／刺激性": "피부 부식성/자극성", "眼に対する重篤な損傷性／眼刺激性": "심한 눈 손상/눈 자극성",
    "呼吸器感作性": "호흡기 과민성", "皮膚感作性": "피부 과민성",
    "生殖細胞変異原性": "생식세포 변이원성", "発がん性": "발암성", "生殖毒性": "생식독성",
    "特定標的臓器毒性（単回暴露）": "특정표적장기 독성(1회 노출)",
    "特定標的臓器毒性（反復暴露）": "특정표적장기 독성(반복 노출)",
    "誤えん有害性": "흡인 유해성",
    "水生環境有害性　短期（急性）": "수생환경 유해성 급성", "水生環境有害性　長期（慢性）": "수생환경 유해성 만성",
    "オゾン層への有害性": "오존층 유해성",
}
SKIP = re.compile(r"区分に該当しない|分類できない|分類対象外|^-$|^$")
CAS_RE = re.compile(r"^\d{2,7}-\d{2}-\d$")


# 괄호 안 표적장기·보충 설명(일본어) → 한국어. 긴 말부터 바꾼다.
ORGANS = {
    "授乳に対するまたは授乳を介した影響に関する追加区分": "수유 영향 추가 구분",
    "授乳に対するまたは授乳を介した影響に関する追加": "수유 영향 추가",
    "授乳に対するまたは授乳を介した影響": "수유 영향",
    "化学的に不安定なガス": "화학적으로 불안정한 가스", "不安定爆発物": "불안정한 폭발성 물질",
    "中枢神経系": "중추신경계", "末梢神経系": "말초신경계", "自律神経系": "자율신경계",
    "心血管系": "심혈관계", "循環器系": "순환기계", "消化器系": "소화기계", "泌尿器系": "비뇨기계",
    "呼吸器系": "호흡기계", "生殖器系": "생식기계", "内分泌系": "내분비계", "造血系": "조혈계",
    "リンパ系": "림프계", "凝固系": "응고계", "免疫系": "면역계", "血管系": "혈관계",
    "雄性生殖器": "수컷 생식기", "雌性生殖器": "암컷 생식기", "生殖器": "생식기",
    "骨格筋": "골격근", "骨髄": "골수", "上気道": "상기도", "気道刺激性": "기도자극성",
    "麻酔作用": "마취작용", "全身毒性": "전신독성", "神経系": "신경계", "血液系": "혈액계",
    "感覚器": "감각기관", "視覚器": "시각기관", "聴覚": "청각", "視神経": "시신경",
    "呼吸器": "호흡기", "循環器": "순환기", "消化器": "소화기", "下垂体": "뇌하수체",
    "甲状腺": "갑상선", "副腎": "부신", "胸腺": "흉선", "膵臓": "췌장", "脾臓": "비장",
    "胆嚢": "쓸개", "膀胱": "방광", "卵巣": "난소", "精巣": "고환", "子宮": "자궁",
    "鼻腔": "비강", "心筋": "심근", "歯肉": "잇몸", "泌尿器系": "비뇨기계", "泌尿器": "비뇨기", "嗅覚器": "후각기관", "鼻粘膜": "비점막", "筋肉系": "근육계", "筋肉": "근육", "筋": "근", "造血器": "조혈기관", "心筋": "심근", "視覚": "시각", "中枢": "중추",
    "症": "증", "器": "기관", "消化管": "소화관", "リンパ節": "림프절", "リンパ": "림프",
    "泌尿器": "비뇨기", "血管": "혈관", "脱毛": "탈모", "筋肉": "근육", "追加": "추가", "小腸": "소장", "大腸": "대장", "腸": "장", "胃腸管": "위장관", "関節": "관절",
    "低圧": "저압", "高圧": "고압", "等級": "등급", "男性": "남성", "女性": "여성",
    "雄性": "수컷", "雌性": "암컷", "全身": "전신", "神経": "신경", "血液": "혈액",
    "肝臓": "간", "腎臓": "신장", "心臓": "심장", "筋肉": "근육", "気道": "기도",
    "肝": "간", "腎": "신장", "肺": "폐", "眼": "눈", "皮膚": "피부", "歯": "치아",
    "骨": "뼈", "胃": "위", "脳": "뇌", "毛": "털", "爪": "손발톱", "系": "계",
}
TYPE_RE = re.compile(r"タイプ([A-G])")


def grade_ko(v: str) -> str:
    """'区分1A' → '구분 1A', '液化ガス' → '액화가스', '区分1(1A/1B)' 등은 그대로 옮긴다."""
    v = re.sub(r"\s+", " ", str(v)).strip()
    v = v.replace("区分に該当しない", "분류되지 않음")
    v = re.sub(r"^区分\s*", "구분 ", v)
    v = (v.replace("深冷液化ガス", "냉동액화가스").replace("液化ガス", "액화가스")
           .replace("圧縮ガス", "압축가스").replace("溶解ガス", "용해가스")
           .replace("区分", "구분 ").replace("　", " "))
    v = TYPE_RE.sub(r"타입 \1", v)
    for ja, ko in ORGANS.items():                       # 표적장기 등 괄호 안 일본어(긴 말부터)
        v = v.replace(ja, ko)
    return re.sub(r"\s+", " ", v.replace("（", " (").replace("）", ")").replace("、", ", ")).strip()


def main():
    src = sys.argv[1] if len(sys.argv) > 1 else None
    if src:
        data = pathlib.Path(src).read_bytes()
    else:
        print(f"내려받는 중: {URL}")
        r = httpx.get(URL, timeout=120, follow_redirects=True,
                      headers={"User-Agent": "Mozilla/5.0 (chem-relay)"})
        r.raise_for_status()
        data = r.content
    tmp = ROOT / "logs" / "_nite_tmp.xlsx"
    tmp.parent.mkdir(exist_ok=True)
    tmp.write_bytes(data)
    wb = openpyxl.load_workbook(tmp, read_only=True, data_only=True)
    ws = wb.worksheets[0]
    rows = ws.iter_rows(values_only=True)
    hdr = [str(h or "").strip() for h in next(rows)]
    idx = {h: i for i, h in enumerate(hdr)}
    missing = [c for c in COLS if c not in idx]
    if missing:
        sys.exit(f"엑셀 열 이름이 바뀌었습니다(없는 열): {missing[:5]}")
    i_cas, i_name = idx.get("CAS", 0), idx.get("物質名称", 2)
    out = {}
    for row in rows:
        cas = str(row[i_cas] or "").strip()
        if not CAS_RE.match(cas):
            continue
        items = {}
        for ja, ko in COLS.items():
            v = str(row[idx[ja]] or "").strip()
            if v and not SKIP.match(v):
                items[ko] = grade_ko(v)
        if items:
            out[cas] = {"name_ja": str(row[i_name] or "").strip(), "items": items}
    OUT.write_text(json.dumps({"_meta": {"source": PAGE, "count": len(out)}, "data": out},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.unlink(missing_ok=True)
    wb.close()
    print(f"{OUT} — {len(out)}건")


if __name__ == "__main__":
    main()
