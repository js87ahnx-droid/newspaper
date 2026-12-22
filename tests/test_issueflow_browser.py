"""S68 이슈 흐름 화면: 그리기·폭·빼기·두 기기."""
import json
from datetime import date, timedelta

import pytest

from pipeline import issueflow as F
from pipeline import reader
from pipeline.publish import _flow_html, publish
from pipeline.render import render_issueflow, write_assets
from pipeline.settings import ROOT, load_config, load_interests, load_sources
from tests.test_render_browser import browser  # noqa: F401  (픽스처)

CFG = load_config()
END = date(2026, 12, 22)
RELAY = "https://relay.test"


def ledger(n=14):
    """t1 이 가장 많이 나온 사안. 앞쪽일수록 날수가 많다."""
    ths = []
    for i in range(1, n + 1):
        k = max(3, 14 - i)
        days = [(END - timedelta(days=b)).isoformat() for b in range(k - 1, -1, -1)]
        if i == 1:
            days = [(END - timedelta(days=20)).isoformat()] + days
        ths.append({"id": f"t{i}", "name": f"가람시 사안 {i}", "topic": "society", "born": days[0], "events": [
            {"date": d, "line": f"{d[5:]} 소식 {i}", "note": "정리 문장" if j else "", "n_sources": 4, "front": None, "ids": ["x"], "sig": [],
             "articles": [{"source": "가신문", "title": "제목", "url": "https://a.test/1", "lang": "ko"}]} for j, d in enumerate(days)]})
    return {"v": 1, "seq": n, "days": {END.isoformat(): "ai"}, "threads": ths}


def site(tmp_path, monkeypatch, led, relay=True):
    monkeypatch.setattr(reader, "config", lambda: {"url": RELAY, "key": "k"} if relay else None)
    s = tmp_path / "docs"
    (s / "flow").mkdir(parents=True)
    write_assets(s, "x")
    (s / "flow" / "index.html").write_text(render_issueflow(led, CFG), encoding="utf-8")
    return s / "flow" / "index.html"


class Server:
    """중계 서버 흉내 (worker/src/flowhide.js 와 같은 규칙). status 로 고장을 낸다."""
    def __init__(self, status=200):
        self.status, self.store, self.posts, self.drop, self.bad, self.stale = status, {}, [], False, set(), None

    def handle(self, route):
        rq, h = route.request, {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "*", "Access-Control-Allow-Methods": "*"}
        if rq.method == "OPTIONS":
            return route.fulfill(status=204, headers=h)
        if self.status != 200:
            return route.fulfill(status=self.status, headers=h, body="{}")
        if rq.method == "POST":
            ops = json.loads(rq.post_data)["ops"]
            self.posts.append(ops)
            if any(o["id"] in self.bad for o in ops):
                return route.fulfill(status=400, headers=h, body="{}")
            now = {}
            for o in ops:
                old = self.store.get(o["id"], {"k": []})
                if o["k"] not in old["k"]:
                    self.store[o["id"]] = {"h": o["h"], "n": o["n"], "k": old["k"] + [o["k"]]}
                now[o["id"]] = self.store[o["id"]]["h"]
            if self.drop:      # 저장은 됐는데 응답이 안 닿음
                return route.abort()
            return route.fulfill(status=200, headers=h, body=json.dumps({"ok": True, "now": now}))
        if self.stale is not None:
            return route.fulfill(status=200, headers={**h, "Content-Type": "application/json"}, body=json.dumps({"ok": True, "hidden": self.stale}))
        return route.fulfill(status=200, headers={**h, "Content-Type": "application/json"},
                             body=json.dumps({"ok": True, "hidden": {i: v["n"] for i, v in self.store.items() if v["h"]}}))


def device(browser, index, srv=None, w=390, h=844, init=""):
    ctx = browser.new_context(viewport={"width": w, "height": h})
    if init:
        ctx.add_init_script(init)
    ctx.route("**/fonts.g*", lambda r: r.abort())
    if srv:
        ctx.route(RELAY + "/**", srv.handle)
    page = ctx.new_page()
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.goto(index.as_uri())
    page.wait_for_timeout(150)
    return page


