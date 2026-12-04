/**
 * footer 常驻「当前终端」标识（2026-12-04 用户立，同日改文案）。
 *
 * 用户需求：一眼看出**这台机器是本机还是 macmini**、**当前终端是不是 herdr-core**、
 * **是不是原生 shell**——看截图、看录屏时分不清会话开在哪台机器、哪种终端里。
 * 用 `ctx.ui.setStatus` 放在 footer 状态行（跨渲染保留，会话结束自动消失）。
 *
 * 四种取值（2026-12-04 用户指定原文）：
 *   current terminal: macbook herdr-core terminal
 *   current terminal: macbook native-shell terminal
 *   current terminal: macmini herdr-core terminal
 *   current terminal: macmini native-shell terminal
 *
 * 判定口径：
 *   - 机器：hostname 含 mac-mini / macmini → macmini；否则 macbook
 *     （与 `macmini-use/classify.ts` 同口径，避免两处判断不一致）。
 *   - 终端：herdr-core 往终端环境里注入 `HC_TERMINAL_ID`（见 `hc --skill`），
 *     有值就是 herdr-core 终端；没有值就是原生 shell（cmux / ghostty / Terminal.app
 *     直接起的 shell）。
 */

import { hostname } from "node:os";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";

const STATUS_KEY = "device-info";

function isMacmini(host: string = hostname()): boolean {
	const h = host.toLowerCase();
	return h.includes("mac-mini") || h.includes("macmini");
}

function label(): string {
	const machine = isMacmini() ? "macmini" : "macbook";
	const terminal = process.env.HC_TERMINAL_ID?.trim() ? "herdr-core" : "native-shell";
	return `current terminal: ${machine} ${terminal} terminal`;
}

export default function (pi: ExtensionAPI) {
	// 启动、新会话、切会话、fork、`/reload` 都会再发一次 session_start，
	// 所以在 reload 之后这一行也会自动重建，不需要额外的事件。
	pi.on("session_start", async (_event, ctx: ExtensionContext) => {
		try {
			ctx.ui.setStatus(STATUS_KEY, label());
		} catch {
			// 非交互模式（print / json / rpc）没有 footer：静默放行
		}
	});
}
