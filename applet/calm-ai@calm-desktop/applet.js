// calm-desktop: quiet AI limits, outages, and local sessions from the top bar.
// Presentation only: reads $XDG_RUNTIME_DIR/calm-ai/state.json and paints Still Vessel and the
// popover pies via Cairo.
// Zero HTTP, zero blocking I/O, zero animations. Spec: docs/specs/004-calm-ai.md
const Applet = imports.ui.applet;
const PopupMenu = imports.ui.popupMenu;
const Cairo = imports.cairo;
const ByteArray = imports.byteArray;
const { St, Gio, GLib, Clutter } = imports.gi;

const COLLECTOR = "/home/shakil/Projects/calm-desktop/calm-ai.py";

// Palette from calm tokens.css (light = calm-paper, dark = calm-ink)
const PALETTE = {
    paper: {
        fg: [0x26 / 255, 0x23 / 255, 0x1E / 255],
        dim: [0x6B / 255, 0x64 / 255, 0x56 / 255],
        fgHex: "#26231E",
        dimHex: "#6B6456",
        lineHex: "#E4DCCB",
        thinned: false,
    },
    ink: {
        fg: [0xEC / 255, 0xE6 / 255, 0xD8 / 255],
        dim: [0x9A / 255, 0x90 / 255, 0x80 / 255],
        fgHex: "#ECE6D8",
        dimHex: "#9A9080",
        lineHex: "#2C2820",
        thinned: true,
    },
};

const EMPTY_FALLBACK = {
    bar_state: "offline",
    offline: null,
    providers: [],
    sessions: [],
    empty: {
        title: "No AI status yet.",
        body: "Claude Code and Antigravity appear here once signed in.",
    },
};

function runtimeDirPath() {
    const base = GLib.getenv("XDG_RUNTIME_DIR") || ("/tmp/calm-ai-" + GLib.get_user_name());
    return GLib.build_filenamev([base, "calm-ai"]);
}

function drawStillVessel(cr, width, height, state, pal) {
    const size = Math.min(width, height);
    const scale = size / 256.0;
    const ox = (width - size) / 2.0;
    const oy = (height - size) / 2.0;

    const col = state === "offline" ? pal.dim : pal.fg;

    cr.save();
    cr.translate(ox, oy);
    cr.scale(scale, scale);
    cr.setSourceRGB(col[0], col[1], col[2]);
    cr.setFillRule(Cairo.FillRule.EVEN_ODD);

    // Outer stoneware silhouette (shared across every state so the icon never jumps).
    cr.newPath();
    cr.moveTo(24, 68);
    cr.curveTo(24, 56, 48, 52, 128, 52);
    cr.curveTo(208, 52, 232, 56, 232, 68);
    cr.curveTo(232, 130, 206, 175, 168, 189);
    cr.lineTo(166, 200);
    cr.curveTo(166, 205, 162, 208, 156, 208);
    cr.lineTo(100, 208);
    cr.curveTo(94, 208, 90, 205, 90, 200);
    cr.lineTo(88, 189);
    cr.curveTo(50, 175, 24, 130, 24, 68);
    cr.closePath();

    // Inner basin cavity (varies by state; optically thinned ~4% on dark ground).
    if (state === "outage" || state === "offline") {
        cr.moveTo(46, 78);
        cr.curveTo(46, 70, 68, 68, 128, 68);
        cr.curveTo(188, 68, 210, 70, 210, 78);
        cr.curveTo(209, 124, 192, 156, 168, 168);
        cr.curveTo(152, 174, 104, 174, 88, 168);
        cr.curveTo(64, 156, 47, 124, 46, 78);
        cr.closePath();
    } else if (state === "low") {
        cr.moveTo(46, 78);
        cr.curveTo(46, 70, 68, 68, 128, 68);
        cr.curveTo(188, 68, 210, 70, 210, 78);
        cr.curveTo(209, 112, 198, 140, 184, 154);
        cr.curveTo(154, 164, 102, 164, 72, 154);
        cr.curveTo(58, 140, 47, 112, 46, 78);
        cr.closePath();
    } else if (pal.thinned) {
        cr.moveTo(43.5, 78);
        cr.curveTo(43.5, 68, 66, 66, 128, 66);
        cr.curveTo(190, 66, 212.5, 68, 212.5, 78);
        cr.curveTo(210.5, 101, 204, 117, 196.5, 125);
        cr.curveTo(162, 136, 94, 136, 59.5, 125);
        cr.curveTo(52, 117, 45.5, 101, 43.5, 78);
        cr.closePath();
    } else {
        cr.moveTo(46, 78);
        cr.curveTo(46, 70, 68, 68, 128, 68);
        cr.curveTo(188, 68, 210, 70, 210, 78);
        cr.curveTo(208, 100, 202, 115, 195, 123);
        cr.curveTo(162, 134, 94, 134, 61, 123);
        cr.curveTo(54, 115, 48, 100, 46, 78);
        cr.closePath();
    }
    cr.fill();

    if (state === "outage") {
        cr.setFillRule(Cairo.FillRule.WINDING);
        cr.newPath();
        cr.arc(128, 118, 20, 0, Math.PI * 2);
        cr.fill();
    }

    cr.restore();
}

