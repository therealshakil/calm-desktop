#!/usr/bin/env python3
"""calm-desktop: our live stats in the place Mint's battery applet sits, or Mint's back with --mint.

Same spot on the bar either way. Safe to run again.
"""
import sys
from pathlib import Path

from gi.repository import Gio

OURS, MINTS = "calm-stats@calm-desktop", "power@cinnamon.org"


def swap(applets, old, new):
    """The same bar with `old` replaced by `new`, or None when there's nothing to do."""
    if any(f":{new}:" in a for a in applets):
        return None
    next_id = 1 + max((int(a.rsplit(":", 1)[1]) for a in applets), default=0)
    changed = []
    for a in applets:  # panel:zone:order:uuid:id
        panel, zone, order, uuid, iid = a.split(":")
        changed.append(":".join((panel, zone, order, new, str(next_id))) if uuid == old else a)
    if changed == applets:  # neither is there: the far end of the right side
        order = 1 + max((int(a.split(":")[2]) for a in applets if a.startswith("panel1:right:")), default=-1)
        changed = applets + [f"panel1:right:{order}:{new}:{next_id}"]
    return changed


if __name__ == "__main__":
    old, new = (OURS, MINTS) if "--mint" in sys.argv else (MINTS, OURS)
    if new == OURS:
        dest = Path.home() / ".local/share/cinnamon/applets" / OURS
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.is_symlink():
            dest.symlink_to(Path(__file__).resolve().parent / "applet" / OURS)
    cinnamon = Gio.Settings.new("org.cinnamon")
    changed = swap(cinnamon.get_strv("enabled-applets"), old, new)
    if changed is None:
        print("already on the bar")
    else:
        cinnamon.set_strv("enabled-applets", changed)
        Gio.Settings.sync()
        print("Mint's battery applet is back" if new == MINTS else "the live stats are on the bar")
