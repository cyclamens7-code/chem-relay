// 덴마크 CLP(clp-vejlliste.mst.dk) 중계 — Cloudflare Workers 무료 요금제용.
//
// 덴마크 환경청 사이트가 일부 네트워크(맥미니·Render 포함)를 방화벽에서 막고 있어
// Cloudflare 네트워크를 거쳐 조회한다. 이 Worker 는 오직 clp-vejlliste.mst.dk 로만
// 전달하고, 비밀 토큰(RELAY_TOKEN)이 맞는 요청만 받는다(아무나 쓰는 공개 프록시가 되지 않게).
//
// 배포: Cloudflare 대시보드 → Workers → 새 Worker → 이 코드 붙여넣기 → 배포
//       Settings → Variables and Secrets → Secret "RELAY_TOKEN" 추가
// 앱 .env:  DENMARK_RELAY_URL=https://<worker 이름>.<계정>.workers.dev
//           DENMARK_RELAY_TOKEN=<위와 같은 값>
//
// 같은 Worker 가 "수집 대상 공용 목록"도 맡는다(/watchlist, D1 데이터베이스 binding "DB").
// Render 는 디스크가 재배포 때마다 지워져서, 여러 사람이 담은 목록을 여기 모아 둔다.
//   GET    /watchlist            → {items:[{cas,name,added_at,added_from}]}
//   POST   /watchlist            ← {cas,name,from}   (이미 있으면 그대로)
//   DELETE /watchlist?cas=...
const TARGET = "https://clp-vejlliste.mst.dk";
const ALLOWED_PATHS = ["/", "/default.aspx"];

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === "/health") return new Response("ok");
    if (!env.RELAY_TOKEN || request.headers.get("X-Relay-Token") !== env.RELAY_TOKEN)
      return new Response("forbidden", { status: 403 });
    if (url.pathname === "/watchlist") return watchlist(request, env, url);
    if (!ALLOWED_PATHS.includes(url.pathname.toLowerCase()))
      return new Response("not allowed", { status: 404 });
    if (!["GET", "POST"].includes(request.method))
      return new Response("method not allowed", { status: 405 });

    const headers = new Headers();
    for (const h of ["content-type", "cookie", "accept", "accept-language"]) {
      const v = request.headers.get(h);
      if (v) headers.set(h, v);
    }
    headers.set("user-agent", "chem-relay/1.0 (+cloudflare-worker)");
    try {
      const upstream = await fetch(TARGET + url.pathname + url.search, {
        method: request.method,
        headers,
        body: request.method === "POST" ? await request.arrayBuffer() : undefined,
        redirect: "follow",
      });
      const out = new Headers();
      for (const h of ["content-type", "set-cookie"]) {
        const v = upstream.headers.get(h);
        if (v) out.set(h, v);
      }
      out.set("x-relay-upstream-status", String(upstream.status));
      return new Response(upstream.body, { status: upstream.status, headers: out });
    } catch (e) {
      return new Response("upstream error: " + (e && e.message), { status: 502 });
    }
  },
};

// ── 수집 대상 공용 목록 ─────────────────────────────────────────────
const CAS_RE = /^\d{2,7}-\d{2}-\d$/;
const json = (o, status = 200) =>
  new Response(JSON.stringify(o), { status, headers: { "content-type": "application/json; charset=utf-8" } });
let tableReady = false;

async function watchlist(request, env, url) {
  if (!env.DB) return json({ error: "D1 binding DB 없음" }, 500);
  if (!tableReady) {
    await env.DB.prepare(`CREATE TABLE IF NOT EXISTS watchlist (
      cas TEXT PRIMARY KEY, name TEXT DEFAULT '', added_at TEXT NOT NULL, added_from TEXT DEFAULT '')`).run();
    tableReady = true;
  }
  if (request.method === "GET") {
    const { results } = await env.DB.prepare(
      "SELECT cas, name, added_at, added_from FROM watchlist ORDER BY added_at").all();
    return json({ items: results });
  }
  if (request.method === "POST") {
    let b;
    try { b = await request.json(); } catch { return json({ error: "JSON 아님" }, 400); }
    const cas = String(b.cas || "").trim();
    if (!CAS_RE.test(cas)) return json({ error: "CAS 형식 아님" }, 400);
    const name = String(b.name || "").slice(0, 200), from = String(b.from || "").slice(0, 40);
    const at = new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 16).replace("T", " "); // KST
    const r = await env.DB.prepare(
      "INSERT OR IGNORE INTO watchlist (cas, name, added_at, added_from) VALUES (?, ?, ?, ?)")
      .bind(cas, name, at, from).run();
    return json({ ok: true, added: (r.meta && r.meta.changes) > 0 });
  }
  if (request.method === "DELETE") {
    const cas = (url.searchParams.get("cas") || "").trim();
    if (!CAS_RE.test(cas)) return json({ error: "CAS 형식 아님" }, 400);
    await env.DB.prepare("DELETE FROM watchlist WHERE cas = ?").bind(cas).run();
    return json({ ok: true });
  }
  return json({ error: "method not allowed" }, 405);
}