// One limit as a small clock-face pie: the ink slice is what's left, filling clockwise from 12.
// A dim mark on the rim shows how much time is left before the window refills.
function drawPie(cr, width, height, row, pal) {
    const size = Math.min(width, height);
    const scale = size / 48.0;
    const top = -Math.PI / 2;
    const state = row.state || "normal";
    const refilled = state === "refilled";
    const ink = refilled ? pal.dim : pal.fg;

    cr.save();
    cr.translate((width - size) / 2.0, (height - size) / 2.0);
    cr.scale(scale, scale);

    cr.setSourceRGB(ink[0], ink[1], ink[2]);
    cr.setLineWidth(2.6);
    cr.newPath();
    cr.arc(24, 24, 17, 0, Math.PI * 2);
    if (refilled) {
        cr.fillPreserve();
    }
    cr.stroke();

    const rem = typeof row.rem === "number" ? Math.max(0, Math.min(100, row.rem)) : 0;
    if (!refilled && rem > 0) {
        cr.newPath();
        if (rem >= 100) {
            cr.arc(24, 24, 17, 0, Math.PI * 2);
        } else {
            cr.moveTo(24, 24);
            cr.arc(24, 24, 17, top, top + (rem / 100) * Math.PI * 2);
            cr.closePath();
        }
        cr.fill();
    }

    if (!refilled && typeof row.time_left === "number") {
        const a = top + Math.max(0, Math.min(1, row.time_left)) * Math.PI * 2;
        cr.setSourceRGB(pal.dim[0], pal.dim[1], pal.dim[2]);
        cr.setLineWidth(3.2);
        cr.setLineCap(Cairo.LineCap.ROUND);
        cr.newPath();
        cr.moveTo(24 + 20.5 * Math.cos(a), 24 + 20.5 * Math.sin(a));
        cr.lineTo(24 + 23.5 * Math.cos(a), 24 + 23.5 * Math.sin(a));
        cr.stroke();
    }

    cr.restore();
}

// Place a provider's rows into the 5-hour and weekly columns, one grid row per pool.
function gridRows(rows) {
    const pools = [];
    const byPool = {};
    for (const r of rows) {
        const key = r.pool || "";
        if (!byPool[key]) {
            byPool[key] = { pool: key, cells: [null, null] };
            pools.push(byPool[key]);
        }
        const g = byPool[key];
        const slot = r.window === "5h" ? 0 : (r.window === "week" ? 1 : -1);
        if (slot >= 0 && !g.cells[slot]) {
            g.cells[slot] = r;
        } else if (!g.cells[0]) {
            g.cells[0] = r;
        } else if (!g.cells[1]) {
            g.cells[1] = r;
        }
    }
    return pools;
}

