"""원문 재배열 보기 연결 (S17, D14): 지면의 기사 제목을 누르면 중계 서버(worker/)가 원문을 재배열해 보여 준다.

- 중계 서버 주소·접근 키는 발행 환경변수(READER_URL·READER_KEY, GitHub Secrets)에서만 온다. 키는 암호화된 지면 안에만 들어간다.
  둘 중 하나라도 없으면 지금처럼 원문 링크만 쓴다.
- Google 뉴스 경유 주소(news.google.com/rss/articles/…)는 중계 서버가 받을 수 없으므로(허용목록 밖) 발행 때 원래 주소로 풀어 둔다.
  주소만 저장한다 (본문 아님).
- sources.yaml 에서 reader: false 인 매체(봇 차단·유료 벽·자바스크립트 페이지 — 실측)는 본문을 요청하지 않고 원래 제목·매체 요약(피드)까지만 보인다.
  그중 partial: true 인 매체는 쪽이 열리므로 공개된 앞부분만 받아 "원문 일부"로 보인다 (S67).
"""
from __future__ import annotations

import asyncio
import os

from .bodies import _decode_google, is_google
from .settings import Sources
from .textutil import cap_lead, clean_lead, trim_lead


def config() -> dict | None:
    url, key = os.environ.get("READER_URL", "").strip().rstrip("/"), os.environ.get("READER_KEY", "").strip()
    local = url.startswith(("http://127.0.0.1", "http://localhost"))   # 로컬 시험 (wrangler dev)
    if not url or not key or not (url.startswith("https://") or local):
        return None
    return {"url": url, "key": key}


PARTIAL_MAX = 40   # 앞부분만 여는 매체의 이슈 기사 주소를 더 푸는 상한 (S67)


def page_urls(edition: dict, sources: Sources | None = None) -> list[str]:
    """지면에 링크로 나가는 기사 주소: 각 이슈 대표 기사 + 입장 차이에 보이는 기사(그룹당 2건)."""
    items = [it for ps in edition["sections"].values() for it in ps] + edition.get("compare", [])
    urls = [it["url"] for it in items]
    urls += [a["url"] for it in items for g in it.get("stance", {}).get("lean", []) for a in g["articles"][:2]]
    op = edition.get("opinion") or {}
    urls += [e["url"] for c in op.get("compare", []) for g in c["groups"] for e in g["editorials"]]
    urls += [e["url"] for e in op.get("editorials", []) + op.get("columns", [])]
    # 분석·해설 면(S22c)·지정 칼럼(S22d)도 — 빠져 있어 Google 뉴스로 받는 조선비즈 지정 칼럼이 원문 창에서 못 열렸다 (S18)
    urls += [a["url"] for a in (edition.get("analysis") or []) + (edition.get("picks") or []) + (edition.get("interviews") or [])]
    urls += [e["url"] for e in (edition.get("china") or {}).get("evidence", [])]   # 중국은 지금 근거 기사 (S37 — 인민일보는 Google 뉴스 경유)
    # 종합면 후보 (S47): 1면 메인이 될 만한 기사(1면, 또는 매체 머리기사·신문 지면에 오른 기사)의 후보만 — 전부 풀면 수백 건
    urls += [a["url"] for it in items if it in edition["sections"].get("front", []) or it.get("headline_by") or it.get("pages_by")
             for a in (it.get("angles") or [])[:8]]   # S49: 각도별로 고르면 7·8번째 후보도 실린다
    if sources:   # 관점 줄 등에 나올 수 있는 partial 매체 기사 (차이신은 모두 Google 뉴스 경유, S67)
        part = {s.name for s in sources.sources if s.partial}
        more = dict.fromkeys(a["url"] for it in items for a in it.get("articles", []) if a.get("source") in part and is_google(a["url"]))
        urls += [u for u in more if u not in set(urls)][:PARTIAL_MAX]   # 풀어야 할 것만 센다
    return list(dict.fromkeys(urls))


def resolve_google(edition: dict, timeout: float = 20.0, sources: Sources | None = None) -> dict:
    """지면의 Google 뉴스 주소를 원래 주소로 풀어 edition["read_urls"] 에 둔다. 실패한 주소는 원문 링크로만 남는다."""
    g = [u for u in page_urls(edition, sources) if is_google(u)]
    dec = asyncio.run(_decode_google(g, timeout)) if g else {}
    edition["read_urls"] = {u: r for u, r in dec.items() if r}
    return {"google": len(g), "resolved": len(edition["read_urls"])}


def read_url_fn(edition: dict, sources: Sources):
    """템플릿용: (주소, 매체) → 읽기 화면으로 열 주소. 열 수 없으면 빈 문자열 (그러면 그냥 원문 링크)."""
    skip = {s.name for s in sources.sources if not s.reader}
    mapped = edition.get("read_urls", {})

    def read_url(url: str, source: str | None = None) -> str:
        if not url or source in skip:
            return ""
        if is_google(url):
            return mapped.get(url, "")
        return url

    return read_url


