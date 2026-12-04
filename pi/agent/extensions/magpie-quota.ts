/**
 * magpie 模型额度标注：/mq 选择器（行内带额度状态）。
 *
 * 起因（2026-11-14 用户提出）：在 pi 里切 magpie 模型时，希望模型后面直接看到
 * 「额度是否已经耗尽」，免得切到一个没额度的模型白等一次请求。用户原话：
 * 「在pi里面选magpie的模型的时候能否在后面备注额度是否已经耗尽的信息，
 *   magpie上面可能有相关的信息，但是我切模型是直接在pi这边切，需要后面标注
 *   才比较方便选择」
 *
 * 为什么不改造内置 /model：
 *   1. 内置选择器每行只渲染 `model.id [provider]`，配置里的 `name` 只在底部
 *      「Model Name:」详情行显示，没法给整列加标注（见 pi dist 的
 *      modes/interactive/components/model-selector.js）；
 *   2. 内置交互命令不允许扩展覆盖——同名扩展命令会被跳过并告警。
 *   所以这里提供独立选择器 /mq：可用额度排在前面，行内直接标状态。
 *   footer 状态行的额度提示已于 2026-12-04 按用户要求取消（底部常驻提示没意义），
 *   要查额度用 /mq 或 /mq list。
 *
 * 数据来源（magpie 本机端点，无需 auth）：
 *   GET /v1/magpie/quotas  → 每个上游 provider 的额度窗口（used / remaining / resetsAt）
 *   GET /v1/models         → 模型的 owned_by、pricing、是否路由组
 *   模型请求的响应头        → X-Magpie-Provider：这次请求实际落在哪个上游
 *   magpie 只跑在本机（127.0.0.1:3425），macmini 通过 SSH 反向隧道映射同一地址，
 *   所以两端都用同一个 baseUrl。
 *
 * 额度归属（2026-12-04 修订。起因：当时的 footer 一直显示「workbuddy 剩余 100%」从不变化——
 * auto/* 是路由组，/v1/models 给的 owned_by 只是静态标签，实际由 magpie 落到任一上游，
 * 当时 auto/glm-5.4 走的是 workbuddy-ai，看的却是不常用的 workbuddy；上游额度耗尽后 magpie
 * 还会切到别的上游）。按可信度取三级：
 *   1. 本会话该模型最近一次成功响应的 X-Magpie-Provider（after_provider_response，最准）；
 *   2. 还没请求过的路由组：取 quotas 里 last=true 的上游推测，前提是它提供同族模型、
 *      命中在 10 分钟内（标 ≈，第一次请求后自动换成第 1 级）；
 *   3. 其余退回 owned_by。
 *
 * 额度口径（实测各 provider 的字段）：
 *   - used + remaining 才是总量（trae-cn 的 limit 字段与 remaining 对不上，不能直接用）；
 *     剩余比例 = remaining / (used + remaining)；
 *   - 窗口带 limit 时换算成绝对值显示（如「剩 154.89/160」）：只显示整数百分比时，
 *     500 额度的计划用掉 2.5 之前都显示 100%，看不出变化；
 *   - aside=true 的窗口是拆分项（workbuddy-ai 的 Credits / Extra credits 是 Total credits
 *     的组成部分），有非 aside 窗口时只在非 aside 窗口里取最紧的一个；
 *   - 一个 provider 可能有多个额度窗口（codearts 有三个积分包），
 *     全部窗口剩余 <= 0 才算「耗尽」，否则按剩余最少的窗口提示；
 *   - pricing 全为 0 的模型免费、不扣 credits，不显示额度（它的额度本来就不会变）；
 *   - 没有额度窗口的 provider（opencode-zen-free、cline）视为「无额度信息」，
 *     按可用处理、排在中间。
 *
 * 命令：/mq [过滤词]  打开带额度标注的 magpie 模型选择器
 *      /mq list      只打印各 provider 额度摘要，不开选择器
 */

import { readFileSync } from "node:fs";
import { join } from "node:path";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { DynamicBorder, getAgentDir } from "pi-coding-agent";
import { Container, Input, Spacer, Text } from "pi-tui";

