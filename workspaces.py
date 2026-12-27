#!/usr/bin/env python3
"""calm-desktop: workspaces you can glance at.

Three to start with: One, Two, Three. More whenever they're wanted, as on a Mac: the + in Expo
(three fingers up), or right-click the switcher. calm-mode.py keeps the names in step.
Super+number goes to a workspace; Super+Shift+number sends the window there.
Cinnamon's own switcher sits beside the menu and takes the place of the popup.
Safe to run again: it leaves the number of workspaces alone once the switcher is on the bar.

    python3 -I workspaces.py
"""
from gi.repository import Gio

SWITCHER = "workspace-switcher@cinnamon.org"
NAMES = ["One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine"]

cinnamon = Gio.Settings.new("org.cinnamon")
wm = Gio.Settings.new("org.cinnamon.desktop.wm.preferences")
keys = Gio.Settings.new("org.cinnamon.desktop.keybindings.wm")

for n in range(1, 10):
    keys.set_strv("switch-to-workspace-%d" % n, ["<Super>%d" % n])
    keys.set_strv("move-to-workspace-%d" % n, ["<Super><Shift>%d" % n])

cinnamon.set_boolean("workspace-osd-visible", False)  # the switcher shows the same thing, without the interruption

# The dock shows what's on the workspace in front of you.
if Gio.SettingsSchemaSource.get_default().lookup("net.launchpad.plank.dock.settings", True):
    dock = Gio.Settings.new_with_path("net.launchpad.plank.dock.settings", "/net/launchpad/plank/docks/dock1/")
    dock.set_boolean("current-workspace-only", True)

applets = cinnamon.get_strv("enabled-applets")
if not any(":%s:" % SWITCHER in a for a in applets):
    wm.set_int("num-workspaces", 3)
    wm.set_strv("workspace-names", NAMES)
    order = 1 + max([int(a.split(":")[2]) for a in applets if a.startswith("panel1:left:")], default=-1)
    next_id = 1 + max(int(a.rsplit(":", 1)[1]) for a in applets)
    cinnamon.set_strv("enabled-applets", applets + ["panel1:left:%d:%s:%d" % (order, SWITCHER, next_id)])
Gio.Settings.sync()
print("workspaces set")
