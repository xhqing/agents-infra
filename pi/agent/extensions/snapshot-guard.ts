/**
 * 共享目录保护守卫（pi 端，tool_call 拦截）。
 *
 * 2026-12-04 用户改规：`~/.pi/agent`（全局能力层）不再要求飞书云端快照——它的兜底是
 * agents-infra 单向镜像发布到 GitHub（改完全局能力层即发布，已授权不用问）。
 * `~/.dev/private` 仍是私有内容本体、无法从 GitHub 重建，继续要求改前快照
 * （飞书云盘 + 本地各留最近 5 份）。
 *
 * 保留的保护：
 *   A) write / edit 写到 `~/.dev/private` → 要求 30 分钟内的快照（fresh 模式）；
 *   B) bash 命令同时提到 `~/.dev/private` 与改内容的动作：
 *        - 删除 / 移动类（rm / mv / unlink / shred / truncate / find -delete / rsync --delete）
 *          → 要求快照与当前内容完全一致（strict 模式）；
 *        - 其它写入（tee / 重定向 / sed -i / cp / chmod / tar -x / patch …）→ fresh 模式；
 *   C) 无论有没有快照，删 `~/.pi/agent` 或 `~/.dev/private` **目录根本身**一律拒绝
 *      （Syncthing 共享根，删根会让对端状态难以收拾）。
 *
 * `~/.pi/agent` 里的文件（规则 / skills / extensions / patch / docs）现在可自由改删，
 * 只要按既定流程把镜像发布到 GitHub；`~/.dev/private/.state/`（令牌文件）、
 * `~/.dev/snapshots/`（快照产物）以及命令里显式运行 dev-snapshots.py 自身仍然豁免。
 *
 * 判定全程防御性 catch：本扩展失灵时不阻塞会话（与其它守卫一致）。
 */

import { execFileSync } from "node:child_process";
import { homedir } from "node:os";
import { isToolCallEventType, type ExtensionAPI } from "@earendil-works/pi-coding-agent";

const HOME = homedir();
/** 仍需「改前快照」的目录：只有私有内容本体，不再包括全局能力层。 */
export const GUARDED_ROOTS = [`${HOME}/.dev/private`];
/** 共享根：任何情况下都禁止删除目录本身（与快照检查无关）。 */
export const ROOT_PATHS = [`${HOME}/.pi/agent`, `${HOME}/.dev/private`];
const EXEMPT = [
	`${HOME}/.dev/private/.state`,
	`${HOME}/.dev/snapshots`,
	// pi 的运行时数据：会话记录 / 状态文件 / 日志，随时可重建，且是 AI 最常读写的路径。
	`${HOME}/.pi/agent/sessions`,
	`${HOME}/.pi/agent/state`,
	`${HOME}/.pi/agent/logs`,
];
const SNAP_TOOL = `${HOME}/.pi/agent/patch/dev-snapshots/dev-snapshots.py`;

/** 删除 / 移动类动作：strict 模式。 */
export const DELETE_VERBS =
	/(^|[^A-Za-z0-9_])(rm|unlink|shred|trash|truncate|mv)([ \t]|$)|\s-delete([ \t]|$)|--delete([ \t]|$)/;

/**
 * 其它会改内容的动作：fresh 模式。
 *
 * 注意 `cat` / `echo` / `printf` 已移出：它们只在**带重定向**时写盘，而重定向由下面的
 * `>>?` 分支覆盖。留着它们会把 `cat ~/.dev/private/xxx` 这类纯读命令判成写。
 */
export const WRITE_VERBS =
	/(^|[^A-Za-z0-9_])(cp|tee|sed|chmod|chown|ln|touch|install|patch|rsync|tar|unzip|ditto|dd|python|python3|node|perl|ruby)([ \t]|$)|>>?[ \t]*(?!\/dev\/null|&)[^ \t>|]|sed[ \t]+-i|\bfind\b.*-delete/;

/** 把豁免路径从命令文本里挖掉，避免「读一次会话记录」被当成「要改受保护目录」。 */
function stripExempt(command: string): string {
	// 带 `..` 的命令不享豁免：路径穿越能绕过文本匹配，宁可多拦一次。
	if (command.includes("..")) return command;
	let out = command;
	for (const path of EXEMPT) {
		for (const form of [path, path.replace(HOME, "~"), path.replace(HOME, "$HOME")]) {
			if (form && form.length > 1) out = out.split(form).join("<EXEMPT>");
		}
	}
	return out;
}

