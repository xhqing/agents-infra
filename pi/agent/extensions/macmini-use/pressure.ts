/**
 * 本机内存压力采样（2026-12-06 用户立）。
 *
 * 为什么单列一个文件：`classify.ts` 保持纯函数、可单测；真正调系统命令的部分放这里。
 * 指标选两个 macOS 自带的：
 *   - `memory_pressure -Q` 的「System-wide memory free percentage」——Apple 自己的压力口径；
 *   - `sysctl -n vm.swapusage` 的已用 / 总量——swap 吃满就是终端被 Jetsam 杀的土壤。
 *
 * 采样成本 ~20-40ms，因此缓存 30 秒；中途迁移监视器每 45 秒看一次，命中的都是缓存值，
 * 不会把采样本身变成负担。任何一项失败都退回可用的那项；全失败返回 null（按「轻」处理，
 * 与旧行为一致——守卫异常不能阻塞会话）。
 */

import { execFileSync } from "node:child_process";
import { freemem, totalmem } from "node:os";
import type { PressureSample } from "./classify.ts";

const CACHE_MS = 30_000;

let cache: { at: number; sample: PressureSample } | null = null;

function readSwap(): { usedMB: number; totalMB: number } | null {
	try {
		const out = execFileSync("/usr/sbin/sysctl", ["-n", "vm.swapusage"], {
			encoding: "utf8",
			timeout: 3_000,
		});
		const total = out.match(/total\s*=\s*([\d.]+)M/);
		const used = out.match(/used\s*=\s*([\d.]+)M/);
		if (!total || !used) return null;
		return { usedMB: Number(used[1]), totalMB: Number(total[1]) };
	} catch {
		return null;
	}
}

function readFreePct(): number {
	try {
		const out = execFileSync("/usr/bin/memory_pressure", ["-Q"], {
			encoding: "utf8",
			timeout: 5_000,
		});
		const m = out.match(/free percentage:\s*(\d+)\s*%/i);
		if (m) return Number(m[1]);
	} catch {
		// 下面用 os.freemem 兜底
	}
	const total = totalmem();
	const free = freemem();
	if (!total || total <= 0) return -1;
	return Math.round((free / total) * 100);
}

/** 读一次内存压力（默认走 30 秒缓存；`force` 跳过缓存）。 */
export function readPressure(force = false, now = Date.now()): PressureSample | null {
	if (!force && cache && now - cache.at < CACHE_MS) return cache.sample;
	const swap = readSwap();
	const freePct = readFreePct();
	if (!swap && freePct < 0) return cache?.sample ?? null;
	const sample: PressureSample = {
		freePct,
		swapUsedMB: swap?.usedMB ?? 0,
		swapTotalMB: swap?.totalMB ?? 0,
	};
	cache = { at: now, sample };
	return sample;
}

/** 供提示语使用的一行摘要。 */
export function describePressure(sample: PressureSample | null): string {
	if (!sample) return "内存压力：采样失败（按轻处理）";
	const parts = [`可用 ${sample.freePct >= 0 ? `${sample.freePct}%` : "未知"}`];
	if (sample.swapTotalMB > 0) {
		parts.push(`swap ${(sample.swapUsedMB / 1024).toFixed(1)}/${(sample.swapTotalMB / 1024).toFixed(1)}GB`);
	}
	return `内存压力：${parts.join("、")}`;
}
