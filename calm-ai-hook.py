#!/usr/bin/env python3
"""calm-ai-hook: ~20 ms session-state writer for Claude Code, Antigravity and Codex hooks.

Codex sends the same field names as Claude Code, so its hook command ends in `codex`.

Absorbs all errors and malformed stdin silently (exits 0, Article IV)
so it never blocks or interrupts a session.
"""
import fcntl
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent
COLLECTOR = REPO / "calm-ai.py"
SAFE_RE = re.compile(r"[^A-Za-z0-9_.-]+")
AGENT_NAMES = ("claude", "agy", "codex", "language_server", "node")


def runtime_dir():
    base = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/calm-ai-{os.getuid()}"
    return Path(base) / "calm-ai"


def resolve_agent_pid():
    pid = os.getppid()
    for _ in range(6):
        if pid <= 1:
            break
        try:
            comm = Path(f"/proc/{pid}/comm").read_text(encoding="utf-8").strip().lower()
            if any(name in comm for name in AGENT_NAMES):
                return pid
            status = Path(f"/proc/{pid}/status").read_text(encoding="utf-8")
            m = re.search(r"^PPid:\s+(\d+)", status, re.M)
            if not m:
                break
            pid = int(m.group(1))
        except OSError:
            break
    return os.getppid()


def parse_event(payload, host="claude"):
    if not isinstance(payload, dict):
        return None
    if "hookEventName" in payload or "conversationId" in payload:
        tool = "agy"
        event = str(payload.get("hookEventName") or "")
        sid = str(payload.get("conversationId") or "default")
        ws = payload.get("workspacePaths") or []
        cwd = str(ws[0]) if (isinstance(ws, list) and ws) else str(payload.get("cwd") or "")
    elif "hook_event_name" in payload or "session_id" in payload:
        tool = host
        event = str(payload.get("hook_event_name") or "")
        sid = str(payload.get("session_id") or "default")
        cwd = str(payload.get("cwd") or "")
    else:
        return None

    if not event:
        return None
    proj = os.path.basename(cwd.rstrip("/")) if cwd else tool
    return tool, event, sid, proj or tool


def map_state(event, payload):
    if event == "SessionEnd":
        return "remove"
    if event in ("UserPromptSubmit", "PreInvocation", "PreToolUse", "PostToolUse"):
        return "busy"
    if event == "PermissionRequest":
        return "waiting"
    if event == "Notification":
        ntype = str(payload.get("notification_type") or "").lower()
        return "idle" if ntype == "agent_completed" else "waiting"
    if event in ("Stop", "StopFailure", "Interrupt", "SessionStart"):
        return "idle"
    return None


def rebuild_local_state():
    spec = importlib.util.spec_from_file_location("calm_ai_mod", str(COLLECTOR))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.rebuild_state()


def main():
    try:
        raw = sys.stdin.read()
        if not raw.strip():
            return 0
        payload = json.loads(raw)
        parsed = parse_event(payload, "codex" if sys.argv[1:] == ["codex"] else "claude")
        if not parsed:
            return 0
        tool, event, sid, proj = parsed
        if tool == "agy":
            print("{}", flush=True)  # agy expects a JSON answer; an empty one changes nothing
        state = map_state(event, payload)
        if state is None:
            return 0

        rdir = runtime_dir()
        sdir = rdir / "sessions"
        sdir.mkdir(parents=True, exist_ok=True)
        safe_sid = SAFE_RE.sub("_", sid)[:64] or "default"
        sess_path = sdir / f"{tool}-{safe_sid}.json"

        with open(rdir / ".lock", "a+") as lock_fh:
            fcntl.flock(lock_fh, fcntl.LOCK_EX)
            if state == "remove" or state == "idle":
                try:
                    sess_path.unlink()
                except OSError:
                    pass
            else:
                record = {
                    "tool": tool,
                    "session_id": sid,
                    "proj": proj,
                    "state": state,
                    "pid": resolve_agent_pid(),
                    "updated_at": time.time(),
                }
                fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=str(sdir))
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as fh:
                        json.dump(record, fh)
                    os.replace(tmp_name, sess_path)
                except Exception:
                    try:
                        os.unlink(tmp_name)
                    except OSError:
                        pass

        rebuild_local_state()

        # Refresh agy usage strictly on agy Stop hook, detached.
        if tool == "agy" and event == "Stop":
            subprocess.Popen(
                ["/usr/bin/python3", "-I", str(COLLECTOR), "--agy-if-open"],
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
    except Exception:
        # Never block or interrupt Claude Code, agy or Codex (Article IV).
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
