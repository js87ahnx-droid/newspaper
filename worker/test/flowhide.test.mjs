// 이슈 흐름 빼기 저장 시험 (S68)
import { test } from "node:test";
import assert from "node:assert/strict";
import { handleFlowHide } from "../src/flowhide.js";

const json = (body, status) => ({ status, body });
function kv() {
  const m = new Map();
  return { m,
    getWithMetadata: async (k) => ({ value: m.has(k) ? "1" : null, metadata: m.get(k) || null }),
    put: async (k, v, o) => { assert.ok(JSON.stringify(o.metadata).length <= 1024); m.set(k, o.metadata); },
    // 두 개씩 나눠 준다 (cursor)
    list: async ({ prefix, cursor }) => { const ks = [...m.keys()].filter((k) => k.startsWith(prefix)), i = +(cursor || 0);
      return { keys: ks.slice(i, i + 2).map((name) => ({ name, metadata: m.get(name) })), list_complete: i + 2 >= ks.length, cursor: String(i + 2) }; } };
}
const call = (env, method, body) => handleFlowHide({ method, text: async () => (typeof body === "string" ? body : JSON.stringify(body)) }, env, json);
let seq = 0;
const op = (id, h = true, k) => ({ id, h, n: "이름" + id, k: k || "change-" + String(++seq).padStart(4, "0") });
const post = (env, ...ops) => call(env, "POST", { v: 1, ops });
const hidden = async (env) => Object.keys((await call(env, "GET")).body.hidden).sort();

test("빼고 되돌리기, 여러 쪽 목록", async () => {
  const env = { PREFS: kv() };
  assert.equal((await post(env, op("t1"), op("t2"), op("t3"))).status, 200);
  assert.deepEqual(await hidden(env), ["t1", "t2", "t3"]);
  assert.equal((await call(env, "GET")).body.hidden.t1, "이름t1");
  await post(env, op("t2", false));
  assert.deepEqual(await hidden(env), ["t1", "t3"]);
});

test("늦게 다시 온 같은 변경은 무시 — 다른 기기의 되돌리기가 남는다", async () => {
  const env = { PREFS: kv() }, a = op("t1");
  await post(env, a);
  await post(env, op("t1", false));
  assert.deepEqual((await post(env, a)).body, { ok: true, now: { t1: false } });   // 지금 상태를 알려 준다
  assert.deepEqual(await hidden(env), []);
  await post(env, op("t1"));
  assert.deepEqual(await hidden(env), ["t1"]);
});

test("서로 다른 이슈의 동시 요청이 덮어쓰지 않는다", async () => {
  const env = { PREFS: kv() };
  await Promise.all([post(env, op("t1")), post(env, op("t2"))]);
  assert.deepEqual(await hidden(env), ["t1", "t2"]);
});

test("틀린 것 하나면 400 이고 아무것도 저장 안 함", async () => {
  const env = { PREFS: kv() }, g = op("t1");
  const bad = [{ ...g, id: "x1" }, { ...g, id: "t1234567" }, { ...g, h: 1 }, { ...g, n: "" }, { ...g, n: "가".repeat(61) }, { ...g, k: "short" }, { ...g, k: "a b c d e f" }, null];
  for (const b of bad) assert.equal((await post(env, op("t9"), b)).status, 400, JSON.stringify(b));
  for (const b of ["x", "[]", { v: 2, ops: [g] }, { v: 1, ops: [] }, { v: 1, ops: Array(51).fill(g) }]) assert.equal((await call(env, "POST", b)).status, 400);
  assert.equal((await call(env, "POST", "x".repeat(32769))).status, 413);
  assert.equal(env.PREFS.m.size, 0);
  assert.equal((await post(env, ...Array.from({ length: 50 }, (_, i) => op("t" + i)))).status, 200);
  assert.equal((await call({}, "GET")).status, 501);
});