class CalmAI extends Applet.Applet {
    constructor(orientation, panelHeight, instanceId) {
        super(orientation, panelHeight, instanceId);
        this.setAllowedLayout(Applet.AllowedLayout.BOTH);

        this._state = EMPTY_FALLBACK;
        this._refreshing = false;
        this._reloadTimerId = 0;

        this._shell = new Gio.Settings({ schema_id: "org.cinnamon.theme" });
        this._themeSigId = this._shell.connect("changed::name", () => {
            this._iconArea.queue_repaint();
            this._renderMenu();
        });

        // 16 px Still Vessel mark inside the slim top bar
        this._iconArea = new St.DrawingArea({
            style_class: "calm-ai-drawing",
            width: 18,
            height: 18,
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._iconArea.connect("repaint", (area) => {
            const [w, h] = area.get_surface_size();
            const cr = area.get_context();
            try {
                drawStillVessel(
                    cr,
                    w,
                    h,
                    this._state.bar_state || "offline",
                    this._palette()
                );
            } finally {
                cr.$dispose();
            }
        });
        this.actor.add(this._iconArea, { y_align: St.Align.MIDDLE, y_fill: false });
        this.set_applet_tooltip("Calm AI");

        this.menuManager = new PopupMenu.PopupMenuManager(this);
        this.menu = new Applet.AppletPopupMenu(this, orientation);
        this.menuManager.addMenu(this.menu);

        this._menuItem = new PopupMenu.PopupBaseMenuItem({
            reactive: false,
            focusOnHover: false,
            style_class: "calm-ai-menu-item",
        });
        this._container = new St.BoxLayout({ vertical: true, style_class: "calm-ai-box" });
        this._menuItem.addActor(this._container, { expand: true, span: -1 });
        this.menu.addMenuItem(this._menuItem);

        // Watch directory so atomic os.replace() renames always fire cleanly.
        this._dirPath = runtimeDirPath();
        this._statePath = GLib.build_filenamev([this._dirPath, "state.json"]);
        try {
            GLib.mkdir_with_parents(this._dirPath, 0o700);
            const dirFile = Gio.File.new_for_path(this._dirPath);
            this._monitor = dirFile.monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, null);
            this._monitorSigId = this._monitor.connect("changed", (_mon, file, otherFile) => {
                const name = file ? file.get_basename() : "";
                const otherName = otherFile ? otherFile.get_basename() : "";
                if (name === "state.json" || otherName === "state.json") {
                    this._scheduleReload();
                }
            });
        } catch (_err) {
            this._monitor = null;
            this._monitorSigId = 0;
        }

        this._renderMenu();
        this._loadStateAsync();
    }

    _palette() {
        return this._shell.get_string("name") === "calm-paper" ? PALETTE.paper : PALETTE.ink;
    }

    _scheduleReload() {
        if (this._reloadTimerId) {
            GLib.source_remove(this._reloadTimerId);
        }
        this._reloadTimerId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 120, () => {
            this._reloadTimerId = 0;
            this._loadStateAsync();
            return GLib.SOURCE_REMOVE;
        });
    }

    _loadStateAsync() {
        const file = Gio.File.new_for_path(this._statePath);
        file.load_contents_async(null, (obj, res) => {
            try {
                const [ok, bytes] = obj.load_contents_finish(res);
                if (!ok || !bytes) {
                    this._state = EMPTY_FALLBACK;
                } else {
                    const text = ByteArray.toString(bytes);
                    const parsed = JSON.parse(text);
                    this._state = (parsed && typeof parsed === "object") ? parsed : EMPTY_FALLBACK;
                }
            } catch (_err) {
                this._state = EMPTY_FALLBACK;
            }
            this._iconArea.queue_repaint();
            this._renderMenu();
        });
    }

