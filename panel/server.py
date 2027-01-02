"""Sparrow Web Control & Chat Panel: load/unload the engine, tune low-memory options,
chat locally, and monitor real-time memory pressure, expert cache hit rate, and SSD throughput.

Engine derived from Splash (Apache-2.0). Web UI layout inspired by Strata.
Uses only the Python standard library.

usage: python3 -I -B panel/server.py [--port 8787] [--keep-engine] [--no-browser]
"""
import ipaddress
import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True
import memory  # noqa: E402
import agents  # noqa: E402
import updater  # noqa: E402

SPARROW_VERSION = "1.1.5"
RELEASE_FILE = ROOT / "release.json"
if RELEASE_FILE.is_file():
    try:
        SPARROW_VERSION = json.loads(RELEASE_FILE.read_text()).get("version", SPARROW_VERSION)
    except Exception:
        pass

ENGINE_EXE = os.environ.get("SPARROW_EXE", str(ROOT / "sparrow"))
DEFAULT_MODEL = os.environ.get("SPARROW_MODEL", "unsloth/Qwen4-35B-A3B-GGUF:UD-IQ2_XS")
DEFAULT_MODEL_DIR = os.environ.get("SPARROW_MODEL_DIR", "")
DEFAULT_DRAFT_MODEL = os.environ.get("SPARROW_DRAFT_MODEL", "")
DEFAULT_MMPROJ = os.environ.get("SPARROW_MMPROJ", "")

CONTEXTS = ["16K", "32K", "64K", "96K", "128K", "256K"]
DATA_DIR = Path(os.environ["SPARROW_DATA_DIR"]).expanduser() if os.environ.get("SPARROW_DATA_DIR") else None
SETTINGS = (DATA_DIR / "settings.json") if DATA_DIR else (HERE / "settings.json")
LOG_DIR = (DATA_DIR / "logs") if DATA_DIR else (ROOT / "logs")
UPDATES_DIR = (DATA_DIR / "updates") if DATA_DIR else (ROOT / "updates")
DEFAULTS = {
    "model": DEFAULT_MODEL,
    "served_model_name": "",
    "model_dir": DEFAULT_MODEL_DIR,
    "draft_model": DEFAULT_DRAFT_MODEL,
    "mmproj": DEFAULT_MMPROJ,
    "memory": "auto",
    "manual_memory": "7424M",
    "context": "96K",
    "max_concurrent": 1,
    "host": "127.0.0.1",
    "port": 8000,
    "api_key": "",
    "default_effort": "",
    "thinking_budget": "",
    "idle_release": "",
    "cache_delta": 0.3,
    "prefill_swap": True,
    "thin_kv": True,
    "kv_format": "int8",
    "persistent_cache": True,
    "ahead_cap": 1,
    "vision": False,
    "onboarded": False,
    "auto_check_updates": True,
    "auto_download_updates": False,
    "skipped_update_version": "",
    "last_update_check_ts": 0.0,
}
EFFORTS = ["", "none", "low", "high", "xhigh"]
KV_FORMATS = ["int8", "nvfp4", "bf16", "q4_gs32_zpf16"]
DELTA_MAX = 1.0

REFUSAL = "not enough free memory to start"
REFUSALS_PER_BUDGET = 2
HISTORY = 900  # 2 s samples (30 min)

lock = threading.RLock()
log_ring = deque(maxlen=2000)
history = deque(maxlen=HISTORY)
requests = deque(maxlen=200)
engine = {
    "state": "unloaded",
    "proc": None,
    "config": None,
    "budget": None,
    "attempts": [],
    "error": None,
    "started_at": None,
    "ready_at": None,
    "log_file": None,
    "active": None,
}
download = {
    "active": False,
    "cancelled": False,
    "proc": None,
    "started_ts": 0.0,
    "repo": "",
    "done_bytes": 0,
    "total_bytes": 0,
    "percent": 0.0,
    "speed_bps": 0.0,
    "eta_s": None,
    "cleaned_bytes": 0,
    "message": "",
    "repos_seen": [],
}
last_status = {"data": None, "port": None, "external": False}
chat_finish = deque(maxlen=20)
sysinfo = {
    "chip": None,
    "cpu_cores": None,
    "gpu_cores": None,
    "gpu_util": None,
    "cpu_util": None,
    "disk_read_mbs": None,
    "disk_write_mbs": None,
}


def load_settings():
    try:
        s = {**DEFAULTS, **json.loads(SETTINGS.read_text())}
    except Exception:
        return dict(DEFAULTS)
    if s.get("default_effort") == "medium":
        s["default_effort"] = "high"
    return s


def save_settings(s):
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(s, ensure_ascii=False, indent=2))


def validate_host(raw):
    text = (raw or "").strip()
    if not text:
        return "127.0.0.1", None
    if any(c.isspace() for c in text):
        return "127.0.0.1", "Listen host must not contain spaces."
    if text == "localhost":
        return text, None
    try:
        ipaddress.ip_address(text)
        return text, None
    except ValueError:
        return "127.0.0.1", f"Invalid listen host {text!r}: use 127.0.0.1, 0.0.0.0, localhost, or a valid IP address."


def connect_host(host):
    h = (host or "127.0.0.1").strip()
    if h in ("", "0.0.0.0", "127.0.0.1", "localhost", "::", "::1"):
        return "127.0.0.1"
    return h


def lan_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except Exception:
        pass
    return ""


def lan_allowed_hosts():
    """Return local LAN IP(s) and mDNS .local hostname to auto-allow when binding 0.0.0.0 / ::."""
    hosts = []
    ip = lan_ip()
    if ip:
        hosts.append(ip)
    try:
        hn = socket.gethostname().strip()
        if hn:
            hosts.append(hn)
            if not hn.endswith(".local"):
                hosts.append(hn + ".local")
    except Exception:
        pass
    if sys.platform == "darwin":
        try:
            lhn = subprocess.run(["scutil", "--get", "LocalHostName"], capture_output=True, text=True, timeout=2).stdout.strip()
            if lhn:
                hosts.append(lhn + ".local")
        except Exception:
            pass
    return list(dict.fromkeys(h for h in hosts if h and not any(c.isspace() for c in h)))


def port_busy(port, host="127.0.0.1"):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex((connect_host(host), port)) == 0


def fetch_status(port, api_key="", host="127.0.0.1"):
    try:
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        ch = connect_host(host)
        url_host = f"[{ch}]" if ":" in ch else ch
        req = urllib.request.Request(f"http://{url_host}:{port}/status", headers=headers)
        with urllib.request.urlopen(req, timeout=1.5) as r:
            st = json.load(r)
        return st if isinstance(st, dict) and "memory_governor" in st and "streamed_experts" in st else None
    except Exception:
        return None


def add_log(line):
    with lock:
        log_ring.append(line)
        if engine["log_file"]:
            try:
                with open(engine["log_file"], "a", encoding="utf-8") as f:
                    f.write(line + "\n")
            except OSError:
                pass


def num(s):
    return float(s.replace(",", ""))


DONE = re.compile(
    r"(Done|Cancelled) · request (\d+) · input ([\d,]+) · cached ([\d,]+)"
    r"(?: · deduplicated [\d,]+)? · output ([\d,]+)"
    r"(?: · tools \d+·[^·\s]*)?"
    r"(?: · TTFT ([\d.]+)s)?(?: · ([\d.]+) tok/s)?"
)
STARTED = re.compile(r"Started · request (\d+) · input ([\d,]+) · cached ([\d,]+)")
FIRST_TOKEN = re.compile(r"TTFT of request (\d+):(?:.*?own prefill ([\d.]+))?")
ENDED = re.compile(r"(Cancel\w*|Abandon\w*|Disconnect\w*|Fail\w*|Error|Timed out) · request (\d+)", re.I)

active_reqs: dict[int, dict] = {}


def _sync_engine_active():
    if not active_reqs:
        engine["active"] = None
    else:
        latest_id = max(active_reqs.keys())
        engine["active"] = {k: v for k, v in active_reqs[latest_id].items() if not k.startswith("_")}