def names(page):
    return page.evaluate("[...document.querySelectorAll('.isf-row')].filter(r => !r.hidden && !r.querySelector('.isf-hd').hidden).map(r => r.dataset.id)")


def pending(page):
    return page.evaluate("Object.keys((JSON.parse(localStorage.getItem('news.flowHide')) || {pending: {}}).pending)")


def later(page):
    """이 기기에서 바꾼 지 2분이 지난 것으로."""
    page.evaluate("(() => { const s = JSON.parse(localStorage.getItem('news.flowHide')); for (const k in s.at) s.at[k] -= 200000; localStorage.setItem('news.flowHide', JSON.stringify(s)); })()")


def reopen(page):
    page.reload()
    page.wait_for_timeout(250)


def test_expand_and_widths(browser, tmp_path, monkeypatch):  # noqa: F811
    index = site(tmp_path, monkeypatch, ledger(), relay=False)
    page = device(browser, index)
    assert names(page) == [f"t{i}" for i in range(1, 11)]
    assert page.locator(".isf-tl:visible").count() == 0
    page.click(".isf-row >> nth=0 >> .isf-why", force=True)                      # 줄 어디를 눌러도
    got = page.evaluate("[...document.querySelectorAll('#isf-t1 time')].map(t => t.dateTime)")
    assert page.locator("#isf-t1").is_visible() and got == sorted(got, reverse=True) and got[-1] == "2026-12-02"   # 창보다 앞선 칸도
    for w in (320, 375, 390, 521, 600, 744, 820, 1180):
        page.set_viewport_size({"width": w, "height": 800})
        over = page.evaluate("[document.documentElement.scrollWidth - innerWidth, (t => t.scrollWidth - t.clientWidth)(document.getElementById('toolbar'))]")
        assert max(over) <= 0, (w, over)
    page.click('[data-act="theme"]')
    assert page.evaluate("[localStorage.getItem('theme'), document.documentElement.dataset.theme]") == ["light", "light"]
    assert not page.errors
    page.context.close()


def test_dark_setting_carries_over(browser, tmp_path, monkeypatch):  # noqa: F811
    index = site(tmp_path, monkeypatch, ledger(), relay=False)
    page = device(browser, index, init="localStorage.setItem('theme', 'dark')")
    assert page.evaluate("getComputedStyle(document.querySelector('.isf')).backgroundColor") == "rgb(31, 30, 28)"
    page.context.close()


def test_hostile_text(browser, tmp_path, monkeypatch):  # noqa: F811
    led = ledger(3)
    bad = "</script><script>window.HACK=1</script><img src=x onerror=window.HACK=1>"
    t = led["threads"][0]
    t["name"] = t["events"][-1]["line"] = t["events"][-1]["note"] = "가" + bad
    t["events"][-1]["articles"] = [{"source": bad, "title": '"' + bad, "url": "https://a.test/1", "lang": "ko"}, {"source": "나", "title": "x", "url": "javascript:alert(1)", "lang": "ko"}]
    page = device(browser, site(tmp_path, monkeypatch, led, relay=False))
    page.click(".isf-t >> nth=0")
    page.click(".isf-x >> nth=0")
    page.click(".isf-more")
    assert page.evaluate("window.HACK") is None and "<script>" in page.inner_text(".isf-off")
    assert page.locator('a[href^="javascript"]').count() == 0
    page.context.close()


