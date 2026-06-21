#!/usr/bin/env python3
"""Cross-platform Codex Harness hook runner."""

from __future__ import annotations

import argparse
import ast
from dataclasses import dataclass
import hashlib
import json
import os
import platform
import re
import secrets
import signal
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
REVIEW_FLAG = ROOT / ".codex" / "review-needed"
REVIEW_PASS = ROOT / ".codex" / "review-pass.json"
REVIEW_PASS_SCHEMA_VERSION = 2
LOCAL_SIGNAL_QUEUE = ROOT / ".codex" / "evolution" / "signals.local.jsonl"
LEGACY_SIGNAL_QUEUE = ROOT / ".codex" / "evolution" / "signals.jsonl"
PROTECTED_BRANCHES = {"", "main", "master", "release", "production"}
DEV_PORTS = (3000, 4173, 5173, 5174)
FEEDBACK_RE = re.compile(
    r"you got (?:this |it )?wrong|this is (?:wrong|incorrect)|"
    r"not what i asked|not like this|you missed|you forgot|forgot to|incorrect|"
    r"搞错|不是这样|又忘|不对|漏了|错误",
    re.IGNORECASE,
)

REVIEW_EXCLUDED_PATHS = {
    ".codex/review-needed",
    ".codex/review-pass.json",
}


@dataclass(frozen=True)
class GitChange:
    status: str
    path: str
    old_path: str = ""


def rel(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        return str(path).replace("\\", "/")


def repo_path(path_text: str) -> tuple[Path | None, str, str]:
    normalized = path_text.replace("\\", "/").strip()
    if not normalized:
        return None, "", "path is empty"
    candidate = Path(normalized)
    if candidate.is_absolute():
        return None, normalized, "absolute paths are not allowed"
    resolved = (ROOT / candidate).resolve()
    try:
        relative = resolved.relative_to(ROOT.resolve())
    except ValueError:
        return None, normalized, "path escapes repository root"
    return resolved, str(relative).replace("\\", "/"), ""


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def run(command: list[str], *, check: bool = True, capture: bool = False) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=ROOT,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
        check=check,
    )


def git_capture(*args: str) -> str:
    return run(["git", *args], capture=True).stdout


def git_bytes(*args: str, check: bool = True) -> bytes:
    return subprocess.run(
        ["git", *args],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=check,
    ).stdout


def inside_git_worktree() -> bool:
    result = run(["git", "rev-parse", "--is-inside-work-tree"], check=False, capture=True)
    return result.returncode == 0 and result.stdout.strip() == "true"


def python_syntax_check() -> None:
    if not inside_git_worktree():
        return
    files = [line for line in git_capture("ls-files", "*.py").splitlines() if line]
    if not files:
        print("pre-tool-shell: no tracked Python files to syntax-check.")
        return
    failed: list[str] = []
    for item in files:
        path = ROOT / item
        try:
            ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except SyntaxError as exc:
            failed.append(f"{item}:{exc.lineno}:{exc.offset}: {exc.msg}")
    if failed:
        print("pre-tool-shell: Python syntax check failed:")
        for message in failed:
            print(f"  {message}")
        raise SystemExit(1)
    print(f"pre-tool-shell: Python syntax check passed ({len(files)} files).")


def node_build_check() -> None:
    package_json = ROOT / "package.json"
    if not package_json.exists():
        print("pre-tool-shell: no package.json; skipped Node build check.")
        return
    if (ROOT / "pnpm-lock.yaml").exists() and shutil_which("pnpm"):
        run(["pnpm", "run", "build", "--if-present"])
    elif shutil_which("npm"):
        run(["npm", "run", "build", "--if-present"])
    else:
        print("pre-tool-shell: package.json found, but npm/pnpm is unavailable.")
        raise SystemExit(1)


def harness_validation_check() -> None:
    validator = ROOT / ".codex" / "scripts" / "validate_harness.py"
    if not validator.exists():
        print("pre-tool-shell: missing .codex/scripts/validate_harness.py.")
        raise SystemExit(1)
    run([sys.executable, str(validator)])


def shutil_which(name: str) -> str | None:
    from shutil import which

    return which(name)


