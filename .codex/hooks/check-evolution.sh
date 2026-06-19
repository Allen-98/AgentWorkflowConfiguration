#!/usr/bin/env bash
set -euo pipefail

queue=".codex/evolution/signals.jsonl"
if [ -s "$queue" ]; then
  count="$(wc -l < "$queue" | tr -d ' ')"
  echo "进化检查：有 $count 条待处理信号。开始重要工作前，请 spawn evolution-runner 并使用 evolution-engine 消化。"
fi
