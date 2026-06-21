#!/usr/bin/env python3
"""Validate the local Agent Harness repository."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SKILLS_DIR = ROOT / ".agents" / "skills"
HOOKS_JSON = ROOT / ".codex" / "hooks.json"
FRONTMATTER_KEYS = {"name", "description"}
OPENAI_SHORT_MIN = 25
OPENAI_SHORT_MAX = 64


class Validation:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def error(self, message: str) -> None:
        self.errors.append(message)

    def warn(self, message: str) -> None:
        self.warnings.append(message)


def rel(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        return str(path).replace("\\", "/")


def parse_frontmatter(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    match = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not match:
        raise ValueError("missing or invalid frontmatter fence")
    result: dict[str, str] = {}
    for index, line in enumerate(match.group(1).splitlines(), 1):
        if not line.strip():
            continue
        if ":" not in line:
            raise ValueError(f"bad frontmatter line {index}: {line}")
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if not key or not value:
            raise ValueError(f"empty frontmatter key/value on line {index}")
        result[key] = value
    return result


def parse_simple_yaml(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    stack: list[str] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        key_part = raw.strip()
        if ":" not in key_part:
            continue
        key, value = key_part.split(":", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        level = indent // 2
        stack = stack[:level]
        stack.append(key)
        if value:
            values[".".join(stack)] = value
    return values


def git_check_ignore(path: str) -> bool:
    result = subprocess.run(
        ["git", "check-ignore", "-q", "--", path],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    return result.returncode == 0


def git_tracked_files() -> list[Path]:
    result = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if result.returncode != 0:
        return []
    files: list[Path] = []
    for item in result.stdout.split(b"\0"):
        if item:
            files.append(ROOT / item.decode("utf-8", errors="replace"))
    return files


def validate_required_files(v: Validation) -> None:
    required = [
        "AGENTS.md",
        ".codex/config.toml",
        ".codex/EVOLUTION.md",
        ".codex/hooks.json",
        ".codex/hooks/harness_hooks.py",
        ".codex/scripts/test_harness_hooks.py",
        ".codex/agents/code-reviewer.toml",
        ".codex/agents/evolution-runner.toml",
        "README.md",
        ".github/workflows/validate.yml",
    ]
    for item in required:
        if not (ROOT / item).exists():
            v.error(f"missing required file: {item}")


def validate_skills(v: Validation) -> None:
    if not SKILLS_DIR.exists():
        v.error("missing .agents/skills directory")
        return
    ag_text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    registry = set()
    in_registry = False
    for line in ag_text.splitlines():
        if line.startswith("## 本地 Skill 注册表"):
            in_registry = True
            continue
        if in_registry and line.startswith("## "):
            break
        if in_registry:
            match = re.match(r"- `([^`]+)`", line)
            if match:
                registry.add(match.group(1))

    dirs = {path.name for path in SKILLS_DIR.iterdir() if path.is_dir()}
    for name in sorted(registry - dirs):
        v.error(f"AGENTS.md registers missing skill: {name}")
    for name in sorted(dirs - registry):
        v.warn(f"skill exists but is not registered in AGENTS.md: {name}")

    for skill_dir in sorted(path for path in SKILLS_DIR.iterdir() if path.is_dir()):
        skill_md = skill_dir / "SKILL.md"
        if not skill_md.exists():
            v.error(f"missing SKILL.md: {rel(skill_md)}")
            continue
        try:
            frontmatter = parse_frontmatter(skill_md)
        except ValueError as exc:
            v.error(f"{rel(skill_md)}: {exc}")
            continue
        extra = set(frontmatter) - FRONTMATTER_KEYS
        missing = FRONTMATTER_KEYS - set(frontmatter)
        if extra:
            v.error(f"{rel(skill_md)} has unsupported frontmatter keys: {', '.join(sorted(extra))}")
        if missing:
            v.error(f"{rel(skill_md)} missing frontmatter keys: {', '.join(sorted(missing))}")
        if frontmatter.get("name") != skill_dir.name:
            v.error(f"{rel(skill_md)} name does not match directory: {frontmatter.get('name')} != {skill_dir.name}")
        description = frontmatter.get("description", "")
        if len(description) > 1024:
            v.error(f"{rel(skill_md)} description is too long")


def validate_openai_yaml(v: Validation) -> None:
    for yaml_path in sorted(SKILLS_DIR.glob("*/agents/openai.yaml")):
        data = parse_simple_yaml(yaml_path)
        display_name = data.get("interface.display_name")
        short_description = data.get("interface.short_description")
        if not display_name:
            v.error(f"{rel(yaml_path)} missing interface.display_name")
        if not short_description:
            v.error(f"{rel(yaml_path)} missing interface.short_description")
        elif not (OPENAI_SHORT_MIN <= len(short_description) <= OPENAI_SHORT_MAX):
            v.error(
                f"{rel(yaml_path)} short_description length {len(short_description)} "
                f"is outside {OPENAI_SHORT_MIN}-{OPENAI_SHORT_MAX}"
            )
        for key in ("interface.icon_small", "interface.icon_large"):
            value = data.get(key)
            if value and not (yaml_path.parents[1] / value).exists():
                v.error(f"{rel(yaml_path)} references missing asset: {value}")


def validate_hooks(v: Validation) -> None:
    try:
        hooks = json.loads(HOOKS_JSON.read_text(encoding="utf-8")).get("hooks", [])
    except Exception as exc:
        v.error(f"{rel(HOOKS_JSON)} is not valid JSON: {exc}")
        return
    if len(hooks) != 6:
        v.error(f"{rel(HOOKS_JSON)} should define 6 hooks, found {len(hooks)}")
    for hook in hooks:
        run = hook.get("run", "")
        if not run:
            v.error(f"{rel(HOOKS_JSON)} hook missing run command: {hook}")
            continue
        if "harness_hooks.py" in run:
            continue
        candidate = ROOT / run
        if not candidate.exists():
            v.error(f"{rel(HOOKS_JSON)} references missing hook target: {run}")
    for script in sorted((ROOT / ".codex" / "hooks").glob("*.sh")):
        first = script.read_text(encoding="utf-8").splitlines()[0]
        if not first.startswith("#!"):
            v.error(f"{rel(script)} missing shebang")


def validate_hook_python_command(v: Validation) -> None:
    try:
        result = subprocess.run(
            ["python", "-c", "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        v.error("hooks.json invokes `python`, but `python` is not available as a Python 3 command")
        return
    if result.returncode != 0:
        v.error("hooks.json invokes `python`, but `python` is not available as a Python 3 command")
        return
    version = result.stdout.strip()
    try:
        major, minor = (int(part) for part in version.split(".", 1))
    except ValueError:
        v.error(f"unable to parse `python` version: {version or result.stderr.strip()}")
        return
    if (major, minor) < (3, 8):
        v.error(f"hooks.json requires `python` to point to Python 3.8+, found {version}")
        return
    compile_result = subprocess.run(
        ["python", "-m", "py_compile", ".codex/hooks/harness_hooks.py"],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    if compile_result.returncode != 0:
        v.error(f"`python` cannot compile .codex/hooks/harness_hooks.py: {compile_result.stderr.strip()}")


def validate_agents(v: Validation) -> None:
    for path in sorted((ROOT / ".codex" / "agents").glob("*.toml")):
        text = path.read_text(encoding="utf-8")
        if text.count('"""') % 2:
            v.error(f"{rel(path)} has unbalanced triple quotes")
        for required in ("fresh_context = true", "may_edit = false", "may_commit = false"):
            if required not in text:
                v.error(f"{rel(path)} missing runtime guard: {required}")


