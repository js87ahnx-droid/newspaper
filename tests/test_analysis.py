"""S14 본문 기반 이슈 분석: 본문 받기, 요약 검사, 본문 베끼기 거부, 저장 안 함."""
import asyncio
import json
from datetime import date

import httpx

from pipeline import bodies as B
from pipeline.llm import Budget, check_summary, enrich, new_facts, title_overlap
from pipeline.settings import Llm, load_interests

BODY = ("서울시는 16일 지하철 9호선 연장 구간을 다음 달 1일 개통한다고 밝혔다. 새 구간은 중앙보훈병원역에서 고덕역까지 "
        "4.1㎞로 정거장 4곳이 생긴다. 시는 출퇴근 시간 배차 간격을 3분대로 줄이고 급행열차도 함께 운행할 계획이다. ") * 3
TITLE = "지하철 9호선 연장 구간 개통"


def item(iid="i1", url="https://a.test/1", title=TITLE):
    return {"issue_id": iid, "title": title, "lead": "리드", "timeline": [
        {"date": "2026-10-15", "title": "9호선 연장 시운전", "summary": "시운전 시작"}],
        "articles": [{"id": "a1", "url": url, "source": "연합뉴스", "lean": "중도", "country": "KR", "lang": "ko",
                      "title": title, "lead": "리드", "published": "2026-10-16T01:00:00+00:00"},
                     {"id": "a2", "url": "https://b.test/2", "source": "한겨레", "lean": "진보", "country": "KR", "lang": "ko",
                      "title": "9호선 4단계 다음달 개통", "lead": "리드2", "published": "2026-10-16T02:00:00+00:00"}]}


GOOD = {"headline": "9호선 강동 연장 내달 개통", "summary": (
    "서울시가 9호선 중앙보훈병원~고덕 4.1㎞ 구간을 11월 1일 연다. 정거장 네 곳이 새로 생기며 출퇴근 배차를 3분대로 "
    "줄이고 급행도 다닌다. 강동권 주민의 도심 이동 시간이 짧아질 전망이다."),
    "background": "지난달 시운전을 시작했다.", "points": ["혼잡도"], "brief": "9호선 연장, 내달 1일 개통",
    "stances": [{"source": "연합뉴스", "view": "개통 일정과 운행 계획을 전함"}, {"source": "한겨레", "view": "주민 교통 편의에 초점"}]}


def runner_with(out_by_id, calls):
    def run(prompt):
        calls.append(prompt)
        return json.dumps({"result": json.dumps({"issues": out_by_id}, ensure_ascii=False)})
    return run


def cfg(**kw):
    return Llm(enabled=True, model="haiku", max_calls_per_day=10, timeout_sec=10, analysis_batch=2, **kw)


def test_summary_checks():
    assert check_summary(GOOD["summary"], [TITLE]) is None
    assert check_summary("지하철 9호선 연장 구간 개통 지하철 9호선 연장 구간 개통 지하철 9호선 연장 구간 개통", [TITLE]) == "제목 되풀이"
    assert check_summary("짧다", [TITLE]) == "짧음"
    assert title_overlap(GOOD["summary"], TITLE) < 0.6 and new_facts(GOOD["summary"], TITLE) >= 3


def test_copied_span_detects_verbatim_body():
    copied = "기사에 따르면 " + BODY[20:90] + " 라고 한다."
    assert B.copied_span(copied, [BODY])
    assert B.copied_span(GOOD["summary"], [BODY]) is None


def test_analysis_attached_and_body_never_saved(tmp_path):
    calls = []
    ed = {"sections": {"front": [item()]}, "compare": [], "stats": {}}
    budget = Budget(tmp_path / "u.json", date(2026, 10, 16), 10)
    out = enrich(ed, cfg(), load_interests().foreign_display, tmp_path / "llm.json", budget,
                 runner=runner_with({"i1": GOOD}, calls), bodies={"https://a.test/1": BODY})
    an = out["sections"]["front"][0]["llm"]["analysis"]
    assert an["headline"] == GOOD["headline"] and len(an["stances"]) == 2
    # 프롬프트에는 본문, 지난 경과가 들어가고
    assert "중앙보훈병원역" in calls[0] and "시운전 시작" in calls[0] and "(본문 없음)" in calls[0]
    # 저장된 캐시에는 LLM 글만 (본문 문장 없음)
    saved = (tmp_path / "llm.json").read_text(encoding="utf-8")
    assert "중앙보훈병원역에서 고덕역까지" not in saved and GOOD["brief"] in saved
    assert out["stats"]["llm"]["analysis"]["articles_with_body"] == 1


