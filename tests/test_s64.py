"""S64: AI 한도가 막혔으면 풀린 뒤 발행 (2026-12-11)."""
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from llm_gate import decide, reset_time  # noqa: E402
from tests.test_s52 import run_dir  # noqa: E402,F401 (fixture)

KST = ZoneInfo("Asia/Seoul")
NOW = datetime(2026, 12, 11, 6, 33, tzinfo=KST)   # 12/11(금) 아침 발행 시작
WEEKLY = "You've hit your weekly limit · resets 10pm (UTC)"


@pytest.mark.parametrize("text,expect", [
    (WEEKLY, "2026-12-11 07:00"),
    ("You've hit your limit · resets 7am (Asia/Seoul)", "2026-12-11 07:00"),
    ("You've hit your Opus limit · resets 7:30am (Asia/Seoul)", "2026-12-11 07:30"),
    ("You've hit your weekly limit · resets Dec 12, 10pm (UTC)", "2026-12-13 07:00"),
    ("You've hit your session limit · resets 5am (Asia/Seoul)", "2026-12-12 05:00"),   # 지난 시각 → 다음 날
    ("5-hour limit reached ∙ resets 10pm", "2026-12-11 07:00"),                       # 시간대 없으면 UTC (Actions)
    ("Opus weekly limit reached ∙ resets 7am (Asia/Seoul)", "2026-12-11 07:00"),
    ("Claude AI usage limit reached|1796940000", "2026-12-11 07:00"),                    # 옛 꼴: epoch 초
    ("API Error: 500 internal", None),
    ("You've hit your weekly limit", None),   # 시각 없음
])
def test_reset_time(text, expect):
    at = reset_time(text, NOW)
    assert (at.astimezone(KST).strftime("%Y-%m-%d %H:%M") if at else None) == expect


def test_decide():
    assert decide(["ok"], NOW) == "go ok"
    assert decide(["ok", WEEKLY], NOW) == "wait 1800 07:00"            # 07:00 + 3분 - 06:33
    assert decide(["You've hit your weekly limit · resets Dec 12, 10pm (UTC)"], NOW).startswith("go ")   # 2시간보다 멂
    assert decide(["You've hit your weekly limit"], NOW).startswith("go ")                               # 못 읽음
    assert decide(["ok", "API Error: 500"], NOW) == "go ok"            # 다른 오류는 발행 단계에 맡김


def test_cli():
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "llm_gate.py")], capture_output=True, text=True, encoding="utf-8",
                       env={**os.environ, "NOW": NOW.isoformat(), "GATE_REPLY": WEEKLY})
    assert r.returncode == 0 and r.stdout.strip() == "wait 1800 07:00", r.stderr


def test_hold_posts_note_and_until_without_step_record(run_dir):
    import json as _j
    import base64 as _b
    import scripts.run_status as rs
    from tests.test_s52 import ENV, _body, _opener
    old = [{"date": "2026-11-24", "started": "2026-11-23T21:34:00Z", "finished": "2026-11-23T22:01:00Z"}]
    calls = []
    remote = {"sha": "s", "content": _b.b64encode(_j.dumps({"date": "2026-12-10", "state": "done", "recent": old}).encode()).decode()}
    out = rs.cmd_hold("2026-12-11", 1800, "AI 사용 한도 기다림 · 07:00 KST 풀림", env=ENV, opener=_opener(calls, get=remote))
    assert out.startswith("올림")
    b = _body(calls[-1])[1]
    assert b["state"] == "hold" and b["message"].startswith("AI 사용 한도") and b["until"] and b["recent"] == old
    assert rs.read_step() in (None, {})   # 시작 시각은 기다림 뒤 set 1 이 잡는다


def test_gate_waits_only_for_near_models():
    far = "You've hit your Opus limit · resets Dec 12, 10pm (UTC)"
    assert decide([WEEKLY, far], NOW) == "wait 1800 07:00"
    assert decide([far], NOW).startswith("go ")