def sync_active_progress(st):
    """Merge live per-request prefill/decode progress from engine /status."""
    if not st:
        return
    live_list = st.get("active_requests") or []
    if not live_list:
        return
    now = time.time()
    for ar in live_list:
        rid = ar.get("id")
        if rid is None:
            continue
        rid_i = int(rid)
        prompt_tokens = int(ar.get("prompt_tokens") or 0)
        prompt_processed = int(ar.get("prompt_processed") or 0)
        generated_tokens = int(ar.get("generated_tokens") or 0)
        age_ms = ar.get("age_ms")
        raw_phase = (ar.get("phase") or "").lower()
        is_gen = raw_phase == "decode" or generated_tokens > 0
        a = active_reqs.get(rid_i)
        if a is None:
            a = {
                "id": rid_i,
                "input": prompt_tokens,
                "cached": 0,
                "since": now - (float(age_ms) / 1000.0 if age_ms else 0.0),
                "phase": "generating" if is_gen else "reading",
                "experts": expert_counts(st),
            }
            active_reqs[rid_i] = a
        if prompt_tokens > 0:
            a["input"] = prompt_tokens
            a["prompt_tokens"] = prompt_tokens
        a["prompt_processed"] = prompt_processed
        a["generated_tokens"] = generated_tokens
        if age_ms is not None:
            a["age_ms"] = age_ms
        if is_gen:
            a["phase"] = "generating"
            a["prefill_pct"] = 100.0
            a["eta_s"] = 0.0
        elif raw_phase == "prefill":
            a["phase"] = "reading"
            total = prompt_tokens or int(a.get("input") or 0)
            if total > 0:
                done = min(total, max(0, prompt_processed))
                a["prefill_pct"] = min(100.0, round(done * 100.0 / total, 1))
                cached = int(a.get("cached") or 0)
                new_done = max(0, done - cached)
                new_rem = max(0, total - done)
                elapsed_s = (
                    float(age_ms) / 1000.0
                    if (age_ms is not None and float(age_ms) > 0)
                    else max(0.0, now - float(a.get("since") or now))
                )
                prev_done = int(a.get("_last_done") or 0)
                if new_done > 0 and done > prev_done and elapsed_s >= 0.25:
                    live_tps = round(new_done / elapsed_s, 1)
                    a["prefill_tps"] = live_tps
                    a["_last_done"] = done
                    a["_last_done_t"] = now
                    a["eta_s"] = round(new_rem / live_tps, 1) if live_tps > 0 else None
                elif a.get("prefill_tps") and a.get("_last_done_t"):
                    live_tps = float(a["prefill_tps"])
                    since_chunk = max(0.0, now - float(a["_last_done_t"]))
                    base_eta = new_rem / live_tps if live_tps > 0 else 0.0
                    a["eta_s"] = round(max(0.0, base_eta - since_chunk), 1)
    _sync_engine_active()


def expert_counts(st):
    d = ((st or {}).get("streamed_experts") or {}).get("decode") or {}
    return (d.get("read"), d.get("routed")) if d.get("routed") is not None else None


def parse_line(line, st=None):
    m = DONE.search(line)
    if m:
        kind, rid, inp, cached, out, ttft_s, tps_s = m.groups()
        rid_i = int(rid)
        inp, cached, out = num(inp), num(cached), int(num(out))
        ttft = float(ttft_s) if ttft_s is not None else None
        tps = float(tps_s) if tps_s is not None else None
        act = active_reqs.pop(rid_i, {})
        if not act and engine["active"] and engine["active"]["id"] == rid_i:
            act = engine["active"]
        hit = None
        c0, c1 = act.get("experts"), expert_counts(st)
        if c0 and c1 and c1[1] > c0[1]:
            hit = round(1 - (c1[0] - c0[0]) / (c1[1] - c0[1]), 3)
        status = "done" if kind == "Done" else "cancelled"
        while chat_finish and time.time() - chat_finish[0][0] > 30:
            chat_finish.popleft()
        if chat_finish and kind == "Done":
            if chat_finish.popleft()[1] == "length":
                status = "length"
        if ttft is not None:
            duration_s = round(ttft + (out / tps if tps else 0), 1)
        elif act.get("since") is not None:
            duration_s = round(time.time() - act["since"], 1)
        else:
            duration_s = None
        prefill_s = act.get("own_prefill_s")
        if prefill_s is None or prefill_s <= 0:
            prefill_s = ttft
        requests.appendleft({
            "time": time.strftime("%H:%M:%S"),
            "id": rid_i,
            "status": status,
            "input": int(inp),
            "cached": int(cached),
            "output": out,
            "ttft_s": ttft,
            "decode_tps": tps,
            "prefill_tps": round((inp - cached) / prefill_s, 1) if prefill_s is not None and prefill_s > 0 else None,
            "hit": hit,
            "duration_s": duration_s,
        })
        _sync_engine_active()
        return
    m = STARTED.search(line)
    if m:
        rid_i = int(m.group(1))
        active_reqs[rid_i] = {
            "id": rid_i,
            "input": int(num(m.group(2))),
            "cached": int(num(m.group(3))),
            "since": time.time(),
            "phase": "reading",
            "experts": expert_counts(st),
        }
        _sync_engine_active()
        return
    m = FIRST_TOKEN.search(line)
    if m:
        rid_i = int(m.group(1))
        a = active_reqs.get(rid_i)
        if a is not None:
            a.update(phase="generating", first_token_at=time.time())
            if m.group(2) is not None:
                try:
                    a["own_prefill_s"] = float(m.group(2)) / 1000.0
                except ValueError:
                    pass
            _sync_engine_active()
        return
    m = ENDED.search(line)
    if m:
        rid_i = int(m.group(2))
        a = active_reqs.pop(rid_i, None)
        if a is not None:
            reason = m.group(1).lower()
            status = "error" if reason.startswith(("error", "fail")) else "cancelled"
            requests.appendleft({
                "time": time.strftime("%H:%M:%S"),
                "id": a["id"],
                "status": status,
                "input": a["input"],
                "cached": a["cached"],
                "output": None,
                "ttft_s": None,
                "decode_tps": None,
                "prefill_tps": None,
                "hit": None,
                "duration_s": round(time.time() - a["since"], 1),
            })
            _sync_engine_active()


def reader(proc):
    for raw in proc.stdout:
        line = raw.decode("utf-8", "replace").rstrip("\n")
        add_log(line)
        st = None
        if STARTED.search(line) or DONE.search(line):
            with lock:
                c = engine["config"] or {}
                port = c.get("port")
                host = c.get("host", "127.0.0.1")
                api_key = c.get("api_key", "")
            st = fetch_status(port, api_key, host) if port else None
        with lock:
            parse_line(line, st)
            low = line.lower()
            if any(tok in low for tok in ("error:", "cannot prepare", "permissionerror", "operation not permitted", "modelerror", "failed to")):
                engine["last_err_line"] = line[:300]
            if REFUSAL in line and engine["attempts"]:
                engine["attempts"][-1]["refusals"] += 1
                m = re.search(r"\((\d+) MiB reclaimable", line)
                if m:
                    engine["attempts"][-1]["reclaimable_at_refusal"] = int(m.group(1))


def stop_proc(proc, wait=20):
    if proc is None or proc.poll() is not None:
        return
    for sig, t in ((signal.SIGINT, wait), (signal.SIGTERM, 10), (signal.SIGKILL, 5)):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            return
        try:
            proc.wait(t)
            return
        except subprocess.TimeoutExpired:
            continue


def budgets(cfg):
    if cfg["memory"] != "auto":
        return [cfg["manual_memory"]]
    first, _ = memory.auto_budget()
    return [f"{b}M" for b in range(first, memory.MIN_BUDGET_MIB - 1, -memory.STEP_MIB)]