const PROVIDER = "magpie";
const DEFAULT_BASE = "http://127.0.0.1:3425";
const QUOTA_TTL_MS = 20_000;
const CATALOG_TTL_MS = 10 * 60_000;
/** 「按最近命中推测上游」只认这段时间内的命中（留出两台机器的时钟偏差） */
const RECENT_SERVED_MS = 10 * 60_000;
const FETCH_TIMEOUT_MS = 5_000;

type Level = "ok" | "dead" | "unknown";
/** 额度归属的依据：本会话响应头 > 最近命中的上游（推测）> 模型目录的 owned_by */
type RouteSource = "served" | "recent" | "owned" | "none";

interface WindowInfo {
	name: string;
	remainingPct: number;
	exhausted: boolean;
	resetsAt?: string;
	aside: boolean;
	/** 绝对剩余与总量；窗口带 limit 时才有 */
	remainingAbs?: number;
	limitAbs?: number;
}

interface ProviderState {
	level: Level;
	/** 一句话明细，如「剩 499.89/500」「Credits 耗尽（12-31 重置）」 */
	detail: string;
	windows: WindowInfo[];
	lastServedAt?: string;
	/** magpie 标记：最近一次请求（任意模型）落在这个上游 */
	last?: boolean;
}

interface ModelInfo {
	/** /v1/models 的 owned_by；路由组的这只是静态标签 */
	owner: string;
	/** pricing 全为 0 */
	free: boolean;
	/** magpie 路由组（auto/*），实际落到的上游由 magpie 决定 */
	group: boolean;
}

interface Snapshot {
	at: number;
	providers: Map<string, ProviderState>;
	models: Map<string, ModelInfo>;
	/** 模型族（id 去掉 provider 前缀）→ 提供它的上游 provider */
	family: Map<string, string[]>;
	error?: string;
}

interface ModelState {
	level: Level;
	/** 归属到的上游 provider；没归属到为空串 */
	provider: string;
	source: RouteSource;
	free: boolean;
	detail: string;
}

function magpieBase(): string {
	const fromEnv = process.env.MAGPIE_BASE_URL;
	if (fromEnv && fromEnv.trim()) return fromEnv.trim().replace(/\/+$/, "");
	try {
		const raw = readFileSync(join(getAgentDir(), "models.json"), "utf8");
		const cfg = JSON.parse(raw) as { providers?: Record<string, { baseUrl?: unknown }> };
		const url = cfg.providers?.[PROVIDER]?.baseUrl;
		if (typeof url === "string" && url.trim() && !url.includes("$")) return url.trim().replace(/\/+$/, "");
	} catch {
		// 读不到配置就用默认地址
	}
	return DEFAULT_BASE;
}

// models.json 的 magpie baseUrl 是 OpenAI 风格地址（…:3425/v1），
// magpie 自己的管理端点挂在根上（/v1/magpie/quotas、/v1/models），所以先去尾再拼。
function endpoints(): { quotas: string; models: string } {
	let root = magpieBase();
	if (root.endsWith("/v1")) root = root.slice(0, -3);
	return { quotas: root + "/v1/magpie/quotas", models: root + "/v1/models" };
}

async function getJson(url: string): Promise<unknown> {
	const res = await fetch(url, {
		headers: { Authorization: "Bearer magpie" },
		signal: AbortSignal.timeout(FETCH_TIMEOUT_MS),
	});
	if (!res.ok) throw new Error("HTTP " + res.status);
	return res.json();
}

function num(value: unknown): number | undefined {
	return typeof value === "number" && Number.isFinite(value) ? value : undefined;
}

function fmtReset(iso: string): string {
	const t = Date.parse(iso);
	if (!Number.isFinite(t)) return "";
	const d = new Date(t);
	const pad = (n: number) => String(n).padStart(2, "0");
	return pad(d.getMonth() + 1) + "-" + pad(d.getDate());
}

function fmtClock(iso: string): string {
	const t = Date.parse(iso);
	if (!Number.isFinite(t)) return "";
	return new Date(t).toLocaleTimeString("zh-CN", { hour12: false, hour: "2-digit", minute: "2-digit" });
}

/** 最多两位小数，去掉尾零 */
function fmtNum(value: number): string {
	return String(Math.round(value * 100) / 100);
}

/** 百分比保留一位小数；没到 100% 时不进位成 100% */
function fmtPct(pct: number): string {
	if (pct >= 100) return "100%";
	const rounded = Math.round(pct * 10) / 10;
	return (rounded >= 100 ? 99.9 : rounded) + "%";
}

