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
const TARGET = "https://clp-vejlliste.mst.dk";
const ALLOWED_PATHS = ["/", "/default.aspx"];

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === "/health") return new Response("ok");
    if (!env.RELAY_TOKEN || request.headers.get("X-Relay-Token") !== env.RELAY_TOKEN)
      return new Response("forbidden", { status: 403 });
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
