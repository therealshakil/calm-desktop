#!/usr/bin/env python3
"""calm-preview: press space on a file in Nemo and read it as a calm page.

Answers as org.nemo.Preview, the name Nemo already calls, and stays running so opening is instant.
Only reads: a file's own scripts never run, and nothing is fetched from the network.
Spec: docs/specs/005-calm-preview.md

    python3 -I calm-preview.py
"""
import base64
import functools
import html
import itertools
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("WebKit2", "4.1")
gi.require_version("GdkX11", "3.0")
from gi.repository import Gdk, GdkPixbuf, GdkX11, Gio, GLib, Gtk, WebKit2  # noqa: E402
from markdown_it import MarkdownIt  # noqa: E402
from pygments.lexers import get_lexer_by_name, get_lexer_for_filename  # noqa: E402
from pygments.token import Comment, Keyword, Name, Punctuation, String  # noqa: E402
from pygments.util import ClassNotFound  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import formats  # noqa: E402
CALM = Path.home() / ".local/share/calm/live"
NAME, PATH = "org.nemo.Preview", "/org/nemo/Preview"
FACES = """<node>
<interface name="org.nemo.Preview">
  <method name="ShowFile"><arg type="s" direction="in"/><arg type="i" direction="in"/><arg type="b" direction="in"/></method>
  <method name="Close"/>
</interface>
<interface name="org.calm.Preview">
  <method name="Select"><arg type="s" direction="in"/></method>
  <signal name="Open"><arg type="u"/></signal>
</interface></node>"""

TEXT_MAX, STYLED_MAX = 1024 * 1024, 256 * 1024
PDF_PAGES = 40
FIRST_LINES, FIRST_MD = 60, 4 * 1024
IMAGES = {"image/png", "image/jpeg", "image/gif", "image/webp", "image/avif", "image/svg+xml", "image/bmp",
          "image/x-icon", "image/vnd.microsoft.icon"}
ASIDE = (".pdf", ".epub", ".zip", ".cbz", ".tar", ".tgz", ".gz", ".xz", ".bz2", ".xpi",
         ".eml", ".ttf", ".otf", ".woff", ".woff2", ".ttc", ".deb")
CANT = "This one can't be opened from here."
PART = '<p class="end">This is the first part of the file.</p>'
DATA = ("JSON", "YAML", "TOML", "INI")  # here the keys carry the weight
esc = html.escape


# --- reading a file into a page ---

def kind(token, data):
    """Weight for what names things, dim for what surrounds them, plain ink for the rest."""
    if token in Comment:
        return "c"
    if token in Name.Tag or token in Name.Function or token in Name.Class or token in Keyword and not data:
        return "n"
    if token in Punctuation:
        return "p"
    if token in String and not data:
        return "s"
    return ""


def line(n, plain, spans):
    """One numbered line. If it wraps, it tucks in under its own indent."""
    inset = min(len(plain) - len(plain.lstrip(" ")), 24) + 2
    return '<span class="l" data-n="%d" style="--in:%dch">%s</span>' % (n, inset, "".join(spans))


def lines(text, lexer):
    """Yield one finished line of HTML at a time, so the first screen needn't wait for the last."""
    data = bool(lexer) and lexer.name in DATA
    pieces = lexer.get_tokens(text[:STYLED_MAX]) if lexer else []
    rest = text[STYLED_MAX:] if lexer else text
    n, plain, spans = 1, "", []
    for token, value in itertools.chain(pieces, [(None, rest)]):
        cls = kind(token, data) if token else ""
        for i, piece in enumerate(value.split("\n")):
            if i:
                yield line(n, plain, spans)
                n, plain, spans = n + 1, "", []
            if piece:
                plain += piece
                spans.append('<span class="%s">%s</span>' % (cls, esc(piece)) if cls else esc(piece))
    if spans:
        yield line(n, plain, spans)


