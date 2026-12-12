#!/usr/bin/env python3
"""按 provider 提交视频生成任务，轮询并下载结果。

设计上的两条硬约束：
1. 余额不足直接退出（退出码 2），不重试、不换模型、不降档。
2. 不做自动 fallback：provider 由 route.py 的决策给出，本脚本只执行。

用法：
    python3 run.py --provider h3 --prompt "..." --image first.png:first \
        --duration 10 --resolution 768 --out out.mp4
    python3 run.py --provider magi2 --prompt "..." --image a.png:ref \
        --image b.png:first --duration 10 --out out.mp4

环境变量：
    MINIMAX_API_KEY   H3 密钥（国内站）
    SAND_API_KEY      MAGI-2 密钥
    MINIMAX_API_BASE  可选，默认 https://api.minimax.cn
    SAND_API_BASE     可选，默认 https://api.sand.ai
"""

import argparse
import json
import mimetypes
import os
import sys
import time
import urllib.error
import urllib.request
import uuid

TIMEOUT = 60
SUCCEEDED = {"succeeded", "success", "completed"}
FAILED = {"failed", "error", "cancelled"}

EXIT_BALANCE = 2

KNOWN_ROLES = {"first", "last", "ref"}


def split_role(item):
    """把 "路径:role" 拆开；URL 里的冒号不会被误当成 role 分隔符。"""
    head, _, tail = item.rpartition(":")
    if tail in KNOWN_ROLES:
        return head, tail
    return item, "ref"


def fail(msg, code=1):
    print(f"错误：{msg}", file=sys.stderr)
    sys.exit(code)


def request_json(method, url, key, payload=None):
    data = None
    headers = {"Authorization": f"Bearer {key}"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        body = err.read().decode("utf-8", "replace")
        try:
            parsed = json.loads(body)
        except json.JSONDecodeError:
            parsed = {"raw": body}
        return {"_http_status": err.code, **parsed}


def upload_asset(base, key, path):
    boundary = uuid.uuid4().hex
    filename = os.path.basename(path)
    mime = mimetypes.guess_type(path)[0] or "application/octet-stream"
    with open(path, "rb") as fh:
        content = fh.read()
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        f"Content-Type: {mime}\r\n\r\n"
    ).encode("utf-8") + content + f"\r\n--{boundary}--\r\n".encode("utf-8")
    req = urllib.request.Request(
        f"{base}/v1/assets",
        data=body,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT * 3) as resp:
            return json.loads(resp.read().decode("utf-8"))["id"]
    except urllib.error.HTTPError as err:
        fail(f"素材上传失败 HTTP {err.code}：{err.read().decode('utf-8', 'replace')}")


def download(url, out):
    req = urllib.request.Request(url)
    with urllib.request.urlopen(req, timeout=TIMEOUT * 5) as resp:
        data = resp.read()
    with open(out, "wb") as fh:
        fh.write(data)
    print(f"已保存：{out}（{len(data) / 1024 / 1024:.1f} MB）")


def poll(fetch, interval, timeout_s):
    start = time.time()
    while time.time() - start < timeout_s:
        state = fetch()
        status = str(state.get("status", "")).lower()
        if status in SUCCEEDED:
            return state
        if status in FAILED:
            fail(f"生成失败：{json.dumps(state.get('error') or state, ensure_ascii=False)}")
        print(f"  状态 {status or '等待中'}，{interval} 秒后重试")
        time.sleep(interval)
    fail(f"等待超时（{timeout_s} 秒），任务可能仍在远端运行")


def h3_run(args):
    key = os.environ.get("MINIMAX_API_KEY")
    if not key:
        fail("缺少 MINIMAX_API_KEY")
    base = os.environ.get("MINIMAX_API_BASE", "https://api.minimax.cn")

    roles = {"first": "first_frame", "last": "last_frame", "ref": "reference_image"}
    content = [{"type": "text", "text": args.prompt}]
    for item in args.image or []:
        path, role = split_role(item)
        if role not in roles:
            fail(f"未知 role：{role}，可用 first / last / ref")
        if not path.startswith(("http://", "https://")):
            fail(
                "H3 只接受公网可访问的图片 URL，不接受本地路径或 base64。"
                "先把图片传到可公开访问的地址，再用 --image https://...:"
                + role
            )
        content.append({"type": "image_url", "image_url": {"url": path}, "role": roles[role]})
    for item in args.video or []:
        content.append({"type": "video_url", "video_url": {"url": item}, "role": "reference_video"})
    for item in args.audio or []:
        content.append({"type": "audio_url", "audio_url": {"url": item}, "role": "reference_audio"})

    payload = {
        "model": args.model or "MiniMax-H3",
        "content": content,
        "resolution": args.resolution or "768P",
        "duration": args.duration,
        "ratio": args.ratio,
    }
    created = request_json("POST", f"{base}/v2/video_generation", key, payload)
    resp = created.get("base_resp") or {}
    if resp.get("status_code") == 1008:
        fail(
            "MiniMax 余额不足（status_code 1008）。已停止，未切换模型、未降档。"
            "充值后重新执行；充值页 https://platform.minimax.cn/user-center/payment/balance",
            EXIT_BALANCE,
        )
    if created.get("_http_status") or resp.get("status_code"):
        fail(f"提交失败：{json.dumps(created, ensure_ascii=False)}")
    task_id = created.get("task_id") or (created.get("task") or {}).get("id")
    if not task_id:
        fail(f"未拿到 task_id：{json.dumps(created, ensure_ascii=False)}")
    print(f"H3 任务已提交：{task_id}")

    def fetch():
        state = request_json("GET", f"{base}/v2/query/video_generation/{task_id}", key)
        return state.get("task") or state

    done = poll(fetch, args.interval, args.timeout)
    url = (done.get("content") or {}).get("url")
    if not url:
        fail(f"任务完成但没拿到视频地址：{json.dumps(done, ensure_ascii=False)}")
    download(url, args.out)


