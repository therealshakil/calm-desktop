"""gTile patches: they go in once, whole, and tile the right windows. Run: python3 -m unittest discover -s tests"""
import importlib.util
import json
import shutil
import subprocess
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("gtile_patch", HERE / "gtile-gap-patch.py")
gp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gp)
NODE = shutil.which("node")
BARE = "".join(anchor + "\n" for _, edits in gp.PATCHES for anchor, _ in edits)

STAGE = """
const TOOLTIPS = {}, _ = (s) => s, addSignals = null, __decorate = (d, c) => c;
class ActionButton { emit(name) { done.push(name); } connect() {} }
const getUsableScreenArea = () => [0, 27, 1920, 1053];
const done = [], placed = {};
const win = (name, x) => ({ name, get_frame_rect: () => ({ x, width: 100 }) });
const [focus, ...rest] = JSON.parse(process.argv[1]).map(([n, x]) => win(n, x));
const app = { FocusMetaWindow: focus, CurrentMonitor: {}, GetNotFocusedWindowsOfMonitor: () => rest,
              platform: { reset_window() {}, move_resize_window: (w, x, y, wd, h) => { placed[w.name] = [x, y, wd, h]; } } };
"""


class Patches(unittest.TestCase):
    def tiled(self, *windows):
        code = STAGE + gp.THIRDS_CLASS + "new AutoTileThirds(app)._onButtonPress(); console.log(JSON.stringify([placed, done]));"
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
        self.assertNotIn("Thirds", new)

    @unittest.skipUnless(NODE, "needs node")
    def test_which_window_goes_where(self):
        self.assertEqual(self.tiled(("a", 0)), {})
        self.assertEqual(self.tiled(("me", 0), ("b", 900)), {"b": [0, 27, 640, 1053], "me": [640, 27, 1280, 1053]})
        three = {"left": [0, 27, 640, 1053], "me": [640, 27, 640, 1053], "right": [1280, 27, 640, 1053]}
        self.assertEqual(self.tiled(("me", 500), ("right", 900), ("left", 0)), three)
        self.assertEqual(self.tiled(("me", 500), ("right", 900), ("left", 0), ("old", 10)), three)


if __name__ == "__main__":
    unittest.main()
