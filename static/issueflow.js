/* 이슈 흐름 화면 (S68) — 펼치기·밝기·빼기.
 * 빼기: 기기 localStorage "news.flowHide" {hidden:{id:이름}, pending:{id:{h,n,k}}} 에 바로 적용하고, 1초 모아 중계 서버 /flow-hide 로 보낸다.
 * - 보내기는 한 번에 하나씩만 (빼기·되돌리기가 뒤바뀌어 닿지 않게). 성공하면 변경 번호(k)가 같은 것만 pending 에서 지운다
 * - 열 때: 남은 pending 을 보낸 뒤 서버 값을 받아 그 위에 남은 pending 을 얹는다. 서버가 없거나 실패하면 이 기기에서만
 * - 이 화면에서만 빠진다 — 지면 편집·관심 학습에는 쓰지 않는다 */
(function () {
  "use strict";
  var C = window.ISSUEFLOW || {}, RD = C.reader && C.reader.url && C.reader.key ? C.reader : null, SHOW = C.show || 10;
  var KEY = "news.flowHide", WAIT = 1000, FRESH = 120e3, BATCH = 50;
  var root = document.documentElement, $ = function (s, el) { return (el || document).querySelector(s); };
  var rows = Array.prototype.slice.call(document.querySelectorAll(".isf-row"));
  var gone = {};      // 이번에 뺀 것 — 자리에 "뺐습니다 · 되돌리기"
  var outside = {};   // 이번에 되돌렸는데 이 쪽에 없는 사안 (순위 밖)
  var timer = 0, sending = false, openOff = false;

  function obj(x) { return x && typeof x === "object" && !Array.isArray(x) ? x : {}; }
  function load() {
    var s = null;
    try { s = JSON.parse(localStorage.getItem(KEY)); } catch (e) { /* 깨짐·저장 불가 */ }
    s = obj(s);
    return { hidden: obj(s.hidden), pending: obj(s.pending), at: obj(s.at) };   // at = 이 기기에서 마지막으로 바꾼 때 (이 기기 시계끼리만 견줌)
  }
  var mem = load();
  function read() { try { if (localStorage.getItem(KEY) !== null) mem = load(); } catch (e) { /* 메모리 값 */ } return mem; }
  function write(s) { mem = s; try { localStorage.setItem(KEY, JSON.stringify(s)); } catch (e) { /* 저장 불가 환경 */ } }
  function token() { var s = ""; while (s.length < 16) s += Math.random().toString(36).slice(2); return s.slice(0, 16); }
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }

  // ---------- 그리기 ----------
  function backBtn(id, name) {
    var b = el("button", "isf-btn", "되돌리기");
    b.type = "button"; b.setAttribute("data-back", id); b.setAttribute("aria-label", name + " 되돌리기");
    return b;
  }
  function draw() {
    var h = read().hidden, left = SHOW, shown = 0;
    rows.forEach(function (r) {
      var id = r.getAttribute("data-id"), name = r.getAttribute("data-name"), off = id in h, g = $(".isf-gone", r);
      if (g) g.remove();
      if (off && gone[id]) {
        g = el("div", "isf-gone");
        g.appendChild(el("span", "", "“" + name + "” 뺐습니다"));
        g.appendChild(backBtn(id, name));
        r.appendChild(g);
        r.hidden = false; shown++;
      } else r.hidden = off || left <= 0;
      if (!off && left > 0) { left--; shown++; }
      $(".isf-hd", r).hidden = off;
      $(".isf-tl", r).hidden = off || $(".isf-t", r).getAttribute("aria-expanded") !== "true";
    });
    var none = $(".isf-none"); if (none) none.hidden = shown > 0;
    var ids = Object.keys(h), out = Object.keys(outside), foot = $(".isf-foot"), list = $(".isf-off"), more = $(".isf-more");
    foot.hidden = !ids.length && !out.length;
    more.textContent = "뺀 이슈 " + ids.length + "개 " + (openOff ? "▴" : "▾");
    more.setAttribute("aria-expanded", String(openOff));
    list.hidden = !openOff;
    list.textContent = "";
    ids.forEach(function (id) {
      var li = el("li", "isf-gone"), name = String(h[id] || id);
      li.appendChild(el("span", "", name)); li.appendChild(backBtn(id, name));
      list.appendChild(li);
    });
    out.forEach(function (id) { list.appendChild(el("li", "isf-gone", outside[id] + " — 되돌렸습니다. 지금은 순위 밖이라 목록에 없습니다")); });
  }

  // ---------- 바꾸기·보내기 ----------
  function change(id, hide, name) {
    var s = read();
    if (hide) s.hidden[id] = name; else delete s.hidden[id];
    if (RD) s.pending[id] = { h: hide, n: String(name).slice(0, 60), k: token() };
    s.at[id] = Date.now();
    write(s); draw();
    if (RD) { clearTimeout(timer); timer = setTimeout(send, WAIT); }
  }
  function req(method, body) {
    return fetch(RD.url + "/flow-hide", { method: method, body: body, keepalive: method === "POST", cache: "no-store", credentials: "omit", referrerPolicy: "no-referrer",
      headers: body ? { "X-Reader-Key": RD.key, "Content-Type": "application/json" } : { "X-Reader-Key": RD.key } });
  }
  function done(ops, now) {   // now = 서버가 알려 준 지금 상태. 이어서 받는 목록은 1분쯤 옛 값일 수 있어 이것을 이 기기 값으로 삼는다
    var s = read();
    now = obj(now);
    ops.forEach(function (o) {
      if (!s.pending[o.id] || s.pending[o.id].k !== o.k) return;
      delete s.pending[o.id];
      if (typeof now[o.id] !== "boolean") return;
      if (now[o.id]) s.hidden[o.id] = s.hidden[o.id] || o.n; else delete s.hidden[o.id];
      s.at[o.id] = Date.now();
    });
    write(s);
  }
  function post(ops) {   // → true 면 이 묶음은 끝남(보냈거나 버림)
    return req("POST", JSON.stringify({ v: 1, ops: ops })).then(function (r) {
      if (r.ok) return r.json().catch(function () { return {}; }).then(function (j) { done(ops, j && j.now); draw(); return true; });
      if (r.status !== 400) return false;
      if (ops.length === 1) { done(ops); return true; }   // 서버가 못 받는 변경 하나 — 버림
      return ops.reduce(function (p, o) { return p.then(function (ok) { return ok && post([o]); }); }, Promise.resolve(true));
    });
  }
  function send() {
    if (!RD || sending) return Promise.resolve();   // 보내는 중에 바뀐 것은 끝난 뒤 이어서
    clearTimeout(timer);
    var p = read().pending;
    var ops = Object.keys(p).slice(0, BATCH).map(function (id) { var o = obj(p[id]); return { id: id, h: o.h, n: o.n, k: o.k }; });
    if (!ops.length) return Promise.resolve();
    sending = true;
    return post(ops).catch(function () { return false; }).then(function (ok) {
      sending = false;
      if (ok && Object.keys(read().pending).length) return send();
    });
  }
  function sync() {
    if (!RD) return;
    send().then(function () { return req("GET"); }).then(function (r) { return r.ok ? r.json() : null; }).then(function (j) {
      if (!j || !j.ok || !j.hidden || typeof j.hidden !== "object") return;
      var s = read(), next = {}, now = Date.now();
      Object.keys(j.hidden).forEach(function (id) { next[id] = String(j.hidden[id] || id); });
      // 아직 못 보낸 것과 방금 이 기기에서 바꾼 것은 기기 값 (서버의 다른 지점은 1분쯤 옛 값을 줄 수 있다)
      Object.keys(s.at).forEach(function (id) {
        var age = now - s.at[id];
        if (age >= 0 && age < FRESH) { if (id in s.hidden) next[id] = s.hidden[id]; else delete next[id]; } else delete s.at[id];
      });
      Object.keys(s.pending).forEach(function (id) { if (s.pending[id].h) next[id] = s.pending[id].n; else delete next[id]; });
      s.hidden = next;
      write(s); draw();
    }).catch(function () { /* 이 기기 값 그대로 */ });
  }

  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("button");
    if (!b) return;
    var r = b.closest(".isf-row"), id;
    if (b.classList.contains("isf-t")) {
      b.setAttribute("aria-expanded", String(b.getAttribute("aria-expanded") !== "true"));
      draw();
    } else if (b.classList.contains("isf-x")) {
      id = r.getAttribute("data-id");
      gone[id] = true; delete outside[id];
      change(id, true, r.getAttribute("data-name"));
      var u = $("[data-back]", r); if (u) u.focus({ preventScroll: true });
    } else if (b.hasAttribute("data-back")) {
      id = b.getAttribute("data-back");
      var name = read().hidden[id] || id;
      delete gone[id]; delete outside[id];
      change(id, false, name);
      if (!rows.some(function (x) { return x.getAttribute("data-id") === id && !x.hidden; })) { outside[id] = name; draw(); }   // 순위가 낮아 안 보이면 알려 준다
    } else if (b.classList.contains("isf-more")) { openOff = !openOff; draw(); }
    else if (b.getAttribute("data-act") === "theme") {
      var order = ["auto", "light", "dark"], t = order[(order.indexOf(root.getAttribute("data-theme")) + 1) % order.length];
      root.setAttribute("data-theme", t);
      try { localStorage.setItem("theme", t); } catch (x) { /* 저장 불가 환경 */ }
    }
  });
  window.addEventListener("pagehide", function () { send(); });
  window.addEventListener("pageshow", function (e) { if (e.persisted) { gone = {}; outside = {}; draw(); sync(); } });
  draw();
  sync();
})();