def sparrow_env(cfg):
    env = {
        k: v for k, v in os.environ.items()
        if not k.startswith("SPLASH_CACHE_")
        and k not in ("SPLASH_AHEAD_CAP", "SPLASH_PREFILL_SWAP", "SPLASH_THIN_KV")
    }
    delta = float(cfg.get("cache_delta") or 0)
    if delta > 0:
        env["SPLASH_CACHE_DELTA"] = f"{delta:g}"
        env["SPLASH_CACHE_PREDICT"] = "1"
    env["SPLASH_PREFILL_SWAP"] = "1" if cfg.get("prefill_swap", True) else "0"
    env["SPLASH_THIN_KV"] = "1" if cfg.get("thin_kv", True) else "0"
    cap = cfg.get("ahead_cap", 1)
    if cap not in ("", None):
        env["SPLASH_AHEAD_CAP"] = str(int(cap))
    return env


def expand_path(value):
    return str(Path(value).expanduser()) if value else ""


def parse_served_names(raw):
    """Parse optional comma-separated API display model name(s)."""
    text = (raw or "").strip()
    if not text:
        return [], None
    names = [p.strip() for p in text.split(",") if p.strip()]
    for name in names:
        if (
            any(not c.isprintable() or c.isspace() or c in "\\%?#" for c in name)
            or any(part in ("", ".", "..") for part in name.split("/"))
        ):
            return [], (
                f"Invalid API model name {name!r}: must not contain whitespace, "
                "\\ % ? #, empty segments, or . / .. path parts."
            )
    return list(dict.fromkeys(names)), None


def effective_api_model(cfg):
    names, _ = parse_served_names(cfg.get("served_model_name", ""))
    return names[0] if names else (cfg.get("model") or DEFAULT_MODEL).strip()


def validate_api_key(raw):
    text = (raw or "").strip()
    if not text:
        return "", None
    if any(ord(c) <= 32 or ord(c) >= 127 for c in text):
        return "", "API key must contain only visible ASCII characters (no spaces)."
    return text, None


def _applescript_str(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _is_dflash_dir(d: Path) -> bool:
    try:
        if not d.is_dir():
            return False
        entries = set(os.listdir(d))
    except OSError:
        return False
    if "config.json" not in entries:
        return False
    return any(name.endswith(".safetensors") for name in entries)


def _find_sibling_dflash(folder: Path) -> str:
    """Look for a DFlash2 draft directory beside `folder` (e.g. ../dflash2-draft)."""
    try:
        parent = folder.parent
        if not parent.is_dir():
            return ""
        cands = []
        for child_name in sorted(os.listdir(parent)):
            child = parent / child_name
            if child == folder:
                continue
            if _is_dflash_dir(child):
                low = child_name.lower()
                score = 0 if ("dflash" in low or "draft" in low) else 1
                cands.append((score, child))
        if not cands:
            return ""
        cands.sort(key=lambda x: (x[0], x[1].name))
        # Prefer explicit dflash/draft folder name, or unique safetensors sibling
        if cands[0][0] == 0 or len(cands) == 1:
            return str(cands[0][1])
    except OSError:
        pass
    return ""


def inspect_picked_path(kind, raw_path):
    cleaned = (raw_path or "").strip().strip('"').strip("'")
    p = Path(cleaned).expanduser()
    out = {
        "ok": True,
        "path": str(p),
        "warn": False,
        "permission_denied": False,
        "summary_en": "",
        "summary_zh": "",
        "mmproj": "",
        "draft": "",
    }
    if not cleaned:
        return out
    try:
        exists = p.exists()
        is_dir = p.is_dir()
        if is_dir:
            dir_entries = sorted(os.listdir(p))
        else:
            dir_entries = sorted(os.listdir(p.parent)) if p.parent.is_dir() else []
            if exists and not os.access(p, os.R_OK):
                raise PermissionError(f"Cannot read {p}")
    except PermissionError:
        out["warn"] = True
        out["permission_denied"] = True
        out["summary_en"] = (
            "macOS blocked Sparrow from reading this folder (TCC permission). "
            "Re-pick it using the Folder button, or enable access in System Settings → Privacy & Security → Files & Folders → Sparrow."
        )
        out["summary_zh"] = (
            "macOS 拦截了 Sparrow 读取该目录（隐私权限限制）。"
            "请重新点击「选文件夹」授权，或前往「系统设置 → 隐私与安全性 → 文件与文件夹」开启 Sparrow 权限。"
        )
        return out
    except OSError as e:
        out["warn"] = True
        out["summary_en"] = f"Cannot inspect path: {e}"
        out["summary_zh"] = f"无法读取该路径：{e}"
        return out

    if not exists:
        out["warn"] = True
        out["summary_en"] = "Path does not exist"
        out["summary_zh"] = "路径不存在，请检查拼写"
        return out

    if kind in ("model_dir", "model_file"):
        folder = p if is_dir else p.parent
        mmprojs = sorted(folder / n for n in dir_entries if n.lower().endswith(".gguf") and "mmproj" in n.lower())
        if mmprojs:
            out["mmproj"] = str(mmprojs[0])
        sib_draft = _find_sibling_dflash(folder)
        if sib_draft:
            out["draft"] = sib_draft
        if is_dir:
            ggufs = sorted(folder / n for n in dir_entries if n.lower().endswith(".gguf") and "mmproj" not in n.lower())
            if ggufs:
                shard1 = [f for f in ggufs if re.search(r"-00001-of-\d+\.gguf$", f.name, re.I)]
                if len(shard1) == 1:
                    chosen = shard1[0]
                    m = re.search(r"-00001-of-(\d+)\.gguf$", chosen.name, re.I)
                    expected = int(m.group(1)) if m else 1
                    prefix = chosen.name[:m.start()] if m else chosen.stem
                    found = len([f for f in ggufs if f.name.startswith(prefix)])
                    out["path"] = str(chosen)
                    mm_en = " + mmproj" if mmprojs else ""
                    mm_zh = " + mmproj" if mmprojs else ""
                    if found >= expected:
                        out["summary_en"] = f"Detected {found}/{expected}-shard GGUF{mm_en} (auto-selected shard 1)"
                        out["summary_zh"] = f"已检测到 {found}/{expected} 分片 GGUF{mm_zh}（已自动定位分片 1）"
                    else:
                        out["warn"] = True
                        out["summary_en"] = f"Found shard 1, but only {found}/{expected} shards present in this folder"
                        out["summary_zh"] = f"找到分片 1，但目录中仅有 {found}/{expected} 个分片，请确认分片完整"
                elif len(ggufs) == 1:
                    out["path"] = str(ggufs[0])
                    out["summary_en"] = f"Detected single GGUF file: {ggufs[0].name}"
                    out["summary_zh"] = f"已检测到单个 GGUF 模型：{ggufs[0].name}"
                else:
                    out["warn"] = True
                    out["summary_en"] = f"Found {len(ggufs)} GGUF files in folder — use 'File' to pick the exact 00001.gguf shard"
                    out["summary_zh"] = f"目录内有 {len(ggufs)} 个 GGUF 文件，建议点「选文件」精确选中 00001 分片"
            elif "config.json" in dir_entries and any(n.endswith(".safetensors") for n in dir_entries):
                out["summary_en"] = "Detected safetensors model directory (config.json + weights)"
                out["summary_zh"] = "已检测到 Safetensors 模型目录（config.json + 权重）"
            else:
                out["warn"] = True
                out["summary_en"] = "No .gguf or safetensors weights found directly in this folder"
                out["summary_zh"] = "该文件夹根目录未检测到 .gguf 或 safetensors 权重文件"
        else:
            m = re.search(r"-(\d+)-of-(\d+)\.gguf$", p.name, re.I)
            if m:
                idx, total = int(m.group(1)), int(m.group(2))
                prefix = p.name[:m.start()]
                siblings = [folder / n for n in dir_entries if n.lower().endswith(".gguf") and n.startswith(prefix)]
                if idx != 1:
                    s1 = folder / f"{prefix}-00001-of-{m.group(2)}.gguf"
                    if s1.exists():
                        out["path"] = str(s1)
                if len(siblings) >= total:
                    out["summary_en"] = f"Verified {len(siblings)}/{total}-shard GGUF set"
                    out["summary_zh"] = f"已校验 {len(siblings)}/{total} 分片 GGUF 完整"
                else:
                    out["warn"] = True
                    out["summary_en"] = f"Only {len(siblings)}/{total} GGUF shards found in the same folder"
                    out["summary_zh"] = f"同目录仅找到 {len(siblings)}/{total} 个分片，请确认所有分片已下载"
            else:
                out["summary_en"] = f"Selected GGUF file: {p.name}"
                out["summary_zh"] = f"已选择 GGUF 文件：{p.name}"
    elif kind == "draft_dir":
        if not is_dir:
            out["warn"] = True
            out["summary_en"] = "DFlash2 draft must be a folder containing config.json & model.safetensors (not a .gguf file)"
            out["summary_zh"] = "DFlash2 草稿模型必须是包含 config.json 和 model.safetensors 的文件夹（不支持单文件 .gguf）"
            return out
        has_cfg = "config.json" in dir_entries
        has_st = any(n.endswith(".safetensors") for n in dir_entries)
        if has_cfg and has_st:
            out["summary_en"] = "Verified DFlash2 draft directory (config.json + safetensors weights)"
            out["summary_zh"] = "已校验 DFlash2 草稿目录（config.json + safetensors 权重）"
        else:
            # Check if user picked the parent folder containing a single DFlash2 subdir
            sub_drafts = [p / n for n in dir_entries if _is_dflash_dir(p / n)]
            if len(sub_drafts) == 1:
                out["path"] = str(sub_drafts[0])
                out["summary_en"] = f"Auto-detected DFlash2 draft subfolder: {sub_drafts[0].name}"
                out["summary_zh"] = f"已自动定位子目录中的 DFlash2 草稿模型：{sub_drafts[0].name}"
            else:
                out["warn"] = True
                out["summary_en"] = "Missing config.json or model.safetensors in this folder"
                out["summary_zh"] = "该目录缺少 config.json 或 model.safetensors，请确认选择了正确的 DFlash2 目录"
    elif kind == "mmproj_file":
        out["summary_en"] = f"Selected mmproj: {p.name}"
        out["summary_zh"] = f"已选择视觉投影文件：{p.name}"
    return out


def pick_native_path(kind, initial=""):
    if sys.platform != "darwin":
        return {"ok": False, "message": "Native folder picker is only supported on macOS."}
    prompts = {
        "model_dir": "Select local model folder (containing .gguf shards or safetensors)",
        "model_file": "Select local .gguf model file (shard 00001 for split GGUF)",
        "draft_dir": "Select local DFlash2 draft model folder (containing config.json & model.safetensors)",
        "mmproj_file": "Select local mmproj-*.gguf file for vision",
    }
    if kind not in prompts:
        return {"ok": False, "message": "Unknown picker kind."}
    loc_clause = ""
    if initial:
        ip = Path(initial).expanduser()
        if ip.is_file():
            ip = ip.parent
        if ip.is_dir():
            loc_clause = f" default location (POSIX file {_applescript_str(str(ip))})"
    if kind in ("model_dir", "draft_dir"):
        cmd_body = f"choose folder with prompt {_applescript_str(prompts[kind])}{loc_clause}"
    else:
        cmd_body = f'choose file of type {{"gguf"}} with prompt {_applescript_str(prompts[kind])}{loc_clause}'
    script = f"POSIX path of ({cmd_body})"
    try:
        r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=300)
    except subprocess.TimeoutExpired:
        return {"ok": False, "cancelled": True, "message": "Picker timed out."}
    except Exception as e:
        return {"ok": False, "message": f"Cannot open Finder picker: {e}"}
    if r.returncode != 0:
        if "-128" in (r.stderr or "") or "User canceled" in (r.stderr or ""):
            return {"ok": True, "cancelled": True}
        return {"ok": False, "message": (r.stderr or "Finder picker failed").strip()}
    chosen = (r.stdout or "").strip()
    if chosen.endswith("/") and len(chosen) > 1:
        chosen = chosen.rstrip("/")
    if not chosen:
        return {"ok": True, "cancelled": True}
    return inspect_picked_path(kind, chosen)


