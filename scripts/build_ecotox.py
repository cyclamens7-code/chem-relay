"""미국 EPA ECOTOX Knowledgebase 전체 공개 자료 → app/data/ecotox.json

ECOTOX 는 DB 전체를 압축파일 하나로 공개한다(인증키·가입 없음, 분기 갱신).
사이트를 물질마다 조회할 필요가 없으므로 NITE 통합 GHS 와 같은 방식으로
한 번 받아 내장해 두고 CAS 로 대조한다.

    .venv/bin/python scripts/build_ecotox.py                 # 내려받아 다시 만든다
    .venv/bin/python scripts/build_ecotox.py --zip 받은파일   # 이미 받은 zip 으로

수집 대상(app/data/crawled.json)에 있는 물질만 남긴다. 전체를 담으면 수십 MB 가 되고,
대상이 아닌 물질은 쓰지 않기 때문이다. 대상이 늘면 이 스크립트를 다시 돌리면 된다.

출처: https://cfpub.epa.gov/ecotox/  (U.S. EPA, 공개 자료)
"""
import argparse, csv, io, json, pathlib, re, sys, tempfile, urllib.request, zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "app" / "data" / "ecotox.json"
STORE = ROOT / "app" / "data" / "crawled.json"
INDEX = "https://gaftp.epa.gov/ecotox/"

# 규제 검토에 쓰는 지표만. 나머지(BCF·LT50 등)는 뺀다.
KEEP_EP = {"LC50", "EC50", "IC50", "NOEC", "LOEC", "NOEL", "LOEL", "EC10", "LC10"}
MAX_PER_CAS = 40                      # 한 물질이 수천 건인 경우가 있어 상한을 둔다

EFFECT_KO = {
    "MOR": "치사", "GRO": "성장", "REP": "번식", "DVP": "발생", "BEH": "행동",
    "PHY": "생리", "BCM": "생화학", "ENZ": "효소", "GEN": "유전", "HIS": "조직",
    "IMM": "면역", "INJ": "손상", "MPH": "형태", "POP": "개체군", "CEL": "세포",
    "FDB": "섭식", "HRM": "호르몬", "ITX": "중독", "AVO": "기피", "ACC": "축적",
    "MLT": "복합", "PRS": "생태계 과정", "NR": "", "--": "", "NER": "",
}
# 다른 소스(KOSHA·PubChem)가 hr·d 로 적으므로 표기를 맞춘다.
DUR_KO = {"h": "hr", "d": "d", "wk": "wk", "mo": "mo", "yr": "yr", "mi": "min"}
# 분류군 — species.txt 의 ecotox_group 앞부분
GROUP_KO = {"Fish": "어류", "Crustaceans": "갑각류", "Algae": "조류(藻類)",
            "Invertebrates": "무척추동물", "Insects/Spiders": "곤충·거미",
            "Molluscs": "연체동물", "Amphibians": "양서류", "Birds": "조류(鳥類)",
            "Mammals": "포유류", "Reptiles": "파충류", "Worms": "환형동물",
            "Flowers, Trees, Shrubs, Ferns": "식물", "Moss, Hornworts": "선태류",
            "Fungi": "균류", "Plants": "식물", "Other Invertebrates": "기타 무척추동물",
            "Miscellaneous": "기타", "U.S. Invasive Species": "침입종"}


def latest_zip_url() -> str:
    """디렉터리 목록에서 가장 최근 ecotox_ascii 파일을 고른다."""
    with urllib.request.urlopen(INDEX, timeout=60) as r:
        html = r.read().decode("utf-8", "replace")
    names = sorted(set(re.findall(r"ecotox_ascii_(\d{2})_(\d{2})_(\d{4})\.zip", html)),
                   key=lambda t: (t[2], t[0], t[1]))
    if not names:
        sys.exit("ECOTOX 목록에서 zip 을 찾지 못했습니다")
    mm, dd, yyyy = names[-1]
    return f"{INDEX}ecotox_ascii_{mm}_{dd}_{yyyy}.zip"


def download(url: str) -> pathlib.Path:
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="ecotox-")) / "ecotox.zip"
    print(f"내려받는 중: {url}", flush=True)
    with urllib.request.urlopen(url, timeout=1800) as r, open(tmp, "wb") as f:
        total = 0
        while chunk := r.read(1 << 20):
            f.write(chunk)
            total += len(chunk)
            if total % (20 << 20) < (1 << 20):
                print(f"  {total >> 20}MB", flush=True)
    return tmp


