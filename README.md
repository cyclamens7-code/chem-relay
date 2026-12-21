# 화학물질 유해성 조회 콘솔 (Render 배포)

**하나의 웹 서비스**가 웹 콘솔(UI)과 중계 서버(API)를 함께 제공합니다.
브라우저가 직접 못 부르는 공개 DB(PubChem, CAS Common Chemistry 등)를 서버가 대신 조회하므로 CORS 문제가 없습니다.

- UI  : `https://<render-서비스주소>/`
- API : `https://<render-서비스주소>/api/chem?q=71-43-2`

Render의 **Docker 런타임**으로 배포합니다(`render.yaml` + `Dockerfile`). 별도 서버 관리가 필요 없습니다.

---

## 배포 (Render)

### 1. GitHub 저장소 준비
이 프로젝트를 GitHub에 업로드(이미 완료했다면 생략).
`render.yaml`이 저장소 루트에 있어야 Render가 자동으로 인식합니다.

### 2. Render에서 서비스 생성
1. https://dashboard.render.com → **New → Blueprint**
2. GitHub 저장소 연결 → `render.yaml`을 자동 인식(서비스명 `chem-relay`, `runtime: docker`, `plan: free`)
3. **Apply** → 첫 빌드가 진행됩니다(수 분 소요).

### 3. 환경변수(API 키) 입력 — 대시보드에서 직접
`render.yaml`에 `sync: false`로 되어 있는 키는 저장소에 값이 저장되지 않으므로,
Render 대시보드 → 서비스 → **Environment** 탭에서 직접 입력해야 합니다.

| 키 | 필수 | 용도 |
|---|---|---|
| `GEMINI_API_KEY` | 선택 | 2·5번 "자세히 생성"(국내외 규제현황·우려이슈)과 구조식 이미지 판독 — 없으면 해당 기능만 비활성, 나머지는 무료로 동작 |
| `CAS_CC_API_KEY` | 선택 | 1·3번 기본정보 1순위 출처(CAS Common Chemistry) — 없으면 자동으로 2순위(PubChem)만 사용 |
| `KECO_API_KEY` | 선택 | 1번 기본정보의 **한국환경공단 공식 API**(KE번호·국문명·물질분류) — 없으면 해당 블록만 숨겨짐 |
| `KECO_NCIS_URL` | 선택 | 위 API 엔드포인트. 기본값 `https://apis.data.go.kr/B552584/kecoapi/ncissbstn`. 포털에서 주소가 바뀌면 **코드 수정 없이** 이 값만 교체 |
| `ECOLIFE_API_KEY` | 선택 | **초록누리** 탭(물질정보·제품·위반제품 실시간 조회) |
| `AUTH_USER` / `AUTH_PASS` | **내부용이면 필수** | 둘 다 채우면 전체 화면·API 에 브라우저 로그인창(HTTP Basic)이 걸린다. 하나라도 비면 **누구나 접근 가능한 공개 상태**가 된다. `/api/health` 만 배포 점검용으로 열려 있다 |

값을 입력하고 저장하면 Render가 자동으로 재배포합니다.

### 4. 접속
Render 대시보드에 표시되는 서비스 URL(`https://chem-relay-xxxx.onrender.com` 형태)로 접속합니다.
무료 플랜은 트래픽이 없으면 슬립되므로, 첫 요청 시 기동에 수십 초가 걸릴 수 있습니다.

---

## 폴더 구조
```
├─ render.yaml             # Render 배포 정의(Blueprint)
├─ Dockerfile               # python:3.12-slim
├─ requirements.txt
├─ scripts/
└─ app/
   ├─ main.py               # FastAPI: /api/chem, /api/enrich + UI 서빙
   ├─ generic_rules.py      # 총칭명 검토: 자동 형식점검(AI 불필요)
   ├─ generic_review.py     # 총칭명 검토: AI 프롬프트·출력 스키마·결과 정리
   ├─ data/                 # 기존화학물질·유해성심사·지정물질·국외 분류표시 등 내장 DB(JSON)
   │  └─ generic/           # 총칭명 검토 기준(rules.md), 별표1 별첨 치환기, Lexicon family 목록
   └─ static/
      └─ index.html         # 웹 콘솔
```

---

## 지금 자동으로 되는 것 / 확장 지점

