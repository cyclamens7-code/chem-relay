"""크롤 수집이 끝나면 휴대폰으로 알림을 보낸다.

  · 메일(Gmail) — Claude Duet 이 Gmail 을 지켜보다가 휴대폰으로 알려 준다.
      .env: NOTIFY_EMAIL_TO=받을주소  SMTP_USER=보내는 계정  SMTP_PASS=앱 암호
            다른 메일 쓰면 SMTP_HOST(+필요시 SMTP_PORT). 465=SSL, 그 밖=STARTTLS
      제목은 항상 "[유해성 조회 콘솔] 크롤링 수집 완료 …" 로 시작한다.
  · 카카오톡 '나에게 보내기' (아래 KAKAO_* 설정). 둘 다 설정하면 둘 다 보낸다.

macos_daily_crawl.sh 가 크롤 끝에 부른다:
    python scripts/notify.py --before 2781 --log logs/crawl-20261216.log

처음 한 번 설정:  python scripts/notify.py --setup   (아래 순서 안내가 나온다)
시험 발송:        python scripts/notify.py --test

필요한 것: .env 의 KAKAO_REST_KEY (카카오 개발자 앱의 REST API 키).
로그인 토큰은 logs/.kakao_token.json 에 저장(깃에 올라가지 않음). 접근 토큰은 몇 시간,
갱신 토큰은 약 2개월 유효하며, 보낼 때마다 자동 갱신하므로 매일 크롤이 돌면 계속 이어진다.
설정이 없으면 조용히 건너뛴다(크롤에는 영향 없음).
"""
import argparse, json, os, pathlib, re, sys, time
import httpx

ROOT = pathlib.Path(__file__).resolve().parent.parent
TOKEN_FILE = ROOT / "logs" / ".kakao_token.json"
STORE = ROOT / "app" / "data" / "crawled.json"
REDIRECT = os.getenv("KAKAO_REDIRECT_URI", "https://localhost/kakao")
SITE = os.getenv("NOTIFY_LINK", "https://keco-chem.onrender.com")


def _load_env():
    """직접 실행할 때도 .env 를 읽는다(크롤 스크립트에서는 이미 읽혀 있음)."""
    try:
        for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
            k, sep, v = line.strip().partition("=")
            if sep and not k.startswith("#") and k not in os.environ:
                os.environ[k] = v.strip().strip('"').strip("'")
    except FileNotFoundError:
        pass


_load_env()


def rest_key() -> str:
    return os.getenv("KAKAO_REST_KEY", "").strip()


def save_token(d: dict):
    old = load_token()
    d = {**old, **d, "saved_at": int(time.time())}
    TOKEN_FILE.parent.mkdir(exist_ok=True)
    TOKEN_FILE.write_text(json.dumps(d), encoding="utf-8")
    os.chmod(TOKEN_FILE, 0o600)


def load_token() -> dict:
    try:
        return json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def refresh() -> str:
    t = load_token()
    if not t.get("refresh_token"):
        raise RuntimeError("카카오 로그인 토큰 없음 — python scripts/notify.py --setup 을 먼저 하세요")
    r = httpx.post("https://kauth.kakao.com/oauth/token", timeout=15, data={
        "grant_type": "refresh_token", "client_id": rest_key(), "refresh_token": t["refresh_token"]})
    d = r.json()
    if "access_token" not in d:
        raise RuntimeError(f"카카오 토큰 갱신 실패: {d.get('error_description') or d}")
    save_token(d)          # 갱신 토큰이 새로 오면(만료 1개월 전부터) 같이 저장된다
    return d["access_token"]


def send(text: str):
    token = refresh()
    tmpl = {"object_type": "text", "text": text[:200],
            "link": {"web_url": SITE, "mobile_web_url": SITE}, "button_title": "콘솔 열기"}
    r = httpx.post("https://kapi.kakao.com/v2/api/talk/memo/default/send", timeout=15,
                   headers={"Authorization": f"Bearer {token}"},
                   data={"template_object": json.dumps(tmpl, ensure_ascii=False)})
    if r.status_code != 200 or r.json().get("result_code") != 0:
        raise RuntimeError(f"카카오톡 발송 실패: HTTP {r.status_code} {r.text[:200]}")


