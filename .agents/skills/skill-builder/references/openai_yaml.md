# openai.yaml 字段（完整示例 + 说明）

`agents/openai.yaml` 是扩展的、产品特定的配置，供机器/harness 读取，而不是给 agent 读取。其它产品特定配置也可以放在 `agents/` 文件夹中。

## 完整示例

```yaml
interface:
  display_name: "可选的用户可见名称"
  short_description: "可选的用户可见说明"
  icon_small: "./assets/small-400px.png"
  icon_large: "./assets/large-logo.svg"
  brand_color: "#3B82F6"
  default_prompt: "调用该 skill 时使用的可选前置 prompt"

dependencies:
  tools:
    - type: "mcp"
      value: "github"
      description: "GitHub MCP 服务器"
      transport: "streamable_http"
      url: "https://api.githubcopilot.com/mcp/"

policy:
  allow_implicit_invocation: true
```

## 字段说明与约束

顶层约束：

- 所有字符串值都要加引号。
- key 不要加引号。
- 对于 `interface.default_prompt`：根据 skill 生成一个有帮助、简短（通常 1 句话）的示例起始 prompt。它必须明确提到该 skill，格式为 `$skill-name`（例如：“使用 $skill-name-here 起草一份简洁的周状态更新。”）。

- `interface.display_name`：显示在 UI skill 列表和 chip 中、面向人的标题。
- `interface.short_description`：面向人的短 UI 说明（25-64 个字符），便于快速浏览。
- `interface.icon_small`：小图标资产路径（相对于 skill 目录）。默认放在 `./assets/`，图标也应放在该 skill 的 `assets/` 文件夹。
- `interface.icon_large`：较大 logo 资产路径（相对于 skill 目录）。默认放在 `./assets/`，图标也应放在该 skill 的 `assets/` 文件夹。
- `interface.brand_color`：用于 UI 强调（例如 badge）的十六进制颜色。
- `interface.default_prompt`：调用该 skill 时插入的默认 prompt 片段。
- `dependencies.tools[].type`：依赖类别。目前只支持 `mcp`。
- `dependencies.tools[].value`：工具或依赖的标识符。
- `dependencies.tools[].description`：依赖的人类可读说明。
- `dependencies.tools[].transport`：当 `type` 为 `mcp` 时的连接类型。
- `dependencies.tools[].url`：当 `type` 为 `mcp` 时的 MCP server URL。
- `policy.allow_implicit_invocation`：为 false 时，该 skill 默认不会注入模型上下文，但仍可通过 `$skill` 显式调用。默认值为 true。