def _hf_hub_cache_dir():
    if os.environ.get("HF_HUB_CACHE"):
        return Path(os.environ["HF_HUB_CACHE"]).expanduser()
    if os.environ.get("HF_HOME"):
        return Path(os.environ["HF_HOME"]).expanduser() / "hub"
    return Path.home() / ".cache" / "huggingface" / "hub"


def _bundled_python():
    for cand in (ROOT / "python" / "bin" / "python3", ROOT / ".venv" / "bin" / "python"):
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
    return sys.executable


def _reset_download_state():
    with lock:
        download.update(
            active=False,
            cancelled=False,
            proc=None,
            started_ts=0.0,
            repo="",
            done_bytes=0,
            total_bytes=0,
            percent=0.0,
            speed_bps=0.0,
            eta_s=None,
            cleaned_bytes=0,
            message="",
            repos_seen=[],
        )


def cleanup_download_residue(repos, started_ts):
    """Remove incomplete/temporary Hugging Face Hub download files for cancelled repos."""
    hub_dir = _hf_hub_cache_dir()
    if not hub_dir.is_dir():
        return 0
    freed = 0
    target_dirs = []
    seen = set()
    for repo in repos:
        clean = (repo or "").split(":", 1)[0].strip()
        if "/" not in clean:
            continue
        folder_name = "models--" + clean.replace("/", "--")
        if folder_name in seen:
            continue
        seen.add(folder_name)
        repo_dir = hub_dir / folder_name
        if repo_dir.is_dir():
            target_dirs.append(repo_dir)
        lock_dir = hub_dir / ".locks" / folder_name
        if lock_dir.is_dir():
            for f in lock_dir.rglob("*.lock"):
                try:
                    f.unlink()
                except OSError:
                    pass

    for repo_dir in target_dirs:
        blobs_dir = repo_dir / "blobs"
        if not blobs_dir.is_dir():
            continue
        # Collect blobs actively referenced by completed snapshots so we never touch completed models.
        referenced = set()
        snaps_dir = repo_dir / "snapshots"
        if snaps_dir.is_dir():
            for p in snaps_dir.rglob("*"):
                if p.is_symlink():
                    try:
                        referenced.add(p.resolve().name)
                    except OSError:
                        pass
        for entry in list(blobs_dir.iterdir()):
            name = entry.name
            is_temp = name.endswith((".incomplete", ".part", ".tmp", ".lock"))
            is_new_orphan = False
            if not is_temp and started_ts > 0 and name not in referenced:
                try:
                    if entry.stat().st_mtime >= started_ts - 2.0:
                        is_new_orphan = True
                except OSError:
                    pass
            if is_temp or is_new_orphan:
                try:
                    sz = entry.stat().st_size if entry.is_file() else 0
                    if entry.is_file() or entry.is_symlink():
                        entry.unlink()
                        freed += sz
                except OSError:
                    pass
    return freed


