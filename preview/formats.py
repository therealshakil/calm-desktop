"""calm-preview's richer formats. Each reader gives (first page, more pages) for one kind of file.

Only reads, in memory: nothing is unpacked to disk, no file brings its own scripts or styles,
and every read from inside another file has a limit.
"""
import base64
import collections
import concurrent.futures
import email
import email.policy
import functools
import html
import io
import itertools
import os
import posixpath
import re
import subprocess
import tarfile
import threading
import time
import unicodedata
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree

from gi.repository import GdkPixbuf, GLib, Pango

MEMBER_MAX = 64 * 1024 * 1024   # the most read from any one file inside another
TILES, LISTED, COUNTED = 24, 300, 20000   # pictures shown, names listed, and names looked at, in one archive or folder
BOOK_TEXT = 60 * 1000           # how much of a book to lay out: a good long look, not the whole of it
READY = {"png": b"\x89PNG\r\n", "jpeg": b"\xff\xd8\xff"}
esc = html.escape


# --- shared: pictures and other people's HTML ---

def picture(raw, wide, high):
    """A picture no larger than it needs to be, as a data address, or None when it can't be drawn."""
    ready = next((k for k, mark in READY.items() if raw.startswith(mark)), None)
    if ready and len(raw) < 2_000_000 and wide >= 1000:  # shown large anyway, so as it is: far quicker than redrawing
        return "data:image/%s;base64,%s" % (ready, base64.b64encode(raw).decode())
    loader = GdkPixbuf.PixbufLoader()

    def shrink(_loader, w, h):
        scale = min(wide / max(w, 1), high / max(h, 1), 1)
        loader.set_size(max(1, int(w * scale)), max(1, int(h * scale)))
    loader.connect("size-prepared", shrink)
    try:
        loader.write(raw)
        loader.close()
        pix = loader.get_pixbuf().apply_embedded_orientation()
        clear = pix.get_has_alpha()
        ok, out = pix.save_to_bufferv("png" if clear else "jpeg", [] if clear else ["quality"], [] if clear else ["88"])
    except (GLib.Error, AttributeError):
        try:
            loader.close()
        except GLib.Error:
            pass
        return None
    return "data:image/%s;base64,%s" % ("png" if clear else "jpeg", base64.b64encode(out).decode()) if ok else None


class Clean(HTMLParser):
    """Someone else's HTML with only its words, plain structure and pictures kept."""
    KEEP = set("p div h1 h2 h3 h4 h5 h6 ul ol li dl dt dd em strong b i u s sup sub blockquote pre code "
               "table thead tbody tr th td ruby rt rp br hr".split())
    DROP = {"script", "style", "head", "title", "svg", "math", "template", "noscript"}
    VOID = {"br", "hr", "img", "image", "meta", "link", "input", "col", "wbr", "area", "base", "source"}

    def __init__(self, find, flat=False):
        super().__init__()
        self.find, self.flat = find, flat   # find: a picture's address to something we can draw; flat: tables are only layout
        self.out, self.skipping, self.depth, self.words = [], None, 0, 0

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if self.skipping:
            self.depth += tag == self.skipping
        elif tag in ("img", "image"):
            src = self.find(a.get("src") or a.get("xlink:href") or a.get("href") or "")
            if src:
                width = ' width="%s"' % a["width"] if a.get("width", "").isdigit() else ""
                self.out.append('<img src="%s"%s alt="">' % (src, width))
        elif tag not in self.VOID and (tag in self.DROP and tag != "svg"
                                       or re.search(r"display\s*:\s*none", a.get("style", ""))):
            self.skipping, self.depth = tag, 1
        elif self.name(tag):
            ways = ' dir="%s"' % a["dir"].lower() if a.get("dir", "").lower() in ("rtl", "ltr", "auto") else ""
            self.out.append("<%s%s>" % (self.name(tag), ways))

    def handle_endtag(self, tag):
        if self.skipping:
            self.depth -= tag == self.skipping
            if not self.depth:
                self.skipping = None
        elif self.name(tag) and tag not in self.VOID:
            self.out.append("</%s>" % self.name(tag))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.VOID:
            self.handle_endtag(tag)

    def handle_data(self, data):
        if not self.skipping:
            self.words += len(data.strip())
            self.out.append(esc(data))

    def name(self, tag):
        if self.flat and tag in ("table", "thead", "tbody", "tr", "th", "td"):
            return "div" if tag in ("tr", "td", "th") else ""
        return tag if tag in self.KEEP else ""