def setup():
    if not rest_key():
        sys.exit("먼저 .env 에 KAKAO_REST_KEY=<REST API 키> 를 넣으세요.")
    url = ("https://kauth.kakao.com/oauth/authorize?response_type=code"
           f"&client_id={rest_key()}&redirect_uri={REDIRECT}&scope=talk_message")
    print("1) 아래 주소를 브라우저에서 열고 카카오 로그인 → '카카오톡 메시지 전송' 동의\n")
    print("   " + url + "\n")
    print(f"2) 동의 후 {REDIRECT}?code=... 로 이동하며 '연결할 수 없음'이 떠도 정상입니다.")
    print("   주소창의 code= 뒤 값(또는 주소 전체)을 아래에 붙여넣으세요.\n")
    raw = input("code: ").strip()
    m = re.search(r"code=([^&\s]+)", raw)
    code = m.group(1) if m else raw
    r = httpx.post("https://kauth.kakao.com/oauth/token", timeout=15, data={
        "grant_type": "authorization_code", "client_id": rest_key(),
        "redirect_uri": REDIRECT, "code": code})
    d = r.json()
    if "refresh_token" not in d:
        sys.exit(f"토큰 발급 실패: {d.get('error_description') or d}")
    save_token(d)
    send("✅ 유해성 조회 콘솔 — 카카오톡 알림 연결 완료")
    print("\n완료 — 카카오톡 '나와의 채팅'에 시험 메시지를 보냈습니다.")


def summary(before: int, log: str) -> str:
    try:
        data = json.loads(STORE.read_text(encoding="utf-8"))
    except Exception:
        data = {}
    total = len(data)
    errs = sum(1 for r in data.values() if isinstance(r, dict) and r.get("errors"))
    lines = [f"🧪 크롤링 수집 완료 ({time.strftime('%m/%d %H:%M')})",
             f"· 저장 {total:,}건 (이번에 새로 {max(total - before, 0):,}건)",
             f"· 일부 조회 실패 {errs:,}건 — 다음 날 자동 재시도"]
    tail = ""
    try:
        tail = pathlib.Path(log).read_text(encoding="utf-8")[-4000:]
    except Exception:
        pass
    if "크롤이 오류로 끝남" in tail:
        lines.append("· ⚠️ 크롤이 오류로 중단됨 — 로그 확인 필요")
    pushes = re.findall(r"\[push\] (.+)", tail)
    if pushes:
        lines.append("· GitHub/Render: " + pushes[-1])
    return "\n".join(lines)


def send_mail(subject: str, body: str):
    import smtplib, ssl
    from email.message import EmailMessage
    user, pw = os.getenv("SMTP_USER", "").strip(), os.getenv("SMTP_PASS", "").replace(" ", "").strip()
    m = EmailMessage()
    m["Subject"] = subject
    m["From"] = os.getenv("SMTP_FROM", "").strip() or user
    m["To"] = os.getenv("NOTIFY_EMAIL_TO", "").strip()
    m.set_content(body + f"\n\n콘솔: {SITE}\n(맥미니 자동 크롤 알림 — scripts/notify.py)")
    host = os.getenv("SMTP_HOST", "smtp.gmail.com")
    port = int(os.getenv("SMTP_PORT", "587" if "me.com" in host else "465"))
    ctx = ssl.create_default_context()
    # 465=SSL(Gmail·네이버), 587=STARTTLS(iCloud 등). 포트로 가린다.
    if port == 465:
        with smtplib.SMTP_SSL(host, port, context=ctx, timeout=20) as s:
            s.login(user, pw)
            s.send_message(m)
    else:
        with smtplib.SMTP(host, port, timeout=20) as s:
            s.ehlo()
            s.starttls(context=ctx)
            s.ehlo()
            s.login(user, pw)
            s.send_message(m)


def mail_ready() -> bool:
    return all(os.getenv(k, "").strip() for k in ("NOTIFY_EMAIL_TO", "SMTP_USER", "SMTP_PASS"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--setup", action="store_true")
    ap.add_argument("--test", action="store_true")
    ap.add_argument("--before", type=int, default=0)
    ap.add_argument("--log", default="")
    a = ap.parse_args()
    if a.setup:
        return setup()
    text = "🔔 시험 알림 — 유해성 조회 콘솔" if a.test else summary(a.before, a.log)
    kakao = bool(rest_key() and load_token().get("refresh_token"))
    if not (kakao or mail_ready()):
        print("[notify] 알림 미설정(메일·카카오톡) — 건너뜀")
        return
    if mail_ready():
        first = text.splitlines()[0]
        subject = "[유해성 조회 콘솔] " + ("시험 알림" if a.test else re.sub(r"^\W+\s*", "", first))
        try:
            send_mail(subject, text)
            print("[notify] 메일 보냄")
        except Exception as e:
            print(f"[notify] 메일 발송 실패: {type(e).__name__}: {e}")
    if kakao:
        try:
            send(text)
            print("[notify] 카카오톡 알림 보냄")
        except Exception as e:
            print(f"[notify] {e}")


if __name__ == "__main__":
    main()
