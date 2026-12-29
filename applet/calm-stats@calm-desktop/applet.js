// calm-desktop: CPU, memory, network and battery in one applet, live on the top bar, with one menu.
// It is Mint's battery applet, kept whole: brightness, power mode, Bluetooth batteries and Power Settings
// are Mint's own code. calm adds the marks on the bar and the detail at the top of the menu.
// Spec: docs/specs/006-live-stats.md. To go back: calm-stats-bar.py --mint
const ScreenSaver = imports.misc.screenSaver;
const ByteArray = imports.byteArray;
const { St, Gio, GLib, Clutter, Pango } = imports.gi;
const Mint = require("/usr/share/cinnamon/applets/power@cinnamon.org/applet.js");
const R = require("./readings");

const HELPER = "/home/shakil/Projects/calm-desktop/calm-stats.py";
const FILES = ["/proc/stat", "/proc/meminfo", "/proc/pressure/memory", "/proc/net/dev"];
const BEAT = 3; // seconds
const SAMPLES = 18;
const APPS = 6;
const COLUMNS = [["CPU", 44], ["Memory", 62], ["Network", 74]];
const QUIET = 100000; // bytes a second; below this the network graph stays low
const HALF_DAY = 43200;

const PALETTE = {
    paper: { fg: "#26231E", dim: "#6B6456", line: "#E4DCCB" },
    ink: { fg: "#ECE6D8", dim: "#9A9080", line: "#2C2820" },
};

function setInk(cr, hex) {
    const n = parseInt(hex.slice(1), 16);
    cr.setSourceRGB((n >> 16) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255);
}

// Newest on the right. A reading of nothing still leaves a one-pixel line, so the mark never vanishes.
function drawColumns(cr, values, base, width, height, down, gap) {
    const step = width / SAMPLES;
    values.forEach((v, i) => {
        const h = Math.max(1, Math.round(v * height));
        cr.rectangle((SAMPLES - values.length + i) * step, down ? base : base - h, step - gap, h);
    });
    cr.fill();
}

function drawPie(cr, size, share) {
    const c = size / 2, r = c - 1.2;
    cr.setLineWidth(1.4);
    cr.arc(c, c, r, 0, Math.PI * 2);
    cr.stroke();
    if (share <= 0) return;
    cr.moveTo(c, c);
    cr.arc(c, c, r, -Math.PI / 2, -Math.PI / 2 + Math.min(1, share) * Math.PI * 2);
    cr.closePath();
    cr.fill();
}

function readText(path) {
    return new Promise((resolve, reject) => {
        Gio.File.new_for_path(path).load_contents_async(null, (file, res) => {
            try {
                resolve(ByteArray.toString(file.load_contents_finish(res)[1]));
            } catch (err) {
                reject(err);
            }
        });
    });
}

class CalmStats extends Mint.CinnamonPowerApplet {
    constructor(metadata, orientation, panelHeight, instanceId) {
        super(metadata, orientation, panelHeight, instanceId);
        this._theme = new Gio.Settings({ schema_id: "org.cinnamon.theme" });
        this._labels = [];
        this._areas = [];
        this._charge = [];
        this._clear();
        this._buildMarks();
        this._buildMenu();

        this.menu.connect("open-state-changed", (_menu, open) => {
            if (open) {
                this._fill();
                this._readCharge();
                this._startHelper();
            } else {
                this._stopHelper();
            }
        });
        this._themeId = this._theme.connect("changed::name", () => this._ink());
        this._ink();

        // Nothing to see while the screen is locked, so nothing is read.
        this._screen = ScreenSaver.ScreenSaverProxy();
        this._lockId = this._screen.connectSignal("ActiveChanged", (_p, _s, [locked]) => {
            if (locked) this._rest();
            else this._wake();
        });
        this._wake();
    }

    // ---- how it looks ----

    _palette() {
        return this._theme.get_string("name") === "calm-paper" ? PALETTE.paper : PALETTE.ink;
    }

    // Everything in the current theme's ink. Mint's battery icon has a green and a red; here they're ink too.
    _ink() {
        const pal = this._palette();
        for (const l of this._labels) l.style = "color: " + pal[l.tone] + ";";
        this.actor.style = ["success", "warning", "error"].map((c) => c + "-color: " + pal.fg + ";").join(" ");
        this._repaint();
    }

    _repaint() {
        for (const a of this._areas) a.queue_repaint();
    }

