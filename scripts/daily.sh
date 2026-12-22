#!/usr/bin/env bash
# 아침 발행: 마지막 수집 → 정제 → 이슈 묶기 → 점수·편집 → 입장 차이·논평·사설(+LLM) → 지면 → 암호화 → 검사.
# 사용: NEWS_PASSWORD=… bash scripts/daily.sh
#   EDITION_DATE=YYYY-MM-DD   호 날짜 (기본: 가장 최근에 끝난 시간창)
#   SKIP_IF_PUBLISHED=1       이미 발행된 호면 아무것도 안 하고 끝냄 (예비 실행용)
#   RENDER_ONLY=1             지면 HTML 만 다시 (수집·편집·LLM 없이 data/raw/<호>.edition.json 으로)
#   RESET_BUDGET=1            이 호의 AI 호출 수를 0으로 되돌리고 시작 (거절된 호출로 상한이 찼을 때, 2026-11-03)
#   CLAUDE_CODE_OAUTH_TOKEN   있으면 LLM 훅 사용 (구독), 없으면 무토큰
# 암호화(NEWS_PASSWORD)가 없거나 실패하면 중간에 멈춘다 — 평문 지면이 커밋·공개되지 않게.
set -euo pipefail
cd "$(dirname "$0")/.."
# S52: 발행 상태 토큰(contents: write)은 내보내지 않는 셸 변수로 옮긴다 — claude CLI 등 다른 자식 프로세스에 넘어가지 않게
_STATUS_TOKEN="${STATUS_TOKEN:-}"
unset STATUS_TOKEN
PY="${PY:-python}"
STATICRYPT="npx --yes staticrypt@3.5.4"

DATE="${EDITION_DATE:-$($PY -c 'from datetime import datetime, timezone
from pipeline.prepare import current_edition
from pipeline.settings import load_config
print(current_edition(datetime.now(timezone.utc), load_config()))')}"
[[ "$DATE" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] || { echo "호 날짜 형식이 아님: $DATE"; exit 1; }   # S66 리뷰 N6: 출력·경로에 끼어들지 않게
echo "호 날짜: $DATE"
echo "date=$DATE" >> "${GITHUB_OUTPUT:-/dev/null}"   # 커밋·푸시 단계로 (S39)

if [ "${SKIP_IF_PUBLISHED:-0}" = "1" ] && [ -f "docs/archive/$DATE/index.html" ]; then
  echo "이미 발행된 호입니다 — 건너뜀"
  exit 0
fi
# 발행 진행 상황 (S52): 지난 호 목록이 docs/status.json 을 읽어 띄운다. 실패해도 발행은 계속
status() { STATUS_TOKEN="$_STATUS_TOKEN" $PY scripts/run_status.py set "$DATE" "$1" || true; }
status 1   # 시작
if [ -z "${NEWS_PASSWORD:-}" ]; then
  echo "::error::NEWS_PASSWORD 가 없습니다. 암호화 없이 공개할 수 없어 중단합니다."
  exit 1
fi

# LLM 토큰 정리·확인은 맨 앞에서 (머리기사 묶기·이슈 분석 둘 다 LLM 을 쓴다)
LLM_FLAG=""
# 붙여 넣을 때 섞인 공백·줄바꿈을 지운다 (터미널 줄 접힘 복사). 값은 찍지 않고 길이·접두어만 남긴다
if [ -n "${CLAUDE_CODE_OAUTH_TOKEN:-}" ]; then
  _tok_raw="$CLAUDE_CODE_OAUTH_TOKEN"
  export CLAUDE_CODE_OAUTH_TOKEN="$(printf '%s' "$_tok_raw" | tr -d '[:space:]')"
  _pre="다름"; case "$CLAUDE_CODE_OAUTH_TOKEN" in sk-ant-oat01-*) _pre="sk-ant-oat01" ;; esac
  echo "LLM 토큰: 길이 ${#CLAUDE_CODE_OAUTH_TOKEN}, 접두어 ${_pre}, 공백 제거 $(( ${#_tok_raw} - ${#CLAUDE_CODE_OAUTH_TOKEN} ))자"
  unset _tok_raw _pre
fi
if [ -z "${CLAUDE_CODE_OAUTH_TOKEN:-}" ] || ! command -v claude >/dev/null 2>&1; then
  LLM_FLAG="--no-llm"
  echo "LLM 훅: 토큰 또는 claude CLI 없음 — 무토큰으로 발행"
fi

