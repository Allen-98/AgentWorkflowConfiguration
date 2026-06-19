#!/usr/bin/env bash
set -euo pipefail

if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  exit 0
fi

branch="$(git branch --show-current 2>/dev/null || true)"
case "$branch" in
  ""|main|master|release|production)
    echo "auto-push 已跳过：当前分支受保护或未知：${branch:-unknown}"
    exit 0
    ;;
esac

if git remote get-url origin >/dev/null 2>&1; then
  git push origin "$branch"
fi