def fence(code, lang, _attrs):
    try:
        lexer = get_lexer_by_name(lang, stripnl=False) if lang else None
    except ClassNotFound:
        lexer = None
    if not lexer:
        return ""
    data = lexer.name in DATA
    out = []
    for token, value in lexer.get_tokens(code):
        cls = kind(token, data)
        out.append('<span class="%s">%s</span>' % (cls, esc(value)) if cls else esc(value))
    return "".join(out)


def markdown(text):
    md = MarkdownIt("commonmark", {"html": False, "highlight": fence}).enable(["table", "strikethrough"])
    front = re.match(r"---\n(.*?)\n---\n", text, re.S)
    head = "<pre>%s</pre>" % esc(front[1]) if front else ""
    body = text[front.end():] if front else text
    return head + md.render(re.sub(r"^<!--.*?-->[ \t]*\n", "", body, flags=re.S | re.M))


def decode(raw, cut):
    """The text of a file, or None when it's really binary."""
    if b"\0" in raw[:8192]:
        return None
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        if cut and e.start > len(raw) - 4:
            return raw[:e.start].decode("utf-8-sig")
    text = raw.decode("latin-1")
    return None if re.search(r"[\x01-\x08\x0e-\x1a\x7f-\x9f]", text[:8192]) else text


@functools.lru_cache(maxsize=64)
def lexer_named(name):
    """Finding a language is slow the first time, so it's remembered."""
    try:
        return get_lexer_for_filename(name, stripnl=False, ensurenl=False)
    except ClassNotFound:
        return None


def lexer_for(name, text):
    lexer = lexer_named("a" + Path(name).suffix.lower() if Path(name).suffix else name)
    shebang = None if lexer else re.match(r"#!.*?\b(python|bash|sh|zsh|node|ruby|perl)\d*\b", text)
    return get_lexer_by_name(shebang[1], stripnl=False, ensurenl=False) if shebang else lexer


def card(info, name, note=""):
    if info is None:
        return '<div class="middle card"><h1>%s</h1><p>%s</p></div>' % (esc(name), esc(note or CANT))
    bits = [Gio.content_type_get_description(info.get_content_type() or "application/octet-stream")]
    if info.get_file_type() != Gio.FileType.DIRECTORY:
        bits.append(GLib.format_size(info.get_size()))
    when = info.get_modification_date_time()
    if when:
        bits.append(when.to_local().format("%-e %B %Y"))
    note = "<p>%s</p>" % esc(note) if note else ""
    return '<div class="middle card"><h1>%s</h1><p class="quiet">%s</p>%s</div>' % (
        esc(name), esc(" · ".join(bits)), note)


def pdf_page(path, n):
    """One page as a picture, drawn at twice its size on screen so the type stays sharp."""
    jpg = subprocess.run(["pdftocairo", "-jpeg", "-jpegopt", "quality=90", "-singlefile", "-f", str(n), "-l", str(n),
                          "-scale-to-x", "1560", "-scale-to-y", "-1", path, "-"], capture_output=True, timeout=15).stdout
    return '<img src="data:image/jpeg;base64,%s" alt="%s">' % (base64.b64encode(jpg).decode(), esc(CANT)) if jpg else ""


def pdf(path):
    """The first page, and the pages after it one at a time."""
    said = subprocess.run(["pdfinfo", path], capture_output=True, text=True, errors="replace", timeout=5).stdout
    count = re.search(r"^Pages:\s+(\d+)", said, re.M)
    first = pdf_page(path, 1) if count else ""
    if not first:
        return None, None
    count = int(count[1])
    rest = itertools.chain((pdf_page(path, n) for n in range(2, min(count, PDF_PAGES) + 1)),
                           [PART] if count > PDF_PAGES else [])
    return '<main class="pdf">%s</main>' % first, rest