def pids_for_port(port: int) -> set[int]:
    if platform.system().lower().startswith("win"):
        result = run(["netstat", "-ano", "-p", "tcp"], check=False, capture=True)
        pids: set[int] = set()
        for line in result.stdout.splitlines():
            parts = line.split()
            if len(parts) >= 5 and parts[0].upper() == "TCP" and parts[3].upper() == "LISTENING":
                local = parts[1]
                if local.rsplit(":", 1)[-1] == str(port):
                    try:
                        pids.add(int(parts[-1]))
                    except ValueError:
                        pass
        return pids

    if shutil_which("lsof"):
        result = run(["lsof", "-ti", f"tcp:{port}"], check=False, capture=True)
        return {int(line) for line in result.stdout.splitlines() if line.strip().isdigit()}
    return set()


def process_command_line(pid: int) -> str:
    if platform.system().lower().startswith("win"):
        ps = (
            "Get-CimInstance Win32_Process -Filter "
            f"\"ProcessId = {pid}\" | Select-Object -ExpandProperty CommandLine"
        )
        result = run(["powershell", "-NoProfile", "-Command", ps], check=False, capture=True)
        return result.stdout.strip()

    cmdline = Path("/proc") / str(pid) / "cmdline"
    if cmdline.exists():
        return cmdline.read_bytes().replace(b"\x00", b" ").decode(errors="replace").strip()
    return ""


def is_safe_dev_process(command_line: str) -> bool:
    normalized_cmd = command_line.replace("\\", "/").lower()
    normalized_root = str(ROOT).replace("\\", "/").lower()
    return bool(normalized_root and normalized_root in normalized_cmd)


def looks_like_dev_process(command_line: str) -> bool:
    normalized_cmd = command_line.replace("\\", "/").lower()
    dev_tokens = ("npm", "pnpm", "yarn", "vite", "webpack", "next", "react-scripts")
    return any(token in normalized_cmd for token in dev_tokens)


def terminate_pid(pid: int) -> bool:
    if platform.system().lower().startswith("win"):
        result = run(["taskkill", "/PID", str(pid), "/T", "/F"], check=False, capture=True)
        return result.returncode == 0
    try:
        os.kill(pid, signal.SIGTERM)
        return True
    except OSError:
        return False


def clear_dev_ports(force: bool = False) -> None:
    for port in DEV_PORTS:
        pids = pids_for_port(port)
        if not pids:
            continue
        for pid in sorted(pids):
            command_line = process_command_line(pid)
            if is_safe_dev_process(command_line) or (force and looks_like_dev_process(command_line)):
                ok = terminate_pid(pid)
                state = "cleared" if ok else "failed"
                print(f"pre-tool-shell: {state} port {port} pid {pid}.")
            else:
                print(
                    f"pre-tool-shell: skipped port {port} pid {pid}; "
                    "process is not clearly owned by this project."
                )


def pre_tool_shell(args: argparse.Namespace) -> int:
    command = os.environ.get("CODEX_COMMAND") or " ".join(args.command)
    if "git commit" in command:
        python_syntax_check()
        harness_validation_check()
        node_build_check()
        enforce_review_pass_before_commit()
    elif any(token in command for token in ("npm run dev", "pnpm dev", "yarn dev")):
        clear_dev_ports(force=args.force_clear_ports or os.environ.get("CODEX_FORCE_CLEAR_PORTS") == "1")
    return 0


def auto_push(_: argparse.Namespace) -> int:
    if not inside_git_worktree():
        return 0
    clear_review_state_if_clean()
    if os.environ.get("CODEX_AUTO_PUSH") != "1":
        print("auto-push skipped: set CODEX_AUTO_PUSH=1 to enable automatic remote push.")
        return 0
    branch = git_capture("branch", "--show-current").strip()
    if branch in PROTECTED_BRANCHES:
        print(f"auto-push skipped: protected or unknown branch: {branch or 'unknown'}")
        return 0
    remote = run(["git", "remote", "get-url", "origin"], check=False, capture=True)
    if remote.returncode != 0:
        print("auto-push skipped: origin remote is not configured.")
        return 0
    run(["git", "push", "origin", branch])
    return 0


def normalize_git_path(path: str) -> str:
    return path.strip('"').replace("\\", "/")


def split_z(output: str) -> list[str]:
    return [item for item in output.split("\0") if item]