function windowInfo(raw: Record<string, unknown>): WindowInfo {
	const used = num(raw.used);
	const remainingRaw = num(raw.remaining);
	let remainingPct: number;
	if (used !== undefined && remainingRaw !== undefined && used + remainingRaw > 0) {
		remainingPct = (remainingRaw / (used + remainingRaw)) * 100;
	} else if (remainingRaw !== undefined && num(raw.limit)) {
		remainingPct = (remainingRaw / (num(raw.limit) as number)) * 100;
	} else if (used !== undefined) {
		remainingPct = Math.max(0, 100 - used);
	} else if (remainingRaw !== undefined) {
		remainingPct = remainingRaw > 0 ? 100 : 0;
	} else {
		remainingPct = 100;
	}
	const exhausted = remainingRaw !== undefined ? remainingRaw <= 0 : remainingPct <= 0;
	const pct = Math.max(0, Math.min(100, remainingPct));
	const limit = num(raw.limit);
	const amount = num(raw.amount);
	let remainingAbs: number | undefined;
	if (limit !== undefined && limit > 0) {
		// display 是「amount / limit」，优先用它；缺 amount 时按比例换算
		remainingAbs = amount !== undefined ? Math.max(0, limit - amount) : (limit * pct) / 100;
	}
	return {
		name: typeof raw.name === "string" && raw.name ? raw.name : "额度",
		remainingPct: pct,
		exhausted,
		resetsAt: typeof raw.resetsAt === "string" ? raw.resetsAt : undefined,
		aside: raw.aside === true,
		remainingAbs,
		limitAbs: limit !== undefined && limit > 0 ? limit : undefined,
	};
}

function pickWorst(windows: WindowInfo[]): WindowInfo {
	return windows.reduce((a, b) => (b.remainingPct <= a.remainingPct ? b : a));
}

/** withName：同一 provider 有多个并列额度包时要带包名，单窗口时省掉 */
function windowText(window: WindowInfo, withName: boolean): string {
	const reset = window.resetsAt ? "（" + fmtReset(window.resetsAt) + " 重置）" : "";
	const left =
		window.remainingAbs !== undefined && window.limitAbs !== undefined
			? fmtNum(window.remainingAbs) + "/" + fmtNum(window.limitAbs)
			: fmtPct(window.remainingPct);
	const body = window.exhausted ? "耗尽" + reset : "剩 " + left;
	return withName ? window.name + " " + body : body;
}

function deriveProviderState(raw: Record<string, unknown>): ProviderState {
	const windows = (Array.isArray(raw.windows) ? (raw.windows as Record<string, unknown>[]) : []).filter(Boolean).map(windowInfo);
	const lastServedAt = typeof raw.lastServedAt === "string" ? raw.lastServedAt : undefined;
	const last = raw.last === true;
	if (windows.length === 0) return { level: "unknown", detail: "无额度信息", windows, lastServedAt, last };
	const worst = pickWorst(windows);
	if (windows.every((w) => w.exhausted)) {
		const reset = worst.resetsAt ? "（" + fmtReset(worst.resetsAt) + " 重置）" : "";
		const what = windows.length > 1 ? windows.length + " 个额度包均耗尽" : worst.name + " 耗尽";
		return { level: "dead", detail: what + reset, windows, lastServedAt, last };
	}
	const headline = windows.filter((w) => !w.aside);
	const pool = headline.length > 0 ? headline : windows;
	return { level: "ok", detail: windowText(pickWorst(pool), pool.length > 1), windows, lastServedAt, last };
}

function isFree(pricing: unknown): boolean {
	if (!pricing || typeof pricing !== "object") return false;
	const p = pricing as Record<string, unknown>;
	const parse = (value: unknown): number => {
		if (typeof value === "number") return value;
		return typeof value === "string" && value.trim() ? Number(value) : NaN;
	};
	return parse(p.prompt) === 0 && parse(p.completion) === 0;
}

let cached: Snapshot | null = null;
let inflight: Promise<Snapshot> | null = null;
let catalogAt = 0;

