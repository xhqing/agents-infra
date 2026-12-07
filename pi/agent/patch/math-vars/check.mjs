#!/usr/bin/env node
/**
 * 数学变量「先定义后使用」检查器（2026-12-07 用户立规）。
 *
 * 规则：文档里的数学符号，必须在**首次使用之前**有文字说明——「X 是 / 为 /
 * 表示 / 记为…」，或者它本身就是等式左边被定义（`X = …`），或者出现在记号表里。
 * 只有「上文说了是什么」才算数；先写公式、下一行再解释，按规则算违规。
 *
 * 检查对象：Markdown 里的 LaTeX 公式（`$…$` 与 `$$…$$`）。代码块、行内代码、
 * 标题行（`#` 开头）都先剔除，避免把 shell 的 `$VAR`、标题里的公式当违规。
 *
 * 检查范围：**希腊字母 + 单个大写拉丁字母**。这是最容易「凭空出现」的一类
 * （σ、μ、α、β、Σ、D、S…）；`n`、`s`、`x` 这类小写单字母在上下文里自明，不检查。
 *
 * 用法：
 *   node check.mjs file.md [file2.md …]     # 人读输出，有违规时退出码 1
 *   node check.mjs --json file.md           # 机器读
 *
 * 豁免（三条，从窄到宽）：
 *   - 行内注释 `<!-- math-vars-ok: T,P -->`：给该文件加白名单；
 *   - 行内注释 `<!-- math-vars: off -->`：整份跳过；
 *   - 全局白名单：`~/.pi/agent/state/math-vars.json` 的 `allow` 数组。
 *
 * 内建豁免（通用记号，不按「变量」对待）：期望算子 `E[·]`、假设记号 `H_0/H_1`、
 * 卡方记号 `χ²`、各类函数名（ln / log / exp / max…）。
 */

