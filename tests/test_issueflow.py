"""S68 이슈 흐름 장부: 묶기·다시 만들기·AI 실패·메우기·고르기."""
import json
from datetime import date, timedelta

import pytest

from pipeline import issueflow as F
from pipeline.settings import IssueFlow, load_config

CFG = load_config()


def iss(i, title="버스 파업", n=4, placed=True, sig=("버스", "스파", "파업", "가람"), topic="society", summary=None, lang="ko"):
    return {"id": i, "title": title, "topic": topic, "days": 1, "signature": list(sig), "n_sources": n, "placed": placed,
            "timeline": [{"date": "x", "title": title, "summary": summary}],
            "articles": [{"source": "가신문", "title": title, "url": "https://a.test/" + i, "published": "p", "lang": lang}]}


def write(data, day, *issues):
    (data / "history").mkdir(parents=True, exist_ok=True)
    (data / "history" / f"{day}.json").write_text(json.dumps({"v": 2, "edition": day, "issues": list(issues)}, ensure_ascii=False), encoding="utf-8")


def ai(*answers, log=None):
    """차례로 답하는 가짜 AI. None 이면 실패."""
    it = iter(answers)

    def runner(prompt):
        if log is not None:
            log.append(prompt)
        a = next(it)
        if a is None:
            raise RuntimeError("막힘")
        return json.dumps({"result": json.dumps({"threads": a}, ensure_ascii=False)})
    return runner


def g(ids, thread=None, name="가람시 버스 파업", line="노사 협상 결렬", topic="society"):
    return {"thread": thread, "name": name, "topic": topic, "ids": ids, "line": line}


def run(data, day, runner=None, llm=True, start=None):
    return F.run(data, day, CFG.llm, llm, start=start, runner=runner)


def led(data):
    return json.loads((data / "issueflow.json").read_text(encoding="utf-8"))


def test_same_day_twice_same_file(tmp_path):
    write(tmp_path, "2026-12-01", iss("a"), iss("b", "산불"))
    ans = [g([1]), g([2], name="라온군 산불", line="산불 이틀째")]
    assert run(tmp_path, "2026-12-01", ai(ans))[0] == 0
    one = (tmp_path / "issueflow.json").read_text(encoding="utf-8")
    run(tmp_path, "2026-12-01", ai(ans))
    assert (tmp_path / "issueflow.json").read_text(encoding="utf-8") == one
    assert [t["id"] for t in led(tmp_path)["threads"]] == ["t1", "t2"]


def test_redo_keeps_id_when_name_changes_but_issue_overlaps(tmp_path):
    write(tmp_path, "2026-12-01", iss("a"), iss("b"))
    run(tmp_path, "2026-12-01", ai([g([1, 2])]))
    run(tmp_path, "2026-12-01", ai([g([1], name="가람시 버스 노조 파업")]))
    assert [(t["id"], t["name"]) for t in led(tmp_path)["threads"]] == [("t1", "가람시 버스 노조 파업")]


def test_parse_rules():
    p = lambda th, n=40: F.parse({"threads": th}, n, {"t1"})  # noqa: E731
    assert F.parse(None, 3, set()) is None and F.parse({"threads": "x"}, 3, set()) is None
    assert p([]) == []                                            # 이어질 일이 없는 날
    assert p([g([1], thread="t9")]) is None                       # 없는 사안뿐
    got = p([g([1, 99, "2", 1, True]), g([2, 3], thread="t1"), g([4], thread="t1"), g([5], name="Bus strike"), g([6], name="가" * 31)])
    assert [(x["thread"], x["ids"]) for x in got] == [(None, [1, 2]), ("t1", [3, 4])]
    assert p([g(list(range(1, 12))), g([20])])[0]["ids"] == [20]  # 25%(40건 중 10건) 넘는 묶음은 버림
    assert p([g([1], topic="날씨")])[0]["topic"] is None
    assert p([g([1], thread="t1", name="x")])[0]["name"] == ""     # 기존 사안은 원래 이름