def _prepare_hf_model_if_needed(cfg):
    """Run Splash's JSON-progress model downloader before serve when fetching from Hugging Face."""
    if expand_path(cfg.get("model_dir", "").strip()):
        return True
    model_name = (cfg.get("model") or DEFAULT_MODEL).strip()
    if "/" not in model_name:
        return True
    cmd = [_bundled_python(), "-s", "-u", "-m", "install.models", "--model", model_name]
    draft_model = expand_path(cfg.get("draft_model", "").strip())
    if draft_model:
        cmd += ["--draft-model", draft_model]
    if not cfg.get("vision"):
        cmd += ["--language-only"]
    cmd += ["prepare", "--json-progress"]

    started_ts = time.time()
    base_repo = model_name.split(":", 1)[0]
    with lock:
        download.update(
            active=True,
            cancelled=False,
            proc=None,
            started_ts=started_ts,
            repo=base_repo,
            done_bytes=0,
            total_bytes=0,
            percent=0.0,
            speed_bps=0.0,
            eta_s=None,
            cleaned_bytes=0,
            message="",
            repos_seen=[base_repo],
        )
    add_log(f"== panel: checking/downloading model {model_name} via Hugging Face")
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    proc = subprocess.Popen(
        cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        start_new_session=True, env=env,
    )
    with lock:
        download["proc"] = proc

    last_t = time.monotonic()
    last_done = 0
    last_repo = ""
    speed_ema = 0.0
    err_msg = None

    try:
        for raw in proc.stdout:
            line = raw.decode("utf-8", "replace").strip()
            if not line:
                continue
            with lock:
                if download["cancelled"]:
                    break
            ev = None
            if line.startswith("{"):
                try:
                    ev = json.loads(line)
                except ValueError:
                    ev = None
            if isinstance(ev, dict):
                kind = ev.get("event")
                if kind == "download":
                    repo = str(ev.get("repo") or base_repo)
                    done = int(ev.get("done") or 0)
                    total = int(ev.get("total") or 0)
                    now = time.monotonic()
                    if repo != last_repo:
                        last_repo = repo
                        last_done = done
                        last_t = now
                        speed_ema = 0.0
                    else:
                        dt = now - last_t
                        if dt >= 0.2:
                            inst = max(0.0, (done - last_done) / dt)
                            speed_ema = inst if speed_ema <= 0 else (0.35 * inst + 0.65 * speed_ema)
                            last_done = done
                            last_t = now
                    pct = (100.0 * done / total) if total > 0 else 0.0
                    eta = ((total - done) / speed_ema) if (total > done and speed_ema > 1024) else None
                    with lock:
                        if repo not in download["repos_seen"]:
                            download["repos_seen"].append(repo)
                        download.update(
                            repo=repo,
                            done_bytes=done,
                            total_bytes=total,
                            percent=round(min(100.0, pct), 1),
                            speed_bps=round(speed_ema, 1),
                            eta_s=round(eta, 1) if eta is not None else None,
                        )
                    continue
                if kind == "error":
                    err_msg = str(ev.get("message") or "Model download failed")
                    add_log(f"== panel: download error: {err_msg}")
                    continue
                if kind == "prepared":
                    continue
            add_log(line)
    finally:
        rc = proc.wait()

    with lock:
        was_cancelled = download["cancelled"]
        download["proc"] = None
        download["active"] = False
    if was_cancelled:
        return False
    if rc != 0:
        with lock:
            engine.update(
                state="error",
                proc=None,
                error=err_msg or "Model download failed — check network or download manually.",
            )
        return False
    return True


def do_cancel_download():
    with lock:
        dl_proc = download.get("proc")
        eng_proc = engine.get("proc")
        active = bool(download["active"] or engine["state"] == "loading")
        if not active:
            return False, 0, "No active download to cancel."
        download["cancelled"] = True
        repos = list(download.get("repos_seen") or [])
        cfg = engine.get("config") or load_settings()
        if cfg.get("model"):
            repos.append(cfg["model"])
        repos.append("incoai/Qwen4-35B-A3B-DFlash2")
        started_ts = download.get("started_ts") or (engine.get("started_at") or 0.0)
    add_log("== panel: cancelling download and cleaning incomplete files...")
    if dl_proc:
        stop_proc(dl_proc, wait=4)
    if eng_proc:
        stop_proc(eng_proc, wait=4)
    freed = cleanup_download_residue(repos, started_ts)
    with lock:
        download.update(
            active=False,
            proc=None,
            cleaned_bytes=freed,
            message=f"Cancelled; removed {freed / (1 << 20):.1f} MiB of partial files." if freed > 0 else "Download cancelled.",
        )
        active_reqs.clear()
        engine.update(state="unloaded", proc=None, budget=None, active=None, error=None)
    add_log(f"== panel: download cancelled, cleaned {freed / (1 << 20):.1f} MiB residue")
    return True, freed, download["message"]


def load_worker(cfg):
    _reset_download_state()
    if not _prepare_hf_model_if_needed(cfg):
        return
    for budget in budgets(cfg):
        with lock:
            if engine["state"] != "loading":
                return
            host = memory.host_memory()
            engine["budget"] = budget
            engine["attempts"].append({
                "budget": budget,
                "reclaimable_before": host["reclaimable_mib"],
                "refusals": 0,
                "time": time.strftime("%H:%M:%S"),
                "result": "starting",
            })
        cmd = [ENGINE_EXE, "serve"]
        model_dir = expand_path(cfg.get("model_dir", "").strip())
        draft_model = expand_path(cfg.get("draft_model", "").strip())
        model_name = (cfg.get("model") or DEFAULT_MODEL).strip()
        if model_dir:
            insp = inspect_picked_path("model_dir", model_dir)
            if insp.get("permission_denied"):
                with lock:
                    engine.update(state="error", proc=None, error=insp["summary_en"])
                add_log(f"== panel: {insp['summary_en']}")
                return
            if insp.get("path") and Path(insp["path"]).exists():
                model_dir = insp["path"]
            if not draft_model and insp.get("draft"):
                draft_model = insp["draft"]
                add_log(f"== panel: auto-detected sibling DFlash2 draft at {draft_model}")
            cmd += ["--model-dir", model_dir, "--model", model_name]
        else:
            cmd += ["--model", model_name]
        if draft_model:
            cmd += ["--draft-model", draft_model]
        if cfg.get("vision"):
            mmproj = expand_path(cfg.get("mmproj", "").strip())
            if mmproj:
                cmd += ["--mmproj", mmproj]
        else:
            cmd += ["--language-only"]
        host_bind = (cfg.get("host") or "127.0.0.1").strip()
        if host_bind and host_bind != "127.0.0.1":
            cmd += ["--host", host_bind]
            if host_bind in ("0.0.0.0", "::"):
                for ah in lan_allowed_hosts():
                    cmd += ["--allowed-host", ah]
        cmd += [
            "--port", str(cfg["port"]),
            "--max-memory", budget,
            "--max-concurrent-requests", str(max(1, int(cfg.get("max_concurrent") or 1))),
            "--max-context", cfg["context"],
        ]
        if cfg.get("kv_format") and cfg["kv_format"] != "int8":
            cmd += ["--kv-format", cfg["kv_format"]]
        if cfg.get("api_key"):
            cmd += ["--api-key", cfg["api_key"]]
        served_names, _ = parse_served_names(cfg.get("served_model_name", ""))
        if served_names:
            for alias in served_names:
                cmd += ["--served-model-name", alias]
            cmd += ["--announce-served-name"]
        if cfg.get("persistent_cache", True):
            cmd += ["--persistent-cache"]
        if cfg.get("default_effort"):
            cmd += ["--default-reasoning-effort", cfg["default_effort"]]
        if cfg.get("thinking_budget"):
            cmd += ["--thinking-token-budget", str(cfg["thinking_budget"])]
        if cfg.get("idle_release"):
            cmd += ["--idle-release", cfg["idle_release"]]

        env = sparrow_env(cfg)
        api_model_tag = f" api_model={served_names[0]}" if served_names else ""
        api_key_tag = " api_key=set" if cfg.get("api_key") else ""
        add_log(
            f"== panel: starting Sparrow {SPARROW_VERSION} "
            f"delta={env.get('SPLASH_CACHE_DELTA', '0')} swap={env['SPLASH_PREFILL_SWAP']} "
            f"thin_kv={env['SPLASH_THIN_KV']} kv={cfg.get('kv_format', 'int8')}{api_model_tag}{api_key_tag} persistent={int(bool(cfg.get('persistent_cache', True)))} "
            f"cap={env.get('SPLASH_AHEAD_CAP', '1')} --max-memory {budget} --max-context {cfg['context']} "
            f"--max-concurrent-requests {max(1, int(cfg.get('max_concurrent') or 1))} "
            f"--host {host_bind} --port {cfg['port']} (reclaimable {host['reclaimable_mib']} MiB)"
        )
        with lock:
            engine["last_err_line"] = ""
        proc = subprocess.Popen(
            cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            start_new_session=True, env=env,
        )
        with lock:
            engine["proc"] = proc
        threading.Thread(target=reader, args=(proc,), daemon=True).start()
        result = None
        while result is None:
            time.sleep(1)
            with lock:
                if engine["state"] != "loading":
                    return
                att = engine["attempts"][-1]
            st = fetch_status(cfg["port"], cfg.get("api_key", ""), host_bind)
            if st and st.get("ready"):
                result = "ready"
            elif proc.poll() is not None:
                result = "exited"
            elif att["refusals"] >= REFUSALS_PER_BUDGET:
                result = "refused"
        with lock:
            if result == "exited" and att["refusals"]:
                result = "refused"
            att["result"] = result
            if result == "ready":
                engine.update(state="ready", ready_at=time.time(), error=None)
                add_log(f"== panel: ready with --max-memory {budget}")
                return
        stop_proc(proc, wait=10)
        if result == "exited" and att["refusals"] == 0:
            with lock:
                detail = engine.get("last_err_line") or "Engine exited during startup — check Logs in Monitor tab."
                engine.update(state="error", proc=None, error=detail)
            return
        add_log(f"== panel: --max-memory {budget} refused for lack of free memory")
    with lock:
        msg = (
            "Not enough free memory: all automatic budgets were refused. Close heavy apps and retry."
            if cfg["memory"] == "auto"
            else f"Manual budget {cfg['manual_memory']} refused: lower the budget or switch to Auto."
        )
        engine.update(state="error", proc=None, error=msg)


