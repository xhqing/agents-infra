/**
 * 数学变量「先定义后使用」守卫（pi 端：写入前硬拦）。
 *
 * 2026-12-07 用户立规（原话：「关于数学变量在文中使用的时候必须在最近几行内容中先有
 * 文字说明才能使用的规则做成工具强制」）。起因是文档里 $\sigma$ 直接出现、前文没有
 * 任何解释——这类问题靠自觉反复出现，规则写进 AGENTS.md 也拦不住。
 *
 * 判定交给 `~/.pi/agent/patch/math-vars/check.mjs`（同一个检查器也做 CLI 用）：
 *  - 只查 `.md`；
 *  - 只查「希腊字母 + 单个大写拉丁字母」这类容易凭空出现的符号；
 *  - 首次使用之前必须有文字定义（「X 是/为/表示/记为…」）、或本身是 `X = …` 的
 *    定义式、或出现在记号表里；代码块与标题行不参与检查。
 *
 * 豁免（由检查器处理，守卫只管转发结果）：
 *  - 文件级 `<!-- math-vars: off -->`
 *  - 文件级 `<!-- math-vars-ok: T,alpha -->`
 *  - 全局 `~/.pi/agent/state/math-vars.json` 的 `allow` 数组
 *  守卫自身的总开关：`~/.pi/agent/state/math-var-guard-off`（存在即停用）。
 *
 * 已知局限（诚实声明）：只看 `write` / `edit` 两个工具；用 shell（`cat >`、`sed -i`）
 * 改 `.md` 绕得过去——那属于少数路径，事后用 CLI 复核即可。
 */

import { existsSync, readFileSync } from "node:fs";
import { homedir } from "node:os";
import { extname } from "node:path";
import { pathToFileURL } from "node:url";
import { join } from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const OFF_FILE = join(homedir(), ".pi", "agent", "state", "math-var-guard-off");
const CHECKER = join(homedir(), ".pi", "agent", "patch", "math-vars", "check.mjs");

interface Violation {
	symbol: string;
	line: number;
	snippet: string;
}

type Checker = (text: string) => { skipped: boolean; violations: Violation[] };
type SkipFile = (path: string) => boolean;

/** 懒加载检查器：加载失败就放行（守卫自身故障不能阻塞写作）。 */
let checkerPromise: Promise<Checker | null> | null = null;
let skipFileImpl: SkipFile = () => false;
function getChecker(): Promise<Checker | null> {
	if (checkerPromise) return checkerPromise;
	checkerPromise = (async () => {
		try {
			const mod = (await import(pathToFileURL(CHECKER).href)) as {
				checkText?: (text: string) => { skipped: boolean; violations: Violation[] };
			};
			if (typeof mod.checkText !== "function") return null;
			skipFileImpl = typeof mod.skipFile === "function" ? (mod.skipFile as SkipFile) : () => false;
			return (text: string) => mod.checkText!(text);
		} catch {
			return null;
		}
	})();
	return checkerPromise;
}

/** 在原文上模拟 `edit` 的多次替换；有任何一处对不上就返回 null（交给 edit 自己报错）。 */
function simulateEdits(original: string, edits: unknown): string | null {
	if (!Array.isArray(edits)) return null;
	let out = original;
	for (const raw of edits) {
		if (!raw || typeof raw !== "object") return null;
		const edit = raw as { oldText?: unknown; newText?: unknown };
		if (typeof edit.oldText !== "string" || typeof edit.newText !== "string") return null;
		if (!out.includes(edit.oldText)) return null;
		out = out.replace(edit.oldText, edit.newText);
	}
	return out;
}

function formatViolations(path: string, violations: Violation[]): string {
	const lines = [
		"[math-var-guard] 数学变量未先定义，已拦截这次写入——规则要求符号在**首次使用之前**用文字说明。",
		"",
	];
	for (const v of violations.slice(0, 12)) {
		lines.push(`- 第 ${v.line} 行  符号 ${v.symbol}`);
		lines.push(`    ${v.snippet}`);
	}
	if (violations.length > 12) lines.push(`- …… 另有 ${violations.length - 12} 处`);
	lines.push(
		"",
		"修法（三选一）：",
		"  1. 在该符号首次出现前补一句定义：「X 是 / 为 / 表示 / 记为……」；",
		"  2. 让符号本身出现在定义式左边（`X = …`）；",
		"  3. 确属通用记号或跨篇引用，写 `<!-- math-vars-ok: 符号,符号 -->`（整份豁免用 `math-vars: off`）。",
		"",
		`独立复核：node ~/.pi/agent/patch/math-vars/check.mjs "${path}"`,
	);
	return lines.join("\n");
}

export default function (pi: ExtensionAPI) {
	pi.on("tool_call", async (event, ctx) => {
		try {
			if (existsSync(OFF_FILE)) return;
			if (event.toolName !== "write" && event.toolName !== "edit") return;
			const input = event.input as Record<string, unknown>;
			const path = typeof input.path === "string" ? input.path : "";
			if (!path || extname(path).toLowerCase() !== ".md") return;
			if (skipFileImpl(path)) return;

			let next: string | null = null;
			if (event.toolName === "write") {
				if (typeof input.content === "string") next = input.content;
			} else {
				try {
					const original = readFileSync(path, "utf8");
					next = simulateEdits(original, input.edits);
				} catch {
					next = null;
				}
			}
			if (next === null) return;

			const check = await getChecker();
			if (!check) return;
			const { skipped, violations } = check(next);
			if (skipped || violations.length === 0) return;

			return { block: true, reason: formatViolations(path, violations) };
		} catch {
			// 守卫自身异常不阻塞会话
		}
	});
}
