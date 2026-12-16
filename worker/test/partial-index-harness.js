// 실제 index.js 에 가짜 원문 사이트를 물린 시험용 Worker (S67) — 시험에서만, 배포 안 함
import app from "../src/index.js";

export default {
  async fetch(req, env, ctx) {
    const desc = new URL(req.url).searchParams.get("url").includes("desc") ? `<meta property="og:description" content="지어낸 설명입니다. 시험용이며 실제 기사의 요약이 아닙니다.">` : "";
    globalThis.fetch = async () => new Response(`<html><head><title>지어낸 제목</title><meta property="og:type" content="article">${desc}</head><body><main></main></body></html>`, { headers: { "content-type": "text/html" } });
    return app.fetch(req, env, ctx);
  },
};
