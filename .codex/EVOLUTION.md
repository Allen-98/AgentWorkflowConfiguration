# 进化引擎规则

Harness 只能通过用户批准的建议进化，不能静默改规则。

## 输入

- `.codex/evolution/signals.local.jsonl`：从用户反馈或 agent 自我报告中捕捉到的本地纠正信号。默认只保存脱敏元数据；只有显式设置 `CODEX_STORE_RAW_SIGNALS=1` 时才可能包含原文反馈。该文件不应提交。
- `.codex/evolution/signals.jsonl`：兼容旧队列或脱敏样例，提交前必须确认不含私密原文。
- 当前规则文件：`AGENTS.md`、`.agents/skills/*/SKILL.md`、`.codex/hooks.json`、`.codex/agents/*.toml`。

## 输出

- `.codex/evolution/proposals.md`：待用户拍板的建议，按新增规则、编辑规则、退休规则或新 skill 候选分组。

## 判断规则

- 只有当信号描述了可复用的失败模式，而不是一次性偏好时，才建议升级。
- 优先编辑或退休已有规则；确实不够时再新增规则。
- Skill 正文保持精炼。重型参考资料只在需要时放入 `references/`。
- 通用经验可以进入 Harness 规则。项目专属偏好应进入项目文档或用户记忆，不进入本框架。
- 每条建议都必须得到用户批准后才能执行。
- 如果用户拒绝某条建议，删除该建议和已消费的信号，除非用户要求保留。

## 建议格式

```markdown
## Proposal <id>: <简短标题>

Type: add | edit | retire | new-skill
Target: <文件或 skill>
Signal evidence:
- <信号摘要或脱敏元数据；不要粘贴私密原文>

Suggested change:
- <具体规则改动>

Why this helps:
- <它能防止的失败，或能减少的规则重量>

Approval: pending
```