def changed_paths() -> list[str]:
    if not inside_git_worktree():
        return []
    output = git_capture("status", "--porcelain=v1", "-uall")
    paths: list[str] = []
    for line in output.splitlines():
        if not line or len(line) < 4:
            continue
        path = line[3:]
        if " -> " in path:
            path = path.rsplit(" -> ", 1)[-1]
        path = normalize_git_path(path)
        if path in REVIEW_EXCLUDED_PATHS:
            continue
        paths.append(path)
    return paths


def is_review_relevant(path: str) -> bool:
    normalized = path.replace("\\", "/")
    return normalized not in REVIEW_EXCLUDED_PATHS


def review_relevant_paths() -> list[str]:
    return sorted({path for path in changed_paths() if is_review_relevant(path)})


def parse_name_status_z(output: str) -> list[GitChange]:
    tokens = split_z(output)
    changes: list[GitChange] = []
    index = 0
    while index < len(tokens):
        raw_status = tokens[index]
        index += 1
        status = raw_status[0]
        if status in {"R", "C"} and index + 1 < len(tokens):
            old_path = normalize_git_path(tokens[index])
            new_path = normalize_git_path(tokens[index + 1])
            index += 2
            changes.append(GitChange(status=status, path=new_path, old_path=old_path))
        elif index < len(tokens):
            path = normalize_git_path(tokens[index])
            index += 1
            changes.append(GitChange(status=status, path=path))
    return changes


def staged_changes() -> list[GitChange]:
    if not inside_git_worktree():
        return []
    output = git_capture("diff", "--cached", "--name-status", "-z")
    return [change for change in parse_name_status_z(output) if is_review_relevant(change.path)]


def staged_paths() -> list[str]:
    return sorted({change.path for change in staged_changes()})


def unstaged_paths() -> list[str]:
    if not inside_git_worktree():
        return []
    modified = split_z(git_capture("diff", "--name-only", "-z"))
    untracked = split_z(git_capture("ls-files", "--others", "--exclude-standard", "-z"))
    paths = {normalize_git_path(path) for path in [*modified, *untracked]}
    return sorted(path for path in paths if is_review_relevant(path))