def clean(text, find=lambda src: None, flat=False):
    """(tidy HTML, how many letters it holds)"""
    c = Clean(find, flat)
    c.feed(text)
    c.close()
    return "".join(c.out), c.words


def inside(archive, name, limit=MEMBER_MAX):
    """One file from inside a zip, or None when it's missing, locked or too large."""
    try:
        info = archive.getinfo(name)
        return archive.read(info) if info.file_size <= limit and not info.flag_bits & 1 else None
    except (KeyError, RuntimeError, OSError, NotImplementedError, zipfile.BadZipFile, zipfile.zlib.error):
        return None


# --- e-books ---

class Book:
    """An EPUB: what it's called, its cover, and its chapters in reading order."""

    def __init__(self, file):
        self.zip = zipfile.ZipFile(file)
        where = re.search(rb'full-path\s*=\s*["\']([^"\']+)', inside(self.zip, "META-INF/container.xml") or b"")
        opf = where[1].decode() if where else next(n for n in self.zip.namelist() if n.endswith(".opf"))
        self.home = posixpath.dirname(opf)
        root = ElementTree.fromstring(inside(self.zip, opf) or b"")
        self.items, self.facts, cover, order = {}, {}, "", []
        for e in root.iter():
            tag = e.tag.rsplit("}", 1)[-1] if isinstance(e.tag, str) else ""
            if tag == "item":
                self.items[e.get("id")] = e
                if "cover-image" in (e.get("properties") or ""):
                    cover = e.get("href", "")
            elif tag == "itemref":
                order.append(e.get("idref"))
            elif tag == "meta" and e.get("name") == "cover":
                self.facts["cover"] = e.get("content", "")
            elif tag in ("title", "creator", "publisher", "date", "description") and (e.text or "").strip():
                self.facts.setdefault(tag, []).append(e.text.strip())
        named = self.items.get(self.facts.get("cover"))
        self.cover_at = cover or (named.get("href", "") if named is not None else "")
        self.chapters = [self.items[i].get("href", "") for i in order if i in self.items]

    def path(self, href, beside=""):
        return posixpath.normpath(posixpath.join(self.home, beside, unquote(href.split("#")[0])))

    def cover(self, wide, high):
        """The cover it names, or else the first picture near the front."""
        self.front = self.path(self.cover_at) if self.cover_at else None
        found = picture(inside(self.zip, self.front) or b"", wide, high) if self.front else None
        for href in self.chapters[:3] if not found else []:
            page = (inside(self.zip, self.path(href)) or b"").decode("utf-8", "replace")
            for src in re.findall(r'<(?:img|image)\b[^>]*?(?:src|href)\s*=\s*["\']([^"\']+)', page)[:1]:
                found = found or picture(inside(self.zip, self.path(src, posixpath.dirname(href))) or b"", wide, high)
        return found

    def text(self):
        """Chapter after chapter, until there's been a good long look."""
        seen = 0
        for n, href in enumerate(self.chapters):
            raw = inside(self.zip, self.path(href), 4 * 1024 * 1024)
            if raw is None:
                continue

            def find(src, beside=posixpath.dirname(href)):
                at = self.path(src, beside)
                return picture(inside(self.zip, at) or b"", 1200, 1200) if at != self.front else None
            page, words = clean(raw.decode("utf-8", "replace"), find)
            if words < 40 and (n < 2 or "<img" not in page):  # the cover again, or an empty leaf
                continue
            yield "<section>%s</section>" % page
            seen += words + 1500 * page.count("<img")
            if seen > BOOK_TEXT and n + 1 < len(self.chapters):
                yield '<p class="end">This is the first part of the book.</p>'
                return


