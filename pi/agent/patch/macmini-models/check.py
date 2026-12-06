#!/usr/bin/env python3
"""macmini 可用模型两档清单的校验 / 连通测试。

2026-12-01 用户立：macmini 上能用的模型分两档——
  - defaultModels（默认名单）：无需用户授权即可用；
  - authorizedModels（授权名单）：需用户当轮明确授权才可用（命令末尾 # AI_AUTHORIZED_MODEL）。
2026-12-06 起移除额度查询与隧道检查：清单里的模型不做自动额度探测，check.py 只校验清单格式与实测连通。

用法：
  python3 check.py           # 校验两档清单格式并打印
  python3 check.py --ping    # 另外在 macmini 上逐个实测可用性

改清单：直接编辑 allowlist.json（守卫实时读取，无需重启会话）。
"""

import json
import subprocess
import sys
from pathlib import Path

ALLOWLIST = Path.home() / ".pi/agent/patch/macmini-models/allowlist.json"
REMOTE = "mac-mini"
PI = "/Users/mac/.local/node/bin/pi"


def load() -> dict:
    try:
        data = json.loads(ALLOWLIST.read_text(encoding="utf-8"))
    except FileNotFoundError:
        print(f"❌ 清单文件不存在：{ALLOWLIST}")
        sys.exit(1)
    except json.JSONDecodeError as e:
        print(f"❌ 清单不是合法 JSON：{e}")
        sys.exit(1)
    result = {}
    for key in ("defaultModels", "authorizedModels"):
        items = data.get(key)
        if not isinstance(items, list):
            print(f"❌ 清单缺少 {key} 数组")
            sys.exit(1)
        if key == "defaultModels" and not items:
            print("❌ defaultModels 不能为空（macmini 至少要有可用模型）")
            sys.exit(1)
        bad = [m for m in items if not isinstance(m, dict) or not str(m.get("model", "")).strip()]
        if bad:
            print(f"❌ {key} 有 {len(bad)} 个条目缺少 model 字段：{bad}")
            sys.exit(1)
        result[key] = items
    return result


def ping(model: str) -> bool:
    cmd = f"{PI} -p 'Reply with exactly: PING-OK' --model {model}"
    try:
        r = subprocess.run(
            ["ssh", REMOTE, f"cd /tmp && {cmd}"],
            capture_output=True, text=True, timeout=180,
        )
        out = (r.stdout or "").strip()
        ok = "PING-OK" in out
        print(f"  {'✅' if ok else '❌'} {model}  (exit={r.returncode})")
        if not ok:
            tail = (out or (r.stderr or "").strip())[-300:]
            print(f"     输出：{tail}")
        return ok
    except subprocess.TimeoutExpired:
        print(f"  ❌ {model}  （超时 180s）")
        return False
    except Exception as e:
        print(f"  ❌ {model}  （{e}）")
        return False


def main() -> None:
    spec = load()
    print(f"清单：{ALLOWLIST}")
    for key, label in (("defaultModels", "默认名单（无需授权）"), ("authorizedModels", "授权名单（需用户当轮明确授权）")):
        items = spec[key]
        print(f"\n{label}：{len(items)} 个")
        for m in items:
            extra = f"  思考等级 {m['thinking']}" if m.get("thinking") else ""
            print(f"  - {m['model']}  ({m.get('display', '')}){extra}")
    if "--ping" in sys.argv:
        print("\nmacmini 实测：")
        results = []
        for key in ("defaultModels", "authorizedModels"):
            for m in spec[key]:
                results.append(ping(m["model"]))
        if not results or not all(results):
            print("\n❌ 有模型跑不通：附上错误原文向用户汇报，不要自行改用名单外的模型顶替。")
            sys.exit(1)
        print("\n✅ 两档清单内模型全部可用")
    else:
        print("\n✅ 清单格式正确（加 --ping 可实测）")


if __name__ == "__main__":
    main()