def staged_files_hash(changes: list[GitChange]) -> str:
    digest = hashlib.sha256()
    for change in sorted(changes, key=lambda item: (item.path, item.status, item.old_path)):
        digest.update(change.status.encode("utf-8"))
        digest.update(b"\0")
        digest.update(change.path.encode("utf-8"))
        digest.update(b"\0")
        if change.old_path:
            digest.update(change.old_path.encode("utf-8"))
        digest.update(b"\0")
        if change.status == "D":
            digest.update(b"<deleted>")
        else:
            digest.update(git_bytes("show", f":{change.path}"))
        digest.update(b"\0")
    return digest.hexdigest()


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_review_pass() -> tuple[bool, str, dict[str, object] | None]:
    if not REVIEW_PASS.exists():
        return False, f"missing {rel(REVIEW_PASS)}", None
    try:
        data = json.loads(REVIEW_PASS.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        return False, f"invalid JSON in {rel(REVIEW_PASS)}: {exc}", None
    if not isinstance(data, dict):
        return False, f"{rel(REVIEW_PASS)} must contain a JSON object", None
    return True, "loaded", data


def validate_review_pass(expected_hash: str, expected_scope: str) -> tuple[bool, str]:
    ok, reason, data = load_review_pass()
    if not ok or data is None:
        return False, reason
    if data.get("schema_version") != REVIEW_PASS_SCHEMA_VERSION:
        return False, f"schema_version is not {REVIEW_PASS_SCHEMA_VERSION}; regenerate review-pass"
    actual_scope = str(data.get("hash_scope", "worktree"))
    if actual_scope != expected_scope:
        return False, f"hash_scope is {actual_scope}; expected {expected_scope}"
    actual_hash = str(data.get("changed_files_hash", ""))
    if actual_hash != expected_hash:
        return False, f"changed_files_hash mismatch; expected {expected_hash}"
    if str(data.get("stage1", "")).upper() != "PASS":
        return False, "stage1 is not PASS"
    if str(data.get("stage2", "")).upper() != "PASS":
        return False, "stage2 is not PASS"
    if not data.get("reviewer"):
        return False, "reviewer is missing"
    if not data.get("timestamp"):
        return False, "timestamp is missing"
    report_path_value = data.get("review_report_path")
    if not isinstance(report_path_value, str) or not report_path_value.strip():
        return False, "review_report_path is missing"
    report_path, normalized_report_path, path_error = repo_path(report_path_value)
    if path_error or report_path is None:
        return False, f"review_report_path invalid: {path_error}"
    if not report_path.is_file():
        return False, f"review report is missing: {normalized_report_path}"
    expected_report_hash = file_sha256(report_path)
    actual_report_hash = str(data.get("review_report_hash", ""))
    if actual_report_hash != expected_report_hash:
        return False, f"review_report_hash mismatch; expected {expected_report_hash}"
    verification_commands = data.get("verification_commands")
    if not isinstance(verification_commands, list) or not verification_commands:
        return False, "verification_commands must be a non-empty list"
    if not all(isinstance(command, str) and command.strip() for command in verification_commands):
        return False, "verification_commands must contain only non-empty strings"
    return True, "review pass is valid"


def print_review_block(reason: str, paths: list[str], *, gate: str, changed_hash: str = "") -> None:
    print(f"{gate} 已拦截：存在待审查变更，但没有有效的双 PASS review 记录。")
    print(f"原因：{reason}")
    if changed_hash:
        print(f"当前 changed_files_hash：{changed_hash}")
    print("待审查路径：")
    for path in paths:
        print(f"- {path}")


def print_unstaged_block(paths: list[str], *, gate: str) -> None:
    print(f"{gate} 已拦截：存在未 staged 的待审查变更。")
    print("请先 stage 这些变更并重新生成 staged review-pass，或 stash/移除它们。")
    print("未 staged / untracked 路径：")
    for path in paths:
        print(f"- {path}")


def enforce_review_pass_before_commit() -> None:
    unstaged = unstaged_paths()
    if unstaged:
        print_unstaged_block(unstaged, gate="提交门禁")
        raise SystemExit(1)
    staged = staged_changes()
    if not staged:
        return
    staged_hash = staged_files_hash(staged)
    ok, reason = validate_review_pass(staged_hash, "staged")
    if ok:
        return
    print_review_block(reason, staged_paths(), gate="提交门禁", changed_hash=staged_hash)
    raise SystemExit(1)


def stop_gate(_: argparse.Namespace) -> int:
    unstaged = unstaged_paths()
    if unstaged:
        print_unstaged_block(unstaged, gate="停止门禁")
        return 1
    staged = staged_changes()
    if staged:
        staged_hash = staged_files_hash(staged)
        ok, reason = validate_review_pass(staged_hash, "staged")
        if ok:
            return 0
        print_review_block(reason, staged_paths(), gate="停止门禁", changed_hash=staged_hash)
        return 1
    if REVIEW_FLAG.exists():
        print(
            "停止门禁已拦截：存在遗留 review-needed 标记。"
            f"请确认审查状态后移除 {rel(REVIEW_FLAG)}。"
        )
        return 1
    return 0


def mark_review_needed(args: argparse.Namespace) -> int:
    relevant = review_relevant_paths()
    if not relevant:
        print("mark-review-needed: no review-relevant file changes detected.")
        return 0
    message = [f"review-required {now_iso()}", "paths:"]
    message.extend(f"- {path}" for path in relevant)
    staged = staged_changes()
    unstaged = unstaged_paths()
    if args.dry_run:
        print("\n".join(message))
        if staged:
            print(f"hash_scope: staged")
            print(f"changed_files_hash: {staged_files_hash(staged)}")
        if unstaged:
            print("unstaged_or_untracked_paths:")
            for path in unstaged:
                print(f"- {path}")
        return 0
    REVIEW_FLAG.parent.mkdir(parents=True, exist_ok=True)
    REVIEW_FLAG.write_text("\n".join(message) + "\n", encoding="utf-8")
    if REVIEW_PASS.exists():
        REVIEW_PASS.unlink()
    print(f"mark-review-needed: wrote {rel(REVIEW_FLAG)} for {len(relevant)} changed path(s).")
    return 0


def review_status(_: argparse.Namespace) -> int:
    staged = staged_changes()
    unstaged = unstaged_paths()
    if not staged and not unstaged:
        print("review-status: no review-relevant changes.")
        if REVIEW_FLAG.exists() or REVIEW_PASS.exists():
            print("review-status: stale local review state exists; run clear-review-state to remove it.")
        return 0
    if staged:
        staged_hash = staged_files_hash(staged)
        print("hash_scope: staged")
        print(f"changed_files_hash: {staged_hash}")
        print("staged review-relevant paths:")
        for path in staged_paths():
            print(f"- {path}")
        ok, reason = validate_review_pass(staged_hash, "staged")
        print(f"review-pass: {'valid' if ok else 'invalid'} ({reason})")
        print("record-review-pass example:")
        print(
            "python .codex/hooks/harness_hooks.py record-review-pass "
            "--report .codex/reviews/<review>.md --reviewer code-reviewer "
            "--verification \"python .codex/scripts/validate_harness.py\""
        )
    if unstaged:
        print("unstaged_or_untracked review-relevant paths:")
        for path in unstaged:
            print(f"- {path}")
        print("review-pass: not checked until these paths are staged or removed.")
    return 0


def clear_review_state(_: argparse.Namespace | None = None) -> int:
    removed: list[str] = []
    for path in (REVIEW_FLAG, REVIEW_PASS):
        if path.exists():
            path.unlink()
            removed.append(rel(path))
    if removed:
        print("clear-review-state: removed " + ", ".join(removed))
    else:
        print("clear-review-state: no local review state to remove.")
    return 0


def clear_review_state_if_clean() -> None:
    if review_relevant_paths() or staged_changes() or unstaged_paths():
        return
    for path in (REVIEW_FLAG, REVIEW_PASS):
        if path.exists():
            path.unlink()


def record_review_pass(args: argparse.Namespace) -> int:
    unstaged = unstaged_paths()
    if unstaged:
        print_unstaged_block(unstaged, gate="record-review-pass")
        return 1
    staged = staged_changes()
    if not staged:
        print("record-review-pass: no staged review-relevant changes.")
        return 1
    report_path, normalized_report_path, path_error = repo_path(args.report)
    if path_error or report_path is None:
        print(f"record-review-pass: invalid report path: {path_error}")
        return 1
    if not report_path.is_file():
        print(f"record-review-pass: report file does not exist: {normalized_report_path}")
        return 1
    verification_commands = [command.strip() for command in args.verification if command.strip()]
    if not verification_commands:
        print("record-review-pass: at least one non-empty --verification command is required.")
        return 1
    reviewer = args.reviewer.strip()
    if not reviewer:
        print("record-review-pass: --reviewer must be non-empty.")
        return 1
    data = {
        "schema_version": REVIEW_PASS_SCHEMA_VERSION,
        "hash_scope": "staged",
        "changed_files_hash": staged_files_hash(staged),
        "stage1": "PASS",
        "stage2": "PASS",
        "reviewer": reviewer,
        "timestamp": now_iso(),
        "review_report_path": normalized_report_path,
        "review_report_hash": file_sha256(report_path),
        "verification_commands": verification_commands,
    }
    REVIEW_PASS.parent.mkdir(parents=True, exist_ok=True)
    REVIEW_PASS.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if REVIEW_FLAG.exists():
        REVIEW_FLAG.unlink()
    print(f"record-review-pass: wrote {rel(REVIEW_PASS)} for staged hash {data['changed_files_hash']}.")
    return 0


def read_prompt(args: argparse.Namespace) -> str:
    if args.prompt is not None:
        return args.prompt
    prompt = os.environ.get("CODEX_USER_PROMPT")
    if prompt:
        return prompt
    if not sys.stdin.isatty():
        return sys.stdin.read()
    return ""


def detect_feedback_signal(args: argparse.Namespace) -> int:
    prompt = read_prompt(args)
    match = FEEDBACK_RE.search(prompt) if prompt else None
    if not prompt or not match:
        return 0
    LOCAL_SIGNAL_QUEUE.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "timestamp": now_iso(),
        "source": "user-prompt",
        "signal_id": secrets.token_hex(16),
        "signal_type": "correction",
        "matched_signal": match.group(0),
        "summary": "Correction signal detected; raw prompt omitted by default.",
        "prompt_length": len(prompt),
        "raw_prompt_stored": False,
        "status": "pending",
    }
    if os.environ.get("CODEX_STORE_RAW_SIGNALS") == "1":
        record["text"] = prompt
        record["raw_prompt_stored"] = True
    if args.dry_run:
        print(json.dumps(record, ensure_ascii=False))
        return 0
    with LOCAL_SIGNAL_QUEUE.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(f"detect-feedback-signal: appended local signal to {rel(LOCAL_SIGNAL_QUEUE)}.")
    return 0


