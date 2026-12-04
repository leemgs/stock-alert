#!/usr/bin/env bash
# 알림 실행이 남긴 임계값 조정(data/threshold_updates.json)을 최신 origin/main 의 data/stock.txt 에
# 적용해 push 한다.
#
# 예전에는 실행 중 고친 stock.txt 를 커밋한 뒤 `git pull --rebase` 했는데, 그 사이 사용자가 대시보드
# 에디터로 stock.txt 를 커밋하면 rebase 충돌로 임계값 조정이 유실됐다(메일은 이미 발송된 상태).
# 여기서는 "최신 origin/main 으로 되돌린 뒤 조정분을 다시 적용"하므로 충돌이 생기지 않는다.
# 사용자가 같은 종목의 임계값을 직접 고친 경우에는 사용자 값을 유지한다(compare-and-set).
set -u

BRANCH="${SYNC_BRANCH:-main}"
PENDING="${STOCK_ALERT_PENDING_UPDATES:-data/threshold_updates.json}"
export STOCK_ALERT_PENDING_UPDATES="$PENDING"

if [ ! -s "$PENDING" ]; then
  echo "보류 중인 임계값 조정이 없습니다."
  exit 0
fi

git config --local user.email "action@github.com"
git config --local user.name "GitHub Action"

for i in 1 2 3 4; do
  git fetch -q origin "$BRANCH" || { sleep $((i * 5)); continue; }
  git reset -q --hard "origin/$BRANCH"    # 추적 파일만 되돌린다 (.gitignore 대상인 상태/보류 파일은 유지)

  python src/multi_stock_alert.py --apply-updates || exit 1

  if git diff --quiet -- data/stock.txt; then
    echo "stock.txt 에 반영할 임계값 변경이 없습니다."
    rm -f "$PENDING"
    exit 0
  fi

  git add data/stock.txt
  git commit -q -m "[Stock Alert] Update thresholds (+/- 10%)"
  if git push -q origin "HEAD:$BRANCH"; then
    echo "임계값 push 완료 (시도 $i)"
    rm -f "$PENDING"
    exit 0
  fi
  echo "push 경쟁으로 거절됨 — 최신 상태에서 다시 시도합니다 ($i/4)" >&2
  sleep $((i * 5))
done

echo "stock.txt 임계값 push 실패 — 조정분은 $PENDING 에 남겨 다음 실행에서 다시 시도합니다" >&2
exit 1
