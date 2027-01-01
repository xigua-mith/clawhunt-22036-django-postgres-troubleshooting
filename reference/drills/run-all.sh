#!/usr/bin/env bash
# 依次执行全部演练，证据写入 evidence/。约 15 分钟。
cd "$(dirname "$0")/.." || exit 1
failed=0
for script in drills/[0-9]*.sh; do
  echo "---- $script"
  if bash "$script" >/dev/null 2>&1; then echo "完成"; else echo "失败，见 evidence/$(basename "$script" .sh).txt"; failed=1; fi
done
exit $failed
