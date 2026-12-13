"""Tests de la fiche de travail d'un enfant, des liens qu'elle cite et des sections de la visionneuse : python3 -m unittest discover tests.

Aucun appel à cswap ni aux vrais projets : un projet factice dans un dossier temporaire, supprimé à la fin."""
import importlib.util
import html
import os

os.environ["HELIE_LANG"] = "fr"  # ces tests lisent le français ; test_i18n vérifie l'anglais
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
_DATA = tempfile.mkdtemp(prefix="helie-fiche-")
os.environ["HELIE_DATA"] = _DATA
sys.path.insert(0, ROOT)
import ui  # noqa: E402
_spec = importlib.util.spec_from_file_location("front_fiche", os.path.join(ROOT, "front.py"))
F = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(F)


def tearDownModule():
    shutil.rmtree(_DATA, ignore_errors=True)


def put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


class Handler(F.Handler):
    allowed = True

    def __init__(self, path):
        self.path = path
        self.headers = {}
        self.sent = None

    def may_act(self):
        return self.allowed

    def host_ok(self):
        return True

    def reply(self, code, body, *a, **k):
        self.sent = (code, body)

    def redirect(self, where, extra=None):
        self.sent = (302, where)


BIG_SECTION = "## R7a — Cockpit : le plan\nTexte de la section R7a.\n### Détail\nSous-section.\n## R7ab\nAutre.\n"


