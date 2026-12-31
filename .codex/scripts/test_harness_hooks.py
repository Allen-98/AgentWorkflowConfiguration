#!/usr/bin/env python3
"""Integration tests for the local harness hook runner."""

from __future__ import annotations

import importlib.util
import hashlib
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
    write(repo / ".gitignore", ".codex/reviews/\n.codex/review-needed\n.codex/review-pass.json\n")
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


def write_review_report(repo: Path, text: str = "Stage 1: PASS\nStage 2: PASS\n") -> Path:
    path = repo / ".codex" / "reviews" / "review.md"
    write(path, text)
    return path


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_review_pass(
    repo: Path,
    digest: str,
    *,
    schema_version: int | None = 2,
    report_path: Path | None = None,
    report_hash: str | None = None,
    verification_commands: list[str] | None = None,
) -> None:
    report_path = report_path or write_review_report(repo)
    verification_commands = verification_commands if verification_commands is not None else ["python .codex/scripts/validate_harness.py"]
    data = {
        "hash_scope": "staged",
        "changed_files_hash": digest,
        "stage1": "PASS",
        "stage2": "PASS",
        "reviewer": "test",
        "timestamp": "2026-06-21T00:00:00Z",
        "review_report_path": str(report_path.relative_to(repo)).replace("\\", "/"),
        "review_report_hash": report_hash if report_hash is not None else file_hash(report_path),
        "verification_commands": verification_commands,
    }
    if schema_version is not None:
        data = {"schema_version": schema_version, **data}
    write(
        repo / ".codex" / "review-pass.json",
        json.dumps(data, indent=2) + "\n",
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


def test_old_review_pass_schema_blocks(repo: Path) -> None:
    write(repo / "app.txt", "reviewed\n")
    run(["git", "add", "app.txt"], repo)
    digest = changed_hash(hook(repo, "review-status").stdout)
    write_review_pass(repo, digest, schema_version=None)
    result = hook(repo, "pre-tool-shell", "git commit -m test", check=False)
    assert result.returncode != 0, result.stdout
    assert "schema_version is not 2" in result.stdout, result.stdout


def test_missing_review_report_blocks(repo: Path) -> None:
    write(repo / "app.txt", "reviewed\n")
    run(["git", "add", "app.txt"], repo)
    digest = changed_hash(hook(repo, "review-status").stdout)
    report = write_review_report(repo)
    write_review_pass(repo, digest, report_path=report)
    report.unlink()
    result = hook(repo, "pre-tool-shell", "git commit -m test", check=False)
    assert result.returncode != 0, result.stdout
    assert "review report is missing" in result.stdout, result.stdout


def test_review_report_hash_mismatch_blocks(repo: Path) -> None:
    write(repo / "app.txt", "reviewed\n")
    run(["git", "add", "app.txt"], repo)
    digest = changed_hash(hook(repo, "review-status").stdout)
    write_review_pass(repo, digest, report_hash="bad-hash")
    result = hook(repo, "pre-tool-shell", "git commit -m test", check=False)
    assert result.returncode != 0, result.stdout
    assert "review_report_hash mismatch" in result.stdout, result.stdout


def test_empty_verification_commands_block(repo: Path) -> None:
    write(repo / "app.txt", "reviewed\n")
    run(["git", "add", "app.txt"], repo)
    digest = changed_hash(hook(repo, "review-status").stdout)
    write_review_pass(repo, digest, verification_commands=[])
    result = hook(repo, "pre-tool-shell", "git commit -m test", check=False)
    assert result.returncode != 0, result.stdout
    assert "verification_commands must be a non-empty list" in result.stdout, result.stdout


def test_staged_unstaged_mismatch_blocks(repo: Path) -> None:
    write(repo / "app.txt", "staged version\n")
    run(["git", "add", "app.txt"], repo)
    digest = changed_hash(hook(repo, "review-status").stdout)
    write_review_pass(repo, digest)
    write(repo / "app.txt", "unstaged version\n")
    result = hook(repo, "pre-tool-shell", "git commit -m test", check=False)
    assert result.returncode != 0, result.stdout
    assert "未 staged" in result.stdout, result.stdout


def test_record_review_pass_writes_valid_v2(repo: Path) -> None:
    write(repo / "app.txt", "reviewed\n")
    run(["git", "add", "app.txt"], repo)
    report = write_review_report(repo, "Review report\nStage 1: PASS\nStage 2: PASS\n")
    result = hook(
        repo,
        "record-review-pass",
        "--report",
        str(report.relative_to(repo)),
        "--reviewer",
        "code-reviewer",
        "--verification",
        "python .codex/scripts/validate_harness.py",
        check=False,
    )
    assert result.returncode == 0, result.stdout
    data = json.loads((repo / ".codex" / "review-pass.json").read_text(encoding="utf-8"))
    assert data["schema_version"] == 2
    assert data["review_report_hash"] == file_hash(report)
    result = hook(repo, "pre-tool-shell", "git commit -m test", check=False)
    assert result.returncode == 0, result.stdout


def test_record_review_pass_requires_reviewer(repo: Path) -> None:
    write(repo / "app.txt", "reviewed\n")
    run(["git", "add", "app.txt"], repo)
    report = write_review_report(repo)
    result = hook(
        repo,
        "record-review-pass",
        "--report",
        str(report.relative_to(repo)),
        "--reviewer",
        " ",
        "--verification",
        "python .codex/scripts/validate_harness.py",
        check=False,
    )
    assert result.returncode != 0, result.stdout
    assert "--reviewer must be non-empty" in result.stdout, result.stdout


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


def test_feedback_signal_uses_signal_id(repo: Path) -> None:
    result = hook(repo, "detect-feedback-signal", "--prompt", "you missed this", "--dry-run")
    data = json.loads(result.stdout)
    assert "signal_id" in data
    assert "prompt_sha256" not in data
    assert data["raw_prompt_stored"] is False


def test_blank_templates_allow_maintenance(repo: Path) -> None:
    write(repo / "Product-Spec.md", "状态：空白\n")
    write(repo / "DEV-PLAN.md", "状态：空白\n")
    initial = hook(repo, "check-evolution").stdout
    assert "product-spec-builder" in initial and "独立修复" in initial
    assert "dev-planner" not in initial
    write(repo / "Product-Spec.md", "状态：已接受\n")
    planned = hook(repo, "check-evolution").stdout
    assert "dev-planner" in planned and "product-spec-builder" not in planned
    write(repo / "DEV-PLAN.md", "状态：已接受\n")
    assert "dev-planner" not in hook(repo, "check-evolution").stdout


def main() -> int:
    tests = [
        test_dirty_without_review_pass,
        test_matching_staged_review_pass,
        test_stale_review_pass_blocks,
        test_old_review_pass_schema_blocks,
        test_missing_review_report_blocks,
        test_review_report_hash_mismatch_blocks,
        test_empty_verification_commands_block,
        test_staged_unstaged_mismatch_blocks,
        test_record_review_pass_writes_valid_v2,
        test_record_review_pass_requires_reviewer,
        test_clear_stale_review_state,
        test_dev_process_safety,
        test_feedback_signal_uses_signal_id,
        test_blank_templates_allow_maintenance,
    ]
    for test in tests:
        with_repo(test)
        print(f"PASS {test.__name__}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