def test_line_falls_back_and_event_has_no_body(tmp_path):
    x = iss("a", "Bus strike", lang="en", summary="버스 노조 파업 돌입")
    x["lead"] = "본문 문장"
    e = F.make_event("2026-12-01", [x], "no korean", None)
    assert e["line"] == "버스 노조 파업 돌입" and e["note"] == "" and e["front"] is None
    assert "본문" not in json.dumps(e, ensure_ascii=False)
    assert F.make_event("d", [iss("b", "버스 멈춰")], "가" * 61, set())["line"] == "버스 멈춰"
    assert F.make_event("d", [iss("a", n=2), iss("b", n=7)], "줄 하나", {"a"}) | {} == {
        **F.make_event("d", [iss("b", n=7), iss("a", n=2)], "줄 하나", {"a"})}
    assert F.make_event("d", [iss("a", n=2), iss("b", n=7)], "줄", {"a"})["n_sources"] == 7


def test_ai_failure_word_then_retried(tmp_path):
    write(tmp_path, "2026-12-01", iss("a"))
    run(tmp_path, "2026-12-01", ai([g([1])]))
    write(tmp_path, "2026-12-02", iss("b"), iss("c"), iss("d", "새 사건", sig=("새사", "사건")))
    code, notes = run(tmp_path, "2026-12-02", ai(None))
    x = led(tmp_path)
    assert code == 0 and x["days"] == {"2026-12-01": "ai", "2026-12-02": "word"}
    assert len(x["threads"]) == 1 and len(x["threads"][0]["events"][-1]["ids"]) == 1    # 1:1, 새 사안 0
    write(tmp_path, "2026-12-03", iss("e"))
    run(tmp_path, "2026-12-03", ai([g([1, 2], "t1"), g([3], name="새 사건 수사")], [g([1], "t1")]))
    x = led(tmp_path)
    assert x["days"]["2026-12-02"] == "ai" and [e["date"][-2:] for e in x["threads"][0]["events"]] == ["01", "02", "03"]


def test_ai_failure_keeps_good_day(tmp_path):
    write(tmp_path, "2026-12-01", iss("a"))
    run(tmp_path, "2026-12-01", ai([g([1])]))
    before = led(tmp_path)
    assert run(tmp_path, "2026-12-01", ai(None))[0] == 0
    run(tmp_path, "2026-12-01", llm=False)
    assert led(tmp_path) == before


def test_plan_days(tmp_path):
    for i in range(1, 11):
        write(tmp_path, f"2026-12-{i:02d}", iss("a"))
    h = tmp_path / "history"
    L = lambda **d: {**F.empty(), "days": {f"2026-12-{k[1:]}": v for k, v in d.items()}}  # noqa: E731
    assert F.plan_days(F.empty(), "2026-12-10", h) == ["2026-12-10"]                          # 장부 없음
    assert F.plan_days(L(d09="ai", d08="ai", d07="ai", d06="ai", d05="ai", d04="ai", d03="ai"), "2026-12-10", h) == ["2026-12-10"]
    assert F.plan_days(L(d06="ai"), "2026-12-10", h) == ["2026-12-08", "2026-12-09", "2026-12-10"]
    assert F.plan_days(L(d10="ai", d06="word"), "2026-12-05", h) == ["2026-12-05"]            # 지난 호 다시
    assert F.plan_days(L(d10="ai"), "2026-12-10", h, "2026-12-07") == [f"2026-12-{i:02d}" for i in (7, 8, 9, 10)]


def test_from_stops_on_ai_failure(tmp_path):
    for i in (1, 2, 3):
        write(tmp_path, f"2026-12-0{i}", iss("a"))
    code, notes = run(tmp_path, "2026-12-03", ai([g([1])], None), start="2026-12-01")
    assert code == 1 and "멈춤" in notes[-1]
    assert led(tmp_path)["days"] == {"2026-12-01": "ai"}


def test_redo_past_day_hides_future_and_keeps_name(tmp_path):
    write(tmp_path, "2026-12-01", iss("a"))
    write(tmp_path, "2026-12-02", iss("b"))
    run(tmp_path, "2026-12-01", ai([]))
    run(tmp_path, "2026-12-02", ai([g([1], line="파업 끝나 정상 운행")]))
    log = []
    run(tmp_path, "2026-12-01", ai([g([1], "t1", name="옛 이름", line="파업 예고")], log=log))
    assert "가람시 버스 파업" in log[0] and "정상 운행" not in log[0]
    t = led(tmp_path)["threads"]
    assert len(t) == 1 and t[0]["name"] == "가람시 버스 파업" and [e["line"] for e in t[0]["events"]] == ["파업 예고", "파업 끝나 정상 운행"]
    assert F.updated(led(tmp_path)) == "2026-12-02"