/** 命令里是否出现受保护目录（也认 `~` 写法）。 */
export function mentionsGuarded(command: string): string[] {
	const hits: string[] = [];
	const text = stripExempt(command);
	for (const root of GUARDED_ROOTS) {
		const tilde = root.replace(HOME, "~");
		const dollar = root.replace(HOME, "$HOME");
		if (text.includes(root) || text.includes(tilde) || text.includes(dollar)) {
			hits.push(root);
		}
	}
	return hits;
}

/** 目标是否落在豁免路径内。 */
function exempt(path: string): boolean {
	return EXEMPT.some((p) => path === p || path.startsWith(p + "/"));
}

/** 是否是「删共享目录根」的动作（目标归一化后与根本身完全相同才算）。 */
export function isRootDelete(command: string): boolean {
	const segs = command.split(/&&|\|\||;|\n|\|/);
	for (const raw of segs) {
		const seg = raw.trim();
		const m = seg.match(/^(?:sudo\s+)?(rm|mv|unlink|shred|truncate)\s+((?:-\S+\s+)*)(.*)$/);
		if (!m) continue;
		for (const t of m[3].split(/\s+/)) {
			if (!t || t.startsWith("-")) continue;
			const abs = t
				.replace(/^\$\{?HOME\}?(?=\/|$)/, HOME)
				.replace(/^~(?=\/|$)/, HOME)
				.replace(/\/+$/, "");
			if (ROOT_PATHS.includes(abs)) return true;
		}
	}
	return false;
}

function runCheck(targets: string[], freshMin: number): { ok: boolean; out: string } {
	const args = [SNAP_TOOL, "check", ...targets];
	if (freshMin > 0) args.push("--fresh-min", String(freshMin));
	try {
		const out = execFileSync("python3", args, { encoding: "utf-8", timeout: 30_000 });
		return { ok: true, out };
	} catch (e) {
		const anyE = e as { stdout?: string; stderr?: string };
		return { ok: false, out: (anyE.stdout ?? "") + (anyE.stderr ?? "") };
	}
}

const DENY = (detail: string) =>
	`[snapshot-guard] 拦截：改 \`~/.dev/private\` 之前必须先做一次快照。\n` +
	`为什么：这里是各项目私有内容的本体（项目里只有软链接指过来），无法从 GitHub 重建。\n` +
	`现在的内容状态：\n${detail}` +
	`\n做法：先跑（几秒到十几秒，飞书 + 本地各留最近 5 份）\n` +
	`  python3 ~/.pi/agent/patch/dev-snapshots/dev-snapshots.py snapshot private\n` +
	`成功后重试当前操作。恢复：` +
	`dev-snapshots.py restore private（恢复前会自动先给现状留一份）。\n` +
	`注：\`~/.pi/agent\` 已改由 agents-infra 镜像同步 GitHub 兜底，不再要求飞书快照。`;

export default function (pi: ExtensionAPI) {
	pi.on("tool_call", async (event) => {
		try {
			// A) 写 / 编辑类工具
			if (event.toolName === "write" || event.toolName === "edit") {
				const path = (event.input as { path?: string })?.path ?? "";
				if (!path) return;
				const abs = path.replace(/^~(?=\/|$)/, HOME);
				const root = GUARDED_ROOTS.find((r) => abs === r || abs.startsWith(r + "/"));
				if (!root || exempt(abs)) return;
				const r = runCheck(["private"], 30);
				if (!r.ok) return { block: true, reason: DENY(r.out.trim()) };
				return;
			}

			// B) / C) Shell
			if (isToolCallEventType("bash", event) || event.toolName === "powershell") {
				const command = (event.input as { command?: string })?.command ?? "";
				if (!command) return;
				if (command.includes(SNAP_TOOL) || command.includes("dev-snapshots.py")) return;

				// C) 删共享根：无论有没有快照都拒绝
				if (isRootDelete(command)) {
					return {
						block: true,
						reason:
							"[snapshot-guard] 拦截：禁止删除 `~/.pi/agent` 或 `~/.dev/private` 目录**本身**。\n" +
							"这两个目录在 Syncthing 里是共享根——删掉根会让对端的目录状态变得难以收拾，恢复成本远高于收益。\n" +
							"允许的操作：改删目录**里面**的内容（全局能力层改完发布 agents-infra 镜像；私有内容改前做快照）；" +
							"真要清空某一个子目录，请逐个删子目录、不要删根。",
					};
				}

				const roots = mentionsGuarded(command);
				if (roots.length === 0) return;
				const strict = DELETE_VERBS.test(command);
				if (!strict && !WRITE_VERBS.test(command)) return; // 只读命令放行
				const r = runCheck(["private"], strict ? 0 : 30);
				if (!r.ok) return { block: true, reason: DENY(r.out.trim()) };
			}
		} catch {
			// 判定异常时不阻塞会话
		}
	});
}