async function loadSnapshot(force = false): Promise<Snapshot> {
	const now = Date.now();
	if (!force && cached && now - cached.at < QUOTA_TTL_MS) return cached;
	if (inflight) return inflight;
	inflight = (async (): Promise<Snapshot> => {
		const base = endpoints();
		const providers = new Map<string, ProviderState>();
		const models = new Map(cached?.models ?? []);
		const family = new Map(cached?.family ?? []);
		let error: string | undefined;
		try {
			const payload = (await getJson(base.quotas)) as { data?: Record<string, unknown>[] };
			for (const item of payload.data ?? []) {
				const name = item?.provider;
				if (typeof name === "string" && name) providers.set(name, deriveProviderState(item));
			}
		} catch (err) {
			error = err instanceof Error ? err.message : String(err);
		}
		if (models.size === 0 || now - catalogAt > CATALOG_TTL_MS) {
			try {
				const payload = (await getJson(base.models)) as { data?: Record<string, unknown>[] };
				const nextModels = new Map<string, ModelInfo>();
				const nextFamily = new Map<string, string[]>();
				for (const item of payload.data ?? []) {
					const id = item?.id;
					const ownerName = item?.owned_by;
					if (typeof id !== "string" || !id || typeof ownerName !== "string" || !ownerName) continue;
					nextModels.set(id, {
						owner: ownerName,
						free: isFree(item.pricing),
						group: id.startsWith("auto/") || String(item.magpie_label ?? "").includes("routing group"),
					});
					const slash = id.indexOf("/");
					const familyName = slash >= 0 ? id.slice(slash + 1) : id;
					nextFamily.set(familyName, [...(nextFamily.get(familyName) ?? []), ownerName]);
				}
				if (nextModels.size > 0) {
					models.clear();
					for (const [id, info] of nextModels) models.set(id, info);
					family.clear();
					for (const [name, members] of nextFamily) family.set(name, members);
					catalogAt = Date.now();
				}
			} catch {
				// 目录拿不到就沿用旧映射；一条都没有时下面按「未知」处理
			}
		}
		const snapshot: Snapshot = { at: Date.now(), providers, models, family, error };
		cached = snapshot;
		return snapshot;
	})().finally(() => {
		inflight = null;
	});
	return inflight;
}

// 本会话各模型最近一次成功响应实际命中的上游：model id → provider（/mq 行内用它替代 ≈ 推测）
const served = new Map<string, string>();

function resolveRoute(snapshot: Snapshot, modelId: string): { provider: string; source: RouteSource } {
	const servedBy = served.get(modelId);
	if (servedBy) return { provider: servedBy, source: "served" };
	const info = snapshot.models.get(modelId);
	if (info?.group) {
		const slash = modelId.indexOf("/");
		const members = snapshot.family.get(slash >= 0 ? modelId.slice(slash + 1) : modelId) ?? [];
		const now = Date.now();
		for (const [name, state] of snapshot.providers) {
			const at = state.lastServedAt ? Date.parse(state.lastServedAt) : NaN;
			if (state.last && Number.isFinite(at) && Math.abs(now - at) <= RECENT_SERVED_MS && members.includes(name)) {
				return { provider: name, source: "recent" };
			}
		}
	}
	return info?.owner ? { provider: info.owner, source: "owned" } : { provider: "", source: "none" };
}

function stateForModel(snapshot: Snapshot, modelId: string): ModelState {
	const info = snapshot.models.get(modelId);
	const route = resolveRoute(snapshot, modelId);
	const base = { provider: route.provider, source: route.source, free: info?.free ?? false };
	if (base.free) return { level: "ok", ...base, detail: "免费 · 不扣 credits" };
	if (!route.provider) {
		return { level: "unknown", ...base, detail: snapshot.error ? "额度接口无响应" : "未匹配到额度来源" };
	}
	const provider = snapshot.providers.get(route.provider);
	if (!provider) {
		const detail = snapshot.error && snapshot.providers.size === 0 ? "额度接口无响应" : "无额度信息";
		return { level: "unknown", ...base, detail };
	}
	return { level: provider.level, ...base, detail: provider.detail };
}

function rankOf(level: Level): number {
	if (level === "ok") return 0;
	if (level === "unknown") return 1;
	return 2;
}

