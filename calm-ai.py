#!/usr/bin/env python3
"""calm-ai: collector for Claude Code, Antigravity and Codex limits, outages and local sessions, and Grok usage.

Python 3 stdlib only. Supports `claude`, `agy`, `codex` and `grok` (Specs 004 and 007).
Writes atomic state to $XDG_RUNTIME_DIR/calm-ai/state.json for the Cinnamon applet.

    python3 -I calm-ai.py --poll           # public status feeds + agy/grok usage if that tool is running
    python3 -I calm-ai.py --agy-if-open    # refresh agy usage only if agy is running
    python3 -I calm-ai.py --on-open        # rebuild state; refresh agy if running or unseeded
    python3 -I calm-ai.py --force-agy      # force one agy usage --json fetch now
    python3 -I calm-ai.py --rebuild-only   # local files only, zero network, zero subprocess
    python3 -I calm-ai.py --print          # print calm text summary of current state
"""
import argparse
import datetime as dt
import fcntl
import gzip
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

CLAUDE_STATUS_URL = "https://status.claude.com/api/v2/summary.json"
OPENAI_STATUS_URL = "https://status.openai.com/api/v2/summary.json"
GCP_STATUS_URL = "https://status.cloud.google.com/incidents.json"
GWS_STATUS_URL = "https://www.google.com/appsstatus/dashboard/incidents.json"

HTTP_TIMEOUT = 8
STALE_AGE_SECONDS = 1800
BUSY_TTL_SECONDS = 1800
AGY_OPEN_TTL_SECONDS = 120
AGY_STOP_TTL_SECONDS = 60
GROK_OPEN_TTL_SECONDS = 120
GROK_USAGE_TIMEOUT = 25
LOW_THRESHOLD_PCT = 15
WINDOW_SECONDS = {"5h": 5 * 3600, "week": 7 * 86400}
WEEK_PACE_SECONDS = 86400
CODEX_LOGS = 8
CODEX_TAIL_BYTES = 512 * 1024
CODEX_WINDOWS = {300: "five_hour", 10080: "seven_day"}
USER_AGENT = "calm-ai/0.1"


def runtime_dir():
    base = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/calm-ai-{os.getuid()}"
    return Path(base) / "calm-ai"


def state_home():
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "calm-ai"


def find_bin(name):
    found = shutil.which(name)
    if found:
        return found
    candidate = Path.home() / ".local" / "bin" / name
    if candidate.is_file() and os.access(candidate, os.X_OK):
        return str(candidate)
    return None


def detect_tools():
    home = Path.home()
    return {
        "claude": bool(find_bin("claude")) and (home / ".claude").is_dir(),
        "agy": bool(find_bin("agy")) and (home / ".gemini" / "antigravity-cli").is_dir(),
        # Codex lives under nvm, outside the timer's PATH, so its sign-in file stands for it. Never opened.
        "codex": (home / ".codex" / "auth.json").is_file(),
        "grok": bool(find_bin("grok")) and (home / ".grok").is_dir(),
    }


def atomic_write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
            fh.write("\n")
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            val = json.load(fh)
        return val if isinstance(val, type(default)) else default
    except (OSError, ValueError):
        return default


def parse_timestamp(raw):
    if raw is None or raw == "":
        return None
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return float(raw)
    if isinstance(raw, str):
        try:
            s = raw.strip()
            if s.endswith("Z"):
                s = s[:-1] + "+00:00"
            return dt.datetime.fromisoformat(s).timestamp()
        except ValueError:
            return None
    return None


def format_reset(ts, now_ts):
    if ts is None:
        return ""
    local_reset = dt.datetime.fromtimestamp(ts).astimezone()
    local_now = dt.datetime.fromtimestamp(now_ts).astimezone()
    if local_reset.date() == local_now.date():
        return local_reset.strftime("%H:%M")
    return local_reset.strftime("%a %H:%M")


def format_age(seconds):
    if seconds is None or seconds <= STALE_AGE_SECONDS:
        return None
    if seconds < 3600:
        return f"{int(seconds // 60)}m ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)}h ago"
    return f"{int(seconds // 86400)}d ago"


def format_clock(ts):
    if not ts:
        return ""
    return dt.datetime.fromtimestamp(ts).astimezone().strftime("%H:%M")