def count_lines(path: Path) -> int:
    if not path.exists() or path.stat().st_size == 0:
        return 0
    return sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())


def document_status(path: Path) -> str:
    if not path.exists():
        return "missing"
    text = path.read_text(encoding="utf-8").strip()
    status_lines = [
        line.strip()
        for line in text.splitlines()
        if line.strip().lower().startswith("status:") or line.strip().startswith("状态：")
    ]
    normalized = "\n".join(status_lines).lower()
    if not text or "空白" in normalized or "blank" in normalized:
        return "blank"
    if "draft" in normalized or "草稿" in normalized:
        return "draft"
    if "accepted" in normalized or "已接受" in normalized:
        return "accepted"
    return "present"


def document_has_content(state: str) -> bool:
    return state not in {"missing", "blank"}


def print_project_status() -> None:
    docs = {
        "Product-Spec.md": document_status(ROOT / "Product-Spec.md"),
        "Design-Brief.md": document_status(ROOT / "Design-Brief.md"),
        "DEV-PLAN.md": document_status(ROOT / "DEV-PLAN.md"),
    }
    tracked_files = 0
    if inside_git_worktree():
        tracked_files = len([line for line in git_capture("ls-files").splitlines() if line])
    summary = ", ".join(f"{name}={state}" for name, state in docs.items())
    print(f"项目状态检测：{summary}; tracked_files={tracked_files}.")
    if not document_has_content(docs["Product-Spec.md"]):
        print("项目状态提示：需求文档缺失或仍为空白，优先使用 product-spec-builder。")
    elif docs["Product-Spec.md"] == "draft":
        print("项目状态提示：需求文档仍为草稿，进入实现前应先接受或明确假设。")
    elif not document_has_content(docs["DEV-PLAN.md"]):
        print("项目状态提示：开发计划缺失或仍为空白，需求接受后使用 dev-planner。")