    _renderMenu() {
        this._container.destroy_all_children();
        const pal = this._palette();
        const st = this._state || EMPTY_FALLBACK;

        if (st.empty) {
            const title = new St.Label({
                text: st.empty.title || "No AI tools signed in yet.",
                style_class: "calm-ai-empty-title",
            });
            title.style = "color: " + pal.fgHex + ";";
            const body = new St.Label({
                text: st.empty.body || "",
                style_class: "calm-ai-empty-body",
            });
            body.clutter_text.line_wrap = true;
            body.style = "color: " + pal.dimHex + ";";
            this._container.add_child(title);
            if (st.empty.body) this._container.add_child(body);
            return;
        }

        if (st.offline) {
            const off = new St.Label({ text: st.offline, style_class: "calm-ai-offline" });
            off.style = "color: " + pal.dimHex + ";";
            this._container.add_child(off);
        }

        const providers = Array.isArray(st.providers) ? st.providers : [];
        const anyRows = providers.some((p) => Array.isArray(p.rows) && p.rows.length > 0);
        if (anyRows) {
            const head = new St.BoxLayout({ vertical: false, style_class: "calm-ai-grid-head" });
            head.add_child(new St.Widget({ style_class: "calm-ai-name-cell" }));
            for (const text of ["5-hour", "Weekly"]) {
                const h = new St.Label({ text: text, style_class: "calm-ai-col-head" });
                h.style = "color: " + pal.dimHex + ";";
                head.add_child(h);
            }
            this._container.add_child(head);
        }

        providers.forEach((p) => {
            const block = new St.BoxLayout({ vertical: true, style_class: "calm-ai-provider" });
            const rows = Array.isArray(p.rows) ? p.rows : [];
            const groups = rows.length > 0 ? gridRows(rows) : [{ pool: "", cells: [null, null] }];

            groups.forEach((g, gi) => {
                const line = new St.BoxLayout({ vertical: false, style_class: "calm-ai-grid-row" });
                const nameCell = new St.BoxLayout({ vertical: true, style_class: "calm-ai-name-cell" });
                if (gi === 0) {
                    const name = new St.Label({ text: p.name || "", style_class: "calm-ai-provider-name" });
                    name.style = "color: " + pal.fgHex + ";";
                    nameCell.add_child(name);
                    if (p.meta) {
                        const meta = new St.Label({
                            text: p.meta,
                            style_class: p.meta_strong ? "calm-ai-meta-strong" : "calm-ai-meta",
                        });
                        meta.style = "color: " + (p.meta_strong ? pal.fgHex : pal.dimHex) + ";";
                        nameCell.add_child(meta);
                    }
                } else {
                    const pool = new St.Label({ text: g.pool + " models", style_class: "calm-ai-meta" });
                    pool.style = "color: " + pal.dimHex + ";";
                    nameCell.add_child(pool);
                }
                line.add_child(nameCell);
                if (rows.length > 0) {
                    for (const cell of g.cells) {
                        line.add_child(this._limitCell(cell, pal));
                    }
                }
                block.add_child(line);
            });

            if (p.outage) {
                const out = new St.Label({ text: p.outage, style_class: "calm-ai-outage" });
                out.clutter_text.line_wrap = true;
                out.style = "color: " + pal.dimHex + ";";
                block.add_child(out);
            }
            this._container.add_child(block);
        });

        const sessions = Array.isArray(st.sessions) ? st.sessions : [];
        if (sessions.length > 0) {
            const box = new St.BoxLayout({ vertical: true, style_class: "calm-ai-sessions" });
            box.style = "border-color: " + pal.lineHex + ";";
            for (const sess of sessions) {
                const row = new St.BoxLayout({ vertical: false, style_class: "calm-ai-row" });
                const dotBox = new St.Bin({ style_class: "calm-ai-dot-box", y_align: Clutter.ActorAlign.CENTER });
                const dot = new St.Widget({
                    style_class: sess.waiting ? "calm-ai-dot-waiting" : "calm-ai-dot-busy",
                    y_align: Clutter.ActorAlign.CENTER,
                });
                dot.style = sess.waiting
                    ? "background-color: " + pal.fgHex + ";"
                    : "border-color: " + pal.dimHex + ";";
                dotBox.set_child(dot);
                row.add_child(dotBox);
                const proj = new St.Label({ text: sess.proj || "", style_class: "calm-ai-session-proj", x_expand: true });
                proj.style = "color: " + pal.fgHex + ";";
                row.add_child(proj);
                const right = new St.Label({
                    text: (sess.tool ? sess.tool + " · " : "") + (sess.state || ""),
                    style_class: sess.waiting ? "calm-ai-session-waiting" : "calm-ai-session-meta",
                });
                right.style = "color: " + (sess.waiting ? pal.fgHex : pal.dimHex) + ";";
                row.add_child(right);
                box.add_child(row);
            }
            this._container.add_child(box);
        }
    }