def validate_runtime_files(v: Validation) -> None:
    ignored = [
        ".codex/review-needed",
        ".codex/review-pass.json",
        ".codex/reviews/example.md",
        ".codex/evolution/signals.local.jsonl",
        "__pycache__/x.pyc",
    ]
    for path in ignored:
        if not git_check_ignore(path):
            v.error(f"runtime artifact is not ignored: {path}")
    legacy_queue = ROOT / ".codex" / "evolution" / "signals.jsonl"
    if legacy_queue.exists() and legacy_queue.stat().st_size:
        v.error(".codex/evolution/signals.jsonl is tracked compatibility storage and must stay empty or sanitized")


def validate_todo_residue(v: Validation) -> None:
    allowed = {
        ".agents/skills/skill-builder/scripts/init_skill.py",
        ".codex/scripts/validate_harness.py",
    }
    for path in git_tracked_files():
        if not path.is_file():
            continue
        relative = rel(path)
        if relative in allowed:
            continue
        if path.suffix.lower() not in {".md", ".py", ".toml", ".json", ".yaml", ".yml", ".sh"}:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if "TODO" in text or "FIXME" in text:
            v.warn(f"possible TODO/FIXME residue: {relative}")


def run_validation() -> Validation:
    v = Validation()
    validate_required_files(v)
    validate_skills(v)
    validate_openai_yaml(v)
    validate_hooks(v)
    validate_hook_python_command(v)
    validate_agents(v)
    validate_runtime_files(v)
    validate_todo_residue(v)
    return v


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate Agent Harness repository structure.")
    parser.add_argument("--warnings-as-errors", action="store_true")
    args = parser.parse_args()

    result = run_validation()
    for warning in result.warnings:
        print(f"[WARN] {warning}")
    for error in result.errors:
        print(f"[ERROR] {error}")
    if result.errors or (args.warnings_as_errors and result.warnings):
        print(f"Validation failed: {len(result.errors)} error(s), {len(result.warnings)} warning(s).")
        return 1
    print(f"Validation passed: 0 error(s), {len(result.warnings)} warning(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
