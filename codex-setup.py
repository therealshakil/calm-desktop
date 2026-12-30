#!/usr/bin/env python3
"""calm-desktop: bring Codex into the setup Claude Code and Antigravity already share.

Wires its hooks (calm-ai, privacy guard, arch-guard), links the skills, and adds a few settings.
Safe to run again: what's already there stays, and a setting that's already set is never replaced.
Codex skips a new or changed hook until it's trusted: open codex, type /hooks.
"""
import importlib.util
import json
import tomllib
from pathlib import Path

HOME = Path.home()

_spec = importlib.util.spec_from_file_location("calm_ai_setup", Path(__file__).resolve().parent / "calm-ai-setup.py")
shared = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(shared)

STATUS_CMD = shared.HOOK_CMD + " codex"
PRIVACY_CMD = "/usr/bin/python3 -I /home/shakil/.local/share/calm/live/scripts/privacy-guard.py"
ARCH_CMD = "/usr/bin/python3 -I /home/shakil/Projects/arch-guard/guard.py"

# (event, matcher or None, command, seconds)
HOOKS = [(event, None, STATUS_CMD, 10) for event in
         ("SessionStart", "UserPromptSubmit", "PermissionRequest", "Stop", "Interrupt", "SessionEnd")]
HOOKS += [("PreToolUse", "^Bash$", PRIVACY_CMD, 60), ("PreToolUse", "^(Bash|apply_patch)$", ARCH_CMD, 10)]

SKIP_SKILLS = {".git", ".trash", "calibre-local", "synced"}

# (table or None, key, value as TOML)
SETTINGS = [
    (None, "project_doc_fallback_filenames", '["CLAUDE.md"]'),
    ("tui", "animations", "false"),
    ("tui", "status_line", '["current-dir", "git-branch", "model-with-reasoning", "context-used"]'),
]


def wire_hooks():
    path = HOME / ".codex" / "hooks.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        hooks = data.setdefault("hooks", {})
        added = 0
        for event, matcher, command, seconds in HOOKS:
            entries = hooks.setdefault(event, [])
            if shared.has_hook_cmd(entries, command):
                continue
            entry = {"hooks": [{"type": "command", "command": command, "timeout": seconds}]}
            entries.append({"matcher": matcher, **entry} if matcher else entry)
            added += 1
    except (OSError, ValueError, AttributeError) as exc:
        print(f"skipped ~/.codex/hooks.json ({exc})")
        return
    if added:
        shared.atomic_write_text(path, json.dumps(data, indent=2) + "\n")
        print(f"wired {added} hooks in ~/.codex/hooks.json; trust them in codex with /hooks")
    else:
        print("already wired in ~/.codex/hooks.json")


def link_skills():
    source, target = HOME / ".claude" / "skills", HOME / ".agents" / "skills"
    if not source.is_dir():
        print("skipped skills (~/.claude/skills not found)")
        return
    target.mkdir(parents=True, exist_ok=True)
    for link in target.iterdir():
        if link.is_symlink() and link.readlink().parent == source and not link.exists():
            link.unlink()  # one of ours, whose skill has gone
    added = 0
    for skill in sorted(source.iterdir()):
        link = target / skill.name
        if skill.name in SKIP_SKILLS or not (skill / "SKILL.md").is_file() or link.exists() or link.is_symlink():
            continue
        link.symlink_to(skill)
        added += 1
    print(f"linked {added} skills in ~/.agents/skills" if added else "already linked in ~/.agents/skills")


def add_settings(text):
    """Return the config text with any missing setting added; everything else stays as it was."""
    before = tomllib.loads(text)
    expected = tomllib.loads(text)
    for table, key, value in SETTINGS:
        if key in (before.get(table, {}) if table else before):
            continue
        line = f"{key} = {value}\n"
        if table is None:
            text = line + text
        elif f"[{table}]\n" in text:
            text = text.replace(f"[{table}]\n", f"[{table}]\n{line}", 1)
        else:
            text = text.rstrip("\n") + f"\n\n[{table}]\n{line}"
        (expected.setdefault(table, {}) if table else expected)[key] = tomllib.loads(line)[key]
    if tomllib.loads(text) != expected:
        raise ValueError("the edit would have changed something else")
    return text


def write_settings():
    path = HOME / ".codex" / "config.toml"
    try:
        old = path.read_text(encoding="utf-8") if path.exists() else ""
        new = add_settings(old)
    except (OSError, ValueError, AttributeError, TypeError) as exc:
        print(f"skipped ~/.codex/config.toml ({exc})")
        return
    if new == old:
        print("already set in ~/.codex/config.toml")
    else:
        shared.atomic_write_text(path, new)
        print("added settings to ~/.codex/config.toml")


def main():
    if not (HOME / ".codex").is_dir():
        print("skipped Codex (~/.codex not found)")
        return
    wire_hooks()
    link_skills()
    write_settings()


if __name__ == "__main__":
    main()
