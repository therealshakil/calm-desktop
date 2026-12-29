#!/usr/bin/env python3
"""Unit tests for the live stats (spec 006): calm-stats.py, calm-stats-bar.py and the applet's readings.js."""
import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def load_mod(name, filename):
    spec = importlib.util.spec_from_file_location(name, str(REPO / filename))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


stats = load_mod("calm_stats", "calm-stats.py")
bar = load_mod("calm_stats_bar", "calm-stats-bar.py")


def js(expression):
    """Run one expression against readings.js in cjs, the engine Cinnamon uses."""
    source = (REPO / "applet/calm-stats@calm-desktop/readings.js").read_text()
    out = subprocess.run(["cjs", "-c", f"{source}\nprint(JSON.stringify({expression}));"],
                         capture_output=True, text=True, timeout=20)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


class HelperTests(unittest.TestCase):
    def test_names_people_would_use(self):
        for exe, comm, want in [
            ("firefox-bin", "Isolated Web Co", "Firefox"),
            ("2.1.358", "claude", "Claude"),
            ("node", "MainThread", "Node"),
            ("python3.12", "mintUpdate", "MintUpdate"),
            ("python3.12", "python3", "Python"),
            ("", "Xorg", "Xorg"),
            ("ghostty (deleted)", "ghostty", "Ghostty"),
        ]:
            self.assertEqual(stats.pretty(exe, comm), want)

    def test_pid_stat_with_brackets_in_the_name(self):
        line = "42 (a (b) c) S 7 1 1 0 -1 4 0 0 0 0 30 12 0 0 20 0 1 0 999 0 0"
        self.assertEqual(stats.parse_pid_stat(line), {"comm": "a (b) c", "ppid": 7, "ticks": 42, "started": "999"})

    def reading(self, at, ticks, held, connections, traffic):
        return {"at": at, "ticks": ticks, "held": stats.Counter(held), "connections": connections, "traffic": traffic,
                "names": {pid: name for (pid, _), (name, _) in ticks.items()}}

    def test_table_ranks_by_the_biggest_share_of_anything(self):
        whole = 2 * stats.os.sysconf("SC_CLK_TCK") * stats.os.cpu_count()  # every core flat out for two seconds
        gb = 1024**3
        before = self.reading(10, {("1", "a"): ("Chrome", 0), ("2", "a"): ("Chrome", 100), ("3", "a"): ("Editor", 5)},
                              {}, {("a", "b"): ("1", "chrome", 1000)}, 0)
        now = self.reading(12, {("1", "a"): ("Chrome", whole // 8), ("2", "a"): ("Chrome", 100 + whole // 8),
                                ("3", "a"): ("Editor", 5)},
                           {"Chrome": gb, "Editor": 8 * gb},
                           {("a", "b"): ("1", "chrome", 401_000), ("c", "d"): ("", "", 9_000_000)}, 4_000_000)
        apps, others = stats.table(before, now, 16 * gb)
        self.assertEqual(apps, [["Editor", "", "8.0 GB", ""], ["Chrome", "25%", "1.0 GB", "200 KB/s"]])
        self.assertEqual(others, ["Everything else", "", "", "1.8 MB/s"])

    def test_ss_keeps_only_traffic_that_leaves(self):
        text = (
            '0 0 192.168.1.5:5000 1.2.3.4:443 users:(("chrome",pid=9,fd=4))\n'
            "\t cubic bytes_sent:100 bytes_acked:101 bytes_received:900 segs_out:3\n"
            '0 0 127.0.0.1:5001 127.0.0.1:80 users:(("node",pid=8,fd=4))\n'
            "\t cubic bytes_sent:5000 bytes_received:5000\n"
            "0 0 [2001:db8::1]:5002 [2001:db8::2]:443\n"
            "\t cubic bytes_received:70\n"
        )
        found = stats.parse_ss(text)
        self.assertEqual(found[("192.168.1.5:5000", "1.2.3.4:443")], ("9", "chrome", 1000))
        self.assertEqual(found[("[2001:db8::1]:5002", "[2001:db8::2]:443")], ("", "", 70))
        self.assertEqual(len(found), 2)

    def test_traffic_total_skips_loopback(self):
        text = "Inter-| x\n face |y\n  lo: 9 0 0 0 0 0 0 0 9 0\nwlp1: 100 0 0 0 0 0 0 0 20 0\n"
        self.assertEqual(stats.traffic_total(text), 120)

    def test_sensors_leave_out_what_is_missing(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(stats.sensors(Path(root)), "")
            chip = Path(root, "class/hwmon/hwmon3")
            chip.mkdir(parents=True)
            (chip / "name").write_text("thinkpad\n")
            (chip / "fan1_input").write_text("0\n")
            self.assertEqual(stats.sensors(Path(root)), "fan still")

    def test_heat_words(self):
        self.assertEqual(stats.heat_words(0), "not slowed by heat")
        self.assertEqual(stats.heat_words(12), "slowed by heat for 12 s")
        self.assertEqual(stats.heat_words(304), "slowed by heat for 5 min")


class SwapTests(unittest.TestCase):
    BAR = ["panel1:left:0:menu@cinnamon.org:0", "panel1:right:8:power@cinnamon.org:12", "panel1:right:9:calendar@cinnamon.org:13"]

    def test_there_and_back_keeps_the_place(self):
        ours = bar.swap(self.BAR, bar.MINTS, bar.OURS)
        self.assertEqual(ours[1], "panel1:right:8:calm-stats@calm-desktop:14")
        self.assertIsNone(bar.swap(ours, bar.MINTS, bar.OURS))
        back = bar.swap(ours, bar.OURS, bar.MINTS)
        self.assertEqual(back[1], "panel1:right:8:power@cinnamon.org:15")

    def test_added_at_the_end_when_neither_is_there(self):
        applets = [self.BAR[0], self.BAR[2]]
        self.assertEqual(bar.swap(applets, bar.OURS, bar.MINTS)[-1], "panel1:right:10:power@cinnamon.org:14")


class ReadingTests(unittest.TestCase):
    def test_waiting_on_disk_is_not_work(self):
        # 100 ticks pass: 20 working, 50 idle, 30 waiting on disk.
        got = js("usage(parseStat('cpu  0 0 0 0 0 0 0 0 0 0'), parseStat('cpu  20 0 0 50 30 0 0 0 0 0'))")
        self.assertEqual(got, [0.2])

    def test_network_and_memory(self):
        net = js(r"parseNet('h|\n lo: 9 0 0 0 0 0 0 0 9 0\n wlp1: 100 0 0 0 0 0 0 0 20 0\n')")
        self.assertEqual(net, {"down": 100, "up": 20})
        mem = js(r"parseMem('MemTotal: 1000 kB\nMemAvailable: 600 kB\nSwapTotal: 10 kB\nSwapFree: 4 kB\n')")
        self.assertEqual(mem, {"total": 1024000, "used": 409600, "swapTotal": 10240, "swapUsed": 6144})

    def test_pressure_words(self):
        self.assertEqual(js(r"parsePressure('some avg10=9.00 avg60=4.20 avg300=1.00 total=5\nfull avg10=0.00 avg60=1.00')"), 4.2)
        self.assertEqual(js("pressureLine(0.4)"), "Not slowing anything down")
        self.assertEqual(js("pressureLine(4.2)"), "Apps waited on it 4% of the last minute")
        self.assertEqual(js("memoryNote({swapUsed: 1073741824, swapTotal: 2147483648}, 0)"),
                         "Not slowing anything down · swap 1.0 of 2.0 GB")

    def test_time_left_uses_only_this_stretch_on_battery(self):
        rates = "[[1000,0,0],[1000,20,2],[970,10,2],[940,30,2],[930,0,5],[900,50,1]]"
        self.assertEqual(js(f"secondsLeft(10, {rates}, 1005)"), 1800)  # 20 W on average, not the charger's 50
        self.assertIsNone(js(f"secondsLeft(10, {rates}, 995)"))  # under a minute on battery
        self.assertIsNone(js("secondsLeft(10, [], 1005)"))

    def test_battery_words(self):
        say = lambda b: js(f"batteryWords({b})")
        self.assertEqual(say("{state:2,percent:51,left:6120,toFull:0}"), {"bar": "1:42", "title": "1:42 left", "low": False})
        self.assertEqual(say("{state:2,percent:9,left:600,toFull:0}")["low"], True)
        self.assertEqual(say("{state:2,percent:51,left:null,toFull:0}"), {"bar": "51%", "title": "On battery", "low": False})
        self.assertEqual(say("{state:1,percent:51,left:null,toFull:3000}"), {"bar": "0:50", "title": "Full in 0:50", "low": False})
        self.assertEqual(say("{state:4,percent:100,left:null,toFull:0}"), {"bar": "", "title": "Plugged in, full", "low": False})
        self.assertEqual(say("{state:5,percent:80,left:null,toFull:0}")["title"], "Plugged in")

    def test_health_and_quiet_line(self):
        self.assertEqual(js("healthLine(21.86, 57, 1492)"), "holds 38% of its original charge · 1,492 cycles")
        self.assertEqual(js("heights([1000, 50000], 100000)"), [0.01, 0.5])


if __name__ == "__main__":
    unittest.main()