def meter(window, rem, resets_at, now_ts, state, pool=None):
    """Fields the popover pies draw from: remaining %, window, pool, reset clock, state."""
    return {
        "window": window,
        "pool": pool,
        "rem": rem,
        "reset": format_reset(resets_at, now_ts),
        "state": state,
    }


def run_out(window, used, resets_at, read_at, now_ts, readings=()):
    """When this window empties at the current pace, or None if it lasts until the refill.

    5-hour: pace since the window opened. Weekly: pace over the last 24 hours of saved readings,
    or since the window opened until there are 24 hours to go on.
    """
    length = WINDOW_SECONDS.get(window)
    if not length or resets_at is None or read_at is None or not 0 < used < 100:
        return None
    elapsed = read_at - (resets_at - length)
    if elapsed < length * 0.1:
        return None  # too early in the window to call it a pace
    spent = used
    if window == "week":
        cutoff = read_at - WEEK_PACE_SECONDS
        before = [r for r in readings if r[0] <= cutoff and abs(r[2] - resets_at) < 3600]
        if before:
            spent, elapsed = used - before[-1][1], WEEK_PACE_SECONDS
    if spent <= 0:
        return None
    out = read_at + (100.0 - used) * elapsed / spent
    out = -(-out // 600) * 600  # up to the next ten minutes; it's an estimate
    return out if now_ts < out < resets_at else None


def format_out(ts, now_ts):
    if ts is None:
        return None
    clock = format_reset(ts, now_ts)
    return "out ~" + clock.split()[0]  # another day: the day is enough


def read_codex_reading(path):
    """The last limits Codex wrote in one session log, or None. Only the limit fields are kept."""
    try:
        with open(path, "rb") as fh:
            start = max(0, os.fstat(fh.fileno()).st_size - CODEX_TAIL_BYTES)
            fh.seek(start)
            lines = fh.read().split(b"\n")
    except OSError:
        return None
    for line in reversed(lines[1:] if start else lines):
        if b'"rate_limits"' not in line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        payload = rec.get("payload") if isinstance(rec, dict) else None
        if not isinstance(payload, dict) or payload.get("type") != "token_count":
            continue
        limits = payload.get("rate_limits")
        read_at = parse_timestamp(rec.get("timestamp"))
        if not isinstance(limits, dict) or limits.get("limit_id") != "codex" or read_at is None:
            continue
        found = {}
        for slot in ("primary", "secondary"):
            bucket = limits.get(slot)
            key = CODEX_WINDOWS.get(bucket.get("window_minutes")) if isinstance(bucket, dict) else None
            if key:
                found[key] = {"used_percentage": bucket.get("used_percent"), "resets_at": bucket.get("resets_at")}
        return {"updated_at": read_at, "rate_limits": found}
    return None


def read_codex_limits(sessions_dir=None):
    """The newest limits in Codex's own session logs, in the shape Claude's limits have."""
    sessions_dir = sessions_dir or Path.home() / ".codex" / "sessions"
    logs = []
    for path in sessions_dir.rglob("*.jsonl"):
        try:
            logs.append((path.stat().st_mtime, path))
        except OSError:
            continue
    readings = [read_codex_reading(p) for _, p in sorted(logs, reverse=True)[:CODEX_LOGS]]
    return max((r for r in readings if r), key=lambda r: r["updated_at"], default={})


def weekly_readings(cache, claude_limits, codex_limits=None):
    """The current weekly figures as {pool: [read_at, used %, resets_at]}."""
    found = {}
    for key, limits in (("claude", claude_limits), ("codex", codex_limits or {})):
        bucket = (limits.get("rate_limits") or {}).get("seven_day") or {}
        found[key] = [limits.get("updated_at"), bucket.get("used_percentage"), bucket.get("resets_at")]
    agy = cache.get("agy") or {}
    data = ((agy.get("payload") or {}).get("command") or {}).get("data") or {}
    for grp in data.get("groups") or []:
        name = (grp.get("name") or "").lower()
        key = "agy-3p" if "claude" in name or "gpt" in name else "agy"
        for b in grp.get("buckets") or []:
            frac = b.get("remaining_fraction")
            if (b.get("window") or "").lower() == "weekly" and isinstance(frac, (int, float)):
                found[key] = [agy.get("updated_at"), 100.0 - float(frac) * 100.0, b.get("reset_time")]
    grok = cache.get("grok") or {}
    payload = grok.get("payload") if isinstance(grok.get("payload"), dict) else {}
    used = payload.get("usedPercent")
    if isinstance(used, (int, float)) and not isinstance(used, bool):
        found["grok"] = [grok.get("updated_at"), float(used), payload.get("resetsAt")]
    out = {}
    for key, (read_at, used, resets_at) in found.items():
        read_at, resets_at = parse_timestamp(read_at), parse_timestamp(resets_at)
        if read_at is not None and resets_at is not None and isinstance(used, (int, float)):
            out[key] = [read_at, float(used), resets_at]
    return out


def record_readings(history, current):
    """Add changed readings, and drop those older than the last one before the 24-hour mark."""
    new = {}
    for key in set(history) | set(current):
        old = history.get(key)
        rows = [r for r in (old if isinstance(old, list) else [])
                if isinstance(r, list) and len(r) == 3 and all(isinstance(v, (int, float)) for v in r)]
        cur = current.get(key)
        if cur:
            last = rows[-1] if rows else None
            if last is None or (cur[0] > last[0] and (cur[1] != last[1] or abs(cur[2] - last[2]) >= 3600)):
                rows.append(cur)
            older = [i for i, r in enumerate(rows) if r[0] <= cur[0] - WEEK_PACE_SECONDS]
            rows = rows[older[-1]:] if older else rows
        new[key] = rows
    return new


def fetch_json_conditional(url, meta, urlopen_fn=urllib.request.urlopen):
    """Return (status, payload, new_meta) where status is 'ok', 'not_modified', or 'error'."""
    headers = {"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"}
    if meta.get("etag"):
        headers["If-None-Match"] = meta["etag"]
    if meta.get("last_modified"):
        headers["If-Modified-Since"] = meta["last_modified"]
    req = urllib.request.Request(url, headers=headers)
    try:
        with urlopen_fn(req, timeout=HTTP_TIMEOUT) as resp:
            raw = resp.read()
            if resp.headers.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)
            payload = json.loads(raw.decode("utf-8"))
            new_meta = {
                "etag": resp.headers.get("ETag") or meta.get("etag"),
                "last_modified": resp.headers.get("Last-Modified") or meta.get("last_modified"),
            }
            return "ok", payload, new_meta
    except urllib.error.HTTPError as exc:
        if exc.code == 304:
            return "not_modified", None, meta
        return "error", None, meta
    except (OSError, ValueError, urllib.error.URLError):
        return "error", None, meta


