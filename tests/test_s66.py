"""S66 보안 점검 (2026-12-14): 링크 주소 형식, AI CLI 환경변수, 지면 데이터 이스케이프, 실제 비밀값 검사."""
from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("link,ok", [
    ("https://www.yna.co.kr/view/AKR1", True),
    ("http://a.test/x", True),
    ("javascript:alert(document.cookie)", False),
    (" JavaScript:alert(1)", False),
    ("data:text/html,<script>alert(1)</script>", False),
    ("//evil.test/x", False),
])
def test_only_http_links(link, ok):
    from pipeline.collect import entry_to_article
    from pipeline.settings import Feed, Source
    feed = Feed(section="top", url="https://a.test/rss")
    src = Source(name="연합뉴스", country="KR", lean="통신·공영", type="통신", weight=1.0, paywall=False, enabled=True, feeds=[feed])
    e = {"link": link, "title": "국회 본회의 개의", "summary": "리드", "published": "Thu, 10 Dec 2026 08:00:00 GMT"}
    assert (entry_to_article(e, src, feed, datetime(2026, 12, 10, 9, tzinfo=timezone.utc)) is not None) == ok


def test_cli_env_drops_secrets(monkeypatch):
    from pipeline.llm import cli_env
    for k in ("NEWS_PASSWORD", "READER_KEY", "GITHUB_TOKEN", "STATUS_TOKEN", "DUMP_KEY", "INPUT_X"):
        monkeypatch.setenv(k, "zzz")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "sk-ant-oat01-keep")
    env = cli_env()
    assert env.get("CLAUDE_CODE_OAUTH_TOKEN") == "sk-ant-oat01-keep" and ("PATH" in env or "Path" in env)
    assert not {"NEWS_PASSWORD", "READER_KEY", "GITHUB_TOKEN", "STATUS_TOKEN", "DUMP_KEY", "INPUT_X"} & set(env)


def test_embedded_json_has_no_raw_lt():
    import json
    s = json.dumps({"t": "</script><!--<script>alert(1)"}, ensure_ascii=False).replace("<", "\\u003c")
    assert "<" not in s and json.loads(s)["t"] == "</script><!--<script>alert(1)"
    src = (ROOT / "pipeline" / "render.py").read_text(encoding="utf-8")
    assert src.count('.replace("<", "\\\\u003c")') == 2 and '.replace("</", ' not in src


def test_verify_catches_real_secret_values(tmp_path):
    site = tmp_path / "docs"
    site.mkdir()
    (site / "sw.js").write_text("const k = 'rk-9f8e7d6c5b4a';", encoding="utf-8")
    run = lambda env: subprocess.run([sys.executable, str(ROOT / "tools" / "verify_site.py"), str(site), str(tmp_path / "none.json")],
                                     capture_output=True, text=True, encoding="utf-8", env=env)
    r = run({**os.environ, "READER_KEY": "rk-9f8e7d6c5b4a"})
    assert r.returncode == 1 and "READER_KEY 값이 평문" in r.stdout
    r = run({**os.environ, "READER_KEY": "other-key-123", "NEWS_PASSWORD": "const"})   # 비밀번호는 낱말일 수 있어 검사하지 않음
    assert r.returncode == 0, r.stdout
