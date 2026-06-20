# AgentWorkflowConfiguration

这是一个本地 Agent Harness 5.0 配置仓库，用于规范 Codex/AI coding agent 的工作流。它不是业务应用项目，而是可复制到业务项目中的规则、技能、门禁和审查框架。

## 包含什么

- `AGENTS.md`：主控规则，定义文档优先、证据完成、审查闭环和 Git 纪律。
- `.agents/skills/`：项目本地 skills，覆盖需求、设计、计划、实现、修复、审查、发布和进化。
- `.codex/hooks.json`：Codex hook 入口。
- `.codex/hooks/harness_hooks.py`：跨平台 hook runner，承载 6 个 hook 的确定性逻辑。
- `.codex/agents/`：固定 sub-agent 配置，目前包含 `code-reviewer` 和 `evolution-runner`。
- `.codex/evolution/`：纠偏信号和进化提案工作区。

## 基本流程

1. 用 `product-spec-builder` 生成或更新 `Product-Spec.md`。
2. UI/交互重要时用 `design-brief-builder` 生成 `Design-Brief.md`。
3. 用 `dev-planner` 生成 `DEV-PLAN.md`。
4. 用 `dev-builder` 或 `bug-fixer` 做实现或修复。
5. 代码或配置变更后进入 `code-review` / `code-reviewer` 两阶段审查。
6. 双 PASS 后用 review pass 记录当前变更 hash。
7. 需要发布时用 `release-builder` 做 artifact 和隐私审计。

## 验证

本仓库应在提交前运行：

```powershell
python .codex\scripts\validate_harness.py
python -m py_compile .codex\hooks\harness_hooks.py .codex\scripts\validate_harness.py .agents\skills\skill-builder\scripts\generate_openai_yaml.py .agents\skills\skill-builder\scripts\init_skill.py .agents\skills\skill-builder\scripts\quick_validate.py
python .codex\hooks\harness_hooks.py pre-tool-shell "git commit -m test"
```

CI 会运行同等的结构检查、Python 语法检查和 shell wrapper 语法检查。

## Review Gate

`mark-review-needed` 会根据 Git diff 找出需要审查的文件，并输出 `changed_files_hash`：

```powershell
python .codex\hooks\harness_hooks.py mark-review-needed --dry-run
python .codex\hooks\harness_hooks.py review-status
```

审查双 PASS 后，在本地创建 `.codex/review-pass.json`：

```json
{
  "changed_files_hash": "<review-status 输出的 hash>",
  "stage1": "PASS",
  "stage2": "PASS",
  "reviewer": "code-reviewer",
  "timestamp": "2026-06-20T00:00:00Z"
}
```

`.codex/review-pass.json` 是本地门禁文件，已被 `.gitignore` 忽略，不提交。

## Auto Push

自动 push 默认关闭。只有设置环境变量后才会推送非保护分支：

```powershell
$env:CODEX_AUTO_PUSH = "1"
```

`main`、`master`、`release`、`production` 和未知分支仍会被跳过。

## 隐私

原始纠偏信号写入 `.codex/evolution/signals.local.jsonl`，该文件已被忽略，不提交。`.codex/evolution/signals.jsonl` 只用于兼容旧队列或脱敏样例，必须保持空白或确认无私密原文。

## 迁移到业务项目

复制以下内容到目标项目：

- `AGENTS.md`
- `.agents/skills/`
- `.codex/`
- `.gitattributes`
- `.gitignore` 中与 `.codex`、缓存、环境变量相关的规则

迁移后先运行 `python .codex\scripts\validate_harness.py`，再根据业务技术栈补充构建、测试和发布命令。
