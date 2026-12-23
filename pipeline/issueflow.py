"""이슈 흐름 (S68): 여러 날 이어지는 사안을 날짜별로 쌓는 장부 data/issueflow.json 과 화면에 낼 사안 고르기.

- 묶기: 날마다 data/history/<호>.json 의 이슈를 AI 한 번으로 "그 뒤 어떻게 됐나"를 물을 수 있는 사안에 잇는다.
  AI 가 안 되면 연속성 기준(특징 낱말)으로 이미 있는 사안에만 잇고, 다음 발행이 그날을 다시 처리한다.
- 고르기: 최근 14일 안에 3일 이상 나온 사안을 날수·매체 수·1면·분야 중요도로 줄 세운다 (AI 없음).
- 장부는 공개 커밋된다 — 제목·AI 가 쓴 한 줄·기사 링크만, 본문·리드 없음 (data/history 와 같은 성격).
"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta
from pathlib import Path

from .fsutil import read_json, write_atomic
from .score import assign_continuity
from .settings import TOPICS, IssueFlow, Llm

FILE = "issueflow.json"
MAX_ROWS = 300            # 하루에 AI 에 주는 이슈 (실린 것 먼저, 매체 수 순)
CHUNK = 300               # 한 번 호출에 주는 이슈
MIN_SOURCES = 3           # 안 실린 이슈는 매체 수가 이 이상일 때만
KNOWN_MAX = 150           # AI 에 주는 장부의 사안
LONG_DAYS, SHORT_DAYS = 60, 14   # 3일 이상 나온 사안 / 나머지를 AI 에 주는 기간 (정리 기간도 같음)
FILL_BACK, FILL_MAX = 7, 3       # 빠진 날 메우기: 며칠 앞까지, 한 번에 며칠 (이 호 넣어)
DAY_CALLS = 6             # 발행 때 호마다 묶기 호출 상한 (지면용 상한과 따로)
NAME_MAX, LINE_MAX = 30, 60
_KO = re.compile(r"[가-힣]")

PROMPT = """여러 날 이어지는 뉴스 사안의 장부를 만든다. "오늘" 이슈를 읽고 사안별로 묶어라. "장부"는 이미 있는 사안이다 (시작 = 처음 소식, 최근 = 지난 며칠 소식).
- 사안 = "그래서 그 뒤 어떻게 됐나"를 물을 수 있는 하나의 일 (예: 어느 회사의 파업, 어느 법안의 처리, 어느 두 나라의 협상, 어느 사건의 수사).
  분야·주제 전체(반도체, 부동산, 환율, 북한, 인공지능 경쟁)는 사안이 아니다. 같은 인물·회사·나라가 나온다고 같은 사안이 아니다
- 장부의 사안에 넣는 기준: 그 사안의 "시작"과 "이름"을 아는 독자가 "그 일의 다음 소식"이라고 할 것만. "최근" 소식하고만 닮고 이름의 일과 다르면 넣지 말고, 이어질 일이면 새 사안으로 만든다
  예: 핵시설 공개 ↔ 외국 방문 ↔ 당 회의는 같은 지도자라도 따로. 장관 후보자 지명 ↔ 다른 기관장·차관 인사는 따로. 후보자 한 사람의 논란이 며칠 이어지면 그 사람 사안으로 따로. 정상의 순방·동포 행사는 특정 협상 사안에, 장관의 일상 업무·현장 방문은 그 장관의 논란 사안에 넣지 않는다