def check_evolution(_: argparse.Namespace) -> int:
    print_project_status()
    local_count = count_lines(LOCAL_SIGNAL_QUEUE)
    legacy_count = count_lines(LEGACY_SIGNAL_QUEUE)
    if local_count:
        print(
            f"进化检查：本地队列有 {local_count} 条待处理信号。"
            "开始重要工作前，请使用 evolution-runner 和 evolution-engine 消化。"
        )
    if legacy_count:
        print(
            f"进化检查：tracked 队列有 {legacy_count} 条待处理信号。"
            "请迁移或清理，避免把原始反馈提交进 Git 历史。"
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run Agent Harness hook actions.")
    subparsers = parser.add_subparsers(dest="hook", required=True)

    pre = subparsers.add_parser("pre-tool-shell")
    pre.add_argument("command", nargs="*")
    pre.add_argument("--force-clear-ports", action="store_true")
    pre.set_defaults(func=pre_tool_shell)

    subparsers.add_parser("auto-push").set_defaults(func=auto_push)
    subparsers.add_parser("stop-gate").set_defaults(func=stop_gate)
    subparsers.add_parser("review-status").set_defaults(func=review_status)
    subparsers.add_parser("clear-review-state").set_defaults(func=clear_review_state)

    record = subparsers.add_parser("record-review-pass")
    record.add_argument("--report", required=True)
    record.add_argument("--reviewer", required=True)
    record.add_argument("--verification", action="append", required=True)
    record.set_defaults(func=record_review_pass)

    mark = subparsers.add_parser("mark-review-needed")
    mark.add_argument("--dry-run", action="store_true")
    mark.set_defaults(func=mark_review_needed)

    feedback = subparsers.add_parser("detect-feedback-signal")
    feedback.add_argument("--prompt")
    feedback.add_argument("--dry-run", action="store_true")
    feedback.set_defaults(func=detect_feedback_signal)

    subparsers.add_parser("check-evolution").set_defaults(func=check_evolution)
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
