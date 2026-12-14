import pytest


@pytest.fixture(autouse=True)
def _empty_history(tmp_path, monkeypatch):
    """시간창이 직전 발행 기록(data/history)에 따라 달라지므로, 테스트는 저장소의 실제 기록 대신 빈 폴더를 쓴다."""
    import pipeline.prepare

    monkeypatch.setattr(pipeline.prepare, "DEFAULT_HISTORY", tmp_path / "_history")


@pytest.fixture(autouse=True)
def _no_real_learned(tmp_path, monkeypatch):
    """편집 결과가 주간 관심 학습값(data/interests-learned.json, S30b — 발행이 커밋)에 따라 달라지므로, 저장소 루트에서 읽을 때는
    없는 파일을 가리킨다. 임시 폴더를 루트로 쓰는 학습값 테스트(test_learned)는 그대로."""
    from pathlib import Path

    from pipeline import learned
    from pipeline.settings import ROOT

    orig = learned.learned_path
    monkeypatch.setattr(learned, "learned_path",
                        lambda root: tmp_path / "_learned.json" if Path(root).resolve() == Path(ROOT).resolve() else orig(root))


def _no_real_editing_learned():
    """편집 자동 조정값(data/editing-learned.json, S38c — 발행이 커밋)도 저장소 루트에서는 없는 것으로.
    테스트 모듈이 불러올 때 load_config() 를 부르므로(fixture 보다 먼저) 여기서 바로 바꾼다. 임시 폴더 루트(test_review)는 그대로."""
    from pathlib import Path

    from pipeline import review
    from pipeline.settings import ROOT

    orig = review.learned_path
    review.learned_path = lambda root: (Path(ROOT) / "data" / "_no-editing-learned.json"
                                        if Path(root).resolve() == Path(ROOT).resolve() else orig(root))


_no_real_editing_learned()


@pytest.fixture(autouse=True)
def _local_photos_ok(monkeypatch):
    """S66: 지면 주소는 http(s) 만 — 브라우저 테스트는 열리는 로컬 그림(file://)을 사진으로 쓰므로 테스트에서만 file: 도 통과.
    javascript:·data: 는 그대로 막힌다 (test_s66 이 확인)."""
    import pipeline.render as render

    strict = render.safe_href
    monkeypatch.setattr(render, "safe_href", lambda u: str(u).strip() if str(u or "").strip().lower().startswith("file:///") else strict(u))