    // A drawing. Without a width it takes the width of the menu.
    _area(width, height, draw) {
        const a = new St.DrawingArea({ height: height, y_align: Clutter.ActorAlign.CENTER });
        if (width) a.width = width;
        a.connect("repaint", () => {
            const cr = a.get_context();
            try {
                const [w, h] = a.get_surface_size();
                draw(cr, w, h, this._palette());
            } finally {
                cr.$dispose();
            }
        });
        this._areas.push(a);
        return a;
    }

    _label(text, tone, cls) {
        const l = new St.Label({ text: text, style_class: cls });
        l.tone = tone;
        this._labels.push(l);
        return l;
    }

    _buildMarks() {
        const faint = (draw) => (cr, w, h, pal) =>
            draw(cr, w, h, this._ok ? pal : { fg: pal.dim, dim: pal.dim, line: pal.line });
        const marks = new St.BoxLayout({ style_class: "calm-stats-marks" });
        for (const a of [
            this._area(SAMPLES * 2, 16, faint((cr, w, h, pal) => this._drawCPU(cr, w, h, pal, 0))),
            this._area(15, 15, faint((cr, w, _h, pal) => this._drawMemory(cr, w, pal))),
            this._area(SAMPLES * 2, 17, faint((cr, w, h, pal) => this._drawNetwork(cr, w, h, pal, 0))),
        ]) marks.add(a, { y_fill: false, y_align: St.Align.MIDDLE });
        this.actor.insert_child_at_index(marks, 0);
    }

    _buildMenu() {
        this._sheet = new St.BoxLayout({ vertical: true, style_class: "calm-stats-sheet" });

        this._cpuTitle = this._head(this._area(SAMPLES * 7, 28, (cr, w, h, pal) => this._drawCPU(cr, w, h, pal, 1)));
        this._sheet.add_child(this._area(0, 22, (cr, w, h, pal) => this._drawCores(cr, w, h, pal)));
        this._cpuNote = this._note();

        this._memTitle = this._head(this._area(28, 28, (cr, w, _h, pal) => this._drawMemory(cr, w, pal)));
        this._memNote = this._note();

        this._netTitle = this._head(this._area(SAMPLES * 7, 30, (cr, w, h, pal) => this._drawNetwork(cr, w, h, pal, 1)));
        this._netNote = this._note();

        this._batTitle = this._head(this._area(SAMPLES * 7, 30, (cr, w, h, pal) => this._drawCharge(cr, w, h, pal)));
        this._batNote = this._note();

        // A fixed number of rows, blank until filled, so the menu never changes size under the pointer.
        this._row("dim", "calm-stats-column")(["Busiest apps", ...COLUMNS.map((c) => c[0])]);
        this._apps = [];
        for (let i = 0; i < APPS; i++) this._apps.push(this._row("fg", "calm-stats-cell"));
        this._others = this._row("dim", "calm-stats-cell");

        this.menu.box.insert_child_at_index(this._sheet, 0);
        this.menu.actor.add_style_class_name("calm-stats-menu");
    }

    _head(drawing) {
        const row = new St.BoxLayout({ style_class: "calm-stats-head" });
        const title = this._label("", "fg", "calm-stats-title");
        row.add(title, { expand: true, x_fill: false, x_align: St.Align.START, y_fill: false, y_align: St.Align.MIDDLE });
        row.add(drawing, { y_fill: false, y_align: St.Align.MIDDLE });
        this._sheet.add_child(row);
        return title;
    }

    _note() {
        const note = this._label("", "dim", "calm-stats-note");
        note.clutter_text.line_wrap = true;
        this._sheet.add_child(note);
        return note;
    }

    // One line of the app table. Returns a function that fills it.
    _row(tone, cls) {
        const row = new St.BoxLayout();
        const cells = [this._label("", tone, cls)];
        cells[0].clutter_text.ellipsize = Pango.EllipsizeMode.END;
        row.add(cells[0], { expand: true, x_fill: false, x_align: St.Align.START });
        for (const [, width] of COLUMNS) {
            const cell = this._label("", tone, cls);
            row.add(new St.Bin({ child: cell, width: width, x_align: St.Align.END }));
            cells.push(cell);
        }
        this._sheet.add_child(row);
        return (texts) => cells.forEach((c, i) => {
            c.text = texts[i] || "";
        });
    }

    // ---- the drawings ----

    _drawCPU(cr, w, h, pal, gap) {
        setInk(cr, pal.fg);
        drawColumns(cr, this._cpu, h, w, h, false, gap);
    }