def test_hide_restore_local_only(browser, tmp_path, monkeypatch):  # noqa: F811
    page = device(browser, site(tmp_path, monkeypatch, ledger(), relay=False))
    page.click(".isf-row >> nth=1 >> .isf-x")
    assert "뺐습니다" in page.inner_text(".isf-row >> nth=1") and names(page)[-1] == "t11" and len(names(page)) == 10
    page.click(".isf-row >> nth=1 >> [data-back]")
    assert names(page) == [f"t{i}" for i in range(1, 11)] and not page.locator(".isf-foot").is_visible()
    page.click(".isf-row >> nth=1 >> .isf-x")
    reopen(page)
    assert "t2" not in names(page) and page.locator(".isf-row >> nth=1").is_hidden() and "뺀 이슈 1개" in page.inner_text(".isf-more")
    page.click(".isf-more")
    page.click(".isf-off [data-back]")
    assert "t2" in names(page) and pending(page) == []
    # 다 빼도 빈 화면 안내, 이 쪽에 없는 사안도 되돌릴 수 있음
    page.evaluate("""localStorage.setItem('news.flowHide', JSON.stringify({hidden: Object.fromEntries([...document.querySelectorAll('.isf-row')].map(r => [r.dataset.id, r.dataset.name]).concat([['t900', '옛 사안']])), pending: {}}))""")
    reopen(page)
    assert names(page) == [] and page.locator(".isf-none").is_visible() and "뺀 이슈 15개" in page.inner_text(".isf-more")
    page.click(".isf-more")
    page.click('[data-back="t900"]')
    assert "순위 밖" in page.inner_text(".isf-off") and "뺀 이슈 14개" in page.inner_text(".isf-more")
    assert not page.errors
    page.context.close()


def test_two_devices(browser, tmp_path, monkeypatch):  # noqa: F811
    index, srv = site(tmp_path, monkeypatch, ledger()), Server()
    a, b = device(browser, index, srv), device(browser, index, srv, w=1180)
    a.click(".isf-row >> nth=0 >> .isf-x")
    b.click(".isf-row >> nth=1 >> .isf-x")
    a.wait_for_timeout(1300)
    assert srv.store["t1"]["h"] and srv.store["t2"]["h"] and pending(a) == []
    reopen(a), reopen(b)
    assert not {"t1", "t2"} & set(names(a)) and not {"t1", "t2"} & set(names(b))
    # 응답을 못 받아 같은 변경을 다시 보내도 B 의 되돌리기가 남는다
    srv.drop = True
    a.click(".isf-row >> nth=2 >> .isf-x")
    a.wait_for_timeout(1300)
    srv.drop = False
    assert pending(a) == ["t3"] and srv.store["t3"]["h"]
    reopen(b)
    b.click(".isf-more")
    b.click('[data-back="t3"]')
    b.wait_for_timeout(1300)
    later(a)
    reopen(a)
    assert "t3" in names(a) and pending(a) == []
    a.context.close(), b.context.close()


def test_change_while_sending_keeps_order(browser, tmp_path, monkeypatch):  # noqa: F811
    index, srv = site(tmp_path, monkeypatch, ledger()), Server()
    page = device(browser, index, srv)
    held = []
    page.context.unroute(RELAY + "/**")
    page.context.route(RELAY + "/**", lambda r: held.append(r) if r.request.method == "POST" and not held else srv.handle(r))
    page.click(".isf-row >> nth=0 >> .isf-x")
    page.wait_for_timeout(1200)
    assert len(held) == 1
    page.click(".isf-row >> nth=0 >> [data-back]")                    # 첫 전송이 아직 안 끝남
    page.wait_for_timeout(1200)
    assert srv.posts == [] and pending(page) == ["t1"]               # 앞지르지 않음
    srv.handle(held[0])
    page.wait_for_timeout(300)
    assert [o[0]["h"] for o in srv.posts] == [True, False] and srv.store["t1"]["h"] is False and pending(page) == []
    page.context.close()


@pytest.mark.parametrize("status", [404, 405, 500])
def test_server_down_then_resend(browser, tmp_path, monkeypatch, status):  # noqa: F811
    index, srv = site(tmp_path, monkeypatch, ledger()), Server(status)
    page = device(browser, index, srv)
    page.click(".isf-row >> nth=0 >> .isf-x")
    page.wait_for_timeout(1200)
    later(page)
    reopen(page)
    assert "t1" not in names(page) and pending(page) == ["t1"]
    srv.status = 200
    reopen(page)
    assert srv.store["t1"]["h"] and pending(page) == [] and "t1" not in names(page) and not page.errors
    page.context.close()


