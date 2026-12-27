"""calm-preview: what a file becomes. Run: python3 -m unittest discover -s tests"""
import importlib.util
import tempfile
import unittest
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
            return page, ""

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