def read(gfile):
    """A file as (title, first page, what follows).

    What follows is None, more lines of code, the whole of a long Markdown file, or more PDF pages.
    """
    name = gfile.get_basename() or gfile.get_uri()
    try:
        info = gfile.query_info("standard::*,time::modified", Gio.FileQueryInfoFlags.NONE, None)
        name, mime = info.get_display_name(), info.get_content_type() or ""
        if info.get_file_type() == Gio.FileType.DIRECTORY and gfile.get_path():
            page, rest = formats.folder(gfile.get_path())
            return name, page or card(info, name, "" if os.listdir(gfile.get_path()) else "Nothing in here yet."), rest
        if info.get_file_type() != Gio.FileType.REGULAR:
            return name, card(info, name), None
        if info.get_size() == 0:
            return name, card(info, name, "Nothing in here yet."), None
        path = gfile.get_path()
        if path and not Gio.content_type_is_a(mime, "application/zip"):
            with open(path, "rb") as f:
                if f.read(4) == b"PK\3\4":  # a zip under another name
                    mime = "application/zip"
        if mime in IMAGES:
            if not path or not GdkPixbuf.Pixbuf.get_file_info(path)[0]:
                return name, card(info, name, CANT), None
            return name, '<div class="middle"><img src="%s" alt="%s"></div>' % (esc(gfile.get_uri()), esc(CANT)), None
        if mime == "application/pdf":
            page, rest = pdf(path) if path else (None, None)
            return name, page or card(info, name, CANT), rest
        if mime in formats.READERS and path:
            page, rest = formats.READERS[mime](path)
            return name, page or card(info, name), rest
        stream = gfile.read(None)
        raw = stream.read_bytes(TEXT_MAX + 1, None).get_data()
        stream.close(None)
    except (GLib.Error, subprocess.SubprocessError, OSError):
        return name, card(None, name), None
    except formats.BROKEN:
        return name, card(info, name, CANT), None
    cut = len(raw) > TEXT_MAX
    text = decode(raw[:TEXT_MAX], cut)
    if text is None:
        return name, card(info, name), None
    text = text.replace("\r\n", "\n")
    end = PART if cut else ""
    if mime == "text/markdown" or name.lower().endswith((".md", ".markdown")):
        if len(text) <= FIRST_MD:
            return name, '<main class="md">%s</main>' % markdown(text), None
        first = text[:text.rfind("\n\n", 0, FIRST_MD) + 1 or FIRST_MD]
        return name, '<main class="md">%s</main>' % markdown(first), lambda: markdown(text) + end
    lexer = lexer_for(name, text)
    source = lines(text, lexer)
    first = "".join(itertools.islice(source, FIRST_LINES))
    return name, '<main class="code%s">%s</main>' % ("" if lexer else " text", first), (source, end)


# --- the window ---

