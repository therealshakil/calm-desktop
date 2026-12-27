#!/usr/bin/env python3
"""Re-apply our changes to the gTile Cinnamon extension when they're missing: an even gap around tiles,
"Auto tile 1/3 and 2/3" (Super+G, then 5), "Auto tile three columns" (Super+G, then 6), buttons
that let go of the pointer, and a fix for its memory leak.

Safe to run any time: it does nothing if every gTile.js already has them as written here.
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




def button(cls, name, label, key, col, note, layout):
    """An auto-tile button of our own in gTile's grid, and the key that presses it."""
    marker = "Local patch: " + label[0].lower() + label[1:]
    code = """// %(marker)s. %(note)s
TOOLTIPS['action-%(name)s'] = _("%(label)s");
let %(cls)s = class %(cls)s extends ActionButton {
    constructor(app) {
        super('action-%(name)s', "auto_tile_%(name)s-symbolic");
        this._onButtonPress = () => {
            const monitor = this.app.CurrentMonitor;
            // The Screenshot tool is only passing through, so it never takes a place.
            const stays = (w) => w && w.get_wm_class() !== 'Gnome-screenshot';
            const others = this.app.GetNotFocusedWindowsOfMonitor(monitor).filter(stays);
            const focused = stays(this.app.FocusMetaWindow) ? this.app.FocusMetaWindow : others.shift();
            if (!focused)
                return false;
            const [x, y, width, height] = getUsableScreenArea(monitor);
%(layout)s            this.emit('resize-done');
            return false;
        };
        this.app = app;
        this.classname = 'action-%(name)s';
        this.connect('button-press-event', this._onButtonPress);
    }
};
%(cls)s = __decorate([
    addSignals
], %(cls)s);

""" % locals()
    held = "tile" + cls.removeprefix("AutoTile")
    two = ";// CONCATENATED MODULE: ../base/ui/AutoTileTwoList.ts\n"
    fourth = "    'gTile-k-fourth-grid': '4',\n"
    first = "                case 'gTile-k-first-grid':\n"
    last = "        actionTwo.connect('resize-done', this.OnResize);\n"
    return marker, [
        (two, code + two),
        (fourth, fourth + f"    'gTile-k-{name}': '{key}',\n"),
        (first, f"""                case 'gTile-k-{name}':
                    this.{held}._onButtonPress();
                    return;
""" + first),
        (last, last + f"""        this.{held} = new {cls}(this.app);
        this.veryBottomBar.add(this.{held}.actor, {{ row: 0, col: {col}, x_fill: false, y_fill: false }});
        this.{held}.connect('resize-done', this.OnResize);
"""),
    ]


THIRDS = button("AutoTileThirds", "thirds", "Auto tile 1/3 and 2/3", 5, 4,
                "The window you're in takes 1/3 on the left; the others stack in the 2/3 on the right.", """\
            const rect = (w) => w.get_frame_rect();
            others.sort((a, b) => rect(a).y - rect(b).y || rect(a).x - rect(b).x);
            const third = Math.round(width / 3);
            const down = (row) => y + Math.round(height * row / others.length);
            others.forEach((w, row) => {
                this.app.platform.reset_window(w);
                this.app.platform.move_resize_window(w, x + third, down(row), width - third, down(row + 1) - down(row));
            });
            if (others.length) {
                this.app.platform.reset_window(focused);
                this.app.platform.move_resize_window(focused, x, y, third, height);
            }
""")

COLUMNS = button("AutoTileColumns", "columns", "Auto tile three columns", 6, 5,
                 "Always three columns, every window shown. Past three they stack, from the right.", """\
            const rect = (w) => w.get_frame_rect();
            const middle = (w) => rect(w).x + rect(w).width / 2;
            const windows = [focused, ...others]
                .sort((a, b) => middle(a) - middle(b) || rect(a).y - rect(b).y);
            const at = (third) => x + Math.round(width * third / 3);
            const all = windows.length;
            for (let col = 0; col < 3; col++) {
                const many = Math.max(1, Math.floor((all + col) / 3));
                const down = (row) => y + Math.round(height * row / many);
                windows.splice(0, many).forEach((w, row) => {
                    this.app.platform.reset_window(w);
                    this.app.platform.move_resize_window(w, at(col), down(row), at(col + 1) - at(col), down(row + 1) - down(row));
                });
            }
""")

