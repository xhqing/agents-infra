# 工具链与环境（细则）

> 本文件是全局 `~/.pi/agent/AGENTS.md` 的按需细则：后台进程、扩展语法检查、cmux / VSCode 环境。
> 触发条件与红线留在 AGENTS.md；执行对应操作时读本文件。工具强制常驻，不因细则移出而放松。

### 后台进程一律跑在 tmux 里（2026-11-16 用户立，工具强制）

**所有后台进程都必须在 tmux 会话里运行，本机与 macmini 同此。**

- **为什么**：`cmd &` / `nohup` / `setsid` 挂在终端或 1 号进程下，窗口 / 终端 / SSH 一断任务就没；tmux 会话独立于终端存活，窗口挂了照跑、日志照写。
- **怎么做**：① 本机后台任务一律用 `background_run` 工具——它内部就用 `tmux new-session -d` 启动，还会在任务结束时通知唤醒（不要自己再套 nohup）；② macmini 长任务用 `macmini_run` 的 `background:true`——远端同样开独立 tmux 会话（`pi-mm-<jobId>`）；③ 确有需要自己起会话时：`tmux new-session -d -s pi-<名字> -c <目录> '<命令> > <日志> 2>&1'`，会话名**必须 `pi-` 前缀**（判据依据见「会话间协作」节：`pi-` 前缀 = agent 建的、可被 agent 清理）；④ 「后台起、返回前等它」的同步用法可以带 `wait`。
- **生命周期**：后台任务不随 pi 会话结束而终止（这正是规则的目的）——`background_run` 的任务在 tmux 里继续跑，重开窗口（同一会话 id）会自动「收养」回来继续报完成；要停用 `background_stop` 或 `tmux kill-session -t <pi-名字>`。任务结束（含异常终止）时 tmux 会话自行消失，不会长期堆积；定时清扫器（`session-sweep`）已排除 `pi-bg-*` / `pi-mm-*`，跑再久也不会被当僵尸会话清掉。
- **工具强制**：pi 端扩展 `~/.pi/agent/extensions/bg-tmux-guard.ts`——`bash` 与 `macmini_run` 里出现 `nohup` / `setsid` / `disown` / `start-stop-daemon` / `daemonize`、或未被 tmux 包裹的后台 `&` 时直接拦截（引号内与 heredoc 正文里的 `&` 不误报；`&&` / `2>&1` / `&>` / `|&` 等合法形态放行），并给出四种合规写法；每轮还向系统提示注入一行提醒（预防优先）。逃生门：命令末尾加 `# AI_AUTHORIZED_BG_NO_TMUX`（仅限用户当次授权，例如确实要一个不受 tmux 管理的守护进程）。已知局限（诚实声明）：`bash -c "cmd &"` / `ssh host 'cmd &'` 这种把 `&` 塞进引号的间接写法识别不到——本守卫是下限防线，判断靠本条规则。

### 扩展代码写入必须先过语法检查（2026-11-05 用户立，工具强制）

pi 加载扩展时**只要有一个文件解析失败就 `exit(1)`**——打印 `Error: Failed to load extension "…": ParserError: …` 和 `Hint: Start without extensions using "pi -ne"` 之后直接退出，整个 agent 变成不可用状态，只能人工修好再启动。所以「扩展代码里的一个字符写错」不是小失误，而是**把所有会话一起搞停**。

