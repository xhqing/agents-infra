#!/usr/bin/env python3
"""macmini 模型选择：只从「默认名单」里挑还有额度的；授权名单只展示、不自动选。

2026-12-01 用户把 macmini 可用模型改成两档：
  - 默认名单（allowlist.json 的 defaultModels）：无需授权即可用，pick.py 从这里挑；
  - 授权名单（authorizedModels）：需用户当轮明确同意才可用，pick.py 不自动选它，
    只在报告里列出，供用户授权后手动指定。
原来的「默认名单全没额度就自动走 tokenplus 兜底」同时取消——不再自动切到付费模型。

额度判定口径与 pi 扩展 `extensions/magpie-quota.ts` 一致（数据来自 magpie 本机端点）：
  - 剩余比例 = remaining / (used + remaining)，`limit` 字段不可靠（trae-cn 实测对不上）；
  - 一个 provider 多个额度窗口时，全部窗口剩余 <= 0 才算「没额度」；
  - 没有额度窗口的 provider（opencode-zen-free、cline）视为「无额度信息」，按可用处理；
  - magpie 连不上 → 所有 magpie 模型都视为不可用，停下来汇报，不自动换模型。

用法：
  python3 pick.py                        # 打印两档模型额度，并给出本次该用哪个
  python3 pick.py --json                 # 同上，机器可读
  python3 pick.py --check-model <model>  # 守卫/排查用：默认名单内 exit 0，否则非 0
"""

import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

AGENT = Path.home() / ".pi" / "agent"
ALLOWLIST = AGENT / "patch" / "macmini-models" / "allowlist.json"
MODELS_JSON = AGENT / "models.json"
CACHE_FILE = Path("/tmp/pi-macmini-models-cache.json")
CACHE_TTL = 45
DEFAULT_BASE = "http://127.0.0.1:3425"
TIMEOUT = 4


def magpie_root() -> str:
    try:
        cfg = json.loads(MODELS_JSON.read_text(encoding="utf-8"))
        url = ((cfg.get("providers") or {}).get("magpie") or {}).get("baseUrl")
        if isinstance(url, str) and url.strip() and "$" not in url:
            url = url.strip().rstrip("/")
            return url[:-3] if url.endswith("/v1") else url
    except Exception:
        pass
    return DEFAULT_BASE