class Fiche(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="helie-fiche-p-", dir=_DATA)
        self.coord = os.path.join(self.tmp, "coord")
        self.root = os.path.join(self.tmp, "root")
        os.makedirs(self.root)
        self.paquets = os.path.join(self.coord, "outputs", "tranche-4", "paquets.md")
        put(self.paquets, "# Paquets\n" + BIG_SECTION)
        put(os.path.join(self.coord, "outputs", ".x"), "caché")
        put(os.path.join(self.coord, "project", "MEMORY.md"), "- [Plan](plan-git.md)\n")
        put(os.path.join(self.coord, "project", "plan-git.md"), "# Plan git\n")
        put(os.path.join(self.coord, "children", "t4-r7a", "TASK.md"),
            "# Tâche : Paquet R7a\n\nVoir `%s`, section « ### R7a ».\n\nAussi `outputs/tranche-4/paquets.md`, `plan-git`, "
            "`plan.md`, `src/a.ts:41`, `/etc/hosts`, `outputs/.x`.\n\n<script>alert(1)</script>\n" % self.paquets)
        os.makedirs(os.path.join(self.coord, "children", "t4-vide"))
        os.makedirs(os.path.join(self.coord, "children", "_template"))
        os.makedirs(os.path.join(self.coord, "children", ".x"))
        self.patches = [mock.patch.object(F, "projects", return_value=[("P", self.coord)]),
                        mock.patch.object(F, "project_roots", return_value={"P": self.root}),
                        mock.patch.object(F, "global_info", return_value={})]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        Handler.allowed = True

    def get(self, path):
        h = Handler(path)
        h.do_GET()
        return h.sent

    # --- 1. la page ---
    def test_access_and_names(self):
        Handler.allowed = False
        self.assertEqual(self.get("/p/P/c/t4-r7a/fiche")[0], 403)
        Handler.allowed = True
        for path in ("/p/Z/c/t4-r7a/fiche", "/p/P/c/../fiche", "/p/P/c/.x/fiche", "/p/P/c/_template/fiche", "/p/P/c/absent/fiche",
                     "/p/P/c/./fiche"):
            self.assertEqual(self.get(path)[0], 404, path)

    def test_symlink_out_of_children(self):
        os.symlink(self.tmp, os.path.join(self.coord, "children", "evade"))
        self.assertEqual(self.get("/p/P/c/evade/fiche")[0], 404)

    def test_without_task(self):
        code, body = self.get("/p/P/c/t4-vide/fiche")
        self.assertEqual(code, 200)
        self.assertIn("Pas de fiche de travail pour cet enfant", body)

    def test_with_task(self):
        code, body = self.get("/p/P/c/t4-r7a/fiche")
        self.assertEqual(code, 200)
        self.assertIn("Paquet R7a", body)
        self.assertNotIn("Tâche :", body)
        self.assertNotIn("<script>alert", body)
        self.assertIn("&lt;script&gt;", body)
        self.assertIn('href="/p/P/c/t4-r7a"', body)
        self.assertNotIn(">Modifier<", body)

    # --- 3. les liens ---
    def test_links(self):
        with open(os.path.join(self.coord, "children", "t4-r7a", "TASK.md"), encoding="utf-8") as f:
            text = f.read()
        links = F.cited_links("P", self.coord, text)
        self.assertEqual(links[self.paquets], "/p/P/fichier?z=artefacts&f=tranche-4/paquets.md")
        self.assertEqual(links["outputs/tranche-4/paquets.md"], "/p/P/fichier?z=artefacts&f=tranche-4/paquets.md")
        self.assertEqual(links["plan-git"], "/p/P/fichier?z=memoire&f=plan-git.md")
        for none in ("plan.md", "src/a.ts:41", "/etc/hosts", "outputs/.x"):
            self.assertNotIn(none, links)

    def test_section_link_in_page(self):
        body = self.get("/p/P/c/t4-r7a/fiche")[1]
        self.assertIn('href="/p/P/fichier?z=artefacts&amp;f=tranche-4/paquets.md&amp;s=R7a"', body)
        self.assertIn('href="/p/P/fichier?z=memoire&amp;f=plan-git.md"', body)
        self.assertNotIn("/etc/hosts</code></a>", body)

    def test_ampersand_in_section(self):
        out = ui.inline("`a.md` section « A & B »", {"a.md": "/p/P/fichier?z=fichiers&f=a.md"})
        self.assertIn('href="/p/P/fichier?z=fichiers&amp;f=a.md&amp;s=A%20%26%20B"', out)
        self.assertIn("section « A &amp; B »", out)

    def test_section_in_straight_quotes(self):
        # Une session anglaise écrit souvent section "Title" : le front (texte brut) et la page (texte échappé) la lisent.
        got = F.cited_files(self.coord, 'See `%s`, section "R7a".' % self.paquets)
        self.assertEqual([c["section"] for c in got], ["R7a"])
        out = ui.inline('`a.md`, section "A & B"', {"a.md": "/p/P/fichier?z=fichiers&f=a.md"})
        self.assertIn('href="/p/P/fichier?z=fichiers&amp;f=a.md&amp;s=A%20%26%20B"', out)

    def test_markdown_unchanged_without_links(self):
        sample = ("# Titre\n\nUn `code` et **gras** et *italique* [l](https://x.fr) <b>\n\n- a\n- `b`\n\n1. un\n2. deux\n\n"
                  "| a | b |\n|---|---|\n| `c` | d |\n\n> citation `q`\n\n```\n`brut`\n```\n")
        self.assertEqual(ui.markdown(sample), ui.markdown(sample, None))
        self.assertEqual(ui.markdown(sample), ui.markdown(sample, {}))
        self.assertIn("<code>code</code>", ui.markdown(sample))
        linked = ui.markdown(sample, {"c": "/x", "q": "/y", "b": "/z"})
        self.assertEqual(linked.count("<a href="), 3 + 1)  # 3 liens cités + le lien externe

    # --- 2. la page de l'enfant ---
    def chat(self, who):
        view = {"title": who, "subtitle": "Sa fiche fait foi : `%s`" % self.paquets, "items": [], "rev": "1", "activity": "none",
                "status": "", "statusKind": None, "chips": [], "pending": "", "older": False, "absent": False, "asks": [],
                "running": False, "resumable": False, "why": None, "plan": None, "work": None, "agents": [], "can_write": False}
        with mock.patch.object(F, "chat_view", return_value=view):
            return F.chat_page("P", self.root, self.coord, who)

    def test_child_page_link(self):
        page = self.chat("t4-r7a")
        self.assertIn('class="lien-discret" href="/p/P/c/t4-r7a/fiche">Lire la fiche de travail<', page)
        self.assertIn('href="/p/P/fichier?z=artefacts&amp;f=tranche-4/paquets.md"', page)
        self.assertNotIn("Lire la fiche de travail", self.chat("t4-vide"))
        self.assertNotIn("Lire la fiche de travail", self.chat("coordinateur"))

    # --- 4. les sections ---
    def test_find_section(self):
        text = "# Paquets\n" + BIG_SECTION
        title, line, body = F.find_section(text, "R7a")
        self.assertEqual((title, line), ("R7a — Cockpit : le plan", 2))
        self.assertIn("Sous-section.", body)          # un sous-titre ne ferme pas la section
        self.assertNotIn("Autre.", body)              # le titre de même niveau la ferme
        self.assertEqual(F.find_section(text, "### r7ab")[0], "R7ab")
        self.assertIsNone(F.find_section("## R7ab\n", "R7a"))
        self.assertIsNone(F.find_section("```\n## R7a\n```\n", "R7a"))
        self.assertIsNone(F.find_section(text, "inconnue"))

    # --- Fichiers d'un enfant : bouton à droite du titre, et sa page ---
    def test_files_button(self):
        page = self.chat("t4-r7a")
        self.assertIn('<a class="rond" href="/p/P/c/t4-r7a/fichiers" aria-label="Fichiers de t4-r7a">', page)
        self.assertIn('href="/p/P/c/t4-vide/fichiers"', self.chat("t4-vide"))  # même sans fiche : mémoire, artéfacts
        coordinator = self.chat("coordinateur")
        self.assertNotIn("/fichiers", coordinator)
        self.assertNotIn("Fichiers de", coordinator)

    def test_files_access(self):
        Handler.allowed = False
        code, body = self.get("/p/P/c/t4-r7a/fichiers")
        self.assertEqual(code, 403)
        self.assertIn("Les fichiers d&#x27;un enfant sont réservés", body)
        Handler.allowed = True
        for path in ("/p/Z/c/t4-r7a/fichiers", "/p/P/c/../fichiers", "/p/P/c/.x/fichiers", "/p/P/c/_template/fichiers",
                     "/p/P/c/absent/fichiers"):
            self.assertEqual(self.get(path)[0], 404, path)

    def test_files_page(self):
        put(os.path.join(self.coord, "project", "tache-t4-r7a.md"), "# Tâche R7a\n")
        put(os.path.join(self.coord, "outputs", "t4-r7a", "notes.md"), "notes\n")
        put(os.path.join(self.coord, "outputs", "t4-r7a", "plan.md"), "plan\n")
        put(os.path.join(self.coord, "children", "t4-r7a", "TASK.md"),
            "# Tâche : Paquet R7a\n\nVoir `%s`, section « ### R7a ». Encore `%s`, section « R7a ».\n\n"
            "Aussi `outputs/tranche-4/paquets.md`, `plan-git`, `plan.md`, `src/a.ts:41`, `/etc/hosts`, `outputs/.x`,"
            " `tache-t4-r7a`, `outputs/t4-r7a`, `outputs/t4-r7a/notes.md`.\n" % (self.paquets, self.paquets))
        code, body = self.get("/p/P/c/t4-r7a/fichiers")
        self.assertEqual(code, 200)
        for text in ("Paquet R7a", "Les fichiers de t4-r7a.", "Sa tâche · 3", "Fiche de travail", "Mémoire de sa tâche",
                     "Ses artéfacts", "2 éléments", "Documents cités par sa fiche · 3", "Mémoires citées par sa fiche · 1"):
            self.assertIn(text, " ".join(re.sub(r"<[^>]+>", " ", html.unescape(body)).split()))
        self.assertIn('href="/p/P/c/t4-r7a/fiche"', body)
        self.assertIn('href="/p/P/fichier?z=memoire&amp;f=tache-t4-r7a.md"', body)
        self.assertIn('href="/p/P/fichier?z=artefacts&amp;f=t4-r7a"', body)
        # la section citée deux fois n'apparaît qu'une fois ; le même fichier sans section a sa propre ligne
        self.assertEqual(body.count("tranche-4/paquets.md, section R7a"), 1)
        self.assertIn('href="/p/P/fichier?z=artefacts&amp;f=tranche-4/paquets.md&amp;s=R7a"', body)
        self.assertIn('href="/p/P/fichier?z=artefacts&amp;f=tranche-4/paquets.md"', body)
        self.assertIn("t4-r7a/notes.md", body)
        self.assertIn(">plan-git<", body)
        for absent in ("plan.md<", "a.ts", "/etc/hosts", "outputs/.x", "f=.x", ">tache-t4-r7a<"):
            self.assertNotIn(absent, body)
        self.assertLess(body.index("tranche-4/paquets.md, section R7a"), body.index("t4-r7a/notes.md"))

    def test_files_page_empty(self):
        code, body = self.get("/p/P/c/t4-vide/fichiers")
        self.assertEqual(code, 200)
        self.assertIn("Rien pour l'instant", body)
        self.assertNotIn("Sa tâche", body)

    def view(self, rel, s, zone="artefacts"):
        return self.get("/p/P/fichier?z=%s&f=%s&s=%s" % (zone, rel, s))

    def test_section_view(self):
        code, body = self.view("tranche-4/paquets.md", "R7a")
        self.assertEqual(code, 200)
        self.assertIn("Section « R7a — Cockpit : le plan », ligne 2", body)
        self.assertIn("Voir tout le fichier", body)
        self.assertIn("Texte de la section R7a.", body)
        self.assertNotIn("Autre.", body)
        self.assertNotIn(">Modifier<", body)
        self.assertNotIn(">Retirer<", body)

    def test_memory_section_has_no_edit(self):
        put(os.path.join(self.coord, "project", "n.md"), "# N\n## Un\ntexte\n")
        _, normal = self.get("/p/P/fichier?z=memoire&f=n.md")
        self.assertIn(">Modifier<", normal)
        _, body = self.view("n.md", "Un", "memoire")
        self.assertNotIn(">Modifier<", body)
        self.assertNotIn(">Retirer<", body)

    def test_big_memory_file_not_editable(self):
        # Au-delà de VIEW_MAX, la page de modification n'en chargerait que le début : pas de « Modifier », et la page refuse.
        put(os.path.join(self.coord, "project", "gros.md"), "# Gros\n" + "x" * (F.VIEW_MAX + 10) + "\nQUEUE\n")
        code, body = self.get("/p/P/fichier?z=memoire&f=gros.md")
        self.assertEqual(code, 200)
        self.assertIn("QUEUE", body)
        self.assertNotIn(">Modifier<", body)
        code, body = self.get("/p/P/fichier/modifier?z=memoire&f=gros.md")
        self.assertNotEqual(code, 200)
        self.assertIn("trop long pour être modifié ici", body)
        put(os.path.join(self.coord, "project", "petit.md"), "# Petit\n")
        self.assertEqual(self.get("/p/P/fichier/modifier?z=memoire&f=petit.md")[0], 200)

    def test_section_missing(self):
        code, body = self.view("tranche-4/paquets.md", "Z9")
        self.assertEqual(code, 200)
        self.assertIn("La section « Z9 » n&#x27;est pas dans ce fichier : voici le fichier en entier.", body)
        self.assertIn("Autre.", body)

    def test_section_after_view_max(self):
        path = os.path.join(self.coord, "outputs", "gros.md")
        put(path, "# Début\n" + "x" * (F.VIEW_MAX + 1000) + "\n## Loin\nAu fond.\n")
        code, body = self.view("gros.md", "Loin")
        self.assertIn("Au fond.", body)
        self.assertIn("Section « Loin », ligne 3", body)

    def test_s_ignored_on_txt(self):
        put(os.path.join(self.coord, "outputs", "a.txt"), "## R7a\nbrut\n")
        code, body = self.view("a.txt", "R7a")
        self.assertIn("brut", body)
        self.assertNotIn("Section «", body)
        self.assertNotIn("est pas dans ce fichier", body)

    # --- corrections après vérification ---
    def test_c1_heading_is_linear(self):
        import time
        t = time.time()
        F.find_section("# a" + " " * 5000 + "b\n## R7a\nx\n", "zz")
        F.find_section("## " + "x" * 5 + " " * 5000 + "b\n", "zz")
        self.assertLess(time.time() - t, 0.5)
        self.assertEqual(F.find_section("### C#\ntexte\n", "C#")[0], "C#")
        self.assertEqual(F.find_section("## Titre ##\n", "Titre")[0], "Titre")

    def test_c2_footer_only_when_cut(self):
        put(os.path.join(self.coord, "children", "t4-court", "TASK.md"), "# Tâche : " + "long " * 40 + "\n\ncorps\n")
        self.assertNotIn("Le début seulement", self.get("/p/P/c/t4-court/fiche")[1])
        put(os.path.join(self.coord, "children", "t4-long", "TASK.md"), "# Tâche : T\n" + "x" * (F.READ_MAX + 1000))
        self.assertIn("Le début seulement", self.get("/p/P/c/t4-long/fiche")[1])

    def test_c3_section_title_can_wrap(self):
        body = self.view("tranche-4/paquets.md", "R7a")[1]
        self.assertIn('<p class="pied" style="padding-left:0;font-size:15px;line-height:22px">Section « R7a', body)

    def test_c4_task_symlink(self):
        other = os.path.join(self.tmp, "ailleurs.md")
        put(other, "# Tâche : Secret\n")
        os.makedirs(os.path.join(self.coord, "children", "t4-lien"))
        os.symlink(other, os.path.join(self.coord, "children", "t4-lien", "TASK.md"))
        code, body = self.get("/p/P/c/t4-lien/fiche")
        self.assertEqual(code, 200)
        self.assertIn("Pas de fiche de travail pour cet enfant", body)
        self.assertNotIn("Secret", body)
        self.assertNotIn("Lire la fiche de travail", self.chat("t4-lien"))

    def test_c5_marks_fences_empty(self):
        self.assertEqual(F.find_section("## **R7a** — gras\nx\n", "R7a")[0], "**R7a** — gras")
        self.assertIsNotNone(F.find_section("## `R7a`\nx\n", "R7a"))
        self.assertIsNotNone(F.find_section("## _R7a_ suite\n", "**R7a**"))
        # Les blocs de code et les titres sont ceux du rendu : une section se trouve si et seulement si le rendu
        # (et donc son sommaire) en fait un titre.
        for text in ("~~~\n## R7a\n~~~\n", "````\n```\n## R7a\n```\n````\n", "```\n~~~\n```\n## R7a\n",
                     "```\n## R7a\n```\n", "  ## R7a\n", "##### R7a\n", "```py\nx\n```\n### R7a\n"):
            toc = []
            ui.markdown(text, None, toc)
            rendered = any(t[1] == "R7a" for t in toc)
            self.assertEqual(F.find_section(text, "R7a") is not None, rendered, text)
        for q in ("%20", "%23", "%20%23%20"):
            code, body = self.view("tranche-4/paquets.md", q)
            self.assertEqual(code, 200)
            self.assertNotIn("est pas dans ce fichier", body)
            self.assertNotIn("Section «", body)

    def test_c6_linked_code_looks_like_a_link(self):
        css = "".join(v for v in vars(ui).values() if isinstance(v, str) and ".prose a code" in v)
        self.assertIn(".prose a code,.intro a code{display:inline;text-decoration:underline", css)
        self.assertIn("box-decoration-break:clone", css)

    def test_c7_no_nested_links(self):
        links = {"outputs/a.md": "/p/P/fichier?z=artefacts&f=a.md"}
        out = ui.inline("[voir `outputs/a.md`](https://x.fr/y)", links)
        self.assertEqual(out.count("<a "), 1)
        out = ui.inline('[t](https://a`outputs/a.md`x" onmouseover="alert(1))', links)
        self.assertEqual(out.count("<a "), 1)
        self.assertNotIn('" onmouseover', out)
        self.assertIn("<code>outputs/a.md</code>", ui.inline("`outputs/a.md` et [t](https://x.fr)", links))
        self.assertEqual(ui.inline("`outputs/a.md` et [t](https://x.fr)", links).count("<a "), 2)

    def test_l1_l2_read_limit(self):
        lines = "".join("ligne %d\n" % i for i in range(70000))
        put(os.path.join(self.coord, "outputs", "moyen.md"), "# M\n" + lines + "FIN-DU-FICHIER\n")
        self.assertGreater(len(lines), 600000)
        _, body = self.get("/p/P/fichier?z=artefacts&f=moyen.md")
        self.assertIn("FIN-DU-FICHIER", body)
        self.assertNotIn("Le début seulement", body)
        put(os.path.join(self.coord, "outputs", "enorme.md"), "# E\n" + "y" * (F.READ_MAX + 5000))
        self.assertIn("Le début seulement", self.get("/p/P/fichier?z=artefacts&f=enorme.md")[1])
        self.assertEqual(F.VIEW_MAX, 400000)

    def md_with(self, n, extra=""):
        return "# Doc\n" + "".join("## Titre %d\ntexte\n" % i for i in range(n)) + extra

    def test_s_toc(self):
        put(os.path.join(self.coord, "outputs", "sept.md"), self.md_with(6))   # 7 titres en tout
        put(os.path.join(self.coord, "outputs", "huit.md"), self.md_with(7))   # 8
        self.assertNotIn('class="sommaire"', self.get("/p/P/fichier?z=artefacts&f=sept.md")[1])
        body = self.get("/p/P/fichier?z=artefacts&f=huit.md")[1]
        self.assertIn('<details class="sommaire"><summary>Sommaire · 8 titres', body)
        self.assertIn('<a href="#t-8">Titre 6</a>', body)
        self.assertIn('<h3 id="t-8">', body)

    def test_s_toc_ids_and_escape(self):
        put(os.path.join(self.coord, "outputs", "dup.md"),
            self.md_with(6, "## Pareil\n## Pareil\n## <script>alert(1)</script> **gras** [l](https://x.fr)\n#### Profond\n"))
        body = self.get("/p/P/fichier?z=artefacts&f=dup.md")[1]
        self.assertEqual(body.count('<a href="#t-8">Pareil</a>'), 1)
        self.assertEqual(body.count('<a href="#t-9">Pareil</a>'), 1)
        self.assertIn('id="t-8"', body)
        self.assertIn('id="t-9"', body)
        self.assertIn('<a href="#t-10">&lt;script&gt;alert(1)&lt;/script&gt; gras l</a>', body)
        self.assertNotIn("#t-11", body)  # niveau 4 : pas dans le sommaire
        ids = [i for i in __import__("re").findall(r' id="(t-\d+)"', body)]
        self.assertEqual(len(ids), len(set(ids)))

    def test_s_toc_markdown_api(self):
        toc = []
        out = ui.markdown("# A\n\n## B `c`\n\ntexte\n\n##### pas titre\n", None, toc)
        self.assertEqual(toc, [(1, "A", "t-1"), (2, "B c", "t-2")])
        self.assertIn('<h3 id="t-2">', out)
        self.assertNotIn(" id=", ui.markdown("# A\n## B\n"))

    def test_s_toc_absent_in_section_and_sheet(self):
        put(os.path.join(self.coord, "outputs", "huit.md"), self.md_with(7))
        self.assertNotIn('class="sommaire"', self.view("huit.md", "Titre 1")[1])
        heads = "".join("## T%d\n" % i for i in range(10))
        put(os.path.join(self.coord, "children", "t4-tdm", "TASK.md"), "# Tâche : X\n" + heads)
        self.assertNotIn('class="sommaire"', self.get("/p/P/c/t4-tdm/fiche")[1])