| 항목 | 상태 | 비고 |
|---|---|---|
| 기본정보·이명·구조식·화학식 | ✅ 자동 | 우선순위 1) CAS Common Chemistry 2) PubChem (아래 참고) |
| 구조식으로 검색 — 이미지 판독 | 🤖 Gemini(선택) | 구조식 이미지 업로드 → Gemini 비전이 SMILES 추정 → PubChem 구조검색으로 실제 물질 대조 → CAS로 전체 조회. `analyze_structure_image()` / `POST /api/structure` |
| 구조식으로 검색 — 직접 그리기 | ✅ 자동 | 무료 오픈소스 편집기 **JSME**(jsdelivr CDN)로 그린 구조 → SMILES → PubChem 대조. AI 불필요. `GET /api/resolve-smiles` |
| 물리화학적 특성(옥탄올-물 분배계수·끓는점·증기압) | ✅ 자동 | 1순위 PubChem 실험값(HSDB·ICSC 등 원출처 표기), 없는 항목만 2순위 **EPA EPI Suite** 공개 API로 보완. `fetch_phys_props()` |
| 기존/신규화학물질 판단 | ✅ 자동(CAS 입력 시만) | CAS No. 입력일 때만 판단. 물질명 입력은 혼합물 오판 방지를 위해 자동판단하지 않고 확인 링크만 제공 |
| GHS 분류(H코드·픽토그램·출처) | ✅ 자동 | 국내 유해성심사 고시 + EU CLP(실시간) + US NTP(고정목록) + 물질별 제출 자료('참고 분류표시' 시트) |
| 유해성 요약 | ✅ 자동 | 국내 유해성심사 + EU CLH(조화분류, 실시간 우선)만 근거로 사용 |
| 화학물질정보처리시스템(KREACH) 신고·등록 유해성분류·용도 | ✅ 자동(스크래핑) | 공개 API가 없어 검색→상세 폼 POST를 재현. 사이트 개편 시 `fetch_kreach()`만 수정 |
| EU CLP(ECHA CHEM) 조화분류·산업계 신고분류 | ✅ 자동(실시간 API) | `chem.echa.europa.eu`의 공개 REST 엔드포인트 사용(로그인·키 불필요). `fetch_echa_clp()` |
| US NTP 발암성 보고서(RoC) 등재 여부 | ✅ 자동(고정목록) | 15차 보고서(2021) CASRN 인덱스를 미리 추출(`app/data/ntp_roc.json`). 신규 발간 시 `scripts/build_ntp_roc.py` 재실행 |
| 덴마크 CLP 데이터베이스 | ✅ 자동(실시간 스크래핑) | `clp-vejlliste.mst.dk`의 ASP.NET WebForms 검색(POST)을 재현. 사이트 개편 시 `fetch_denmark_clp()`만 수정. 사이트가 맥미니·Render 네트워크를 막아 **Cloudflare Worker 중계**(`relay/`, 아래)를 거친다 |
| IARC Monographs 발암성 분류(Group 1~4) | ✅ 자동(실시간) | 목록 페이지가 불러오는 JS 번들에 전체 데이터가 내장되어 있어 매 조회마다 새로 받아 파싱. `fetch_iarc_group()` |
| 일본 NITE CHRIP 등재 확인(CHRIP_ID·일본어/영어명·분자식) | ✅ 자동(실시간 스크래핑) | 세션 쿠키 기반 GET 검색(구식 JSP)을 재현. GHS분류결과 등 세부 항목은 화면 카테고리 체크박스에 따라 표시가 크게 달라져 상세 링크만 제공. `fetch_nite_chrip()` |
| 미국 ATSDR 등재 확인(독성프로파일 링크) | ✅ 자동(실시간 스크래핑) | ASP.NET WebForms POST 검색 재현. 서술형 독성프로파일이라 H-code표 대신 등재 여부·상세 링크 제공. `fetch_atsdr()` |
| 고용노동부 MSDS(KOSHA) 등재 확인 | ✅ 자동(실시간 스크래핑) | 세션 없는 단순 POST 검색. 상세 GHS표는 팝업(AJAX)이라 등재 여부·링크만 제공. `fetch_kosha()` |
| 호주 HCIS GHS 분류 | ✅ 자동(실시간 API) | Power Pages 공개 OData API(`_api/`)로 CAS 검색 → 상세 페이지 파싱. 인증 불필요. `fetch_hcis()` |
| EU RAR(ESR 위해성평가), ECHA Biocidal | 🔧 링크만 | `echa.europa.eu` 메인 도메인 전체가 Azure WAF(봇 차단)로 막혀 있어 서버 간 조회가 불가능. 봇 차단 우회는 하지 않으므로 DB 링크만 제공 |
| US EPA RED(농약 재등록결정) | 🔧 링크만 | Oracle APEX 기반이라 검색 제출 토큰이 JS로 동적 계산되어 서버 간 재현이 불안정. 농약 등록 정보라 일반 산업화학물질과의 관련성도 낮아 링크만 제공 |
| 호주 AICIS, OECD SIDS, 소방청, US EPA IRIS, EFSA, 뉴질랜드 CCID, 식약처 발암성정보 | 🔧 링크만 | Dynamics CRM 메타데이터 응답이 매우 복잡하거나(AICIS), 검색 제출이 안정적으로 재현되지 않거나(OECD SIDS·소방청), 아직 확인하지 못한 경우(EPA IRIS·EFSA·NZ CCID·식약처) — 추후 필요 시 순서대로 이어서 구현 예정 |
| 국내외 규제현황·우려이슈 "자세히 생성" | 🤖 Gemini(선택) | 아래 참고 |
| 조회 캐시 | ✅ | 30일, `CACHE_DIR`(기본 `/tmp/cache`) |

