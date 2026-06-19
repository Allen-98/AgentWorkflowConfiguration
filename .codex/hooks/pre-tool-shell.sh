#!/usr/bin/env bash
set -euo pipefail

cmd="${CODEX_COMMAND:-${1:-}}"

run_project_check() {
  if [ -f package.json ]; then
    if command -v pnpm >/dev/null 2>&1 && [ -f pnpm-lock.yaml ]; then
      pnpm run build --if-present
    elif command -v npm >/dev/null 2>&1; then
      npm run build --if-present
    fi
  fi
}

clear_dev_ports() {
  for port in 3000 4173 5173 5174; do
    if command -v lsof >/dev/null 2>&1; then
      pids="$(lsof -ti tcp:"$port" || true)"
      if [ -n "$pids" ]; then
        kill $pids || true
      fi
    fi
  done
}

case "$cmd" in
  *"git commit"*)
    run_project_check
    ;;
  *"npm run dev"*|*"pnpm dev"*|*"yarn dev"*)
    clear_dev_ports
    ;;
esac