    _drawCores(cr, w, h, pal) {
        const step = (w + 6) / Math.max(1, this._cores.length);
        this._cores.forEach((v, i) => {
            const x = Math.round(i * step), wide = Math.round(step - 6), tall = Math.max(1, Math.round(v * h));
            setInk(cr, pal.line);
            cr.rectangle(x, 0, wide, h);
            cr.fill();
            setInk(cr, pal.fg);
            cr.rectangle(x, h - tall, wide, tall);
            cr.fill();
        });
    }

    _drawMemory(cr, w, pal) {
        setInk(cr, pal.fg);
        drawPie(cr, w, this._mem ? this._mem.used / this._mem.total : 0);
    }

    _drawNetwork(cr, w, h, pal, gap) {
        const line = Math.round(h * 0.7);
        setInk(cr, pal.fg);
        drawColumns(cr, R.heights(this._down, QUIET), line, w, line, false, gap);
        setInk(cr, pal.dim);
        drawColumns(cr, R.heights(this._up, QUIET), line + 1, w, h - line - 1, true, gap);
    }

    // The last twelve hours of charge, empty at the bottom, full at the top.
    _drawCharge(cr, w, h, pal) {
        const end = Date.now() / 1000;
        setInk(cr, pal.line);
        cr.rectangle(0, h - 1, w, 1);
        cr.fill();
        setInk(cr, pal.fg);
        cr.setLineWidth(1.5);
        this._charge.forEach((r, i) => {
            const x = Math.max(0, w * (1 - (end - r[0]) / HALF_DAY));
            const y = 1 + (h - 3) * (1 - r[1] / 100);
            if (i) cr.lineTo(x, y);
            else cr.moveTo(x, y);
        });
        cr.stroke();
    }

    // ---- CPU, memory and network, every three seconds ----

    _clear() {
        this._ok = false;
        this._last = 0;
        this._stat = null;
        this._net = null;
        this._mem = null;
        this._waited = 0;
        this._cpu = [];
        this._cores = [];
        this._down = [];
        this._up = [];
    }

