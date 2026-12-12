# pi-watch

给本机的 pi 进程装一个「事后能查死因」的黑匣子。

## 为什么需要

2026-12-12 16:53，hl-review 的 pi 会话（pid 7133）在一次工具调用途中被 `SIGKILL`。事后能确认的只有：没有崩溃报告、没有 `JetsamEvent`、没有 `memory high watermark` 记录、任何 shell 历史与 pi 会话里也没有 kill 命令。这台机器的 unified log 被裁得很厉害（kernel 全天只剩 31 行），**事后补证据走不通**——只能在进程死的那一刻当场取证。

`ghostty-watch` 解决的是「终端窗口凭空消失」；本工具解决的是「**pi 进程为什么被杀、当时内存什么状态、有没有系统终止证据**」。

## 它做什么

`LaunchAgent` 常驻，每 15 秒一轮：

1. 采样内存状态（内核压力等级、swap、可用内存）与每个 pi 进程的 RSS，写 `samples.jsonl`（环形，超 2MB 轮转）。这是「死亡时刻内存什么状态」的唯一来源——`log show` 查不到历史。
2. 某个 pi 进程消失时，在「最后见到它 −3 分钟」到「现在 +45 秒」的窗口里抓证据：

| 证据 | 判定 | 是否通知 |
|---|---|---|
| `ReportCrash` 里有 `PID <pid> exceeded ... memory high watermark` | **被系统杀掉**（内核内存高水位 SIGKILL） | 通知 |
| 该时段新生成的 `JetsamEvent-*.ips` 里含该 pid | **被系统杀掉**（jetsam 内存回收） | 通知 |
| 出现该 pid 的崩溃报告（`.ips`，按 pid / procPath 精确匹配） | 崩溃 | 通知 |
| 无硬证据，但死亡时刻压力 = 4（危急） | 很可能被系统杀掉 | 通知 |
| 无硬证据，压力 ≤ 2（警告） | 无法判定：可能是外部 `kill -9` / 强制退出，也可能是正常退出 | 只记日志 |

3. 归因写 `~/.local/state/pi-watch/events.log`（人读）与 `events.jsonl`（机读），并附上：死前最后一次采样、死亡时刻的压力与前台 app、cmux 里该会话的 hook 状态（是否在跑任务）、unified log 里提到该 pid 的行。

**判「死了」的规则（防误报）**：连续 2 轮（≈30 秒）看不到，并且 `kill(pid, 0)` 复核确认进程不存在，才算消失；单轮 `ps` 抖动或超时不算。`ps` 整体失败时跳过本轮判定，只在状态翻转时记一条 WARN。

## 安装

```sh
bash ~/.pi/agent/patch/pi-watch/install.sh
```

安装脚本做两件事：把 `com.xhq.pi-watch.plist` 复制到 `~/Library/LaunchAgents/`，再 `launchctl bootstrap` 起来。日志在 `~/Library/Logs/pi-watch.out.log` 与 `pi-watch.err.log`。

## 用法

```sh
python3 ~/.pi/agent/patch/pi-watch/watch.py status     # 当前 pi 进程 + 内存 + 最近采样与事件
python3 ~/.pi/agent/patch/pi-watch/watch.py log -n 20  # 最近事件
python3 ~/.pi/agent/patch/pi-watch/watch.py once       # 跑一轮采样（调试）
```

看某次死亡详情：

```sh
grep -A 20 "DIED   pi" ~/.local/state/pi-watch/events.log | tail -40
```

## 状态文件

| 路径 | 内容 |
|---|---|
| `~/.local/state/pi-watch/samples.jsonl` | 每次采样的内存状态与各 pi RSS（环形，最多两份） |
| `~/.local/state/pi-watch/events.log` | 人读事件（START / DIED / WARN / META），超 1MB 轮转 |
| `~/.local/state/pi-watch/events.jsonl` | 机读事件（含完整证据字段） |
| `~/.local/state/pi-watch/state.json` | 跟踪中的进程、首次/最后见到时间、峰值 RSS |
| `~/.local/state/pi-watch/config.json` | 可选：`interval`（秒）、`notify`（开关）、`match_extra`（追加匹配正则） |

## 为什么用 LaunchAgent 而不是 tmux

后台进程的通用要求是「终端断了也得活着」。这个工具本身就是兜底记录，用 tmux 反而有两个问题：`session-sweep` 会把空闲的 `pi-` 前缀 tmux 会话当僵尸清掉；重启后还得手动拉起来。LaunchAgent 跨终端、跨重启常驻，正好符合它的用途。

## 已知局限

- **拿不到退出信号**：macOS 的 `NOTE_EXITSTATUS` 只对子进程有效，旁观者只能看到「进程没了」。所以「正常退出」和「被 `kill -9`」在没有系统证据时无法区分，工具会如实写「无法判定」，不猜。
- **unified log 可能残缺**：本机日志被裁过，`ReportCrash` / kernel 记录稀疏。工具会如实写「无硬证据」，这**不等于**「不是系统杀的」——所以另有持续性采样兜底，至少能看出死亡时刻的压力。
- **可用内存取 `memory_pressure -Q` 的 system-wide free percentage**：与 pi 输入框下方那行显示的口径一致；命令不可用时才退回 `vm_stat` 的 `free + inactive + speculative` 估算（两者不完全相等）。
- **RSS 来自 `ps`**：不含压缩后的换出页，比真实占用偏小。
