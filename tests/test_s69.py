"""S69: 요약은 육하원칙에 맞춰 — 두 지시문의 요약 줄."""
import re

from pipeline import llm as L

SIX = ("누가", "언제", "어디서", "무엇을", "어떻게", "왜")


def _summary_rule(prompt: str) -> str:
    return re.search(r"^- summary:.*?(?=^- |^출력 형식)", prompt, re.S | re.M).group(0)


def test_summary_rules_ask_for_six_elements():
    for p, n in ((L.ANALYSIS_PROMPT, "3~5문장"), (L.KOREAN_PROMPT, "2~3문장")):
        rule = _summary_rule(p)
        assert all(w in rule for w in SIX) and n in rule
        assert "짐작해 채우지 말고 뺀다" in rule and "이름표" in rule


def test_prompts_still_format():
    for p in (L.ANALYSIS_PROMPT, L.KOREAN_PROMPT):
        assert "<data>x</data>" in p.format(data="<data>x</data>")


def test_date_rules():
    rule = _summary_rule(L.ANALYSIS_PROMPT)
    assert "기사가 나온 날을 일이 난 날로 쓰지 않는다" in rule and "한국 시각" in rule
    # 짧은 요약은 작은 모델이 요일을 날짜로 따지느라 오래 생각하고 틀려서, 상대 날짜는 빼게 한다
    assert '"오늘·어제·화요일" 같은 말은 뺀다' in _summary_rule(L.KOREAN_PROMPT)


def test_kst_day_crosses_midnight():
    assert L._kst_day("2026-12-30T22:00:00+00:00") == "2026-12-31(목) 07:00"
    assert L._kst_day("2026-12-30T22:00:00") == "2026-12-31(목) 07:00"
    assert L._kst_day(None) == L._kst_day("x") == ""


def test_analysis_gets_kst_time():
    art = {"source": "BBC", "url": "https://bbc.com/a", "title": "Court rules", "lead": "The court ruled on Tuesday.",
           "lang": "en", "published": "2026-12-30T22:00:00+00:00"}
    it = {"issue_id": "i1", "title": "Court rules", "url": art["url"], "source": "BBC", "lead": art["lead"], "articles": [art]}
    seen = []

    def guarded(prompt, **kw):
        seen.append(prompt)
        return None, "시험"

    from pathlib import Path

    from pipeline.settings import load_config
    L.analyze([it], {}, load_config(Path(__file__).parent.parent).llm, {}, guarded)
    assert len(seen) == 1 and "2026-12-31(목) 07:00" in seen[0]


def test_short_summary_keeps_names_and_numbers():
    assert "사람 이름과 숫자는 바꾸지 않는다" in _summary_rule(L.KOREAN_PROMPT)