def test_analysis_rejects_repeat_and_copy(tmp_path):
    repeat = dict(GOOD, summary=f"{TITLE}. {TITLE}. {TITLE}.")
    copied = dict(GOOD, summary="서울시 발표 내용이다. " + BODY[:120])
    ed = {"sections": {"front": [item("i1"), item("i2", url="https://a.test/2")]}, "compare": [], "stats": {}}
    out = enrich(ed, cfg(), load_interests().foreign_display, tmp_path / "llm.json",
                 Budget(tmp_path / "u.json", date(2026, 10, 16), 10),
                 runner=runner_with({"i1": repeat, "i2": copied}, []), bodies={"https://a.test/2": BODY})
    rej = out["stats"]["llm"]["analysis"]["rejected"]
    assert rej == {"i1": "제목 되풀이", "i2": "본문 그대로 옮김"}
    assert all("analysis" not in it.get("llm", {}) for it in out["sections"]["front"])


def test_mixed_latin_detects_stray_english():
    from pipeline.llm import mixed_latin
    assert mixed_latin("공화당에서는 호significant 두 명이 반대했다.")
    assert mixed_latin("의원들은 significant반대 의견을 냈다.")
    for ok in ["대형 AI 데이터센터가 늘었다.", "iPhone을 내놓았다.", "OpenAI는 밝혔다.", "G7 정상회의", "금리를 0.25%p 내렸다.",
               "엔비디아(Nvidia)는", "https://www.example.com/abc를 참고", "[Watch] 캐나다 총리",
               "수십km 떨어진 곳", "수백kg 무게", "기준금리를 수십bp 올렸다", "수천ha 숲이 탔다", "수백MW 발전소"]:
        assert not mixed_latin(ok), ok


def test_analysis_retries_mixed_english_once(tmp_path):
    """S57: 요약에 영어 낱말이 끼면 그 묶음만 한 번 더 묻는다. 두 번째에 고쳐지면 싣고, 또 섞이면 분석 없음."""
    bad = dict(GOOD, summary=GOOD["summary"].replace("정거장 네 곳이", "정거장 호significant 네 곳이"))
    answers = [{"i1": bad, "i2": bad}, {"i1": GOOD, "i2": bad}]
    calls = []

    def run(prompt):
        calls.append(prompt)
        if "headline" not in prompt:
            return json.dumps({"result": json.dumps({"issues": {}})})
        return json.dumps({"result": json.dumps({"issues": answers.pop(0) if answers else {}}, ensure_ascii=False)})
    ed = {"sections": {"front": [item("i1"), item("i2", url="https://a.test/2")]}, "compare": [], "stats": {}}
    out = enrich(ed, cfg(), load_interests().foreign_display, tmp_path / "llm.json",
                 Budget(tmp_path / "u.json", date(2026, 10, 16), 10), runner=run)
    st = out["stats"]["llm"]["analysis"]
    assert len([c for c in calls if "headline" in c]) == 2 and st["retried"] == 2 and st["asked"] == 2   # 다시 물은 것은 asked 에 안 셈
    assert st["rejected"] == {"i2": "영어 섞임"}
    front = out["sections"]["front"]
    assert front[0]["llm"]["analysis"]["summary"] == GOOD["summary"] and "analysis" not in front[1].get("llm", {})


def test_analysis_limited_to_top_issues_and_batched(tmp_path):
    calls = []
    items = [item(f"i{n}", url=f"https://a.test/{n}") for n in range(5)]
    ed = {"sections": {"front": items[:2], "briefs": items[2:]}, "compare": [], "stats": {}}
    enrich(ed, cfg(analysis_issues=3), load_interests().foreign_display, tmp_path / "llm.json",
           Budget(tmp_path / "u.json", date(2026, 10, 16), 10), runner=runner_with({}, calls))
    analysis_calls = [c for c in calls if "headline" in c]
    assert len(analysis_calls) == 2  # 상위 3개를 2개씩 → 2회
    assert '"i3"' not in "".join(analysis_calls) and '"i4"' not in "".join(analysis_calls)


