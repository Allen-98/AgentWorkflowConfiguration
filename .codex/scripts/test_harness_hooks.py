#!/usr/bin/env python3
"""Integration tests for the local harness hook runner."""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def run(command: list[str], cwd: Path, *, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=cwd,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=check,
    )


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_repo() -> Path:
    repo = Path(tempfile.mkdtemp(prefix="harness-hooks-"))
    (repo / ".codex" / "hooks").mkdir(parents=True)
    (repo / ".codex" / "scripts").mkdir(parents=True)
    shutil.copy2(ROOT / ".codex" / "hooks" / "harness_hooks.py", repo / ".codex" / "hooks" / "harness_hooks.py")
    write(repo / ".codex" / "scripts" / "validate_harness.py", "print('validation ok')\n")
    write(repo / "app.txt", "initial\n")
    run(["git", "init"], repo)
    run(["git", "config", "user.email", "test@example.com"], repo)
    run(["git", "config", "user.name", "Harness Test"], repo)
    run(["git", "add", "."], repo)
    run(["git", "commit", "-m", "initial"], repo)
    return repo


def hook(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return run([sys.executable, ".codex/hooks/harness_hooks.py", *args], repo, check=check)


def changed_hash(output: str) -> str:
    for line in output.splitlines():
        if line.startswith("changed_files_hash:"):
            return line.split(":", 1)[1].strip()
    raise AssertionError(f"changed_files_hash missing in output:\n{output}")


def write_review_pass(repo: Path, digest: str) -> None:
    write(
        repo / ".codex" / "review-pass.json",
        json.dumps(
            {
                "hash_scope": "staged",
                "changed_files_hash": digest,
                "stage1": "PASS",
                "stage2": "PASS",
                "reviewer": "test",
                "timestamp": "2026-06-21T00:00:00Z",
            },
            indent=2,
        )
        + "\n",
    )


def with_repo(test_func) -> None:
    repo = make_repo()
    try:
        test_func(repo)
    finally:
        shutil.rmtree(repo, ignore_errors=True)


def test_dirty_without_review_pass(repo: Path) -> None:
    write(repo / "app.txt", "changed\n")
    run(["git", "add", "app.txt"], repo)
    result = hook(repo, "pre-tool-shell", "git commit -m test", check=False)
    assert result.returncode != 0, result.stdout
    assert "missing .codex/review-pass.json" in result.stdout, result.stdout


def test_matching_staged_review_pass(repo: Path) -> None:
    write(repo / "app.txt", "reviewed\n")
    run(["git", "add", "app.txt"], repo)
    digest = changed_hash(hook(repo, "review-status").stdout)
    write_review_pass(repo, digest)
    result = hook(repo, "pre-tool-shell", "git commit -m test", check=False)
    assert result.returncode == 0, result.stdout


def test_stale_review_pass_blocks(repo: Path) -> None:
    write(repo / "app.txt", "reviewed\n")
    run(["git", "add", "app.txt"], repo)
    digest = changed_hash(hook(repo, "review-status").stdout)
    write_review_pass(repo, digest)
    write(repo / "app.txt", "changed after review\n")
    run(["git", "add", "app.txt"], repo)
    result = hook(repo, "pre-tool-shell", "git commit -m test", check=False)
    assert result.returncode != 0, result.stdout
    assert "changed_files_hash mismatch" in result.stdout, result.stdout


def test_staged_unstaged_mismatch_blocks(repo: Path) -> None:
    write(repo / "app.txt", "staged version\n")
    run(["git", "add", "app.txt"], repo)
    digest = changed_hash(hook(repo, "review-status").stdout)
    write_review_pass(repo, digest)
    write(repo / "app.txt", "unstaged version\n")
    result = hook(repo, "pre-tool-shell", "git commit -m test", check=False)
    assert result.returncode != 0, result.stdout
    assert "未 staged" in result.stdout, result.stdout


def test_clear_stale_review_state(repo: Path) -> None:
    write(repo / ".codex" / "review-needed", "review-required\n")
    result = hook(repo, "stop-gate", check=False)
    assert result.returncode != 0, result.stdout
    hook(repo, "clear-review-state")
    result = hook(repo, "stop-gate", check=False)
    assert result.returncode == 0, result.stdout


def test_dev_process_safety(repo: Path) -> None:
    module_path = repo / ".codex" / "hooks" / "harness_hooks.py"
    spec = importlib.util.spec_from_file_location("harness_hooks_test", module_path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    assert not module.is_safe_dev_process("vite --host 0.0.0.0")
    assert module.looks_like_dev_process("vite --host 0.0.0.0")
    assert module.is_safe_dev_process(f"npm --prefix {repo} run dev")


def main() -> int:
    tests = [
        test_dirty_without_review_pass,
        test_matching_staged_review_pass,
        test_stale_review_pass_blocks,
        test_staged_unstaged_mismatch_blocks,
        test_clear_stale_review_state,
        test_dev_process_safety,
    ]
    for test in tests:
        with_repo(test)
        print(f"PASS {test.__name__}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