def thread(i, dates, n=4, front=None, topic="society"):
    return {"id": f"t{i}", "name": f"사안{i}", "topic": topic, "born": dates[0],
            "events": [{"date": d, "line": "줄", "note": "", "n_sources": n, "front": front, "ids": [], "sig": [], "articles": []} for d in dates]}


def ds(*back, end=date(2026, 12, 22)):
    return sorted((end - timedelta(days=b)).isoformat() for b in back)


def test_long_threads_not_pushed_out():
    L = {**F.empty(), "threads": [thread(i, ds(1)) for i in range(1, 200)] + [thread(500, ds(20, 21, 22))]}
    got = F.known_threads(L, "2026-12-22")
    assert len(got) == F.KNOWN_MAX and got[0]["id"] == "t500"


def test_prune():
    L = {**F.empty(), "days": {"2026-12-22": "ai"},
         "threads": [thread(1, ds(14)), thread(2, ds(15)), thread(3, ds(60, 61)), thread(4, ds(61, 62))]}
    F._prune(L, "2026-12-22")
    assert [t["id"] for t in L["threads"]] == ["t1", "t3"]


@pytest.mark.parametrize("text", ["{", "[]", '{"v":1}', '{"v":1,"seq":1,"days":{},"threads":[{"id":"t1"}]}'])
def test_broken_ledger_not_overwritten(tmp_path, text):
    write(tmp_path, "2026-12-01", iss("a"))
    (tmp_path / "issueflow.json").write_text(text, encoding="utf-8")
    with pytest.raises(F.LedgerError):
        run(tmp_path, "2026-12-01", ai([g([1])]))
    assert (tmp_path / "issueflow.json").read_text(encoding="utf-8") == text


def test_own_budget(tmp_path):
    write(tmp_path, "2026-12-01", iss("a"))
    (tmp_path / "raw").mkdir()
    (tmp_path / "raw" / "llm-usage.json").write_text('{"2026-12-01": 62}', encoding="utf-8")   # 지면용은 다 씀
    run(tmp_path, "2026-12-01", ai([g([1])]))
    assert led(tmp_path)["days"] == {"2026-12-01": "ai"}


def order(*ts, **kw):
    L = {**F.empty(), "days": {"2026-12-22": "ai"}, "threads": list(ts)}
    return F.pick(L, IssueFlow(**kw), {"society": 0.6, "politics": 1.0})


def test_pick():
    assert [t["id"] for t in order(thread(1, ds(0, 1)), thread(2, ds(0, 1, 2)))] == ["t2"]                      # 2일짜리 빠짐
    assert [t["id"] for t in order(thread(1, ds(0, 1, 2)), thread(2, ds(0, 1, 2, 3)))][0] == "t2"              # 날수
    assert [t["id"] for t in order(thread(1, ds(0, 1, 2)), thread(2, ds(0, 1, 2), n=7))][0] == "t2"           # 매체 수
    assert [t["id"] for t in order(thread(1, ds(0, 1, 2), front=False), thread(2, ds(0, 1, 2), front=True))][0] == "t2"   # 1면
    five, six = order(thread(1, ds(5, 6, 7))), order(thread(1, ds(6, 7, 8)))
    assert six[0]["score"] == pytest.approx(five[0]["score"] * 0.6, abs=1e-3)
    assert [t["id"] for t in order(thread(3, ds(0, 1, 2)), thread(2, ds(0, 1, 2)))] == ["t2", "t3"]            # 동점
    assert len(order(*[thread(i, ds(0, 1, 2)) for i in range(1, 80)], max=60)) == 60
    assert F.pick(F.empty(), IssueFlow(), {}) == []