### 참고자료 우선순위 — CAS Common Chemistry API

기본정보(물질명·이명·CAS·분자식·SMILES·InChIKey)는 **1) CAS Common Chemistry, 2) PubChem** 순서로 조회하고,
어느 쪽 자료인지 화면에 표시합니다. CAS Common Chemistry는 API 키가 있어야 조회되며,
키가 없으면 자동으로 2순위(PubChem)만 사용합니다.

1. https://www.cas.org/services/commonchemistry-api 에서 API 키 신청
2. Render 대시보드 → Environment → `CAS_CC_API_KEY`에 키 입력 (위 "배포" 3번 참고)

### 2·5번 자동 생성 (하이브리드) — Gemini API 연결

콘솔에서 **국내외 규제현황(2번)** · **국내 우려·용도·노출경로(5번)** 항목은
서버가 Google Gemini를 호출해 출처와 함께 초안을 정리합니다(`app/main.py`의 `enrich_with_gemini()`).
조회 시 자동 호출되며, 결과는 캐시에 저장돼 같은 물질 재조회는 추가 호출이 없습니다.

**설정 방법**
1. https://aistudio.google.com 에서 무료 API 키 발급(카드 불필요)
2. Render 대시보드 → Environment → `GEMINI_API_KEY`에 키 입력
3. 기본 모델은 `gemini-flash-latest`이며, `GEMINI_MODEL` 환경변수로 교체 가능합니다.
4. 키가 없으면 "자세히 생성" 관련 항목만 비활성이고, 나머지(기본정보·GHS·유해성 요약 등)는 그대로 무료로 동작합니다.

**중요 — 검수 전제**
- Gemini가 만든 규제·우려 내용은 **초안**입니다. 화면에 신뢰도(high/medium/low)와
  검수 주의사항이 함께 표시되며, 각 항목에 출처를 답니다.
- 규제 정보는 틀리면 문제가 되므로, **게시·활용 전 출처 확인과 사람 검수**를 반드시 하세요.
- API 키는 서버 안에만 있고 브라우저에는 절대 노출되지 않습니다.
- 일시적 오류(503 과부하 / 429 요청과다 / 500)는 서버가 자동으로 최대 3회 재시도합니다.

### 구조식으로 검색 (이미지 판독 / 직접 그리기)

상단 **"⌬ 구조식으로 검색"** 버튼에서 두 가지 방법으로 물질을 찾을 수 있습니다.

| 방법 | 동작 | AI 필요 |
|---|---|---|
| **이미지 업로드** | 구조식 그림(PNG·JPG·WEBP, 최대 8MB)을 올리면 Gemini 비전이 **CAS No.(1순위)·물질명(2순위)**·분자식을 판독 → 그 순서로 PubChem에서 실제 물질 대조 → 확인된 CAS로 전체 조회. (SMILES는 판독 단계에서 요구하지 않음) | ⭕ `GEMINI_API_KEY` |
| **직접 그리기** | 무료 오픈소스 편집기 **JSME**로 구조를 그리면 브라우저에서 SMILES를 만들고 → PubChem 구조검색으로 대조 → CAS로 전체 조회 | ❌ 불필요 |
| **Google Lens / Google AI 모드** | 서버를 전혀 거치지 않고 새 탭에서 직접 확인. Lens는 이미지를 직접 올려 검색, AI 모드(`udm=50`)는 CAS·물질명·분자식·SMILES·InChIKey를 한 번에 묻는 질의로 열림 | ❌ 불필요 |

**API 부하·속도 최적화**
- 업로드 전 **브라우저에서 이미지를 축소**해 보냅니다(긴 변 1200px·JPEG). 실측 471KB → 154KB로 줄어 전송·판독이 모두 빨라집니다.
- **같은 이미지는 서버가 캐시**(SHA-1 해시 키)해 재업로드 시 AI를 호출하지 않습니다. 실패 응답은 캐시하지 않습니다.
- Gemini 호출은 일시적 오류(503/429/500) 시 자동으로 최대 3회 재시도합니다.

**정확도 주의 (중요)**
- 범용 비전 모델의 구조식 판독(OCSR)은 **전용 화학 인식 도구보다 정확도가 낮습니다.**
  벤젠 고리·단순 작용기는 잘 맞히지만, 입체화학(쐐기/점선)·복잡한 고리계·손그림에서는 자주 틀립니다.
- 그래서 화면에 항상 **"AI 판독 결과 — 검수 필요"**와 신뢰도가 함께 뜨고,
  PubChem에서 실제로 대조된 구조식 그림·CAS를 **눈으로 확인한 뒤** 조회하도록 한 단계를 둡니다.
- 판독이 틀린 것 같으면 **직접 그리기** 탭을 쓰면 AI를 거치지 않아 정확합니다.

JSME는 `https://cdn.jsdelivr.net/npm/jsme-editor/jsme.nocache.js` 를 CDN에서 불러옵니다(설치·빌드 불필요).

