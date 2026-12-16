"""S67 막힌 원문도 제목·매체 요약·공개된 앞부분까지 — 설정·지면 데이터."""
from __future__ import annotations

import re

import pytest
from pydantic import ValidationError

from pipeline import reader
from pipeline.settings import Feed, Source, load_sources

G = "https://news.google.com/rss/articles/CBMiAAA?oc=5"
LEAD = "지어낸 피드 요약 문장입니다. 시험용 글입니다."


def _src(**kw):
    return Source(name="가", country="KR", lean="중도", type="통신", weight=1.0, paywall=False, enabled=True,
                  feeds=[Feed(section="top", url="https://a.test/rss")], **kw)


def test_partial_only_with_reader_false():
    assert _src(reader=False, partial=True).partial
    with pytest.raises(ValidationError):
        _src(reader=True, partial=True)
    assert {s.name for s in load_sources().sources if s.partial} == {"아사히신문", "NHK", "차이신"}


def test_part_url():
    srcs = load_sources()
    f = reader.part_url_fn({"read_urls": {G: "https://china.caixin.com/1.html"}}, srcs)
    assert f("https://www.asahi.com/articles/A.html", "아사히신문") == "https://www.asahi.com/articles/A.html"
    assert f(G, "차이신") == "https://china.caixin.com/1.html" and f(G + "x", "차이신") == ""
    assert f("https://www.nytimes.com/a.html", "New York Times") == "" and f("https://www.chosun.com/a", "조선일보") == ""
    assert reader.read_url_fn({}, srcs)("https://www.asahi.com/articles/A.html", "아사히신문") == ""   # 전문으로는 안 엶


def test_own_texts_never_borrowed():
    """이슈 lead 는 다른 매체에서 빌린 것일 수 있다 — 기사 자신의 것만."""
    ed = {"sections": {"front": [{"url": "r", "title": "R", "lead": "다른 매체에서 빌린 요약 문장입니다. 시험용.", "articles": [
        {"url": "r", "title": "R title", "source": "Reuters", "lead": ""}, {"url": "n", "title": "N title", "source": "New York Times", "lead": LEAD},
        {"url": "k", "title": "열쇠 없음", "source": "AP"}],
        "related": [{"url": "q", "lead": "빌림", "articles": [{"url": "q", "title": "Q", "lead": LEAD}]}]}]},
        "opinion": {"compare": [{"groups": [{"editorials": [{"url": "e", "title": "E", "lead": LEAD}]}]}], "editorials": [], "columns": [{"url": "c", "title": "C", "lead": LEAD}]},
        "analysis": [{"url": "a", "title": "A", "lead": LEAD}], "interviews": [{"url": "i", "title": "I", "lead": LEAD}], "picks": [{"url": "p", "title": "P", "lead": LEAD}]}
    o = reader.own_texts(ed)
    assert o["r"] == {"title": "R title", "lead": "", "known": True} and o["k"] == {"title": "열쇠 없음", "lead": "", "known": False}
    assert all(o[k]["lead"] == LEAD for k in "nqecaip")


def test_page_urls_adds_interviews_and_partial_rows():
    ed = {"sections": {"front": [{"url": "u", "articles": [{"url": f"https://www.asahi.com/{i}", "source": "아사히신문"} for i in range(50)] + [{"url": f"{G}{i // 2}", "source": "차이신"} for i in range(120)] + [{"url": "ny", "source": "New York Times"}]}]},
          "interviews": [{"url": "iv"}]}
    assert reader.page_urls(ed) == ["u", "iv"]
    got = reader.page_urls(ed, load_sources())
    assert got[:2] == ["u", "iv"] and len(got) == 2 + reader.PARTIAL_MAX and len(set(got)) == len(got) and all(u.startswith(G) for u in got[2:])


def _attrs(html, href):
    return [dict(re.findall(r'(data-[a-z]+)="([^"]*)"', m)) for m in re.findall(r"<(?:a|button)\b[^>]*>", html) if f'"{href}"' in m and "data-art" in m]


@pytest.mark.parametrize("on", [True, False])
def test_page_attributes(tmp_path, monkeypatch, on):
    from tests.test_render_browser import make_site
    from tests.test_s67_browser import ASAHI, CAIXIN_G, NYT, _mutate
    for k, v in (("READER_URL", "https://reader.test"), ("READER_KEY", "k")):
        monkeypatch.setenv(k, v) if on else monkeypatch.delenv(k, raising=False)
    html = make_site(tmp_path, mutate=_mutate).read_text(encoding="utf-8")
    asahi, nyt, cx = _attrs(html, ASAHI), _attrs(html, NYT), _attrs(html, CAIXIN_G)
    assert asahi and nyt and cx
    assert all(a["data-read"] == "" and a["data-part"] == (ASAHI if on else "") for a in asahi)
    assert all(a["data-read"] == "" and a["data-part"] == "" and "data-noread" not in a for a in nyt)
    assert all(a["data-ot"] == "Made-up headline" and a["data-feed"].startswith("A made-up feed summary") for a in nyt)
    assert all(a["data-part"] == "" and (a.get("data-noread") == "addr") == on for a in cx)   # partial 인데 주소를 못 풂
    assert all("data-feed" not in a for a in cx)                                          # 이슈가 빌린 리드는 안 나감


def test_page_attributes_on_opinion_analysis_and_stance(tmp_path, monkeypatch):
    """작은 링크(논평·지정 칼럼·분석·입장 차이)에도 그 기사 자신의 제목·요약."""
    from tests.test_render_browser import make_site
    from tests.test_s54 import _op_edition
    monkeypatch.setenv("READER_URL", "https://reader.test")
    monkeypatch.setenv("READER_KEY", "k")
    urls = {k: f"https://www.nytimes.com/{k}" for k in ("col", "an", "pick", "st")}

    def mutate(ed):
        _op_edition(ed)
        base = ed["opinion"]["columns"][0]
        row = lambda k: {**base, "id": k, "url": urls[k], "source": "New York Times", "lang": "en", "title": f"Invented {k}", "ko_title": f"지어낸 {k}", "lead": f"{LEAD} {k}."}  # noqa: E731
        ed["opinion"]["columns"].insert(0, row("col"))
        ed["analysis"], ed["picks"] = [row("an")], [row("pick")]
        g = next(g for ps in ed["sections"].values() for it in ps for g in (it.get("stance") or {}).get("lean", []) if any(c["issue_id"] == it["issue_id"] for c in ed["compare"]))
        for it in [i for ps in ed["sections"].values() for i in ps] + ed["compare"]:
            for x in (it.get("stance") or {}).get("lean", []):
                if x["articles"][0]["url"] == g["articles"][0]["url"] and x is not g:
                    x["articles"][0] = {**row("st")}
        g["articles"][0] = {**row("st")}
    html = make_site(tmp_path, mutate=mutate).read_text(encoding="utf-8")
    for k, u in urls.items():
        rows = _attrs(html, u)
        assert rows, k
        assert all(a["data-ot"] == f"Invented {k}" and a["data-feed"] == f"{LEAD} {k}." for a in rows), (k, rows)