/** 上游名前的 ≈ 表示「尚未请求、按最近命中推测」 */
function prefixOf(state: ModelState): string {
	if (!state.provider) return "";
	return (state.source === "recent" ? "≈" : "") + state.provider + (state.free ? " · " : " ");
}

function rowLabel(state: ModelState): string {
	return prefixOf(state) + state.detail;
}

interface Row {
	model: { provider: string; id: string; name?: string };
	state: ModelState;
}

function buildRows(ctx: ExtensionContext, snapshot: Snapshot): Row[] {
	const current = ctx.model;
	const models = ctx.modelRegistry
		.getAvailable()
		.filter((model) => model.provider === PROVIDER)
		.map((model) => ({ model: { provider: model.provider, id: model.id, name: model.name }, state: stateForModel(snapshot, model.id) }));
	models.sort((a, b) => {
		const byLevel = rankOf(a.state.level) - rankOf(b.state.level);
		if (byLevel !== 0) return byLevel;
		const aCurrent = current?.provider === a.model.provider && current?.id === a.model.id;
		const bCurrent = current?.provider === b.model.provider && current?.id === b.model.id;
		if (aCurrent !== bCurrent) return aCurrent ? -1 : 1;
		return a.model.id.localeCompare(b.model.id);
	});
	return models;
}

function rowText(row: Row, isSelected: boolean, isCurrent: boolean, theme: any): string {
	const cursor = isSelected ? "→ " : "  ";
	const marker = isCurrent ? "✓ " : "  ";
	const idText = isSelected ? theme.fg("accent", row.model.id) : row.model.id;
	const mark = row.state.level === "dead" ? "⛔" : row.state.level === "ok" ? (row.state.free ? "🆓" : "✅") : "❔";
	const color = row.state.level === "dead" ? "error" : row.state.level === "ok" ? "success" : "dim";
	return cursor + marker + idText + "  " + theme.fg(color, mark + " " + rowLabel(row.state));
}

async function openPicker(pi: ExtensionAPI, ctx: ExtensionContext, snapshot: Snapshot, initialQuery: string): Promise<void> {
	const rows = buildRows(ctx, snapshot);
	if (rows.length === 0) {
		ctx.ui.notify("没有可用的 magpie 模型（检查 models.json 里的 magpie provider）", "warning");
		return;
	}
	const stamp = new Date(snapshot.at).toLocaleTimeString("zh-CN", { hour12: false });
	const picked = await ctx.ui.custom<string | null>((tui, theme, keybindings, done) => {
		const container = new Container();
		const input = new Input();
		const list = new Container();
		let query = initialQuery;
		let index = 0;
		let filtered: Row[] = rows;

		const refilter = () => {
			const q = query.trim().toLowerCase();
			if (!q) {
				filtered = rows;
			} else {
				filtered = rows.filter((row) => (row.model.id + " " + rowLabel(row.state)).toLowerCase().includes(q));
			}
			index = Math.min(index, Math.max(0, filtered.length - 1));
			renderList();
		};

		const renderList = () => {
			list.clear();
			if (filtered.length === 0) {
				list.addChild(new Text(theme.fg("muted", "  没有匹配的模型"), 0, 0));
				return;
			}
			const maxVisible = 12;
			const start = Math.max(0, Math.min(index - Math.floor(maxVisible / 2), filtered.length - maxVisible));
			const end = Math.min(start + maxVisible, filtered.length);
			for (let i = start; i < end; i++) {
				const row = filtered[i];
				if (!row) continue;
				const isCurrent = ctx.model?.provider === row.model.provider && ctx.model?.id === row.model.id;
				list.addChild(new Text(rowText(row, i === index, isCurrent, theme), 0, 0));
			}
			if (start > 0 || end < filtered.length) {
				list.addChild(new Text(theme.fg("muted", "  (" + (index + 1) + "/" + filtered.length + ")"), 0, 0));
			}
		};

		if (initialQuery) input.setValue(initialQuery);
		input.onSubmit = () => {
			const row = filtered[index];
			if (row) done(row.model.id);
		};

		container.addChild(new DynamicBorder());
		container.addChild(new Spacer(1));
		container.addChild(new Text(theme.fg("muted", "  magpie 模型 · 额度读取于 " + stamp + (snapshot.error ? "（额度接口异常：" + snapshot.error + "）" : "")), 0, 0));
		container.addChild(new Spacer(1));
		container.addChild(input);
		container.addChild(new Spacer(1));
		container.addChild(list);
		container.addChild(new Spacer(1));
		container.addChild(new Text(theme.fg("dim", "  ↑↓ 选择 · enter 切换 · esc 取消 · 输入过滤（可用额度在前，耗尽的排最后；≈ 为尚未请求、按最近命中推测的上游）"), 0, 0));
		container.addChild(new DynamicBorder());

		renderList();

		return {
			render: (width: number) => container.render(width),
			invalidate: () => container.invalidate(),
			handleInput: (data: string) => {
				if (keybindings.matches(data, "tui.select.up")) {
					if (filtered.length > 0) index = index === 0 ? filtered.length - 1 : index - 1;
					renderList();
					tui.requestRender();
					return;
				}
				if (keybindings.matches(data, "tui.select.down")) {
					if (filtered.length > 0) index = index === filtered.length - 1 ? 0 : index + 1;
					renderList();
					tui.requestRender();
					return;
				}
				if (keybindings.matches(data, "tui.select.confirm")) {
					const row = filtered[index];
					if (row) done(row.model.id);
					return;
				}
				if (keybindings.matches(data, "tui.select.cancel")) {
					done(null);
					return;
				}
				input.handleInput(data);
				const next = input.getValue();
				if (next !== query) {
					query = next;
					index = 0;
					refilter();
				}
				tui.requestRender();
			},
		};
	});

	if (!picked) return;
	await switchModel(pi, ctx, picked);
}

