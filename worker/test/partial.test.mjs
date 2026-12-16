// 공개된 부분만 뽑기 (part=1, S67) — 견본 글은 모두 지어낸 것이다
import { after, before, test } from "node:test";
import assert from "node:assert/strict";
import { unstable_dev } from "wrangler";

let w;
before(async () => { w = await unstable_dev("test/extract-harness.js", { experimental: { disableExperimentalWarning: true }, logLevel: "none" }); });
after(async () => { if (w) await w.stop(); });

const run = async (html, url = "https://x.test/a/1.html", part = "&part=1") =>
  (await w.fetch("/?url=" + encodeURIComponent(url) + part, { method: "POST", body: html })).json();
const line = (n) => `지어낸 문장 ${n}번입니다. 시험용으로 만든 글이며 실제 기사가 아닙니다. 길이를 맞추려고 조금 더 씁니다.`;
const DESC = "지어낸 설명입니다. 시험용이며 실제 기사의 요약이 아닙니다.";
const page = (body, { type = "article", desc = DESC, head = "" } = {}) =>
  `<html><head><title>지어낸 제목</title>${type ? `<meta property="og:type" content="${type}">` : ""}<meta property="og:description" content="${desc}">${head}</head><body>${body}</body></html>`;

test("보이는 앞부분만: 구조화 데이터·숨긴 글·유료 칸은 안 나옴", async () => {
  const ld = `<script type="application/ld+json">${JSON.stringify({ articleBody: "숨은유료본문 " + line(9).repeat(5) })}</script>`;
  const r = await run(page(`<main><p>${line(1)}</p><p>${line(2)}</p>
    <p hidden>숨은유료본문 ${line(3)}</p><div style="display:none"><p>숨은유료본문 ${line(4)}</p></div>
    <div style="color:red; display: none;"><p>숨은유료본문 ${line(5)}</p></div><div class="paywall"><p>숨은유료본문 ${line(6)}</p></div>
    <template><p>숨은유료본문 ${line(7)}</p></template><div style="display :  none"><p>숨은유료본문 ${line(8)}</p></div><p style="visibility:hidden">숨은유료본문 ${line(9)}</p></main>`, { head: ld }));
  assert.equal(r.ok, true); assert.equal(r.partial, true);
  assert.deepEqual(r.paragraphs, [line(1), line(2)]);
  assert.equal(r.description, DESC);
  assert.ok(!JSON.stringify(r).includes("숨은유료본문"));
});

test("본문 칸 안의 유료 칸도 빠짐", async () => {
  const r = await run(page(`<div itemprop="articleBody"><p>${line(1)}</p><p>${line(2)}</p><p>${line(3)}</p><div class="paywall">숨은유료본문 ${line(4)}</div></div>`));
  assert.equal(r.via, "본문 칸"); assert.deepEqual(r.paragraphs, [line(1), line(2), line(3)]);
});

test("문단이 없어도 설명이 있으면 성공, 제목뿐이면 실패", async () => {
  const r = await run(page("<main><div>메뉴</div></main>", { desc: "【NHK】" + DESC }));
  assert.equal(r.ok, true); assert.deepEqual(r.paragraphs, []); assert.equal(r.description, DESC);
  assert.equal((await run(page("<main></main>", { desc: "" }))).ok, false);
});

test("기사 쪽이 아니면 설명을 요약으로 쓰지 않음 (종류·첫 화면·짧음)", async () => {
  assert.equal((await run(page("", { type: "website" }))).ok, false);
  assert.equal((await run(page("", { type: "" }))).ok, false);
  assert.equal((await run(page(""), "https://x.test/")).ok, false);
  assert.equal((await run(page("", { desc: "짧은 설명" }))).ok, false);
});

test("일본어·중국어 구독 안내 줄은 빠지고, 낱말이 든 긴 문단은 남음", async () => {
  const long = "지어낸 긴 문단으로 有料会員 이라는 낱말이 들어 있습니다. " + line(7) + line(8);
  const r = await run(page(`<main><p>${line(1)}</p><p>${long}</p><p>この記事は有料記事です。残り355文字、有料会員になると続きをお読みいただけます。</p>
    <p>有料会員になると会員限定の有料記事もお読みいただけます。続きを読むにはこちらから登録してください。</p></main>`));
  assert.deepEqual(r.paragraphs, [line(1), long]);
});

test("차이신 꼴: #Main_Content_Val, 짧은 앞부분도", async () => {
  const r = await run(page(`<div id="Main_Content_Val" class="text"><P>지어낸 짧은 앞부분 문장입니다. 시험용 글.</P><p>登录后阅读全文</p></div><p>${line(5)}</p>`));
  assert.equal(r.via, "본문 칸"); assert.deepEqual(r.paragraphs, ["지어낸 짧은 앞부분 문장입니다. 시험용 글."]);
});

test("본문 칸이 자리 글이면 기사 문단으로", async () => {
  const r = await run(page(`<main><div class="article_body">본문을 불러오는 중입니다. 잠시만 기다려 주세요.</div><p>${line(1)}</p></main>`));
  assert.equal(r.via, "기사 문단"); assert.deepEqual(r.paragraphs, [line(1)]);
});

test("사진은 첫 장만", async () => {
  const r = await run(page(`<div itemprop="articleBody"><img src="/1.jpg"><img src="/2.jpg"><p>${line(1)}</p><p>${line(2)}</p><p>${line(3)}</p></div>`));
  assert.deepEqual(r.images.map((i) => i.src), ["https://x.test/1.jpg"]);
});

test("part 없는 요청은 그대로 (설명·partial 없음)", async () => {
  const r = await run(page(`<main><p>${line(1)}</p></main>`), undefined, "");
  assert.deepEqual(Object.keys(r).sort(), ["ok", "reason"]);
});

test("index.js: part=1 을 추출기로 넘기고, 제목뿐이면 422", async () => {
  const x = await unstable_dev("test/partial-index-harness.js", { vars: { READER_KEY: "k-test-123" }, experimental: { disableExperimentalWarning: true }, logLevel: "none" });
  try {
    const get = (u, q) => x.fetch("/?url=" + encodeURIComponent("https://www.asahi.com/articles/" + u) + q, { headers: { "X-Reader-Key": "k-test-123" } });
    const ok = await get("desc.html", "&part=1");
    assert.equal(ok.status, 200); assert.equal((await ok.json()).partial, true);
    assert.equal((await get("desc.html", "")).status, 422);
    assert.equal((await get("title.html", "&part=1")).status, 422);
  } finally { await x.stop(); }
});