    _limitCell(row, pal) {
        const cell = new St.BoxLayout({ vertical: false, style_class: "calm-ai-cell" });
        if (!row) return cell;

        const pie = new St.DrawingArea({
            style_class: "calm-ai-pie",
            width: 26,
            height: 26,
            y_align: Clutter.ActorAlign.CENTER,
        });
        pie.connect("repaint", (area) => {
            const [w, h] = area.get_surface_size();
            const cr = area.get_context();
            try {
                drawPie(cr, w, h, row, pal);
            } finally {
                cr.$dispose();
            }
        });
        cell.add_child(pie);

        const state = row.state || "normal";
        let numText = typeof row.rem === "number" ? row.rem + "%" : (row.val || "");
        if (state === "paused") numText = "paused";
        if (state === "refilled") numText = "refilled";
        const strong = state === "low" || state === "paused";

        const text = new St.BoxLayout({ vertical: true, y_align: Clutter.ActorAlign.CENTER });
        const num = new St.Label({ text: numText, style_class: strong ? "calm-ai-num-strong" : "calm-ai-num" });
        num.style = "color: " + (state === "refilled" ? pal.dimHex : pal.fgHex) + ";";
        text.add_child(num);
        if (row.reset) {
            const reset = new St.Label({ text: row.reset, style_class: "calm-ai-reset" });
            reset.style = "color: " + pal.dimHex + ";";
            text.add_child(reset);
        }
        cell.add_child(text);
        return cell;
    }

    _spawnOnOpenRefresh() {
        if (this._refreshing) return;
        this._refreshing = true;
        try {
            const proc = Gio.Subprocess.new(
                ["/usr/bin/python3", "-I", COLLECTOR, "--on-open"],
                Gio.SubprocessFlags.NONE
            );
            proc.wait_async(null, (obj, res) => {
                try {
                    obj.wait_finish(res);
                } catch (_err) {
                    // Silent fallback: cached state stays visible.
                } finally {
                    this._refreshing = false;
                }
            });
        } catch (_err) {
            this._refreshing = false;
        }
    }

    on_applet_clicked() {
        const opening = !this.menu.isOpen;
        this.menu.toggle();
        if (opening) {
            this._loadStateAsync();
            this._spawnOnOpenRefresh();
        }
    }

    on_applet_removed_from_panel() {
        if (this._reloadTimerId) {
            GLib.source_remove(this._reloadTimerId);
            this._reloadTimerId = 0;
        }
        if (this._monitor) {
            if (this._monitorSigId) this._monitor.disconnect(this._monitorSigId);
            this._monitor.cancel();
            this._monitor = null;
        }
        if (this._themeSigId) {
            this._shell.disconnect(this._themeSigId);
            this._themeSigId = 0;
        }
    }
}

function main(metadata, orientation, panelHeight, instanceId) {
    return new CalmAI(orientation, panelHeight, instanceId);
}