async function switchModel(pi: ExtensionAPI, ctx: ExtensionContext, modelId: string): Promise<void> {
	const model = ctx.modelRegistry.find(PROVIDER, modelId);
	if (!model) {
		ctx.ui.notify("找不到模型 " + modelId, "error");
		return;
	}
	const switched = await pi.setModel(model);
	if (!switched) ctx.ui.notify("切换到 " + modelId + " 失败（检查 magpie 是否在运行）", "error");
}

function header(headers: Record<string, string>, name: string): string {
	const direct = headers[name];
	if (typeof direct === "string") return direct;
	const key = Object.keys(headers).find((k) => k.toLowerCase() === name);
	const value = key ? headers[key] : undefined;
	return typeof value === "string" ? value : "";
}

function summaryText(snapshot: Snapshot): string {
	const lines: string[] = [];
	if (snapshot.error) lines.push("额度接口异常：" + snapshot.error);
	const entries = [...snapshot.providers.entries()].sort((a, b) => rankOf(a[1].level) - rankOf(b[1].level));
	for (const [name, state] of entries) {
		const mark = state.level === "dead" ? "⛔" : state.level === "ok" ? "✅" : "❔";
		const windows = state.windows.map((window) => windowText(window, true)).join("；");
		const clock = state.last && state.lastServedAt ? fmtClock(state.lastServedAt) : "";
		const recent = clock ? " · 最近命中 " + clock : "";
		lines.push(mark + " " + name + "：" + (windows || state.detail) + recent);
	}
	if (entries.length === 0) lines.push("没有额度数据");
	return lines.join("\n");
}

export default function magpieQuota(pi: ExtensionAPI): void {
	pi.registerCommand("mq", {
		description: "选择 magpie 模型（带额度状态标注）",
		handler: async (args, ctx) => {
			const argument = (args ?? "").trim();
			const snapshot = await loadSnapshot(true);
			if (argument.toLowerCase() === "list") {
				ctx.ui.notify(summaryText(snapshot), "info");
				return;
			}
			if (!ctx.hasUI) {
				ctx.ui.notify(summaryText(snapshot), "info");
				return;
			}
			await openPicker(pi, ctx, snapshot, argument);
		},
	});

	pi.on("session_start", async () => {
		served.clear();
	});

	// 每次模型请求的响应头里有实际命中的上游（auto/* 路由组会落到不同上游），
	// 记下来让 /mq 对「本会话用过的模型」直接显示真实上游、而不是 ≈ 推测值
	pi.on("after_provider_response", (event, ctx) => {
		const model = ctx.model;
		if (!model || model.provider !== PROVIDER || event.status >= 400) return;
		const provider = header(event.headers, "x-magpie-provider");
		if (provider) served.set(model.id, provider);
	});
}