class Preview:
    def __init__(self):
        self.bus = self.xid = self.uri = self.pending = None
        self.turn = self.quiet = 0       # turn: which file we're on, so late work for an old one is dropped
        self.last_space = self.last_move = 0.0
        self.visible = self.ready = False
        self.theme = Gio.Settings.new("org.cinnamon.desktop.interface")
        self.theme.connect("changed::gtk-theme", lambda *_: self.dress())

        settings = WebKit2.Settings(enable_javascript_markup=False, enable_dns_prefetching=False, enable_media=False,
                                    enable_webgl=False, enable_webaudio=False, enable_page_cache=False,
                                    hardware_acceleration_policy=WebKit2.HardwareAccelerationPolicy.NEVER)
        context = WebKit2.WebContext.new_ephemeral()
        context.set_cache_model(WebKit2.CacheModel.DOCUMENT_VIEWER)
        self.web = WebKit2.WebView(web_context=context, settings=settings)
        self.web.connect("context-menu", lambda *_: True)
        self.web.connect("decide-policy", self.stay)
        self.web.connect("load-changed", self.loaded)
        self.web.connect("web-process-terminated", lambda *_: (self.close(), self.start()))

        self.win = Gtk.Window(type_hint=Gdk.WindowTypeHint.UTILITY, skip_taskbar_hint=True, skip_pager_hint=True,
                              accept_focus=False, focus_on_map=False)
        self.win.set_role("calm-preview")
        self.win.connect("delete-event", lambda *_: self.close() or True)
        self.win.add(self.web)
        self.web.show()
        self.win.set_default_size(860, 760)
        self.win.realize()
        self.start()

    def start(self):
        """Load the one page every file is shown on."""
        self.ready = False
        tokens = (CALM / "tokens.css").read_text()
        yrsa = re.search(r"@font-face\{font-family:'Yrsa'[^}]*\}", (CALM / "calm-fonts.css").read_text())[0]
        self.paper = {t: Gdk.RGBA() for t in ("light", "dark")}
        for t, block in (("light", tokens), ("dark", tokens[tokens.index('[data-theme="dark"] {'):])):
            self.paper[t].parse(re.search(r"--calm-bg:\s*(#\w+)", block)[1])
        csp = "default-src 'none'; img-src file: data:; style-src 'unsafe-inline'; font-src data: file:"
        self.web.load_html('<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="%s">'
                           "<style>%s\n%s\n%s</style><body>" % (
                               csp, tokens, yrsa, (HERE / "calm-preview.css").read_text()), "file:///")

    def stay(self, _web, decision, _type):
        """Links stay where they are: only our own page ever loads."""
        if self.ready:
            decision.ignore()
            return True
        return False

    def loaded(self, _web, event):
        if event != WebKit2.LoadEvent.FINISHED or self.ready:
            return
        self.ready = True
        self.dress()
        # rehearse once, unseen, so the first real preview is as quick as the next
        for name in ("py", "js", "ts", "json", "sh", "css", "html", "yaml", "toml", "xml"):
            "".join(lines("a = 1\n", lexer_named("a." + name)))
        page = markdown("# a\n\n**b** `c`\n") + "".join(lines('{"a": 1}\n', lexer_named("a.json")))
        self.js("document.body.innerHTML=%s" % json.dumps(page))
        if not self.pending:
            self.win.set_opacity(0)
            self.win.show()
            GLib.timeout_add(400, self.rehearsed)
        if self.pending:
            uri, self.pending = self.pending, None
            self.draw(uri)

    def rehearsed(self):
        if not self.visible:
            self.win.hide()
            self.js("document.body.innerHTML=''")
        self.win.set_opacity(1)
        return False

    def dress(self):
        t = "dark" if self.theme.get_string("gtk-theme") == "calm-ink" else "light"
        self.web.set_background_color(self.paper[t])
        self.js("document.documentElement.dataset.theme=%s" % json.dumps(t))

    def js(self, script, then=None):
        """Our own small edits to the page. The file's scripts are off."""
        self.web.evaluate_javascript(script + ";0", -1, "calm", None, None, (lambda *_: then()) if then else None)

    # what Nemo asks for

    def show_file(self, uri, xid, toggle):
        now = time.monotonic()
        held, self.last_space = now - self.last_space < 0.12, now
        if held:  # a held space bar is one press
            return
        if self.visible and toggle and xid == self.xid:
            self.close()
            return
        if self.visible:
            self.win.hide()
            self.visible = False
        self.xid = xid
        self.draw(uri)

    def select(self, where):
        """The selection moved. One press draws at once; a held arrow waits for where you land."""
        if not self.visible:
            return
        if "://" not in where:  # icon view gives a name, beside the file already open
            near = Gio.File.new_for_uri(self.uri).get_parent().get_child_for_display_name(where)
            if not near.query_exists(None):
                return
            where = near.get_uri()
        now = time.monotonic()
        held, self.last_move = now - self.last_move < 0.12, now
        if self.quiet:
            GLib.source_remove(self.quiet)
            self.quiet = 0
        if held:
            self.quiet = GLib.timeout_add(90, self.landed, where)
        elif where != self.uri:
            self.draw(where)

    def landed(self, uri):
        self.quiet = 0
        if self.visible and uri != self.uri:
            self.draw(uri)
        return False

    def draw(self, uri):
        self.uri = uri
        self.turn += 1
        turn = self.turn
        if not self.ready:
            self.pending = uri
            return
        gfile = Gio.File.new_for_uri(uri)
        folder = gfile.query_file_type(Gio.FileQueryInfoFlags.NONE, None) == Gio.FileType.DIRECTORY
        if folder or uri.lower().endswith(ASIDE):  # these take a moment, so they're waited for off to the side
            threading.Thread(target=lambda: GLib.idle_add(self.put, turn, gfile, *read(gfile)), daemon=True).start()
        else:
            self.put(turn, gfile, *read(gfile))

    def put(self, turn, gfile, title, page, more):
        if turn != self.turn:
            return
        self.win.set_title(title)
        base = gfile.get_parent().get_uri() + "/" if gfile.get_parent() else "file:///"
        page = '<base href="%s">%s' % (esc(base), page)
        self.js("document.body.innerHTML=%s;scrollTo(0,0)" % json.dumps(page), lambda: self.drawn(turn, more))

    def drawn(self, turn, more):
        if turn != self.turn:
            return
        if not self.visible:
            self.open()
        if more:  # once the first screen has had time to land
            GLib.timeout_add(150, self.rest, turn, more)

    def rest(self, turn, more):
        if turn == self.turn:
            if callable(more):
                threading.Thread(target=lambda: GLib.idle_add(self.whole, turn, more()), daemon=True).start()
            elif isinstance(more, tuple):
                GLib.timeout_add(20, self.fill, turn, *more)
            else:
                threading.Thread(target=self.pages, args=(turn, more), daemon=True).start()
        return False

    def pages(self, turn, more):
        for page in more:
            if turn != self.turn:
                return
            GLib.idle_add(self.add, turn, page)

    def add(self, turn, page):
        if turn == self.turn:
            self.js("document.querySelector('main').insertAdjacentHTML('beforeend',%s)" % json.dumps(page))
        return False

    def whole(self, turn, page):
        if turn == self.turn:
            self.js("document.querySelector('main').innerHTML=%s" % json.dumps(page))
        return False

    def fill(self, turn, source, end):
        """Add the rest of a long file in small helpings, leaving room for the next key press."""
        if turn != self.turn:
            return False
        batch, until, done = [], time.monotonic() + 0.012, True
        for one in source:
            batch.append(one)
            if time.monotonic() > until:
                done = False
                break
        if done:
            batch.append(end)
        if batch:
            self.add(turn, "".join(batch))
        return not done

    def open(self):
        """Centred over Nemo, above it, without taking the keyboard."""
        display = Gdk.Display.get_default()
        parent = GdkX11.X11Window.foreign_new_for_display(display, self.xid) if self.xid else None
        if parent:
            self.win.get_window().set_transient_for(parent)
            frame, area = parent.get_frame_extents(), display.get_monitor_at_window(parent).get_workarea()
            w, h = self.win.get_size()
            w, h = min(w, area.width), min(h, area.height - 40)
            self.win.resize(w, h)
            self.win.set_opacity(0)
            self.win.show()  # GTK forgets a position given while hidden, so: show it unseen, then place it
            x = min(max(frame.x + (frame.width - w) // 2, area.x), area.x + area.width - w)
            y = min(max(frame.y + (frame.height - h) // 2, area.y), area.y + area.height - h - 40)
            self.win.move(x, y)
        self.win.set_opacity(1)
        self.win.show()
        self.visible = True
        self.say(self.xid or 0)

    def close(self):
        self.turn += 1
        self.pending = None
        if self.visible:
            self.visible = False
            self.win.hide()
            self.js("document.body.innerHTML=''")
            self.say(0)

    def say(self, xid):
        if self.bus:
            self.bus.emit_signal(None, PATH, "org.calm.Preview", "Open", GLib.Variant("(u)", (xid,)))

    def asked(self, _bus, _sender, _path, _face, method, args, reply):
        reply.return_value(None)
        if method == "ShowFile":
            self.show_file(*args.unpack())
        elif method == "Select":
            self.select(*args.unpack())
        else:
            self.close()


def main():
    preview = Preview()

    def on_bus(bus, _name):
        preview.bus = bus
        for face in Gio.DBusNodeInfo.new_for_xml(FACES).interfaces:
            bus.register_object(PATH, face, preview.asked, None, None)

    Gio.bus_own_name(Gio.BusType.SESSION, NAME, Gio.BusNameOwnerFlags.NONE, on_bus, None, lambda *_: Gtk.main_quit())
    Gtk.main()


if __name__ == "__main__":
    main()