def book(path):
    b = Book(path)
    first = lambda k: b.facts.get(k, [""])[0]
    cover = b.cover(520, 780)
    about = " · ".join(x for x in (first("publisher"), first("date")[:4]) if x)
    blurb = clean(html.unescape(first("description")))[0] if first("description") else ""
    page = '<main class="md book"><header>%s<div><h1>%s</h1><p>%s</p><p class="quiet">%s</p>%s</div></header></main>' % (
        '<img src="%s" alt="">' % cover if cover else "", esc(first("title") or posixpath.basename(path).removesuffix(".epub")),
        esc(", ".join(b.facts.get("creator", []))), esc(about), '<div class="blurb">%s</div>' % blurb if blurb else "")
    return page, b.text()


# --- archives and folders ---

PICTURES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".bmp", ".svg", ".ico")
WORDS = (".txt", ".md", ".json", ".csv", ".log", ".xml", ".yaml", ".yml", ".toml", ".ini", ".py", ".js", ".ts",
         ".css", ".html", ".sh", ".srt", ".nfo")


def in_order(name):
    """Page 2 before page 10."""
    return [int(x) if x.isdecimal() else x for x in re.split(r"(\d+)", name.lower())]


class Tar:
    """A tar, asked for things the way a zip is."""

    def __init__(self, path):
        self.tar, self.one = tarfile.open(path), threading.Lock()   # a tar has one reading place, so one reader at a time
        self.found = {}
        for m in self.tar:
            if m.isfile():
                self.found[m.name.removeprefix("./")] = m
            if len(self.found) >= COUNTED:
                break
        self.sizes = {n: m.size for n, m in self.found.items()}

    def read(self, name):
        with self.one:
            return self.tar.extractfile(self.found[name]).read() if self.sizes[name] <= MEMBER_MAX else None


class Zip:
    def __init__(self, file):
        self.zip = zipfile.ZipFile(file)
        self.sizes = {i.filename: i.file_size for i in self.zip.infolist()[:COUNTED] if not i.is_dir()}

    def read(self, name):
        return inside(self.zip, name)


class Folder:
    """A folder, asked for things the way a zip is. Nearest files come first, and hidden ones stay hidden."""

    def __init__(self, path):
        self.path, self.sizes, self.more = path, {}, False
        waiting, until = collections.deque([""]), time.monotonic() + 0.3
        while waiting and not self.more:
            at = waiting.popleft()
            try:
                with os.scandir(os.path.join(path, at)) as found:
                    near = [e for e in itertools.islice(found, COUNTED) if not e.name.startswith(".")]
                for e in sorted(near, key=lambda e: in_order(e.name)):
                    if e.is_dir(follow_symlinks=False):
                        waiting.append(at + e.name + "/")
                    elif e.is_file():
                        self.sizes[at + e.name] = e.stat().st_size
            except OSError:
                if not at:  # the folder itself is closed to us; one inside it is only passed over
                    raise
            self.more = len(self.sizes) >= COUNTED or bool(waiting) and time.monotonic() > until

    def read(self, name):
        if self.sizes[name] > MEMBER_MAX:
            return None
        with open(os.path.join(self.path, name), "rb") as f:
            return f.read(MEMBER_MAX)


def face(name, read):
    """What a file looks like from the outside: itself, its cover, its first page, or a small paper of its words."""
    end = posixpath.splitext(name.lower())[1]
    try:
        if end in PICTURES:
            src = picture(read() or b"", 500, 500)
        elif end == ".pdf":
            src = picture(subprocess.run(["pdftocairo", "-jpeg", "-singlefile", "-f", "1", "-l", "1", "-scale-to", "600", "-", "-"],
                                         input=read() or b"", capture_output=True, timeout=10).stdout, 500, 500)
        elif end == ".epub":
            src = Book(io.BytesIO(read() or b"")).cover(500, 500)
        elif end == ".cbz":
            comic = Zip(io.BytesIO(read() or b""))
            pages = sorted((n for n in comic.sizes if n.lower().endswith(PICTURES)), key=in_order)
            src = picture(comic.read(pages[0]) or b"", 500, 500) if pages else None
        elif end in WORDS:
            text = (read() or b"")[:1500].decode("utf-8", "replace")
            return '<div class="paper">%s</div>' % esc(text) if text.strip() and "\0" not in text else ""
        else:
            return ""
    except (*BROKEN, OSError, subprocess.SubprocessError):
        return ""
    return '<img src="%s" alt="">' % src if src else ""