def test_fetch_bodies_statuses(monkeypatch):
    html = "<html><body><article><h1>t</h1>" + "".join(f"<p>{BODY}</p>" for _ in range(2)) + "</article></body></html>"

    def handler(req):
        if req.url.host == "ok.test":
            return httpx.Response(200, text=html)
        if req.url.host == "short.test":
            return httpx.Response(200, text="<html><body><p>짧은 안내</p></body></html>")
        return httpx.Response(403)

    async def fake_decode(urls, timeout):
        return {u: ("https://ok.test/g" if "good" in u else None) for u in urls}

    monkeypatch.setattr(B, "_decode_google", fake_decode)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    res = asyncio.run(B.fetch_bodies([
        "https://ok.test/1", "https://short.test/1", "https://block.test/1",
        "https://news.google.com/rss/articles/good", "https://news.google.com/rss/articles/bad"], client=client))
    assert res["https://ok.test/1"].status == "ok" and "중앙보훈병원역" in res["https://ok.test/1"].text
    assert len(res["https://ok.test/1"].text) <= B.MAX_CHARS
    assert res["https://short.test/1"].status in ("짧음", "추출 실패")
    assert res["https://block.test/1"].status == "http 403"
    assert res["https://news.google.com/rss/articles/good"].url == "https://ok.test/g"
    assert res["https://news.google.com/rss/articles/bad"].status == "google 풀기 실패"


def test_structured_data_fallbacks():
    fusion = ('<script>Fusion.globalContent={"content_elements":[{"type":"text","content":"<b>첫</b> 문단"},'
              '{"type":"image"},{"type":"text","content":"둘째 문단"}]};Fusion.x=1;</script>')
    assert B._from_fusion(fusion) == "첫 문단\n둘째 문단"
    ld = '<script type="application/ld+json">{"@type":"NewsArticle","articleBody":"본문 &amp; 내용"}</script>'
    assert B._from_ldjson(ld) == "본문 & 내용"


def test_history_gets_llm_brief(tmp_path):
    from pipeline.__main__ import _history_summaries

    h = tmp_path / "2026-10-16.json"
    h.write_text(json.dumps({"edition": "2026-10-16", "issues": [
        {"id": "i1", "timeline": [{"date": "2026-10-16", "title": "t", "summary": None}]},
        {"id": "i2", "timeline": [{"date": "2026-10-16", "title": "u", "summary": None}]}]}), encoding="utf-8")
    ed = {"sections": {"front": [{"issue_id": "i1", "llm": {"analysis": GOOD}}, {"issue_id": "i2"}]}}
    _history_summaries(h, ed)
    data = json.loads(h.read_text(encoding="utf-8"))
    assert data["issues"][0]["timeline"][-1]["summary"] == GOOD["brief"]
    assert data["issues"][1]["timeline"][-1]["summary"] is None


def test_llm_analysis_merges_same_event_across_languages():
    from pipeline.llm import merge_duplicates

    def it(iid, src, an):
        return {"issue_id": iid, "articles": [{"id": iid, "source": src, "country": "KR" if src == "연합" else "US"}],
                "coverage": {"sources": 1}, "llm": {"analysis": an}}

    same = dict(GOOD, headline="신압록강대교 12년 만에 개통")
    other = dict(GOOD, headline="TSMC 6분기 연속 최대 순익", summary="TSMC는 3분기 순이익이 68.7% 늘었다. AI 칩 수요가 이끌었고 내년 투자도 늘린다.")
    ed = {"sections": {"front": [it("e1", "AP", same)], "politics": [it("k1", "연합", dict(same)), it("t1", "Reuters", other)]}}
    assert merge_duplicates(ed) == [("e1", "k1")]
    assert [x["issue_id"] for x in ed["sections"]["politics"]] == ["t1"]
    host = ed["sections"]["front"][0]
    assert host["merged"] == ["k1"] and host["coverage"]["sources"] == 2 and host["coverage"]["countries"] == 2


