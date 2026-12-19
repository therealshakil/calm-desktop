#!/usr/bin/env python3
"""calm-desktop: wire calm-ai hooks and passive Claude Code statusLine tee.

Idempotent and non-destructive: keeps every existing hook and setting intact.
Safe to run again after edits or upgrades.
"""
import json
import os
import tempfile
from pathlib import Path

HOME = Path.home()
HOOK_CMD = "/usr/bin/python3 -I /home/shakil/Projects/calm-desktop/calm-ai-hook.py"
CLAUDE_EVENTS = ("SessionStart", "UserPromptSubmit", "Notification", "PermissionRequest", "Stop", "SessionEnd")
AGY_EVENTS = (
    "SessionStart",
    "UserPromptSubmit",
    "Notification",
    "PermissionRequest",
    "Stop",
    "StopFailure",
    "Interrupt",
    "SessionEnd",
)

TEE_MARKER = "# calm-ai tee"
TEE_SNIPPET = """
# calm-ai tee: passive rate_limits cache for the calm-ai Cinnamon applet (Spec 004).
try:
    _rl = d.get('rate_limits')
    if isinstance(_rl, dict):
        import time as _calm_time
        _sdir = os.path.join(os.environ.get('XDG_STATE_HOME') or os.path.expanduser('~/.local/state'), 'calm-ai')
        os.makedirs(_sdir, exist_ok=True)
        _tmp = os.path.join(_sdir, '.tmp-claude-limits.json')
        with open(_tmp, 'w', encoding='utf-8') as _fh:
            json.dump({'updated_at': _calm_time.time(), 'rate_limits': _rl}, _fh)
        os.replace(_tmp, os.path.join(_sdir, 'claude-limits.json'))
except Exception:
    pass
"""


def atomic_write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def has_hook_cmd(entries, cmd):
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        for h in entry.get("hooks") or []:
            if isinstance(h, dict) and h.get("command") == cmd:
                return True
    return False


def wire_claude_hooks():
    path = HOME / ".claude" / "settings.json"
    if not path.exists():
        print("skipped ~/.claude/settings.json (not found)")
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"skipped ~/.claude/settings.json ({exc})")
        return
    hooks = data.setdefault("hooks", {})
    changed = False
    for event in CLAUDE_EVENTS:
        entries = hooks.setdefault(event, [])
        if not has_hook_cmd(entries, HOOK_CMD):
            entries.append({
                "matcher": "",
                "hooks": [{"type": "command", "command": HOOK_CMD}],
            })
            changed = True
    if changed:
        atomic_write_text(path, json.dumps(data, indent=2) + "\n")
        print("wired calm-ai hooks in ~/.claude/settings.json")
    else:
        print("already wired in ~/.claude/settings.json")


def wire_claude_statusline():
    path = HOME / ".claude" / "statusline.py"
    if not path.exists():
        print("skipped ~/.claude/statusline.py (not found)")
        return
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"skipped ~/.claude/statusline.py ({exc})")
        return
    if TEE_MARKER in text:
        print("already wired in ~/.claude/statusline.py")
        return
    anchor = "d = json.load(sys.stdin)"
    if anchor not in text:
        print("skipped ~/.claude/statusline.py (anchor line not found)")
        return
    updated = text.replace(anchor, anchor + "\n" + TEE_SNIPPET.lstrip("\n"), 1)
    atomic_write_text(path, updated)
    print("wired calm-ai tee in ~/.claude/statusline.py")


def wire_agy_hooks():
    path = HOME / ".gemini" / "config" / "hooks.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError) as exc:
        print(f"skipped ~/.gemini/config/hooks.json ({exc})")
        return
    block = data.get("calm-ai")
    desired = {
        event: [{"matcher": "", "hooks": [{"type": "command", "command": HOOK_CMD, "timeout": 10}]}]
        for event in AGY_EVENTS
    }
    if block == desired:
        print("already wired in ~/.gemini/config/hooks.json")
        return
    data["calm-ai"] = desired
    try:
        atomic_write_text(path, json.dumps(data, indent=2) + "\n")
        print("wired calm-ai hooks in ~/.gemini/config/hooks.json")
    except OSError as exc:
        print(f"could not write ~/.gemini/config/hooks.json ({exc})")
        print("add manually under key 'calm-ai':")
        print(json.dumps({"calm-ai": desired}, indent=2))


def main():
    wire_claude_hooks()
    wire_claude_statusline()
    wire_agy_hooks()


if __name__ == "__main__":
    main()
