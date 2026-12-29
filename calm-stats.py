#!/usr/bin/env python3
"""calm-desktop: the app table and sensors in the live stats menu (spec 006).

Runs only while the menu is open, and prints one JSON reading a line, every 3 seconds.
Reads /proc, /sys and ss, changes nothing, stores nothing. Stops when the menu goes away.
"""
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

ROWS = 6
BEAT = 3
VIRTUAL = re.compile(r"^(lo|docker|br-|veth|virbr|tun|tap|wg|tailscale|proton)")
# Programs that run other programs: their own process name says more than the interpreter's.
RUNNERS = re.compile(r"^(python[\d.]*|node|bash|sh|dash|cjs|gjs|perl|ruby|java)$")

_names = {}


def pretty(exe, comm):
    """The name a person would use for a process."""
    name = re.sub(r" \(deleted\)$", "", exe or "")
    if not name or re.match(r"^\d", name):  # not ours to read, or a file named after its version
        name = comm
    elif RUNNERS.match(name) and comm not in ("MainThread", name):
        name = comm
    name = re.sub(r"(-bin|-wrapped)$", "", name)
    name = re.sub(r"^(python|node)[\d.]*$", r"\1", name)
    return name[:1].upper() + name[1:]


def app_name(pid, started, comm):
    key = (pid, started)
    if key not in _names:
        try:
            exe = os.path.basename(os.readlink(f"/proc/{pid}/exe"))
        except OSError:
            exe = ""
        _names[key] = pretty(exe, comm)
    return _names[key]


def parse_pid_stat(text):
    """comm can hold spaces and brackets, so split around the last one."""
    left, right = text.rsplit(")", 1)
    comm = left.split("(", 1)[1]
    f = right.split()
    return {"comm": comm, "ppid": int(f[1]), "ticks": int(f[11]) + int(f[12]), "started": f[19]}


def processes():
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            p = parse_pid_stat(Path(f"/proc/{pid}/stat").read_text())
        except (OSError, ValueError, IndexError):
            continue  # it ended while we were reading
        kernel = pid == "2" or p["ppid"] == 2
        p["name"] = "Linux itself" if kernel else app_name(pid, p["started"], p["comm"])
        p["pid"] = pid
        yield p


def sample():
    """Everything one comparison needs: per-process CPU ticks and memory, per-connection bytes, the total."""
    page = os.sysconf("SC_PAGE_SIZE")
    ticks, held = {}, Counter()
    for p in processes():
        ticks[(p["pid"], p["started"])] = (p["name"], p["ticks"])
        try:
            f = Path(f"/proc/{p['pid']}/statm").read_text().split()
        except OSError:
            continue
        held[p["name"]] += (int(f[1]) - int(f[2])) * page  # what it holds alone, so nothing counts twice
    try:
        found = connections()
    except (OSError, subprocess.SubprocessError):
        found = {}  # no ss: traffic shows under everything else
    names = {pid: name for (pid, _), (name, _) in ticks.items()}
    return {"at": time.monotonic(), "ticks": ticks, "held": held, "names": names, "connections": found,
            "traffic": traffic_total(Path("/proc/net/dev").read_text())}


def table(before, now, ram):
    """The apps using most of anything, ranked by their biggest share of CPU, memory or traffic."""
    seconds = now["at"] - before["at"]
    capacity = seconds * os.sysconf("SC_CLK_TCK") * (os.cpu_count() or 1)
    cpu, net = Counter(), Counter()
    for key, (name, ticks) in now["ticks"].items():
        cpu[name] += (ticks - (before["ticks"][key][1] if key in before["ticks"] else 0)) / capacity
    for ends, (pid, comm, n) in now["connections"].items():
        if pid:
            grown = n - (before["connections"][ends][2] if ends in before["connections"] else 0)
            net[now["names"].get(pid) or pretty("", comm)] += max(0, grown) / seconds
    held = now["held"]
    total = max(0, now["traffic"] - before["traffic"]) / seconds
    busy = max(total, 1e5)  # a trickle on a quiet line isn't a big share of anything

    def share(name):
        return max(cpu[name], held[name] / ram, net[name] / busy)

    top = sorted(set(cpu) | set(held) | set(net), key=share, reverse=True)[:ROWS]
    others = [sum(cpu.values()) - sum(cpu[n] for n in top), sum(held.values()) - sum(held[n] for n in top),
              max(0, total - sum(net[n] for n in top))]
    return [cells(n, cpu[n], held[n], net[n]) for n in top], cells("Everything else", *others)