# Only the services Claude Code runs on; claude.ai, the apps and other products are not ours.
CLAUDE_COMPONENTS = ("claude code", "claude api")


def _is_claude_component(name):
    return (name or "").strip().lower().startswith(CLAUDE_COMPONENTS)


def parse_claude_status(payload):
    return parse_status_page(payload, _is_claude_component, "Service disruption on Claude Code.")


# Only what the Codex command line runs on, with the names people know them by.
CODEX_COMPONENTS = {"codex api": "Codex API", "cli": "Codex CLI"}


def parse_openai_status(payload):
    return parse_status_page(payload, lambda name: (name or "").strip().lower() in CODEX_COMPONENTS,
                             "Service disruption on Codex.", CODEX_COMPONENTS)


def parse_status_page(payload, is_ours, fallback, names=None):
    if not isinstance(payload, dict):
        return None
    incidents = payload.get("incidents") or []
    for inc in incidents:
        if not isinstance(inc, dict):
            continue
        status = (inc.get("status") or "").lower()
        if status in ("resolved", "postmortem"):
            continue
        comps = [c.get("name", "") for c in (inc.get("components") or []) if isinstance(c, dict)]
        if any(is_ours(c) for c in comps):
            return (inc.get("name") or "").strip() or fallback
    for comp in payload.get("components") or []:
        if not isinstance(comp, dict) or not is_ours(comp.get("name")):
            continue
        if (comp.get("status") or "operational").lower() != "operational":
            name = comp["name"].strip()
            return f"{(names or {}).get(name.lower(), name)} is degraded."
    return None