def test_pick_unknown_front():
    t = thread(1, ds(0, 1, 2, 3))
    known = thread(2, ds(0, 1, 2, 3), front=False)
    a, b = order(t, known)
    assert a["id"] == "t1" and a["fronts"] is None and b["fronts"] == 0       # 모르는 기록이 밀리지 않음
    t["events"][0]["front"] = True
    assert order(t)[0]["fronts"] is None


@pytest.mark.parametrize("bad", [{"min_days": 1}, {"window_days": 2}, {"min_days": 20}, {"show": 61}, {"nope": 1}])
def test_config_rejects(bad):
    with pytest.raises(ValueError):
        IssueFlow(**bad)


def test_redo_split_group_stays_split(tmp_path):
    """다시 만들 때 AI 가 더 잘게 나누면 한 사안으로 합쳐지지 않는다 (구현 리뷰 B1)."""
    write(tmp_path, "2026-12-01", iss("a"), iss("b", "산불"))
    run(tmp_path, "2026-12-01", ai([g([1, 2], name="묶음 사안")]))
    run(tmp_path, "2026-12-01", ai([g([1]), g([2], name="라온군 산불")]))
    assert [(t["id"], t["name"], t["events"][0]["ids"]) for t in led(tmp_path)["threads"]] == [("t1", "가람시 버스 파업", ["a"]), ("t2", "라온군 산불", ["b"])]
    run(tmp_path, "2026-12-01", ai([g([1], name="새 이름 파업"), g([2], name="라온군 산불")]))
    assert [(t["id"], t["name"]) for t in led(tmp_path)["threads"]] == [("t1", "새 이름 파업"), ("t2", "라온군 산불")]


@pytest.mark.parametrize("bad", [{"topic": ["society"]}, {"thread": ["t1"]}, {"name": 3}, {"line": {}}, {"ids": "1"}, {"ids": [[1]]}, {"ids": ["²"]}, {"ids": ["١"]}])
def test_wrong_types_never_crash(tmp_path, bad):
    write(tmp_path, "2026-12-01", iss("a"))
    assert run(tmp_path, "2026-12-01", ai([{**g([1]), **bad}]))[0] == 0
    assert led(tmp_path)["days"]["2026-12-01"] in ("ai", "word")


def test_cap_holds_when_split():
    got = F.parse({"threads": [g(list(range(1, 11)), "t1"), g(list(range(11, 21)), "t1"), g([11], name="다른 일 하나")]}, 40, {"t1"})
    assert [len(x["ids"]) for x in got] == [10, 1]


def test_backfill_older_than_latest_day(tmp_path):
    """늦은 날이 이미 있는 장부에 옛 기록을 채워도 사안이 이어진다 (구현 리뷰 M1)."""
    for d in ("2026-11-23", "2026-11-24", "2026-12-22"):
        write(tmp_path, d, iss("i" + d))
    run(tmp_path, "2026-12-22", ai([]))
    assert run(tmp_path, "2026-11-24", ai([g([1])], [g([1], "t1")]), start="2026-11-23")[0] == 0
    assert [len(t["events"]) for t in led(tmp_path)["threads"]] == [2]


def test_garbled_fill_day_does_not_stop_today(tmp_path):
    """메우는 날의 응답이 깨져도 오늘은 AI 로, 막힘이면 더 부르지 않음 (구현 리뷰 M2)."""
    for d in (1, 2, 3):
        write(tmp_path, f"2026-12-0{d}", iss("a"))
    run(tmp_path, "2026-12-01", ai([]))
    good, n = ai([g([1])]), []
    run(tmp_path, "2026-12-03", lambda p: n.append(1) or ('{"result": "글만"}' if len(n) == 1 else good(p)))
    assert led(tmp_path)["days"] == {"2026-12-01": "ai", "2026-12-02": "word", "2026-12-03": "ai"}
    write(tmp_path, "2026-12-04", iss("a"))
    log = []
    run(tmp_path, "2026-12-04", ai(None, log=log))
    assert len(log) == 1 and led(tmp_path)["days"]["2026-12-04"] == "word"


