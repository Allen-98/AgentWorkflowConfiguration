# AgentWorkflowConfiguration

这是一个本地 Agent Harness 5.0 配置仓库，用于规范 Codex/AI coding agent 的工作流。它不是业务应用项目，而是可复制到业务项目中的规则、技能、门禁和审查框架。

本仓库保持技术栈中立：默认只定义通用 AI 开发流程、审查闭环和安全边界。Unity、Web、后端、数据工程等具体项目的构建、测试、文件类型和发布规则，应在迁移到对应业务项目后再补充。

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
6. 双 PASS 后用 review pass 记录 staged 变更 hash。
7. 需要发布时用 `release-builder` 做 artifact 和隐私审计。

模板里的空白产品文档只用于新需求。复现缺陷、审查补丁或维护配置时，直接依据任务和现有证据工作。全局与项目 skill 同名时，按本仓库注册表读取项目文件。

## 可选的设计工具

模板默认不注册 MCP 服务。若需要连接设计工具，在受信任项目的 `.codex/config.toml` 中按注释示例填写实际服务地址。先保持停用，用 `codex mcp list` 检查名称与状态，确认来源和权限后再启用。密钥留在本地环境。连接后检查本次任务需要的读写能力，只有能打开并核对目标产物时才报告交付。

已有可读的设计稿或截图时，可以直接用于实现和验收。没有可用写入工具时，用 `Design-Brief.md` 记录页面与状态。若用户要求交付可编辑源稿，单列尚未完成的部分。

## 验证

`.codex/hooks.json` 直接调用 `python`，因此本地 Codex hook 环境必须保证 `python` 命令可用，并指向 Python 3.8+。验证器会检查该命令能否实际编译 hook runner；hook runner 内部会继续使用当前解释器运行验证脚本。

本仓库应在提交前运行：

```powershell
python .codex\scripts\validate_harness.py
python -m py_compile .codex\hooks\harness_hooks.py .codex\scripts\validate_harness.py .codex\scripts\test_harness_hooks.py .agents\skills\skill-builder\scripts\generate_openai_yaml.py .agents\skills\skill-builder\scripts\init_skill.py .agents\skills\skill-builder\scripts\quick_validate.py
python .codex\scripts\test_harness_hooks.py
python .codex\hooks\harness_hooks.py pre-tool-shell "git commit -m test"
```

CI 会运行同等的结构检查、Python 语法检查、shell wrapper 语法检查和 hook runner smoke test。

## Review Gate

`mark-review-needed` 会根据 Git diff 找出需要审查的文件。为了保持框架通用，默认所有 Git 可见变更都需要审查；具体项目如果有生成物或特定文件要排除，应在迁移项目中显式调整。

提交门禁采用 staged-only 策略：review pass 证明的是即将进入 commit 的 staged/index 内容。提交前如果存在未 staged 或 untracked 的待审查变更，hook 会阻止提交，要求先 stage、stash 或移除这些变更。

```powershell
git add <paths>
python .codex\hooks\harness_hooks.py mark-review-needed --dry-run
python .codex\hooks\harness_hooks.py review-status
```

审查双 PASS 后，在本地创建 `.codex/review-pass.json`：

推荐使用命令生成，避免手写 JSON：

```powershell
python .codex\hooks\harness_hooks.py record-review-pass --report .codex\reviews\2026-06-21-review.md --reviewer code-reviewer --verification "python .codex\scripts\validate_harness.py"
```

`review_report_path` 指向本地审查报告，建议放在已忽略的 `.codex/reviews/` 下。v2 schema 如下：

```json
{
  "schema_version": 2,
  "hash_scope": "staged",
  "changed_files_hash": "<review-status 输出的 hash>",
  "stage1": "PASS",
  "stage2": "PASS",
  "reviewer": "code-reviewer",
  "timestamp": "2026-06-21T00:00:00Z",
  "review_report_path": ".codex/reviews/2026-06-21-review.md",
  "review_report_hash": "<审查报告 SHA-256>",
  "verification_commands": [
    "python .codex/scripts/validate_harness.py"
  ]
}
```

`.codex/review-pass.json` 和 `.codex/reviews/` 是本地门禁证据，已被 `.gitignore` 忽略，不提交。

`Stop` 和 `git commit` 前都会校验当前变更 hash 是否匹配该 review pass。这个机制是 Codex hook 层门禁；团队级强约束仍应结合 Git pre-commit、CI required check 或分支保护。

提交成功后，post-commit hook 会在工作区没有待审查变更时自动清理本地 `.codex/review-needed` 和 `.codex/review-pass.json`。也可以手动运行：

```powershell
python .codex\hooks\harness_hooks.py clear-review-state
```

## Auto Push

自动 push 默认关闭。只有设置环境变量后才会推送非保护分支：

```powershell
$env:CODEX_AUTO_PUSH = "1"
```

`main`、`master`、`release`、`production` 和未知分支仍会被跳过。

## 隐私

纠偏信号写入 `.codex/evolution/signals.local.jsonl`，该文件已被忽略，不提交。默认只保存随机 `signal_id`、信号类型、匹配词和长度，不保存完整 prompt，也不保存 prompt hash。只有显式设置 `CODEX_STORE_RAW_SIGNALS=1` 时，才会把原始 prompt 写入本地队列。

不要在客户项目、公司机密项目或含凭据的会话中启用 `CODEX_STORE_RAW_SIGNALS=1`。

`.codex/evolution/signals.jsonl` 只用于兼容旧队列或脱敏样例，必须保持空白或确认无私密原文。

## 迁移到业务项目

复制以下内容到目标项目：

- `AGENTS.md`
- `.agents/skills/`
- `.codex/`
- `.gitattributes`
- `.gitignore` 中与 `.codex`、缓存、环境变量相关的规则

迁移后先运行 `python .codex\scripts\validate_harness.py`，再根据业务技术栈补充构建、测试、文件排除和发布命令。