def load_json_file(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def fetch(url: str):
    req = urllib.request.Request(url, headers={"Authorization": "Bearer magpie"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8"))


def get_live(force: bool = False) -> dict:
    """取 magpie 的额度 + 模型目录，带 45 秒磁盘缓存（守卫与 AI 都会调，避免重复请求）。"""
    now = time.time()
    if not force:
        try:
            cached = load_json_file(CACHE_FILE)
            if now - float(cached.get("at", 0)) < CACHE_TTL:
                return cached
        except Exception:
            pass
    root = magpie_root()
    data = {"at": now, "root": root, "error": None, "quotas": None, "models": None}
    try:
        data["quotas"] = fetch(root + "/v1/magpie/quotas").get("data") or []
        data["models"] = fetch(root + "/v1/models").get("data") or []
    except (urllib.error.URLError, OSError, ValueError) as exc:
        data["error"] = f"{type(exc).__name__}: {exc}"
    try:
        CACHE_FILE.write_text(json.dumps(data), encoding="utf-8")
    except Exception:
        pass
    return data


def window_info(win: dict) -> dict:
    used = win.get("used") if isinstance(win.get("used"), (int, float)) else None
    remaining = win.get("remaining") if isinstance(win.get("remaining"), (int, float)) else None
    limit = win.get("limit") if isinstance(win.get("limit"), (int, float)) else None
    if used is not None and remaining is not None and (used + remaining) > 0:
        pct = remaining / (used + remaining) * 100
    elif remaining is not None and limit:
        pct = remaining / limit * 100
    elif used is not None:
        pct = max(0.0, 100.0 - used)
    elif remaining is not None:
        pct = 100.0 if remaining > 0 else 0.0
    else:
        pct = 100.0
    exhausted = (remaining <= 0) if remaining is not None else (pct <= 0)
    return {
        "name": win.get("name") or "额度",
        "pct": max(0.0, min(100.0, pct)),
        "exhausted": exhausted,
        "resetsAt": win.get("resetsAt") if isinstance(win.get("resetsAt"), str) else None,
    }


def provider_state(entry: dict) -> dict:
    windows = [w for w in (entry.get("windows") or []) if isinstance(w, dict)]
    if not windows:
        return {"level": "unknown", "detail": "无额度信息"}
    infos = [window_info(w) for w in windows]
    worst = min(infos, key=lambda w: w["pct"])
    if all(w["exhausted"] for w in infos):
        reset = ""
        if worst["resetsAt"]:
            reset = f"（{worst['resetsAt'][5:10]} 重置）"
        what = f"{len(infos)} 个额度包均耗尽" if len(infos) > 1 else f"{worst['name']} 耗尽"
        return {"level": "dead", "detail": what + reset}
    return {"level": "ok", "detail": f"{worst['name']} 剩余 {round(worst['pct'])}%"}


def build_states(live: dict) -> tuple[dict, dict]:
    owners = {}
    for item in live.get("models") or []:
        mid = item.get("id")
        owned = item.get("owned_by")
        if isinstance(mid, str) and isinstance(owned, str) and owned:
            owners[mid] = owned
    states = {}
    for item in live.get("quotas") or []:
        name = item.get("provider")
        if isinstance(name, str) and name:
            states[name] = provider_state(item)
    return owners, states


def model_state(model: str, owners: dict, states: dict, live: dict) -> dict:
    if "/" not in model:
        return {"level": "unknown", "detail": "模型名缺少 provider 前缀"}
    provider, rest = model.split("/", 1)
    if provider != "magpie":
        return {"level": "unknown", "detail": "不在 magpie 额度体系内（需用户授权，无法自动判定额度）"}
    if live.get("error"):
        return {"level": "down", "detail": "magpie 读不到额度：" + live["error"]}
    owner = owners.get(rest)
    if not owner:
        return {"level": "unknown", "detail": "未匹配到额度来源"}
    state = states.get(owner)
    if not state:
        return {"level": "unknown", "detail": f"{owner} 无额度信息"}
    return {"level": state["level"], "detail": f"{owner} {state['detail']}"}


def load_allowlist() -> dict:
    try:
        data = load_json_file(ALLOWLIST)
    except FileNotFoundError:
        die(f"清单文件不存在：{ALLOWLIST}")
    except Exception as exc:
        die(f"清单不是合法 JSON：{exc}")
    for key in ("defaultModels", "authorizedModels"):
        if not isinstance(data.get(key), list) or not data[key]:
            die(f"清单缺少非空的 {key} 数组")
    return {"default": data["defaultModels"], "authorized": data["authorizedModels"]}


def die(msg: str) -> None:
    print(f"❌ {msg}")
    sys.exit(2)


def evaluate() -> dict:
    spec = load_allowlist()
    live = get_live()
    owners, states = build_states(live)

    def rows_of(entries: list) -> list:
        out = []
        for entry in entries:
            name = str(entry.get("model") or "").strip()
            if not name:
                continue
            state = model_state(name, owners, states, live)
            out.append({"model": name, "display": entry.get("display") or "", **state})
        return out

    default_rows = rows_of(spec["default"])
    authorized_rows = rows_of(spec["authorized"])
    usable = [r for r in default_rows if r["level"] in ("ok", "unknown")]
    chosen = usable[0]["model"] if usable else None
    if chosen:
        reason = "默认名单内还有可用额度"
    else:
        reason = "默认名单内模型全部没有额度——停下来向用户汇报；如用户明确授权，可用授权名单里的模型"
    return {
        "at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "magpie": live.get("root"),
        "magpieError": live.get("error"),
        "defaultRows": default_rows,
        "authorizedRows": authorized_rows,
        "usable": [r["model"] for r in usable],
        "chosen": chosen,
        "reason": reason,
    }


def cmd_report(as_json: bool) -> None:
    result = evaluate()
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    mark = {"ok": "✅", "dead": "⛔", "unknown": "❔", "down": "⚠️"}
    print(f"清单：{ALLOWLIST}")
    print(f"额度读取于 {result['at']}（magpie：{result['magpie']}）")
    if result["magpieError"]:
        print(f"⚠️ magpie 额度读取失败：{result['magpieError']}")
    print("\n默认名单（无需授权）：")
    for row in result["defaultRows"]:
        print(f"  {mark.get(row['level'], '?')} {row['model']:<48} {row['detail']}")
    print("\n授权名单（需用户当轮明确授权，命令末尾加 # AI_AUTHORIZED_MODEL）：")
    for row in result["authorizedRows"]:
        print(f"  {mark.get(row['level'], '?')} {row['model']:<48} {row['detail']}")
    if result["chosen"]:
        print(f"\n👉 本次用：{result['chosen']}")
        print(f"   原因：{result['reason']}")
        print(f"   启动：pi -n <名字> --model {result['chosen']}")
    else:
        print(f"\n❌ {result['reason']}")


def cmd_check_model(model: str) -> None:
    result = evaluate()
    names = [r["model"] for r in result["defaultRows"]]
    if model in names:
        row = next(r for r in result["defaultRows"] if r["model"] == model)
        print(f"✅ {model} 在默认名单内（{row['detail']}），无需授权")
        sys.exit(0)
    auth = [r["model"] for r in result["authorizedRows"]]
    if model in auth:
        print(f"⛔ {model} 在授权名单内：必须用户当轮明确同意，命令末尾加 # AI_AUTHORIZED_MODEL")
        sys.exit(1)
    print(f"❌ {model} 不在两个名单里。默认名单：{', '.join(names)}；授权名单：{', '.join(auth)}")
    sys.exit(1)


def main() -> None:
    args = sys.argv[1:]
    if "--check-model" in args:
        idx = args.index("--check-model")
        if idx + 1 >= len(args):
            print("❌ --check-model 后面要跟模型名")
            sys.exit(2)
        cmd_check_model(args[idx + 1])
        return
    cmd_report("--json" in args)


if __name__ == "__main__":
    main()
