#!/usr/bin/env bash
set -euo pipefail

flag=".codex/review-needed"

if [ -f "$flag" ]; then
  echo "停止门禁已拦截：代码变更仍标记为需要审查。请完成 code-review 闭环，双 PASS 后再移除 $flag。"
  exit 1
fi