def tile(name, look):
    return '<figure>%s<figcaption>%s</figcaption></figure>' % (look, esc(posixpath.basename(name)))


def tiles(box, names):
    """A tile for each, in order, four drawn at a time. None, once, means the first screen has waited long enough."""
    pool, left, going = concurrent.futures.ThreadPoolExecutor(4), iter(names), collections.deque()
    until = time.monotonic() + 0.1
    while True:
        for n in itertools.islice(left, 4 - len(going)):  # only four ahead, so little is wasted if you move on
            going.append((n, pool.submit(face, n, functools.partial(box.read, n))))
        if not going:
            return
        n, job = going.popleft()
        if until and not concurrent.futures.wait([job], max(0, until - time.monotonic())).done:
            until = None
            yield None
        if job.result():
            yield tile(n, job.result())


def listing(sizes, many=False):
    """Every file and its size, folder by folder."""
    out, folder = [], None
    names = sorted(sizes, key=lambda n: (posixpath.dirname(n).lower(), in_order(posixpath.basename(n))))
    for name in names[:LISTED]:
        if posixpath.dirname(name) != folder:
            folder = posixpath.dirname(name)
            out.append('<tr><th colspan="2">%s</th></tr>' % esc(folder) if folder else "")
        out.append('<tr><td>%s</td><td>%s</td></tr>' % (esc(posixpath.basename(name)), GLib.format_size(sizes[name])))
    more = "many" if many else f"{len(names) - LISTED:,}" if len(names) > LISTED else ""
    return '<table class="files">%s</table>%s' % (
        "".join(out), '<p class="end">And %s more.</p>' % more if more else "")


def count(box):
    n, size = len(box.sizes), GLib.format_size(sum(box.sizes.values()))
    files = "1 file" if n == 1 else f"{n:,} files"
    if isinstance(box, Folder):
        return "More than " + files if box.more else "%s · %s" % (files, size)
    return "%s · %s when opened" % (files, size)


def archive(path, box=None):
    """A contact sheet of what can be seen, then the list of everything."""
    try:
        box = box or Zip(path)
    except zipfile.BadZipFile:
        box = Tar(path)
    if not box.sizes:
        return None, None
    names = list(box.sizes) if isinstance(box, Folder) else sorted(box.sizes, key=in_order)
    ends = {n: posixpath.splitext(n.lower())[1] for n in names}
    seen = [n for n in names if ends[n] in PICTURES + (".pdf", ".epub", ".cbz")] or [n for n in names if ends[n] in WORDS]
    seen = [n for n in seen if not n.startswith("__MACOSX/")][:TILES]
    looks = tiles(box, seen)
    sheet = "".join(iter(lambda: next(looks, None), None))  # as many as are ready at once; the rest follow
    page = '<main class="box"><header><h1>%s</h1><p class="quiet">%s</p></header>%s</main>' % (
        esc(posixpath.basename(path) or path), count(box), sheet)
    many = isinstance(box, Folder) and box.more
    return page, itertools.chain(looks, (listing(box.sizes, many) for _ in "1" if len(names) > 1 or not seen))


def folder(path):
    return archive(path, Folder(path))


# --- email ---