    _wake() {
        if (this._beatId || this._gone) return;
        this._clear();
        this._tick();
        this._beatId = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, BEAT, () => {
            this._tick();
            return GLib.SOURCE_CONTINUE;
        });
    }

    _rest() {
        if (this._beatId) GLib.source_remove(this._beatId);
        this._beatId = 0;
    }

    _tick() {
        Promise.all(FILES.map(readText)).then((texts) => {
            this._take(texts);
            this._ok = true;
        }).catch(() => {
            this._ok = false; // the marks go to dim ink
        }).then(() => {
            if (this._gone) return;
            if (this.menu.isOpen) this._fill();
            this._repaint();
        });
    }

    _take([stat, meminfo, pressure, dev]) {
        const push = (list, value) => {
            list.push(value);
            if (list.length > SAMPLES) list.shift();
        };
        const now = GLib.get_monotonic_time() / 1e6;
        const cpu = R.parseStat(stat), net = R.parseNet(dev);
        if (!cpu.length) throw new Error("no CPU reading");
        this._mem = R.parseMem(meminfo);
        this._waited = R.parsePressure(pressure);
        if (this._last) {
            const use = R.usage(this._stat, cpu), seconds = now - this._last;
            push(this._cpu, use[0]);
            this._cores = use.slice(1);
            // A counter that went backwards means an interface came or went: nothing to show for that beat.
            push(this._down, Math.max(0, net.down - this._net.down) / seconds);
            push(this._up, Math.max(0, net.up - this._net.up) / seconds);
        }
        this._stat = cpu;
        this._net = net;
        this._last = now;
    }

    _fill() {
        if (!this._ok) return;
        const n = this._cpu.length;
        this._cpuTitle.text = "CPU " + (n ? R.percent(this._cpu[n - 1]) : "");
        this._memTitle.text = "Memory " + R.gib(this._mem.used) + " of " + R.gib(this._mem.total) + " GB";
        this._memNote.text = R.memoryNote(this._mem, this._waited);
        this._netTitle.text = "Network " + (n ? R.rate(this._down[n - 1]) : "");
        this._netNote.text = (n ? R.rate(this._up[n - 1]) + " up · " : "")
            + "since startup " + R.traffic(this._net.down) + " down, " + R.traffic(this._net.up) + " up";
    }

    // ---- the app table: a helper that lives only while the menu is open ----

    _startHelper() {
        this._stopHelper();
        try {
            const proc = Gio.Subprocess.new(["/usr/bin/python3", "-I", HELPER],
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE);
            this._helper = proc;
            this._listen(proc, new Gio.DataInputStream({ base_stream: proc.get_stdout_pipe() }));
        } catch (_err) {
            this._apps[0](["App list unavailable"]);
        }
    }

    _listen(proc, stream) {
        stream.read_line_async(GLib.PRIORITY_DEFAULT, null, (s, res) => {
            if (this._helper !== proc) return;
            try {
                const said = JSON.parse(ByteArray.toString(s.read_line_finish(res)[0]));
                this._cpuNote.text = said.sensors;
                if (said.apps) {
                    this._apps.forEach((row, i) => row(said.apps[i] || []));
                    this._others(said.others);
                }
            } catch (_err) {
                this._stopHelper();
                this._apps.forEach((row, i) => row(i ? [] : ["App list unavailable"]));
                this._others([]);
                return;
            }
            this._listen(proc, stream);
        });
    }

    _stopHelper() {
        const proc = this._helper;
        this._helper = null;
        if (proc) proc.force_exit();
    }

    // ---- the battery, whenever UPower reports ----

    // Mint calls this when the laptop battery is the one to show. No battery, no call: Mint's own bar stands.
    showDeviceInPanel(device) {
        if (this._gone) return;
        super.showDeviceInPanel(device);
        this._devices.forEach((d, i) => {
            if (d[0] === device[0]) this._deviceItems[i].actor.hide(); // said better above
        });
        if (this._path === device[0]) {
            this._update();
            return;
        }
        this._path = device[0];
        Gio.DBusProxy.new_for_bus(
            Gio.BusType.SYSTEM, Gio.DBusProxyFlags.NONE, null, "org.freedesktop.UPower", device[0],
            "org.freedesktop.UPower.Device", null, (_src, res) => {
                try {
                    this._battery = Gio.DBusProxy.new_for_bus_finish(res);
                } catch (err) {
                    global.logError("calm-stats: UPower isn't answering", err);
                    return;
                }
                this._batteryId = this._battery.connect("g-properties-changed", () => this._update());
                this._update();
            });
    }

    _get(name) {
        const v = this._battery.get_cached_property(name);
        return v ? v.deepUnpack() : 0;
    }

    _ask(kind, seconds, points, then) {
        this._battery.call("GetHistory", new GLib.Variant("(suu)", [kind, seconds, points]),
            Gio.DBusCallFlags.NONE, 3000, null, (proxy, res) => {
                let rows = [];
                try {
                    rows = proxy.call_finish(res).deepUnpack()[0];
                } catch (_err) {
                    // No history: the figures that don't need it still stand.
                }
                if (!this._gone) then(rows);
            });
    }

    _update() {
        if (this._gone || !this._battery) return;
        const state = this._get("State");
        if (state === R.DISCHARGING) {
            this._ask("rate", 330, 100, (rows) =>
                this._sayBattery(state, R.secondsLeft(this._get("Energy"), rows, Date.now() / 1000)));
        } else {
            this._sayBattery(state, null);
        }
        if (this.menu.isOpen) this._readCharge();
    }

    _sayBattery(state, left) {
        const percent = this._get("Percentage"), watts = this._get("EnergyRate");
        const words = R.batteryWords({ state: state, percent: percent, left: left, toFull: this._get("TimeToFull") });
        this.set_applet_label(words.bar);
        this._applet_label.style = "font-weight: " + (words.low ? "bold" : "normal") + ";"; // the bar is bold
        this._batTitle.text = words.title;
        this._batNote.text = Math.round(percent) + "%" + (watts > 0 ? " · " + watts.toFixed(1) + " W" : "")
            + " · " + R.healthLine(this._get("EnergyFull"), this._get("EnergyFullDesign"), this._get("ChargeCycles"));
    }

    _readCharge() {
        if (!this._battery) return;
        this._ask("charge", HALF_DAY, 134, (rows) => {
            this._charge = rows.filter((r) => r[1] > 0).sort((a, b) => a[0] - b[0]);
            this._repaint();
        });
    }

    on_applet_removed_from_panel() {
        this._gone = true;
        this._rest();
        this._stopHelper();
        this._theme.disconnect(this._themeId);
        this._screen.disconnectSignal(this._lockId);
        if (this._batteryId) this._battery.disconnect(this._batteryId);
        super.on_applet_removed_from_panel();
    }
}

function main(metadata, orientation, panelHeight, instanceId) {
    return new CalmStats(metadata, orientation, panelHeight, instanceId);
}
