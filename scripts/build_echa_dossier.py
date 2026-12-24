"""ECHA 등록자료(REACH 등록 dossier) 핵심 시험값 → app/data/echa_dossier.json

ECHA CHEM 은 등록자료 본문을 물질마다 정적 HTML 묶음으로 올려 둔다.
   https://chem.echa.europa.eu/html-pages-v2/<자료ID>/index.html        (목차)
   https://chem.echa.europa.eu/html-pages-v2/<자료ID>/documents/<문서키>.html
로그인·API 키가 필요 없고, 화면을 긁는 대신 그 HTML 을 그대로 받아 읽는다.

가져오는 것은 각 절(IUCLID 4·6·7장)의 '요약(endpoint summary)' 문서에 있는
'Key value for assessment' — 등록자가 그 물질의 대표값으로 고른 수치다.
개별 시험기록 수백 건을 다 담지 않고 이 대표값만 담는다.

    .venv/bin/python scripts/build_echa_dossier.py              # 전체(수 시간)
    .venv/bin/python scripts/build_echa_dossier.py --cas 71-43-2  # 한 물질만 확인
    .venv/bin/python scripts/build_echa_dossier.py --resume      # 중단분부터 이어서

수집 대상(app/data/crawled.json)에 있는 물질만 본다. ECOTOX·NITE 와 같은 방식이다.

출처: ECHA CHEM(https://chem.echa.europa.eu) REACH 등록자료 공개분
"""
import argparse, json, pathlib, re, sys, threading, time, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "app" / "data" / "echa_dossier.json"
STORE = ROOT / "app" / "data" / "crawled.json"

BASE = "https://chem.echa.europa.eu"
PAGES = BASE + "/html-pages-v2/"
# ECHA 앞단(Azure Application Gateway)이 비(非)브라우저 User-Agent 를 403 으로 막는다.
# app/main.py 의 ECHA_CHEM 조회와 같은 이유로 일반 브라우저 UA 를 쓴다.
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"}

# 받아 볼 절. 4=물리화학, 6=생태독성, 7=독성.
SEC_RE = re.compile(r"^(4|6\.1|6\.2|6\.3|7\.2|7\.5|7\.7|7\.8)(\.|\s)")
MAX_PER_CAS = 60

# 지표가 담기는 항목 이름이 절마다 다르다(6장 DoseDescriptor / 7장 EffectLevelUnit).
F_EP = ("DoseDescriptor", "EffectLevelUnit")
F_VAL = ("EffectConcentration", "EffectLevelValue")
# 4장 요약의 물리화학 항목 — 우리 표(PHYS_ORDER) 이름에 맞춘다.
F_PHYS = {"MelFreezPoint": "녹는점", "BoilingPoint": "끓는점", "FlashPoint": "인화점",
          "RelativeDensity": "밀도", "VapourPressure": "증기압",
          "WaterSolubility": "용해도", "LowKow": "옥탄올-물 분배계수",
          "HenrysLawConstant": "헨리상수", "DissociationConstant": "해리상수(pKa)"}

GROUP_KO = [
    ("Freshwater fish", "담수 어류"), ("Marine water fish", "해수 어류"),
    ("Freshwater invertebrates", "담수 무척추동물"),
    ("Marine water invertebrates", "해수 무척추동물"),
    ("Freshwater algae and cyanobacteria", "담수 조류(藻類)·남세균"),
    ("Marine water algae and cyanobacteria", "해수 조류(藻類)·남세균"),
    ("Aquatic plants other than algae", "조류 외 수생식물"),
    ("Microorganisms", "미생물"), ("Sediment organisms", "저서생물"),
    ("Soil macroorganisms", "토양 대형생물"), ("soil arthropods", "토양 절지동물"),
    ("Terrestrial plants", "육상 식물"), ("soil microorganisms", "토양 미생물"),
    ("Birds", "조류(鳥類)"), ("bees", "꿀벌"),
    ("terrestrial arthropods", "육상 절지동물"),
    ("via oral route", "경구"), ("via dermal route", "경피"),
    ("via inhalation route", "흡입"),
    ("Oral route", "경구"), ("Dermal", "경피"), ("Inhalation", "흡입"),
]
SPECIES_KO = {"rat": "랫드", "mouse": "마우스", "rabbit": "토끼", "dog": "개",
              "guinea pig": "기니피그", "human": "사람", "monkey": "원숭이",
              "hamster": "햄스터", "cat": "고양이", "pig": "돼지"}
