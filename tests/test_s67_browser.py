"""S67 원문 일부 탭·원문 창 (시안 A). 가짜 중계 서버(reader.test), 글은 모두 지어낸 것."""
from __future__ import annotations

from tests.test_reader import ARTICLE, _open, _view
from tests.test_render_browser import browser  # noqa: F401  (픽스처)
from tests.test_s54_browser import _close, _gets, _open_title

NYT, WSJ = "https://www.nytimes.com/2026/10/16/world/s67.html", "https://www.wsj.com/world/s67"
ASAHI, NHK = "https://www.asahi.com/articles/S67.html", "https://news.web.nhk/newsweb/na/s67"
CAIXIN_G = "https://news.google.com/rss/articles/s67-unresolved"
FEED = "A made-up feed summary of an invented event, written only for this test."
BORROWED = "다른 매체에서 빌려 온 지어낸 요약 문장입니다. 나오면 안 됩니다."


def _mutate(ed):
    intl = [i for i in ed["sections"]["international"] if not i.get("reserve")]
    rows = [(NYT, "New York Times", "Made-up headline", FEED, "en"), (WSJ, "Wall Street Journal", "Another invented headline", "Another invented feed summary, quite different from the first.", "en"),
            (ASAHI, "아사히신문", "作り話の見出し", "", "ja"), (NHK, "NHK", "作り話の見出し二", "", "ja"), (CAIXIN_G, "차이신", "虚构标题", "", "zh")]
    assert len(intl) >= len(rows), len(intl)
    for it, (url, src, title, lead, lang) in zip(intl, rows):
        it.update(url=url, source=src, title=title, lead=lead or BORROWED, related=[], angles=[])
        it["llm"] = {"ko_title": "AI 가 옮긴 제목"}
        it["articles"] = [{"id": url, "source": src, "url": url, "title": title, "lead": lead, "lang": lang, "paywall": False}]   # 대체 기사 없음


PART = {"ok": True, "partial": True, "url": ASAHI, "title": "作り話の見出し", "site": "朝日新聞", "published": "", "description": "作り話の説明文です。試験のために書いたもので、本当の記事ではありません。",
        "images": ARTICLE["images"], "paragraphs": ["作り話の一段落目です。試験のために書いたものです。", "作り話の二段落目です。"]}
ST = """() => { const ft = document.querySelector('#reader .ft'), t = (s) => [...ft.querySelectorAll(s)].map(x => x.textContent);
  return { tabs: [...document.querySelectorAll('#reader .sw-tab')].map(x => x.textContent), title: ft.querySelector('.ft-title').textContent, labs: t('.ft-lab'), ps: t('.rv-p'),
    end: t('.ft-end'), status: ft.querySelector('.rv-status').textContent, big: (ft.querySelector('.rv-link-big') || {}).href, photo: ft.querySelectorAll('.rv-photo').length, tr: t('.rv-tab') }; }"""
LINK = """(u) => { const a = [...document.querySelectorAll('#flow article.item > .meta .orig-btn')].find(b => b.getAttribute('data-href') === u); a.click(); }"""


def _sel(u):
    return f'[data-href="{u}"]'


def _part(reply):
    return lambda u, b=None: (200, {"ok": True, "texts": ["옮김: " + t[:12] for t in b["texts"]]}) if b else reply


def test_refused_publisher_shows_title_and_feed(browser, tmp_path, monkeypatch):
    ctx, page, errors, seen = _open(browser, tmp_path, monkeypatch, _part((200, ARTICLE)), mutate=_mutate)
    _open_title(page, _sel(NYT))
    s = page.evaluate(ST)
    assert s["tabs"] == ["요약", "원문 일부"] and s["title"] == "Made-up headline", s      # 대체 기사가 없어도, AI 제목이 아니라 원래 제목
    assert s["labs"] == ["매체가 쓴 요약"] and s["ps"] == [FEED] and "막아 두었습니다" in s["status"] and s["big"] == NYT, s
    assert _gets(seen) == []
    # 번역: 제목·요약, 막힌 기사 두 건이 섞이지 않음
    got = []
    for u in (NYT, WSJ):
        _close(page)
        _open_title(page, _sel(u))
        page.evaluate("() => document.querySelector('#reader .ft .rv-tab').click()")
        page.wait_for_selector("#reader .ft .rv-lang .rv-tab.on", state="attached")
        got.append(page.evaluate(ST))
    assert got[0]["title"] == "옮김: Made-up head" and got[1]["title"] == "옮김: Another inve" and got[0]["ps"] != got[1]["ps"], got
    assert not errors, errors
    ctx.close()


