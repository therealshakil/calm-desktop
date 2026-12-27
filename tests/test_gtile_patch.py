"""gTile patches: they go in once, whole, and tile the right windows. Run: python3 -m unittest discover -s tests"""
import importlib.util
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("gtile_patch", HERE / "gtile-gap-patch.py")
gp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gp)
NODE = shutil.which("node")
# each anchor once: the two buttons go in at the same places
BARE = "\n".join(dict.fromkeys(anchor for _, edits in gp.PATCHES for anchor, _ in edits))

STAGE = """
const TOOLTIPS = {}, _ = (s) => s, addSignals = null, __decorate = (d, c) => c;
class ActionButton { emit(name) { done.push(name); } connect() {} }
const getUsableScreenArea = () => [0, 27, 1920, 1053];
const done = [], placed = {};
const win = (name, x, y = 0) => ({ name, get_wm_class: () => name, get_frame_rect: () => ({ x, y, width: 100 }) });
const [focus, ...rest] = JSON.parse(process.argv[1]).map((w) => win(...w));
const app = { FocusMetaWindow: focus, CurrentMonitor: {}, GetNotFocusedWindowsOfMonitor: () => rest,
              platform: { reset_window() {}, move_resize_window: (w, x, y, wd, h) => { placed[w.name] = [x, y, wd, h]; } } };
"""


class Patches(unittest.TestCase):
    def tiled(self, *windows, cls="AutoTileThirds"):
        new, _ = gp.patched(BARE)
        code = STAGE + new[new.index("// Local patch: auto tile 1/3"):new.index(";// CONCATENATED")]
        code += "new " + cls + "(app)._onButtonPress(); console.log(JSON.stringify([placed, done]));"
        out = subprocess.run([NODE, "-e", code, json.dumps(windows)], capture_output=True, text=True, timeout=20)
        self.assertEqual(out.returncode, 0, out.stderr)
        placed, done = json.loads(out.stdout)
        self.assertEqual(done, ["resize-done"])
        return placed

    def test_they_go_in_once(self):
        new, missed = gp.patched(BARE)
        self.assertFalse(missed)
        for marker, _ in gp.PATCHES:
            self.assertEqual(new.count(marker), 1)
        self.assertEqual(gp.patched(new), (new, False))

    def test_a_changed_gtile_gets_what_fits_and_nothing_by_halves(self):
        new, missed = gp.patched(BARE.replace("'gTile-k-fourth-grid': '4'", "'moved': '4'"))
        self.assertTrue(missed)
        self.assertIn(gp.MARKER, new)
        self.assertNotIn("AutoTileThirds", new)
        self.assertNotIn("AutoTileColumns", new)

    def test_buttons_that_close_the_grid_wait_for_the_whole_click(self):
        new, _ = gp.patched(BARE)
        self.assertNotIn("actor.connect('button-press-event'", new)
        self.assertEqual(new.count("this.actor.connect('clicked'"), 2)

    def test_old_copies_are_let_go(self):
        new, _ = gp.patched(BARE + "// " + gp.UNHOOK)
        self.assertIn("this.tracker.disconnect(this.focusAppSignal)", new)
        self.assertNotIn("this.topbar._destroy()", new)
        self.assertNotIn("// " + gp.UNHOOK, new)

    def test_a_gtile_that_ships_the_leak_fix_is_left_alone(self):
        shipped = BARE
        for anchor, new in gp.LEAK[1]:
            shipped = shipped.replace(anchor, new.replace("Local patch", "Theirs"))
        self.assertEqual(gp.patched(shipped)[1], False)

    def test_a_gtile_with_only_the_older_patches_gets_the_new_one(self):
        every, gp.PATCHES = gp.PATCHES, gp.PATCHES[:2]
        try:
            older, _ = gp.patched(BARE)
        finally:
            gp.PATCHES = every
        new, missed = gp.patched(older)
        self.assertFalse(missed)
        self.assertEqual(new.count("let AutoTileThirds"), 1)
        self.assertEqual(new.count("let AutoTileColumns"), 1)

    @unittest.skipUnless(NODE, "needs node")
    def test_which_window_goes_where(self):
        self.assertEqual(self.tiled(("a", 0)), {})
        self.assertEqual(self.tiled(("me", 0), ("b", 900)), {"me": [0, 27, 640, 1053], "b": [640, 27, 1280, 1053]})
        three = self.tiled(("me", 0, 27), ("low", 1280, 500), ("high", 640, 27))
        self.assertEqual(three, {"me": [0, 27, 640, 1053], "high": [640, 27, 1280, 527], "low": [640, 554, 1280, 526]})
        again = self.tiled(*((n, *three[n][:2]) for n in ("me", "low", "high")))
        self.assertEqual(again, three)

    @unittest.skipUnless(NODE, "needs node")
    def test_the_screenshot_tool_never_takes_a_place(self):
        two = {"me": [0, 27, 640, 1053], "b": [640, 27, 1280, 1053]}
        self.assertEqual(self.tiled(("me", 0), ("Gnome-screenshot", 900), ("b", 500)), two)
        self.assertEqual(self.tiled(("Gnome-screenshot", 900), ("me", 0), ("b", 500)), two)
        self.assertNotIn("Gnome-screenshot", self.tiled(("me", 0), ("Gnome-screenshot", 900), cls="AutoTileColumns"))

    def test_a_change_of_ours_replaces_the_older_one(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "gTile.js"
            path.write_text("// Local patch: an older one")
            Path(str(path) + ".orig").write_text(BARE)
            self.assertTrue(gp.patch_file(str(path)))
            self.assertEqual(path.read_text(), gp.patched(BARE)[0])
            self.assertEqual(Path(str(path) + ".orig").read_text(), BARE)
            self.assertFalse(gp.patch_file(str(path)))

    @unittest.skipUnless(NODE, "needs node")
    def test_three_columns_give_everyone_a_place(self):
        def columns(*windows):
            return self.tiled(*windows, cls="AutoTileColumns")
        self.assertEqual(columns(("me", 900)), {"me": [0, 27, 640, 1053]})
        self.assertEqual(columns(("me", 900), ("b", 0)), {"b": [0, 27, 640, 1053], "me": [640, 27, 640, 1053]})
        for many, shape in ((3, [1, 1, 1]), (4, [1, 1, 2]), (5, [1, 2, 2]), (6, [2, 2, 2]), (7, [2, 2, 3])):
            placed = columns(*((str(n), n * 10) for n in range(many)))
            self.assertEqual([sum(p[0] == x for p in placed.values()) for x in (0, 640, 1280)], shape)
            self.assertEqual(sum(p[2] * p[3] for p in placed.values()), 1920 * 1053)
            again = columns(*((n, p[0], p[1]) for n, p in reversed(list(placed.items()))))
            self.assertEqual(again, placed)


if __name__ == "__main__":
    unittest.main()
