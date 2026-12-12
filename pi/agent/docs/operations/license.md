# 许可证与版权（细则）

> 本文件是全局 `~/.pi/agent/AGENTS.md` 的按需细则：私有 / 公开许可证选择、版权行、CONTRIBUTING、fork 继承。
> 触发条件与红线留在 AGENTS.md；执行对应操作时读本文件。工具强制常驻，不因细则移出而放松。

## 项目许可证与版权声明（2026-11-08 用户立，全队强制）

**私有仓库一律不放任何许可协议（2026-11-23 用户立，优先级高于下面的二选一）**：判据同样只有可见性（`gh repo view --json isPrivate`）——**私有仓库不建 `LICENSE` / `LICENSE.md` / `LICENSE.txt` / `COPYING` / `NOTICE`**，README 的版权段只写版权行与项目地址、**不写许可证**（不链 `LICENSE.md`），不建 `CONTRIBUTING`（那是面向外部贡献者的公开发布配套）。

- **私有仓里出现许可证文件 = 违规，直接删掉**，在汇报里写明哪删了哪个——这是「**不许放**」，不是「放错类型」，不用征求确认。
- **fork 项目同样不放**：私有期间不对外分发，没有对外授权需求；**转公开时**再按「许可证继承」把上游许可证原样恢复到 `LICENSE.md`。**别把「私有期没放」当成「公开也可以不放」**。
- 工具强制：`/commit` 第 9 步对私有仓库跳过 9b（建 LICENSE）与 9n（CONTRIBUTING）、9a 不写许可证部分；`patch/license-check/license-check.py` 对私有仓反转判据（无许可证 = OK，有许可证 = 违规）。

**公开仓库按项目性质二选一，没有第三种，也不允许「无法确定就随便挑一个」**：

| 项目性质 | 许可证 |
|---|---|
| **软件项目**（含全部 agent 项目） | **MIT** |
| **非软件项目** | **CC BY 4.0** |

### 判据是「谁消费它」，不是文件后缀

看产物的**功能性**，不看格式：

- 被**程序**消费、直接改变程序行为 → 软件（源码、脚本、配置、扩展，以及 **agent 规则文件** `AGENTS.md`、`.pi/` 下的 skills / prompts / extensions）。自检：删掉或改写它，程序行为会不会变？
- 被**人**消费、以阅读为目的 → 非软件（书籍、文章、教程、手记）。
- **拿不准 → 暂停新建、问用户**，不得自行推断。

### 版权声明行格式（两种许可证一致）

```
Copyright (c) <起始年份>[-<最新年份>] carboncmdr and contributors
```

四条规则，不得改写（理由见 `docs/rules-history.md`）：

1. **主体写 `carboncmdr`（GitHub 用户名），不写真名**——真名不进仓库（一旦提交进 git 历史就是永久明文）。
2. **必须带 `and contributors`**。
3. **不写个人主页链接**——可追溯性由仓库 URL 与 git 历史承担。
4. **禁止用 `All Contributors`**——无落地法律主体，与上面写法法律效果差很多。

### 贡献者版权与许可（CONTRIBUTING 文件）

每个公开项目**必须有两个文件**：`CONTRIBUTING.md`（英文）与 `CONTRIBUTING_cn.md`（中文），写清两件事（缺一不可，理由见 `docs/rules-history.md`）：

1. **贡献者的版权归贡献者本人**——提交 PR 不构成著作权转让。
2. **贡献默认为项目许可证授权**——提交 PR 即视为同意以项目自身许可证（软件 MIT / 非软件 CC BY 4.0）授权本项目使用、修改、再分发其贡献。

**模板位置**：`~/.pi/agent/patch/contributing-template/`（`CONTRIBUTING.md` / `CONTRIBUTING_cn.md`）。模板正文含占位符 `{{LICENSE_NAME}}`，**拷过去后必须按项目根 `LICENSE.md` 的实际许可证名称替换**（映射表见该目录的 `README.md`）——**不要假设项目是 MIT**（2026-11-09 踩过：一个批量脚本硬编码 MIT，把 `cmux` 的 GPL-3.0-or-later 和 `ToolCallingRules` 的 PolyForm Noncommercial 都写成了 MIT）。认不出的许可证**暂停问用户**，不得猜。新建项目直接拷模板（不要重新编），存量项目在迁移版权行时一并补上。

### 两种许可证的文件怎么写

- **MIT 项目**：`LICENSE.md` 放标准 MIT 全文（版权行换用上面格式），不手写、不改条款正文。
- **CC BY 4.0 项目**：`LICENSE.md` **只放官方 `https://creativecommons.org/licenses/by/4.0/legalcode.txt` 全文，原样照收、一字不加**——GitHub 许可证识别只在零追加的纯官方全文上认得出 CC BY 4.0，加版权行或说明段落就变成 `Other / NOASSERTION`。版权声明行与许可要点、署名要求写进 `README.md` / `README_cn.md` 的版权段（由 commit skill 第 9a 步保证），不在 `LICENSE.md` 里重复。**放全文而不是只放链接**。