def letter(path):
    """Who, when, what about, then the message with the pictures it carries. Nothing is fetched."""
    with open(path, "rb") as f:
        mail = email.message_from_binary_file(f, policy=email.policy.default)
    parts = {(p["Content-ID"] or "").strip().strip("<>"): p for p in mail.walk() if p["Content-ID"]}
    used = set()

    def find(src):
        name = unquote(src.removeprefix("cid:"))
        if not src.startswith("cid:") or name not in parts:
            return None
        used.add(name)
        return picture(parts[name].get_payload(decode=True) or b"", 1200, 1600)

    body = mail.get_body(("html", "plain"))
    text = body.get_content() if body else ""
    if body and body.get_content_type() == "text/html":
        text = clean(text, find, flat=True)[0]
    else:
        text = '<div class="plain">%s</div>' % esc(text)
    when = mail["Date"].datetime.strftime("%-d %B %Y, %H:%M") if mail["Date"] and mail["Date"].datetime else ""
    rows = "".join('<p><span class="quiet">%s</span> %s</p>' % (k, esc(str(mail[k]))) for k in ("From", "To", "Cc") if mail[k])
    tiles = ""
    for p in mail.walk():
        name = p.get_filename()
        if name and (p["Content-ID"] or "").strip().strip("<>") not in used:
            tiles += tile(name, face(name, lambda: p.get_payload(decode=True)))
    page = '<main class="md letter"><header><h1>%s</h1>%s<p class="quiet">%s</p></header>%s%s</main>' % (
        esc(str(mail["Subject"] or "No subject")), rows, when, text, '<div class="box">%s</div>' % tiles if tiles else "")
    return page, None


# --- fonts ---

LATIN = "ABCDEFGHIJKLMNOPQRSTUVWXYZ abcdefghijklmnopqrstuvwxyz 0123456789 &?!@%()"
FOX = "The quick brown fox jumps over the lazy dog."
turns = itertools.count()


def font(path):
    """The font showing itself: two big letters, a line at several sizes, then its characters."""
    said = subprocess.run(["fc-scan", "--format", "%{family[0]}\n%{style[0]}\n%{lang}\n%{charset}\n", path],
                          capture_output=True, text=True, errors="replace", timeout=5).stdout.split("\n")
    if len(said) < 4 or not said[3]:
        return None, None
    family, style, langs, ranges = said[:4]
    has = set()
    for r in ranges.split():
        a, _, b = r.partition("-")
        has.update(range(int(a, 16), int(b or a, 16) + 1))
    letters = [chr(c) for c in sorted(has) if unicodedata.category(chr(c))[0] in "LNPS"]
    line = FOX if all(ord(c) in has for c in FOX) else ""
    langs = langs.split("|")
    for lang in [x for x in ("ja", "ko", "zh-cn", "zh-tw") if x in langs] or (langs if len(langs) < 40 or not line else []):
        # made for one script, so let it speak that
        own = Pango.Language.from_string(lang).get_sample_string()
        if any(ord(c) > 0x2ff and c.isalpha() for c in own) and all(ord(c) in has or c.isspace() for c in own):
            line = own
            break
    line = line or "".join([c for c in letters if ord(c) >= 0x1f400][:16] or [c for c in letters if not c.isascii()][:24] or letters[:24])
    big = "Aa" if line == FOX else "".join(c for c in line if unicodedata.category(c)[0] in "LNS")[:2]
    basic = "".join("<p>%s</p>" % esc(p) for p in LATIN.split(" ")) if all(ord(c) in has or c == " " for c in LATIN) else ""
    name = "shown%d" % next(turns)
    page = ('<main class="font"><style>@font-face{font-family:%s;src:url("%s")}.font .its{font-family:%s}</style>'
            '<h1>%s</h1><p class="quiet">%s · %s characters</p><div class="its huge">%s</div>%s'
            '<div class="its basic">%s</div><div class="its glyphs">%s</div></main>') % (
        name, esc(Path(path).as_uri()), name, esc(family), esc(style), f"{len(letters):,}", esc(big),
        "".join('<p class="its" dir="auto" style="font-size:%dpx">%s</p>' % (px, esc(line)) for px in (42, 28, 19, 14)),
        basic, "".join("<span>%s</span>" % esc(c) for c in letters[:240]))
    return page, None


# --- packages and torrents ---

