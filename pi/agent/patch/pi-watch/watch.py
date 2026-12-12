#!/usr/bin/env python3
"""pi-watch —— 记录本机 pi 进程的死因证据。

为什么需要（2026-12-12 起）
--------------------------
hl-review 的 pi 会话（pid 7133）在 16:53 一次工具调用途中被 SIGKILL，事后查不出凶手：
没有崩溃报告、没有 JetsamEvent、没有 `memory high watermark` 记录、任何 shell 与 pi
会话里也没有 kill 命令。unified log 在这台机器上被裁得很厉害（kernel 全天只剩 31 行），
事后补证据基本走不通——只能**事先持续采样、进程消失时当场取证**。

它做什么（纯标准库，无第三方依赖）
--------------------------------
1. 常驻（LaunchAgent），每 15 秒采样一次：内核内存压力等级、swap、可用内存，以及每个
   pi 进程的 RSS；写入 `samples.jsonl`（环形，超 2MB 轮转）。这是「死的时候内存什么状态」
   的唯一来源——unified log 查不到历史。
2. 发现某个 pi 进程消失时，在「最后见到它 −3 分钟」到「现在 +45 秒」的窗口里抓证据：
   - `ReportCrash` 的 `memory high watermark` 记录（内核高水位杀）
   - 该时段新生成的 `JetsamEvent-*.ips` 里有没有这个 pid（jetsam 内存回收）
   - 该 pid 的崩溃报告（`.ips`，按 pid / procPath 精确匹配）
   - unified log 里提到该 pid 的行
   - 死前最后几次采样、死亡时刻的压力 / 前台 app、cmux 里该会话的 hook 状态
3. 归因写 `events.log`（人读）与 `events.jsonl`（机读）；**有硬证据或压力危急才发通知**，
   否则只记日志——避免每次正常退出都吵人。

判「死了」的条件（防误报）
-----------------------
连续 2 轮（≈30 秒）看不到，并且 `kill(pid, 0)` 复核确认进程不存在，才算消失；单独一轮
`ps` 抖动 / 超时不算。`ps` 整体失败时跳过本轮判定，只在状态翻转时记一条 WARN。

用法
----
  watch.py daemon        # LaunchAgent 常驻入口
  watch.py once          # 跑一轮采样并打印（调试）
  watch.py status        # 当前 pi 进程 + 内存状态 + 最近采样与事件
  watch.py log [-n 20]   # 最近事件
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import signal as signal_mod
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

HOME = Path.home()
STATE_DIR = Path(os.environ.get("PI_WATCH_STATE", str(HOME / ".local/state/pi-watch")))
STATE_FILE = STATE_DIR / "state.json"
SAMPLES_FILE = STATE_DIR / "samples.jsonl"
EVENT_LOG = STATE_DIR / "events.log"
EVENT_JSONL = STATE_DIR / "events.jsonl"
CONFIG_FILE = STATE_DIR / "config.json"
LOCK_FILE = STATE_DIR / "daemon.lock"

MAX_SAMPLES_BYTES = 2 * 1024 * 1024
MAX_EVENT_BYTES = 1024 * 1024
SAMPLE_KEEP = 60          # 内存里保留最近 60 个采样（15 秒 × 60 = 15 分钟）
MISS_LIMIT = 2            # 连续 2 轮（≈30 秒）看不到才进入复核
MISS_FORCE = 8            # 连续 8 轮仍复核不到「不存在」：按消失处理（防 pid 复用时永远判定不了）
DEATH_WINDOW_BEFORE = 180 # 取证窗口：最后见到它之前 3 分钟
DEATH_WINDOW_AFTER = 45   # 取证窗口：现在之后 45 秒（给 ReportCrash 落盘留余量）
MAX_LOG_LINES = 8

JETSAM_DIRS = [
    HOME / "Library/Logs/DiagnosticReports",
    Path("/Library/Logs/DiagnosticReports"),
    Path("/Library/Logs/DiagnosticReports/Retired"),
]
CRASH_DIRS = [
    HOME / "Library/Logs/DiagnosticReports",
    Path("/Library/Logs/DiagnosticReports"),
]
CMUX_HOOK_STORE = HOME / ".cmuxterm/pi-hook-sessions.json"
GHOSTTY_WATCH_NOTIFY = HOME / ".pi/agent/patch/ghostty-watch/watch.py"

DEFAULT_CONFIG = {"interval": 15, "notify": True, "match_extra": ""}
TSD_FORMAT = "%Y-%m-%d %H:%M:%S"

_samples: list[dict] = []       # 环形：只在内存里保留最近 SAMPLE_KEEP 条
_lock = threading.Lock()
_state_lock = threading.Lock()
_death_threads: dict[int, threading.Thread] = {}
_last_scan_warned = False


# ---------- 基础工具 ----------

def now_str(ts: float | None = None) -> str:
    return datetime.fromtimestamp(ts if ts is not None else time.time()).strftime(TSD_FORMAT)


def run(cmd: list[str], timeout: float = 20.0) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.stdout or ""
    except Exception:
        return ""


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text())
    except Exception:
        return default


def save_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1))
    tmp.replace(path)


def config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    loaded = load_json(CONFIG_FILE, {})
    if isinstance(loaded, dict):
        cfg.update({k: v for k, v in loaded.items() if k in DEFAULT_CONFIG})
    env_interval = os.environ.get("PI_WATCH_INTERVAL")
    if env_interval:
        try:
            cfg["interval"] = max(5, int(env_interval))
        except ValueError:
            pass
    return cfg


def ensure_dirs() -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)


def rotate(path: Path, limit: int) -> None:
    try:
        if path.exists() and path.stat().st_size > limit:
            path.replace(path.with_name(path.name + ".1"))
    except Exception:
        pass


def fmt_duration(seconds: float | None) -> str:
    if seconds is None or seconds < 0:
        return "?"
    seconds = int(seconds)
    d, rem = divmod(seconds, 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    if d:
        return f"{d}天{h}小时{m}分"
    if h:
        return f"{h}小时{m}分"
    if m:
        return f"{m}分{s}秒"
    return f"{s}秒"


# ---------- 内存状态 ----------

def memory_state() -> dict:
    level = 0
    out = run(["sysctl", "-n", "kern.memorystatus_vm_pressure_level"], timeout=5).strip()
    try:
        level = int(out)
    except ValueError:
        level = 0

    swap_total = swap_used = 0.0
    swap_out = run(["sysctl", "-n", "vm.swapusage"], timeout=5)
    m = re.search(r"total = ([\d.]+)M\s+used = ([\d.]+)M", swap_out)
    if m:
        swap_total, swap_used = float(m.group(1)), float(m.group(2))

    avail_pct = None
    mp = run(["memory_pressure", "-Q"], timeout=5)
    mm = re.search(r"free percentage:\s*(\d+)%", mp)
    if mm:
        avail_pct = int(mm.group(1))
    else:
        try:
            page_size = 16384
            pages: dict[str, int] = {}
            for line in run(["vm_stat"], timeout=5).splitlines():
                mm2 = re.search(r"page size of (\d+) bytes", line)
                if mm2:
                    page_size = int(mm2.group(1))
                    continue
                mm2 = re.match(r"Pages ([A-Za-z ]+):\s+(\d+)", line)
                if mm2:
                    pages[mm2.group(1).strip().lower()] = int(mm2.group(2))
            total_bytes = int(run(["sysctl", "-n", "hw.memsize"], timeout=5).strip() or 0)
            usable = pages.get("free", 0) + pages.get("inactive", 0) + pages.get("speculative", 0)
            if total_bytes > 0:
                avail_pct = round(usable * page_size * 100 / total_bytes)
        except Exception:
            avail_pct = None

    return {
        "level": level,
        "level_text": {1: "正常", 2: "警告", 4: "危急"}.get(level, "未知"),
        "swap_used_mb": round(swap_used),
        "swap_total_mb": round(swap_total),
        "avail_pct": avail_pct,
    }


# ---------- 进程扫描 ----------

def etime_seconds(value: str) -> int | None:
    text = value.strip()
    days = 0
    if "-" in text:
        dd, _, text = text.partition("-")
        try:
            days = int(dd)
        except ValueError:
            return None
    parts = text.split(":")
    try:
        nums = [int(p) for p in parts]
    except ValueError:
        return None
    if len(nums) == 2:
        h, m, s = 0, nums[0], nums[1]
    elif len(nums) == 3:
        h, m, s = nums
    else:
        return None
    return ((days * 24 + h) * 60 + m) * 60 + s


def scan_pi_processes(cfg: dict) -> tuple[dict[int, dict], bool]:
    """返回 ({pid: {...}}, 本轮扫描是否可信)，只含 pi 进程。

    pi 的 argv[0] 就是 `pi`（Node 改写了进程标题），所以按「首 token 的 basename」匹配；
    用 node 直跑时命令行里带 `pi-coding-agent`，一并匹配。
    """
    try:
        r = subprocess.run(
            ["ps", "-axo", "pid=,ppid=,etime=,rss=,tty=,command="],
            capture_output=True, text=True, timeout=15,
        )
    except Exception:
        return {}, False
    out = r.stdout or ""
    if r.returncode != 0 or not out.strip():
        return {}, False

    extra = None
    if cfg.get("match_extra"):
        try:
            extra = re.compile(cfg["match_extra"])
        except re.error:
            extra = None

    procs: dict[int, dict] = {}
    parsed = 0
    for line in out.splitlines():
        parts = line.split(None, 5)
        if len(parts) < 6:
            continue
        pid_s, ppid_s, etime, rss_s, tty, cmd = parts
        try:
            pid, ppid, rss = int(pid_s), int(ppid_s), int(rss_s)
        except ValueError:
            continue
        parsed += 1
        first = cmd.split(None, 1)[0] if cmd else ""
        base = os.path.basename(first)
        matched = base == "pi" or "pi-coding-agent" in cmd
        if not matched and extra is not None:
            matched = bool(extra.search(cmd))
        if not matched:
            continue
        procs[pid] = {
            "pid": pid,
            "ppid": ppid,
            "etime": etime,
            "start": (time.time() - (etime_seconds(etime) or 0)) if etime_seconds(etime) is not None else None,
            "rss_kb": rss,
            "tty": tty,
            "cmd": cmd[:200],
        }

    if parsed == 0:
        return {}, False
    return procs, True


def pid_exists(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except Exception:
        return True


# ---------- 进程归因信息（只在首次见到时算一次） ----------

def proc_cwd(pid: int) -> str:
    out = run(["lsof", "-a", "-d", "cwd", "-p", str(pid), "-Fn"], timeout=8)
    for line in out.splitlines():
        if line.startswith("n") and len(line) > 1:
            return line[1:]
    return ""


def cmux_session_for_pid(pid: int) -> tuple[str, str]:
    """从 cmux 的 hook store 里按 pid 找会话 id / surface id（非 cmux 终端返回空）。"""
    try:
        data = json.loads(CMUX_HOOK_STORE.read_text())
        for sid, rec in (data.get("sessions") or {}).items():
            if isinstance(rec, dict) and rec.get("pid") == pid:
                return sid, str(rec.get("surfaceId") or "")
    except Exception:
        pass
    return "", ""


def cmux_hook_snapshot(pid: int) -> dict:
    """死亡时刻该会话在 cmux 眼里的状态（是否在跑、有没有进行中的 prompt）。"""
    try:
        data = json.loads(CMUX_HOOK_STORE.read_text())
        for sid, rec in (data.get("sessions") or {}).items():
            if isinstance(rec, dict) and rec.get("pid") == pid:
                return {
                    "session_id": sid,
                    "lifecycle": rec.get("agentLifecycle"),
                    "runtime": rec.get("runtimeStatus"),
                    "active_prompt_depth": rec.get("activePromptDepth"),
                    "hook_event": rec.get("hookEventName"),
                }
    except Exception:
        pass
    return {}


def enrich(pid: int, rec: dict) -> None:
    session = ""
    surface = ""
    m = re.search(r"--session\s+(\S+)", rec.get("cmd") or "")
    if m:
        session = m.group(1)
    if not session:
        session, surface = cmux_session_for_pid(pid)
    rec["session_id"] = session
    rec["surface_id"] = surface
    rec["cwd"] = proc_cwd(pid)


def frontmost_app() -> str:
    asn = run(["lsappinfo", "front"], timeout=5).strip()
    if not asn:
        return ""
    info = run(["lsappinfo", "info", "-only", "name", asn], timeout=5)
    m = re.search(r'"LSDisplayName"\s*=\s*"([^"]+)"', info)
    return m.group(1) if m else ""


# ---------- 取证 ----------

def log_show(start_ts: float, end_ts: float, predicate: str, timeout: float = 25.0) -> str:
    start = datetime.fromtimestamp(start_ts).strftime(TSD_FORMAT)
    end = datetime.fromtimestamp(end_ts).strftime(TSD_FORMAT)
    return run(
        ["log", "show", "--start", start, "--end", end, "--style", "compact",
         "--predicate", predicate],
        timeout=timeout,
    )


def strip_log_header(text: str) -> list[str]:
    lines = [ln.rstrip() for ln in text.splitlines() if ln.strip()]
    return [ln for ln in lines if not ln.startswith("log:") and not ln.startswith("Timestamp")]


def find_high_watermark(pid: int, start_ts: float, end_ts: float) -> str:
    out = log_show(
        start_ts, end_ts,
        'process == "ReportCrash" AND eventMessage CONTAINS "memory high watermark"',
    )
    for line in strip_log_header(out):
        if re.search(rf"PID {pid} exceeded", line):
            return line.strip()
    return ""


def find_jetsam(pid: int, start_ts: float, end_ts: float) -> list[dict]:
    hits: list[dict] = []
    seen: set[str] = set()
    for d in JETSAM_DIRS:
        try:
            files = list(d.glob("JetsamEvent-*.ips"))
        except Exception:
            continue
        for f in files:
            try:
                mtime = f.stat().st_mtime
            except OSError:
                continue
            if not (start_ts - 30 <= mtime <= end_ts + 60):
                continue
            if str(f) in seen:
                continue
            seen.add(str(f))
            try:
                _, _, rest = f.read_text(errors="replace").partition("\n")
                body = json.loads(rest)
            except Exception:
                continue
            for proc in body.get("processes") or []:
                if proc.get("pid") == pid:
                    hits.append({
                        "file": str(f),
                        "mtime": now_str(mtime),
                        "killReason": proc.get("killReason"),
                        "name": proc.get("name"),
                    })
    return hits


def find_crash(pid: int, rec: dict, start_ts: float, end_ts: float) -> list[str]:
    """只看 pid 精确匹配：崩溃报告里的 pid 就是被杀的那个进程，不做路径猜测以免误认。"""
    hits: list[str] = []
    for d in CRASH_DIRS:
        try:
            files = list(d.glob("*.ips"))
        except Exception:
            continue
        for f in files:
            try:
                mtime = f.stat().st_mtime
            except OSError:
                continue
            if not (start_ts - 30 <= mtime <= end_ts + 60):
                continue
            try:
                _, _, rest = f.read_text(errors="replace").partition("\n")
                body = json.loads(rest)
            except Exception:
                continue
            if body.get("pid") == pid:
                hits.append(str(f))
    return hits


def find_related_log_lines(pid: int, start_ts: float, end_ts: float) -> list[str]:
    out = log_show(start_ts, end_ts, f'eventMessage CONTAINS "{pid}"')
    picked: list[str] = []
    for line in strip_log_header(out):
        if not line:
            continue
        picked.append(line[:220])
        if len(picked) >= MAX_LOG_LINES:
            break
    return picked


# ---------- 通知 ----------

def notify(title: str, body: str) -> str:
    """先复用 ghostty-watch 的通知链（飞书 → terminal-notifier → 桌面通知），失败再兜底。"""
    if GHOSTTY_WATCH_NOTIFY.exists():
        try:
            spec = importlib.util.spec_from_file_location("ghostty_watch_for_notify", GHOSTTY_WATCH_NOTIFY)
            module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
            spec.loader.exec_module(module)  # type: ignore[union-attr]
            how = module.notify(title, body)
            if how:
                return f"ghostty-watch: {how}"
        except Exception as exc:
            fallback_note = f"复用 ghostty-watch 通知失败（{exc}）"
        else:
            fallback_note = "复用 ghostty-watch 通知失败"
    else:
        fallback_note = "ghostty-watch 不存在"
    one_line = " ".join(body.split())
    script = (
        'display notification ' + json.dumps(one_line, ensure_ascii=False)
        + ' with title ' + json.dumps(title, ensure_ascii=False)
    )
    env = dict(os.environ)
    env.setdefault("__CFBundleIdentifier", "com.xhqing.cmux")
    try:
        subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=10, env=env)
        return f"{fallback_note}；已用桌面通知兜底"
    except Exception as exc:
        return f"{fallback_note}；桌面通知也失败：{exc}"


# ---------- 事件写入 ----------

def write_event(lines: list[str], payload: dict) -> None:
    rotate(EVENT_LOG, MAX_EVENT_BYTES)
    with EVENT_LOG.open("a") as f:
        f.write("\n".join(lines) + "\n")
    try:
        with EVENT_JSONL.open("a") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:
        pass


def write_note(lines: list[str]) -> None:
    rotate(EVENT_LOG, MAX_EVENT_BYTES)
    with EVENT_LOG.open("a") as f:
        f.write("\n".join(lines) + "\n")


# ---------- 死亡处理 ----------

def describe_sample(sample: dict | None) -> str:
    if not sample:
        return "（无采样）"
    swap = f"{sample.get('swap_used_mb')}/{sample.get('swap_total_mb')}MB"
    avail = sample.get("avail_pct")
    avail_text = f"{avail}%" if avail is not None else "?"
    return (f"压力={sample.get('level')}({sample.get('level_text')}) swap={swap} "
            f"可用≈{avail_text}")


def handle_death(pid: int, rec: dict) -> None:
    try:
        _handle_death(pid, rec)
    except Exception as exc:  # 任何异常都不能让守护线程里的东西拖垮主循环
        write_note([f"{now_str()}  ERROR 处理 {pid} 的死亡事件失败：{exc}"])


def _handle_death(pid: int, rec: dict) -> None:
    detected_at = time.time()
    last_seen = rec.get("last_seen") or detected_at
    start_ts = last_seen - DEATH_WINDOW_BEFORE
    end_ts = detected_at + DEATH_WINDOW_AFTER

    with _lock:
        before = list(_samples)

    high_water = find_high_watermark(pid, start_ts, end_ts)
    jetsam = find_jetsam(pid, start_ts, end_ts)
    crash = find_crash(pid, rec, start_ts, end_ts)
    related = find_related_log_lines(pid, start_ts, end_ts)

    mem_now = memory_state()
    hook = cmux_hook_snapshot(pid)
    front = frontmost_app()
    peak_mb = round((rec.get("peak_rss_kb") or 0) / 1024)

    if high_water:
        reason = "被系统杀掉（内核内存高水位 memorystatus / SIGKILL）"
        verdict = "alert"
    elif jetsam:
        reason = "被系统杀掉（jetsam 内存回收）"
        verdict = "alert"
    elif crash:
        reason = "崩溃（生成了崩溃报告）"
        verdict = "alert"
    elif mem_now.get("level") >= 4:
        reason = "很可能被系统杀掉（无硬证据，但死亡时刻内存压力=危急）"
        verdict = "alert"
    else:
        reason = "无系统终止证据：可能是外部 kill -9 / 强制退出，也可能是正常退出"
        verdict = "quiet"

    duration = detected_at - (rec.get("start") or rec.get("first_seen") or detected_at)
    session = rec.get("session_id") or "-"
    surface = (rec.get("surface_id") or "")[:8]
    where = f" session {session[:8]}" if session != "-" else ""
    if surface:
        where += f" surface {surface}"

    lines = [
        f"{now_str(detected_at)}  DIED   pi pid={pid}{where}  "
        f"（{rec.get('cwd') or '-'} / {rec.get('tty') or '-'} / 运行 {fmt_duration(duration)} / 峰值≈{peak_mb}MB）",
        f"          原因={reason}",
        f"          · 死前采样：{describe_sample(before[-1] if before else None)}",
        f"          · 死亡时刻：{describe_sample(mem_now)}  前台={front or '?'}",
    ]
    if hook:
        lines.append(
            "          · cmux 状态：lifecycle={} runtime={} active_prompt_depth={} 最后 hook={}".format(
                hook.get("lifecycle"), hook.get("runtime"),
                hook.get("active_prompt_depth"), hook.get("hook_event"),
            )
        )
    if high_water:
        lines.append(f"          · 硬证据：ReportCrash `{high_water}`")
    for item in jetsam:
        lines.append(
            f"          · 硬证据：{Path(item['file']).name}（killReason={item.get('killReason')}）"
        )
    for item in crash:
        lines.append(f"          · 硬证据：崩溃报告 {item}")
    if related:
        lines.append("          · 该 pid 的相关日志：")
        for line in related:
            lines.append(f"              {line}")
    if verdict == "quiet":
        lines.append("          · 未通知（无系统终止证据）；若你当时没有主动结束它，按外部强杀看待")

    notified = ""
    cfg = config()
    if verdict == "alert" and cfg.get("notify", True):
        body = f"pi pid={pid}{where}\n{reason}\n峰值≈{peak_mb}MB 运行 {fmt_duration(duration)}"
        notified = notify("pi-watch：pi 进程消失", body)
        lines.append(f"          · 通知：{notified}")

    payload = {
        "ts": now_str(detected_at),
        "epoch": round(detected_at),
        "kind": "death",
        "verdict": verdict,
        "pid": pid,
        "session_id": hook.get("session_id") or rec.get("session_id") or "",
        "surface_id": rec.get("surface_id") or "",
        "cwd": rec.get("cwd") or "",
        "tty": rec.get("tty") or "",
        "reason": reason,
        "duration_s": round(duration),
        "peak_rss_kb": rec.get("peak_rss_kb") or 0,
        "last_rss_kb": rec.get("rss_kb") or 0,
        "sample_before": before[-1] if before else None,
        "mem_now": mem_now,
        "frontmost": front,
        "cmux_hook": hook,
        "high_watermark": high_water,
        "jetsam": jetsam,
        "crash": crash,
        "log_lines": related,
        "notified": notified,
    }
    write_event(lines, payload)


# ---------- 一轮 ----------

def tick(cfg: dict) -> None:
    global _last_scan_warned
    mem = memory_state()
    procs, scan_ok = scan_pi_processes(cfg)
    now = time.time()

    with _lock:
        if not scan_ok:
            if not _last_scan_warned:
                write_note([f"{now_str(now)}  WARN   进程扫描失败（ps 超时或输出异常），本轮跳过判定"])
                _last_scan_warned = True
            return
        if _last_scan_warned:
            write_note([f"{now_str(now)}  META   进程扫描已恢复"])
            _last_scan_warned = False

        sample = {
            "t": round(now),
            "ts": now_str(now),
            **mem,
            "pis": [[pid, round(p["rss_kb"] / 1024)] for pid, p in procs.items()],
        }
        _samples.append(sample)
        del _samples[:-SAMPLE_KEEP]
        try:
            rotate(SAMPLES_FILE, MAX_SAMPLES_BYTES)
            with SAMPLES_FILE.open("a") as f:
                f.write(json.dumps(sample, ensure_ascii=False) + "\n")
        except Exception:
            pass

    with _state_lock:
        state = load_json(STATE_FILE, {})
        alive: dict[str, dict] = state.get("alive") or {}

        deaths: list[tuple[int, dict]] = []
        for pid_s, p in procs.items():
            pid = pid_s
            rec = alive.get(str(pid))
            if rec is None:
                rec = {
                    "pid": pid,
                    "first_seen": now,
                    "last_seen": now,
                    "misses": 0,
                    "rss_kb": p["rss_kb"],
                    "peak_rss_kb": p["rss_kb"],
                    "tty": p["tty"],
                    "cmd": p["cmd"],
                    "start": p["start"],
                }
                enrich(pid, rec)
                alive[str(pid)] = rec
                write_note([
                    f"{now_str(now)}  START  pi pid={pid}"
                    f"（{rec.get('cwd') or '-'} / {p['tty'] or '-'} / RSS≈{round(p['rss_kb'] / 1024)}MB）"
                ])
            else:
                old_start = rec.get("start")
                new_start = p["start"]
                if old_start and new_start and abs(new_start - old_start) > 5:
                    # 同一个 pid 换了启动时间 = 旧进程已退出、pid 被复用：旧进程按死亡处理
                    deaths.append((pid, rec))
                    rec = {
                        "pid": pid,
                        "first_seen": now,
                        "last_seen": now,
                        "misses": 0,
                        "rss_kb": p["rss_kb"],
                        "peak_rss_kb": p["rss_kb"],
                        "tty": p["tty"],
                        "cmd": p["cmd"],
                        "start": new_start,
                    }
                    enrich(pid, rec)
                    alive[str(pid)] = rec
                else:
                    rec["last_seen"] = now
                    rec["misses"] = 0
                    rec["rss_kb"] = p["rss_kb"]
                    rec["peak_rss_kb"] = max(rec.get("peak_rss_kb") or 0, p["rss_kb"])
                    rec["tty"] = p["tty"]
                    rec["cmd"] = p["cmd"]

        for pid_s in list(alive):
            pid = int(pid_s)
            if pid in procs:
                continue
            rec = alive[pid_s]
            rec["misses"] = int(rec.get("misses") or 0) + 1
            if rec["misses"] < MISS_LIMIT:
                continue
            still_there = pid_exists(pid)
            if still_there and rec["misses"] < MISS_FORCE:
                continue
            deaths.append((pid, rec))
            del alive[pid_s]

        state["alive"] = alive
        state["updated_at"] = now_str(now)
        save_json(STATE_FILE, state)

    for pid, rec in deaths:
        with _state_lock:
            for done_pid in [p for p, t in _death_threads.items() if not t.is_alive()]:
                _death_threads.pop(done_pid, None)
            existing = _death_threads.get(pid)
            if existing and existing.is_alive():
                continue
            thread = threading.Thread(target=handle_death, args=(pid, rec), daemon=True)
            _death_threads[pid] = thread
        thread.start()


def tick_and_wait(cfg: dict) -> None:
    """启动后先跑一轮，然后按间隔循环；死亡处理在独立线程里跑，不阻塞采样。"""
    while True:
        started = time.time()
        try:
            tick(cfg)
        except Exception as exc:
            write_note([f"{now_str()}  ERROR tick 失败：{exc}"])
        spent = time.time() - started
        time.sleep(max(1.0, float(cfg["interval"]) - spent))


# ---------- 命令 ----------

def load_tail_samples(limit: int) -> list[dict]:
    items: list[dict] = []
    for line in tail_lines(SAMPLES_FILE, limit):
        try:
            items.append(json.loads(line))
        except Exception:
            continue
    return items[-limit:]


def cmd_daemon() -> None:
    ensure_dirs()
    if LOCK_FILE.exists():
        try:
            other = int(LOCK_FILE.read_text().strip() or 0)
        except ValueError:
            other = 0
        if other and other != os.getpid() and pid_exists(other):
            print(f"pi-watch 已在运行（pid {other}），本次退出", file=sys.stderr)
            return
    LOCK_FILE.write_text(str(os.getpid()))
    cfg = config()

    def stop(signum, _frame):
        write_note([f"{now_str()}  META   收到信号 {signum}，pi-watch 退出"])
        try:
            LOCK_FILE.unlink()
        except Exception:
            pass
        sys.exit(0)

    signal_mod.signal(signal_mod.SIGTERM, stop)
    signal_mod.signal(signal_mod.SIGINT, stop)

    with _lock:
        _samples.extend(load_tail_samples(SAMPLE_KEEP))

    write_note([
        f"{now_str()}  META   pi-watch 启动（pid {os.getpid()}，间隔 {cfg['interval']}s，"
        f"通知={'开' if cfg.get('notify', True) else '关'}）"
    ])
    try:
        tick_and_wait(cfg)
    finally:
        try:
            LOCK_FILE.unlink()
        except Exception:
            pass


def cmd_once() -> None:
    ensure_dirs()
    cfg = config()
    mem = memory_state()
    procs, ok = scan_pi_processes(cfg)
    print(f"时间：{now_str()}")
    print(f"内存：{describe_sample(mem)}")
    if not ok:
        print("进程扫描：失败（ps 无有效输出）")
        return
    print(f"pi 进程：{len(procs)}")
    for pid, p in sorted(procs.items()):
        cwd = proc_cwd(pid)
        side = f"  {cwd}" if cwd else ""
        print(f"  pid {pid:<6} RSS≈{round(p['rss_kb'] / 1024)}MB  {p['tty'] or '-':<8} 运行 {p['etime']}{side}")


def cmd_status() -> None:
    ensure_dirs()
    state = load_json(STATE_FILE, {})
    alive = state.get("alive") or {}
    mem = memory_state()
    print(f"pi-watch 状态  {now_str()}")
    print(f"内存：{describe_sample(mem)}  前台={frontmost_app() or '?'}")
    print(f"跟踪中的 pi 进程：{len(alive)}")
    for pid_s, rec in sorted(alive.items(), key=lambda kv: int(kv[0])):
        cwd = rec.get("cwd") or proc_cwd(int(pid_s))
        session = rec.get("session_id") or "-"
        peak = round((rec.get("peak_rss_kb") or 0) / 1024)
        rss = round((rec.get("rss_kb") or 0) / 1024)
        print(f"  pid {pid_s:<6} RSS≈{rss}MB（峰值 {peak}MB）  已运行 {fmt_duration(time.time() - (rec.get('start') or rec.get('first_seen') or time.time()))}"
              f"  {rec.get('tty') or '-'}  session {(rec.get('session_id') or '-')[:8]}  {cwd}")
    print("最近采样：")
    samples = tail_lines(SAMPLES_FILE, 3)
    for line in samples:
        try:
            item = json.loads(line)
            print(f"  {item.get('ts')}  压力={item.get('level')}({item.get('level_text')}) "
                  f"swap={item.get('swap_used_mb')}/{item.get('swap_total_mb')}MB "
                  f"可用≈{item.get('avail_pct')}%  pi={item.get('pis')}")
        except Exception:
            print(f"  {line[:200]}")
    print("最近事件：")
    for line in tail_lines(EVENT_LOG, 12):
        if line.startswith(" " * 10) or line.startswith(" " * 14):
            continue
        print(f"  {line[:200]}")


def tail_lines(path: Path, n: int) -> list[str]:
    try:
        with path.open("rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            block = min(size, 64 * 1024)
            f.seek(size - block)
            data = f.read().decode("utf-8", errors="replace")
        return [ln for ln in data.splitlines() if ln.strip()][-n:]
    except Exception:
        return []


def cmd_log(args: list[str]) -> None:
    n = 20
    if "-n" in args:
        try:
            n = int(args[args.index("-n") + 1])
        except (ValueError, IndexError):
            pass
    for line in tail_lines(EVENT_LOG, n):
        print(line)


def main() -> None:
    args = sys.argv[1:]
    cmd = args[0] if args else "status"
    if cmd == "daemon":
        cmd_daemon()
    elif cmd == "once":
        cmd_once()
    elif cmd == "status":
        cmd_status()
    elif cmd == "log":
        cmd_log(args[1:])
    else:
        print(__doc__, file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