- 반대로 같은 일의 다른 면은 나누지 않는다: 한 전쟁의 교전과 휴전 협상, 한 회사 스캔들의 폭로·사임과 복직·의회 청문회·관련자 증언과 기소·주가 반응, 한 정상회담의 준비·회담·평가는 저마다 한 사안. 새로 만들기 전에 장부에 같은 일이 있는지 이름을 모두 확인하고, 있으면 그 id 를 쓴다. 두 사안이 겹치면 더 오래된 쪽에 넣는다
- 장부에 없지만 앞으로 며칠 더 소식이 이어질 일이면 thread 를 null 로 하고 name 을 붙인다
- 이어지지 않을 단발 기사, 매일 나오는 고정 기사(지표·시황 마감·날씨·운세·일정·부고·방송 편성), 칼럼은 적지 않는다
- 한 이슈는 한 사안에만 넣는다. 확실하지 않은 이슈는 넣지 않는다
- name: 사안 이름, 한국어 20자 안팎. 그 일 전체를 부르는 이름으로 — 오늘 나온 한 장면(복직·증언·체포)으로 좁게 짓지 않는다 (예: "아무개 회장 사임" 말고 "다온전자 회장 비리 의혹"). 여러 곳의 비슷한 사건을 모은 이름("해킹 대란")도 안 된다. 장부의 사안이면 장부 이름을 그대로 두고, 같은 일의 단계가 바뀌어 이름이 틀리게 됐을 때는 고친다 (예: "탄핵 추진" → "탄핵심판", 임명된 뒤의 "후보자 청문회" → "장관 자격 논란")
- topic: 분야 하나 ({topics})
- line: 오늘 이 사안에서 새로 일어난 일 한 줄, 한국어 40자 안팎. 기사 제목을 그대로 옮기지 말고, 오늘 데이터의 제목·정리에 적힌 사실만 (숫자·날짜·주체를 보태거나 바꾸지 않는다). "(종합)"·"[속보]" 같은 꼬리표는 뺀다. 한자·가나를 섞지 않는다
출력 형식: {{"threads": [{{"thread": "t12" 또는 null, "name": "", "topic": "", "ids": [오늘 이슈 번호], "line": ""}}]}}
{data}"""


class LedgerError(Exception):
    """장부가 깨졌거나 모양이 다르다 — 덮어쓰면 id 가 처음부터 다시 시작하므로 멈춘다."""


# ---------- 장부 ----------

def empty() -> dict:
    return {"v": 1, "seq": 0, "days": {}, "threads": []}


def _valid(x) -> bool:
    return (isinstance(x, dict) and x.get("v") == 1 and isinstance(x.get("seq"), int) and isinstance(x.get("days"), dict)
            and isinstance(x.get("threads"), list)
            and all(isinstance(t, dict) and isinstance(t.get("id"), str) and isinstance(t.get("name"), str)
                    and isinstance(t.get("events"), list)
                    and all(isinstance(e, dict) and isinstance(e.get("date"), str) and isinstance(e.get("line"), str)
                            and isinstance(e.get("n_sources"), int) and isinstance(e.get("articles"), list) for e in t["events"])
                    for t in x["threads"]))


def load(path: Path) -> dict:
    if not path.exists():
        return empty()
    try:
        x = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeDecodeError) as e:
        raise LedgerError(f"{path.name} 이 깨짐: {str(e)[:80]}") from None
    if not _valid(x):
        raise LedgerError(f"{path.name} 의 모양이 다름")
    return x


def save(path: Path, led: dict) -> None:
    write_atomic(path, json.dumps(led, ensure_ascii=False, indent=1) + "\n")


def updated(led: dict) -> str | None:
    return max(led["days"], default=None)


def _gap(a: str, b: str) -> int:
    return abs((date.fromisoformat(a) - date.fromisoformat(b)).days)


# ---------- 하루 재료 ----------

def day_rows(hist: dict) -> list[dict]:
    """그날 묶을 이슈: 실린 이슈 모두 + 매체 3곳 이상. 실린 것 먼저, 매체 수 순."""
    xs = [x for x in hist.get("issues", []) if x.get("placed") or x.get("n_sources", 1) >= MIN_SOURCES]
    xs.sort(key=lambda x: (not x.get("placed"), -x.get("n_sources", 1), x["id"]))
    return xs[:MAX_ROWS]


def front_ids(edition: dict | None, cfg, interests, sources) -> set[str] | None:
    """그 호 1면에 실린 이슈 id. 1면 메인은 그릴 때 다른 면에서도 골라 오므로(render.front_single) 화면과 같은 함수로 얻는다. 모르면 None."""
    from .render import build_context

    if not isinstance(edition, dict) or not isinstance(edition.get("sections"), dict):
        return None
    try:
        front = next(s for s in build_context(edition, cfg, interests, sources)["sections"] if s["id"] == "front")
    except Exception as e:  # noqa: BLE001 — 1면 여부 때문에 묶기가 멈추지 않게
        print(f"경고: 1면 이슈를 알 수 없음 ({type(e).__name__})")
        return None
    return {i for it in [front.get("lead"), *front["items"]] if it for i in [it["issue_id"], *(it.get("merged") or [])]}


def _note(x: dict) -> str:
    tl = x.get("timeline") or []
    return (tl[-1].get("summary") or "") if tl else ""


def make_event(day: str, xs: list[dict], line: str, front: set[str] | None) -> dict:
    """한 사안의 그날 칸. 대표 = 가장 널리 다룬 이슈."""
    xs = sorted(xs, key=lambda x: (-x.get("n_sources", 1), not x.get("placed"), x["id"]))
    rep = xs[0]
    note = _note(rep)
    if not (isinstance(line, str) and _KO.search(line) and len(line.strip()) <= LINE_MAX):
        ko = next((a["title"] for x in xs for a in x.get("articles", []) if a.get("lang") == "ko"), None)
        line = note or ko or rep["title"]
    line = line.strip()
    arts, seen = [], set()
    for x in xs:
        for a in x.get("articles", []):
            if a["source"] not in seen and len(arts) < 3:
                seen.add(a["source"])
                arts.append({k: a.get(k) for k in ("source", "title", "url", "lang")})
    return {"date": day, "line": line, "note": "" if note == line else note, "n_sources": rep.get("n_sources", 1),
            "front": None if front is None else any(x["id"] in front for x in xs),
            "ids": [x["id"] for x in xs], "sig": list(rep.get("signature", []))[:12], "articles": arts}


# ---------- 묶기 ----------

def known_threads(led: dict, day: str) -> list[dict]:
    """AI 에 줄 장부의 사안: 3일 이상 나온 것은 앞뒤 60일, 나머지는 14일. 긴 것 먼저, 그다음 이 호에 가까운 순."""
    rows = []
    for t in led["threads"]:
        dates = [e["date"] for e in t["events"]] or [t["born"]]
        near, long = min(_gap(d, day) for d in dates), len(dates) >= 3
        if near <= (LONG_DAYS if long else SHORT_DAYS):
            rows.append((not long, near, t["id"], t))
    rows.sort(key=lambda r: r[:3])
    return [r[3] for r in rows[:KNOWN_MAX]]


def _cap(n: int) -> int:
    """한 사안에 넣을 수 있는 그날 이슈 수 — 넘으면 분야 전체를 묶은 것으로 본다."""
    return max(8, int(n * 0.25))


def parse(res, n: int, known: set[str]) -> list[dict] | None:
    """AI 응답 다듬기. 모양이 아니면 None. 번호는 1부터 n."""
    if not isinstance(res, dict) or not isinstance(res.get("threads"), list):
        return None
    used: set[int] = set()
    out: list[dict] = []
    cap = _cap(n)
    for g in res["threads"]:
        if not isinstance(g, dict) or not isinstance(g.get("ids"), list):
            continue
        tid = g.get("thread") or None
        if tid is not None and not (isinstance(tid, str) and tid in known):
            continue
        ids = []
        for i in g["ids"]:
            if isinstance(i, str) and i.isascii() and i.isdigit():
                i = int(i)
            if isinstance(i, int) and not isinstance(i, bool) and 1 <= i <= n and i not in used and i not in ids:
                ids.append(i)
        if not ids or len(ids) > cap:
            continue
        name = g["name"].strip() if isinstance(g.get("name"), str) else ""
        name = name if _KO.search(name) and len(name) <= NAME_MAX else ""
        if tid is None and not name:
            continue
        line = g["line"] if isinstance(g.get("line"), str) else ""
        same = next((x for x in out if (tid and x["thread"] == tid) or (tid is None and x["thread"] is None and x["name"] == name)), None)
        if same and len(same["ids"]) + len(ids) > cap:   # 나눠 답해도 한 사안의 상한은 같다
            continue
        used.update(ids)
        if same:
            same["ids"] += ids
        else:
            out.append({"thread": tid, "name": name, "topic": g["topic"] if isinstance(g.get("topic"), str) and g["topic"] in TOPICS else None, "ids": ids, "line": line})
    if res["threads"] and not out:   # 뭔가 답했는데 쓸 것이 하나도 없음 = 응답 이상
        return None
    return out


def _strip_day(led: dict, day: str) -> dict[str, set[str]]:
    """그 날짜 칸을 지운다. 돌려주는 값: 그날 생긴 사안 id → 그 칸의 이슈 id (같은 호를 다시 만들 때 id 를 잇는 데 쓴다)."""
    born = {}
    for t in led["threads"]:
        ids = {i for e in t["events"] if e["date"] == day for i in e.get("ids", [])}
        if t["born"] == day:
            born[t["id"]] = ids
        t["events"] = [e for e in t["events"] if e["date"] != day]
    return born


def _put(led: dict, day: str, groups: list[dict], rows: list[dict], front: set[str] | None, born: dict[str, set[str]]) -> None:
    latest = updated(led)
    past = latest is not None and day < latest   # 지난 호 다시 만들기 — 이름·분야는 지금 것을 지킨다
    by = {t["id"]: t for t in led["threads"]}
    # 새 사안 응답을 그날 생긴 사안에 잇기: 이름이 같은 것 먼저(장부에 이미 있는 같은 이름도 — AI 가 id 를 빠뜨린 것), 그다음 이슈가 겹치는 것. 겹침으로는 사안 하나에 묶음 하나만
    heir: dict[int, str] = {}
    taken = {g["thread"] for g in groups if g["thread"]}
    said = {g["thread"]: g for g in groups if g["thread"]}
    drop: set[int] = set()   # 합치면 상한을 넘는 묶음
    fresh = [(n, g) for n, g in enumerate(groups) if not g["thread"]]
    for n, g in fresh:
        k = next((k for k in born if by[k]["name"] == g["name"]), None) or next(
            (t["id"] for t in reversed(led["threads"]) if t["name"] == g["name"] and any(_gap(e["date"], day) <= LONG_DAYS for e in t["events"])), None)
        if k in said:   # AI 가 같은 응답에서 이미 id 로 쓴 사안
            if said[k]["name"] not in ("", g["name"]):
                k = None    # 그 사안의 이름을 바꾸면서 따로 나눈 것 — 합치지 않는다
            elif len(said[k]["ids"]) + len(g["ids"]) > _cap(len(rows)):
                drop.add(n)
                continue
        if k:
            heir[n] = k
            taken.add(k)
    for n, g in fresh:
        ids = {rows[i - 1]["id"] for i in g["ids"]}
        k = None if n in heir or n in drop else max((k for k, v in born.items() if k not in taken and v & ids), key=lambda k: len(born[k] & ids), default=None)
        if k:
            heir[n] = k
            taken.add(k)
    for n, g in enumerate(groups):
        if n in drop:
            continue
        xs = [rows[i - 1] for i in g["ids"]]
        t = by.get(g["thread"] or heir.get(n))
        ev = make_event(day, xs, g["line"], front)
        topic = g["topic"] or max(xs, key=lambda x: x.get("n_sources", 1)).get("topic")
        if t is None:
            led["seq"] += 1
            t = {"id": f"t{led['seq']}", "name": g["name"], "topic": topic, "born": day, "events": []}
            led["threads"].append(t)
            by[t["id"]] = t
            born[t["id"]] = {x["id"] for x in xs}
        elif not past:
            t["name"] = g["name"] or t["name"]
            t["topic"] = g["topic"] or t["topic"]
        old = next((e for e in t["events"] if e["date"] == day), None)
        if old:   # 같은 날 같은 사안이 두 묶음으로 오면 한 칸으로
            every = {x["id"]: x for x in rows}
            ev = make_event(day, [every[i] for i in dict.fromkeys(old["ids"] + ev["ids"])], old["line"], front)
            t["events"].remove(old)
        t["events"].append(ev)
        t["events"].sort(key=lambda e: e["date"])


def _prune(led: dict, day: str) -> None:
    """오래된 사안 지우기 — 처리 중인 날 기준 (늦은 날이 이미 있는 장부에 옛 기록을 채울 때 막 생긴 사안이 지워지지 않게)."""
    led["threads"] = [t for t in led["threads"] if t["events"]
                      and (t["events"][-1]["date"] >= day
                           or _gap(t["events"][-1]["date"], day) <= (SHORT_DAYS if len(t["events"]) == 1 else LONG_DAYS))]


def _word_groups(led: dict, day: str, rows: list[dict]) -> list[dict]:
    """AI 없이: 최근 3일 안에 칸이 있는 사안에만 연속성 기준으로 1:1."""
    prev = []
    for t in led["threads"]:
        es = [e for e in t["events"] if e["date"] < day]
        if es and _gap(es[-1]["date"], day) <= 3:
            prev.append({"id": t["id"], "signature": es[-1].get("sig", [])})
    got = assign_continuity([x.get("signature", []) for x in rows], prev)
    return [{"thread": p["id"], "name": "", "topic": None, "ids": [i], "line": ""} for i, p in enumerate(got, 1) if p]


def _copy(led: dict) -> dict:
    return json.loads(json.dumps(led, ensure_ascii=False))


def process_day(led: dict, day: str, hist: dict, front: set[str] | None, ask=None) -> tuple[dict, str]:
    """하루를 장부에 넣는다. ask(prompt) → (dict | None, 상태). (새 장부, 상태: ai / word / keep / fail:<이유>)."""
    from .llm import _data_block   # 여기서만 — 발행·AI 끈 실행이 llm 을 불러오지 않게

    rows = day_rows(hist)
    new = _copy(led)
    born = _strip_day(new, day)
    why = "AI 꺼짐"
    if ask is not None:
        ok = True
        for k in range(0, max(len(rows), 1), CHUNK):
            part = rows[k:k + CHUNK]
            known = known_threads(new, day)
            book = []
            for t in known:
                old = [e["line"] for e in t["events"] if e["date"] < day]   # 시작을 같이 준다 — 마지막 소식만 보면 하루씩 옆으로 번진다
                book.append({"id": t["id"], "이름": t["name"], "시작": old[0] if old else "", "최근": old[1:][-3:]})
            data = [{"장부": book}, {"오늘": [{"번호": i, "제목": x["title"], "정리": _note(x), "분야": x["topic"], "매체수": x.get("n_sources", 1)}
                                          for i, x in enumerate(part, 1)]}]
            res, why = ask(PROMPT.format(topics=", ".join(TOPICS), data=_data_block(data)))
            groups = parse(res, len(part), {t["id"] for t in known}) if res is not None else None
            if groups is None:
                why = why if res is None else "응답 이상"
                ok = False
                break
            _put(new, day, [{**g, "ids": [i + k for i in g["ids"]]} for g in groups], rows, front, born)
        if ok:
            new["days"][day] = "ai"
            _prune(new, day)
            return new, "ai"
    if led["days"].get(day) == "ai":
        return led, f"keep:{why}"
    new = _copy(led)
    born = _strip_day(new, day)
    _put(new, day, _word_groups(new, day, rows), rows, front, born)
    new["days"][day] = "word"
    _prune(new, day)
    return new, f"word:{why}"


def plan_days(led: dict, day: str, history_dir: Path, start: str | None = None) -> list[str]:
    """처리할 호 (날짜순). start 를 주면 그날부터 모두, 아니면 이 호 + 앞 7일 안에서 AI 로 처리 못 한 호, 합쳐 3일까지."""
    d = date.fromisoformat(day)

    def has(x: date) -> bool:
        return (history_dir / f"{x.isoformat()}.json").exists()
    if start:
        n = (d - date.fromisoformat(start)).days
        return [x.isoformat() for x in (d - timedelta(days=i) for i in range(n, -1, -1)) if has(x)]
    latest = updated(led)
    back = [] if latest is None or day < latest else [
        x.isoformat() for x in (d - timedelta(days=i) for i in range(1, FILL_BACK + 1)) if has(x) and led["days"].get(x.isoformat()) != "ai"]
    return sorted(back[:FILL_MAX - 1]) + [day]


def run(data: Path, day: str, cfg: Llm, use_llm: bool, start: str | None = None, runner=None, front_of=None) -> tuple[int, list[str]]:
    """장부를 갱신한다. (종료 코드, 알림 줄). 날마다 저장 — 끊겨도 끝낸 날까지는 남는다."""
    from .llm import ANALYSIS_SYSTEM, Budget, call   # 여기서만 — 발행·AI 끈 실행이 llm 을 불러오지 않게

    path, hdir, raw = data / FILE, data / "history", data / "raw"
    led = load(path)
    days = plan_days(led, day, hdir, start)
    b = Budget(raw / "llm-usage-issueflow.json", date.fromisoformat(day), max(len(days) * 2, 1) if start else DAY_CALLS)
    if start:
        b.data.pop(b.day, None)   # 손으로 채울 때는 날수만큼 새로 센다
    spent0 = b.spent["usd"]
    cfg = cfg.model_copy(update={"max_calls_per_day": b.limit})   # 상한 도달 문구가 묶기 상한을 말하게
    ask = (lambda p: call(p, cfg, b, runner, model=cfg.analysis_model, timeout=cfg.analysis_timeout_sec, system=ANALYSIS_SYSTEM)) if use_llm else None
    notes, stalled = [], False
    if start:
        want = [(date.fromisoformat(start) + timedelta(days=i)).isoformat() for i in range(_gap(day, start) + 1)] if start <= day else []
        if not days:
            return 1, [f"{start} ~ {day} 에 처리할 기록이 없음"]
        if gone := [d for d in want if d not in days]:
            notes.append(f"::warning::기록이 없어 건너뛴 날 {len(gone)}일: {', '.join(gone)}")
    for d in days:
        hist = read_json(hdir / f"{d}.json", None)
        if not isinstance(hist, dict) or not isinstance(hist.get("issues"), list):
            notes.append(f"{d} 기록 없음·깨짐 — 건너뜀")
            if start:
                return 1, notes
            continue
        front = front_of(read_json(raw / f"{d}.edition.json", None)) if front_of else None
        use = None if stalled and d != day else ask
        new, st = process_day(led, d, hist, front, use)
        if start and st != "ai":
            notes.append(f"{d} AI 실패로 멈춤 ({st})")
            return 1, notes
        if use is not None and st != "ai" and "응답 이상" not in st and "응답 형식 오류" not in st:
            # 한 번 막히면 이번 발행에서는 더 부르지 않는다 — 발행이 길어지지 않게, 다음 발행이 메움.
            # 시간 초과만은 그날이 유난히 무거워서일 수 있어, 메우기는 그만두되 오늘 호는 한 번 해 본다 (최대 10분)
            stalled = True
            if "시간 초과" not in st:
                ask = None
        led = new
        save(path, led)
        n = sum(1 for t in led["threads"] for e in t["events"] if e["date"] == d)
        notes.append(f"{d} {st} · 이슈 {len(day_rows(hist))}건 → 사안 {n}개 (장부 {len(led['threads'])}개)")
    if use_llm:
        notes.append(f"AI {b.used}회, API 요금 환산 ${b.spent['usd'] - spent0:.2f} (이번 실행)")
    return 0, notes


# ---------- 고르기 ----------

def pick(led: dict, cfg: IssueFlow, topic_weights: dict[str, float]) -> list[dict]:
    """화면에 실을 사안 (순위대로, cfg.max 까지). 각각 window 안의 요약 값(days·avg·fronts)을 붙인다."""
    now = updated(led)
    if not now:
        return []
    end = date.fromisoformat(now)
    first = (end - timedelta(days=cfg.window_days - 1)).isoformat()
    out = []
    for t in led["threads"]:
        ev = [e for e in t["events"] if first <= e["date"] <= now]
        if len(ev) < cfg.min_days:
            continue
        n = len(ev)
        avg = sum(e["n_sources"] for e in ev) / n
        seen = [e["front"] for e in ev if e.get("front") is not None]
        score = 0.40 * min(n / cfg.window_days, 1) + 0.30 * min(avg / 8, 1) + 0.10 * topic_weights.get(t.get("topic"), 0.5)
        if len(seen) >= 3:
            score += 0.20 * min(sum(seen) / len(seen) * n / 3, 1)
        else:
            score /= 0.8   # 1면을 모르는 지난 기록 — 1면 항을 빼고 견준다
        if (end - date.fromisoformat(ev[-1]["date"])).days >= 6:
            score *= 0.6
        out.append({**t, "score": round(score, 4), "days": n, "avg": round(avg), "fronts": sum(seen) if len(seen) == n else None})
    out.sort(key=lambda t: int(t["id"][1:]))
    out.sort(key=lambda t: t["events"][-1]["date"], reverse=True)
    out.sort(key=lambda t: -t["score"])
    return out[:cfg.max]