## 맥미니에서 상시 운영하기

집에 맥미니를 두고 24시간 켜두면 Render 무료 플랜의 제약(15분 잠듦, 디스크 휘발)이
사라지고 **매일 자동 크롤**이 가능해진다. 밖에서는 Tailscale 로 접속한다.

### 1. 옮기기
프로젝트 폴더 전체를 복사한다(18MB 내외). 아래는 복사하지 않아도 된다.
`__pycache__/`, `.venv/`, `cache/`, `logs/`, `.env`

### 2. 설치 (한 번만)
```bash
bash scripts/macos_setup.sh      # 가상환경 + 라이브러리 + .env 틀 생성
open -e .env                     # AUTH_USER / AUTH_PASS / GEMINI_API_KEY 채우기
```

### 3. 실행
```bash
bash scripts/macos_run.sh        # http://localhost:8000
```

### 4. 잠자기 끄기 (중요)
잠들면 새벽 크롤이 돌지 않는다.
```bash
sudo pmset -a sleep 0 disablesleep 1   # 시스템 잠자기 끄기(화면은 꺼져도 됨)
sudo pmset -a autorestart 1            # 정전 복구 시 자동 부팅
```

### 5. 매일 자동 크롤
```bash
crontab -e
# 매일 새벽 3시 — 경로는 실제 위치로 바꿀 것
0 3 * * * /bin/bash ~/chem-relay/scripts/macos_daily_crawl.sh
```
대상은 `app/data/watchlist.txt` 와 `대상물질.xlsx` 에서 자동으로 읽고,
**새로 추가된 물질 + 30일 지난 자료**만 다시 모은다. 기록은 `logs/crawl-날짜.log`.

### 6. 밖에서 접속 (Tailscale)
맥미니·폰·아이패드에 각각 설치하고 같은 계정으로 로그인하면
`http://<맥미니이름>:8000` 으로 어디서나 접속된다. 공유기 포트를 열지 않아도 되고
CGNAT(한국 ISP 에 흔함)도 통과한다. 무료 개인 플랜은 **비상업적 용도** 한정이다.

> 포트를 직접 여는 방식은 권하지 않는다. 열어야 한다면 `AUTH_USER`/`AUTH_PASS` 는 필수다.

### 전기요금
M1 맥미니는 유휴 6.8W(Apple 공식). 이 용도는 거의 유휴라 **월 약 5kWh**,
누진 2단계 기준 **월 1,200~1,400원** 수준이다.

### 사전 크롤 — 소스별 탭으로 즉시 표시

조회할 때마다 13개 소스를 실시간으로 긁으면 **한 물질에 40초 이상** 걸린다.
그래서 PC에서 미리 모아 두고 서버는 읽기만 한다(참고 사이트 chem.iooo.pw 와 같은 구조).

```bash
py scripts/crawl_chem.py --file "D:\\받은파일함\\대상물질.xlsx"   # 엑셀 어느 칸에 있든 CAS 를 전부 찾아낸다
py scripts/crawl_chem.py --cas 71-43-2 108-88-3
py scripts/crawl_chem.py --file 목록.xlsx --limit 20              # 앞 20건만(시험)
py scripts/crawl_chem.py --file 목록.xlsx --refresh               # 이미 모은 것도 다시
```

### 크롤 완료 알림 (메일 → Claude Duet, 또는 카카오톡)

**메일 + Claude Duet:** 크롤이 끝나면 제목이 `[유해성 조회 콘솔] 크롤링 수집 완료 …` 인 메일을 보낸다.
Claude Duet 에 Gmail 을 연결해 두고 "이 제목 메일이 오면 알려줘"라고 해 두면 휴대폰으로 알려 준다.
맥미니 `.env` 에 `NOTIFY_EMAIL_TO=`(받을 주소), `SMTP_USER=`(보내는 계정), `SMTP_PASS=`(**앱 암호**).
받는 쪽만 Gmail 이면 되므로 보내는 계정은 어느 메일이어도 된다.

| 보내는 메일 | `SMTP_HOST` | 포트 | 앱 암호 받는 곳 |
|---|---|---|---|
| iCloud *(현재 설정)* | `smtp.mail.me.com` | 587 STARTTLS | account.apple.com → 로그인 및 보안 → 앱 암호 |
| Gmail | `smtp.gmail.com` *(기본값)* | 465 SSL | myaccount.google.com/apppasswords (2단계 인증 필요) |
| 네이버 | `smtp.naver.com` | 465 SSL | 메일 환경설정 → POP3/IMAP 켜기 (계정 비밀번호) |

포트는 호스트를 보고 정해지며, `SMTP_PORT` 로 덮어쓸 수 있다. 465 면 SSL, 그 밖은 STARTTLS 로 붙는다.
iCloud 는 `SMTP_USER` 가 Apple ID 가 아니라 `@icloud.com`·`@me.com`·`@mac.com` 주소여야 한다.
시험: `.venv/bin/python scripts/notify.py --test`

#### 카카오톡 나에게 보내기

