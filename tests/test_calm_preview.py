"""calm-preview: what a file becomes. Run: python3 -m unittest discover -s tests"""
import base64
import importlib.util
import io
import os
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("calm_preview", HERE / "preview/calm-preview.py")
cp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cp)


class Read(unittest.TestCase):
    def page(self, name, raw):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / name
            path.write_bytes(raw)
            _, page, more = cp.read(cp.Gio.File.new_for_path(str(path)))
            if callable(more):
                return page, more()
            if isinstance(more, tuple):
                return page, "".join(more[0]) + more[1]
            return page, "".join(more) if more else ""

    def zipped(self, **files):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            for name, raw in files.items():
                z.writestr(name.replace("__", "/").replace("_", "."), raw)
        return out.getvalue()

    def test_a_book_opens_at_its_first_words_without_its_scripts(self):
        opf = """<package xmlns="x"><metadata><title>A &amp; B</title></metadata><manifest>
            <item id="a" href="a.xhtml"/><item id="gone" href="no.xhtml"/></manifest>
            <spine><itemref idref="lost"/><itemref idref="gone"/><itemref idref="a"/></spine></package>"""
        words = "<p>%s</p><script>x()</script><p onclick='x()' style='display:none'>unseen</p>" % ("Once upon a time. " * 9)
        page, rest = self.page("a.epub", self.zipped(mimetype="application/epub+zip", b_opf=opf, a_xhtml=words))
        self.assertIn("A &amp; B", page)
        self.assertIn("<p>Once upon a time.", rest)
        for bad in ("script", "onclick", "unseen"):
            self.assertNotIn(bad, rest)

    def test_code_keeps_every_line_in_order(self):
        page, rest = self.page("a.py", b"".join(b"x = %d\n" % i for i in range(500)))
        numbers = cp.re.findall(r'data-n="(\d+)"', page + rest)
        self.assertEqual(numbers, [str(n) for n in range(1, 501)])
        self.assertEqual(page.count('class="l"'), cp.FIRST_LINES)

    def test_a_file_cannot_bring_its_own_html(self):
        for name in ("a.md", "a.html", "a.txt", "a.json"):
            page, rest = self.page(name, b"<script>x()</script>\n<img src=x onerror=x()>\n")
            self.assertNotIn("<script", page + rest)
            self.assertNotIn("<img", page + rest)

    def test_an_archive_lists_everything_and_shows_what_it_can(self):
        dot = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
        raw = self.zipped(p10_png=dot, p2_png=dot, sub__a_b=b"\0\1", bad_pdf=b"no", evil_cbz=b"PK")
        for name in ("a.zip", "a.zip.1", "a.pdf"):
            page, rest = self.page(name, raw)
            self.assertEqual((page + rest).count("<img"), 2)
            self.assertLess((page + rest).index("p2.png"), (page + rest).index("p10.png"))
            for part in ("5 files", "<th colspan=\"2\">sub</th>", "<td>a.b</td>", "<td>bad.pdf</td>"):
                self.assertIn(part, page + rest)

    def test_a_folder_opens_like_an_archive(self):
        dot = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
        with tempfile.TemporaryDirectory() as d:
            top = Path(d) / "trip"
            (top / "a/deep").mkdir(parents=True)
            for name, raw in (("p10.png", dot), ("p2.png", dot), ("a/p1.png", dot), ("a/deep/x\u00b2.b", b"\0"), (".hid.png", dot)):
                (top / name).write_bytes(raw)
            (top / "a/round").symlink_to(top)
            (top / "gone.png").symlink_to("/nowhere")
            os.mkfifo(top / "pipe.txt")
            title, page, more = cp.read(cp.Gio.File.new_for_path(str(top)))
            whole = page + "".join(more)
        self.assertEqual(title, "trip")
        self.assertEqual(whole.count("<img"), 3)
        self.assertLess(whole.index("p2.png"), whole.index("p10.png"))
        self.assertLess(whole.index("p10.png"), whole.index("p1.png"))
        for part in ("4 files", "<th colspan=\"2\">a/deep</th>", "<td>x\u00b2.b</td>"):
            self.assertIn(part, whole)
        for part in ("hid", "round", "gone", "pipe"):
            self.assertNotIn(part, whole)

    def test_a_folder_too_big_to_count_says_so(self):
        most, cp.formats.COUNTED = cp.formats.COUNTED, 2
        try:
            with tempfile.TemporaryDirectory() as d:
                for n in "abc":
                    (Path(d) / n).write_bytes(b"x")
                _, page, more = cp.read(cp.Gio.File.new_for_path(d))
                self.assertIn("More than 2 files", page)
                self.assertIn("And many more.", "".join(more))
        finally:
            cp.formats.COUNTED = most

    def test_a_slow_picture_does_not_hold_up_the_first_screen(self):
        face, cp.formats.face = cp.formats.face, lambda n, read: (n == "b.png" and cp.time.sleep(0.6)) or "<img>"
        try:
            with tempfile.TemporaryDirectory() as d:
                for n in range(6):
                    (Path(d) / ("abcdef"[n] + ".png")).write_bytes(b"x")
                start = cp.time.monotonic()
                _, page, more = cp.read(cp.Gio.File.new_for_path(d))
                self.assertLess(cp.time.monotonic() - start, 0.4)
                rest = "".join(more)
        finally:
            cp.formats.face = face
        self.assertEqual(page.count("<img>"), 1)
        self.assertEqual(cp.re.findall(r"<figcaption>(\w)", page + rest), list("abcdef"))

    def test_a_tar_shows_the_right_picture_under_each_name(self):
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w:gz") as tar:
            for n in range(20):
                info, raw = tarfile.TarInfo("%d.txt" % n), b"words %d." % n * 9
                info.size = len(raw)
                tar.addfile(info, io.BytesIO(raw))
        page, rest = self.page("a.tar.gz", out.getvalue())
        self.assertEqual(cp.re.findall(r"words (\d+)\.[^<]*</div><figcaption>(\d+)", page + rest), [(str(n),) * 2 for n in range(20)])

    def test_a_folder_with_nothing_to_show_gets_the_card(self):
        with tempfile.TemporaryDirectory() as d:
            here = cp.Gio.File.new_for_path(d)
            self.assertIn("Nothing in here yet.", cp.read(here)[1])
            (Path(d) / ".hidden").write_bytes(b"x")
            page = cp.read(here)[1]
            self.assertIn("card", page)
            self.assertNotIn("Nothing in here yet.", page)
            Path(d).chmod(0)
            self.assertIn(cp.esc(cp.CANT), cp.read(here)[1])
            Path(d).chmod(0o700)

    def test_an_email_shows_its_words_and_fetches_nothing(self):
        raw = (b"From: A <a@b.c>\nSubject: Tea\nMIME-Version: 1.0\nContent-Type: text/html\n\n"
               b"<table><tr><td>Four o'clock<img src='http://x.y/z.png'><script>x()</script></td></tr></table>")
        page, _ = self.page("a.eml", raw)
        self.assertIn("<h1>Tea</h1>", page)
        self.assertIn("Four o&#x27;clock", page)
        for bad in ("<img", "script", "x.y"):
            self.assertNotIn(bad, page)

    def test_a_torrent_says_what_it_would_bring(self):
        page, _ = self.page("a.torrent", b"d4:infod5:filesld6:lengthi5e4:pathl1:d5:b.txteee4:name3:<x>ee")
        self.assertIn("A torrent for 1 file", page)
        self.assertIn("<td>b.txt</td>", page)
        self.assertIn("&lt;x&gt;", page)

    def test_broken_ones_get_the_card(self):
        for name, raw in (("a.torrent", b"d4:infoi"), ("a.torrent", b"l" * 5000), ("a.epub", b"PK\3\4no"), ("a.zip", b"PK\3\4no"),
                          ("a.deb", b"!<arch>\nno"), ("a.ttf", b"\0\1\0\0no"), ("a.eml", b"\0"), ("a.tar.gz", b"\x1f\x8bno")):
            self.assertIn("card" if name != "a.eml" else "<main", self.page(name, raw)[0], name)

    def test_long_text_is_cut_and_says_so(self):
        _, rest = self.page("a.txt", b"line\n" * 300000)
        self.assertIn("This is the first part of the file.", rest)

    def test_highlighting_stops_without_losing_text(self):
        raw = b"".join(b"value_%06d = 1\n" % i for i in range(20000))
        page, rest = self.page("a.py", raw)
        self.assertEqual((page + rest).count('class="l"'), 20000)
        self.assertIn("value_019999 = 1", rest)

    def test_sad_paths_get_the_card(self):
        for name, raw, words in (("e.txt", b"", "Nothing in here yet."), ("b.png", b"no", cp.CANT.replace("'", "&#x27;")),
                                 ("b.pdf", b"%PDF-1.4 no", cp.CANT.replace("'", "&#x27;")), ("b.dat", b"\0\1\2", "card")):
            self.assertIn(words, self.page(name, raw)[0])
        self.assertIn("card", cp.read(cp.Gio.File.new_for_path("/nowhere/at/all.txt"))[1])

    def test_odd_encodings_still_read(self):
        self.assertIn("caf\u00e9", self.page("a.txt", "caf\u00e9".encode("latin-1"))[0])


if __name__ == "__main__":
    unittest.main()
