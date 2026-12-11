"""S65: 1면·각 면 머리 기사를 같은 이야기 최신 전개로 (2026-12-11 "최종 발행 기사는 같은 주제 최신 내용 확인하고 진행").

시험 자료 tests/data/s65_issues_1211.json: 12/11호 data/history 의 이슈 658개 — id·매체·기사(제목, 시각).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from pipeline.collect import Article
from pipeline.edit import Placed, followup_finder
from tests.test_edit import _sc

DATA = Path(__file__).resolve().parent / "data" / "s65_issues_1211.json"
LEAD = "634e674d3dc1ebb7"   # [속보] 국회 본회의 개의…곧 '조희대 대법원장 탄핵소추안' 표결 (12/10 17:15 KST)


def _a(aid, title, pub, src="연합뉴스"):
    return Article(id=aid, url=f"https://x/{aid}", source=src, country="KR", lean="", media_type="", weight=1.0,
                   paywall=False, kind="rss", title=title, lead="", lang="ko", published=pub, date_source="feed")


@pytest.fixture(scope="module")
def pool():
    rows = json.loads(DATA.read_text(encoding="utf-8"))
    arts, scored = {}, []
    for r in rows:
        ids = []
        for k, (title, pub) in enumerate(r["a"]):
            aid = f"{r['id']}-{k}"
            src = r["sources"][k % len(r["sources"])] if r["sources"] else "연합뉴스"
            arts[aid] = _a(aid, title, pub, src)
            ids.append(aid)
        s = _sc(r["id"], r["a"][0][0], [])
        s.issue.article_ids, s.issue.rep_article, s.issue.sources = ids, ids[0], list(r["sources"])
        scored.append(s)
    return scored, arts


def _titles(pool, ids):
    scored, arts = pool
    by = {s.issue.id: s for s in scored}
    return [arts[by[i].issue.rep_article].title for i in ids]


def test_lead_gets_later_developments(pool):
    scored, arts = pool
    find = followup_finder(scored, arts)
    lead = next(s for s in scored if s.issue.id == LEAD)
    got = [s.issue.id for s in find(Placed(lead, ["1면"]))]
    ts = _titles(pool, got)
    assert 1 <= len(got) <= 8, ts
    assert all(any(k in t for k in ("조희대", "曺", "탄핵", "대법원장")) for t in ts), ts
    assert any(any(k in t for k in ("가결", "헌재", "회견", "의결")) for t in ts), ts
    assert not any("Nvidia" in t or "엔비디아" in t for t in ts), ts


def test_candidates_are_newer_and_multi_source(pool):
    scored, arts = pool
    find = followup_finder(scored, arts)
    lead = next(s for s in scored if s.issue.id == LEAD)
    base = max(arts[i].published for i in lead.issue.article_ids)
    for s in find(Placed(lead, ["1면"])):
        assert max(arts[i].published for i in s.issue.article_ids) > base and len(s.issue.sources) >= 2


def test_unrelated_head_not_tied_to_lead(pool):
    scored, arts = pool
    find = followup_finder(scored, arts)
    nv = next(s for s in scored if s.issue.id == "50ac3ebef269dfc6")   # Nvidia 연봉 1달러
    assert LEAD not in {s.issue.id for s in find(Placed(nv, ["경제"]))}


def test_older_or_close_in_time_not_candidate():
    t = "조희대 대법원장 탄핵소추안 표결"
    arts, scored = {}, []
    for iid, pub in (("a", "2026-12-10T08:00:00+00:00"), ("b", "2026-12-10T08:30:00+00:00"),
                     ("c", "2026-12-10T07:00:00+00:00"), ("d", "2026-12-10T10:00:00+00:00")):
        ids = []
        for k, src in enumerate(("연합뉴스", "한겨레")):
            aid = f"{iid}{k}"
            arts[aid] = _a(aid, t + (" 가결" if iid == "d" else ""), pub, src)
            ids.append(aid)
        s = _sc(iid, t, [])
        s.issue.article_ids, s.issue.rep_article, s.issue.sources = ids, ids[0], ["연합뉴스", "한겨레"]
        scored.append(s)
    for k in range(120):   # 무관한 이슈가 많아야 위 조각이 "드문" 것이 된다
        aid = f"z{k}"
        arts[aid] = _a(aid, f"무관한 소식 번호{k}", "2026-12-10T09:00:00+00:00")
        s = _sc(aid, "무관", [])
        s.issue.article_ids, s.issue.rep_article, s.issue.sources = [aid], aid, ["연합뉴스"]
        scored.append(s)
    find = followup_finder(scored, arts)
    assert [s.issue.id for s in find(Placed(scored[0], ["1면"]))] == ["d"]   # b(30분 뒤)·c(앞)는 아님


# ---------- S65b: AI 가 고르면 바꾸기 (llm.refresh_heads) ----------
from datetime import date  # noqa: E402

from pipeline.llm import Budget, refresh_heads  # noqa: E402
from pipeline.settings import Llm  # noqa: E402

LLM = Llm(enabled=True, model="haiku", max_calls_per_day=10, timeout_sec=60)


def _it(iid, title, pub, **kw):
    d = {"issue_id": iid, "title": title, "lead": title + " 리드", "url": f"https://x/{iid}", "source": "연합뉴스", "lean": "통신·공영",
         "asof": None, "updates": [], "timeline": [], "photo": None, "photo_source": None, "reasons": ["주목도"], "reserve": False,
         "scores": {"final": 9.0, "frontline": 9.0}, "headline_by": {}, "pages_by": {}, "coverage": {"sources": 2}, "merged": [], "related": [],
         "articles": [{"id": f"{iid}-a", "source": "연합뉴스", "title": title, "url": f"https://x/{iid}", "published": pub, "lang": "ko"}]}
    d.update(kw)
    return d


def _edition():
    vote = _it("new", "조희대 탄핵소추안 가결…헌재 심판 개시", "2026-12-10T10:28:00+00:00", photo="https://img/new.jpg", scores={"final": 3.0})
    react = _it("react", "국힘, 탄핵안 처리 규탄대회", "2026-12-10T09:26:00+00:00")
    lead = _it("old", "[속보] 곧 조희대 탄핵소추안 표결", "2026-12-10T08:15:00+00:00", photo="https://img/old.jpg",
               headline_by={"경향신문": [1, "naver_a1"]}, followups=[react, vote],
               angles=[_it("new", "가결", "2026-12-10T10:28:00+00:00"), _it("ang", "헌법학자 견해", "2026-12-10T10:54:00+00:00")])
    pol = _it("p0", "여야 탄핵안 공방", "2026-12-10T07:00:00+00:00", followups=[vote])
    return {"edition": "2026-12-11", "sections": {"front": [lead, _it("f2", "엔비디아", "2026-12-10T00:00:00+00:00", followups=[])],
                                                 "politics": [pol, _it("new", "조희대 탄핵소추안 가결…헌재 심판 개시", "2026-12-10T10:28:00+00:00")]},
            "compare": [_it("old", "[속보] 곧 조희대 탄핵소추안 표결", "2026-12-10T08:15:00+00:00")], "stats": {}}


def _run(picks, calls=None):
    def runner(text):
        if calls is not None:
            calls.append(text)
        return json.dumps({"result": json.dumps({"picks": picks}, ensure_ascii=False)})
    return runner


def test_swap_keeps_slot_and_scores(tmp_path):
    ed = _edition()
    st = refresh_heads(ed, LLM, tmp_path / "c.json", Budget(tmp_path / "u.json", date(2026, 12, 11), 10),
                       runner=_run({"H0": "H0C1", "H1": "H1C0"}))
    head = ed["sections"]["front"][0]
    assert head["issue_id"] == "new" and head["title"].startswith("조희대 탄핵소추안 가결") and head["url"] == "https://x/new"
    assert head["photo"] == "https://img/new.jpg" and head["scores"]["final"] == 9.0 and head["headline_by"] == {"경향신문": [1, "naver_a1"]}
    assert [u["title"] for u in head["updates"]] == ["[속보] 곧 조희대 탄핵소추안 표결"] and "old" in head["merged"]
    assert {a["id"] for a in head["articles"]} == {"new-a", "old-a"}
    assert [a["issue_id"] for a in head["angles"]] == ["ang"]                      # 종합면 후보에서 빠짐
    assert [x["issue_id"] for x in ed["sections"]["politics"]] == ["p0"]           # 정치면에 따로 실린 같은 이슈는 빠짐, 정치 머리는 같은 후보를 못 씀
    assert ed["compare"][0]["issue_id"] == "new"                                    # 입장 비교 사본도
    assert st["swapped"] == [["[속보] 곧 조희대 탄핵소추안 표결", "조희대 탄핵소추안 가결…헌재 심판 개시"]]
    assert not any("followups" in x for ps in ed["sections"].values() for x in ps)


@pytest.mark.parametrize("picks", [{"H0": None}, {"H0": "H0C9"}, {"H0": "H1C0"}, {}])
def test_no_swap_on_null_or_bad_id(tmp_path, picks):
    ed = _edition()
    refresh_heads(ed, LLM, tmp_path / "c.json", Budget(tmp_path / "u.json", date(2026, 12, 11), 10), runner=_run(picks))
    assert ed["sections"]["front"][0]["issue_id"] == "old" and [x["issue_id"] for x in ed["sections"]["politics"]] == ["p0", "new"]


def test_failure_keeps_edition_and_cache_reused(tmp_path):
    ed = _edition()
    def boom(text):
        raise RuntimeError("You've hit your weekly limit · resets 10pm (UTC)")
    st = refresh_heads(ed, LLM, tmp_path / "c.json", Budget(tmp_path / "u.json", date(2026, 12, 11), 10), runner=boom)
    assert ed["sections"]["front"][0]["issue_id"] == "old" and "실패" in st["status"]
    assert not any("followups" in x for ps in ed["sections"].values() for x in ps)
    calls = []
    for k in range(2):   # 같은 호 다시 — 두 번째는 캐시
        ed = _edition()
        st = refresh_heads(ed, LLM, tmp_path / "c.json", Budget(tmp_path / "u.json", date(2026, 12, 11), 10),
                           runner=_run({"H0": "H0C1"}, calls))
        assert ed["sections"]["front"][0]["issue_id"] == "new"
    assert len(calls) == 1 and st["status"] == "캐시"


def test_merged_elsewhere_or_other_head_not_used(tmp_path):
    """구현 리뷰 M1·M2: 다른 지면 기사에 합쳐진 이슈, 다른 머리 기사 자신은 후보에서 빠진다 (두 번 실리거나 머리가 비지 않게)."""
    ed = _edition()
    ed["sections"]["politics"][1]["merged"] = ["zz"]
    lead = ed["sections"]["front"][0]
    lead["followups"] = [_it("zz", "탄핵 가결", "2026-12-10T10:30:00+00:00"), _it("f2", "엔비디아", "2026-12-10T10:30:00+00:00")]
    calls = []
    refresh_heads(ed, LLM, tmp_path / "c.json", Budget(tmp_path / "u.json", date(2026, 12, 11), 10),
                  runner=_run({"H0": "H0C0"}, calls))
    assert ed["sections"]["front"][0]["issue_id"] == "old" and [x["issue_id"] for x in ed["sections"]["front"]] == ["old", "f2"]
    assert all("탄핵 가결" not in c and "엔비디아" not in c.split("후보")[-1] for c in calls)


def test_swapped_coverage_matches_articles(tmp_path):
    ed = _edition()
    ed["sections"]["front"][0]["articles"][0]["source"] = "한겨레"
    refresh_heads(ed, LLM, tmp_path / "c.json", Budget(tmp_path / "u.json", date(2026, 12, 11), 10), runner=_run({"H0": "H0C1"}))
    assert ed["sections"]["front"][0]["coverage"]["sources"] == 2