매일 크롤이 끝나면 `scripts/notify.py` 가 저장 건수·새로 수집한 건수·실패 건수·GitHub 반영 결과를
카카오톡 '나와의 채팅'으로 보낸다. 설정 전이면 건너뛴다.
1. developers.kakao.com → 내 애플리케이션 → 앱 추가 → **REST API 키**를 맥미니 `.env` 에 `KAKAO_REST_KEY=` 로 저장
2. 카카오 로그인 활성화, Redirect URI 에 `https://localhost/kakao` 등록, 동의항목에서 **카카오톡 메시지 전송** 사용
3. 맥미니에서 `.venv/bin/python scripts/notify.py --setup` → 안내대로 로그인·코드 붙여넣기 (토큰은 `logs/.kakao_token.json`)

### 수집 자료 탭 — 유해성 분류표시 / 시험값

수집 자료는 두 탭으로 보여 준다. 소스별 원자료를 따로 두지 않고 두 탭 안에 녹였다.

**1) 유해성 분류표시** — 머리에 소스별 등재 현황·링크 띠. 표는 구분 × 분류 항목 × DB 이며,
각 칸에 정리한 구분과 **그 DB 의 원문**(H코드·CLP 약어·고시 절 번호)을 함께 둔다.
분류에 들어가지 않는 나머지(기본정보·등재 여부·지정물질)는 '그 밖의 수집 항목'으로 접어 둔다.

DB 열: 기후부 유해성심사 고시 · K-REACH · 안전보건공단 MSDS · EU CLP(조화/신고) · 호주 HCIS ·
덴마크 CLP · 일본 NITE 통합 GHS · IARC · US NTP.

**2) 시험값** — 독성(LD50·LC50·NOAEL 등) · 생태독성(어류·갑각류·조류) · 물리화학을
종·경로·값·단위·노출시간·출처로 나눠 보여 준다.

출처는 안전보건공단 MSDS(11·12번 절) · PubChem/HSDB · 미국 EPA ECOTOX · ECHA 등록자료(REACH) 넷이다.
ECHA 등록자료 값은 시험 한 건이 아니라 **등록자가 고른 대표값**(Key value for assessment)이므로,
개별 시험 조건까지 보려면 표의 링크로 해당 등록자료를 열어 확인한다.

정리 규칙은 `app/structured.py`. 저장된 원자료에서 읽을 때마다 계산한다.

| 주소 | 내용 |
|---|---|
| `GET /api/crawled/structured?q=CAS` | 정리표 JSON (classification · matrix · test_values · sources · other) |
| `GET /api/crawled/export.xlsx?cas=CAS,CAS` | 엑셀(분류표시 · 분류표시(원문) · 독성/생태독성 시험값 · 물리화학). cas 를 비우면 전체 |

#### 내장 대조 자료 (사이트를 긁지 않는다)

세 곳은 자료를 통째로 공개하므로, 조회할 때마다 사이트를 치는 대신 한 번 받아 내장해 두고
CAS 로 대조한다. 조회 실패가 없고 수집 속도에 영향이 없다.

| 자료 | 만드는 스크립트 | 결과 파일 | 수록 |
|---|---|---|---|
| 일본 NITE 통합 GHS 분류 | `scripts/build_nite_ghs.py` | `app/data/nite_ghs.json` | 3,170 물질 |
| 미국 EPA ECOTOX 생태독성 시험값 | `scripts/build_ecotox.py` | `app/data/ecotox.json` | 274 물질 · 3,418건 |
| ECHA 등록자료(REACH) 핵심값 | `scripts/build_echa_dossier.py` | `app/data/echa_dossier.json` | 아래 참조 |

ECOTOX 는 DB 전체를 압축파일(약 137MB)로 공개한다. 받은 뒤 수집 대상에 있는 물질만,
규제에 쓰는 지표(LC50·EC50·NOEC·LOEC·NOEL·LOEL·EC10·LC10)만 추려 약 0.6MB 로 줄인다.
어류·갑각류·조류와 OECD 표준 시험종을 앞에 두고 물질당 40건까지 남긴다.
수집 대상이 늘면 다시 돌리면 된다(분기마다 갱신되므로 가끔 다시 받는 것도 좋다).

ECHA 등록자료는 압축파일이 아니라 물질마다 정적 HTML 묶음으로 올라와 있다.

```
https://chem.echa.europa.eu/html-pages-v2/<자료ID>/index.html        ← 목차
https://chem.echa.europa.eu/html-pages-v2/<자료ID>/documents/<문서키>.html
```

`<자료ID>` 는 공개 REST(`api-substance` → `api-dossier-list`)로 CAS 에서 찾는다. 로그인·API 키가 없다.
각 절의 **요약 문서(endpoint summary)** 에 있는 `Key value for assessment` 만 읽는다 —
등록자가 그 물질의 대표값으로 고른 수치다. 개별 시험기록 수백 건은 담지 않는다.
가져오는 절은 4장(물리화학) · 6.1~6.3(생태독성) · 7.2·7.5·7.7·7.8(독성)이다.