def test_call_records_usage_per_edition(tmp_path):
    """S23c: CLI 응답 봉투의 토큰·API 환산 금액을 호 단위로 쌓는다 (호출 수 상한과 같은 파일, 호가 다르면 따로)."""
    from pipeline.llm import call
    env = {"result": '{"ok": 1}', "total_cost_usd": 0.0123,
           "usage": {"input_tokens": 100, "cache_creation_input_tokens": 50, "cache_read_input_tokens": 7, "output_tokens": 30}}
    b = Budget(tmp_path / "u.json", date(2026, 10, 19), 10)
    for model in (None, "sonnet"):
        res, st = call("p", cfg(), b, runner=lambda _: json.dumps(env), model=model)
        assert res == {"ok": 1} and st == "ok"
    sp = Budget(tmp_path / "u.json", date(2026, 10, 19), 10).spent
    assert sp["usd"] == 0.0246 and sp["in"] == 300 and sp["out"] == 60 and sp["cache_read"] == 14
    assert sp["by_model"] == {"haiku": {"calls": 1, "usd": 0.0123}, "sonnet": {"calls": 1, "usd": 0.0123}}
    assert b.used == 2 and Budget(tmp_path / "u.json", date(2026, 10, 20), 10).spent["usd"] == 0
    call("p", cfg(), b, runner=lambda _: json.dumps({**env, "modelUsage": {"claude-haiku-5-5": {}}}))
    assert b.spent["by_model"]["claude-haiku-5-5"]["calls"] == 1   # 봉투가 실제 모델을 알려 주면 그 이름으로


def test_refused_calls_do_not_use_budget(tmp_path):
    """2026-11-03: 조직이 구독 사용을 막아 모든 호출이 거절됐는데 그것만으로 하루 상한을 채웠다 → 거절은 세지 않는다."""
    import json as _json

    from pipeline.llm import call
    from pipeline.settings import Llm
    cfg = Llm(enabled=True, model="haiku", max_calls_per_day=3, timeout_sec=10)
    b = Budget(tmp_path / "u.json", date(2026, 11, 3), 3)
    refused = lambda p: _json.dumps({"is_error": True, "result": "Your organization has disabled Claude subscription access"})  # noqa: E731

    def broken(p):
        raise RuntimeError("401")
    for run in (refused, broken) * 3:
        assert call("x", cfg, b, runner=run)[0] is None
    assert b.used == 0
    ok = lambda p: _json.dumps({"result": '{"a": 1}'})  # noqa: E731
    assert [call("x", cfg, b, runner=ok)[1] for _ in range(4)] == ["ok", "ok", "ok", "하루 호출 상한 3회 도달"]


def test_reset_budget_in_daily_script(tmp_path):
    """RESET_BUDGET=1 이면 그 호의 호출 수만 지운다 (다른 날·요금 기록은 그대로)."""
    import re
    import subprocess
    import sys
    from pathlib import Path
    sh = (Path(__file__).resolve().parent.parent / "scripts" / "daily.sh").read_text(encoding="utf-8")
    snippet = re.search(r'\$PY -c "(import json, sys;.*?)" "\$DATE"', sh).group(1)
    raw = tmp_path / "data" / "raw"
    raw.mkdir(parents=True)
    (raw / "llm-usage.json").write_text('{"2026-11-03": 62, "2026-11-02": 40, "cost": {"2026-11-03": {"usd": 1}}}', encoding="utf-8")
    subprocess.run([sys.executable, "-c", snippet, "2026-11-03", "llm-usage"], cwd=tmp_path, check=True, capture_output=True)
    import json as _json
    assert _json.loads((raw / "llm-usage.json").read_text(encoding="utf-8")) == {"2026-11-02": 40, "cost": {"2026-11-03": {"usd": 1}}}


def mixed_item():
    """S59: 한국 우대금리 묶음에 중국 차이신 기사가 섞인 이슈 — 대표·사진·머리기사가 차이신."""
    return {"issue_id": "m1", "title": "三季度银行业息差低位企稳", "lead": "中国银行业", "url": "https://cx.test/1",
            "source": "차이신", "lean": "경제지", "photo": "https://cx.test/p.jpg", "photo_source": "차이신",
            "headline_by": {"차이신": [1, "rss"], "한국경제": [3, "rss"]}, "pages_by": {"차이신": "A2"},
            "coverage": {"sources": 3, "countries": 2}, "timeline": [],
            "articles": [
                {"id": "c1", "url": "https://cx.test/1", "source": "차이신", "lean": "경제지", "country": "CN", "lang": "zh",
                 "title": "三季度银行业息差低位企稳", "lead": "中国银行业", "published": "2026-11-22T01:00:00+00:00"},
                {"id": "k1", "url": "https://hk.test/1", "source": "한국경제", "lean": "경제지", "country": "KR", "lang": "ko",
                 "title": "우대금리 축소 점검", "lead": "금융당국은", "published": "2026-11-22T02:00:00+00:00"},
                {"id": "k2", "url": "https://yh.test/1", "source": "연합뉴스", "lean": "중도", "country": "KR", "lang": "ko",
                 "title": "은행 우대금리 자체 점검", "lead": "시중은행", "published": "2026-11-22T03:00:00+00:00"},
                {"id": "k3", "url": "https://yh.test/2", "source": "연합뉴스", "lean": "중도", "country": "KR", "lang": "ko",
                 "title": "장기 고정금리 주담대 TF", "lead": "다음 달", "published": "2026-11-22T04:00:00+00:00"}]}