def package(path):
    """A .deb: what it is, then its icon and what it would put where."""
    said = subprocess.run(["dpkg-deb", "-f", path, "Package", "Version", "Installed-Size", "Maintainer", "Description"],
                          capture_output=True, text=True, errors="replace", timeout=5).stdout
    facts = dict(re.findall(r"^([\w-]+): (.*(?:\n .*)*)", said, re.M))
    if "Package" not in facts:
        return None, None
    short, _, long = facts.get("Description", "").partition("\n")
    long = re.sub(r"\n (?! *[-*.])", " ", "\n" + long).replace("\n .", "\n\n").strip()
    size = facts.get("Installed-Size", "")
    about = " · ".join(x for x in ("Version " + facts.get("Version", "?"),
                                   GLib.format_size(int(size) * 1000) + " installed" if size.isdigit() else "") if x)
    page = ('<main class="box app"><header><h1>%s</h1><p class="quiet">%s</p><p>%s</p><p class="quiet">%s</p></header></main>'
            % (esc(facts["Package"]), esc(about), esc(short), esc(long)))
    return page, contents(path)


def shown(icon):
    src = picture(icon, 256, 256)
    return '<img class="icon" src="%s" alt="">' % src if src else ""


def contents(path):
    """One pass through a package, keeping the names and its largest icon."""
    run = subprocess.Popen(["dpkg-deb", "--fsys-tarfile", path], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    sizes, best, icon = {}, 0, None
    try:
        with tarfile.open(fileobj=run.stdout, mode="r|") as tar:
            for m in tar:
                if not m.isfile() or len(sizes) >= COUNTED:
                    continue
                sizes[m.name.removeprefix("./")] = m.size
                at = re.search(r"/(?:icons/.*?(\d+)x\d+.*/apps|(pixmaps))/[^/]+\.png$", m.name)
                if at and best < 128 and int(at[1] or 48) > best and m.size < 2_000_000:
                    best, icon = int(at[1] or 48), tar.extractfile(m).read()
                    if best >= 128:  # large enough to show now, without waiting for the rest
                        yield shown(icon)
    except (tarfile.TarError, OSError):
        pass
    finally:
        run.kill()
        run.wait()
    if icon and best < 128:
        yield shown(icon)
    yield listing(sizes) if sizes else ""


def bencoded(raw, at=0):
    """One value from a torrent, and where the next begins."""
    c = raw[at:at + 1]
    if c == b"i":
        end = raw.index(b"e", at)
        return int(raw[at + 1:end]), end + 1
    if c in (b"l", b"d"):
        got, at = [], at + 1
        while raw[at:at + 1] != b"e":
            one, at = bencoded(raw, at)
            got.append(one)
        return (got if c == b"l" else dict(zip(got[::2], got[1::2]))), at + 1
    colon = raw.index(b":", at)
    end = colon + 1 + int(raw[at:colon])
    return raw[colon + 1:end], end


def torrent(path):
    """What a torrent would bring. The files themselves aren't here."""
    with open(path, "rb") as f:
        info = bencoded(f.read(16 * 1024 * 1024))[0][b"info"]
    words = lambda b: b.decode("utf-8", "replace")
    name = words(info[b"name"])
    sizes = {"/".join(map(words, f[b"path"])): f[b"length"] for f in info.get(b"files", [])} or {name: info[b"length"]}
    n = len(sizes)
    page = '<main class="box"><header><h1>%s</h1><p class="quiet">A torrent for %s · %s</p></header>%s</main>' % (
        esc(name), "1 file" if n == 1 else f"{n:,} files", GLib.format_size(sum(sizes.values())), listing(sizes))
    return page, None


# --- which reader for which file ---

READERS = {"application/epub+zip": book, "application/zip": archive, "application/x-compressed-tar": archive,
           "application/x-tar": archive, "application/x-xz-compressed-tar": archive,
           "application/x-bzip-compressed-tar": archive, "application/vnd.comicbook+zip": archive,
           "application/x-xpinstall": archive, "message/rfc822": letter,
           "application/vnd.debian.binary-package": package, "application/x-deb": package,
           "application/x-bittorrent": torrent,
           **dict.fromkeys(("font/ttf", "font/otf", "font/woff", "font/woff2", "font/collection"), font)}
BROKEN = (zipfile.BadZipFile, tarfile.TarError, ElementTree.ParseError, StopIteration, ValueError, KeyError, EOFError,
          AttributeError, LookupError, TypeError, RecursionError)
