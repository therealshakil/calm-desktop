#!/usr/bin/env python3
"""Re-apply our two changes to the gTile Cinnamon extension when they're missing:
an even gap around tiles, and "Auto tile thirds" (Super+G, then 5 or its button).

Safe to run any time: it does nothing if every gTile.js is already patched.
Run by systemd/gtile-gap-patch.path (on any change to gTile) and .service (at login).
"""
import glob
import os
import shutil
import subprocess
import time

EXT = "/home/shakil/.local/share/cinnamon/extensions/gTile@shuairan"
UUID = "gTile@shuairan"
GAP = 8
MARKER = "Local patch: even gap"

ANCHOR = """const move_resize_window = (metaWindow, x, y, width, height) => {
    if (!metaWindow)
        return;
"""

PATCH = f"""    // {MARKER} (px) around and between tiles. Original in gTile.js.orig.
    const GAP = {GAP};
    const wa = metaWindow.get_work_area_current_monitor();
    const near = (a, b) => Math.abs(a - b) < 2;
    const left = near(x, wa.x) ? GAP : GAP / 2;
    const top = near(y, wa.y) ? GAP : GAP / 2;
    const right = near(x + width, wa.x + wa.width) ? GAP : GAP / 2;
    const bottom = near(y + height, wa.y + wa.height) ? GAP : GAP / 2;
    x = x + left;
    y = y + top;
    width = width - left - right;
    height = height - top - bottom;
"""


THIRDS_MARKER = "Local patch: auto tile thirds"

THIRDS_CLASS = f"""// {THIRDS_MARKER}. Two windows: 1/3 and 2/3, the one you're in on the right. Three or more: thirds.
TOOLTIPS['action-thirds'] = _("Auto tile thirds");
let AutoTileThirds = class AutoTileThirds extends ActionButton {{
    constructor(app) {{
        super('action-thirds', "auto_tile_thirds-symbolic");
        this._onButtonPress = () => {{
            const focused = this.app.FocusMetaWindow;
            if (!focused)
                return false;
            const monitor = this.app.CurrentMonitor;
            const [x, y, width, height] = getUsableScreenArea(monitor);
            // most recently used first, so the ones past three stay behind
            const others = this.app.GetNotFocusedWindowsOfMonitor(monitor).slice(0, 2);
            const middle = (w) => w.get_frame_rect().x + w.get_frame_rect().width / 2;
            let windows = [], edges = [];
            if (others.length === 1) {{
                windows = [others[0], focused];
                edges = [0, 1, 3];
            }}
            else if (others.length === 2) {{
                windows = [focused, ...others].sort((a, b) => middle(a) - middle(b));
                edges = [0, 1, 2, 3];
            }}
            const at = (third) => x + Math.round(width * third / 3);
            windows.forEach((w, i) => {{
                this.app.platform.reset_window(w);
                this.app.platform.move_resize_window(w, at(edges[i]), y, at(edges[i + 1]) - at(edges[i]), height);
            }});
            this.emit('resize-done');
            return false;
        }};
        this.app = app;
        this.classname = 'action-thirds';
        this.connect('button-press-event', this._onButtonPress);
    }}
}};
AutoTileThirds = __decorate([
    addSignals
], AutoTileThirds);

"""

# Each: what marks it as done, then where it goes and what goes there. All of one goes in, or none of it.
PATCHES = [
    (MARKER, [(ANCHOR, ANCHOR + PATCH)]),
    (THIRDS_MARKER, [(a, a + b if after else b + a) for a, b, after in (
        (";// CONCATENATED MODULE: ../base/ui/AutoTileTwoList.ts\n", THIRDS_CLASS, False),
        ("    'gTile-k-fourth-grid': '4',\n", "    'gTile-k-thirds': '5',\n", True),
        ("                case 'gTile-k-first-grid':\n",
         "                case 'gTile-k-thirds':\n                    this.tileThirds._onButtonPress();\n                    return;\n", False),
        ("        actionTwo.connect('resize-done', this.OnResize);\n",
         """        this.tileThirds = new AutoTileThirds(this.app);
        this.veryBottomBar.add(this.tileThirds.actor, { row: 0, col: 4, x_fill: false, y_fill: false });
        this.tileThirds.connect('resize-done', this.OnResize);
""", True),
    )]),
]

ICON = f"{EXT}/icons/auto_tile_thirds-symbolic.svg"
ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">
<rect x="2" y="2" width="6" height="20"/><rect x="10" y="2" width="12" height="20"/></svg>
"""


def notify(msg):
    subprocess.run(["notify-send", "-i", "preferences-desktop", "gTile", msg], check=False)


def notify_once(path, msg):
    # Say it once per gTile version, never again at each login.
    seen = os.path.expanduser("~/.cache/gtile-gap-patch-notified")
    stamp = f"{path} {os.path.getmtime(path)}"
    if os.path.exists(seen) and open(seen).read() == stamp:
        return
    notify(msg)
    with open(seen, "w") as f:
        f.write(stamp)


def patched(src):
    """gTile's code with whatever was missing put in, and whether anything couldn't be."""
    missed = False
    for marker, edits in PATCHES:
        if marker in src:
            continue
        if any(src.count(anchor) != 1 for anchor, _ in edits):
            missed = True
            continue
        for anchor, new in edits:
            src = src.replace(anchor, new)
    return src, missed


def patch_file(path):
    src = open(path).read()
    new, missed = patched(src)
    if missed:
        notify_once(path, "gTile changed shape after an update, so the gap or auto-tiled thirds couldn't be added this time. "
                          "Tiling still works.")
    if new == src:
        return False
    if not any(marker in src for marker, _ in PATCHES):
        shutil.copyfile(path, path + ".orig")
    with open(path, "w") as f:
        f.write(new)
    return True


def add_icon():
    if os.path.isdir(os.path.dirname(ICON)) and not os.path.exists(ICON):
        with open(ICON, "w") as f:
            f.write(ICON_SVG)


def reload_extension():
    out = subprocess.run(["gsettings", "get", "org.cinnamon", "enabled-extensions"],
                         capture_output=True, text=True).stdout.strip()
    if UUID not in out:
        return
    without = out.replace(f"'{UUID}', ", "").replace(f", '{UUID}'", "").replace(f"'{UUID}'", "")
    subprocess.run(["gsettings", "set", "org.cinnamon", "enabled-extensions", without], check=False)
    time.sleep(1)
    subprocess.run(["gsettings", "set", "org.cinnamon", "enabled-extensions", out], check=False)


def main():
    time.sleep(3)  # let an in-progress update finish writing files
    changed = False
    add_icon()
    for path in glob.glob(f"{EXT}/*/gTile.js") + glob.glob(f"{EXT}/gTile.js"):
        changed = patch_file(path) or changed
    if changed:
        reload_extension()


if __name__ == "__main__":
    main()
