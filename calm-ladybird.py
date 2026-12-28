#!/usr/bin/env python3
"""calm-desktop: calm the Ladybird browser (Flatpak) through its own settings.

Only the values below are set; everything else in Settings.json stays as it is.
Ladybird writes that file too, so nothing is changed while it's open.
Setting names checked against Ladybird 2026.52.0; Ladybird ignores a stale one.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

SETTINGS = Path.home() / ".var/app/org.ladybird.Ladybird/config/Ladybird/Profiles/default/Settings.json"

CALM = {
    "restorePreviousSession": True,  # pick up where you left off
    "appearance": {
        "colorTheme": "copper",  # the built-in theme nearest to paper and clay
        "showAllTabsButton": False,
        "showSidebarButton": False,
        "alwaysShowScrollbars": False,
        "showBookmarksBar": "never",
    },
    "searchEngine": {"suggestions": False},
    "notifications": {"policy": "block"},
    "contentBlockers": {
        "enabled": True,
        "builtInLists": {
            "easyList": True,
            "easyPrivacy": True,
            "easyListCookie": True,
            "fanboyAnnoyances": True,
            "adblockWarningRemoval": True,
        },
    },
    "configVariables": {"ui.toolbar.show_feedback_button": False},
}


def merge(settings, calm):
    for key, value in calm.items():
        if isinstance(value, dict):
            merge(settings.setdefault(key, {}), value)
        else:
            settings[key] = value


def main():
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else SETTINGS
    if not path.exists():
        print("skipped, no Ladybird settings yet (open it once first):", path)
        return
    if path == SETTINGS and subprocess.run(["pgrep", "-x", "ladybird"], stdout=subprocess.DEVNULL).returncode == 0:
        print("skipped, Ladybird is open; close it and run this again")
        return
    settings = json.loads(path.read_text())
    merge(settings, CALM)
    new = path.with_name(path.name + ".calm-new")
    new.write_text(json.dumps(settings, separators=(",", ":"), ensure_ascii=False))
    os.replace(new, path)
    print("calmed", path.name)


main()