def test_prune_off_removes_only_that_article_and_moves_rep():
    from pipeline.llm import prune_off
    it = mixed_item()
    assert prune_off(it, ["https://cx.test/1"])
    assert [a["id"] for a in it["articles"]] == ["k1", "k2", "k3"]
    assert it["headline_by"] == {"한국경제": [3, "rss"]} and it["pages_by"] == {}
    assert it["coverage"] == {"sources": 2, "countries": 1}
    assert (it["source"], it["title"], it["url"]) == ("한국경제", "우대금리 축소 점검", "https://hk.test/1")   # 머리기사로 올린 매체가 먼저
    assert it["photo"] is None and it["photo_source"] is None
    assert it["off_removed"] == [{"source": "차이신", "title": "三季度银行业息差低位企稳"}]


def test_prune_off_rep_order_domestic_then_first():
    from pipeline.llm import prune_off
    it = mixed_item()
    it["headline_by"] = {"차이신": [1, "rss"]}
    it["articles"][1]["country"] = "US"
    prune_off(it, ["https://cx.test/1"])
    assert it["source"] == "연합뉴스" and it["url"] == "https://yh.test/1"   # 머리기사 매체가 없으면 국내 기사
    it = mixed_item()
    it["headline_by"] = {}
    for a in it["articles"]:
        a["country"] = "US"
    prune_off(it, ["https://cx.test/1"])
    assert it["url"] == "https://hk.test/1"                                  # 그것도 없으면 첫 기사


def test_prune_off_keeps_photo_and_rep_when_untouched():
    from pipeline.llm import prune_off
    it = mixed_item()
    assert prune_off(it, ["https://yh.test/2"])
    assert it["source"] == "차이신" and it["photo"] and it["pages_by"] == {"차이신": "A2"}
    assert [a["id"] for a in it["articles"]] == ["c1", "k1"]                 # 판정받은 기사가 다른 일이면 같은 매체의 안 보낸 기사도 (구현 리뷰 M2)
    it = mixed_item()
    it["articles"].append(dict(it["articles"][0], id="c2", url="https://cx.test/2"))   # 차이신 기사가 둘 — 하나만 분석에 감
    prune_off(it, ["https://cx.test/1"])
    assert "차이신" not in {a["source"] for a in it["articles"]} and it["photo"] is None
    it = mixed_item()
    assert not prune_off(it, [a["url"] for a in it["articles"]]) and len(it["articles"]) == 4   # 전부면 그대로
    assert not prune_off(it, ["https://none.test/"]) and "off_removed" not in it


def test_off_urls_numbers():
    from pipeline.llm import off_urls
    urls = ["u1", "u2", "u3"]
    assert off_urls([1], urls) == ["u1"]
    assert off_urls(["2", 9, "x", 0], urls) == ["u2"]
    assert off_urls([1, 2, 3], urls) == [] and off_urls("1", urls) == [] and off_urls(None, urls) == []


