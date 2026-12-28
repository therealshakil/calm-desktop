#!/usr/bin/env python3
"""calm-desktop: calm's desk light on the menu button, in place of Mint's ring.

Safe to run again. To go back: right-click the menu button, Configure, Panel, and pick another icon,
or run this with --mint.
"""
import json
import sys
from pathlib import Path

from gi.repository import Gio, GLib

UUID = "menu@cinnamon.org"
ICON = Path(__file__).resolve().parent / "icons/calm-symbolic.svg"
WANT = {"menu-custom": True, "menu-icon": str(ICON), "menu-icon-size": 20}
if "--mint" in sys.argv:
    WANT.update({"menu-icon": "linuxmint-logo-ring-symbolic", "menu-icon-size": 32})

for path in sorted((Path.home() / ".config/cinnamon/spices" / UUID).glob("*.json")):
    d = json.loads(path.read_text())
    if all(d[k]["value"] == v for k, v in WANT.items()):
        print("the menu button is already set")
        continue
    for k, v in WANT.items():
        d[k]["value"] = v
    path.write_text(json.dumps(d, indent=4))
    try:  # tell the running desktop, so it changes now rather than at the next login
        Gio.bus_get_sync(Gio.BusType.SESSION).call_sync(
            "org.Cinnamon", "/org/Cinnamon", "org.Cinnamon", "updateSetting",
            GLib.Variant("(ssss)", (UUID, path.stem, "menu-icon", json.dumps(WANT["menu-icon"]))),
            None, Gio.DBusCallFlags.NONE, 3000, None)
        print("the menu button is set")
    except GLib.Error:
        print("the menu button is set; you'll see it at the next login")
