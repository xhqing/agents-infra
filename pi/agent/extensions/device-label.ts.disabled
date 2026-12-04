/**
 * 底部状态栏常驻设备标识（2026-12-04 用户立）。
 *
 * 用户反馈：在 macmini 上开的 pi 会话与本机会话长得一样，看截图分不出设备；同时需要
 * 一眼看出当前终端是不是 herdr-core。用 `ctx.ui.setStatus` 在 footer 常驻两行信息
 * （官方文档：setStatus 跨渲染保留，适合模式 / 环境标识），会话结束自动消失。
 *
 * 判定：
 *   - 设备：hostname 含 mac-mini / macmini → macmini；否则本机 MacBook
 *     （与 `macmini-use/classify.ts` 同口径，避免两处判断不一致）；
 *   - 终端：herdr-core 在终端里注入 `HC_TERMINAL_ID`（见 `hc --skill`），有值就是
 *     herdr-core 终端，并把终端 ID 一并显示；没有则标注「非 herdr-core 终端」。
 *
 * 两端都显示：本机显示「💻 MacBook（本机）」，macmini 显示「🖥 macmini（算力机）」，
 * 所以「没写 macmini」不等于信息缺失——本机也有明确标注。
 */

import { hostname } from "node:os";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";

const STATUS_KEY = "device-info";

function isMacmini(host: string = hostname()): boolean {
	const h = host.toLowerCase();
	return h.includes("mac-mini") || h.includes("macmini");
}

export default function (pi: ExtensionAPI) {
	pi.on("session_start", async (_event, ctx: ExtensionContext) => {
		try {
			const device = isMacmini() ? "🖥 macmini（算力机）" : "💻 MacBook（本机）";
			const hcId = process.env.HC_TERMINAL_ID?.trim();
			const terminal = hcId ? `herdr-core ${hcId}` : "非 herdr-core 终端";
			ctx.ui.setStatus(STATUS_KEY, `${device} · ${terminal}`);
		} catch {
			// 非交互模式（print / json）没有 footer：静默放行
		}
	});
}