```bash
.venv/bin/python scripts/build_echa_dossier.py                # 전체(수 시간)
.venv/bin/python scripts/build_echa_dossier.py --cas 71-43-2  # 한 물질만 확인
.venv/bin/python scripts/build_echa_dossier.py --resume       # 중단분부터 이어서
```

전체 수집은 몇 시간 걸리므로 50건마다 중간 저장하고 `--resume` 으로 이어 받는다.
`checked` 에 '봤지만 등록자료가 없던' CAS 를 적어 두어 다시 조회하지 않는다.
매일 크롤 끝에 `--resume` 으로 한 번 더 돌아 새로 들어온 물질만 채운다.

> **이용약관** — ECHA Legal notice 4.1.1 은 자료의 내려받기·재사용을 허용하되
> ① ECHA 가 책임지지 않음을 인정할 것 ② 내용을 바꾸지 말 것
> ③ `Source: European Chemicals Agency, https://chem.echa.europa.eu` 를 **사본마다 표시할 것**
> 을 조건으로 한다. 결과 파일(`attribution`)과 시험값 탭 아래에 이 문구를 넣어 두었다.
>
> 같은 조항은 **DB 의 전부 또는 상당 부분의 복제**를 사전 서면 허가 없이 금지하고, ECHA 가
> 체계적 자동수집을 차단할 수 있다고 적고 있다. 지금 받는 것은 등록물질 전체(약 2만 3천 종)가
> 아니라 **우리 수집 대상에 있는 물질의 요약 대표값**뿐이다. 수집 대상을 크게 늘릴 때는
> ECHA 에 사전 허가를 요청하는 편이 안전하다.

안전보건공단은 MSDS 상세에서 GHS 분류와 국내 시험값(11번 독성·12번 환경)까지 읽는다.

시험값은 PubChem(HSDB 등 원출처 표기)과 안전보건공단 MSDS 에서 받는다. 새 물질은 크롤 때 함께, 이미 수집한 물질은
`.venv/bin/python scripts/backfill.py tests kosha nite` 로 보충한다(크롤과 같은 잠금 사용).

### 수집 대상 공용 목록

화면의 **＋ 수집 대상에 추가** 버튼으로 담은 물질은 모든 사용자가 함께 보는 공용 목록에 저장된다
(Render·맥미니 어디서 담아도 같은 목록). 저장소는 덴마크 중계 Worker 의 Cloudflare D1(무료)이라
`DENMARK_RELAY_URL` / `DENMARK_RELAY_TOKEN` 만 있으면 되고, 매일 크롤이 `scripts/fetch_watchlist.py` 로
이 목록을 읽어 함께 수집한다. 예전처럼 브라우저에만 담아 둔 항목은 처음 접속할 때 공용 목록으로 옮겨진다.

결과는 `app/data/crawled.json` 에 쌓이고, 이 파일을 GitHub 에 올리면 Render 가 그대로 읽는다.
매일 크롤이 끝나면 `scripts/push_crawled.sh` 가 이 파일만 커밋해 GitHub 에 자동으로 올린다(Render 자동 재배포).
바뀐 게 없으면 건너뛰고, push 가 실패하면 다음 회차에 다시 올린다. 끄려면 `.env` 에 `AUTO_PUSH=0`.
기록은 `logs/crawl-날짜.log` 의 `[push]` 줄.

- **이어하기** — 이미 수집한 CAS 는 건너뛴다. 중간에 끊겨도 몇 건마다 저장되므로 다시 돌리면 이어서 간다.
- **속도** — 물질당 약 25초(소스 13개 병렬 + 예의상 대기). 100건이면 약 45분, 500건이면 약 3.5시간.
- **PubChem 속도제한** — 공식 한도가 초당 5건·분당 400건이라 넘기면 `503 PUGREST.ServerBusy` 가 오고
  기본정보·물성이 통째로 빈다. 요청을 동시 3건·최소 0.25초 간격으로 맞추고 503 이면 재시도한다.
  그래도 연속 3건 실패하면 90초 쉬었다 간다(밤새 빈 레코드만 쌓이는 것을 막기 위함).

화면에서는 결과가 **소스별 탭 + `구분 | 결과 | 조회시간 | 링크 | 내용` 표**로 뜬다.
수집되지 않은 물질은 "아직 수집되지 않은 물질입니다" 로 안내하고, 기존처럼 실시간 조회가 함께 돈다.

| 파일 | 역할 |
|---|---|
| `scripts/crawl_chem.py` | 크롤러(CLI). 기존 `fetch_*` 함수를 그대로 재사용 |
| `app/crawl_store.py` | 저장 형식 + '조회결과 → 표의 행' 변환 + 서버 쪽 읽기 |
| `app/data/crawled.json` | 수집 결과(크롤러가 생성) |
| `GET /api/crawled?q=CAS` | 수집 자료 조회 · `GET /api/crawled/stats` 수집 현황 |