def test_bad_op_does_not_block_others(browser, tmp_path, monkeypatch):  # noqa: F811
    index, srv = site(tmp_path, monkeypatch, ledger()), Server()
    srv.bad = {"t1"}
    page = device(browser, index, srv)
    page.click(".isf-row >> nth=0 >> .isf-x")
    page.click(".isf-row >> nth=1 >> .isf-x")
    page.wait_for_timeout(1500)
    assert "t2" in srv.store and pending(page) == []
    page.context.close()


@pytest.mark.parametrize("text", [None, "{", '{"v":1}'])
def test_missing_or_broken_ledger_page(tmp_path, text):
    (tmp_path / "history").mkdir()
    if text:
        (tmp_path / F.FILE).write_text(text, encoding="utf-8")
    assert "아직 보여 줄 이슈 흐름이 없습니다" in _flow_html(tmp_path / "history", CFG)


def test_unknown_topic_and_bad_date_do_not_stop(tmp_path):
    (tmp_path / "history").mkdir()
    led = ledger(3)
    led["threads"][0]["topic"] = "모름"
    (tmp_path / F.FILE).write_text(json.dumps(led), encoding="utf-8")
    assert "가람시 사안 1" in _flow_html(tmp_path / "history", CFG)
    led["threads"][1]["events"][-1]["date"] = "2026-12-2x"
    (tmp_path / F.FILE).write_text(json.dumps(led), encoding="utf-8")
    assert "<main" in _flow_html(tmp_path / "history", CFG)


def test_publish_includes_flow_and_scripts_wired(tmp_path):
    from tests.test_publish import edition
    (tmp_path / "history").mkdir()
    (tmp_path / F.FILE).write_text(json.dumps(ledger()), encoding="utf-8")
    files = publish(edition(), CFG, load_interests(), load_sources(), tmp_path / "docs", history_dir=tmp_path / "history")
    assert tmp_path / "docs" / "flow" / "index.html" in files
    assert "가람시 사안 1" in (tmp_path / "docs" / "flow" / "index.html").read_text(encoding="utf-8")
    sh = (ROOT / "scripts" / "daily.sh").read_text(encoding="utf-8")
    full = sh[sh.index("status 2 "):]
    assert full.index("pipeline enrich") < full.index('pipeline issueflow --date "$DATE" $LLM_FLAG ||') < full.index("pipeline publish")
    assert "issueflow" not in sh[sh.index('if [ "${RENDER_ONLY:-0}" = "1" ]; then'):sh.index("status 2 ")]
    assert "data/issueflow.json" in sh[sh.index("verify_site.py docs"):]
    assert "data/issueflow.json" in (ROOT / "scripts" / "push_edition.sh").read_text(encoding="utf-8")


@pytest.mark.parametrize("day", ["2026-10-23"])
def test_front_ids_include_lead_from_other_section(day):
    """1면 메인은 그릴 때 다른 면에서도 온다 (계획 리뷰 5차 B1)."""
    from tests.test_publish import edition
    ed = edition(day)
    for sid, ps in ed["sections"].items():
        for it in ps:
            it["headline_by"] = {}
    pol = next(it for it in ed["sections"]["politics"] if not it.get("reserve"))
    pol["headline_by"] = {"조선일보": [1, "naver_a1"], "중앙일보": [1, "naver_a1"], "동아일보": [1, "naver_a1"]}
    got = F.front_ids(ed, CFG, load_interests(), load_sources())
    assert pol["issue_id"] in got and pol["issue_id"] not in {i["issue_id"] for i in ed["sections"]["front"]}
    assert {i["issue_id"] for i in ed["sections"]["front"]} <= got
    assert F.front_ids(None, CFG, None, None) is None and F.front_ids({"sections": {"front": [1]}}, CFG, None, None) is None


def test_publish_survives_broken_ledger(tmp_path):
    from tests.test_publish import edition
    (tmp_path / "history").mkdir()
    (tmp_path / F.FILE).write_text("{", encoding="utf-8")
    files = publish(edition(), CFG, load_interests(), load_sources(), tmp_path / "docs", history_dir=tmp_path / "history")
    assert all(f.exists() for f in files) and "아직 보여 줄" in (tmp_path / "docs/flow/index.html").read_text(encoding="utf-8")
    assert (tmp_path / F.FILE).read_text(encoding="utf-8") == "{"


