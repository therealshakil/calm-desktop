// calm-desktop: live stats, the readings. Plain functions, no Cinnamon, so tests can run them with cjs.
// Spec: docs/specs/006-live-stats.md

// Interfaces that carry someone else's traffic twice (loopback, containers, tunnels).
const VIRTUAL = /^(lo|docker|br-|veth|virbr|tun|tap|wg|tailscale|proton)/;

const CHARGING = 1, DISCHARGING = 2, FULL = 4;

// /proc/stat: the whole CPU first, then each core. Waiting on disk isn't work, so it isn't busy.
function parseStat(text) {
    return text.split("\n").filter((l) => /^cpu/.test(l)).map((l) => {
        const n = l.trim().split(/\s+/).slice(1, 9).map(Number);
        const total = n.reduce((a, b) => a + b, 0);
        return { total: total, busy: total - n[3] - n[4] };
    });
}

function usage(before, now) {
    return now.map((c, i) => {
        const b = before[i];
        const span = b ? c.total - b.total : 0;
        return span > 0 ? Math.max(0, Math.min(1, (c.busy - b.busy) / span)) : 0;
    });
}

function parseNet(text) {
    const sum = { down: 0, up: 0 };
    for (const line of text.split("\n")) {
        const at = line.indexOf(":");
        if (at < 0 || VIRTUAL.test(line.slice(0, at).trim())) continue;
        const n = line.slice(at + 1).trim().split(/\s+/).map(Number);
        sum.down += n[0];
        sum.up += n[8];
    }
    return sum;
}

function parseMem(text) {
    const kb = {};
    for (const line of text.split("\n")) {
        const m = /^(\w+):\s+(\d+)/.exec(line);
        if (m) kb[m[1]] = Number(m[2]) * 1024;
    }
    if (!kb.MemTotal || kb.MemAvailable === undefined) throw new Error("no memory reading");
    return {
        total: kb.MemTotal,
        used: kb.MemTotal - kb.MemAvailable,
        swapTotal: kb.SwapTotal || 0,
        swapUsed: (kb.SwapTotal || 0) - (kb.SwapFree || 0),
    };
}

// Share of the last minute that some app stood waiting for memory.
function parsePressure(text) {
    const m = /^some .*avg60=([\d.]+)/m.exec(text);
    if (!m) throw new Error("no pressure reading");
    return Number(m[1]);
}

function pressureLine(percent) {
    return percent < 1
        ? "Not slowing anything down"
        : "Apps waited on it " + Math.round(percent) + "% of the last minute";
}

function memoryNote(mem, waited) {
    const swap = mem.swapTotal ? " · swap " + gib(mem.swapUsed) + " of " + gib(mem.swapTotal) + " GB" : "";
    return pressureLine(waited) + swap;
}

function percent(share) {
    return Math.round(share * 100) + "%";
}

// Memory is counted in 1024s and traffic in 1000s, the way Mint's own System Monitor shows them.
function gib(n) {
    return (n / 1073741824).toFixed(1);
}

function traffic(n) {
    if (n >= 1e9) return (n / 1e9).toFixed(1) + " GB";
    if (n >= 1e6) return (n / 1e6).toFixed(1) + " MB";
    return Math.round(n / 1e3) + " KB";
}

function rate(n) {
    return traffic(n) + "/s";
}

function clock(seconds) {
    const m = Math.max(0, Math.round(seconds / 60));
    return Math.floor(m / 60) + ":" + String(m % 60).padStart(2, "0");
}

// Seconds of battery left, from the average draw over the last five minutes. null until a minute's known.
// rates: UPower history, [time, watts, state] in any order.
function secondsLeft(energy, rates, now) {
    const newest = rates.filter((r) => r[2] !== 0).sort((a, b) => b[0] - a[0]);
    const run = [];
    for (const r of newest) {
        if (r[2] !== DISCHARGING || now - r[0] > 330) break;
        run.push(r);
    }
    if (!run.length || now - run[run.length - 1][0] < 60) return null;
    const watts = run.reduce((a, r) => a + r[1], 0) / run.length;
    return watts > 0 ? (energy / watts) * 3600 : null;
}

// What the bar and the top of the menu say. b: { state, percent, left, toFull }.
function batteryWords(b) {
    const share = Math.round(b.percent) + "%";
    if (b.state === DISCHARGING) {
        if (b.left === null) return { bar: share, title: "On battery", low: false };
        return { bar: clock(b.left), title: clock(b.left) + " left", low: b.left < 900 };
    }
    if (b.state === CHARGING) {
        if (!(b.toFull > 0)) return { bar: share, title: "Charging", low: false };
        return { bar: clock(b.toFull), title: "Full in " + clock(b.toFull), low: false };
    }
    return { bar: "", title: b.state === FULL ? "Plugged in, full" : "Plugged in", low: false };
}

function healthLine(energyFull, energyDesign, cycles) {
    if (!(energyDesign > 0)) return "";
    const held = "holds " + Math.round((energyFull / energyDesign) * 100) + "% of its original charge";
    return cycles > 0 ? held + " · " + cycles.toLocaleString("en-GB") + " cycles" : held;
}

// Bar heights, 0 to 1, against the recent peak. The floor keeps a quiet line looking quiet.
function heights(values, floor) {
    const top = Math.max(floor, ...values);
    return values.map((v) => v / top);
}