def _rows(zf: zipfile.ZipFile, name: str):
    """zip 안의 '|' 구분 파일을 dict 로 흘려 읽는다."""
    inner = next(n for n in zf.namelist() if n.endswith("/" + name))
    with zf.open(inner) as fh:
        r = csv.reader(io.TextIOWrapper(fh, encoding="utf-8", errors="replace"), delimiter="|")
        head = next(r)
        idx = {k: i for i, k in enumerate(head)}
        for row in r:
            if len(row) >= len(head):
                yield idx, row


def _num(s: str) -> str:
    s = (s or "").strip()
    return "" if s in ("", "NR", "NC", "NA", "--") else s


def build(zip_path: pathlib.Path) -> dict:
    data = json.loads(STORE.read_text(encoding="utf-8"))
    want = {}
    for k in data:
        if not k.startswith("_"):
            want[k.replace("-", "").lstrip("0")] = k
    print(f"수집 대상 {len(want)}개 물질과 대조합니다", flush=True)

    zf = zipfile.ZipFile(zip_path)

    species = {}
    for idx, row in _rows(zf, "species.txt"):
        groups = [g.strip() for g in (row[idx["ecotox_group"]] or "").split(";")]
        grp = groups[0] if groups else ""
        species[row[idx["species_number"]]] = {
            "name": (row[idx["common_name"]] or "").strip(),
            "latin": (row[idx["latin_name"]] or "").strip(),
            "group": GROUP_KO.get(grp, grp),
            "std": "Standard Test Species" in groups,
        }
    print(f"  종 {len(species):,}", flush=True)

    tests = {}
    for idx, row in _rows(zf, "tests.txt"):
        cas = want.get((row[idx["test_cas"]] or "").lstrip("0"))
        if cas:
            tests[row[idx["test_id"]]] = (cas, row[idx["species_number"]])
    print(f"  겹치는 시험 {len(tests):,}", flush=True)

    out, seen = {}, {}
    for idx, row in _rows(zf, "results.txt"):
        t = tests.get(row[idx["test_id"]])
        if not t:
            continue
        ep = (row[idx["endpoint"]] or "").strip().rstrip("*")
        if ep not in KEEP_EP:
            continue
        val = _num(row[idx["conc1_mean"]])
        unit = (row[idx["conc1_unit"]] or "").strip()
        if not val or not unit:
            continue
        cas, spn = t
        sp = species.get(spn, {"name": "", "latin": "", "group": "", "std": False})
        dur, du = _num(row[idx["obs_duration_mean"]]), (row[idx["obs_duration_unit"]] or "").strip()
        duration = f"{dur} {DUR_KO.get(du, du)}".strip() if dur else ""
        e = {"endpoint": ep, "value": (row[idx["conc1_mean_op"]] or "").strip() + val,
             "unit": unit, "duration": duration,
             "species": sp["latin"] or sp["name"], "common": sp["name"],
             "group": sp["group"], "std": sp["std"],
             "effect": EFFECT_KO.get((row[idx["effect"]] or "").strip(), "")}
        key = (cas, ep, e["value"], unit, duration, e["species"], e["effect"])
        if key in seen:                       # 같은 값이 여러 문헌에 실린 경우
            continue
        seen[key] = 1
        out.setdefault(cas, []).append(e)

    # 물질마다 상한. 수생환경 유해성 분류에 쓰는 어류·갑각류·조류를 먼저,
    # 그다음 OECD 표준 시험종, 그다음 표준 지표 순으로 남긴다.
    rank = {"LC50": 0, "EC50": 1, "NOEC": 2, "LOEC": 3, "NOEL": 4, "LOEL": 5}
    grank = {"어류": 0, "갑각류": 1, "조류(藻類)": 2}
    for cas, lst in out.items():
        lst.sort(key=lambda e: (grank.get(e["group"], 8), not e["std"],
                                rank.get(e["endpoint"], 9), e["species"] or "~"))
        if len(lst) > MAX_PER_CAS:
            out[cas] = lst[:MAX_PER_CAS]
        for e in out[cas]:
            e.pop("std", None)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip", help="이미 받은 ecotox_ascii zip 경로")
    a = ap.parse_args()
    path = pathlib.Path(a.zip) if a.zip else download(latest_zip_url())
    out = build(path)
    total = sum(len(v) for v in out.values())
    OUT.write_text(json.dumps({"source": "U.S. EPA ECOTOX Knowledgebase",
                               "url": "https://cfpub.epa.gov/ecotox/",
                               "data": out}, ensure_ascii=False), encoding="utf-8")
    print(f"{OUT.relative_to(ROOT)}: {len(out)}개 물질 · {total:,}건 "
          f"({OUT.stat().st_size >> 10:,}KB)")


if __name__ == "__main__":
    main()
