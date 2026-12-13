"""Tests des images de la visionneuse : fichier brut, dimensions, partage et téléchargement : python3 -m unittest discover tests.

Aucun appel à cswap ni aux vrais projets : un projet factice dans un dossier temporaire, supprimé à la fin."""
import importlib.util
import io
import os

os.environ["HELIE_LANG"] = "fr"  # ces tests lisent le français ; test_i18n vérifie l'anglais
import shutil
import struct
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
_DATA = tempfile.mkdtemp(prefix="helie-images-")
os.environ["HELIE_DATA"] = _DATA
sys.path.insert(0, ROOT)
import ui  # noqa: E402
_spec = importlib.util.spec_from_file_location("front_images", os.path.join(ROOT, "front.py"))
F = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(F)


def tearDownModule():
    shutil.rmtree(_DATA, ignore_errors=True)


def put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb" if isinstance(data, bytes) else "w") as f:
        f.write(data)


def png(w, h):
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", w, h) + b"\x08\x06\x00\x00\x00" + b"\0" * 4


def gif(w, h):
    return b"GIF89a" + struct.pack("<HH", w, h) + b"\0\0\0"


def jpeg(w, h):
    app = b"\xff\xe1" + struct.pack(">H", 10) + b"Exif\0\0\0\0"
    sof = b"\xff\xc0" + struct.pack(">H", 17) + b"\x08" + struct.pack(">HH", h, w) + b"\x03" + b"\x01\x11\x00\x02\x11\x01\x03\x11\x01"
    return b"\xff\xd8" + app + b"\xff\xfe" + struct.pack(">H", 4) + b"hi" + sof + b"\0" * 8


def webp(kind, w, h):
    if kind == "VP8 ":
        body = b"\0\0\0" + b"\x9d\x01\x2a" + struct.pack("<HH", w, h)
    elif kind == "VP8L":
        body = b"\x2f" + struct.pack("<I", (w - 1) | ((h - 1) << 14)) + b"\0" * 4
    else:
        body = b"\0\0\0\0" + (w - 1).to_bytes(3, "little") + (h - 1).to_bytes(3, "little")
    chunk = kind.encode() + struct.pack("<I", len(body)) + body
    return b"RIFF" + struct.pack("<I", 4 + len(chunk)) + b"WEBP" + chunk


class Handler(F.Handler):
    allowed = True

    def __init__(self, path, headers=None, command="GET"):
        self.path = path
        self.headers = headers or {}
        self.command = command
        self.wfile = io.BytesIO()
        self.sent = None
        self.head = {}

    def may_act(self):
        return self.allowed

    def host_ok(self):
        return True

    def send_response(self, code, *a):
        self.code = code

    def send_header(self, k, v):
        self.head[k] = v

    def end_headers(self):
        pass

    def reply(self, code, body, *a, **k):
        self.code, self.sent = code, body