import { readFileSync, existsSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

const GREEK = new Set([
	"alpha", "beta", "gamma", "delta", "epsilon", "varepsilon", "zeta", "eta",
	"theta", "vartheta", "iota", "kappa", "lambda", "mu", "nu", "xi", "pi",
	"varpi", "rho", "varrho", "sigma", "varsigma", "tau", "upsilon", "phi",
	"varphi", "chi", "psi", "omega",
	"Gamma", "Delta", "Theta", "Lambda", "Xi", "Pi", "Sigma", "Upsilon", "Phi",
	"Psi", "Omega",
]);

const FUNCS = new Set([
	"ln", "log", "lg", "exp", "sin", "cos", "tan", "cot", "sec", "csc",
	"arcsin", "arccos", "arctan", "sinh", "cosh", "tanh", "max", "min", "sup",
	"inf", "lim", "sum", "prod", "int", "iint", "oint", "partial", "nabla",
	"sqrt", "frac", "dfrac", "tfrac", "binom", "overline", "underline",
	"operatorname", "text", "textrm", "textbf", "textit", "mathrm", "mathbf",
	"mathbb", "mathcal", "boldsymbol", "left", "right", "big", "Big", "bigl",
	"bigr", "Bigl", "Bigr", "underbrace", "overbrace", "boxed", "cdots",
	"ldots", "dots", "dotsc", "cdot", "times", "div", "pm", "mp", "approx",
	"neq", "ne", "leq", "le", "geq", "ge", "ll", "gg", "sim", "simeq", "equiv",
	"propto", "in", "notin", "subset", "cup", "cap", "infty", "forall",
	"exists", "langle", "rangle", "lvert", "rvert", "mid", "quad", "qquad",
	"begin", "end", "hline",
]);

/** 内建豁免：通用记号（不是本文档的变量）。 */
const BUILTIN_ALLOW = new Set(["E", "H", "\\chi"]);

const UNICODE = {
	alpha: "α", beta: "β", gamma: "γ", delta: "δ", epsilon: "ϵ",
	varepsilon: "ε", zeta: "ζ", eta: "η", theta: "θ", iota: "ι", kappa: "κ",
	lambda: "λ", mu: "μ", nu: "ν", xi: "ξ", pi: "π", rho: "ρ", sigma: "σ",
	tau: "τ", upsilon: "υ", phi: "ϕ", varphi: "φ", chi: "χ", psi: "ψ",
	omega: "ω", Gamma: "Γ", Delta: "Δ", Theta: "Θ", Lambda: "Λ", Xi: "Ξ",
	Pi: "Π", Sigma: "Σ", Upsilon: "Υ", Phi: "Φ", Psi: "Ψ", Omega: "Ω",
};

/** 符号后紧跟的定义动词。 */
const AFTER_VERB = /^\s*(?:（[^）]{0,24}）)?\s*(?:是|为|即|表示|代表|记为|记作|指|定义为|分别|等)/;

/** 符号前出现的定义引导词（含「显著性水平 α」这类固定说法）。 */
const BEFORE_VERB = /(?:记|记作|记为|为|是|设|令|定义|其中|符号|水平|系数|参数|分布|假设|检验|统计量|下标|上标)[^。；\n]{0,24}$/;

function escapeRe(s) {
	return String(s).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function loadGlobalAllow() {
	try {
		const p = join(homedir(), ".pi", "agent", "state", "math-vars.json");
		if (!existsSync(p)) return [];
		const data = JSON.parse(readFileSync(p, "utf8"));
		return Array.isArray(data?.allow) ? data.allow.map(String) : [];
	} catch {
		return [];
	}
}

/** 剔除围栏代码块、行内代码、标题行（保留换行以维持行号）。 */
function stripNonProse(text) {
	const blank = (s) => s.replace(/[^\n]/g, "");
	let out = text
		.replace(/```[\s\S]*?```/g, blank)
		.replace(/~~~[\s\S]*?~~~/g, blank)
		.replace(/`[^`\n]*`/g, (m) => " ".repeat(m.length));
	// 标题行里的公式不参与检查
	out = out.replace(/^#{1,6}[^\n]*$/gm, blank);
	return out;
}

/** 找出所有公式片段：{ start, end, math }。 */
function findMath(text) {
	const spans = [];
	let i = 0;
	while (i < text.length) {
		const ch = text[i];
		if (ch === "\\") { i += 2; continue; }
		if (ch !== "$") { i += 1; continue; }
		const display = text[i + 1] === "$";
		const open = display ? "$$" : "$";
		let j = i + open.length;
		while (j < text.length) {
			if (text[j] === "\\") { j += 2; continue; }
			if (text.startsWith(open, j)) break;
			j += 1;
		}
		if (j >= text.length) break;
		const end = j + open.length;
		spans.push({ start: i, end, math: text.slice(i + open.length, j) });
		i = end;
	}
	return spans;
}

/** 从一个公式里抽出待检查符号（希腊字母 + 单个大写字母）。 */
function symbolsIn(math) {
	let s = math
		.replace(/\\text\{[^}]*\}/g, " ")
		.replace(/\\operatorname\{[^}]*\}/g, " ")
		.replace(/\\mathrm\{[^}]*\}/g, " ");
	// 去掉上下标：s_D → s、D_t → D
	s = s.replace(/[_^]\{[^{}]*\}/g, " ").replace(/[_^][A-Za-z0-9]/g, " ");
	const out = [];
	const re = /\\([A-Za-z]+)|([A-Za-z])/g;
	let m;
	while ((m = re.exec(s))) {
		if (m[1]) {
			const name = m[1];
			if (FUNCS.has(name) && !GREEK.has(name)) continue;
			if (GREEK.has(name)) out.push(`\\${name}`);
			continue;
		}
		const letter = m[2];
		if (letter >= "A" && letter <= "Z") {
			// 函数名：`SE(`、`Cov(` 这类大写开头的调用，不是变量
			const rest = s.slice(re.lastIndex);
			// `N(…)`、`SE(…)`、`N\!\left(…)` 这类调用按函数名处理
			if (/^[A-Za-z]{0,2}\s*(?:\\!|\\,)?\s*(?:\\left)?\s*\(/.test(rest)) continue;
			out.push(letter);
		}
	}
	return out;
}

function formsOf(key) {
	if (key.startsWith("\\")) {
		const name = key.slice(1);
		const uni = UNICODE[name];
		return uni ? [key, uni] : [key];
	}
	return [key];
}

/** 按文件名豁免：变更日志是「引用历史文字」的地方，不按数学文档要求。 */
export function skipFile(path) {
	const name = String(path).split("/").pop() || "";
	return /^changelog(?:[._-]local)?\.md$/i.test(name);
}

export function checkText(rawText, options = {}) {
	const text = stripNonProse(rawText);
	const allow = new Set([...BUILTIN_ALLOW, ...(options.allow ?? []), ...loadGlobalAllow()]);

	if (/<!--\s*math-vars:\s*off\s*-->/i.test(text)) return { skipped: true, violations: [] };
	const okMatch = text.match(/<!--\s*math-vars-ok:\s*([^-]+?)\s*-->/i);
	if (okMatch) for (const item of okMatch[1].split(/[,，\s]+/)) if (item) allow.add(item);

	const firstSeen = new Map();
	for (const span of findMath(text)) {
		for (const key of symbolsIn(span.math)) {
			if (!firstSeen.has(key)) firstSeen.set(key, { span, key });
		}
	}

	const violations = [];
	for (const [key, { span }] of firstSeen) {
		if (allow.has(key) || allow.has(key.replace(/^\\/, ""))) continue;
		const forms = formsOf(key);
		const alt = forms.map(escapeRe).join("|");
		const line = text.slice(0, span.start).split("\n").length;

		// ① 公式本身是定义式：`X = …`
		const stripped = span.math.replace(/[_^]\{[^{}]*\}/g, "").replace(/[_^][A-Za-z0-9]/g, "");
		const LHS = new RegExp(
			`^\\s*(?:${alt})\\s*(?:[_^]\\{?[A-Za-z0-9,\\s]+}?)?\\s*(?:=|\\\\approx|\\\\equiv|\\\\triangleq|\\\\leftarrow|\\\\in)`,
		);
		if (LHS.test(stripped)) continue;

		// ② 紧邻说明：后跟定义动词，或前有「记 / 设 / 水平 …」
		const before = text.slice(Math.max(0, span.start - 40), span.start);
		const after = text.slice(span.end, Math.min(text.length, span.end + 40));
		if (AFTER_VERB.test(after) || BEFORE_VERB.test(before)) continue;

		// ③ 前 12 行内有定义式
		const lineStart = text.lastIndexOf("\n", span.start - 1) + 1;
		let windowStart = lineStart;
		for (let n = 0; n < 12; n += 1) {
			const prev = text.lastIndexOf("\n", windowStart - 1);
			if (prev < 0) { windowStart = 0; break; }
			windowStart = prev;
		}
		const windowText = text.slice(windowStart, span.start);
		const DEF = new RegExp(`(?:${alt})\\s*(?:=|\\\\approx|\\\\equiv|\\\\triangleq)`);
		let defined = false;
		for (const w of findMath(windowText)) {
			const ws = w.math.replace(/[_^]\{[^{}]*\}/g, "").replace(/[_^][A-Za-z0-9]/g, "");
			if (LHS.test(ws) || DEF.test(ws)) { defined = true; break; }
		}
		if (defined) continue;

		// ④ 记号表：所在行是 `| $符号$ | 含义 |`
		const rowStart = text.lastIndexOf("\n", span.start - 1) + 1;
		let rowEnd = text.indexOf("\n", span.end);
		if (rowEnd < 0) rowEnd = text.length;
		const row = text.slice(rowStart, rowEnd);
		if (/^\s*\|/.test(row) && new RegExp(`\\$[^$]*(?:${alt})[^$]*\\$`).test(row)) continue;

		violations.push({ symbol: key, line, snippet: snippetAt(text, span.start) });
	}
	return { skipped: false, violations };
}

function snippetAt(text, pos) {
	const start = text.lastIndexOf("\n", pos - 1) + 1;
	const end = text.indexOf("\n", pos);
	const line = text.slice(start, end < 0 ? text.length : end).trim();
	return line.length > 120 ? `${line.slice(0, 117)}…` : line;
}

function main() {
	const argv = process.argv.slice(2);
	const json = argv.includes("--json");
	const files = argv.filter((a) => a !== "--json");
	if (files.length === 0) {
		console.error("用法：node check.mjs [--json] <file.md …>");
		process.exit(2);
	}
	let badFiles = 0;
	let badTotal = 0;
	const report = [];
	for (const file of files) {
		let text = "";
		try {
			text = readFileSync(file, "utf8");
		} catch (err) {
			console.error(`读取失败：${file}（${err.message}）`);
			badFiles += 1;
			continue;
		}
		if (skipFile(file)) continue;
		const { violations, skipped } = checkText(text);
		if (skipped || violations.length === 0) continue;
		badFiles += 1;
		badTotal += violations.length;
		report.push({ file, violations });
	}
	if (json) {
		console.log(JSON.stringify(report, null, 2));
	} else {
		for (const { file, violations } of report) {
			console.log(`\n${file}`);
			for (const v of violations) {
				console.log(`  第 ${v.line} 行  符号 ${v.symbol}  未先定义`);
				console.log(`    ${v.snippet}`);
			}
		}
		if (badFiles > 0) console.log(`\n共 ${badFiles} 个文件、${badTotal} 处违规。`);
	}
	process.exit(badFiles > 0 ? 1 : 0);
}

if (import.meta.url === `file://${process.argv[1]}`) main();