- **适用范围**：pi 启动时会加载的扩展代码——`~/.pi/agent/extensions/**` 与 `<当前项目>/.pi/extensions/**` 下的 `.ts` / `.mts` / `.cts` / `.js` / `.mjs` / `.cjs`（`.tsx` / `.jsx` 除外：Node 类型擦除不支持 JSX）。技能脚本、项目源码、第三方 npm 包不在此列——它们写坏了不会让 pi 起不来。
- **最常见的成因**：模板字符串里写了**未转义的反引号**——`` `只有 `~/.pi/agent` 与 …` `` 这种写法会把模板字符串提前闭合，正确写法是内部反引号加反斜杠：`\``。
- **工具强制（`extensions/ts-syntax-guard.ts`）**：① `write` / `edit` 写入扩展目录时，先按「写入后的完整内容」用**pi 加载器同一个解析器**（Node `stripTypeScriptTypes`）校验，有语法错直接 block 并给出出错行与代码片段——坏内容根本落不了盘；② `bash` 执行后对比扩展文件 mtime，被改动的逐个复检，坏了就在工具结果里追加醒目告警（覆盖 `cat >` / `tee` / `sed -i` / `cp` / `mv` 这类旁路写入）。
- **随时可手工复核**：`node ~/.pi/agent/patch/ts-syntax-check/check.mjs [目录…]`（无参数时查全局扩展目录 + 当前项目 `.pi/extensions`）。**成批同步 / 复制扩展代码之后（例如对齐 agents-infra 开源镜像）必跑一次**——手工复制不过守卫，只有事后核对能兜住。
- **逃生门**：建 `~/.pi/agent/state/ts-syntax-guard-off` 可临时停用守卫，仅用于「解析器本身误报」这种极端情况；正常改代码永远不需要——解析器错了就该改代码，因为 pi 用的就是同一个解析器。

### 工作环境：cmux 优先，VSCode 退役（2026-11-09 用户立，工具强制）

团队日常环境是 **cmux**（自建终端 / 面板，`~/Developer/cmux`）；VSCode 已退役，**不要让用户去开 VSCode 窗口**。

- **一律先想 cmux**：需要看渲染效果（Markdown / 图片 / diff）、跑命令、开面板、看输出，都先在 **cmux** 里完成。cmux 缺的能力，优先推动在 cmux 里实现（提需求、自己写补丁——cmux 是 Atlas 名下的子项目），而不是退回去用 VSCode。
- **禁止主动启动或驱动 VSCode**：不执行 `code .` / `code <文件>` / `code --install-extension` / `code --folder-uri` / `codef`（全屏打开 VSCode 的 CLI），不用 `open` 开 VSCode 窗口。要用户「自己看一眼」时，给的是 **cmux 里的操作路径**；说「你在 VSCode 里确认一下」属违规。
- **验证渲染效果以 cmux 为准**：某个 README / Markdown / 图片显示是否正常，验的是 **cmux 里**的效果——那才是用户真实会看到的界面。
- **存量 VSCode 扩展项目照常维护**：`ghostty-launcher`、`mp4-player` 这两个 VSCode 扩展仍是名下产品，构建 / 发版 / 修 bug 不受影响；只是不再把它们（或别的项目）当成**日常验证工具**。装 VSCode 扩展的 `vsce-install` skill 已于 2026-11-09 按用户要求删除（VSCode 退役，不再需要它）。
- **过渡期保护条款（仍然有效，别删）**：
  - **杀 VSC 进程前必须先问**：任何会让 VSCode 退出 / 重启的手段（`pkill`、`kill`、`killall`、osascript 强制结束等）先向用户说明范围与原因，授权后命令加 `# AI_AUTHORIZED_KILL_VSC` 标记放行。查询类（`ps`）不受限——用户可能还有 VSCode 窗口开着，误杀同样会打断他。
  - **远程连接强制新窗口**：若用户当轮明确要求用 VSCode Remote-SSH / Remote Tunnel，用 `code --folder-uri "vscode-remote://ssh-remote+<host>/<远端路径>" --new-window`，禁止 `open vscode://vscode-remote` URI（会复用用户当前窗口、顶替工作现场）。
- **工具强制**：`~/.pi/agent/extensions/vscode-retire-guard.ts` 拦两类——① **启动 / 驱动 VSCode**：`code`（VSCode CLI）/ `open -a "Visual Studio Code"` / `open vscode://` / 直接跑 VSCode 可执行文件，逃生门 `# AI_AUTHORIZED_VSCODE`；② **杀 VSCode 进程**：`pkill` / `killall` 目标含 `Visual Studio Code` / `Code Helper`，逃生门 `# AI_AUTHORIZED_KILL_VSC`。两个标记均仅限用户当轮明确授权。`codef`（全屏打开 VSCode 的 CLI）仍归 `focus-guard.ts` 管（主要问题是抢焦点）。