class Suite(unittest.TestCase):
    """Après la deuxième vérification : temps linéaires, édition des gros fichiers, sections et sommaire."""

    def test_trailing_hashes_linear(self):
        import time
        text = "# Début\n# a" + " " * 200000 + "b\n## R7a\nx\n"
        t0 = time.time()
        self.assertEqual(F.find_section(text, "R7a")[0], "R7a")
        self.assertLess(time.time() - t0, 0.5)
        self.assertEqual(F.find_section("### C#\nx\n", "C#")[0], "C#")
        self.assertEqual(F.find_section("## Titre ##\nx\n", "Titre")[0], "Titre")

    def test_brackets_linear(self):
        import time
        t0 = time.time()
        ui.inline("[a" * 40000)
        ui.markdown("# " + "[" * 40000, None, [])
        ui.inline("[a" * 40000, {"x": "/y"})
        self.assertLess(time.time() - t0, 0.5)
        self.assertIn('<a href="https://x"', ui.inline("[voir](https://x)"))

    def test_section_with_external_link_not_cited(self):
        out = ui.inline("`a.md` section « [l](https://e.x) »", {"a.md": "/p/P/fichier?z=artefacts&f=a.md"})
        self.assertIn('href="/p/P/fichier?z=artefacts&amp;f=a.md"', out)
        self.assertNotIn("&amp;s=", out)
        self.assertNotIn("\x00", out)

    def test_toc_text_is_the_displayed_title(self):
        toc = []
        ui.markdown("## [x](javascript:alert(1)) et [y](https://e.x/a) _sous_ **gras** `code`\n", None, toc)
        self.assertEqual(toc[0][1], "[x](javascript:alert(1)) et y _sous_ gras code")

    def test_toc_not_a_scroll_box(self):
        css = "".join(v for v in vars(ui).values() if isinstance(v, str) and ".sommaire ul{" in v)
        rule = css.split(".sommaire ul{", 1)[1].split("}", 1)[0]
        self.assertNotIn("max-height", rule)
        self.assertNotIn("overflow", rule)


if __name__ == "__main__":
    unittest.main()
