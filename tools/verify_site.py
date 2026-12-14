"""공개 직전 검사: Pages 폴더에 평문 지면이나 비밀값이 남지 않았는지.

1. 모든 HTML(정적 파일 제외)이 StaticCrypt 로 암호화돼 있다
2. 그날 지면의 기사 제목·리드가 어느 파일에도 평문으로 없다
3. 비밀값처럼 보이는 문자열(토큰·키)이 없다
4. 실제 비밀값(환경변수 READER_KEY·CLAUDE_CODE_OAUTH_TOKEN)이 어느 파일에도 그대로 없다 (S66)
5. 셋째 인자부터는 함께 공개 커밋되는 파일·폴더 — 3·4 (비밀값)만 검사한다 (S66 리뷰 N4)
실패하면 종료 코드 1 — daily.sh 가 멈추고 커밋·공개하지 않는다.
사용: python tools/verify_site.py docs data/raw/<호>.edition.json [data/history data/reviews ...]
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

MARKER = "staticrypt"
SECRET_LIKE = re.compile(r"(sk-ant-[A-Za-z0-9_-]{10,}|gh[pousr]_[A-Za-z0-9]{20,}|CLAUDE_CODE_OAUTH_TOKEN\s*=\s*\S+)")
SECRET_ENV = ("READER_KEY", "CLAUDE_CODE_OAUTH_TOKEN")   # 값이 평문으로 나가면 안 되는 것 (S66). 지면 비밀번호는 흔한 낱말일 수 있어 뺌(오탐으로 발행이 멈추지 않게)


def main(site: Path, edition_path: Path | None, extra: list[Path] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    problems = []
    htmls = [p for p in site.rglob("*.html") if "static" not in p.relative_to(site).parts]
    for p in htmls:
        text = p.read_text(encoding="utf-8", errors="replace")
        if MARKER not in text.lower():
            problems.append(f"암호화 안 됨: {p}")
    samples: list[str] = []
    if edition_path and edition_path.exists():
        ed = json.loads(edition_path.read_text(encoding="utf-8"))
        for ps in ed["sections"].values():
            for it in ps:
                samples.append(it["title"])
                if len(it.get("lead", "")) >= 30:
                    samples.append(it["lead"][:30])
        for row in (ed.get("opinion") or {}).get("editorials", []):
            samples.append(row["title"])
    samples = [s for s in samples if len(s) >= 8]
    secrets = [(k, v.strip()) for k in SECRET_ENV for v in [os.environ.get(k) or ""] if len(v.strip()) >= 6]
    for p in site.rglob("*"):
        if not p.is_file() or p.suffix in (".png", ".jpg", ".ico"):
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        leaked = [s for s in samples if s in text]
        if leaked and p == site / "status.json":
            # S52: 발행 상태는 원격(API)에서만 쓰고 이 발행이 만들지 않는다 — 지난 실패의 상태가 막아 발행이 멈추지 않게 경고만
            print(f"::warning::발행 상태 파일에 기사 글로 보이는 문자열: {p}")
        elif leaked:
            problems.append(f"기사 글이 평문으로 있음: {p} — 예: {leaked[0][:30]}")
        if SECRET_LIKE.search(text):
            problems.append(f"비밀값처럼 보이는 문자열: {p}")
        for k, v in secrets:
            if v in text:
                problems.append(f"{k} 값이 평문으로 있음: {p}")
    for root in extra or []:
        for p in ([root] if root.is_file() else sorted(root.rglob("*")) if root.is_dir() else []):
            if not p.is_file():
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
            if SECRET_LIKE.search(text):
                problems.append(f"비밀값처럼 보이는 문자열: {p}")
            for k, v in secrets:
                if v in text:
                    problems.append(f"{k} 값이 평문으로 있음: {p}")
    if problems:
        print("공개 전 검사 실패:")
        for x in problems:
            print("  -", x)
        return 1
    print(f"공개 전 검사 통과: HTML {len(htmls)}개 모두 암호화, 기사 글 평문 0 (확인 문장 {len(samples)}개)")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2]) if len(sys.argv) > 2 else None, [Path(a) for a in sys.argv[3:]]))
