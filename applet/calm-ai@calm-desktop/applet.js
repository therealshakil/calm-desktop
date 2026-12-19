// calm-desktop: quiet AI limits, outages, and local sessions from the top bar.
// Presentation only: reads $XDG_RUNTIME_DIR/calm-ai/state.json and paints Still Vessel via Cairo.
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
        clay: [0xB5 / 255, 0x61 / 255, 0x2F / 255],
        fgHex: "#26231E",
        dimHex: "#6B6456",
        clayHex: "#B5612F",
        lineHex: "#E4DCCB",
        thinned: false,
    },
    ink: {
        fg: [0xEC / 255, 0xE6 / 255, 0xD8 / 255],
        dim: [0x9A / 255, 0x90 / 255, 0x80 / 255],
        clay: [0xED / 255, 0xB4 / 255, 0x89 / 255],
        fgHex: "#ECE6D8",
        dimHex: "#9A9080",
        clayHex: "#EDB489",
        lineHex: "#2C2820",
        thinned: true,
    },
};

const EMPTY_FALLBACK = {
    bar_state: "offline",
    bar_clay: false,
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

function drawStillVessel(cr, width, height, state, clay, pal) {
    const size = Math.min(width, height);
    const scale = size / 256.0;
    const ox = (width - size) / 2.0;
    const oy = (height - size) / 2.0;

    let col = pal.fg;
    if (clay) col = pal.clay;
    else if (state === "offline") col = pal.dim;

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
                    Boolean(this._state.bar_clay),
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

    _row(leftText, rightText, leftColor, rightColor, rightClass, leftClass) {
        const row = new St.BoxLayout({ vertical: false, style_class: "calm-ai-row" });
        const left = new St.Label({
            text: leftText,
            style_class: leftClass || "calm-ai-label",
            x_expand: true,
        });
        left.style = "color: " + leftColor + ";";
        row.add_child(left);
        if (rightText) {
            const right = new St.Label({
                text: rightText,
                style_class: rightClass || "calm-ai-val",
            });
            right.style = "color: " + rightColor + ";";
            row.add_child(right);
        }
        return row;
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
        providers.forEach((p, idx) => {
            const block = new St.BoxLayout({
                vertical: true,
                style_class: idx === 0 ? "calm-ai-provider" : "calm-ai-provider-gap",
            });

            const head = new St.BoxLayout({ vertical: false, style_class: "calm-ai-provider-head" });
            const name = new St.Label({
                text: p.name || "",
                style_class: "calm-ai-provider-name",
                x_expand: true,
            });
            name.style = "color: " + pal.fgHex + ";";
            head.add_child(name);

            if (p.meta) {
                const meta = new St.Label({
                    text: p.meta,
                    style_class: p.meta_clay ? "calm-ai-meta-clay" : "calm-ai-meta",
                });
                meta.style = "color: " + (p.meta_clay ? pal.clayHex : pal.dimHex) + ";";
                head.add_child(meta);
            }
            block.add_child(head);

            if (p.outage) {
                const out = new St.Label({ text: p.outage, style_class: "calm-ai-outage" });
                out.clutter_text.line_wrap = true;
                out.style = "color: " + pal.dimHex + ";";
                block.add_child(out);
            }

            const rows = Array.isArray(p.rows) ? p.rows : [];
            for (const r of rows) {
                let valColor = pal.fgHex;
                let valClass = "calm-ai-val";
                if (r.tone === "clay") {
                    valColor = pal.clayHex;
                    valClass = "calm-ai-val-clay";
                } else if (r.tone === "dim") {
                    valColor = pal.dimHex;
                }
                block.add_child(this._row(r.label || "", r.val || "", pal.dimHex, valColor, valClass));
            }
            this._container.add_child(block);
        });

        const sessions = Array.isArray(st.sessions) ? st.sessions : [];
        if (sessions.length > 0) {
            const box = new St.BoxLayout({ vertical: true, style_class: "calm-ai-sessions" });
            box.style = "border-color: " + pal.lineHex + ";";
            for (const sess of sessions) {
                const stateColor = sess.waiting ? pal.fgHex : pal.dimHex;
                const stateClass = sess.waiting ? "calm-ai-session-waiting" : "calm-ai-session-meta";
                const rightText = (sess.tool ? sess.tool + " · " : "") + (sess.state || "");
                box.add_child(
                    this._row(sess.proj || "", rightText, pal.fgHex, stateColor, stateClass, "calm-ai-session-proj")
                );
            }
            this._container.add_child(box);
        }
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