def test_analysis_off_prunes_issue_even_when_analysis_rejected(tmp_path):
    """S59: 분석 응답 off(기사 번호)로 그 기사를 뺀다 — 분석이 영어 섞임으로 버려져도. 프롬프트에 번호·off 지시."""
    calls = []
    bad = dict(GOOD, summary=GOOD["summary"].replace("정거장 네 곳이", "정거장 호significant 네 곳이"))
    it = mixed_item()
    seen = {}

    def run(prompt):
        calls.append(prompt)
        if "headline" not in prompt:
            return json.dumps({"result": json.dumps({"issues": {}})})
        # 프롬프트에서 차이신 기사의 번호를 찾아 off 로
        block = prompt[prompt.index("<data>"):]
        rows = json.loads(block[block.index("["):block.rindex("]") + 1]) if "[" in block else []
        arts = rows[0]["기사"]
        seen["arts"] = arts
        n = next(a["번호"] for a in arts if a["매체"] == "차이신")
        return json.dumps({"result": json.dumps({"issues": {"m1": dict(bad, off=[n])}}, ensure_ascii=False)})
    ed = {"sections": {"economy": [it]}, "compare": [], "stats": {}}
    out = enrich(ed, cfg(), load_interests().foreign_display, tmp_path / "llm.json",
                 Budget(tmp_path / "u.json", date(2026, 11, 23), 10), runner=run)
    head = calls[[i for i, c in enumerate(calls) if "headline" in c][0]]
    assert '"off"' in head and "중국 은행 실적" in head
    assert all("번호" in a for a in seen["arts"])
    got = out["sections"]["economy"][0]
    assert "차이신" not in {a["source"] for a in got["articles"]} and got["source"] == "한국경제"
    assert "analysis" not in got.get("llm", {})                              # 분석은 버려졌어도
    assert out["stats"]["off_removed"] == {"m1": [{"source": "차이신", "title": "三季度银行业息差低位企稳"}]}
    assert "다른 일 기사 뺌 1건" in out["stats"]["llm"]["status"]["analysis"]


def test_off_prunes_copies_and_clears_on_rerun(tmp_path):
    """S59 구현 리뷰 M1·N2·N1: 입장 비교면·종합면 후보 사본도 같이 거르고, 다시 enrich 하면 지난 기록을 새로."""
    from pipeline.llm import OFF_KEY
    it = mixed_item()
    it["angles"] = [mixed_item()]
    cmp_copy = mixed_item()
    ed = {"sections": {"economy": [it]}, "compare": [cmp_copy], "stats": {}}
    cache = tmp_path / "llm.json"
    cache.write_text(json.dumps({"analysis": {"m1": dict(GOOD)}, OFF_KEY: {"m1": ["https://cx.test/1"]}}), encoding="utf-8")
    out = enrich(ed, cfg(), load_interests().foreign_display, cache, Budget(tmp_path / "u.json", date(2026, 11, 23), 10),
                 runner=runner_with({}, []))
    for x in (out["sections"]["economy"][0], out["sections"]["economy"][0]["angles"][0], out["compare"][0]):
        assert "차이신" not in {a["source"] for a in x["articles"]} and x["off_removed"], x["issue_id"]
    # 다시 enrich — 이미 빠져 뺄 것이 없으면 기록도 없음
    out2 = enrich(out, cfg(), load_interests().foreign_display, cache, Budget(tmp_path / "u.json", date(2026, 11, 23), 10),
                  runner=runner_with({}, []))
    assert "off_removed" not in out2["stats"] and "off_removed" not in out2["sections"]["economy"][0]


def test_restance_after_prune_uses_remaining_articles():
    """S59 구현 리뷰 M3: 뺀 이슈만 남은 기사로 stance 다시 — 국내 기사만 남으면 다른 나라 묶음이 없다."""
    from pipeline.__main__ import restance
    from pipeline.collect import Article
    from pipeline.llm import prune_off
    from pipeline.stance import day_prior, stance

    it = mixed_item()
    arts = [Article(id=a["id"], url=a["url"], source=a["source"], country=a["country"], lean=a["lean"], media_type="종합지",
                    weight=1.0, paywall=False, kind="rss", title=a["title"], lead=a["lead"], lang=a["lang"],
                    published=a["published"], date_source="feed") for a in it["articles"]]
    by_id = {a.id: a for a in arts}
    prior = day_prior(arts)
    it["stance"] = stance(arts, prior)
    assert {g["code"] for g in it["stance"]["country"]} == {"CN", "KR"}
    untouched = mixed_item()
    untouched["issue_id"], untouched["stance"] = "m2", "그대로"
    prune_off(it, ["https://cx.test/1"])
    ed = {"sections": {"economy": [it, untouched]}, "compare": []}
    assert restance(ed, by_id, prior) == 1
    assert [g["code"] for g in it["stance"]["country"]] == ["KR"] and untouched["stance"] == "그대로"