def test_partial_shows_open_part_once(browser, tmp_path, monkeypatch):
    ctx, page, errors, seen = _open(browser, tmp_path, monkeypatch, _part((200, PART)), mutate=_mutate)
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(300)
    for _ in range(2):                                                                # 다시 열어도 요청은 한 번
        _open_title(page, _sel(ASAHI))
        page.wait_for_selector("#reader .ft .ft-end", state="attached")
        s = page.evaluate(ST)
        assert s["labs"] == ["매체가 쓴 요약", "공개된 앞부분"] and s["ps"] == [PART["description"], *PART["paragraphs"]], s
        assert s["end"] == ["매체가 공개한 부분까지만 가져왔습니다. 이어지는 글이 있으면 원래 기사에서 볼 수 있습니다."] and s["photo"] == 1 and s["tr"] == ["한국어로 번역"], s
        page.evaluate("() => document.querySelectorAll('#reader .sw-tab')[1].click()")
        page.wait_for_timeout(250)
        m = page.evaluate("() => { const p = document.querySelector('#reader .reader-panel'); return [document.scrollingElement.scrollWidth - innerWidth, p.scrollWidth - p.clientWidth]; }")
        assert max(m) <= 1, m
        _close(page)
    g = _gets(seen)
    assert len(g) == 1 and g[0]["url"].endswith("&part=1") and not errors, (g, errors)
    ctx.close()


def test_partial_without_paragraphs_and_repeated_summary(browser, tmp_path, monkeypatch):
    d = PART["description"]
    replies = {"nhk": dict(PART, paragraphs=[], url=NHK), "asahi": dict(PART, description=d[:30] + "…", paragraphs=[d, "二段落目です。"])}
    ctx, page, errors, seen = _open(browser, tmp_path, monkeypatch, lambda u, b=None: (200, replies["nhk" if "nhk" in u else "asahi"]), mutate=_mutate)
    for _ in range(2):
        _open_title(page, _sel(NHK))
        page.wait_for_selector("#reader .ft .ft-end", state="attached")
        s = page.evaluate(ST)
        assert s["ps"] == [d] and s["end"] == ["본문은 매체 사이트에서만 볼 수 있습니다."] and s["photo"] == 0, s
        _close(page)
    assert len(_gets(seen)) == 1
    _open_title(page, _sel(ASAHI))
    page.wait_for_selector("#reader .ft .ft-end", state="attached")
    s = page.evaluate(ST)
    assert s["labs"] == ["공개된 앞부분"] and s["ps"] == [d, "二段落目です。"] and not errors, s    # 앞부분에 있는 요약은 되풀이 안 함
    ctx.close()


def test_partial_failure_and_unresolved_address(browser, tmp_path, monkeypatch):
    ctx, page, errors, seen = _open(browser, tmp_path, monkeypatch, _part((502, {"ok": False, "reason": "원문 http 403"})), mutate=_mutate)
    _open_title(page, _sel(ASAHI))
    page.wait_for_selector("#reader .ft .rv-fail", state="attached")
    s = page.evaluate(ST)
    assert "원문 http 403" in s["status"] and s["title"] == "作り話の見出し" and s["ps"] == [], s
    assert s["end"] == ["이 매체가 보낸 요약이 없습니다."] and s["big"] == ASAHI, s
    _close(page)
    _open_title(page, _sel(CAIXIN_G))
    s = page.evaluate(ST)
    assert s["status"] == "원문 주소를 찾지 못했습니다." and s["title"] == "虚构标题" and len(_gets(seen)) == 1 and not errors, s
    ctx.close()


def test_translation_button_after_open_part_arrives(browser, tmp_path, monkeypatch):
    ctx, page, errors, seen = _open(browser, tmp_path, monkeypatch, _part((200, PART)), mutate=_mutate)
    _open_title(page, _sel(ASAHI))
    page.wait_for_selector("#reader .ft .rv-tab", state="attached")
    page.evaluate("() => document.querySelector('#reader .ft .rv-tab').click()")
    page.wait_for_selector("#reader .ft .rv-lang .rv-tab.on", state="attached")
    s = page.evaluate(ST)
    assert s["title"].startswith("옮김") and len(s["ps"]) == 3 and all(p.startswith("옮김") for p in s["ps"]) and not errors, s
    ctx.close()