- **内容型项目里附带的脚本是附属物，不强调代码（2026-11-12 用户立）**：CC BY 4.0 项目里的构建脚本、同步脚本、CI 配置（例如博客的 `deploy.py` / `scripts/` / `.github/`）只是为了把内容发出去，属附属物。**许可说明、许可页面、README 版权段都不必单独交代它们的授权**，也不要把「代码也在这个许可下」写成一条——写上去就把读者的注意力引到了不重要的地方。用户原话：「代码不强调，不是重点，以后 CC BY 4.0 许可的内容都不用强调代码的问题，代码只是附属物。」自检一句：**读者会为了这些代码来这个仓库吗**？答案是「不会」，就不要提代码。项目性质的判定不变（仍按「谁消费它」）——本条只管怎么表述，不管怎么定性。

### fork / copy 项目的版权与许可（2026-11-09 用户立）

**分两层处理，两层的版权与许可证各自独立**：

| 代码来源 | 版权 | 许可证 |
|---|---|---|
| **原仓库的代码**（fork 基线、copy 进来的片段） | 保留原仓库的版权声明与作者署名 | **按原仓库的许可证执行**，不得替换或弱化 |
| **我们自己后续写的代码** | `carboncmdr and contributors` | 见下方「许可证继承」——宽松上游用 MIT / CC BY 4.0，不兼容的上游则随上游 |

**许可证继承（2026-11-09 用户明确：不兼容的上游许可按上游执行，不需要逐次确认）**：

| 原仓库许可证 | 我们新代码怎么授权 |
|---|---|
| MIT / BSD / Apache-2.0（宽松，与 MIT / CC BY 4.0 兼容） | 用 MIT（非软件项目用 CC BY 4.0）；Apache-2.0 记得保留其 `NOTICE` 与修改声明 |
| GPL-2.0 / GPL-3.0 / AGPL | **整体按 GPL 系授权**——衍生作品就是 GPL，我们的新代码一并 GPL |
| LGPL | **按 LGPL 执行**——修改过的 LGPL 代码部分继续 LGPL，其余部分按 LGPL 允许的方式处理 |
| MPL-2.0 | **按 MPL 执行**——被修改的文件保持 MPL，新增文件按 MPL 允许的方式授权 |
| 无许可证 / 保留所有权利 | **不能复制、不能公开分发**——没有许可就是没有授权，这条不是「按上游执行」能解决的 |

**一句话原则**：上游许可证与 MIT / CC BY 4.0 兼容就用 MIT / CC BY 4.0；不兼容就**原样继承上游许可证**，不降级、不替换、不额外询问。**「全队软件项目一律 MIT」这条只适用于自研项目——fork 项目的许可证由上游决定，这是那条规则的例外。**

**具体做法**：

1. **LICENSE 文件保留原许可证，在下面追加我们的版权行**——不是替换。以 ghostty / pi-harness 为例：

```
Copyright (c) 2024 Mitchell Hashimoto, Ghostty contributors (original Ghostty project)
Copyright (c) 2026 carboncmdr and contributors (carboncmdr/ghostty fork)
```

原版权行一字不改（删了或改成自己的名字就违约）。

2. **兼容性判断后直接执行，不再暂停询问**——按上方「许可证继承」表定该用什么许可证，定完就写、不必回头问用户。只有一种情况要停：**上游根本没有许可证**（没有授权就无法分发，这不是选择问题）。

3. **README 里说明分层**——让读者清楚哪部分是谁的：

```markdown
## 关于本仓库
本项目是 <原项目名> 的 fork。上游代码保留原版权与许可（见 `LICENSE.md`）；
本仓库在此基础上的修改与新增代码由 carboncmdr and contributors 维护，
同样以 <项目许可证> 授权。
```

4. **`COPYING` / `NOTICE` / 上游版权文件**（若原仓库有）原样保留，不删不改不合并。

5. **贡献者的代码同样分两层**：外部贡献者提交的新代码，按 CONTRIBUTING 约定（版权归贡献者、按项目许可证授权）；若他修改的是上游代码，仍受上游许可证约束。

### 存量项目

存量项目的**版权行写法**不强制一次性全改，按批次迁移——每个仓库走自己的 worktree + PR + CI 流程，不要用脚本跨仓库直推 main。

**但许可证类型必须按性质核，不因「建得早」而豁免**：性质决定类型——内容型存量项目（文章、书籍、博客、教程）就该改成 CC BY 4.0，改动面与新建时一致（`LICENSE.md` 换全文 + 徽章 + 版权段 + 两份 CONTRIBUTING + CHANGELOG + patch 版本发版）。缘由见 `docs/rules-history.md`。

**工具强制（2026-11-11 立）**：
- `python3 ~/.pi/agent/patch/license-check/license-check.py` —— 扫 `~/Developer` 下全部仓库，输出「仓库 / 许可证 / 性质 / 结论（OK / MISMATCH / REVIEW）」，`MISMATCH` 即类型与性质不对应；`--repo <路径>` 只查一个。粗筛，`REVIEW` 交人判（判据看内容被谁消费）。
- `commit` skill 第 9b 步每次 `/commit` 都会对当前仓库跑一次这个脚本：`MISMATCH` 时在汇报里单列一条（不静默改、不静默放过），`REVIEW` 自查或问用户，结果写进 `.commit-cache.md` 的 `license` 标记（`ok` / `mismatch`）。
