#!/usr/bin/env python3
"""macmini 模型选择：只从「默认名单」里挑；授权名单只展示、不自动选。

2026-12-01 用户把 macmini 可用模型改成两档：
  - 默认名单（allowlist.json 的 defaultModels）：无需授权即可用，pick.py 从这里挑；
  - 授权名单（authorizedModels）：需用户当轮明确同意才可用，pick.py 不自动选它，
    只在报告里列出，供用户授权后手动指定。

2026-12-06 起移除额度查询（原从本机端点探测额度）——名单里的模型不做自动额度探测，
pick.py 直接按顺序取默认名单第一项；
跑不通时由调用方（AI）停下来向用户汇报原因，不得自行改用名单外的模型顶替。

用法：
  python3 pick.py                        # 打印两档名单，并给出本次该用哪个
  python3 pick.py --json                 # 同上，机器可读
  python3 pick.py --check-model <model>  # 守卫/排查用：默认名单内 exit 0，否则非 0
"""

import json
import sys
import time
from pathlib import Path

AGENT = Path.home() / ".pi" / "agent"
ALLOWLIST = AGENT / "patch" / "macmini-models" / "allowlist.json"


def load_json_file(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def die(msg: str) -> None:
    print(f"❌ {msg}")
    sys.exit(2)


def load_allowlist() -> dict:
    try:
        data = load_json_file(ALLOWLIST)
    except FileNotFoundError:
        die(f"清单文件不存在：{ALLOWLIST}")
    except Exception as exc:
        die(f"清单不是合法 JSON：{exc}")
    if not isinstance(data.get("defaultModels"), list) or not data["defaultModels"]:
        die("清单缺少非空的 defaultModels 数组")
    if not isinstance(data.get("authorizedModels"), list):
        die("清单缺少 authorizedModels 数组（可以为空）")
    return {"default": data["defaultModels"], "authorized": data["authorizedModels"]}


def rows_of(entries: list, tier: str) -> list:
    out = []
    for entry in entries:
        name = str(entry.get("model") or "").strip()
        if not name:
            continue
        out.append(
            {
                "model": name,
                "display": entry.get("display") or "",
                "thinking": entry.get("thinking") or None,
                "tier": tier,
            }
        )
    return out


def evaluate() -> dict:
    spec = load_allowlist()
    default_rows = rows_of(spec["default"], "default")
    authorized_rows = rows_of(spec["authorized"], "authorized")
    chosen_row = default_rows[0] if default_rows else None
    chosen = chosen_row["model"] if chosen_row else None
    if chosen:
        reason = "默认名单第一项（不做额度探测；跑不通就向用户汇报，不要自行换模型）"
    else:
        reason = "默认名单为空——停下来向用户汇报，不得自行改用名单外模型"
    return {
        "at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "defaultRows": default_rows,
        "authorizedRows": authorized_rows,
        "usable": [r["model"] for r in default_rows],
        "chosen": chosen,
        "chosenThinking": chosen_row["thinking"] if chosen_row else None,
        "reason": reason,
    }


def launch_cmd(model: str, thinking: str | None) -> str:
    return f"pi -n <名字> --model {model}" + (f" --thinking {thinking}" if thinking else "")


def cmd_report(as_json: bool) -> None:
    result = evaluate()
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    print(f"清单：{ALLOWLIST}")
    print(f"读取于 {result['at']}")
    print("\n默认名单（无需授权）：")
    for row in result["defaultRows"]:
        extra = f"  思考等级 {row['thinking']}" if row["thinking"] else ""
        print(f"  ✅ {row['model']:<48} {row['display']}{extra}")
    print("\n授权名单（需用户当轮明确授权，命令末尾加 # AI_AUTHORIZED_MODEL）：")
    if not result["authorizedRows"]:
        print("  （空）")
    for row in result["authorizedRows"]:
        extra = f"  思考等级 {row['thinking']}" if row["thinking"] else ""
        print(f"  ⛔ {row['model']:<48} {row['display']}{extra}")
    if result["chosen"]:
        print(f"\n👉 本次用：{result['chosen']}")
        print(f"   原因：{result['reason']}")
        print(f"   启动：{launch_cmd(result['chosen'], result['chosenThinking'])}")
    else:
        print(f"\n❌ {result['reason']}")


def cmd_check_model(model: str) -> None:
    result = evaluate()
    names = [r["model"] for r in result["defaultRows"]]
    if model in names:
        print(f"✅ {model} 在默认名单内，无需授权")
        sys.exit(0)
    auth = [r["model"] for r in result["authorizedRows"]]
    if model in auth:
        print(f"⛔ {model} 在授权名单内：必须用户当轮明确同意，命令末尾加 # AI_AUTHORIZED_MODEL")
        sys.exit(1)
    print(f"❌ {model} 不在两个名单里。默认名单：{', '.join(names)}；授权名单：{', '.join(auth) or '空'}")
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
