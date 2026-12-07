# math-vars：数学变量「先定义后使用」检查器

2026-12-07 用户立规：文档里的数学符号必须在首次使用之前用文字说明它是什么。本目录是那条规则的确定性实现。

## 用法

```bash
node ~/.pi/agent/patch/math-vars/check.mjs docs/*.md        # 人读，有违规退出码 1
node ~/.pi/agent/patch/math-vars/check.mjs --json f.md      # 机器读
```

## 判定

- 检查对象：Markdown 里的 `$…$` 与 `$$…$$`；代码块、行内代码、标题行不参与。
- 检查范围：希腊字母与单个大写拉丁字母；小写单字母（n、s、x）不检查。
- 算作「已定义」的三种情形：符号后紧跟「是/为/即/表示/记为…」；符号前有「记/设/其中/水平/系数…」；符号出现在等式左边或记号表里。
- 内建豁免：`E[·]`、`H_0/H_1`、`χ²`、函数名；`CHANGELOG*.md` 整份跳过。

## 豁免与开关

| 作用 | 写法 |
|---|---|
| 单文件白名单 | `<!-- math-vars-ok: T,alpha -->` |
| 整份跳过 | `<!-- math-vars: off -->` |
| 全局白名单 | `~/.pi/agent/state/math-vars.json` → `{ "allow": ["T", "N"] }` |
| 守卫总开关 | `touch ~/.pi/agent/state/math-var-guard-off` |

## 工具强制

`extensions/math-var-guard.ts` 在 `write` / `edit` 写 `.md` 前调用本检查器，未定义符号直接 block 并列出「第几行、哪个符号、原句」。shell 写入（`cat >`、`sed -i`）不在覆盖范围，事后用上面的命令复核。