# S64: AI 한도가 막혔으면 풀린 뒤 발행 ("한도 문제없을 때는 그대로, 문제 있을 때는 한도 풀리고 발행").
# 풀리는 시각이 2시간 안이면 이 작업 안에서 기다렸다가 한 번 더 확인. 못 읽거나 멀거나 그래도 막혔으면 지금처럼 AI 없이 발행
if [ -z "$LLM_FLAG" ] && [ "${RENDER_ONLY:-0}" != "1" ]; then
  for _try in 1 2; do
    GATE="$($PY scripts/llm_gate.py 2>/dev/null || echo "go 확인 실패")"
    echo "AI 한도 확인: $GATE"
    [ "${GATE%% *}" = "wait" ] || break
    if [ "$_try" = "2" ]; then
      echo "::warning::기다린 뒤에도 AI 한도가 막혀 있습니다 — AI 없이 발행합니다"
      LLM_FLAG="--no-llm"   # 막힌 호출을 수십 번 되풀이하지 않게 (구현 리뷰 N2)
      break
    fi
    set -- $GATE   # wait <초> <HH:MM>
    STATUS_TOKEN="$_STATUS_TOKEN" $PY scripts/run_status.py hold "$DATE" "$2" "AI 사용 한도 기다림 · $3 KST 풀림" || true
    echo "AI 한도가 $3 KST 에 풀립니다 — $(( $2 / 60 ))분 기다림"
    sleep "$2"
    status 1   # 기다린 뒤 시작 시각을 다시 — 6시 카드 완료 예정·recent 소요에 기다림이 들지 않게
  done
  set --
fi

$PY -m pipeline validate
if [ "${RESET_BUDGET:-0}" = "1" ]; then
  for _u in llm-usage llm-usage-issueflow; do   # 지면용·이슈 흐름용(S68) 둘 다
    $PY -c "import json, sys; from pathlib import Path; p = Path('data/raw/' + sys.argv[2] + '.json'); d = json.loads(p.read_text(encoding='utf-8')) if p.exists() else {}; print('AI 호출 수 되돌림:', sys.argv[1], d.pop(sys.argv[1], 0)); p.parent.mkdir(parents=True, exist_ok=True); p.write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')" "$DATE" "$_u"
  done
fi
if [ "${RENDER_ONLY:-0}" = "1" ]; then
  # 지면만 다시 그리기 (S26e): 수집·편집·AI 호출 없이, 이 호를 만들 때 남긴 data/raw/<호>.edition.json 으로 HTML 만 새로
  if [ ! -f "data/raw/$DATE.edition.json" ]; then
    echo "::error::data/raw/$DATE.edition.json 이 없습니다 (누적분 캐시에 없음) — render_only 없이 다시 발행하세요"
    exit 1
  fi
  echo "지면만 다시 그리기: $DATE"
  status 5   # 지면 만들기
  $PY -m pipeline publish --date "$DATE" --site docs
else
status 2   # 수집
$PY -m pipeline learn --date "$DATE" || echo "::warning::관심 학습값을 반영하지 못했습니다 (지난 값으로 편집)"
$PY -m pipeline collect || echo "::warning::마지막 수집에서 피드가 모두 실패했습니다 (누적분으로 발행)"
status 3   # 편집
$PY -m pipeline prepare --date "$DATE"
$PY -m pipeline embed --date "$DATE"
$PY -m pipeline cluster --date "$DATE"
$PY -m pipeline headlines --date "$DATE" $LLM_FLAG || echo "::warning::매체 머리기사를 받지 못했습니다 (머리기사 가중 없이 편집)"
$PY -m pipeline edit --date "$DATE" --write-history $LLM_FLAG   # 분야 분류도 LLM (S21b)

status 4   # AI 요약·분석
$PY -m pipeline enrich --date "$DATE" $LLM_FLAG
$PY -m pipeline issueflow --date "$DATE" $LLM_FLAG || echo "::warning::이슈 흐름을 갱신하지 못했습니다 (지난 흐름으로 발행)"   # S68
status 5   # 지면 만들기
$PY -m pipeline publish --date "$DATE" --site docs
fi

status 6   # 암호화·검사
# 암호화: 오늘 호·이 호의 보관본·지난 호 목록
while IFS= read -r f || [ -n "$f" ]; do   # 마지막 줄에 줄바꿈이 없어도 읽는다
  [ -z "$f" ] && continue
  STATICRYPT_PASSWORD="$NEWS_PASSWORD" $STATICRYPT "$f" -d "$(dirname "$f")" --short --remember 30 -c .staticrypt.json \
    --template-title "일자 뉴스" \
    --template-instructions "개인 열람용 지면입니다." \
    --template-button "열기" \
    --template-placeholder "비밀번호" \
    --template-remember "이 기기에서 30일 동안 기억" \
    --template-error "비밀번호가 다릅니다" \
    --template-color-primary "#1d1b18" \
    --template-color-secondary "#f6f1e7" >/dev/null
done < docs/.to-encrypt
rm -f docs/.to-encrypt

# 검사: 모든 지면 HTML 이 암호화됐고 기사 제목이 평문으로 남지 않았는지
$PY tools/verify_site.py docs "data/raw/$DATE.edition.json" data/history data/reviews data/econ data/issueflow.json data/interests-learned.json data/editing-learned.json .staticrypt.json   # S66: 함께 공개되는 파일도 비밀값 검사
echo "발행 준비 완료: $DATE"
