# macmini 可用模型清单（用户动态维护）

2026-12-01 用户立：

> macmini 上面能够使用的模型设置两个名单：一个是无需用户授权即可使用的默认模型名单，
> 另外一个是需要用户授权才可以使用的模型名单。

原来的结构（`models` 可用清单 + `fallback` 自动兜底）同日改为两档：
**默认名单全没额度时不再自动切到付费模型**，改为停下来向用户汇报，由用户决定是否授权用授权名单里的模型。

## 清单在哪

`allowlist.json`（本目录）。守卫 `~/.pi/agent/extensions/macmini-model-guard.ts`
**每次调用时实时读取**，所以改完不用重启会话、也不用改代码。

当前两档：

| 档位 | 完整模型名 | 说明 |
|---|---|---|
| 默认（无需授权） | `magpie/auto/hy4flash` | Hy4 flash（auto 路由组），2026-12-01 用户指定 |
| 默认（无需授权） | `magpie/auto/hy4flash-free` | Hy4 flash 免费通道，2026-12-01 用户追加指定；pi 默认模型用它 |
| 默认（无需授权） | `magpie/auto/hy4std` | Hy4 标准计费通道，2026-11-13 用户授权、2026-12-01 放入默认名单 |
| 默认（无需授权） | `magpie/auto/glm-5.4` | GLM-5.4，2026-12-01 用户指定 |
| 默认（无需授权） | `magpie/auto/glm-5.3` | GLM-5.3，2026-12-01 用户指定 |
| 授权（需用户同意） | `tokenplus/deepseek/deepseek-v4.1-flash-1017` | TokenPlus 固定快照，思考等级固定 `max` |

## 授权名单怎么用

授权名单里的模型**不会被自动选中**——`pick.py` 只从默认名单里挑。要用它必须满足两点：

1. 用户当轮明确同意（AI 不得自行决定）；
2. 启动命令末尾加 `# AI_AUTHORIZED_MODEL`，并带 `--thinking max`（或写成 `--model …:max`）。

两档之外的模型即使在命令里加了 `# AI_AUTHORIZED_MODEL` 也会被拦——先把模型加进某个名单再说。

## 2026-12-01 变更（从单清单 + 兜底改为两档）

- **`models` → `defaultModels`**：用户点名的 hy4flash / hy4std / glm-5.4 / glm-5.3 四项，同日用户又追加 `hy4flash-free`，共 5 项。
- **`fallback` → `authorizedModels`**：tokenplus 固定快照进来，`thinking: max` 保留。
- **取消自动兜底**：以前默认名单全没额度会自动走 tokenplus，现在不自动切了；`pick.py` 会给出「停下来向用户汇报」的结论。
- **hy4free 改名**：magpie 0.1.5255 把 `hy4free` 改名为 `hy4flash-free`，用户点名的是 `hy4flash`，登记为 `magpie/auto/hy4flash`。
- **默认模型同步**：`settings.json` 的默认模型保持 `auto/hy4flash-free`（它已在默认名单里，不带 `--model` 的启动不会被守卫拦）。

## 选模型：pick.py

```bash
python3 ~/.pi/agent/patch/macmini-models/pick.py          # 看两档额度 + 本次该用哪个
python3 ~/.pi/agent/patch/macmini-models/pick.py --json   # 机器可读
python3 ~/.pi/agent/patch/macmini-models/pick.py --check-model <模型>   # 排查用：默认名单 exit 0
```

输出会分两段打印默认名单与授权名单的额度，末尾给出本次该用的模型（只来自默认名单）：

```
👉 本次用：magpie/auto/hy4flash
   原因：默认名单内还有可用额度
   启动：pi -n <名字> --model magpie/auto/hy4flash
```

额度结果带 45 秒磁盘缓存（`/tmp/pi-macmini-models-cache.json`），避免守卫与 AI 同时调用时重复请求。

## 怎么改

直接编辑 `allowlist.json`：

- `defaultModels` / `authorizedModels` 都是数组，字段 `{ "model": "provider/model", "display": "给人看的名字", "thinking": "max（可选）", "note": "备注（可选）" }`；
- `model` 必须写 pi 里能直接用的**完整名**（provider/model，与 `--model` 后面的值一字不差）；
- `thinking` 只在授权名单里有用：写了就要求放行时命令带该思考等级。

改完跑一次校验：

```bash
python3 ~/.pi/agent/patch/macmini-models/check.py          # 只校验格式
python3 ~/.pi/agent/patch/macmini-models/check.py --ping   # 在 macmini 上逐个实测
```

## 守卫怎么用它

- 默认名单里的模型 → 放行，不需要任何标记；
- 授权名单里的模型 → 不带 `# AI_AUTHORIZED_MODEL` 就拦下（提示先取得用户同意）；
- 两档之外的模型 → 一律拦下，带标记也不放行；
- 命令不带 `--model` → 取 `settings.json` 的默认 provider/model，不在默认名单里就拦；
- 名单缺失 / 解析失败 → 保守拦截并提示修清单；
- 逃生标记：`# AI_AUTHORIZED_MODEL`（仅限用户当轮明确同意用授权名单里的模型，AI 不得自行添加）。

## 与隧道的关系

默认名单里的 magpie 模型要经过 `patch/magpie-tunnel/` 的常驻 SSH 反向隧道才能从 macmini
访问到本机 magpie。默认名单集体不可用时，先查隧道（`install.sh --status`）再向用户
汇报原因，不要自行换模型顶替。