def test_same_name_without_id_joins(tmp_path):
    """AI 가 id 를 빠뜨려도 이름이 똑같으면 그 사안에 잇는다 — 뒤에 생긴 사안에도 (구현 리뷰 2차 M2)."""
    for d in (1, 2, 3):
        write(tmp_path, f"2026-12-0{d}", iss(f"a{d}"))
    run(tmp_path, "2026-12-02", ai([g([1])]))
    run(tmp_path, "2026-12-03", ai([g([1])]))
    run(tmp_path, "2026-12-01", ai([g([1])]))
    assert [[e["date"][-2:] for e in t["events"]] for t in led(tmp_path)["threads"]] == [["01", "02", "03"]]


def test_heavy_fill_day_does_not_block_today(tmp_path):
    """메우는 날이 시간 초과여도 오늘 호는 AI 로 해 보고, 남은 메우기는 안 한다 (구현 리뷰 2차 M3)."""
    import subprocess
    for d in (1, 2, 3, 4):
        write(tmp_path, f"2026-12-0{d}", iss("a"))
    run(tmp_path, "2026-12-01", ai([]))
    good, n = ai([g([1])]), []

    def r(p):
        n.append(1)
        if len(n) == 1:
            raise subprocess.TimeoutExpired("claude", 300)
        return good(p)
    run(tmp_path, "2026-12-04", r)
    assert led(tmp_path)["days"] == {"2026-12-01": "ai", "2026-12-02": "word", "2026-12-03": "word", "2026-12-04": "ai"} and len(n) == 2


def test_from_reports_missing_days(tmp_path):
    write(tmp_path, "2026-12-03", iss("a"))
    assert run(tmp_path, "2026-12-01", ai([]), start="2026-12-03")[0] == 1
    assert run(tmp_path, "2026-12-01", ai([]), start="2026-11-30")[0] == 1
    code, notes = run(tmp_path, "2026-12-03", ai([]), start="2026-12-01")
    assert code == 0 and "2026-12-01, 2026-12-02" in notes[0]


def test_cap_and_split_hold_when_joined_by_name(tmp_path):
    """이름으로 잇더라도 상한을 넘지 않고, AI 가 이름을 바꾸며 나눈 두 사안은 합치지 않는다 (구현 리뷰 3차 M1·M2)."""
    write(tmp_path, "2026-12-01", iss("z"))
    write(tmp_path, "2026-12-02", *[iss(f"a{i:02}") for i in range(40)])
    run(tmp_path, "2026-12-01", ai([g([1])]))
    run(tmp_path, "2026-12-02", ai([g(list(range(1, 11)), "t1"), g(list(range(11, 21)))]))
    assert [[len(e["ids"]) for e in t["events"]] for t in led(tmp_path)["threads"]] == [[1, 10]]
    run(tmp_path, "2026-12-02", ai([g([1, 2], "t1"), g([3])]))                       # 상한 안이면 합침
    assert [[len(e["ids"]) for e in t["events"]] for t in led(tmp_path)["threads"]] == [[1, 3]]
    for order in (1, -1):
        run(tmp_path, "2026-12-02", ai([g([1], "t1", name="가람시 파업 재판"), g([2])][::order]))
        assert sorted((t["name"], len(t["events"])) for t in led(tmp_path)["threads"]) == [("가람시 버스 파업", 1), ("가람시 파업 재판", 2)]
        run(tmp_path, "2026-12-02", ai([g([1], "t1")]))


def test_day_rows_choice_and_order():
    xs = [iss("few", n=2, placed=False), iss("many", n=9, placed=False), iss("in1", n=1), iss("in5", n=5), iss("three", n=3, placed=False)]
    assert [x["id"] for x in F.day_rows({"issues": xs})] == ["in5", "in1", "many", "three"]
    assert len(F.day_rows({"issues": [iss(f"i{i}") for i in range(310)]})) == 300


@pytest.mark.parametrize("day,n", [("2026-12-04", 2), ("2026-12-05", 1)])
def test_word_match_only_within_three_days(tmp_path, day, n):
    write(tmp_path, "2026-12-01", iss("a"))
    write(tmp_path, day, iss("b"))
    run(tmp_path, "2026-12-01", ai([g([1])]))
    run(tmp_path, day, llm=False)
    assert len(led(tmp_path)["threads"][0]["events"]) == n