class Images(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="helie-images-p-", dir=_DATA)
        self.coord = os.path.join(self.tmp, "coord")
        self.png = png(786, 5120)
        put(os.path.join(self.coord, "outputs", "a.png"), self.png)
        put(os.path.join(self.coord, "outputs", "v.svg"), "<svg xmlns='http://www.w3.org/2000/svg'><script>1</script></svg>")
        put(os.path.join(self.coord, "outputs", "p.html"), "<script>alert(1)</script>")
        put(os.path.join(self.coord, "outputs", "d.pdf"), b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\x00\n")
        put(os.path.join(self.coord, "outputs", "n.md"), "# N\ntexte\n")
        put(os.path.join(self.coord, "outputs", ".h.png"), self.png)
        put(os.path.join(self.coord, "outputs", 'x"<x>.png'), self.png)
        put(os.path.join(self.tmp, "dehors.png"), self.png)
        os.symlink(os.path.join(self.tmp, "dehors.png"), os.path.join(self.coord, "outputs", "lien.png"))
        self.patches = [mock.patch.object(F, "projects", return_value=[("P", self.coord)]),
                        mock.patch.object(F, "project_roots", return_value={"P": os.path.join(self.tmp, "root")}),
                        mock.patch.object(F, "global_info", return_value={})]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        Handler.allowed = True

    def get(self, path, headers=None, command="GET"):
        h = Handler(path, headers, command)
        h.do_GET()
        return h

    def raw(self, f, extra="", **kw):
        return self.get("/p/P/fichier/brut?z=artefacts&f=%s%s" % (f, extra), **kw)

    # --- 1. la route brute ---
    def test_access(self):
        Handler.allowed = False
        self.assertEqual(self.raw("a.png").code, 403)
        Handler.allowed = True
        self.assertEqual(self.raw("a.png", headers={"Sec-Fetch-Site": "cross-site"}).code, 403)
        self.assertEqual(self.raw("a.png", headers={"Sec-Fetch-Site": "same-site"}).code, 403)
        for h in ({}, {"Sec-Fetch-Site": "same-origin"}, {"Sec-Fetch-Site": "none"}):
            self.assertEqual(self.raw("a.png", headers=h).code, 200)

    def test_not_found(self):
        for q in ("f=&z=artefacts", "f=..%2Fdehors.png&z=artefacts", "f=.h.png&z=artefacts", "f=lien.png&z=artefacts",
                  "f=a.png&z=inconnue", "f=zzz.png&z=artefacts"):
            h = self.get("/p/P/fichier/brut?" + ("z=artefacts&" if "z=" not in q else "") + q)
            self.assertEqual(h.code, 404, q)

    def test_types_and_headers(self):
        h = self.raw("a.png")
        self.assertEqual(h.head["Content-Type"], "image/png")
        self.assertTrue(h.head["Content-Disposition"].startswith("inline; filename*=UTF-8''a.png"))
        self.assertEqual(h.head["X-Content-Type-Options"], "nosniff")
        self.assertEqual(h.head["Cache-Control"], "private, max-age=60")
        self.assertIn("Last-Modified", h.head)
        self.assertEqual(h.wfile.getvalue(), self.png)
        s = self.raw("v.svg")
        self.assertEqual(s.head["Content-Type"], "image/svg+xml")
        self.assertTrue(s.head["Content-Disposition"].startswith("inline"))
        self.assertIn("sandbox; default-src 'none'", s.head["Content-Security-Policy"])
        t = self.raw("p.html")
        self.assertEqual(t.head["Content-Type"], "application/octet-stream")
        self.assertTrue(t.head["Content-Disposition"].startswith("attachment"))
        self.assertEqual(self.raw("d.pdf").head["Content-Type"], "application/pdf")
        d = self.raw("a.png", "&telecharger=1")
        self.assertTrue(d.head["Content-Disposition"].startswith("attachment"))
        self.assertEqual(d.head["Content-Type"], "image/png")
        for flag in ("&telecharger=0", "&telecharger=", "&telecharger=oui"):  # seul « 1 » force le téléchargement
            self.assertTrue(self.raw("a.png", flag).head["Content-Disposition"].startswith("inline"), flag)

    def test_head_and_big(self):
        h = self.raw("a.png", command="HEAD")
        self.assertEqual(h.wfile.getvalue(), b"")
        self.assertEqual(h.head["Content-Length"], str(len(self.png)))
        big = os.urandom(3 * 1024 * 1024 + 17)
        put(os.path.join(self.coord, "outputs", "gros.png"), big)
        g = self.raw("gros.png")
        self.assertEqual(g.wfile.getvalue(), big)

    # --- 2. les dimensions ---
    def test_dimensions(self):
        cases = {"a.png": png(786, 5120), "b.gif": gif(40, 30), "c.jpg": jpeg(430, 900), "d.webp": webp("VP8 ", 321, 123),
                 "e.webp": webp("VP8L", 200, 100), "f.webp": webp("VP8X", 1000, 2000)}
        want = {"a.png": (786, 5120), "b.gif": (40, 30), "c.jpg": (430, 900), "d.webp": (321, 123), "e.webp": (200, 100),
                "f.webp": (1000, 2000)}
        for name, data in cases.items():
            path = os.path.join(self.tmp, name)
            put(path, data)
            self.assertEqual(F.image_size(path), want[name], name)
        for name, data in (("t.png", png(5, 5)[:20]), ("t.jpg", jpeg(5, 5)[:12]), ("t.webp", webp("VP8X", 5, 5)[:18]),
                           ("faux.png", b"pas une image"), ("vide.gif", b""), ("t.gif", b"GIF89a\x01")):
            path = os.path.join(self.tmp, name)
            put(path, data)
            self.assertIsNone(F.image_size(path), name)
        self.assertIsNone(F.image_size(os.path.join(self.tmp, "absent.png")))

    # --- 2 et 3. la visionneuse ---
    def view(self, rel):
        return self.get("/p/P/fichier?z=artefacts&f=%s" % rel).sent

    def test_image_view(self):
        body = self.view("a.png")
        self.assertIn('<img src="/p/P/fichier/brut?z=artefacts&amp;f=a.png" alt="a.png" loading="lazy" decoding="async" '
                      'width="786" height="5120">', body)
        self.assertIn('target="_blank" rel="noopener"', body)
        self.assertIn("786&nbsp;×&nbsp;5&nbsp;120&nbsp;px", body)
        self.assertIn("data-partager=", body)
        self.assertIn('data-type="image/png"', body)
        self.assertRegex(body, r'<button class="bouton" type="button" data-partager="[^"]*" data-nom="a.png" data-type="image/png" data-taille="\d+" hidden>')
        self.assertIn('href="/p/P/fichier/brut?z=artefacts&amp;f=a.png&amp;telecharger=1" download="a.png">Télécharger<', body)
        self.assertNotIn("Pas d&#x27;aperçu", body)
        self.assertNotIn("Pas d'aperçu", body)
        # une capture pleine page fait des milliers de px : les boutons sont au-dessus de l'image
        self.assertLess(body.index("data-partager="), body.index("<figure"))
        self.assertLess(body.index('id="partage-dit"'), body.index("<figure"))
        self.assertNotIn("vectoriel", body)

    def test_pdf_and_md(self):
        body = self.view("d.pdf")
        self.assertNotIn("<img", body)
        self.assertIn("data-partager=", body)
        self.assertIn(">Télécharger<", body)
        self.assertNotIn('data-partager="', self.view("n.md"))
        self.assertNotIn(">Télécharger<", self.view("n.md"))

    def test_svg_has_no_dimensions_but_shows(self):
        body = self.view("v.svg")
        self.assertIn("<img ", body)
        self.assertIn('<figure class="image-fichier vectoriel lecture"', body)  # un SVG à viewBox seul prend la largeur
        self.assertNotIn("width=", body.split("<img", 1)[1].split(">", 1)[0])

    def test_tricky_name_escaped(self):
        body = self.view("x%22%3Cx%3E.png")
        self.assertNotIn('"<x>', body)
        self.assertNotIn("<x>", body)
        self.assertIn("x&quot;&lt;x&gt;.png", body)
        self.assertIn('data-nom="x&quot;&lt;x&gt;.png"', body)
        self.assertIn('download="x&quot;&lt;x&gt;.png"', body)

    # --- /joint ---
    def test_joint_unchanged(self):
        put(os.path.join(self.coord, "inbox", "c", "a.png"), self.png)
        put(os.path.join(self.coord, "inbox", "c", "v.svg"), "<svg/>")
        h = self.get("/p/P/joint?f=c/a.png")
        self.assertEqual(h.head["Content-Type"], "image/png")
        self.assertEqual(h.head["Cache-Control"], "private, max-age=3600")
        self.assertNotIn("Last-Modified", h.head)
        self.assertEqual(h.wfile.getvalue(), self.png)
        s = self.get("/p/P/joint?f=c/v.svg")
        self.assertEqual(s.head["Content-Type"], "application/octet-stream")  # pas de SVG sur place pour les pièces jointes
        self.assertTrue(s.head["Content-Disposition"].startswith("attachment"))
        self.assertEqual(self.get("/p/P/joint?f=../outputs/a.png").code, 404)


class AfterReview(unittest.TestCase):
    """Constats de la vérification : script de partage hors de la fonction des fils, bulles intactes, SVG, JPEG piégé."""

    def test_share_script_is_top_level(self):
        import shutil, subprocess
        i = ui.SCRIPT.index("// Partager un fichier")
        self.assertTrue(ui.SCRIPT[:i].rstrip().endswith("})();"))
        node = shutil.which("node")
        if not node:
            self.skipTest("node absent")
        d = tempfile.mkdtemp(dir=_DATA)
        try:
            for name, code in (("tout.js", ui.SCRIPT), ("avant.js", ui.SCRIPT[:i])):
                path = os.path.join(d, name)
                with open(path, "w", encoding="utf-8") as f:
                    f.write(code)
                # « avant » se lit seul : le bloc de partage n'est dans aucune fonction ouverte (celle des fils s'arrête
                # sur une page sans #thread)
                self.assertEqual(subprocess.run([node, "--check", path], capture_output=True).returncode, 0, name)
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_bubble_code_unchanged(self):
        css = "".join(v for v in vars(ui).values() if isinstance(v, str) and ".bulle.prose code" in v)
        self.assertIn(".bulle.prose code,.bulle.prose pre{background:var(--bulle-code)}", css)
        self.assertNotIn(".prose pre{background:var(--bulle-code)}", css.replace(".bulle.prose pre{background:var(--bulle-code)}", ""))

    def test_jpeg_fill_bytes_bounded(self):
        import time
        d = tempfile.mkdtemp(dir=_DATA)
        try:
            path = os.path.join(d, "piege.jpg")
            with open(path, "wb") as f:
                f.write(b"\xff\xd8" + b"\xff" * (5 * 1024 * 1024))
            t0 = time.time()
            self.assertIsNone(F.image_size(path))
            self.assertLess(time.time() - t0, 0.1)
        finally:
            shutil.rmtree(d, ignore_errors=True)


class Album(unittest.TestCase):
    """D'une image à l'autre d'un même dossier : glisser, boutons, flèches ; 304 pour une image déjà en cache."""

    def setUp(self):
        self.base = Images("test_image_view")
        self.base.setUp()
        self.coord = self.base.coord

    def tearDown(self):
        self.base.tearDown()

    def test_album_of(self):
        # outputs : a.png, v.svg, x"<x>.png ; .h.png est caché, lien.png sort de la zone, d.pdf et n.md ne sont pas des images
        a = F.album_of(self.coord, "artefacts", "a.png")
        self.assertEqual(a, {"pos": 1, "count": 3, "prev": "", "next": "v.svg"})
        self.assertEqual(F.album_of(self.coord, "artefacts", "v.svg"), {"pos": 2, "count": 3, "prev": "a.png", "next": 'x"<x>.png'})
        self.assertEqual(F.album_of(self.coord, "artefacts", 'x"<x>.png')["next"], "")
        put(os.path.join(self.coord, "outputs", "sous", "un.png"), self.base.png)
        self.assertIsNone(F.album_of(self.coord, "artefacts", "sous/un.png"))  # seule image de son dossier
        put(os.path.join(self.coord, "outputs", "sous", "deux.PNG"), self.base.png)
        self.assertEqual(F.album_of(self.coord, "artefacts", "sous/un.png"), {"pos": 2, "count": 2, "prev": "sous/deux.PNG", "next": ""})
        self.assertIsNone(F.album_of(self.coord, "artefacts", ""))

    def test_viewer_html(self):
        body = self.base.view("v.svg")
        self.assertIn("image&nbsp;2&nbsp;sur&nbsp;3", body)
        self.assertIn('<span class="libre">', body)
        self.assertIn('data-album="2/3"', body)
        self.assertIn('data-prec="/p/P/fichier?z=artefacts&amp;f=a.png"', body)
        self.assertIn('data-suiv-brut="/p/P/fichier/brut?z=artefacts&amp;f=x%22%3Cx%3E.png"', body)
        self.assertIn('<a class="rond" href="/p/P/fichier?z=artefacts&amp;f=a.png" aria-label="Image précédente" data-album-va="prec">', body)
        self.assertIn('aria-label="Image suivante" data-album-va="suiv">', body)
        self.assertNotIn("<x>", body)
        first = self.base.view("a.png")
        self.assertIn('<span class="rond eteint" aria-hidden="true">', first)  # pas de précédente
        self.assertNotIn("data-prec=", first)
        self.assertNotIn('data-album-va="prec"', first)
        self.assertNotIn('data-album="', self.base.view("d.pdf"))

    def test_not_modified(self):
        import email.utils
        path = os.path.join(self.coord, "outputs", "a.png")
        stamp = email.utils.formatdate(os.stat(path).st_mtime, usegmt=True)
        same = self.base.raw("a.png", headers={"If-Modified-Since": stamp})
        self.assertEqual(same.code, 304)
        self.assertEqual(same.wfile.getvalue(), b"")
        old = email.utils.formatdate(os.stat(path).st_mtime - 3600, usegmt=True)
        self.assertEqual(self.base.raw("a.png", headers={"If-Modified-Since": old}).code, 200)
        self.assertEqual(self.base.raw("a.png", headers={"If-Modified-Since": "n'importe quoi"}).code, 200)

    def test_album_script_is_top_level(self):
        import subprocess
        i = ui.SCRIPT.index("// Passer d'une image")
        node = shutil.which("node")
        if not node:
            self.skipTest("node absent")
        d = tempfile.mkdtemp(dir=_DATA)
        try:
            path = os.path.join(d, "avant.js")
            with open(path, "w", encoding="utf-8") as f:
                f.write(ui.SCRIPT[:i])
            self.assertEqual(subprocess.run([node, "--check", path], capture_output=True).returncode, 0)
        finally:
            shutil.rmtree(d, ignore_errors=True)
        css = "".join(v for v in vars(ui).values() if isinstance(v, str) and ".image-fichier[data-album]" in v)
        self.assertIn(".image-fichier[data-album]{touch-action:pan-y pinch-zoom}", css)


if __name__ == "__main__":
    unittest.main()