def test_orig_window_refused_partial_and_no_borrowed(browser, tmp_path, monkeypatch):
    def reply(u, b=None):
        if b:
            return 200, {"ok": True, "texts": ["옮김: " + t for t in b["texts"]]}
        return (200, dict(PART, title="二つ目", paragraphs=["別の段落です。", "もう一つの段落です。"], description="別の作り話の説明文です。試験用です。")) if "nhk" in u else (200, PART)
    ctx, page, errors, seen = _open(browser, tmp_path, monkeypatch, reply, mutate=_mutate)
    page.evaluate(LINK, NYT)
    page.wait_for_selector(".readview .rv-tab")
    v = _view(page)
    assert v["title"] == "옮김: Made-up headline" and v["ps"] == ["옮김: " + FEED] and "막아 두었습니다" in v["status"] and _gets(seen) == [], v
    out = []
    for u in (ASAHI, NHK):                                                            # 문단 수가 같은 두 기사 — 번역이 섞이지 않음
        _close(page)
        page.evaluate(LINK, u)
        page.wait_for_selector(".readview .ft-end")
        page.wait_for_selector(".readview .rv-tab")
        out.append(_view(page)["ps"])
    assert out[0] == ["옮김: " + t for t in [PART["description"], *PART["paragraphs"]]] and out[1][1] == "옮김: 別の段落です。", out
    _close(page)
    page.evaluate(LINK, CAIXIN_G)                                                     # 자기 요약이 없는 기사: 빌린 리드는 안 나옴
    page.wait_for_selector(".readview .ft-end")
    t = page.evaluate("() => document.querySelector('.readview').textContent")
    assert BORROWED not in t and "이 매체가 보낸 요약이 없습니다." in t and "피드에 실린" not in t and "원문 주소를 찾지 못했습니다" in t, t
    assert not errors, errors
    ctx.close()


def test_opinion_link_to_refused_publisher(browser, tmp_path, monkeypatch):
    from tests.test_s54 import _op_edition

    def mutate(ed):
        _op_edition(ed)
        row = dict(ed["opinion"]["columns"][0], id="s67", url="https://www.nytimes.com/opinion/s67", source="New York Times", title="Invented column", ko_title="", lead=FEED, lang="en")
        ed["opinion"]["columns"].insert(0, row)
    ctx, page, errors, seen = _open(browser, tmp_path, monkeypatch, _part((200, ARTICLE)), mutate=mutate)
    page.evaluate("() => [...document.querySelectorAll('#flow a[data-art]')].find(a => a.href.includes('opinion/s67')).click()")
    page.wait_for_selector(".readview .rv-p")
    v = page.evaluate("() => [document.querySelector('.readview .ft-lab').textContent, document.querySelector('.readview .rv-link-big').href]")
    assert v == ["매체가 쓴 요약", "https://www.nytimes.com/opinion/s67"] and _gets(seen) == [] and not errors, (v, errors)
    ctx.close()


def test_partial_failure_keeps_own_feed_summary_and_alternatives_while_waiting(browser, tmp_path, monkeypatch):
    def mutate(ed):
        _mutate(ed)
        it = next(i for i in ed["sections"]["international"] if i["url"] == ASAHI)
        it["articles"][0]["lead"] = FEED
        it["articles"].append({"id": "alt", "source": "조선일보", "url": "https://www.chosun.com/s67/", "title": "지어낸 대체 기사", "lang": "ko", "paywall": False, "lead": ""})
    ctx, page, errors, seen = _open(browser, tmp_path, monkeypatch, _part((502, {"ok": False, "reason": "원문 http 403"})), mutate=mutate)
    page.evaluate("() => { const of = window.fetch; window.fetch = (u, o) => String(u).includes('part=1') ? new Promise(r => { window.__go = () => r(of(u, o)); }) : of(u, o); }")
    _open_title(page, _sel(ASAHI))
    s = page.evaluate(ST)
    assert s["status"] == "공개된 부분을 불러오는 중…" and s["ps"] == [FEED] and s["tr"] == [], s      # 기다리는 동안에도 제목·요약·대체 기사
    n = "() => [...document.querySelectorAll('#reader .ft .ft-alt:not([hidden]) button')].length"
    assert page.evaluate(n) == 1
    page.evaluate("() => window.__go()")
    page.wait_for_selector("#reader .ft .rv-fail", state="attached")
    s = page.evaluate(ST)
    assert s["ps"] == [FEED] and s["end"] == [] and page.evaluate(n) == 1 and not errors, s
    ctx.close()