# 절 번호 → 시험 성격. 화면의 '독성 / 생태독성 / 물리화학' 표로 나눌 때 쓴다.
KIND = {"4": "phys", "6": "eco", "7": "tox"}

_lock = threading.Lock()
_log_n = [0]


class Unreachable(Exception):
    """ECHA 쪽이 내려갔거나 막힌 경우. '그 물질 자료가 없음'과 반드시 구분해야 한다.

    둘을 섞으면 ECHA 가 죽어 있는 동안 --resume 이 돌 때 그 물질이 '이미 봤음'으로
    기록되어 영영 다시 조회되지 않는다.
    """


def fetch(url: str, tries: int = 3, timeout: int = 60):
    """본문 문자열, 또는 그 주소에 자료가 없으면 None. 서버가 죽었으면 Unreachable."""
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            return urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            # 404·410 은 '정말 없음'. 403 은 UA 차단이라 다시 걸어도 같으므로 없음으로 둔다.
            if e.code in (403, 404, 410):
                return None
            last = e                      # 5xx·429 등은 일시적 장애로 본다
        except Exception as e:
            last = e
        if i == tries - 1:
            raise Unreachable(f"{type(last).__name__}: {last}")
        time.sleep(1.5 * (i + 1))
    return None


def fetch_json(url: str):
    t = fetch(url)                        # 서버가 죽었으면 Unreachable 이 그대로 올라간다
    try:
        return json.loads(t) if t else None
    except Exception:
        return None