def magi_run(args):
    key = os.environ.get("SAND_API_KEY")
    if not key:
        fail("缺少 SAND_API_KEY")
    base = os.environ.get("SAND_API_BASE", "https://api.sand.ai")

    frames = []
    refs = []
    for item in args.image or []:
        path, role = split_role(item)
        if role in ("first", "last"):
            if path.startswith(("http://", "https://")):
                frames.append(("url", path, role))
            else:
                if not os.path.exists(path):
                    fail(f"找不到文件：{path}")
                frames.append(("asset", upload_asset(base, key, path), role))
        elif role == "ref":
            refs.append((path, role))
        else:
            fail(f"未知 role：{role}，可用 first / last / ref")

    if frames:
        if refs:
            fail("首尾帧与参考图互斥，需拆成两次生成")
        content = []
        if args.prompt:
            content.append({"type": "text", "text": args.prompt})
        for kind, value, role in frames:
            url = value if kind == "url" else f"asset://{value}"
            content.append(
                {
                    "type": "image_url",
                    "role": "first_frame" if role == "first" else "last_frame",
                    "image_url": {"url": url},
                }
            )
        payload = {
            "model": args.model or "magi-2",
            "content": content,
            "duration": args.duration,
            "aspect_ratio": args.ratio,
        }
        created = request_json(
            "POST", f"{base}/compatible/ark/api/v3/contents/generations/tasks", key, payload
        )
        task_id = created.get("id")
    else:
        parts = [{"type": "text", "text": args.prompt}]
        for path, _ in refs:
            if path.startswith(("http://", "https://")):
                parts.append({"type": "reference_image", "image": {"url": path}})
            else:
                if not os.path.exists(path):
                    fail(f"找不到文件：{path}")
                asset_id = upload_asset(base, key, path)
                parts.append({"type": "reference_image", "image": {"assetId": str(asset_id)}})
        payload = {
            "model": args.model or "magi-2",
            "parts": parts,
            "duration": args.duration,
            "aspectRatio": args.ratio,
        }
        created = request_json("POST", f"{base}/v2/generations", key, payload)
        task_id = created.get("id")

    if created.get("code") == "insufficient_credits":
        fail(
            "MAGI-2 余额不足（insufficient_credits）。已停止，未切换模型、未降档。"
            "充值后重新执行；充值页 https://platform.sand.ai/app/buy-credits/",
            EXIT_BALANCE,
        )
    if not task_id:
        fail(f"提交失败：{json.dumps(created, ensure_ascii=False)}")
    print(f"MAGI-2 任务已提交：{task_id}")

    def fetch():
        return request_json("GET", f"{base}/v2/generations/{task_id}", key)

    done = poll(fetch, args.interval, args.timeout)
    url = (done.get("output") or {}).get("videoUrl")
    if not url:
        fail(f"任务完成但没拿到视频地址：{json.dumps(done, ensure_ascii=False)}")
    download(url, args.out)


def main():
    parser = argparse.ArgumentParser(description="提交视频生成任务并下载结果")
    parser.add_argument("--provider", choices=["h3", "magi2"], required=True)
    parser.add_argument("--prompt", required=True)
    parser.add_argument(
        "--image",
        action="append",
        metavar="路径:role",
        help="可重复。role 取 first / last / ref；省略 role 视为 ref。H3 只接受公网 URL",
    )
    parser.add_argument("--video", action="append", help="参考视频，仅 H3，公网 URL")
    parser.add_argument("--audio", action="append", help="参考音频，仅 H3，公网 URL")
    parser.add_argument("--duration", type=int, required=True)
    parser.add_argument("--resolution", help="H3 用：480P / 768P / 2K；MAGI-2 固定 1080p")
    parser.add_argument("--ratio", default="16:9")
    parser.add_argument("--model", help="覆盖默认模型名")
    parser.add_argument("--out", required=True, help="输出文件路径")
    parser.add_argument("--interval", type=int, default=8, help="轮询间隔秒数")
    parser.add_argument("--timeout", type=int, default=3600, help="最长等待秒数")
    args = parser.parse_args()

    if args.provider == "h3":
        if args.duration > 15:
            fail("H3 单条最长 15 秒，超过请改用 MAGI-2")
        h3_run(args)
    else:
        if args.duration > 30:
            fail("MAGI-2 单条最长 30 秒")
        magi_run(args)


if __name__ == "__main__":
    main()