def test_teaser_and_front_lead_in_orig_window(browser, tmp_path, monkeypatch):
    """유료 맛보기는 원문 창에서도 일부로. 1면 메인의 "원문"도 AI 제목이 아니라 원래 제목. 휴대폰 가로 넘침·콘솔 오류 0."""
    from tests.test_s54_browser import _blocked_and_paywall

    def mutate(ed):
        _blocked_and_paywall(ed)
        for it in (i for ps in ed["sections"].values() for i in ps if i["source"] != "Der Spiegel"):   # 1면 메인은 어느 면에서든 뽑힐 수 있다
            it["llm"] = {"ko_title": "AI 가 옮긴 제목"}
            it["source"], it["lead"] = "New York Times", BORROWED
            it["articles"] = [{"id": it["url"], "source": "New York Times", "url": it["url"], "title": "Front made-up", "lead": FEED, "lang": "en", "paywall": True}]
            it["title"] = "Front made-up"
    ctx, page, errors, seen = _open(browser, tmp_path, monkeypatch, _part((200, ARTICLE)), mutate=mutate)
    logs = []
    page.on("console", lambda m: logs.append(m.text) if m.type == "error" and "ERR_NAME_NOT_RESOLVED" not in m.text else None)   # 견본의 없는 사진 주소는 뺌
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(300)
    page.evaluate(LINK, "https://www.spiegel.de/ausland/x")
    page.wait_for_selector(".readview .ft-end")
    v = page.evaluate("() => [[...document.querySelectorAll('.readview .ft-lab')].map(x => x.textContent), document.querySelector('.readview .ft-end').textContent]")
    assert "공개된 앞부분" in v[0] and v[1].startswith("매체가 공개한 부분까지만"), v
    m = page.evaluate("() => { const p = document.querySelector('#reader .reader-panel'); return [document.scrollingElement.scrollWidth - innerWidth, p.scrollWidth - p.clientWidth]; }")
    assert max(m) <= 1, m
    _close(page)
    n = len(_gets(seen))
    assert page.evaluate("() => { const b = document.querySelector('article.fz-lead .meta .orig-btn'); if (!b) return false; b.click(); return [b.getAttribute('data-src'), b.getAttribute('data-ot')]; }") == ["New York Times", "Front made-up"]
    page.wait_for_selector(".readview .rv-tab")
    v = _view(page)
    assert v["title"] == "옮김: Front made-u" and BORROWED not in "".join(v["ps"]) and len(_gets(seen)) == n, v
    assert not errors and not logs, (errors, logs)
    ctx.close()


def test_summary_tab_hint_only_with_ai_summary_and_old_relay(browser, tmp_path, monkeypatch):
    """AI 정리가 있을 때만 요약 탭을 가리킨다. partial 표시가 없는 응답(옛 중계 서버)의 글은 쓰지 않는다."""
    def mutate(ed):
        _mutate(ed)
        next(i for i in ed["sections"]["international"] if i["url"] == ASAHI)["llm"]["ko_summary"] = "지어낸 AI 요약입니다."
    ctx, page, errors, seen = _open(browser, tmp_path, monkeypatch, _part((200, ARTICLE)), mutate=mutate)
    _open_title(page, _sel(ASAHI))
    page.wait_for_selector("#reader .ft .rv-fail", state="attached")
    s = page.evaluate(ST)
    assert s["ps"] == [] and s["end"] == ["이 매체가 보낸 요약이 없습니다. 한국어 정리는 요약 탭에 있습니다."] and not errors, s
    ctx.close()


def test_teaser_from_small_link_uses_original_title(browser, tmp_path, monkeypatch):
    """AI 번역 제목이 글자인 작은 링크(분석)로 연 유료 맛보기도 원래 제목으로."""
    url = "https://www.spiegel.de/wirtschaft/s67"

    def mutate(ed):
        ed["analysis"] = [{"id": "s67", "source": "Der Spiegel", "url": url, "title": "Erfundener Titel", "ko_title": "AI 가 옮긴 제목", "lead": "", "lang": "de", "lean": "중도",
                           "paywall": True, "published": "2026-10-15T20:00:00+00:00", "country": "DE"}]
    ctx, page, errors, seen = _open(browser, tmp_path, monkeypatch, _part((200, {**ARTICLE, "title": "Erfundener Titel", "site": "DER SPIEGEL"})), mutate=mutate)
    page.evaluate("(u) => [...document.querySelectorAll('#flow a[data-art]')].find(a => a.getAttribute('data-read') === u).click()", url)
    page.wait_for_selector(".readview .rv-tab")
    page.click(".readview .rv-tab >> text=원문")
    assert _view(page)["title"] == "Erfundener Titel" and not errors, errors
    ctx.close()