def parse_google_incidents(payload, keywords):
    if not isinstance(payload, list):
        return None
    for item in payload:
        if not isinstance(item, dict) or item.get("end"):
            continue
        products = [
            (p.get("title") or "")
            for p in (item.get("affected_products") or [])
            if isinstance(p, dict)
        ]
        service_name = item.get("service_name") or ""
        blob = " ".join(products + [service_name]).lower()
        if any(k in blob for k in keywords):
            desc = (item.get("external_desc") or "").strip()
            first_line = desc.splitlines()[0] if desc else ""
            if len(first_line) > 84:
                first_line = first_line[:81].rstrip() + "..."
            return first_line or "Active Gemini service disruption."
    return None


def grok_open(proc=Path("/proc")):
    """Whether a grok of ours is running."""
    for comm in proc.glob("[0-9]*/comm"):
        try:
            if comm.read_text(encoding="utf-8").strip() == "grok" and comm.stat().st_uid == os.getuid():
                return True
        except (OSError, ValueError):
            continue
    return False


def fetch_grok_usage(runner=subprocess.run):
    grok_bin = find_bin("grok")
    if not grok_bin:
        return None, "unavailable"
    try:
        proc = runner([grok_bin, "usage", "--json"], capture_output=True, text=True, timeout=GROK_USAGE_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        return None, "unavailable"
    if proc.returncode != 0:
        return None, "unavailable"
    try:
        payload = json.loads(proc.stdout)
    except ValueError:
        return None, "unavailable"
    if not isinstance(payload, dict) or payload.get("status") != "ok":
        return None, "unavailable"
    used = payload.get("usedPercent")
    if not isinstance(used, (int, float)) or isinstance(used, bool):
        return None, "unavailable"
    return payload, None


def agy_open(proc=Path("/proc")):
    """Whether an agy of ours is running: a terminal session or the shared server, which most sessions don't use."""
    for comm in proc.glob("[0-9]*/comm"):
        try:
            if comm.read_text(encoding="utf-8").strip() == "agy" and comm.stat().st_uid == os.getuid():
                return True
        except (OSError, ValueError):
            continue
    return False


def fetch_agy_usage(runner=subprocess.run):
    agy_bin = find_bin("agy")
    if not agy_bin:
        return None, "unavailable"
    try:
        proc = runner([agy_bin, "usage", "--json"], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None, "unavailable"
    if proc.returncode != 0:
        return None, "unavailable"
    try:
        payload = json.loads(proc.stdout)
        groups = (((payload.get("command") or {}).get("data") or {}).get("groups"))
        if not isinstance(groups, list):
            return None, "unavailable"
        return payload, None
    except (ValueError, AttributeError):
        return None, "unavailable"


def build_claude_provider(claude_limits, outage_text, now_ts, history=None, pid="claude", name="Claude"):
    """Claude's row, and Codex's, whose limits arrive in the same shape."""
    rows = []
    updated_at = parse_timestamp(claude_limits.get("updated_at")) if isinstance(claude_limits, dict) else None
    rate_limits = claude_limits.get("rate_limits") if isinstance(claude_limits, dict) else None
    if isinstance(rate_limits, dict):
        for key, label, window in (("five_hour", "5-hour", "5h"), ("seven_day", "Weekly", "week")):
            bucket = rate_limits.get(key)
            if not isinstance(bucket, dict):
                continue
            resets_at = parse_timestamp(bucket.get("resets_at"))
            used = bucket.get("used_percentage")
            if resets_at is not None and now_ts >= resets_at:
                row = {"label": label, "val": "reset · next turn", "tone": "dim"}
                row.update(meter(window, None, None, now_ts, "refilled"))
                row["reset"] = "next turn"
                rows.append(row)
                continue
            if not isinstance(used, (int, float)) or isinstance(used, bool):
                continue
            rem = max(0, min(100, round(100.0 - float(used))))
            clock = format_reset(resets_at, now_ts)
            if rem == 0:
                val = f"paused · {clock}" if clock else "paused"
                tone, state = "strong", "paused"
            elif rem <= LOW_THRESHOLD_PCT:
                val = f"{rem}% · {clock}" if clock else f"{rem}%"
                tone, state = "strong", "low"
            else:
                val = f"{rem}% · {clock}" if clock else f"{rem}%"
                tone, state = "normal", "normal"
            row = {"label": label, "val": val, "tone": tone}
            row.update(meter(window, rem, resets_at, now_ts, state))
            readings = (history or {}).get(pid, ())
            row["out"] = format_out(run_out(window, float(used), resets_at, updated_at, now_ts, readings), now_ts)
            rows.append(row)

    age = format_age(now_ts - updated_at) if updated_at else None
    meta = "outage" if outage_text else age
    return {
        "id": pid,
        "name": name,
        "meta": meta,
        "meta_strong": bool(outage_text),
        "outage": outage_text,
        "rows": rows,
        "has_limits": bool(rows),
    }


def _agy_row(label, bucket, now_ts, window=None, pool=None, read_at=None, readings=()):
    frac = bucket.get("remaining_fraction")
    if not isinstance(frac, (int, float)) or isinstance(frac, bool):
        return None
    rem = max(0, min(100, round(float(frac) * 100.0)))
    resets_at = parse_timestamp(bucket.get("reset_time"))
    if resets_at is not None and now_ts >= resets_at:
        # Window refilled since the cached reading: say so rather than show a stale figure.
        row = {"label": label, "val": "reset · next turn", "tone": "dim"}
        row.update(meter(window, None, None, now_ts, "refilled", pool))
        row["reset"] = "next turn"
        return row
    clock = format_reset(resets_at, now_ts)
    if rem == 0:
        val = f"paused · {clock}" if clock else "paused"
        tone, state = "strong", "paused"
    elif rem <= LOW_THRESHOLD_PCT:
        val = f"{rem}% · {clock}" if clock else f"{rem}%"
        tone, state = "strong", "low"
    elif rem == 100 and not clock:
        val = "100% · fresh"
        tone, state = "normal", "normal"
    else:
        val = f"{rem}% · {clock}" if clock else f"{rem}%"
        tone, state = "normal", "normal"
    row = {"label": label, "val": val, "tone": tone}
    row.update(meter(window, rem, resets_at, now_ts, state, pool))
    used = 100.0 - float(frac) * 100.0
    row["out"] = format_out(run_out(window, used, resets_at, read_at, now_ts, readings), now_ts)
    return row


def build_agy_provider(agy_cache, outage_text, now_ts, history=None):
    rows = []
    payload = agy_cache.get("payload") if isinstance(agy_cache, dict) else None
    updated_at = parse_timestamp(agy_cache.get("updated_at")) if isinstance(agy_cache, dict) else None
    local_error = agy_cache.get("local_error") if isinstance(agy_cache, dict) else None

    groups = []
    if isinstance(payload, dict):
        raw_groups = ((payload.get("command") or {}).get("data") or {}).get("groups")
        if isinstance(raw_groups, list):
            groups = raw_groups

    for grp in groups:
        if not isinstance(grp, dict):
            continue
        gname = (grp.get("name") or "").lower()
        buckets = [b for b in (grp.get("buckets") or []) if isinstance(b, dict)]
        is_3p = "claude" in gname or "gpt" in gname
        if is_3p:
            # Hide untouched 100% secondary pool (quiet by default).
            if buckets and all(
                isinstance(b.get("remaining_fraction"), (int, float))
                and float(b["remaining_fraction"]) >= 0.999
                for b in buckets
            ):
                continue
        for b in buckets:
            win = (b.get("window") or "").lower()
            base_label = "5-hour" if win == "5h" else ("Weekly" if win == "weekly" else b.get("name") or win)
            label = f"3p · {base_label}" if is_3p else base_label
            window = "5h" if win == "5h" else ("week" if win == "weekly" else None)
            readings = (history or {}).get("agy-3p" if is_3p else "agy", ())
            row = _agy_row(label, b, now_ts, window, "3p" if is_3p else None, updated_at, readings)
            if row:
                rows.append(row)

    age = format_age(now_ts - updated_at) if updated_at else None
    if outage_text:
        meta, meta_strong = "outage", True
    elif local_error:
        meta, meta_strong = "unavailable", False
    else:
        meta, meta_strong = age, False

    return {
        "id": "agy",
        "name": "Antigravity",
        "meta": meta,
        "meta_strong": meta_strong,
        "outage": outage_text,
        "rows": rows,
        "has_limits": bool(rows),
        "local_error": local_error,
    }


def build_grok_provider(grok_cache, now_ts, history=None):
    """Grok's weekly usage. No status feed and no sessions: detection and usage only (spec 007)."""
    rows = []
    payload = grok_cache.get("payload") if isinstance(grok_cache, dict) else None
    updated_at = parse_timestamp(grok_cache.get("updated_at")) if isinstance(grok_cache, dict) else None
    local_error = grok_cache.get("local_error") if isinstance(grok_cache, dict) else None
    if isinstance(payload, dict):
        used = payload.get("usedPercent")
        resets_at = parse_timestamp(payload.get("resetsAt"))
        if resets_at is not None and now_ts >= resets_at:
            row = {"label": "Weekly", "val": "reset · next turn", "tone": "dim"}
            row.update(meter("week", None, None, now_ts, "refilled"))
            row["reset"] = "next turn"
            rows.append(row)
        elif isinstance(used, (int, float)) and not isinstance(used, bool):
            rem = max(0, min(100, round(100.0 - float(used))))
            clock = format_reset(resets_at, now_ts)
            if rem == 0:
                val = f"paused · {clock}" if clock else "paused"
                tone, state = "strong", "paused"
            elif rem <= LOW_THRESHOLD_PCT:
                val = f"{rem}% · {clock}" if clock else f"{rem}%"
                tone, state = "strong", "low"
            else:
                val = f"{rem}% · {clock}" if clock else f"{rem}%"
                tone, state = "normal", "normal"
            row = {"label": "Weekly", "val": val, "tone": tone}
            row.update(meter("week", rem, resets_at, now_ts, state))
            row["out"] = format_out(
                run_out("week", float(used), resets_at, updated_at, now_ts, (history or {}).get("grok", ())),
                now_ts,
            )
            rows.append(row)

    age = format_age(now_ts - updated_at) if updated_at else None
    return {
        "id": "grok",
        "name": "Grok",
        "meta": "unavailable" if local_error else age,
        "meta_strong": False,
        "outage": None,
        "rows": rows,
        "has_limits": bool(rows),
        "local_error": local_error,
    }


def pid_alive(pid):
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def collect_sessions(sessions_dir, now_ts):
    if not sessions_dir.is_dir():
        return []
    out = []
    for path in list(sessions_dir.glob("*.json")):
        rec = load_json(path, {})
        if not rec:
            try:
                path.unlink()
            except OSError:
                pass
            continue
        pid = rec.get("pid")
        if pid is not None and not pid_alive(pid):
            try:
                path.unlink()
            except OSError:
                pass
            continue
        state = rec.get("state")
        updated_at = parse_timestamp(rec.get("updated_at")) or 0
        if state == "busy" and now_ts - updated_at > BUSY_TTL_SECONDS:
            continue
        if state not in ("busy", "waiting"):
            continue
        out.append({
            "tool": str(rec.get("tool") or ""),
            "proj": str(rec.get("proj") or "session"),
            "state": state,
            "waiting": state == "waiting",
        })
    out.sort(key=lambda s: (0 if s["waiting"] else 1, s["proj"].lower(), s["tool"]))
    return out


def build_state(cache, claude_limits, sessions, detected, now_ts, history=None, codex_limits=None):
    providers = []
    status_cache = cache.get("status") if isinstance(cache.get("status"), dict) else {}

    if detected.get("claude"):
        outage = status_cache.get("claude_outage")
        providers.append(build_claude_provider(claude_limits, outage, now_ts, history))
    if detected.get("agy"):
        outage = status_cache.get("gcp_outage") or status_cache.get("gws_outage")
        agy_cache = cache.get("agy") if isinstance(cache.get("agy"), dict) else {}
        providers.append(build_agy_provider(agy_cache, outage, now_ts, history))

    if detected.get("codex"):
        outage = status_cache.get("openai_outage")
        providers.append(build_claude_provider(codex_limits or {}, outage, now_ts, history, "codex", "Codex"))

    if detected.get("grok"):
        grok_cache = cache.get("grok") if isinstance(cache.get("grok"), dict) else {}
        providers.append(build_grok_provider(grok_cache, now_ts, history))

    offline_flag = bool(status_cache.get("offline"))
    checked_at = parse_timestamp(status_cache.get("checked_at"))
    offline_line = None
    if offline_flag and providers:
        snap = format_clock(checked_at)
        offline_line = f"Offline · snapshot from {snap}" if snap else "Offline"

    has_outage = any(bool(p.get("outage")) for p in providers)
    has_low = any(r.get("tone") == "strong" for p in providers for r in (p.get("rows") or []))
    has_limits = any(p.get("has_limits") for p in providers)

    # Bar precedence strictly: Outage > Low / paused > Steady > Offline.
    # Waiting local sessions keep the top bar steady.
    if has_outage:
        bar_state = "outage"
    elif has_low:
        bar_state = "low"
    elif not providers or (offline_flag and not has_limits):
        bar_state = "offline"
    elif not has_limits and any(p.get("local_error") for p in providers):
        bar_state = "offline"
    else:
        bar_state = "steady"

    empty = None
    if not providers:
        empty = {
            "title": "No AI tools signed in yet.",
            "body": "Claude Code, Antigravity, Codex and Grok appear here once signed in.",
        }

    return {
        "updated_at": now_ts,
        "bar_state": bar_state,
        "offline": offline_line,
        "providers": [
            {
                "id": p["id"],
                "name": p["name"],
                "meta": p["meta"],
                "meta_strong": p["meta_strong"],
                "outage": p["outage"],
                "rows": p["rows"],
            }
            for p in providers
        ],
        "sessions": sessions,
        "empty": empty,
    }


def rebuild_state(cache=None, now_ts=None):
    now_ts = time.time() if now_ts is None else now_ts
    rdir = runtime_dir()
    sdir = state_home()
    rdir.mkdir(parents=True, exist_ok=True)
    lock_path = rdir / ".lock"
    with open(lock_path, "a+") as lock_fh:
        fcntl.flock(lock_fh, fcntl.LOCK_EX)
        if cache is None:
            cache = load_json(sdir / "cache.json", {})
        claude_limits = load_json(sdir / "claude-limits.json", {})
        detected = detect_tools()
        codex_limits = read_codex_limits() if detected["codex"] else {}
        sessions = collect_sessions(rdir / "sessions", now_ts)
        saved = load_json(sdir / "history.json", {})
        history = record_readings(saved, weekly_readings(cache, claude_limits, codex_limits))
        if history != saved:
            atomic_write_json(sdir / "history.json", history)
        state = build_state(cache, claude_limits, sessions, detected, now_ts, history, codex_limits)
        atomic_write_json(rdir / "state.json", state)
    return state


def poll_status_feeds(cache, detected, now_ts, urlopen_fn=urllib.request.urlopen):
    status = cache.setdefault("status", {})
    meta = cache.setdefault("http_meta", {})
    errors = 0
    attempts = 0

    for tool, key, url, parse in (
        ("claude", "claude", CLAUDE_STATUS_URL, parse_claude_status),
        ("codex", "openai", OPENAI_STATUS_URL, parse_openai_status),
    ):
        if not detected.get(tool):
            continue
        attempts += 1
        res, payload, new_meta = fetch_json_conditional(url, meta.get(key) or {}, urlopen_fn=urlopen_fn)
        meta[key] = new_meta
        if res == "ok":
            status[f"{key}_outage"] = parse(payload)
        elif res == "error":
            errors += 1

    if detected.get("agy"):
        for key, url, keywords in (
            ("gcp", GCP_STATUS_URL, ("gemini", "vertex", "antigravity")),
            ("gws", GWS_STATUS_URL, ("gemini",)),
        ):
            attempts += 1
            res, payload, new_meta = fetch_json_conditional(
                url, meta.get(key) or {}, urlopen_fn=urlopen_fn
            )
            meta[key] = new_meta
            if res == "ok":
                status[f"{key}_outage"] = parse_google_incidents(payload, keywords)
            elif res == "error":
                errors += 1

    if attempts and errors == attempts:
        status["offline"] = True
    else:
        status["offline"] = False
        status["checked_at"] = now_ts


def refresh_agy_locked(cache, now_ts, force=False, ttl=0):
    rdir = runtime_dir()
    rdir.mkdir(parents=True, exist_ok=True)
    agy_lock = rdir / ".agy.lock"
    with open(agy_lock, "a+") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        agy_cache = cache.setdefault("agy", {})
        last_ts = parse_timestamp(agy_cache.get("updated_at")) or 0
        if not force and last_ts and (now_ts - last_ts) < ttl:
            return False
        payload, err = fetch_agy_usage()
        if err is None:
            agy_cache["payload"] = payload
            agy_cache["updated_at"] = now_ts
            agy_cache["local_error"] = None
        else:
            agy_cache["local_error"] = err
            agy_cache["last_error_at"] = now_ts
        return True


def refresh_grok_locked(cache, now_ts, force=False, ttl=0):
    rdir = runtime_dir()
    rdir.mkdir(parents=True, exist_ok=True)
    grok_lock = rdir / ".grok.lock"
    with open(grok_lock, "a+") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        grok_cache = cache.setdefault("grok", {})
        last_ts = parse_timestamp(grok_cache.get("updated_at")) or 0
        if not force and last_ts and (now_ts - last_ts) < ttl:
            return False
        payload, err = fetch_grok_usage()
        if err is None:
            grok_cache["payload"] = payload
            grok_cache["updated_at"] = now_ts
            grok_cache["local_error"] = None
        else:
            grok_cache["local_error"] = err
            grok_cache["last_error_at"] = now_ts
        return True


def format_text(state):
    if state.get("empty"):
        return f"{state['empty']['title']}\n{state['empty']['body']}"
    lines = []
    if state.get("offline"):
        lines.append(state["offline"])
    for p in state.get("providers") or []:
        head = p["name"] + (f"  [{p['meta']}]" if p.get("meta") else "")
        lines.append(head)
        if p.get("outage"):
            lines.append(f"  {p['outage']}")
        for r in p.get("rows") or []:
            out = f" · {r['out']}" if r.get("out") else ""
            lines.append(f"  {r['label']:<8} {r['val']}{out}")
    sessions = state.get("sessions") or []
    if sessions:
        lines.append("---")
        for s in sessions:
            lines.append(f"  {s['proj']:<16} {s['tool']} · {s['state']}")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="calm-ai collector")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--poll", action="store_true")
    mode.add_argument("--agy-if-open", action="store_true")
    mode.add_argument("--on-open", action="store_true")
    mode.add_argument("--force-agy", action="store_true")
    mode.add_argument("--rebuild-only", action="store_true")
    parser.add_argument("--print", dest="do_print", action="store_true")
    args = parser.parse_args(argv)

    now_ts = time.time()
    sdir = state_home()
    sdir.mkdir(parents=True, exist_ok=True)
    cache = load_json(sdir / "cache.json", {})
    detected = detect_tools()
    dirty = False

    if args.rebuild_only:
        pass
    elif args.force_agy:
        if detected.get("agy"):
            dirty = refresh_agy_locked(cache, now_ts, force=True)
        poll_status_feeds(cache, detected, now_ts)
        dirty = True
    elif args.agy_if_open:
        if detected.get("agy") and agy_open():
            dirty = refresh_agy_locked(cache, now_ts, force=False, ttl=AGY_STOP_TTL_SECONDS)
    elif args.on_open:
        if detected.get("agy"):
            agy_cache = cache.get("agy") if isinstance(cache.get("agy"), dict) else {}
            never_fetched = not agy_cache.get("payload") and not agy_cache.get("last_error_at")
            if agy_open():
                dirty = refresh_agy_locked(cache, now_ts, force=False, ttl=AGY_OPEN_TTL_SECONDS)
            elif never_fetched:
                dirty = refresh_agy_locked(cache, now_ts, force=True)
        if detected.get("grok") and grok_open():
            dirty = refresh_grok_locked(cache, now_ts, force=False, ttl=GROK_OPEN_TTL_SECONDS) or dirty
    else:
        # Default: --poll (slow systemd timer)
        poll_status_feeds(cache, detected, now_ts)
        dirty = True
        if detected.get("agy") and agy_open():
            refresh_agy_locked(cache, now_ts, force=False, ttl=AGY_OPEN_TTL_SECONDS)
        if detected.get("grok") and grok_open():
            refresh_grok_locked(cache, now_ts, force=False, ttl=GROK_OPEN_TTL_SECONDS)

    if dirty:
        atomic_write_json(sdir / "cache.json", cache)

    state = rebuild_state(cache=cache, now_ts=now_ts)
    if args.do_print:
        print(format_text(state))
    return 0


if __name__ == "__main__":
    sys.exit(main())
