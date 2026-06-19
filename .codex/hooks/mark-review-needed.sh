#!/usr/bin/env bash
set -euo pipefail

mkdir -p .codex
printf '%s\n' "review-required $(date -u +%Y-%m-%dT%H:%M:%SZ)" > .codex/review-needed
