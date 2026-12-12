# MAGI-2 接口与定价

数据抓取于 2026-12-12，来源 `platform.sand.ai/docs/`（get-started、model-pricing、api-reference、ark-generations、errors、credits）。价格会变，长期使用前重新核对。

## 端点

| 用途 | 请求 |
|---|---|
| 原生创建 | `POST https://api.sand.ai/v2/generations` |
| 原生查询 | `GET https://api.sand.ai/v2/generations/{id}` |
| 素材上传 | `POST https://api.sand.ai/v1/assets`（multipart，字段名 `file`） |
| 账户余额 | `GET https://api.sand.ai/v1/balance` |
| Ark 兼容 | base URL `https://api.sand.ai/compatible/ark/api/v3` |
| 认证 | `Authorization: Bearer <API_KEY>`，key 在控制台创建 |

创建成功返回 HTTP 202 与 `{"id":"987654321"}`，用 id 轮询查询接口。

## 价格

| 通道 | 价格 | 适用 |
|---|---|---|
| 实时 API | US$0.08/秒 | 要立刻看结果 |
| Batch API | US$0.05/秒 | 离线批量，单批最多 50,000 个任务，用闲置算力在后台跑 |

固定 1080p、25 fps、4–30 秒、六种画幅（21:9、16:9、4:3、1:1、3:4、9:16）。**没有 480P 或 720P 档**，要低清草稿只能用 H3-Lite。

参考素材不另收费，费用只按输出秒数算。

## 原生请求参数

| 字段 | 类型 | 规则 |
|---|---|---|
| `model` | string | 必填，当前为 `magi-2` |
| `parts` | array | 必填，1–21 项；恰好一个非空 `text`（≤ 15,000 字符）+ 若干媒体引用 |
| `duration` | integer | 必填，正整数秒，`-1` 表示让模型自选 |
| `aspectRatio` | string | 必填，`16:9` 形式或 `adaptive` |
| `resolution` | string | 只支持 `1080p`，可省略 |
| `enhancePrompt` | boolean | 提示词增强，默认按模型配置 |
| `generateAudio` | boolean | 默认 true |
| `seed` | integer | 省略或 `-1` 随机，`0`–`4294967295` 固定 |

`parts` 的媒体类型：

| type | 必填字段 | 单次上限 |
|---|---|---|
| `text` | `text` | 恰好 1 条 |
| `reference_image` | `image`（`assetId` 或 URL） | 10 张 |
| `reference_video` | `video` | 5 个，每个 2–30 秒，合计 ≤ 30 秒 |
| `reference_audio` | `audio` | 5 个，合计 ≤ 30 秒 |

**原生接口不接受 `role`**，所以原生通道做不了首帧/尾帧。

## 首尾帧：走 Ark 兼容接口

原生 parts 没有帧的概念。要指定首帧或尾帧，用 Ark 兼容接口（`https://api.sand.ai/compatible/ark/api/v3`），请求体改用 `content[]`，每项带 `role`：

| type | role | 说明 |
|---|---|---|
| `image_url` | `reference_image` | 通用参考图，≤ 10 张 |
| `image_url` | `first_frame` | 首帧，一张 |
| `image_url` | `last_frame` | 尾帧，一张 |
| `video_url` | `reference_video` | ≤ 5 个 |
| `audio_url` | `reference_audio` | ≤ 5 个 |

帧输入可以是首帧单独，或首尾帧一起；**帧请求不能混参考图/视频/音频**，与 H3 的互斥规则一致。

素材引用格式：`asset://<ID>`（同一组织上传后的数字 id）、公开 HTTPS 直链，图片与音频也接受 `data:<MIME>;base64,`。请求体上限 6400 万字节。

## 错误码

| HTTP | code | 含义 | 处理 |
|---|---|---|---|
| 400 | `insufficient_credits` | 余额不足 | 暂停并报告，不换模型 |
| 401 | `invalid_api_key` | key 无效 | 检查 key |
| 400 | `invalid_parameter` | 参数错误 | 看 `details` 改正 |
| 400 | `content_policy_violation` | 审核不通过 | 改提示词或素材 |
| 400 | `model_not_supported` | 模型未开通 | 检查组织开通的模型 |
| 429 | `rate_limit_exceeded` | 限流或批量配额超限 | 降频后退避重试 |
| 500 / 503 | `internal_error` / `service_unavailable` | 服务异常 | 退避重试 |

## 充值

控制台 `https://platform.sand.ai/app/buy-credits/`。中国站支持支付宝与对公转账（需企业认证），国际站走 Stripe。余额与流水在 `https://platform.sand.ai/app/general/`。

## 与 H3 的取舍

| 维度 | MAGI-2 | H3 |
|---|---|---|
| 分辨率 | 只有 1080p | 480P / 768P / 2K |
| 最长时长 | 30 秒原生 | 15 秒 |
| 参考上限 | 10 图 + 5 视频 + 5 音频 | 9 图 + 3 视频 + 3 音频 |
| 参考计费 | 不另收费 | 超 5 张按张收费 |
| 首尾帧 | 需 Ark 兼容接口 | 原生支持 |
| 最低成本 | US$0.05/秒（Batch，仅 1080p） | ¥0.16/秒（Lite，480P） |
