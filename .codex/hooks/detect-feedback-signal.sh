#!/usr/bin/env bash
set -euo pipefail

mkdir -p .codex/evolution
prompt="${CODEX_USER_PROMPT:-}"
if [ -z "$prompt" ]; then
  prompt="$(cat 2>/dev/null || true)"
fi

if printf '%s' "$prompt" | grep -Eiq 'wrong|not like this|you missed|forgot|again|incorrect|搞错|不是这样|又忘|不对|漏了|错误'; then
  escaped="$(printf '%s' "$prompt" | python -c 'import json,sys; print(json.dumps(sys.stdin.read()))')"
  printf '{"timestamp":"%s","source":"user-prompt","text":%s,"status":"pending"}\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$escaped" >> .codex/evolution/signals.jsonl
fi
