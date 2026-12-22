// 이슈 흐름에서 뺀 이슈 (S68) — 이슈마다 KV 칸 하나(flow-hide:<id>)라 다른 기기의 빼기를 덮어쓰지 않는다
//
// GET  /flow-hide  → {ok, hidden: {"t12": "이름"}}
// POST /flow-hide  본문 {"v":1, "ops":[{"id":"t12", "h":true, "n":"이름", "k":"변경 번호"}]} → {ok, now: {"t12": true}}  (now = 이 요청 뒤의 상태 — 바로 이어 GET 하면 옛 값이 올 수 있어 같이 준다)
// 나중에 닿은 것이 이긴다. 같은 변경 번호(k)가 다시 오면 무시 — 응답을 못 받은 기기가 며칠 뒤 옛 변경을 또 보내도
// 그 사이 다른 기기에서 되돌린 것을 덮지 않게. 그래서 되돌려도 칸을 지우지 않고 h:false 로 남긴다 (1년 뒤 저절로 지워짐)
export const MAX_BODY = 32768, MAX_OPS = 50, MAX_NAME = 60, KEEP_K = 8;
const PRE = "flow-hide:", TTL = 365 * 86400;

export function validateOps(body) {
  if (!body || typeof body !== "object" || body.v !== 1 || !Array.isArray(body.ops)) return { error: "v 는 1, ops 는 목록" };
  if (!body.ops.length || body.ops.length > MAX_OPS) return { error: "ops 는 1~" + MAX_OPS + "개" };
  const ops = [];
  for (const o of body.ops) {
    if (!o || typeof o !== "object") return { error: "op 가 객체가 아님" };
    if (typeof o.id !== "string" || !/^t[0-9]{1,6}$/.test(o.id)) return { error: "id 형식" };
    if (typeof o.h !== "boolean") return { error: "h 는 참거짓" };
    if (typeof o.k !== "string" || !/^[A-Za-z0-9-]{8,40}$/.test(o.k)) return { error: "k 는 영문·숫자 8~40자" };
    const n = typeof o.n === "string" ? o.n.trim() : "";
    if (n.length > MAX_NAME || (o.h && !n)) return { error: "이름은 1~" + MAX_NAME + "자" };
    ops.push({ id: o.id, h: o.h, n, k: o.k });
  }
  return { ops };
}

export async function handleFlowHide(req, env, json) {
  if (!env.PREFS) return json({ ok: false, reason: "저장소 없음" }, 501);
  if (req.method === "GET") {
    const hidden = {};
    let cursor;
    do {
      const got = await env.PREFS.list({ prefix: PRE, cursor });
      for (const x of got.keys) if (x.metadata && x.metadata.h) hidden[x.name.slice(PRE.length)] = x.metadata.n || "";
      cursor = got.list_complete ? undefined : got.cursor;
    } while (cursor);
    return json({ ok: true, hidden }, 200);
  }
  const text = await req.text();
  if (text.length > MAX_BODY) return json({ ok: false, reason: "본문이 너무 큼" }, 413);
  let body;
  try { body = JSON.parse(text); } catch (e) { body = null; }
  const got = validateOps(body);
  if (got.error) return json({ ok: false, reason: got.error }, 400);
  const now = {};
  for (const o of got.ops) {
    const old = (await env.PREFS.getWithMetadata(PRE + o.id)).metadata || { k: [] };
    const seen = Array.isArray(old.k) ? old.k : [];
    if (seen.includes(o.k)) { now[o.id] = !!old.h; continue; }
    now[o.id] = o.h;
    await env.PREFS.put(PRE + o.id, "1", { expirationTtl: TTL, metadata: { h: o.h, n: o.n || old.n || "", k: [...seen, o.k].slice(-KEEP_K) } });
  }
  return json({ ok: true, now }, 200);
}
