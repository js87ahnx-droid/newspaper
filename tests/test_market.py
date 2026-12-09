"""증시 기사 시점 판정 (S28e, 2026-10-23 "23일 호에 21일 마감·22일 장중 기사가 22일 마감처럼 실렸다")."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from pipeline.cluster import Issue
from pipeline.collect import Article
from pipeline.market import apply, judge, last_closed, market_of, session_of, MARKETS

KST = ZoneInfo("Asia/Seoul")


def kst(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=KST)


REF_1023 = kst("2026-10-23 05:30")   # 10/23호 시간창 끝


@pytest.mark.parametrize("title,expect", [
    ("뉴욕증시, 스페이스X 실적에 기술주 강세…나스닥 1.1%↑(종합)", "us"),
    ("뉴욕증시, AI 불안에 하락 출발", "us"),
    ("Stock market today: Dow, S&P 500, Nasdaq slide as AI worries mount", "us"),
    ("[마감시황] 코스피, 외국인 매도에 3% 하락 마감", "kr"),
    ("Kospi ends higher on chip rally", "kr"),
    ("한국거래소, 코스닥 승강제 최상위에 절대평가제 도입 검토", None),      # 제도
    ("[뉴욕증시-주간전망] 흔들리는 AI 투심, 어디로 가야하오", None),         # 주간 전망
    ("나스닥 올라도 코스피는 급락…따로노는 한·미 증시, 왜?", None),          # 해설(물음표)
    ("美 나스닥 2주 새 1100P 하락…AI 기업들, 고금리에 빚 부담 커졌다", None),  # 여러 날
    ("[단독] 나스닥처럼 제한 없어…1군 기업 300곳 될 수도", None),
    ("[특징주] 엠에스바이오, 코스닥 입성 첫날 공모가 대비 70%↑(종합)", None),      # 종목 기사
    ("엔비디아와 '기판 동맹'…삼성전기, 코스피 약세에도 4% 상승", None),
    ("스페이스X·테슬라합병에 '중국' 복병…테슬라 중국공장 운명은?", None),
])
def test_market_of(title, expect):
    assert market_of(title) == expect


def test_session_us_dst():
    """서머타임(10월): 뉴욕 16:00 = 05:00 KST. 22일 06:14 KST 기사는 21일(현지) 마감, 22:53 KST 는 22일 장중."""
    assert session_of("us", "뉴욕증시, 기술주 강세…나스닥 1.1%↑(종합)", kst("2026-10-22 06:14")) == (date(2026, 10, 21), "close")
    assert session_of("us", "뉴욕증시, AI 불안에 하락 출발", kst("2026-10-22 22:53")) == (date(2026, 10, 22), "intraday")
    assert session_of("us", "나스닥 선물 약세", kst("2026-10-22 14:00")) == (date(2026, 10, 22), "pre")
    assert last_closed(MARKETS["us"], REF_1023) == date(2026, 10, 22)


def test_1023_case_drops_old_close_and_marks_intraday():
    reports = [
        {"id": "spacex", "market": "us", "title": "뉴욕증시, 스페이스X 실적에 기술주 강세…나스닥 1.1%↑(종합)", "published": kst("2026-10-22 06:14")},
        {"id": "fut", "market": "us", "title": "나스닥 선물 약세", "published": kst("2026-10-22 14:00")},
        {"id": "open", "market": "us", "title": "뉴욕증시, AI 불안에 하락 출발", "published": kst("2026-10-22 22:53")},
    ]
    v = judge(reports, REF_1023)
    assert v["spacex"]["keep"] is False and "지난 거래일" in v["spacex"]["why"]
    assert v["fut"]["keep"] is False                      # 같은 거래일 장중 소식이 더 새 것
    assert v["open"]["keep"] is True and v["open"]["asof"] == "뉴욕증시 22일(현지) 장중"


def test_close_report_supersedes_intraday():
    reports = [
        {"id": "open", "market": "us", "title": "뉴욕증시, AI 불안에 하락 출발", "published": kst("2026-10-22 22:53")},
        {"id": "close", "market": "us", "title": "뉴욕증시, AI 우려에 나스닥 2% 급락 마감", "published": kst("2026-10-23 05:12")},
    ]
    v = judge(reports, REF_1023)
    assert v["open"]["keep"] is False and v["close"]["keep"] is True
    assert v["close"]["asof"] == "뉴욕증시 22일(현지) 마감"


def test_est_session_still_open_at_0530():
    """서머타임 끝난 뒤(11월): 05:30 KST = 15:30 EST — 장이 아직 열려 있다. 장중 기사가 최신, 금요일 마감은 앞선 소식."""
    ref = kst("2026-11-10 05:30")
    assert last_closed(MARKETS["us"], ref) == date(2026, 11, 6)
    reports = [
        {"id": "fri", "market": "us", "title": "뉴욕증시, 기술주 반등…나스닥 1%↑(종합)", "published": kst("2026-11-09 06:10")},
        {"id": "mon", "market": "us", "title": "뉴욕증시, 금리 부담에 하락 출발", "published": kst("2026-11-10 00:30")},
    ]
    v = judge(reports, ref)
    assert session_of("us", reports[0]["title"], reports[0]["published"]) == (date(2026, 11, 6), "close")
    assert v["fri"]["keep"] is False and v["mon"]["keep"] is True and v["mon"]["asof"] == "뉴욕증시 9일(현지) 장중"


def test_weekend_keeps_friday_close():
    ref = kst("2026-10-26 05:30")   # 월요일 호 = 일요일 16:30 EDT
    assert last_closed(MARKETS["us"], ref) == date(2026, 10, 23)
    v = judge([{"id": "f", "market": "us", "title": "뉴욕증시, 혼조 마감", "published": kst("2026-10-24 06:10")}], ref)
    assert v["f"]["keep"] is True and v["f"]["asof"] == "뉴욕증시 23일(현지) 마감"


def test_kospi_sessions_and_holiday():
    v = judge([
        {"id": "old", "market": "kr", "title": "코스피 2% 상승 마감", "published": kst("2026-10-21 15:40")},
        {"id": "open", "market": "kr", "title": "코스피, 외국인 매도에 하락 출발", "published": kst("2026-10-22 09:05")},
        {"id": "close", "market": "kr", "title": "[마감시황] 코스피 3% 하락 마감", "published": kst("2026-10-22 15:40")},
        {"id": "kq", "market": "kr", "title": "코스닥, 2차전지 약세에 1% 하락 마감", "published": kst("2026-10-22 15:45")},
    ], REF_1023)
    assert [v[k]["keep"] for k in ("old", "open", "close", "kq")] == [False, False, True, True]
    assert v["close"]["asof"] == "코스피 22일 마감" and v["kq"]["asof"] == "코스닥 22일 마감"
    # 한글날(10/9 금) 휴장: 10/12(월) 05:30 의 가장 최근 장은 10/8
    assert last_closed(MARKETS["kr"], kst("2026-10-12 05:30")) == date(2026, 10, 8)


def _art(aid, title, published):
    return Article(id=aid, url=f"https://x/{aid}", source="연합뉴스", country="KR", lean="통신·공영", media_type="통신", weight=1.0,
                   paywall=False, kind="rss", title=title, lead="", lang="ko", published=published, date_source="feed")


def test_apply_switches_to_newest_report_and_drops_stale():
    from tests.test_edit import _sc
    arts = {a.id: a for a in [
        _art("a1", "뉴욕증시, 스페이스X 실적에 기술주 강세…나스닥 1.1%↑(종합)", "2026-10-21T21:14:00+00:00"),   # 22일 06:14 KST
        _art("a2", "뉴욕증시, AI 불안에 하락 출발", "2026-10-22T13:53:00+00:00"),                       # 22일 22:53 KST
        _art("b1", "뉴욕증시, 기술주 강세…나스닥 1.1%↑", "2026-10-21T21:20:00+00:00"),
        _art("c1", "한국거래소, 코스닥 승강제 최상위에 절대평가제 도입 검토", "2026-10-22T01:00:00+00:00"),
    ]}
    s_mixed = _sc("mixed", arts["a1"].title, [])
    s_mixed.issue.article_ids, s_mixed.issue.rep_article = ["a1", "a2"], "a1"   # 대표는 묵은 마감 기사, 묶음에 새 장중 기사
    s_old = _sc("old", arts["b1"].title, [])
    s_old.issue.article_ids, s_old.issue.rep_article = ["b1"], "b1"
    s_kq = _sc("kq", arts["c1"].title, [])
    s_kq.issue.article_ids, s_kq.issue.rep_article = ["c1"], "c1"
    kept, st = apply([s_mixed, s_old, s_kq], arts, REF_1023)
    assert [s.issue.id for s in kept] == ["mixed", "kq"]
    assert s_mixed.issue.rep_article == "a2" and s_mixed.issue.title == "뉴욕증시, AI 불안에 하락 출발"
    assert s_mixed.issue.extra["asof"] == "뉴욕증시 22일(현지) 장중" and "asof" not in s_kq.issue.extra
    assert st["reports"] == 2 and len(st["dropped"]) == 1 and st["switched"] == 1


def test_same_session_reports_merged_and_older_ones_become_updates():
    """S29a: 뉴욕 22일 마감 이슈 셋은 점수 높은 하나로 합치고, 빠진 22일 장중은 그 이슈의 앞선 보도로.
    S46: 지난 거래일(21일) 마감은 앞선 보도로도 붙이지 않는다 ("과거 기사는 꼭 필요한 경우가 아니면 배제")."""
    from tests.test_edit import _sc
    rows = [
        ("old", "뉴욕증시, 스페이스X 실적에 기술주 강세…나스닥 1.1%↑(종합)", "2026-10-21T21:14:00+00:00", 3.0),
        ("open", "뉴욕증시, AI 불안에 하락 출발", "2026-10-22T13:53:00+00:00", 2.0),
        ("c1", "뉴욕증시, AI 불안 재고조에 기술주 급락…나스닥 2.6%↓", "2026-10-22T20:15:00+00:00", 1.0),
        ("c2", "AI 투자비 부담에 흔들린 뉴욕증시… 나스닥 2.6% 급락 마감", "2026-10-22T20:22:00+00:00", 1.5),
        ("c3", "뉴욕증시, AI투자 불안에 나스닥 2.6%↓…반도체지수 6.7% 급락(종합)", "2026-10-22T21:35:00+00:00", 0.5),
    ]
    arts, scored = {}, []
    for iid, title, pub, final in rows:
        arts[iid] = _art(iid, title, pub)
        s = _sc(iid, title, [], final=final)
        s.issue.article_ids, s.issue.rep_article = [iid], iid
        scored.append(s)
    kept, st = apply(scored, arts, REF_1023)
    assert [s.issue.id for s in kept] == ["c2"]                          # 같은 시점 셋 중 점수 높은 것
    host = kept[0]
    assert set(host.issue.article_ids) == {"c1", "c2", "c3"} and st["merged"] == 2
    ups = sorted(host.issue.extra["updates"], key=lambda u: u["published"])
    assert [u["title"] for u in ups] == [rows[1][1]] and st["attached"] == 1
    assert ups[0]["asof"] == "뉴욕증시 22일(현지) 장중"
    assert any("21일" not in d and "2026-10-21" in d for d in st["dropped"])   # 21일 마감은 빠진 목록에만


def test_earlier_reports_inside_issue_become_updates():
    """S29b: 한 묶음 안의 22일 장중 기사는 22일 마감 대표 기사의 앞선 보도로."""
    from tests.test_edit import _sc
    arts = {a.id: a for a in [_art("o", "뉴욕증시, AI 불안에 하락 출발", "2026-10-22T13:53:00+00:00"),
                              _art("c", "뉴욕증시, AI 불안 재고조에 기술주 급락…나스닥 2.6%↓", "2026-10-22T20:15:00+00:00")]}
    s = _sc("x", arts["o"].title, [])
    s.issue.article_ids, s.issue.rep_article = ["o", "c"], "o"
    kept, _ = apply([s], arts, REF_1023)
    assert kept[0].issue.rep_article == "c"
    assert [(u["title"], u["asof"]) for u in kept[0].issue.extra["updates"]] == [(arts["o"].title, "뉴욕증시 22일(현지) 장중")]


def test_previous_session_close_inside_issue_is_removed():
    """S46 (11/13호): 같은 묶음에 든 지난 거래일 마감은 앞선 보도로도, 다른 매체 줄로도 남지 않는다. 같은 거래일 출발은 남음."""
    from tests.test_edit import _sc
    arts = {a.id: a for a in [_art("old", "코어위브 훈풍에 뉴욕증시 일제히 상승…나스닥 1.6%↑", "2026-10-21T21:02:00+00:00"),
                              _art("o", "뉴욕증시, AI 불안에 하락 출발", "2026-10-22T13:53:00+00:00"),
                              _art("c", "뉴욕증시, AI 불안 재고조에 기술주 급락…나스닥 2.6%↓", "2026-10-22T20:15:00+00:00")]}
    s = _sc("x", arts["old"].title, [])
    s.issue.article_ids, s.issue.rep_article = ["old", "o", "c"], "old"
    kept, _ = apply([s], arts, REF_1023)
    assert kept[0].issue.rep_article == "c" and kept[0].issue.article_ids == ["o", "c"]
    assert [u["title"] for u in kept[0].issue.extra["updates"]] == [arts["o"].title]


def test_previous_close_stays_when_nothing_newer():
    """S46: 더 새 거래일 시황이 없으면 기준 시각에 끝난 가장 최근 장 마감은 그대로 실린다 (꼭 필요한 경우)."""
    from tests.test_edit import _sc
    a = _art("c", "뉴욕증시, AI 불안 재고조에 기술주 급락…나스닥 2.6%↓", "2026-10-22T21:15:00+00:00")
    s = _sc("x", a.title, [])
    s.issue.article_ids, s.issue.rep_article = ["c"], "c"
    kept, st = apply([s], {"c": a}, REF_1023)
    assert [k.issue.id for k in kept] == ["x"] and not st["dropped"]


# ---------- S62: 뉴욕 23시간 거래 (2026-12) — 거래일·마감은 정규장 기준, 정규장 밖 시황은 다음 거래일 개장 전 ----------
@pytest.mark.parametrize("title,pub,expect,asof", [
    ("뉴욕증시 야간거래서 하락…엔비디아 3%↓", "2026-12-09 14:00", (date(2026, 12, 9), "pre"), "뉴욕증시 9일(현지) 야간"),   # 뉴욕 12/9 00:00
    ("US stocks slip in overnight trading as yields rise", "2026-12-09 15:30", (date(2026, 12, 9), "pre"), "뉴욕증시 9일(현지) 야간"),
    ("Nasdaq futures rise in overnight trading", "2026-12-09 14:00", (date(2026, 12, 9), "pre"), "뉴욕증시 9일(현지) 개장 전"),  # 선물이면 지금처럼
    ("뉴욕증시, 야간거래 포함 하락 마감", "2026-12-09 06:20", (date(2026, 12, 8), "close"), "뉴욕증시 8일(현지) 마감"),        # 마감 말 → 지금처럼
    ("뉴욕증시, 기술주 강세…나스닥 1.1%↑(종합)", "2026-12-09 06:20", (date(2026, 12, 8), "close"), "뉴욕증시 8일(현지) 마감"),  # 정규장 마감 기사 그대로
    ("코스피, 시간외 거래서 상승", "2026-12-09 17:00", (date(2026, 12, 9), "close"), "코스피 9일 마감"),                        # 한국 시장은 그대로
    # 리뷰: 시간외(정규장 마감 ~20:00 뉴욕)는 그날 마감 소식 그대로 — 아침 마감 기사를 밀어내지 않게
    ("나스닥, 시간외 거래서 2% 급등", "2026-12-09 08:30", (date(2026, 12, 8), "close"), "뉴욕증시 8일(현지) 마감"),           # 뉴욕 12/8 18:30
    ("뉴욕증시 혼조…다우 0.3%↑, 엔비디아 시간외 4%↓", "2026-12-09 06:15", (date(2026, 12, 8), "close"), "뉴욕증시 8일(현지) 마감"),
    ("Wall Street ends higher; Oracle slides in extended trading", "2026-12-09 06:15", (date(2026, 12, 8), "close"), "뉴욕증시 8일(현지) 마감"),
    ("뉴욕증시 야간거래서 상승…엔비디아 2%↑", "2026-12-09 09:30", (date(2026, 12, 8), "close"), "뉴욕증시 8일(현지) 마감"),   # 뉴욕 19:30 — 아직 시간외
    # 장중 기사에 overnight 이 들어가도 장중 그대로
    ("Wall Street opens higher after overnight trading selloff", "2026-12-08 23:40", (date(2026, 12, 8), "intraday"), "뉴욕증시 8일(현지) 장중"),
    ("뉴욕증시 야간거래 급락 딛고 상승 출발", "2026-12-08 23:40", (date(2026, 12, 8), "intraday"), "뉴욕증시 8일(현지) 장중"),
    # 야간 거래 아닌 overnight·한국 시장 섞인 기사는 지금처럼
    ("Asian shares rise after Wall Street's overnight rally", "2026-12-09 12:00", (date(2026, 12, 8), "close"), "뉴욕증시 8일(현지) 마감"),
    ("나스닥 야간거래 급락에 코스피도 하락", "2026-12-09 14:00", (date(2026, 12, 8), "close"), "뉴욕증시 8일(현지) 마감"),   # 한국 시장 섞이면 야간 판정 안 함
])
def test_off_hours_sessions(title, pub, expect, asof):
    from pipeline.market import label
    m = market_of(title)
    assert m is not None, title
    got = session_of(m, title, kst(pub))
    assert got == expect, (title, got)
    assert label(m, title, *got) == asof


def test_overnight_report_becomes_earlier_update_of_same_session_close():
    """23시간 거래: 같은 거래일(12/9) 정규장 마감 기사가 있으면 그 전 야간 기사는 따로 실리지 않고 '앞선 보도'로 붙는다."""
    from tests.test_edit import _sc
    arts = {a.id: a for a in [_art("n", "뉴욕증시 야간거래서 하락…엔비디아 3%↓", "2026-12-09T05:00:00+00:00"),       # 뉴욕 12/9 00:00
                              _art("c", "뉴욕증시, 기술주 반등…나스닥 1.2%↑", "2026-12-09T21:20:00+00:00")]}         # 뉴욕 12/9 16:20
    scored = []
    for iid in ("n", "c"):
        s = _sc(iid, arts[iid].title, [])
        s.issue.article_ids, s.issue.rep_article = [iid], iid
        scored.append(s)
    kept, st = apply(scored, arts, kst("2026-12-10 06:30"))
    assert [s.issue.id for s in kept] == ["c"] and kept[0].issue.extra["asof"] == "뉴욕증시 9일(현지) 마감"
    assert [(u["title"], u["asof"]) for u in kept[0].issue.extra["updates"]] == [(arts["n"].title, "뉴욕증시 9일(현지) 야간")]


def test_regular_session_is_the_trading_day():
    """정규장(09:30~16:00 뉴욕)이 거래일·마감 기준 — 23시간 거래여도 바꾸지 않음 (사용자 지정 '주간장 끝나고')."""
    us = MARKETS["us"]
    assert (us.open.isoformat(), us.close.isoformat()) == ("09:30:00", "16:00:00")
    assert last_closed(us, kst("2026-12-09 05:59")) == date(2026, 12, 7)   # 12/8 정규장은 06:00 KST 에 끝남 (야간 거래와 무관)
    assert last_closed(us, kst("2026-12-09 06:01")) == date(2026, 12, 8)


def test_after_hours_report_does_not_push_out_close():
    """리뷰 Blocker 1: 12/9 아침(06:30 발행) — 06:10 마감 기사와 06:20 시간외 기사가 함께 와도 마감 기사가 지면에 남는다."""
    from tests.test_edit import _sc
    arts = {a.id: a for a in [_art("c", "뉴욕증시, 기술주 강세…나스닥 1.1%↑(종합)", "2026-12-08T21:10:00+00:00"),
                              _art("a", "[뉴욕증시] 엔비디아 실적 뒤 야간거래서 5% 급등", "2026-12-08T21:20:00+00:00")]}
    scored = []
    for iid, final in (("c", 1.0), ("a", 2.0)):
        s = _sc(iid, arts[iid].title, [], final=final)
        s.issue.article_ids, s.issue.rep_article = [iid], iid
        scored.append(s)
    kept, _ = apply(scored, arts, kst("2026-12-09 05:30"))
    assert len(kept) == 1 and "c" in kept[0].issue.article_ids
    assert kept[0].issue.extra["asof"] == "뉴욕증시 8일(현지) 마감"


def test_early_close_day():
    """S63: 12/24 은 13:00(뉴욕) 조기 폐장 — 그 뒤 기사는 마감 소식, 마감 기준도 13:00."""
    us = MARKETS["us"]
    assert last_closed(us, kst("2026-12-25 02:59")) == date(2026, 12, 23)
    assert last_closed(us, kst("2026-12-25 03:01")) == date(2026, 12, 24)
    assert session_of("us", "뉴욕증시, 기술주 강세…나스닥 1.1%↑(종합)", kst("2026-12-25 03:20")) == (date(2026, 12, 24), "close")
    assert session_of("us", "뉴욕증시, 기술주 강세…나스닥 1.1%↑(종합)", kst("2026-12-25 02:30")) == (date(2026, 12, 24), "intraday")
    assert session_of("us", "뉴욕증시, 기술주 강세…나스닥 1.1%↑(종합)", kst("2026-12-23 06:20")) == (date(2026, 12, 22), "close")   # 평일은 16:00
