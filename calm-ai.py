#!/usr/bin/env python3
"""calm-ai: collector for Claude Code and Antigravity limits, outages, and local sessions.

Python 3 stdlib only. Supports only `claude` and `agy` (Spec 004).
Writes atomic state to $XDG_RUNTIME_DIR/calm-ai/state.json for the Cinnamon applet.

    python3 -I calm-ai.py --poll           # public status feeds + agy usage if server active
    python3 -I calm-ai.py --agy-if-server  # refresh agy usage only if shared server is active
    python3 -I calm-ai.py --on-open        # rebuild state; refresh agy if server active or unseeded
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
GCP_STATUS_URL = "https://status.cloud.google.com/incidents.json"
GWS_STATUS_URL = "https://www.google.com/appsstatus/dashboard/incidents.json"

HTTP_TIMEOUT = 8
STALE_AGE_SECONDS = 1800
BUSY_TTL_SECONDS = 1800
AGY_OPEN_TTL_SECONDS = 120
AGY_STOP_TTL_SECONDS = 60
LOW_THRESHOLD_PCT = 15
WINDOW_SECONDS = {"5h": 5 * 3600, "week": 7 * 86400}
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
    """Numeric fields the popover pies draw from: remaining %, time left in the window, reset clock."""
    length = WINDOW_SECONDS.get(window)
    time_left = None
    if length and resets_at is not None:
        time_left = round(max(0.0, min(1.0, (resets_at - now_ts) / length)), 3)
    return {
        "window": window,
        "pool": pool,
        "rem": rem,
        "reset": format_reset(resets_at, now_ts),
        "time_left": time_left,
        "state": state,
    }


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


def parse_claude_status(payload):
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
        name = (inc.get("name") or "").strip()
        if any(k in " ".join(comps + [name]).lower() for k in ("claude code", "claude.ai", "claude api", "api")):
            return name or "Service disruption on Claude."
    indicator = ((payload.get("status") or {}).get("indicator") or "none").lower()
    if indicator not in ("none", ""):
        desc = ((payload.get("status") or {}).get("description") or "").strip()
        return desc or "Elevated errors on Claude."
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


def agy_server_active(runner=subprocess.run):
    agy_bin = find_bin("agy")
    if not agy_bin:
        return False
    try:
        proc = runner([agy_bin, "server", "status"], capture_output=True, text=True, timeout=6)
    except (OSError, subprocess.TimeoutExpired):
        return False
    out = (proc.stdout or "").lower()
    return proc.returncode == 0 and "active" in out and "inactive" not in out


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


def build_claude_provider(claude_limits, outage_text, now_ts):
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
            rows.append(row)

    age = format_age(now_ts - updated_at) if updated_at else None
    meta = "outage" if outage_text else age
    return {
        "id": "claude",
        "name": "Claude",
        "meta": meta,
        "meta_strong": bool(outage_text),
        "outage": outage_text,
        "rows": rows,
        "has_limits": bool(rows),
    }


def _agy_row(label, bucket, now_ts, window=None, pool=None):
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
    return row


def build_agy_provider(agy_cache, outage_text, now_ts):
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
            row = _agy_row(label, b, now_ts, window, "3p" if is_3p else None)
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


def build_state(cache, claude_limits, sessions, detected, now_ts):
    providers = []
    status_cache = cache.get("status") if isinstance(cache.get("status"), dict) else {}

    if detected.get("claude"):
        outage = status_cache.get("claude_outage")
        providers.append(build_claude_provider(claude_limits, outage, now_ts))
    if detected.get("agy"):
        outage = status_cache.get("gcp_outage") or status_cache.get("gws_outage")
        agy_cache = cache.get("agy") if isinstance(cache.get("agy"), dict) else {}
        providers.append(build_agy_provider(agy_cache, outage, now_ts))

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
            "body": "Claude Code and Antigravity appear here once signed in.",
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
        sessions = collect_sessions(rdir / "sessions", now_ts)
        state = build_state(cache, claude_limits, sessions, detect_tools(), now_ts)
        atomic_write_json(rdir / "state.json", state)
    return state


def poll_status_feeds(cache, detected, now_ts, urlopen_fn=urllib.request.urlopen):
    status = cache.setdefault("status", {})
    meta = cache.setdefault("http_meta", {})
    errors = 0
    attempts = 0

    if detected.get("claude"):
        attempts += 1
        res, payload, new_meta = fetch_json_conditional(
            CLAUDE_STATUS_URL, meta.get("claude") or {}, urlopen_fn=urlopen_fn
        )
        meta["claude"] = new_meta
        if res == "ok":
            status["claude_outage"] = parse_claude_status(payload)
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
            lines.append(f"  {r['label']:<8} {r['val']}")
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
    mode.add_argument("--agy-if-server", action="store_true")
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
    elif args.agy_if_server:
        if detected.get("agy") and agy_server_active():
            dirty = refresh_agy_locked(cache, now_ts, force=False, ttl=AGY_STOP_TTL_SECONDS)
    elif args.on_open:
        if detected.get("agy"):
            agy_cache = cache.get("agy") if isinstance(cache.get("agy"), dict) else {}
            never_fetched = not agy_cache.get("payload") and not agy_cache.get("last_error_at")
            if agy_server_active():
                dirty = refresh_agy_locked(cache, now_ts, force=False, ttl=AGY_OPEN_TTL_SECONDS)
            elif never_fetched:
                dirty = refresh_agy_locked(cache, now_ts, force=True)
    else:
        # Default: --poll (slow systemd timer)
        poll_status_feeds(cache, detected, now_ts)
        dirty = True
        if detected.get("agy") and agy_server_active():
            refresh_agy_locked(cache, now_ts, force=False, ttl=AGY_OPEN_TTL_SECONDS)

    if dirty:
        atomic_write_json(sdir / "cache.json", cache)

    state = rebuild_state(cache=cache, now_ts=now_ts)
    if args.do_print:
        print(format_text(state))
    return 0


if __name__ == "__main__":
    sys.exit(main())
