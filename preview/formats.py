"""calm-preview's richer formats. Each reader gives (first page, more pages) for one kind of file.

Only reads, in memory: nothing is unpacked to disk, no file brings its own scripts or styles,
and every read from inside another file has a limit.
"""
import base64
import html
import io
import itertools
import posixpath
import re
import subprocess
import tarfile
import time
import zipfile
from html.parser import HTMLParser
from urllib.parse import unquote
from xml.etree import ElementTree

from gi.repository import GdkPixbuf, GLib

MEMBER_MAX = 64 * 1024 * 1024   # the most read from any one file inside another
TILES, LISTED, COUNTED = 24, 300, 20000   # pictures shown, names listed, and names looked at, in one archive
BOOK_TEXT = 60 * 1000           # how much of a book to lay out: a good long look, not the whole of it
esc = html.escape


# --- shared: pictures and other people's HTML ---

def picture(raw, wide, high):
    """A picture no larger than it needs to be, as a data address, or None when it can't be drawn."""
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


# --- archives ---

PICTURES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".bmp", ".svg", ".ico")
WORDS = (".txt", ".md", ".json", ".csv", ".log", ".xml", ".yaml", ".yml", ".toml", ".ini", ".py", ".js", ".ts",
         ".css", ".html", ".sh", ".srt", ".nfo")


def in_order(name):
    """Page 2 before page 10."""
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", name.lower())]


class Tar:
    """A tar, asked for things the way a zip is."""

    def __init__(self, path):
        self.tar = tarfile.open(path)
        self.found = {}
        for m in self.tar:
            if m.isfile():
                self.found[m.name.removeprefix("./")] = m
            if len(self.found) >= COUNTED:
                break
        self.sizes = {n: m.size for n, m in self.found.items()}

    def read(self, name):
        return self.tar.extractfile(self.found[name]).read() if self.sizes[name] <= MEMBER_MAX else None


class Zip:
    def __init__(self, file):
        self.zip = zipfile.ZipFile(file)
        self.sizes = {i.filename: i.file_size for i in self.zip.infolist()[:COUNTED] if not i.is_dir()}

    def read(self, name):
        return inside(self.zip, name)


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


def listing(sizes):
    """Every file and its size, folder by folder."""
    out, folder = [], None
    names = sorted(sizes, key=lambda n: (posixpath.dirname(n).lower(), in_order(posixpath.basename(n))))
    for name in names[:LISTED]:
        if posixpath.dirname(name) != folder:
            folder = posixpath.dirname(name)
            out.append('<tr><th colspan="2">%s</th></tr>' % esc(folder) if folder else "")
        out.append('<tr><td>%s</td><td>%s</td></tr>' % (esc(posixpath.basename(name)), GLib.format_size(sizes[name])))
    more = len(names) - LISTED
    return '<table class="files">%s</table>%s' % (
        "".join(out), '<p class="end">And %s more.</p>' % f"{more:,}" if more > 0 else "")


def count(sizes):
    n = len(sizes)
    return "%s · %s when opened" % ("1 file" if n == 1 else f"{n:,} files", GLib.format_size(sum(sizes.values())))


def archive(path, box=None):
    """A contact sheet of what can be seen, then the list of everything."""
    try:
        box = box or Zip(path)
    except zipfile.BadZipFile:
        box = Tar(path)
    if not box.sizes:
        return None, None
    names = sorted(box.sizes, key=in_order)
    ends = {n: posixpath.splitext(n.lower())[1] for n in names}
    seen = [n for n in names if ends[n] in PICTURES + (".pdf", ".epub", ".cbz")] or [n for n in names if ends[n] in WORDS]
    seen = [n for n in seen if not n.startswith("__MACOSX/")][:TILES]
    tiles = ((n, face(n, lambda: box.read(n))) for n in seen)
    sheet, until = "", time.monotonic() + 0.1
    for n, look in tiles:  # as many as are ready at once; the rest follow
        sheet += tile(n, look) if look else ""
        if time.monotonic() > until:
            break
    page = '<main class="box"><header><h1>%s</h1><p class="quiet">%s</p></header>%s</main>' % (
        esc(posixpath.basename(path)), count(box.sizes), sheet)
    return page, itertools.chain((tile(n, look) for n, look in tiles if look), (listing(box.sizes) for _ in "1" if len(names) > 1 or not seen))


# --- which reader for which file ---

READERS = {"application/epub+zip": book, "application/zip": archive, "application/x-compressed-tar": archive,
           "application/x-tar": archive, "application/x-xz-compressed-tar": archive,
           "application/x-bzip-compressed-tar": archive, "application/vnd.comicbook+zip": archive,
           "application/x-xpinstall": archive}
BROKEN = (zipfile.BadZipFile, tarfile.TarError, ElementTree.ParseError, StopIteration, ValueError, KeyError, EOFError)