def test_daily_continues_when_issueflow_fails(tmp_path):
    """daily.sh 의 그 줄을 set -e 로 실제로 돌려, 명령이 실패해도 다음 줄로 간다."""
    import shutil
    import subprocess
    line = next(x for x in (ROOT / "scripts" / "daily.sh").read_text(encoding="utf-8").splitlines() if "pipeline issueflow" in x)
    bash = shutil.which("bash") if not (g := "C:/Program Files/Git/bin/bash.exe") or not __import__("os").path.exists(g) else g
    (tmp_path / "t.sh").write_text(f"set -euo pipefail\nPY=false\nDATE=x\nLLM_FLAG=\n{line}\necho next\n", encoding="utf-8", newline="\n")
    r = subprocess.run([bash, "t.sh"], cwd=tmp_path, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0 and r.stdout.strip().endswith("next") and "::warning::" in r.stdout


def test_verify_site_checks_ledger_secret(tmp_path):
    from tools.verify_site import main
    (tmp_path / "docs").mkdir()
    f = tmp_path / F.FILE
    f.write_text("{}", encoding="utf-8")
    assert main(tmp_path / "docs", None, [f]) == 0
    f.write_text("sk-ant-" + "a" * 20, encoding="utf-8")
    assert main(tmp_path / "docs", None, [f]) == 1


def test_sent_on_leave_and_many_in_batches(browser, tmp_path, monkeypatch):  # noqa: F811
    index, srv = site(tmp_path, monkeypatch, ledger()), Server()
    page = device(browser, index, srv)
    page.click(".isf-row >> nth=0 >> .isf-x")
    page.evaluate("window.dispatchEvent(new Event('pagehide'))")      # 1초를 기다리지 않고
    page.wait_for_timeout(300)
    assert "t1" in srv.store
    page.evaluate("""(() => { const s = {hidden: {}, pending: {}, at: {}}; for (let i = 100; i < 220; i++) { s.hidden['t' + i] = '이름'; s.pending['t' + i] = {h: true, n: '이름', k: 'change-' + i}; }
        localStorage.setItem('news.flowHide', JSON.stringify(s)); })()""")
    srv.posts.clear()
    reopen(page)
    page.wait_for_timeout(300)
    assert [len(p) for p in srv.posts] == [50, 50, 20] and pending(page) == []
    page.context.close()


def test_restore_low_rank_tells_user(browser, tmp_path, monkeypatch):  # noqa: F811
    """쪽엔 있지만 10위 밖인 사안을 되돌리면 말없이 사라지지 않는다 (구현 리뷰 N1)."""
    page = device(browser, site(tmp_path, monkeypatch, ledger(), relay=False), init="localStorage.getItem('news.flowHide') || localStorage.setItem('news.flowHide', JSON.stringify({hidden: {t13: '가람시 사안 13'}, pending: {}}))")
    page.click(".isf-more")
    page.click('[data-back="t13"]')
    assert "순위 밖" in page.inner_text(".isf-off")
    page.context.close()


@pytest.mark.parametrize("w", [521, 640, 820])
def test_flow_title_visible(browser, tmp_path, monkeypatch, w):  # noqa: F811
    page = device(browser, site(tmp_path, monkeypatch, ledger(3), relay=False), w=w)
    assert page.locator("#toolbar .tb-title").is_visible()
    page.context.close()


def test_late_send_survives_stale_list(browser, tmp_path, monkeypatch):  # noqa: F811
    """밀린 빼기를 늦게 보낸 직후 서버가 옛 목록을 줘도 다시 나타나지 않는다 (구현 리뷰 2차 M1)."""
    index, srv = site(tmp_path, monkeypatch, ledger()), Server(500)
    page = device(browser, index, srv)
    page.click(".isf-row >> nth=0 >> .isf-x")
    page.wait_for_timeout(1200)
    later(page)
    srv.status, srv.stale = 200, {}
    reopen(page)
    assert srv.store["t1"]["h"] and pending(page) == [] and "t1" not in names(page)
    page.context.close()