def cells(name, cpu, held, net):
    return [name, f"{100 * cpu:.0f}%" if cpu >= 0.005 else "", size(held) if held >= 1024**2 else "",
            rate(net) if net >= 500 else ""]


def size(n):
    return f"{n / 1024**3:.1f} GB" if n >= 1024**3 / 10 else f"{n / 1024**2:.0f} MB"


def rate(n):
    if n >= 1e6:
        return f"{n / 1e6:.1f} MB/s"
    return f"{n / 1e3:.0f} KB/s"


def host(address):
    return address.rsplit(":", 1)[0].strip("[]").split("%")[0].removeprefix("::ffff:")


def parse_ss(text):
    """{(local, remote): (pid, comm, bytes)} for TCP connections that leave this laptop."""
    found = {}
    ends = who = None
    for line in text.splitlines():
        if line[:1].isspace():
            if ends:
                n = sum(int(b) for b in re.findall(r"\bbytes_(?:sent|received):(\d+)", line))
                found[ends] = (*who, n)
            ends = None
            continue
        f = line.split()
        ends = None
        if len(f) < 4:
            continue
        local, remote = f[2], f[3]
        if host(remote).startswith("127.") or host(remote) in ("::1", host(local)):
            continue
        m = re.search(r'\("([^"]*)",pid=(\d+)', line)
        ends, who = (local, remote), ((m.group(2), m.group(1)) if m else ("", ""))
    return found


def connections():
    out = subprocess.run(["ss", "-tinpH", "state", "established"], capture_output=True, text=True, timeout=5)
    out.check_returncode()
    return parse_ss(out.stdout)


def traffic_total(text):
    total = 0
    for line in text.splitlines():
        name, colon, rest = line.partition(":")
        if colon and not VIRTUAL.match(name.strip()):
            f = rest.split()
            total += int(f[0]) + int(f[8])
    return total


def sensors(root=Path("/sys")):
    """Temperature, fan and time slowed by heat, as one line. Anything missing is left out."""
    def number(path):
        try:
            return int(path.read_text())
        except (OSError, ValueError):
            return None

    chips = {}
    for chip in sorted(root.glob("class/hwmon/hwmon*")):
        try:
            chips.setdefault((chip / "name").read_text().strip(), chip)
        except OSError:
            continue
    temp = number(chips["coretemp"] / "temp1_input") if "coretemp" in chips else None
    fan = number(chips["thinkpad"] / "fan1_input") if "thinkpad" in chips else None
    heat = number(root / "devices/system/cpu/cpu0/thermal_throttle/package_throttle_total_time_ms")
    parts = []
    if temp is not None:
        parts.append(f"{temp / 1000:.0f} °C")
    if fan is not None:
        parts.append(f"fan {fan:,} rpm" if fan else "fan still")
    if heat is not None:
        parts.append(heat_words(heat / 1000))
    return " · ".join(parts)


def heat_words(seconds):
    if seconds < 1:
        return "not slowed by heat"
    return "slowed by heat for " + (f"{seconds:.0f} s" if seconds < 60 else f"{seconds / 60:.0f} min")


def say(reading):
    print(json.dumps(reading, ensure_ascii=False), flush=True)


def watch():
    before = sample()
    say({"sensors": sensors()})  # these needn't wait for the first comparison
    ram = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    pause = 1
    while True:
        time.sleep(pause)
        pause = BEAT
        now = sample()
        apps, others = table(before, now, ram)
        say({"sensors": sensors(), "apps": apps, "others": others})
        before = now


if __name__ == "__main__":
    try:
        watch()
    except (BrokenPipeError, KeyboardInterrupt):
        os._exit(0)  # the menu closed