# ----------------------------------------------------------------------
# 요약 문서 파서 — das-block(절)·das-field(항목) 중첩을 따라간다.
# ----------------------------------------------------------------------
class Doc(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.depth, self.out = [], 0, []
        self._mode, self._buf, self._field, self._fdepth = None, [], None, None

    @staticmethod
    def _cls(attrs):
        return (dict(attrs).get("class") or "").split()

    def handle_starttag(self, tag, attrs):
        self.depth += 1
        c = self._cls(attrs)
        if tag == "section" and "das-block" in c:
            name = next((x for x in c if x not in ("das-block", "das-block_empty")), "")
            self.stack.append([self.depth, name, "", "das-block_empty" in c])
        elif tag == "h3" and "das-block_label" in c:
            self._mode, self._buf = "blocklabel", []
        elif tag == "div" and "das-field_label" in c:
            self._field = next((x for x in c if x not in
                                ("das-field_label", "das-empty-label", "das-empty-value")), "")
        elif tag == "div" and "das-field_value" in c and self._field:
            self._mode, self._buf, self._fdepth = "value", [], self.depth

    def handle_endtag(self, tag):
        if self._mode == "blocklabel" and tag == "h3":
            if self.stack:
                self.stack[-1][2] = " ".join("".join(self._buf).split())
            self._mode = None
        elif self._mode == "value" and self.depth == self._fdepth:
            v = " ".join("".join(self._buf).split())
            if v and v != "[Empty]":
                self.out.append(([b[2] or b[1] for b in self.stack], self._field, v))
            self._mode, self._field = None, None
        if tag == "section" and self.stack and self.stack[-1][0] == self.depth:
            self.stack.pop()
        self.depth -= 1

    def handle_data(self, d):
        if self._mode:
            self._buf.append(d)


def _ko_group(label: str) -> str:
    for en, ko in GROUP_KO:
        if en.lower() in label.lower():
            extra = ("단기" if "short-term" in label.lower() else
                     "장기" if "long-term" in label.lower() else "")
            return f"{ko} ({extra})" if extra else ko
    return label


def _ko_species(sp: str) -> str:
    # 'other: human (epidemiological findings)' 처럼 꼬리가 붙는 경우가 많아
    # 정확히 같을 때뿐 아니라 낱말이 들어 있을 때도 옮긴다.
    s = re.sub(r"^other:\s*", "", sp).strip()
    low = s.lower()
    if low in SPECIES_KO:
        return SPECIES_KO[low]
    for en, ko in SPECIES_KO.items():
        if re.search(rf"\b{en}s?\b", low):
            return ko
    return s


def _split_value(v: str):
    """'2,000 mg/kg bw' → ('2,000', 'mg/kg bw')"""
    m = re.match(r"^\s*([<>≥≤~]?\s*[\d][\d.,]*(?:\s*-\s*[\d][\d.,]*)?)\s*(.*)$", v)
    return (m.group(1).replace(" ", ""), m.group(2).strip()) if m else (v, "")


def parse_summary(html: str, section: str, kind: str) -> list:
    p = Doc()
    try:
        p.feed(html)
    except Exception:
        return []
    groups, order = {}, []
    for path, field, val in p.out:
        if not any("Key value" in x for x in path):
            continue
        key = path[-1]
        if key not in groups:
            groups[key] = {}
            order.append(key)
        groups[key].setdefault(field, val)

    out = []
    for key in order:
        f = groups[key]
        if kind == "phys":
            for fname, label in F_PHYS.items():
                if f.get(fname):
                    out.append({"kind": "phys", "item": label, "value": f[fname],
                                "section": section})
            continue
        ep = next((f[x] for x in F_EP if f.get(x)), "")
        raw = next((f[x] for x in F_VAL if f.get(x)), "")
        if not ep or not raw:
            continue
        val, unit = _split_value(raw)
        dur = f.get("ExperimentalExposureTimePerWeek", "")
        if dur and not re.search(r"\d", dur):
            dur = ""
        out.append({"kind": kind, "endpoint": ep, "value": val, "unit": unit,
                    "species": _ko_species(f.get("Species", "")),
                    "duration": dur, "group": _ko_group(key),
                    "effect": f.get("EndpointConclusion", ""),
                    "section": section})
    return out


# ----------------------------------------------------------------------
# 물질 하나 처리
# ----------------------------------------------------------------------
TOC_RE = re.compile(r'das-nav-header"[^>]*>\s*([^<]+?)\s*</button>'
                    r'|class="das-leaf das-docid-([^"]+)"[\s\S]{0,4000}?<span data-dastttxt="([^"]*)"')


def resolve_rml(cas: str):
    j = fetch_json(f"{BASE}/api-substance/v1/substance?pageIndex=1&pageSize=10"
                   f"&searchText={urllib.parse.quote(cas)}")
    for it in (j or {}).get("items", []):
        si = it.get("substanceIndex", {}) or {}
        if si.get("rmlCas") == cas or cas in (si.get("casNumber") or []):
            return si.get("rmlId")
    return None


def pick_dossier(rml: str):
    """등록자료가 여럿이면 활성 + 대표등록자(Lead) + 가장 최근 것을 고른다."""
    j = fetch_json(f"{BASE}/api-dossier-list/v2/dossier?submissionType=REACH_ALL"
                   f"&pageIndex=1&pageSize=50&rmlId={rml}")
    items = [x for x in (j or {}).get("items", []) if x.get("registrationStatus") == "Active"]
    if not items:
        items = (j or {}).get("items", [])
    if not items:
        return None
    items.sort(key=lambda x: (
        "Lead" not in ((x.get("reachAllDossierInfo") or {}).get("registrationRole") or ""),
        x.get("lastUpdatedDate") or ""), reverse=False)
    items.sort(key=lambda x: x.get("lastUpdatedDate") or "", reverse=True)
    lead = [x for x in items if "Lead" in ((x.get("reachAllDossierInfo") or {}).get("registrationRole") or "")]
    return (lead or items)[0].get("dataDomainEntitySurrogateId")


def collect(cas: str):
    rml = resolve_rml(cas)
    if not rml:
        return None
    did = pick_dossier(rml)
    if not did:
        return None
    root = f"{PAGES}{did}/"
    idx = fetch(root + "index.html", timeout=120)
    if not idx:
        return None
    view_url = f"{BASE}/{rml}/dossier-view/{did}"

    cur, docs = "", []
    for m in TOC_RE.finditer(idx):
        if m.group(1):
            cur = " ".join(m.group(1).split())
        elif m.group(3) and "Summary" in m.group(3) and SEC_RE.match(cur):
            docs.append((cur, m.group(2)))

    rows = []
    for section, key in docs:
        kind = KIND.get(section.split(".")[0].split()[0], "")
        if not kind:
            continue
        h = fetch(root + "documents/" + key + ".html")
        if h:
            rows.extend(parse_summary(h, section, kind))
    if not rows:
        return None
    return {"rml": rml, "url": view_url, "rows": rows[:MAX_PER_CAS]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cas", help="한 물질만 확인(저장하지 않고 출력)")
    ap.add_argument("--limit", type=int, help="앞에서 N건만")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--resume", action="store_true", help="기존 결과를 두고 빠진 것만")
    a = ap.parse_args()

    if a.cas:
        got = collect(a.cas)
        print(json.dumps(got, ensure_ascii=False, indent=1) if got else "등록자료 없음")
        return

    cas_list = list(json.loads(STORE.read_text(encoding="utf-8")))
    data, done = {}, set()
    if a.resume and OUT.exists():
        old = json.loads(OUT.read_text(encoding="utf-8"))
        data = old.get("data", {})
        done = set(old.get("checked", [])) | set(data)
    todo = [c for c in cas_list if c not in done]
    if a.limit:
        todo = todo[:a.limit]
    print(f"대상 {len(todo):,}건 (이미 본 것 {len(done):,}건)", flush=True)

    checked = set(done)
    _skipped = []

    def work(cas):
        try:
            got = collect(cas)
        except Unreachable as e:
            # ECHA 가 내려간 것이니 '봤음'으로 적지 않는다. 다음 --resume 때 다시 본다.
            with _lock:
                _log_n[0] += 1
                _skipped.append(cas)
            print(f"  ~ {cas}: ECHA 응답 없음 — 다음 회차로 미룸 ({e})", flush=True)
            return
        except Exception as e:
            print(f"  ! {cas}: {type(e).__name__}", flush=True)
            got = None
        with _lock:
            checked.add(cas)
            if got:
                data[cas] = got
            _log_n[0] += 1
            n = _log_n[0]
            if n % 50 == 0:
                print(f"  {n:,}/{len(todo):,} · 자료 있음 {len(data):,}", flush=True)
                save(data, checked)

    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        list(ex.map(work, todo))
    save(data, checked)
    total = sum(len(v["rows"]) for v in data.values())
    print(f"{OUT.relative_to(ROOT)}: {len(data):,}개 물질 · {total:,}건 "
          f"({OUT.stat().st_size >> 10:,}KB)")
    if _skipped:
        print(f"ECHA 응답이 없어 미룬 물질 {len(_skipped):,}건 — 다음 --resume 때 다시 본다"
              f"{' (예: ' + ', '.join(_skipped[:5]) + ')' if _skipped else ''}")


def save(data, checked):
    # ECHA 이용약관(Legal notice 4.1.1)이 요구하는 출처 표기. 사본마다 붙여야 한다.
    OUT.write_text(json.dumps({"source": "ECHA CHEM — REACH 등록자료(공개분)",
                               "attribution": "Source: European Chemicals Agency, "
                                              "https://chem.echa.europa.eu",
                               "url": BASE, "checked": sorted(checked),
                               "data": data}, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