def part_url_fn(edition: dict, sources: Sources):
    """템플릿용: (주소, 매체) → 공개된 앞부분만 받을 주소 (partial 매체만, 못 푼 Google 주소는 빈 값) (S67)."""
    part = {s.name for s in sources.sources if s.partial}
    mapped = edition.get("read_urls", {})

    def part_url(url: str, source: str | None = None) -> str:
        if not url or source not in part:
            return ""
        return mapped.get(url, "") if is_google(url) else url

    return part_url


def own_texts(edition: dict) -> dict[str, dict]:
    """기사 주소 → 그 기사 **자신의** 원래 제목·피드 요약 (S67).
    known: 요약 칸이 있는 행을 봤음 — 이때만 "보낸 요약이 없습니다"라고 말할 수 있다 (중국 근거 기사처럼 칸이 없는 행은 모름).
    이슈의 lead 는 다른 매체 요약을 빌린 것일 수 있어(edit.best_lead) 쓰지 않고, 기사 행에서만 모은다."""
    out: dict[str, dict] = {}

    def add(rows) -> None:
        for a in rows or []:
            if not a.get("url"):
                continue
            o = out.setdefault(a["url"], {"title": "", "lead": "", "known": False})
            o["title"] = o["title"] or (a.get("title") or "").strip()
            o["known"] = o["known"] or "lead" in a
            o["lead"] = o["lead"] or trim_lead(cap_lead(clean_lead(a.get("lead") or "")))

    def item(it: dict) -> None:
        add(it.get("articles"))
        for g in (it.get("stance") or {}).get("lean", []):
            add(g["articles"])
        for k in ("related", "angles"):
            for x in it.get(k) or []:
                item(x)

    for it in [i for ps in edition["sections"].values() for i in ps] + (edition.get("compare") or []):
        item(it)
    op = edition.get("opinion") or {}
    for c in op.get("compare", []):
        for g in c["groups"]:
            add(g["editorials"])
    for rows in (op.get("editorials"), op.get("columns"), edition.get("analysis"), edition.get("interviews"), edition.get("picks"),
                 (edition.get("china") or {}).get("evidence")):
        add(rows)
    return out


ALT_MAX = 3   # 막힌 기사에 안내할 같은 사건 전문 기사 수 (S54 ④)


def _news_items(edition: dict) -> list[dict]:
    skip = {"opinion", "analysis", "china", "guide"}
    return [it for sid, ps in edition["sections"].items() if sid not in skip for it in ps]


def alt_candidates(edition: dict, sources: Sources) -> dict[str, list[dict]]:
    """대표 기사를 중계 서버로 못 읽는 이슈(막힌 매체·Google 주소 못 풂) → 같은 이슈의 전문 가능 기사 최대 ALT_MAX 건.
    reader 가능 매체만(= Worker 허용목록 안), 매체당 한 건, 대표 기사와 다른 매체. Google 주소는 아직 안 풀렸을 수 있다."""
    skip = {s.name for s in sources.sources if not s.reader}
    known = {s.name for s in sources.sources}
    read_url = read_url_fn(edition, sources)
    out: dict[str, list[dict]] = {}
    for it in _news_items(edition):
        if read_url(it["url"], it["source"]):
            continue
        seen = {it["source"]}
        cands = []
        for a in it.get("articles", []):
            if a["source"] in seen or a["source"] in skip or a["source"] not in known or a["url"] == it["url"]:
                continue
            seen.add(a["source"])
            cands.append({"url": a["url"], "source": a["source"], "title": a.get("title", ""), "lang": a.get("lang", "ko"),
                          "paywall": bool(a.get("paywall"))})
            if len(cands) >= ALT_MAX:
                break
        if cands:
            out[it["issue_id"]] = cands
    return out


def resolve_alt(edition: dict, sources: Sources, timeout: float = 20.0) -> dict:
    """막힌 이슈의 대체 후보 Google 뉴스 주소를 한 번 더 풀고(주소만), edition["read_alt"] 에 이슈 → 후보 주소 목록을 둔다."""
    cands = alt_candidates(edition, sources)
    mapped = edition.setdefault("read_urls", {})
    g = [c["url"] for cs in cands.values() for c in cs if is_google(c["url"]) and c["url"] not in mapped]
    dec = asyncio.run(_decode_google(g, timeout)) if g else {}
    mapped.update({u: r for u, r in dec.items() if r})
    edition["read_alt"] = {iid: [c["url"] for c in cs] for iid, cs in cands.items()}
    return {"issues": len(cands), "google": len(g), "resolved": sum(1 for r in dec.values() if r)}