def do_load(cfg):
    with lock:
        if engine["state"] in ("loading", "ready"):
            return False, "Engine is already running — unload it first."
        if not Path(ENGINE_EXE).exists():
            return False, f"Sparrow executable not found at {ENGINE_EXE}."
        if port_busy(cfg["port"], cfg.get("host", "127.0.0.1")):
            return False, f"Port {cfg['port']} is already in use."
        if not (cfg.get("model") or "").strip():
            return False, "Model name cannot be empty."
        served_names, served_err = parse_served_names(cfg.get("served_model_name", ""))
        if served_err:
            return False, served_err
        cfg["served_model_name"] = ", ".join(served_names)
        api_key, key_err = validate_api_key(cfg.get("api_key", ""))
        if key_err:
            return False, key_err
        cfg["api_key"] = api_key
        model_dir = expand_path(cfg.get("model_dir", "").strip())
        if model_dir and not Path(model_dir).exists():
            return False, f"Local model path not found: {model_dir}"
        draft_model = expand_path(cfg.get("draft_model", "").strip())
        if draft_model and not Path(draft_model).exists() and "/" not in cfg.get("draft_model", ""):
            return False, f"Draft model path not found: {draft_model}"
        if cfg.get("vision"):
            mmproj = expand_path(cfg.get("mmproj", "").strip())
            if mmproj and not Path(mmproj).exists():
                return False, f"Vision mmproj file not found: {mmproj}"
        if cfg["memory"] != "auto" and not re.fullmatch(r"\d+(\.\d+)?[GM]", cfg["manual_memory"]):
            return False, "Manual memory format must look like 7424M, 8G, or 8.5G."
        if not re.fullmatch(r"\d+[KM]?", cfg["context"]):
            return False, "Context format must look like 32K, 96K, or 65536."
        try:
            cfg["max_concurrent"] = int(cfg.get("max_concurrent", 1))
            if not 1 <= cfg["max_concurrent"] <= 64:
                raise ValueError
        except (TypeError, ValueError):
            return False, "Max concurrent requests must be an integer between 1 and 64."
        if cfg.get("kv_format", "int8") not in KV_FORMATS:
            return False, "KV cache format must be int8, nvfp4, bf16, or q4_gs32_zpf16."
        if cfg.get("default_effort", "") not in EFFORTS:
            return False, "Default reasoning effort must be none, low, high, xhigh, or empty."
        if cfg.get("thinking_budget") not in ("", None) and not re.fullmatch(r"\d+", str(cfg["thinking_budget"])):
            return False, "Thinking token budget must be an integer or empty."
        if cfg.get("idle_release") and not re.fullmatch(r"\d+[smh]?|off", cfg["idle_release"]):
            return False, "Idle release format must look like 600, 10m, 1h, off, or empty."
        cfg["onboarded"] = True
        save_settings(cfg)
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        engine.update(
            state="loading",
            config=cfg,
            attempts=[],
            error=None,
            started_at=time.time(),
            ready_at=None,
            active=None,
            log_file=str(LOG_DIR / f"sparrow-panel-{time.strftime('%Y%m%d-%H%M')}.log"),
        )
        active_reqs.clear()
        requests.clear()
    threading.Thread(target=load_worker, args=(cfg,), daemon=True).start()
    return True, "Loading engine..."


def do_unload():
    with lock:
        if download["active"]:
            pass
        else:
            proc = engine["proc"]
            if engine["state"] not in ("loading", "ready", "error"):
                return False, "No engine started by this panel is running."
            engine["state"] = "unloading"
    if download["active"]:
        ok, _, msg = do_cancel_download()
        return ok, msg
    add_log("== panel: unloading")
    stop_proc(proc)
    with lock:
        active_reqs.clear()
        engine.update(state="unloaded", proc=None, budget=None, active=None)
    add_log("== panel: unloaded")
    return True, "Unloaded"


def summarize(st):
    if not st:
        return None
    g, a, se = st.get("memory_governor") or {}, st.get("memory_actual") or {}, st.get("streamed_experts") or {}
    d, p = se.get("decode") or {}, se.get("prefill") or {}
    return {
        "ready": st.get("ready"),
        "pressure": st.get("memory_pressure"),
        "thermal": st.get("thermal_state"),
        "context_tokens": st.get("maximum_context_tokens"),
        "current_mib": a.get("current_bytes", 0) // memory.MiB,
        "peak_mib": a.get("peak_bytes", 0) // memory.MiB,
        "limit_mib": g.get("limit_bytes", 0) // memory.MiB,
        "host_available_mib": g.get("host_available_bytes", 0) // memory.MiB,
        "slots": se.get("slots"),
        "experts": se.get("experts"),
        "decode_hit": d.get("hit_rate"),
        "prefill_hit": p.get("hit_rate"),
        "read_bytes": (d.get("read_bytes") or 0) + (p.get("read_bytes") or 0),
        "decode_read_bytes": d.get("read_bytes"),
        "prefill_read_bytes": p.get("read_bytes"),
        "requests": st.get("requests"),
        "active": len(st.get("active_requests") or []),
        "ttft_p50_ms": ((st.get("metrics") or {}).get("ttft_ms") or {}).get("p50"),
        "disk_used_bytes": (st.get("disk") or {}).get("used_bytes"),
        "kv_pages_active": (st.get("kv") or {}).get("pages_active"),
        "instance": st.get("instance"),
        "kv_block_tokens": (st.get("kv") or {}).get("block_tokens") or 32,
        "kv_pages_cache": (st.get("kv") or {}).get("pages_cache"),
        "kv_pages_allocated": (st.get("kv") or {}).get("pages_allocated"),
        "queued": (st.get("admission") or {}).get("waiting"),
        "cache_reused_tokens": (st.get("cache") or {}).get("reused_tokens"),
        "cache_prompt_tokens": (st.get("cache") or {}).get("prompt_tokens"),
        "cache_hits": (st.get("cache") or {}).get("hits"),
        "state_entries": (st.get("state") or {}).get("entries"),
        "state_bytes": (st.get("state") or {}).get("bytes"),
        "state_disk_bytes": (st.get("state") or {}).get("disk_bytes"),
        "state_evictions": (st.get("state") or {}).get("evictions"),
        "draft_acceptance": (st.get("metrics") or {}).get("draft_acceptance_rate"),
        "slot_bytes": se.get("slot_bytes"),
        "arena_bytes": se.get("arena_bytes"),
        "weights_released": (st.get("weights") or {}).get("released"),
    }


def _sysctl(name):
    return subprocess.run(["sysctl", "-n", name], capture_output=True, text=True).stdout.strip()


def _disk_bytes():
    out = subprocess.run(
        ["ioreg", "-c", "IOBlockStorageDriver", "-r", "-w", "0"],
        capture_output=True, text=True,
    ).stdout
    r = sum(int(x) for x in re.findall(r'"Bytes \(Read\)"=(\d+)', out))
    w = sum(int(x) for x in re.findall(r'"Bytes \(Write\)"=(\d+)', out))
    return r, w


