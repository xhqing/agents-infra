# magpie 模型额度标注（magpie-quota）

在 pi 里选 magpie 模型时，直接看到「这个模型的额度还剩多少、是不是已经耗尽」，免得切到一个没额度的模型白等一次请求。

## 为什么不用内置 `/model`

pi 的模型选择器每行只渲染 `model.id [provider]`，配置里的 `name` 只在底部「Model Name」详情行显示；内置交互命令也不允许扩展覆盖（同名扩展命令会被跳过）。所以只能另开一个带标注的选择器。

## 怎么用

| 命令 | 作用 |
|---|---|
| `/mq` | 打开带额度标注的 magpie 模型选择器：`✅` 与 `🆓`（免费，不扣 credits）可用排在前面、`❔` 无额度信息居中、`⛔` 已耗尽排最后；直接输入文字即过滤，回车切换、`esc` 取消 |
| `/mq 关键词` | 打开时预填过滤词（例如 `/mq hy4`） |
| `/mq list` | 不开选择器，只打印各上游 provider 的额度摘要 |

另外，footer 状态行不再显示额度（2026-12-04 用户要求取消：底部常驻提示没意义）。要查额度用 `/mq`（选择器行内）或 `/mq list`（各 provider 明细）。

## 数据来源

| 端点 | 用途 |
|---|---|
| `GET /v1/magpie/quotas` | 每个上游 provider 的额度窗口（`used` / `remaining` / `limit` / `resetsAt`）与最近命中标记（`last` / `lastServedAt`） |
| `GET /v1/models` | 模型的 `owned_by`、`pricing`（是否免费）、是否路由组 |
| 模型请求的响应头 | `X-Magpie-Provider`：这次请求实际落在哪个上游（`after_provider_response` 事件，不用额外发请求） |

baseUrl 取 `~/.pi/agent/models.json` 的 `providers.magpie.baseUrl`（`…:3425/v1`，脚本会去掉尾部 `/v1` 再拼管理端点），也可用环境变量 `MAGPIE_BASE_URL` 覆盖，默认 `http://127.0.0.1:3425`。magpie 只跑在本机，macmini 通过 SSH 反向隧道映射同一地址，所以两端用同一个地址。

## 判定口径（按实测数据字段定的）

- **归属看实际命中的上游，不看 `owned_by`**：`auto/*` 是路由组，`owned_by` 只是静态标签、不随实际路由变，实际由 magpie 落到任一上游，额度耗尽时还会切换（2026-12-04 实测 `auto/glm-5.4` 先走 workbuddy-ai，耗尽后切到 workbuddy）。归属按可信度取三级：① 本会话该模型最近一次成功响应的 `X-Magpie-Provider`；② 还没请求过的路由组，取 quotas 里 `last=true` 的上游推测（须提供同族模型、命中在 10 分钟内，标 `≈`）；③ 其余退回 `owned_by`。
- **剩余比例 = `remaining` / (`used` + `remaining`)**：`limit` 字段不可靠——实测 trae-cn 的 `remaining` 与 `limit` 对不上，而 `used + remaining` 恒等于 100（百分比口径），所以只用这两个字段。
- **带 `limit` 的窗口显示绝对值**（如「剩 154.89/160」），没有 `limit` 才显示百分比（保留一位小数）。整数百分比太粗：500 额度的计划用掉 2.5 之前都显示 100%，看不出变化。
- **`aside=true` 的窗口是拆分项**（workbuddy-ai 的 Credits / Extra credits 是 Total credits 的组成部分）：有非 aside 窗口时只在非 aside 窗口里取最紧的一个。
- **多窗口取最紧的那个**：一个 provider 可能有多个额度窗口（codearts 有三个积分包），只有**全部**窗口剩余 ≤ 0 才算「耗尽」，否则按剩余最少的窗口提示。
- **`pricing` 全为 0 的模型免费**：标 `🆓 免费 · 不扣 credits`，不显示额度。
- **没有窗口的 provider 按「无额度信息」处理**（opencode-zen-free、cline 这类），归入可用一类、排在中间，不误判成耗尽。
- **接口不通**：显示 `❔ 额度接口无响应`（免费模型不受影响，仍标 `🆓`），不会拿旧数据冒充正常。

## 局限

- 额度是 magpie 的读取值（响应里带 `readAt`），不是每次请求实时结算，可能滞后于最后一次调用。
- `≈` 只是推测：只在该模型还没发过请求时出现，第一次请求后以响应头为准；多个会话共用同一个 magpie 时，推测依据的「最近命中」可能来自别的会话。
- 只能覆盖 magpie 路由器后面挂的上游额度；pi 里其它 provider（anthropic / deepseek 等）不在此列。