### 국내 공식 정보 — 한국환경공단 오픈API (공공데이터포털)

[한국환경공단_화학물질 정보 조회 서비스](https://www.data.go.kr/data/15149420/openapi.do)로
**KE번호(고유번호)·물질명(국문/영문)·분자식·분자량·물질분류**를 국내 공식 출처에서 가져와
**1번 화학물질 기본정보**에 표시합니다.

가장 큰 쓸모는 **교차검증**입니다. 이 앱은 평소 내장 고시파일(`app/data/existing_chemicals.json`)로
기존/신규를 판정하는데, 공식 API가 **KE번호를 주는데 내장 파일은 '기존'이 아니라고 본 경우**
불일치 경고를 띄우고 "공식 API 결과를 우선 검토하라"고 안내합니다(내장 고시파일이 최신이 아닐 수 있으므로).

**설정**
1. 공공데이터포털에서 위 서비스에 **활용신청** → 승인
2. Render 대시보드 → Environment → `KECO_API_KEY`에 인증키 입력
3. 키가 없으면 이 블록은 아예 표시되지 않고, 나머지 기능은 그대로 동작합니다.

> 요청 주소는 `…/ncissbstn/chemSbstnList`, 검색은 `searchGubun=2`(CAS)·`searchNm` 입니다(공식 명세).
> `KECO_NCIS_URL` 에 `/chemSbstnList` 를 빼고 넣어도 코드가 붙여 줍니다.

### 초록누리 — 생활화학제품 안전정보 (실시간)

조회 화면의 세 번째 탭 **초록누리**. 출처는 기후에너지환경부 초록누리(ecolife.mcee.go.kr) OPEN API
([개발자 메뉴얼](https://ecolife.mcee.go.kr/doc/%EC%B4%88%EB%A1%9D%EB%88%84%EB%A6%AC_OPEN_API_%EA%B0%9C%EB%B0%9C%EC%9E%90_%EB%A9%94%EB%89%B4%EC%96%BC.pdf)).
**초록누리는 일괄 수집(크롤링)을 제한하므로 색인을 만들지 않고, 화면에서 요청할 때만 호출한다**
(같은 요청은 서버가 6시간 재사용).

| 하위 탭 | 내용 | 호출 |
|---|---|---|
| 물질정보 | CAS 로 자동 조회 — 규제현황·GHS·노출기준·인체/환경 유해성·응급조치·배출량 | 1회 |
| 제품 검색 | 제품명(생활화학제품·전성분공개·안전확인대상 신고/승인) 또는 업체명(신고/승인)으로 검색 → 제품을 열면 함유성분을 불러와 **조회 중인 물질 포함 여부** 표시 | 검색 2~4회, 열 때 1~6회 |
| 위반제품 검색 | 국내·해외 위반제품을 제품명으로 검색(비우면 최근 목록) → 열면 위반내용·처분 | 검색 2회, 열 때 1회 |

API 에 "CAS → 함유 제품", "물질명 → 위반제품" 검색은 없다. 그래서 제품·위반제품은 이름으로 찾고,
열어 본 건에 대해서만 조회 물질이 들어 있는지 확인한다.
`ERROR00040`(서비스 승인 이전)이 나오면 초록누리에서 키 승인이 아직 안 된 것이다.

### 물리화학적 특성 — PubChem + EPA EPI Suite

**1번 화학물질 기본정보**에 옥탄올-물 분배계수(log Kow)·끓는점·증기압을 표시합니다.

1. **1순위 PubChem 실험값** — PUG-View에서 항목별로 가져오며, HSDB·ICSC·CAMEO 등
   **원출처를 함께 표기**합니다. 값이 여러 개면 대표값 1개 + "다른 출처"로 최대 2개를 더 보여줍니다.
2. **2순위 EPA EPI Suite** — PubChem에 없는 항목만 `https://episuite.dev/api/submit` 공개 API로 보완합니다.
   EPI Suite는 **실측**(문헌 측정값)과 **추정**(모델 예측)을 구분해 주므로 화면에도 배지로 구분 표시하고,
   실측값이 있을 때는 모델 추정값도 함께 보여줍니다.

세 항목을 PubChem에서 모두 찾으면 EPI Suite는 호출하지 않습니다(불필요한 외부 호출 방지).
인증·API 키가 필요 없으며, 사이트 개편 시 `fetch_phys_props()` / `fetch_episuite()`만 고치면 됩니다.

### 국내 DB 스크래핑 — 화학물질정보처리시스템(KREACH)
`app/main.py`의 `fetch_kreach(cas, name)` 함수가 KREACH 정보공개 화면(검색→상세)을
대신 조회해 신고ㆍ등록 정보의 유해성 분류·표시, 용도정보를 가져옵니다(`beautifulsoup4` 사용).
공개 API가 없어 실제 사이트의 검색 폼 POST를 재현하는 방식이라, 정부 사이트 개편 시
`fetch_kreach()`와 `_kreach_parse_tab()`만 고치면 되도록 분리해 뒀습니다.

### 덴마크 CLP 중계 — Cloudflare Workers (무료)

덴마크 환경청 사이트(`clp-vejlliste.mst.dk`)가 일부 네트워크를 방화벽에서 막는다(맥미니 한국 IP·Render·미국 대역 등은
접속 불가, 유럽 일부·Cloudflare 는 가능). 그래서 `relay/denmark-clp-worker.js` 를 Cloudflare Workers 무료 요금제에 올려
그 서버를 거쳐 조회한다.

* 이 Worker 는 덴마크 사이트로만 전달하고, 비밀 토큰(`X-Relay-Token`)이 맞는 요청만 받는다.
* 앱 환경변수 `DENMARK_RELAY_URL`, `DENMARK_RELAY_TOKEN` 이 있으면 중계를 쓰고, 없으면 직접 접속한다.
* 다시 배포: `cd relay && npx wrangler deploy` / 토큰 교체: `npx wrangler secret put RELAY_TOKEN`(앱 `.env` 도 같은 값으로)
* 덴마크 목록은 **EU 조화분류(CLH)가 없는 물질**의 권고 분류라서, 벤젠·폼알데하이드처럼 CLH 가 있는 물질은 원래 결과가 없다.

### 기타 국외 유해성 분류 및 표시
엑셀('(참고) 분류표시' 시트 1행)로 제공된 국외 DB 링크에서 찾아 표시합니다.
EU CLP(ECHA CHEM)·IARC·NTP·NITE·KOSHA·HCIS 등은 실시간 조회하고,
자동 조회가 안 되는 DB는 링크로 직접 확인하도록 안내합니다(미리 추출한 스냅샷은 사용하지 않음).

---

## 문제 해결
- **배포 후 접속이 안 됨** → Render 대시보드에서 서비스 상태가 `Live`인지, 빌드/배포 로그(Logs 탭)에 에러가 없는지 확인.
- **첫 요청이 느림** → 무료 플랜은 트래픽이 없으면 슬립되어 재기동에 시간이 걸립니다(정상).
- **조회가 느리거나 실패** → Render 서버가 외부 인터넷에 나갈 수 있어야 합니다(PubChem·CAS Common Chemistry·KREACH 접속 필요). 첫 조회 후에는 캐시로 빨라집니다.
- **"자세히 생성"이 안 됨** → `GEMINI_API_KEY` 환경변수가 비어있는지 확인(Environment 탭).
- **UVCB(석유유분 등)** → PubChem·CAS Common Chemistry에 구조 레코드가 없어 "레코드 없음"으로 표시됩니다.
  이는 정상이며, 해당 물질은 DB 링크로 확인하는 것이 맞습니다.

---

## (참고, 현재 미사용) NAS 자체 호스팅
이 프로젝트는 원래 Synology NAS(Container Manager) 자체 호스팅용으로도 만들어졌으나,
현재는 Render로 운영 중이라 NAS 배포는 사용하지 않습니다. `docker-compose.yml`이
그 흔적으로 남아있으며, 나중에 NAS로 옮길 때 참고할 수 있도록 환경변수만 최신 코드에
맞춰(`GEMINI_*`, `CAS_CC_API_KEY`) 정리해 뒀습니다. Render 배포에는 이 파일이 사용되지 않습니다.

---

## 총칭명 검토 (자료보호 신청)

검색창 옆 **✎ 총칭명 검토** 버튼으로 엽니다. 화평법 자료보호 신청 시 업체가 낸 화학물질명과 희망 총칭명이 적합한지 검토합니다.

- **입력**: 화학물질명·총칭명(필수), 구조식 그림/PDF·CAS No.·비고(선택). 구조식이 없으면 화학물질명에서 구조를 도출해 검토합니다.
- **결과**: 종합 판정(적합/부적합/판단곤란) → 구조 → 화학물질명 검토(문제 부분 강조·권장 명칭) → 총칭명 검토(원 명칭 ↔ 총칭명 대응표, 위반 조항·사유·수정 방향, 기준에 맞는 예시) → 보완요청 문안 초안.
- **기준**: 「자료보호요청서의 작성방법 및 보호자료 관리방법 등에 관한 규정」 [별표 1] 총칭명의 명명방법, 안전보건공단 Lexicon guide 적용 안내서(2023.12.21). 판정 기준 문구는 `app/data/generic/rules.md` 에 있으며 이 파일만 고치면 반영됩니다.
- **동작**: `POST /api/generic-review`. 자동 형식점검은 API 키 없이 동작하고, AI 검토는 `GEMINI_API_KEY` 가 있을 때 수행됩니다.
- **유의**: AI 검토를 켜면 명칭과 구조식 파일이 이 서버를 거쳐 Google Gemini 로 전송됩니다. 보호 대상 자료이므로 외부 전송이 허용되는지 먼저 확인하고, 공개 주소로 배포했다면 `AUTH_USER`/`AUTH_PASS` 접속 잠금을 켜세요. 검토 결과는 캐시에 저장하지 않습니다.