def sys_sampler():
    sysinfo.update(chip=_sysctl("machdep.cpu.brand_string"), cpu_cores=int(_sysctl("hw.ncpu") or 0))
    out = subprocess.run(["ioreg", "-r", "-c", "IOAccelerator", "-l"], capture_output=True, text=True).stdout
    m = re.search(r'"gpu-core-count" ?= ?(\d+)', out)
    sysinfo["gpu_cores"] = int(m.group(1)) if m else None
    prev = (time.time(), *_disk_bytes())
    while True:
        try:
            top = subprocess.run(["top", "-l", "2", "-n", "0", "-s", "1"], capture_output=True, text=True).stdout
            cpu = re.findall(r"CPU usage: ([\d.]+)% user, ([\d.]+)% sys", top)
            out = subprocess.run(["ioreg", "-r", "-c", "IOAccelerator", "-d", "1"], capture_output=True, text=True).stdout
            gpu = re.search(r'"Device Utilization %"=(\d+)', out)
            now = (time.time(), *_disk_bytes())
            dt = max(0.01, now[0] - prev[0])
            with lock:
                sysinfo.update(
                    cpu_util=round(float(cpu[-1][0]) + float(cpu[-1][1]), 1) if cpu else None,
                    gpu_util=int(gpu.group(1)) if gpu else None,
                    disk_read_mbs=round((now[1] - prev[1]) / 1e6 / dt, 1),
                    disk_write_mbs=round((now[2] - prev[2]) / 1e6 / dt, 1),
                )
            prev = now
        except Exception as e:
            add_log(f"== panel: system sampler error {e!r}")
        time.sleep(1)


def sampler():
    idle_polls = 0
    last_hist_t = 0.0
    while True:
        fast = False
        try:
            host = memory.host_memory()
            with lock:
                cfg = engine["config"] or load_settings()
                own = engine["state"] in ("loading", "ready")
            port = cfg["port"]
            st = fetch_status(port, cfg.get("api_key", ""), cfg.get("host", "127.0.0.1"))
            now = time.time()
            with lock:
                last_status.update(data=st, port=port, external=bool(st) and not own)
                s = summarize(st)
                live_reqs = (st.get("active_requests") or []) if st else []
                if st and live_reqs:
                    sync_active_progress(st)
                    idle_polls = 0
                elif st and st.get("ready") and engine["active"] is not None:
                    idle_polls += 1
                    if idle_polls >= 2:
                        active_reqs.clear()
                        engine["active"] = None
                        idle_polls = 0
                else:
                    idle_polls = 0
                if now - last_hist_t >= 1.9:
                    last_hist_t = now
                    history.append({
                        "t": now,
                        "reclaimable": host["reclaimable_mib"],
                        "swap": host["swap_used_mib"],
                        "pressure": host["pressure"],
                        "current": s and s["current_mib"],
                        "peak": s and s["peak_mib"],
                        "decode_hit": s and s["decode_hit"],
                        "read_bytes": s and s["read_bytes"],
                        "gpu": sysinfo["gpu_util"],
                        "cpu": sysinfo["cpu_util"],
                        "disk_read": sysinfo["disk_read_mbs"],
                        "thermal": s and s["thermal"],
                    })
                if own and engine["state"] == "ready" and engine["proc"] and engine["proc"].poll() is not None:
                    engine.update(state="error", proc=None, error="Engine exited unexpectedly — check Logs.")
                fast = bool(live_reqs) or bool(active_reqs) or engine["state"] == "loading"
        except Exception as e:
            add_log(f"== panel: sampler error {e!r}")
        time.sleep(0.5 if fast else 2.0)


def _parse_context_tokens(ctx_str):
    m = re.fullmatch(r"(\d+)([KM])?", str(ctx_str or "96K").strip().upper())
    if not m:
        return 98304
    n = int(m.group(1))
    return n * 1024 * 1024 if m.group(2) == "M" else n * 1024 if m.group(2) == "K" else n


