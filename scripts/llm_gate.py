"""발행 전에 Claude 사용 한도를 확인한다 (S64, 2026-12-11 "한도 문제없을 때는 그대로 발행, 문제 있을 때는 한도 풀리고 발행").

11/27·12/11(금)호가 주간 한도("You've hit your weekly limit · resets 10pm (UTC)" = 07:00 KST)에 막혀 AI 없이 나갔다.
설정의 모델마다(haiku·sonnet·opus — 한도가 모델마다 따로일 수 있다) 아주 짧은 호출을 하고,
한도 문구면 풀리는 시각을 읽는다. 그 시각이 MAX_WAIT 안이면 "wait <초> <HH:MM>"(KST), 아니면 "go <이유>".
다른 오류·성공은 go — 인증 실패 등은 지금처럼 발행 단계의 처리에 맡긴다. 풀리는 시각을 못 읽으면 go (발행을 놓치지 않게).

사용: python scripts/llm_gate.py   (NOW=ISO 시각, GATE_REPLY=CLI 응답 문자열 로 시험)
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

KST = ZoneInfo("Asia/Seoul")
MAX_WAIT = timedelta(minutes=120)
SLACK = timedelta(minutes=3)   # 풀린 직후는 피한다
# 한도 문구는 CLI 판마다 다르다 (리뷰 M3): "You've hit your weekly limit · resets …", "5-hour limit reached ∙ resets 3am",
# "Opus weekly limit reached ∙ resets …", 옛 꼴 "Claude AI usage limit reached|<epoch 초>"
_LIMIT = re.compile(r"hit\s+your\s+.{0,40}?limit|limit\s+reached|usage\s+limit", re.I | re.S)
_EPOCH = re.compile(r"\|\s*(\d{10})\b")
_RESET = re.compile(r"resets\s+(?:(?:at|on)\s+)?(?:(?P<mon>[A-Za-z]{3})[a-z]*\.?\s+(?P<day>\d{1,2}),?\s+(?:at\s+)?)?"
                    r"(?P<h>\d{1,2})(?::(?P<m>\d{2}))?\s*(?P<ap>am|pm)\s*(?:\((?P<tz>[^)]+)\))?", re.I)
_MON = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}


def reset_time(text: str, now: datetime) -> datetime | None:
    """한도 문구에서 풀리는 시각. 한도 문구가 아니거나 시각을 못 읽으면 None."""
    if not _LIMIT.search(text or ""):
        return None
    e = _EPOCH.search(text)
    if e:
        return datetime.fromtimestamp(int(e[1]), tz=ZoneInfo("UTC"))
    m = _RESET.search(text)
    if not m:
        return None
    try:
        tz = ZoneInfo(m["tz"].strip()) if m["tz"] else ZoneInfo("UTC")
    except Exception:
        return None
    h = int(m["h"]) % 12 + (12 if m["ap"].lower() == "pm" else 0)
    mi = int(m["m"] or 0)
    local = now.astimezone(tz)
    if m["mon"]:
        mon = _MON.get(m["mon"][:3].lower())
        if not mon:
            return None
        at = local.replace(month=mon, day=int(m["day"]), hour=h, minute=mi, second=0, microsecond=0)
        if at < local - timedelta(days=180):
            at = at.replace(year=at.year + 1)
        return at
    at = local.replace(hour=h, minute=mi, second=0, microsecond=0)
    if at <= local - timedelta(minutes=1):
        at += timedelta(days=1)
    return at


def decide(replies: list[str], now: datetime) -> str:
    """모델별 응답 → "wait <초> <HH:MM>" 또는 "go <이유>". 가장 늦게 풀리는 모델에 맞춘다."""
    limited = [r for r in replies if _LIMIT.search(r or "")]
    if not limited:
        return "go ok"
    resets = [reset_time(r, now) for r in limited]
    if any(t is None for t in resets):
        return "go 한도에 걸렸지만 풀리는 시각을 못 읽음"
    near = [t for t in resets if t - now <= MAX_WAIT]
    far = [t for t in resets if t - now > MAX_WAIT]
    if not near:   # 모두 멀다 — 기다리지 않고 AI 없이 (그 모델 작업만 빠질 수 있음)
        return f"go 한도가 {max(far).astimezone(KST):%m-%d %H:%M} KST 에 풀림 — {int(MAX_WAIT.total_seconds() // 60)}분보다 멀다"
    at = max(near)   # 가까운 것만 기다린다. 먼 모델(예: 경제 해설 opus)은 그 작업만 빠진다
    wait = max(int((at + SLACK - now).total_seconds()), 0)
    return f"wait {wait} {at.astimezone(KST):%H:%M}"


def probe(model: str) -> str:
    from pipeline.llm import cli_env
    exe = shutil.which("claude")
    if not exe:
        return ""
    try:
        proc = subprocess.run([exe, "-p", "--model", model, "--output-format", "json", "--tools", "",
                               "--no-session-persistence"], input="ok 라고만 답하라", capture_output=True,
                              text=True, encoding="utf-8", timeout=90, env=cli_env())   # S66: 비밀값 빼고
    except Exception as e:   # 시간 초과 등 — 한도 문제로 보지 않는다
        return str(e)
    out = proc.stdout or proc.stderr or ""
    try:
        env = json.loads(out)
        return str(env.get("result", "")) if isinstance(env, dict) else out
    except ValueError:
        return out


def main() -> int:
    now = datetime.fromisoformat(os.environ["NOW"]) if os.environ.get("NOW") else datetime.now(KST)
    if "GATE_REPLY" in os.environ:
        replies = [os.environ["GATE_REPLY"]]
    else:
        from pipeline.settings import load_config
        llm = load_config().llm
        models = list(dict.fromkeys(m for m in (llm.model, llm.analysis_model, llm.econ_model) if m))
        replies = [probe(m) for m in models]
    print(decide(replies, now))
    return 0


if __name__ == "__main__":
    sys.exit(main())
