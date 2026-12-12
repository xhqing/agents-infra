# MiniMax H3 接口与定价

数据抓取于 2026-12-12，来源 `platform.minimaxi.com/docs/guides/pricing-video` 与 `platform.minimaxi.com/docs/api-reference/video-generation-v2-create`。价格会变，长期使用前重新核对。

## 端点

| 用途 | 请求 |
|---|---|
| 创建任务 | `POST https://api.minimax.cn/v2/video_generation` |
| 查询任务 | `GET https://api.minimax.cn/v2/query/video_generation/{task_id}` |
| 认证 | `Authorization: Bearer <API_KEY>` |
| 国际站 | 把域名换成 `https://api.minimax.io`，账号与余额独立 |

异步接口：创建成功返回 `task_id`，轮询查询接口取状态与视频地址。查询窗口 7 天。

## 请求体

必填四项：`model`、`content`、`resolution`、`duration`。可选 `ratio`、`generate_audio`。

`content` 是数组，每项用 `type` 区分：

| type | 必填字段 | role 取值 |
|---|---|---|
| `text` | `text` | 无 |
| `image_url` | `image_url.url` | `first_frame`、`last_frame`、`reference_image` |
| `video_url` | `video_url.url` | `reference_video` |
| `audio_url` | `audio_url.url` | `reference_audio` |

**每次请求必须有一个非空的 `text` 项**，即提示词必填，纯图不行。

**互斥规则**：出现 `reference_image` / `reference_video` / `reference_audio` 任一项，就不能再出现 `first_frame` / `last_frame`，反之亦然。要同时用，拆成两次生成。

## 模型档位

| 模型 | 分辨率 | 时长 | 说明 |
|---|---|---|---|
| `MiniMax-H3` | 768P、2K | 4–15 秒 | 唯一支持 2K 的版本 |
| `MiniMax-H3-Highspeed` | 480P、768P | 4–15 秒 | 速度与质量折中 |
| `MiniMax-H3-Lite` | 480P、768P | 4–15 秒 | 最便宜，草稿用 |
| `MiniMax-H3-Max` | 480P、768P | 5–15 秒 | 托管在 fal，国内不直连 |

## 价格

国内站（人民币，每秒）：

| 模型 | 480P | 768P | 2K |
|---|---|---|---|
| H3 | — | ¥0.50 | ¥0.80 |
| H3-Highspeed | ¥0.26 | ¥0.40 | — |
| H3-Lite | ¥0.16 | ¥0.26 | — |

国际站（美元，每秒）：H3 为 US$0.08（768P）/ US$0.13（2K）；Highspeed 为 US$0.04 / US$0.06；Lite 为 US$0.025 / US$0.04。两边隐含汇率低于市场汇率，所以国内略便宜，差额在 0 到 8%。

**图片输入另计**：每次任务前 5 张免费，超出按张收费，H3 ¥0.20/张、Lite ¥0.13/张，单价不随分辨率变。MAGI-2 的参考不另收费，这是多参考场景的成本差来源。

视频输入按输入时长、以所选模型的输出分辨率单价计费；音频输入免费。

## 素材限制

| 项 | 限制 |
|---|---|
| 图片格式 | JPG、PNG、WEBP、HEIC、HEIF |
| 单图大小 | ≤ 30 MB |
| 图片宽高 | 256–5760 px，长宽比 0.4–2.5 |
| 数量 | 首帧 ≤ 1、尾帧 ≤ 1、参考图 ≤ 9 |
| 参考视频 | ≤ 3 个，单段 2–15 秒，合计 ≤ 15 秒，单个 ≤ 50 MB |
| 参考音频 | ≤ 3 个，单段 2–15 秒，合计 ≤ 15 秒，单个 ≤ 15 MB |
| 请求体 | ≤ 64 MB，大文件用公网 URL，不要 Base64 |

## 错误码

响应里的 `base_resp.status_code` 才是业务结果，**HTTP 200 也可能带非零错误码**。

| 码 | 含义 | 处理 |
|---|---|---|
| 0 | 成功 | — |
| 1008 | 余额不足 | 暂停并报告，不换模型 |
| 2049 / 1004 | 鉴权失败 | 检查 key |
| 2013 | 参数错误 | 按文档改正 |
| 1026 / 1027 | 内容审核不通过 | 改提示词或素材 |
| 1002 / 1039 | 限流 | 退避重试 |