# gTile acts on the press and hides its grid, so the button never sees the release, keeps hold of the pointer,
# and swallows the next click wherever it lands. Acting on the finished click lets go first.
CLICK_MARKER = "Local patch: act on the finished click"
PRESSES = [
    "        this.actor.connect('button-press-event', this._onButtonPress);\n        if (TOOLTIPS[classname]) {\n",
    "        this.actor.connect('button-press-event', () => this._onButtonPress(false));\n",
]
CLICKS = (CLICK_MARKER, [(press, note + press.replace("button-press-event", "clicked")) for press, note in
                         zip(PRESSES, (f"        // {CLICK_MARKER}, so the button lets go of the pointer.\n", ""))])

# gTile starts afresh on every monitor change but never lets the old copy go, so memory and work pile up.
# The fix is CyberJody's (GPL): https://github.com/linuxmint/cinnamon-spices-extensions/pull/1185
# Its marker is the fix's own code, so once gTile ships it, this one counts as done.
LEAK = ("this.focusAppSignal = ", [
    ("            this.elementsDelegate._destroy();\n            this.topbar._destroy();\n            this.Reset();\n",
     "            this.Reset();\n            this.elementsDelegate._destroy();\n            this.actor.destroy();\n"),
    ("                    app_Main.layoutManager.removeChrome(grid.actor);\n                }\n            }\n",
     "                    app_Main.layoutManager.removeChrome(grid.actor);\n                    grid.destroy();\n"
     "                }\n            }\n            this.grids = [];\n"),
    ("""        this.tracker.connect("notify::focus-app", this.OnFocusedWindowChanged);
        global.screen.connect('monitors-changed', this.ReInitialize);
""", """        // Local patch: let old copies go, from cinnamon-spices-extensions pull request 1185.
        this.focusAppSignal = this.tracker.connect("notify::focus-app", this.OnFocusedWindowChanged);
        this.monitorsChangedSignal = app_Main.layoutManager.connect('monitors-changed', this.ReInitialize);
"""),
    ("        this.config.destroy();\n        this.DestroyGrid();\n        this.ResetFocusedWindow();\n",
     """        this.tracker.disconnect(this.focusAppSignal);
        app_Main.layoutManager.disconnect(this.monitorsChangedSignal);
        this.config.destroy();
        this.DestroyGrid();
        this.ResetFocusedWindow();
        this.area.destroy();
"""),
])
# The other half of it, only in gTile's code for newer Cinnamons.
UNHOOK = "Main.layoutManager.disconnect(monitorChangedSignal);"

# Each: what marks it as done, then where it goes and what goes there. All of one goes in, or none of it.
PATCHES = [(MARKER, [(ANCHOR, ANCHOR + PATCH)]), THIRDS, COLUMNS, CLICKS, LEAK]

ICONS = {
    "thirds": '<rect x="2" y="2" width="6" height="20"/><rect x="10" y="2" width="12" height="9"/><rect x="10" y="13" width="12" height="9"/>',
    "columns": '<rect x="2" y="2" width="5.3" height="20"/><rect x="9.3" y="2" width="5.3" height="20"/>'
               '<rect x="16.7" y="2" width="5.3" height="9"/><rect x="16.7" y="13" width="5.3" height="9"/>',
}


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
    return src.replace("// " + UNHOOK, UNHOOK), missed


def read(path):
    with open(path) as f:
        return f.read()


def patch_file(path):
    src = read(path)
    ours = "Local patch:" in src
    # Ours already: start again from the original, so a change to our patches gets in.
    new, missed = patched(read(path + ".orig") if ours and os.path.exists(path + ".orig") else src)
    if missed:
        notify_once(path, "gTile changed shape after an update, so one of our changes couldn't be added this time. "
                          "Tiling still works.")
    if new == src:
        return False
    if not ours:
        shutil.copyfile(path, path + ".orig")
    with open(path, "w") as f:
        f.write(new)
    return True


def add_icons():
    for name, shapes in ICONS.items():
        path = f"{EXT}/icons/auto_tile_{name}-symbolic.svg"
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">\n{shapes}</svg>\n'
        if os.path.isdir(f"{EXT}/icons") and not (os.path.exists(path) and read(path) == svg):
            with open(path, "w") as f:
                f.write(svg)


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
    add_icons()
    for path in glob.glob(f"{EXT}/*/gTile.js") + glob.glob(f"{EXT}/gTile.js"):
        changed = patch_file(path) or changed
    if changed:
        reload_extension()


if __name__ == "__main__":
    main()