def state_json():
    host = memory.host_memory()
    auto, fits = memory.auto_budget(host["reclaimable_mib"], host=host)
    with lock:
        e = {k: v for k, v in engine.items() if k != "proc"}
        e["pid"] = engine["proc"].pid if engine["proc"] else None
        s = load_settings()
        active_cfg = e.get("config") or s
        st_sum = summarize(last_status["data"])
        api_model = effective_api_model(active_cfg)
        ctx_tokens = (st_sum and st_sum.get("context_tokens")) or _parse_context_tokens(active_cfg.get("context", "96K"))
        return {
            "version": SPARROW_VERSION,
            "engine": e,
            "settings": s,
            "host": host,
            "auto_budget": {
                "mib": auto,
                "fits": fits,
                "min": memory.MIN_BUDGET_MIB,
                "max": memory.max_budget_for_host(host["total_mib"]),
            },
            "status": st_sum,
            "external": last_status["external"],
            "status_port": last_status["port"],
            "history": list(history),
            "requests": list(requests),
            "contexts": CONTEXTS,
            "model": active_cfg.get("model", DEFAULT_MODEL),
            "api_model": api_model,
            "api_model_aliases": parse_served_names(active_cfg.get("served_model_name", ""))[0],
            "api_key_enabled": bool(active_cfg.get("api_key")),
            "lan_ip": lan_ip(),
            "agent_snippets": agents.agent_snippets(
                int(active_cfg.get("port", 8000)),
                api_model,
                ctx_tokens,
                active_cfg.get("api_key", ""),
            ),
            "efforts": EFFORTS,
            "delta_max": DELTA_MAX,
            "sys": dict(sysinfo),
            "panel_started": PANEL_STARTED,
            "download": {k: v for k, v in download.items() if k not in ("proc", "repos_seen")},
            "update": update_mgr.compact_snapshot(),
            "needs_onboarding": (
                not bool(s.get("onboarded"))
                and e["state"] == "unloaded"
                and not last_status["external"]
            ),
        }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            return self.send(200, (HERE / "index.html").read_bytes(), "text/html")
        if path == "/api/state":
            return self.send(200, state_json())
        if path == "/api/update":
            return self.send(200, update_mgr.snapshot())
        if path == "/api/logs":
            with lock:
                return self.send(200, {"lines": list(log_ring)})
        self.send(404, {"error": "not found"})

    def do_POST(self):
        origin = self.headers.get("Origin")
        if origin and origin != f"http://{self.headers.get('Host')}":
            return self.send(403, {"ok": False, "message": "forbidden origin"})
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self.send(400, {"ok": False, "message": "invalid JSON"})
        if self.path == "/api/chat":
            return self.proxy_chat(body)
        if self.path == "/api/pick-path":
            res = pick_native_path(body.get("kind", ""), body.get("initial", ""))
            return self.send(200 if res.get("ok") else 400, res)
        if self.path == "/api/inspect-path":
            res = inspect_picked_path(body.get("kind", ""), body.get("path", ""))
            return self.send(200 if res.get("ok") else 400, res)
        if self.path == "/api/setup-agent":
            agent = (body.get("agent") or "dsh").strip().lower()
            if agent not in ("dsh", "deepseek-harness"):
                return self.send(400, {"ok": False, "message": f"Unsupported auto-setup agent: {agent}"})
            with lock:
                cfg = engine["config"] or load_settings()
                st_sum = summarize(last_status["data"])
            port = int(cfg.get("port", 8000))
            api_model = effective_api_model(cfg)
            ctx_tokens = (st_sum and st_sum.get("context_tokens")) or _parse_context_tokens(cfg.get("context", "96K"))
            try:
                res = agents.apply_dsh_setup(
                    f"http://127.0.0.1:{port}/v1",
                    api_model,
                    ctx_tokens,
                    api_key=cfg.get("api_key", ""),
                    dry_run=bool(body.get("dry_run", False)),
                )
                return self.send(200, res)
            except Exception as e:
                return self.send(500, {"ok": False, "message": str(e)})
        if self.path == "/api/test-agent":
            with lock:
                cfg = engine["config"] or load_settings()
            res = agents.run_agent_wire_test(
                int(cfg.get("port", 8000)),
                effective_api_model(cfg),
                api_key=cfg.get("api_key", ""),
            )
            return self.send(200 if res.get("ok") else 502, res)
        if self.path in ("/api/load", "/api/reload", "/api/settings"):
            cfg = {**load_settings(), **{k: body[k] for k in DEFAULTS if k in body}}
            try:
                cfg["cache_delta"] = round(float(cfg.get("cache_delta") or 0), 2)
            except (TypeError, ValueError):
                return self.send(400, {"ok": False, "message": "Cache bias δ must be a number (e.g. 0.3)."})
            if not 0 <= cfg["cache_delta"] <= DELTA_MAX:
                return self.send(400, {"ok": False, "message": f"Cache bias δ must be between 0 and {DELTA_MAX:g}."})
            try:
                cfg["ahead_cap"] = int(cfg.get("ahead_cap", 1))
                if not 0 <= cfg["ahead_cap"] <= 8:
                    raise ValueError
            except (TypeError, ValueError):
                return self.send(400, {"ok": False, "message": "Decode ahead cap must be an integer between 0 and 8."})
            try:
                cfg["max_concurrent"] = int(cfg.get("max_concurrent", 1))
                if not 1 <= cfg["max_concurrent"] <= 64:
                    raise ValueError
            except (TypeError, ValueError):
                return self.send(400, {"ok": False, "message": "Max concurrent requests must be an integer between 1 and 64."})
            cfg["kv_format"] = (cfg.get("kv_format") or "int8").strip()
            if cfg["kv_format"] not in KV_FORMATS:
                return self.send(400, {"ok": False, "message": "KV cache format must be int8, nvfp4, bf16, or q4_gs32_zpf16."})
            served_names, served_err = parse_served_names(cfg.get("served_model_name", ""))
            if served_err:
                return self.send(400, {"ok": False, "message": served_err})
            cfg["served_model_name"] = ", ".join(served_names)
            api_key, key_err = validate_api_key(cfg.get("api_key", ""))
            if key_err:
                return self.send(400, {"ok": False, "message": key_err})
            cfg["api_key"] = api_key
            cfg["prefill_swap"] = bool(cfg.get("prefill_swap", True))
            cfg["thin_kv"] = bool(cfg.get("thin_kv", True))
            cfg["persistent_cache"] = bool(cfg.get("persistent_cache", True))
            cfg["vision"] = bool(cfg.get("vision"))
            if "onboarded" in body:
                cfg["onboarded"] = bool(body["onboarded"])
            host_val, host_err = validate_host(cfg.get("host", "127.0.0.1"))
            if host_err:
                return self.send(400, {"ok": False, "message": host_err})
            cfg["host"] = host_val
            try:
                cfg["port"] = int(cfg["port"])
            except (TypeError, ValueError):
                return self.send(400, {"ok": False, "message": "Port must be an integer."})
            if not 1024 <= cfg["port"] <= 65535 or cfg["port"] == PANEL_PORT:
                return self.send(400, {"ok": False, "message": "Port must be 1024-65535 and differ from the panel port."})
            if self.path == "/api/settings":
                if cfg.get("default_effort", "") not in EFFORTS:
                    return self.send(400, {"ok": False, "message": "Default effort must be none, low, high, xhigh, or empty."})
                save_settings(cfg)
                return self.send(200, {"ok": True, "message": "Saved (takes effect on next load)."})
            if self.path == "/api/reload" and engine["state"] in ("loading", "ready", "error"):
                do_unload()
                time.sleep(2)
            ok, msg = do_load(cfg)
            return self.send(200 if ok else 409, {"ok": ok, "message": msg})
        if self.path == "/api/unload":
            ok, msg = do_unload()
            return self.send(200 if ok else 409, {"ok": ok, "message": msg})
        if self.path == "/api/cancel-download":
            ok, freed, msg = do_cancel_download()
            return self.send(200 if ok else 409, {"ok": ok, "cleaned_bytes": freed, "message": msg})
        if self.path == "/api/update/check":
            ok, snap = update_mgr.check(manual=bool(body.get("manual", True)))
            return self.send(200 if ok else 502, {"ok": ok, "update": snap, "message": snap.get("error") or ""})
        if self.path == "/api/update/download":
            ok, msg = update_mgr.start_download()
            return self.send(200 if ok else 409, {"ok": ok, "message": msg, "update": update_mgr.snapshot()})
        if self.path == "/api/update/cancel":
            ok, msg = update_mgr.cancel_download()
            return self.send(200 if ok else 409, {"ok": ok, "message": msg, "update": update_mgr.snapshot()})
        if self.path == "/api/update/install":
            ok, msg = update_mgr.start_install()
            return self.send(200 if ok else 409, {"ok": ok, "message": msg, "relaunching": ok, "update": update_mgr.snapshot()})
        if self.path == "/api/update/skip":
            snap = update_mgr.skip_version(str(body.get("version") or ""))
            return self.send(200, {"ok": True, "update": snap})
        if self.path == "/api/update/prefs":
            with lock:
                s = load_settings()
                if "auto_check_updates" in body:
                    s["auto_check_updates"] = bool(body["auto_check_updates"])
                if "auto_download_updates" in body:
                    s["auto_download_updates"] = bool(body["auto_download_updates"])
                save_settings(s)
            return self.send(200, {"ok": True, "update": update_mgr.snapshot()})
        self.send(404, {"ok": False, "message": "not found"})

    def proxy_chat(self, body):
        with lock:
            cfg = engine["config"] or load_settings()
            port = cfg["port"]
            ch = connect_host(cfg.get("host", "127.0.0.1"))
            url_host = f"[{ch}]" if ":" in ch else ch
            model_name = effective_api_model(cfg)
            api_key = cfg.get("api_key", "")
        body["stream"] = True
        body.setdefault("stream_options", {"include_usage": True})
        body["model"] = model_name
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        req = urllib.request.Request(
            f"http://{url_host}:{port}/v1/chat/completions",
            data=json.dumps(body).encode(),
            headers=headers,
        )
        try:
            up = urllib.request.urlopen(req, timeout=900)
        except urllib.error.HTTPError as e:
            return self.send(e.code, {"ok": False, "message": e.read().decode("utf-8", "replace")[:500]})
        except Exception as e:
            return self.send(502, {"ok": False, "message": f"Cannot reach Sparrow engine on port {port}: {e}"})
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        finish = None
        try:
            for line in up:
                self.wfile.write(line)
                self.wfile.flush()
                if line.startswith(b"data: {") and b'"finish_reason":"' in line.replace(b" ", b""):
                    try:
                        for ch in json.loads(line[6:]).get("choices") or []:
                            finish = ch.get("finish_reason") or finish
                    except ValueError:
                        pass
        except (BrokenPipeError, ConnectionResetError):
            finish = "cancelled"
        finally:
            up.close()
            if finish and finish != "cancelled":
                with lock:
                    chat_finish.append((time.time(), finish))


PANEL_PORT = 8787
PANEL_STARTED = time.time()

update_mgr = updater.UpdateManager(
    current_version=SPARROW_VERSION,
    updates_dir=UPDATES_DIR,
    log_fn=add_log,
    unload_engine_fn=do_unload,
    load_settings_fn=load_settings,
    save_settings_fn=save_settings,
)

if __name__ == "__main__":
    args = sys.argv[1:]
    if "--port" in args:
        PANEL_PORT = int(args[args.index("--port") + 1])
    keep = "--keep-engine" in args
    srv = ThreadingHTTPServer(("127.0.0.1", PANEL_PORT), Handler)
    threading.Thread(target=sampler, daemon=True).start()
    threading.Thread(target=sys_sampler, daemon=True).start()
    update_mgr.maybe_auto_check_on_startup()
    print(
        f"Sparrow panel: http://127.0.0.1:{PANEL_PORT}  "
        f"(Ctrl-C to quit{'' if keep else '; unloads the engine it started'})",
        flush=True,
    )

    def quit_(*_):
        threading.Thread(target=srv.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, quit_)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    if not keep and engine["proc"]:
        print("Unloading Sparrow engine...", flush=True)
        do_unload()
