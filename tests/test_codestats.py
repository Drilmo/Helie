"""Tests de codestats.py et de la section « Code » des statistiques : python3 -m unittest discover tests.

Des dépôts git créés dans un dossier temporaire, supprimé à la fin : ni réseau, ni vrai projet, ni push."""
import html
import importlib.util
import json
import os

os.environ["HELIE_LANG"] = "fr"  # ces tests lisent le français ; test_i18n vérifie l'anglais
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
_DATA = tempfile.mkdtemp(prefix="helie-code-")
os.environ["HELIE_DATA"] = _DATA
sys.path.insert(0, ROOT)
import codestats as C  # noqa: E402
import ui  # noqa: E402
_spec = importlib.util.spec_from_file_location("front_code", os.path.join(ROOT, "front.py"))
F = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(F)

DAY = 86400
T0 = 1765000000  # un instant fixe, bien avant maintenant


def tearDownModule():
    shutil.rmtree(_DATA, ignore_errors=True)


def plain(h):
    return html.unescape(re.sub(r"<[^>]+>", " ", h)).replace("\u202f", " ").replace("\xa0", " ")


def put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb" if isinstance(data, bytes) else "w") as f:
        f.write(data)


def git(path, *args, **env):
    full = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", **env)
    return subprocess.run(["git", "-C", path] + list(args), check=True, capture_output=True, env=full).stdout.decode().strip()


def commit(path, who, ts, msg="c"):
    git(path, "add", "-A")
    stamp = "@%d +0000" % ts
    git(path, "-c", "commit.gpgsign=false", "commit", "-q", "-m", msg, GIT_AUTHOR_NAME=who, GIT_AUTHOR_EMAIL="%s@exemple.invalid" % who.lower(),
        GIT_COMMITTER_NAME=who, GIT_COMMITTER_EMAIL="%s@exemple.invalid" % who.lower(), GIT_AUTHOR_DATE=stamp, GIT_COMMITTER_DATE=stamp)
    return git(path, "rev-parse", "HEAD")


def new_repo(path):
    os.makedirs(path)
    git(path, "init", "-q", "-b", "main")
    return path


def fill(repo):
    """Un dépôt de deux auteurs : du code, des tests, de la doc, des données, des dépendances et un binaire."""
    put(os.path.join(repo, "app.py"), "import os\n\n\ndef f():\n    return 1\n")  # 3 lignes non vides
    put(os.path.join(repo, "README.md"), "# Titre\n\nTexte\n")  # 2 lignes de doc
    put(os.path.join(repo, "conf.json"), "{\n  \"a\": 1\n}\n")  # 3 lignes de données
    put(os.path.join(repo, "node_modules", "x", "index.js"), "a\nb\n")  # dépendance recopiée
    put(os.path.join(repo, "package-lock.json"), "{}\n")  # verrou de paquets
    put(os.path.join(repo, "logo.js"), b"\x00\x01binaire")  # binaire, malgré l'extension
    put(os.path.join(repo, ".gitignore"), "*.pyc\n")  # fichier caché : ne compte pas
    put(os.path.join(repo, "deploy"), "#!/usr/bin/env bash\necho ok\n")  # Shell par sa ligne #!
    put(os.path.join(repo, "LICENSE"), "License\n")  # sans extension ni #! : ne compte pas
    commit(repo, "Alice", T0)
    put(os.path.join(repo, "web", "main.ts"), "const a = 1\nconst b = 2\n\nexport { a, b }\n")  # 3 lignes TypeScript
    put(os.path.join(repo, "tests", "test_app.py"), "from app import f\n\n\ndef test_f():\n    assert f() == 1\n")  # 3, de tests
    commit(repo, "Bob", T0 + 2 * DAY)


class Classify(unittest.TestCase):
    def test_by_extension_name_and_kind(self):
        self.assertEqual(C.classify("src/a.tsx"), ("TypeScript", "code"))
        self.assertEqual(C.classify("Dockerfile"), ("Dockerfile", "code"))
        self.assertEqual(C.classify("docker/Dockerfile.dev"), ("Dockerfile", "code"))
        self.assertEqual(C.classify("Makefile"), ("Makefile", "code"))
        self.assertEqual(C.classify("docs/guide.md"), (None, "doc"))
        self.assertEqual(C.classify(".github/workflows/ci.yml"), (None, "data"))
        self.assertIsNone(C.classify("LICENSE"))
        self.assertIsNone(C.classify(".env"))
        self.assertIsNone(C.classify("photo.png"))

    def test_vendored_and_produced(self):
        for rel in ("node_modules/a/b.js", "web/dist/app.js", "a/.venv/lib/x.py", "yarn.lock", "web/app.min.js", "api_pb2.py"):
            self.assertTrue(C.vendored(rel), rel)
        for rel in ("src/distance.py", "lib/vendors.ts", "build.py"):
            self.assertFalse(C.vendored(rel), rel)

    def test_tests_by_folder_or_name(self):
        for rel in ("tests/test_a.py", "app/__tests__/x.ts", "src/x.test.ts", "src/x.spec.js", "test_b.py", "pkg/x_test.go"):
            self.assertTrue(C.is_test(rel), rel)
        for rel in ("src/latest.py", "contest.ts", "testament.md"):
            self.assertFalse(C.is_test(rel), rel)

    def test_shebang(self):
        self.assertEqual(C._shebang(b"#!/usr/bin/env python3\nprint()"), "Python")
        self.assertEqual(C._shebang(b"#!/bin/sh\necho"), "Shell")
        self.assertIsNone(C._shebang(b"echo"))

    def test_parse_log_counts_code_only(self):
        raw = ("\x00%d\taaa1\tAlice\tfeat: un\ttitre\n\n10\t2\tsrc/a.py\n5\t0\tREADME.md\n-\t-\timg.js\n7\t1\tnode_modules/x.js\n"
               "3\t3\t\"we\\tird.ts\"\n\x00%d\tbbb2\tBob\t%s\n\n" % (T0, T0 + 1, "x" * 300)).encode()
        self.assertEqual(C.parse_log(raw), [[T0, "Alice", 13, 5, "aaa1", "feat: un\ttitre"], [T0 + 1, "Bob", 0, 0, "bbb2", "x" * 200]])

    def test_web_address_of_a_remote(self):
        self.assertEqual(C.web_of("https://github.com/acme/app.git"), "https://github.com/acme/app")
        self.assertEqual(C.web_of("git@github.com:acme/app.git"), "https://github.com/acme/app")
        self.assertEqual(C.web_of("ssh://git@github.com:22/acme/app.git/"), "https://github.com/acme/app")
        self.assertEqual(C.web_of("https://x-access-token:secret@github.com/acme/app"), "https://github.com/acme/app")
        self.assertEqual(C.web_of("https://gitlab.com/g/sous/app.git"), "https://gitlab.com/g/sous/app")
        for bad in ("/Users/moi/app", "https://nas.local/acme/app", "https://github.com/app", "https://github.com/a/../b", "", None):
            self.assertIsNone(C.web_of(bad), bad)
        self.assertEqual(C.commit_url("https://github.com/a/b", "abc"), "https://github.com/a/b/commit/abc")
        self.assertEqual(C.commit_url("https://gitlab.com/a/b", "abc"), "https://gitlab.com/a/b/-/commit/abc")
        self.assertEqual(C.commit_url("https://bitbucket.org/a/b", "abc"), "https://bitbucket.org/a/b/commits/abc")
        self.assertIsNone(C.commit_url(None, "abc"))


class Repos(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="helie-code-t-")
        C._STATE.clear()
        C._HIST.clear()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def code(self, root, start=None, end=None, cache=None):
        return C.project_code(root, start, end, cache_dir=cache, wait=30)

    def test_repos_of_single_and_multi(self):
        single = new_repo(os.path.join(self.tmp, "seul"))
        self.assertEqual(C.repos_of(single), [("seul", single)])
        multi = os.path.join(self.tmp, "multi")
        b = new_repo(os.path.join(multi, "b"))
        a = new_repo(os.path.join(multi, "A"))
        os.makedirs(os.path.join(multi, "coord"))
        new_repo(os.path.join(multi, ".cache"))
        self.assertEqual(C.repos_of(multi), [("A", a), ("b", b)])
        self.assertEqual(C.repos_of(os.path.join(self.tmp, "absent")), [])
        self.assertEqual(self.code(os.path.join(self.tmp, "absent"))["state"], "none")

    def test_lines_languages_tests_and_exclusions(self):
        repo = new_repo(os.path.join(self.tmp, "proj"))
        fill(repo)
        r = self.code(repo)
        self.assertEqual(r["state"], "ready")
        self.assertEqual(r["lines"], 3 + 3 + 3 + 2)
        self.assertEqual({l["name"]: (l["lines"], l["files"]) for l in r["languages"]},
                         {"Python": (6, 2), "TypeScript": (3, 1), "Shell": (2, 1)})
        self.assertEqual(r["languages"][0]["name"], "Python")
        self.assertAlmostEqual(r["languages"][0]["share"], 6 / 11.0)
        self.assertEqual(r["tests"], 3)
        self.assertEqual(r["files"], 4)
        self.assertEqual(r["other"], {"doc": 2, "data": 3})
        self.assertEqual(r["skipped"], {"big": 0, "binary": 1, "vendored": 2})
        (rp,) = r["repos"]
        self.assertEqual((rp["name"], rp["branch"], rp["lines"], rp["share"], rp["error"]), ("proj", "main", 11, 1.0, None))
        self.assertEqual(rp["last_ts"], T0 + 2 * DAY)
        self.assertEqual([(c["name"], c["commits"], c["added"], c["deleted"]) for c in r["contributors"]],
                         [("Bob", 1, 9, 0), ("Alice", 1, 5, 0)])  # comme git les compte, lignes vides comprises ; Alice :
        self.assertEqual(r["period"], {"commits": 2, "added": 14, "deleted": 0, "authors": 2})  # app.py seul, « deploy » n'a pas d'extension
        self.assertEqual((r["ranking"], r["first_ts"]), (["Bob", "Alice"], T0))

    def test_contributors_follow_the_window(self):
        repo = new_repo(os.path.join(self.tmp, "proj"))
        fill(repo)
        r = self.code(repo, T0 + DAY, T0 + 3 * DAY)
        self.assertEqual([c["name"] for c in r["contributors"]], ["Bob"])
        self.assertEqual(r["ranking"], ["Bob", "Alice"])  # le rang ne dépend pas de la fenêtre
        self.assertEqual(r["contributors"][0]["share"], 1.0)
        self.assertEqual(r["lines"], 11)  # les lignes ne dépendent pas de la période
        r = self.code(repo, T0 + 5 * DAY, T0 + 6 * DAY)
        self.assertEqual((r["contributors"], r["period"]["commits"]), ([], 0))

    def test_big_files_are_skipped(self):
        repo = new_repo(os.path.join(self.tmp, "proj"))
        put(os.path.join(repo, "a.py"), "x = 1\n" * 50)
        put(os.path.join(repo, "b.py"), "y = 2\n")
        commit(repo, "Alice", T0)
        with mock.patch.object(C, "BIG", 100):
            r = self.code(repo)
        self.assertEqual((r["lines"], r["skipped"]["big"]), (1, 1))

    def test_counts_the_tracked_remote_branch(self):
        repo = new_repo(os.path.join(self.tmp, "proj"))
        put(os.path.join(repo, "a.py"), "a = 1\n")
        commit(repo, "Alice", T0)
        put(os.path.join(repo, "b.py"), "b = 1\nc = 2\n")
        ahead = commit(repo, "Alice", T0 + DAY)
        git(repo, "update-ref", "refs/remotes/origin/develop", ahead)
        git(repo, "reset", "-q", "--hard", "HEAD~1")  # la copie de travail est en retard, comme un dépôt resté en arrière sur develop
        git(repo, "config", "remote.origin.url", os.path.join(self.tmp, "nulle-part.git"))  # jamais contacté
        git(repo, "config", "remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*")
        git(repo, "config", "branch.main.remote", "origin")
        git(repo, "config", "branch.main.merge", "refs/heads/develop")
        r = self.code(repo)
        self.assertEqual((r["repos"][0]["branch"], r["repos"][0]["sha"], r["lines"]), ("develop", ahead, 3))

    def test_history_is_kept_and_only_new_commits_are_read(self):
        repo = new_repo(os.path.join(self.tmp, "proj"))
        fill(repo)
        cache = os.path.join(self.tmp, "cache")
        self.code(repo, cache=cache)
        files = os.listdir(cache)
        self.assertEqual(len(files), 1)
        with open(os.path.join(cache, files[0])) as f:
            kept = json.load(f)
        self.assertEqual((kept["v"], kept["path"], len(kept["commits"])), (C.VERSION, repo, 2))
        put(os.path.join(repo, "web", "more.ts"), "let c = 3\n")
        tip = commit(repo, "Carla", T0 + 3 * DAY)
        C._STATE.clear()
        C._HIST.clear()  # comme après une relance du front : l'historique revient du disque
        calls = []
        real = C._git

        def spy(path, *args, **kw):
            calls.append(args)
            return real(path, *args, **kw)

        with mock.patch.object(C, "_git", spy):
            r = self.code(repo, cache=cache)
        logs = [a for a in calls if a[0] == "log" and "--numstat" in a]
        self.assertEqual(len(logs), 1)
        self.assertTrue(logs[0][-1].endswith(".." + tip), logs[0])
        self.assertEqual([c["name"] for c in r["contributors"]], ["Bob", "Alice", "Carla"])
        self.assertEqual(r["lines"], 12)

    def test_unchanged_branch_is_not_recounted(self):
        repo = new_repo(os.path.join(self.tmp, "proj"))
        fill(repo)
        self.code(repo)
        C._STATE[repo]["checked"] = 0  # revérification due
        with mock.patch.object(C, "snapshot", side_effect=AssertionError("recompté")), \
                mock.patch.object(C, "history", side_effect=AssertionError("relu")):
            self.assertEqual(self.code(repo)["lines"], 11)

    def test_multi_repo_project(self):
        root = os.path.join(self.tmp, "multi")
        a, b = new_repo(os.path.join(root, "api")), new_repo(os.path.join(root, "web"))
        put(os.path.join(a, "a.py"), "a = 1\nb = 2\nc = 3\n")
        commit(a, "Alice", T0)
        put(os.path.join(b, "w.ts"), "x\n")
        commit(b, "Alice", T0 + 1)
        r = self.code(root)
        self.assertEqual([(x["name"], x["lines"], x["share"]) for x in r["repos"]], [("api", 3, 0.75), ("web", 1, 0.25)])
        self.assertEqual([(c["name"], c["commits"], c["added"]) for c in r["contributors"]], [("Alice", 2, 4)])

    def test_unreadable_repo_is_an_error_and_keeps_the_last_result(self):
        broken = os.path.join(self.tmp, "casse")
        os.makedirs(os.path.join(broken, ".git"))
        r = self.code(broken)
        self.assertEqual(r["state"], "error")
        self.assertTrue(r["note"])
        repo = new_repo(os.path.join(self.tmp, "proj"))
        fill(repo)
        self.code(repo)
        C._STATE[repo]["checked"] = 0
        with mock.patch.object(C, "branch_of", return_value=("nulle-part", "nulle-part")):
            r = self.code(repo)
        self.assertEqual((r["state"], r["lines"]), ("ready", 11))

    def test_pending_while_counting(self):
        repo = new_repo(os.path.join(self.tmp, "proj"))
        fill(repo)
        gate = __import__("threading").Event()
        real = C._work

        def slow(*a):
            gate.wait(10)
            real(*a)

        with mock.patch.object(C, "_work", slow):
            r = C.project_code(repo, wait=0.05)
            self.assertEqual((r["state"], r["updating"]), ("pending", True))
            gate.set()
            C._STATE[repo]["thread"].join(10)
        self.assertEqual(C.project_code(repo, wait=0)["state"], "ready")


class AuthorCommits(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="helie-code-a-")
        C._STATE.clear()
        C._HIST.clear()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_commits_newest_first_with_their_page(self):
        repo = new_repo(os.path.join(self.tmp, "proj"))
        fill(repo)
        put(os.path.join(repo, "app.py"), "import os\n\n\ndef f():\n    return 2\n")
        last = commit(repo, "Alice", T0 + 3 * DAY, "fix: retour <b>deux</b>")
        r = C.author_commits(repo, "Alice", cache_dir=None, wait=30)
        self.assertEqual(r["state"], "ready")
        self.assertEqual([(c["ts"], c["subject"], c["added"], c["deleted"], c["repo"]) for c in r["commits"]],
                         [(T0 + 3 * DAY, "fix: retour <b>deux</b>", 1, 1, "proj"), (T0, "c", 5, 0, "proj")])
        self.assertEqual(r["commits"][0]["sha"], last)
        self.assertIsNone(r["commits"][0]["url"])  # pas de dépôt distant : pas de page
        self.assertEqual((r["period"], r["rank"], r["first_ts"]), ({"commits": 2, "added": 6, "deleted": 1}, 1, T0))
        r = C.author_commits(repo, "Alice", T0 + DAY, None, wait=30)
        self.assertEqual(len(r["commits"]), 1)
        r = C.author_commits(repo, "Personne", wait=30)
        self.assertEqual((r["commits"], r["rank"]), ([], None))

    def test_commit_links_to_github(self):
        repo = new_repo(os.path.join(self.tmp, "proj"))
        put(os.path.join(repo, "a.py"), "a = 1\n")
        sha = commit(repo, "Alice", T0)
        git(repo, "config", "remote.origin.url", "git@github.com:acme/proj.git")  # jamais contacté
        r = C.author_commits(repo, "Alice", wait=30)
        self.assertEqual(r["commits"][0]["url"], "https://github.com/acme/proj/commit/" + sha)
        self.assertEqual(C.project_code(repo, wait=30)["repos"][0]["web"], "https://github.com/acme/proj")

    def test_pending_and_no_repo(self):
        self.assertEqual(C.author_commits(os.path.join(self.tmp, "absent"), "A")["state"], "none")
        repo = new_repo(os.path.join(self.tmp, "proj"))
        fill(repo)
        gate = __import__("threading").Event()
        real = C._work

        def slow(*a):
            gate.wait(10)
            real(*a)

        with mock.patch.object(C, "_work", slow):
            self.assertEqual(C.author_commits(repo, "Alice", wait=0.05)["state"], "pending")
            gate.set()
            C._STATE[repo]["thread"].join(10)


def commits_data(n=3, url=True, **kw):
    base = {"state": "ready", "note": None, "updating": False, "name": "Hélène", "rank": 2, "first_ts": T0,
            "period": {"commits": n, "added": 10 * n, "deleted": n},
            "commits": [{"ts": T0 + 10 * DAY - i * 6 * 3600, "sha": "%040x" % (i + 1), "subject": "feat: n°%d <script>" % i,
                         "repo": "api" if i % 2 else "web", "added": 10, "deleted": 1 if i else 0,
                         "url": ("https://github.com/acme/x/commit/%040x" % (i + 1)) if url else None} for i in range(n)]}
    base.update(kw)
    return base


class ContributorPage(unittest.TestCase):
    def page(self, data, contrib=None, page_no=1, periode="7"):
        return ui.contributor_page("Boutique", data, contrib or {"key": "debut"}, periode, page_no)

    def test_commits_by_day_each_linking_out(self):
        h = self.page(commits_data(5))
        self.assertIn('<h1>Hélène</h1>', h)
        self.assertIn('href="/p/Boutique/statistiques?periode=7#contributeurs"', h)  # retour à la section
        t = re.sub(r"\s+", " ", plain(h))
        self.assertIn("Depuis le premier commit, le 6 décembre 2025 : 5 commits, +50 et −5 lignes de code.", t)
        self.assertEqual(h.count('<h2 class="groupe-titre jour-commits">'), 2)  # 6 h d'écart : deux jours
        self.assertEqual(h.count('target="_blank" rel="noopener noreferrer"'), 5)
        self.assertIn('href="https://github.com/acme/x/commit/%040x"' % 1, h)
        self.assertIn("feat: n°0 &lt;script&gt;", h)
        self.assertNotIn("<script>", h.split("</style>")[-1].split("<script")[0])
        self.assertIn('<span class="commit-sha">%s</span>' % ("%040x" % 1)[:7], h)
        self.assertIn("web · ", t)  # plusieurs dépôts : le nom du dépôt sur chaque commit
        self.assertIn('style="background:var(--l3)"', h)  # 3e depuis le début : sa couleur des statistiques
        self.assertIn('aria-current="page">Depuis le début', h)

    def test_without_web_address_rows_are_not_links(self):
        h = self.page(commits_data(2, url=False))
        self.assertNotIn('target="_blank"', h)
        self.assertIn("ne mènent nulle part", h)

    def test_pages_of_commits(self):
        n = ui.PAGE_COMMITS * 2 + 5
        h = self.page(commits_data(n), {"key": "30"}, 2, "hier")
        t = plain(h)
        self.assertIn("101–200 sur 205", t)
        self.assertIn('href="/p/Boutique/statistiques/contributeur?periode=hier&amp;nom=H%C3%A9l%C3%A8ne&amp;contrib=30&amp;page=1">Plus récents', h)
        self.assertIn("&amp;page=3\">Plus anciens", h)
        self.assertIn('href="/p/Boutique/statistiques?periode=hier&amp;contrib=30#contributeurs"', h)
        self.assertEqual(h.count('class="va"'), ui.PAGE_COMMITS)
        h = self.page(commits_data(n), {"key": "30"}, 99)  # au-delà : la dernière page
        self.assertIn("201–205 sur 205", plain(h))
        self.assertNotIn("Plus anciens", h)

    def test_range_links_keep_the_name(self):
        h = self.page(commits_data(1))
        self.assertIn('href="/p/Boutique/statistiques/contributeur?periode=7&amp;nom=H%C3%A9l%C3%A8ne&amp;contrib=30">30 j', h)
        self.assertIn('<form method="get" action="/p/Boutique/statistiques/contributeur">', h)
        self.assertIn('<input type="hidden" name="nom" value="Hélène">', h)

    def test_empty_unknown_pending_and_error(self):
        self.assertIn("Aucun commit sur 7 j.", plain(self.page(commits_data(0, commits=[]), {"key": "7"})))
        self.assertIn("Aucun commit de Hélène dans les dépôts de ce projet.", plain(self.page(commits_data(0, commits=[], rank=None))))
        h = self.page({"state": "pending", "name": "Hélène"})
        self.assertIn("Lecture des commits en cours", h)
        self.assertIn('data-recharge="3"', h)
        self.assertIn("git &lt;x&gt;", self.page({"state": "error", "note": "git <x>", "name": "S"}))
        self.assertIn("Aucun dépôt git", plain(self.page({"state": "none", "name": "S"})))

    def test_stats_rows_lead_to_the_contributor(self):
        h = ui.code_block(ready(), "hier", "Boutique", {"key": "dates", "du": "2026-11-01", "au": ""})
        self.assertIn('<a class="nom" href="/p/Boutique/statistiques/contributeur?periode=hier&amp;nom=Camille&amp;du=2026-11-01">Camille</a>', h)
        self.assertIn('nom=%3Cb%3EH%C3%A9l%C3%A8ne%3C/b%3E', h)
        self.assertEqual(h.count('<li class="va"><span class="pastille-l"'), 2)


def ready(**kw):
    base = {"state": "ready", "note": None, "updating": False, "lines": 926069, "files": 2857, "tests": 669137,
            "languages": [{"name": "TypeScript", "lines": 891473, "files": 2732, "share": 0.963},
                          {"name": "JavaScript", "lines": 14686, "files": 23, "share": 0.016},
                          {"name": "HTML", "lines": 13646, "files": 20, "share": 0.015},
                          {"name": "SQL", "lines": 1296, "files": 53, "share": 0.0014},
                          {"name": "Python", "lines": 239, "files": 1, "share": 0.0003}],
            "other": {"doc": 153788, "data": 16784}, "skipped": {"big": 0, "binary": 0, "vendored": 3},
            "repos": [{"name": "api", "path": "/x/api", "branch": "develop", "sha": "a" * 40, "last_ts": T0, "lines": 900000,
                       "files": 2800, "tests": 600000, "share": 0.97, "other": {"doc": 0, "data": 0}, "error": None,
                       "languages": [{"name": "TypeScript", "lines": 880000, "files": 2700, "share": 0.98},
                                     {"name": "HTML", "lines": 20000, "files": 100, "share": 0.02}]},
                      {"name": "outil", "path": "/x/outil", "branch": "main", "sha": "b" * 40, "last_ts": T0, "lines": 26069,
                       "files": 57, "tests": 0, "share": 0.03, "other": {"doc": 0, "data": 0}, "error": None,
                       "languages": [{"name": "Python", "lines": 20000, "files": 1, "share": 0.77},
                                     {"name": "JavaScript", "lines": 6069, "files": 56, "share": 0.23}]}],
            "contributors": [{"name": "Camille", "commits": 1013, "added": 272691, "deleted": 17701, "share": 0.9},
                             {"name": "<b>Hélène</b>", "commits": 3, "added": 30299, "deleted": 2, "share": 0.1}],
            "period": {"commits": 1016, "added": 302990, "deleted": 17703, "authors": 2}}
    base.update(kw)
    return base


class CodeSection(unittest.TestCase):
    def test_nothing_without_repos(self):
        self.assertEqual(ui.code_block(None, "7"), "")
        self.assertEqual(ui.code_block({"state": "none"}, "7"), "")

    def test_pending_and_error(self):
        h = ui.code_block({"state": "pending", "note": None, "updating": True}, "7")
        self.assertIn('id="code"', h)
        self.assertIn("Comptage des lignes en cours", h)
        h = ui.code_block({"state": "error", "note": "git <est> introuvable", "updating": False}, "7")
        self.assertIn("Le code n'a pas pu être compté", plain(h))
        self.assertIn("git &lt;est&gt; introuvable", h)

    def test_total_languages_and_colours(self):
        h = ui.code_block(ready(), "7")
        t = plain(h)
        self.assertIn("926 069 lignes de code", re.sub(r"\s+", " ", t))
        self.assertIn("2 857 fichiers", t)
        self.assertIn("dont 669 137 lignes de tests (72 %)", t)
        self.assertIn("Hors code : 153 788 lignes de documentation, 16 784 de données et de réglages.", re.sub(r"\s+", " ", t))
        # trois langages nommés (au moins 1 %), le reste dans « Autres », en gris
        legend = re.findall(r'background:var\(--l(\d)\)"></span><span class="nom">([^<]+)<', h)
        self.assertEqual(legend, [("1", "TypeScript"), ("2", "JavaScript"), ("3", "HTML"), ("0", "Autres")])
        self.assertIn('aria-label="Langages : TypeScript 96 %, JavaScript 2 %, HTML 2 %, Autres &lt; 1 %"', h)
        # le tableau donne tous les langages
        self.assertIn("<th scope=\"row\">Python</th>", h)

    def test_a_language_keeps_its_colour_in_every_repo(self):
        h = ui.code_block(ready(), "7")
        repo = h[h.index("Lignes par dépôt"):h.index("Contributeurs")]
        self.assertIn('flex-grow:880000;background:var(--l1)" title="TypeScript', repo)
        self.assertIn('flex-grow:20000;background:var(--l3)" title="HTML', repo)
        self.assertIn('flex-grow:6069;background:var(--l2)" title="JavaScript', repo)
        self.assertIn('flex-grow:20000;background:var(--l0)" title="Python', repo)  # hors des langages nommés du projet
        self.assertIn("develop · dernier commit", plain(repo))
        self.assertIn("tests 67 %", plain(repo))
        self.assertIn("Python 77 %, JavaScript 23 %", plain(repo))  # le texte va du plus gros au plus petit

    def test_contributors_and_period(self):
        h = ui.code_block(ready(), "7", "Boutique", {"key": "30"})
        t = re.sub(r"\s+", " ", plain(h))
        self.assertIn("Sur 30 j : 1 016 commits de 2 auteurs, +302 990 et −17 703 lignes de code.", t)
        self.assertIn("Camille +272 691 −17 701", t)
        self.assertIn("1 013 commits · 90 % des lignes ajoutées", t)
        self.assertIn("&lt;b&gt;Hélène&lt;/b&gt;", h)
        self.assertNotIn("<b>Hélène", h)
        self.assertIn("Branches comptées : develop, main", t)
        t = plain(ui.code_block(ready(first_ts=T0), "7"))
        self.assertIn("Depuis le premier commit, le 6 décembre 2025 :", t)
        t = plain(ui.code_block(ready(contributors=[], period={"commits": 0, "added": 0, "deleted": 0, "authors": 0}), "jour",
                                "Boutique", {"key": "7"}))
        self.assertIn("Aucun commit sur 7 j.", t)
        t = plain(ui.code_block(ready(), "7", "Boutique", {"key": "dates", "du": "2026-11-01", "au": "2026-11-30"}))
        self.assertIn("Du 1er novembre 2026 au 30 novembre 2026 :", t)
        t = plain(ui.code_block(ready(), "7", "Boutique", {"key": "dates", "du": "2026-11-01", "au": ""}))
        self.assertIn("Depuis le 1er novembre 2026 :", t)

    def test_range_choice_keeps_the_page_period(self):
        h = ui.code_block(ready(), "hier", "Boutique", {"key": "30"})
        nav = h[h.index('aria-label="Plage des contributeurs"'):h.index("</nav>", h.index("Plage des contributeurs"))]
        self.assertIn('href="/p/Boutique/statistiques?periode=hier&amp;contrib=7#contributeurs"', nav)
        self.assertIn('href="/p/Boutique/statistiques?periode=hier#contributeurs">Depuis le début', nav)
        self.assertIn('contrib=30#contributeurs" aria-current="page">30 j', nav)
        self.assertIn('id="contributeurs"', h)
        # des dates au choix : un formulaire GET, sans jeton, qui garde la période de la page et revient à la section
        at = h.index('<details class="contrib-dates"')
        form = h[at:h.index("</details>", at)]
        self.assertNotIn(" open", form[:40])
        self.assertIn('<form method="get" action="/p/Boutique/statistiques#contributeurs">', form)
        self.assertIn('<input type="hidden" name="periode" value="hier">', form)
        self.assertIn('type="date" name="du"', form)
        self.assertNotIn("jeton", form)
        h = ui.code_block(ready(), "7", "Boutique", {"key": "dates", "du": "2026-11-01", "au": "2026-11-30"})
        self.assertIn('<details class="contrib-dates" open>', h)
        self.assertIn('name="du" value="2026-11-01"', h)
        self.assertNotIn('aria-current="page"', h[h.index("Plage des contributeurs"):h.index("</nav>", h.index("Plage des contributeurs"))])

    def test_page_period_links_keep_the_range(self):
        self.assertEqual(ui.contrib_query({"key": "debut"}), "")
        self.assertEqual(ui.contrib_query(None), "")
        self.assertEqual(ui.contrib_query({"key": "90"}), "&contrib=90")
        self.assertEqual(ui.contrib_query({"key": "dates", "du": "2026-11-01", "au": ""}), "&du=2026-11-01")
        self.assertIn('href="/p/B/statistiques?periode=30&amp;contrib=90"', ui.period_switch("/p/B/statistiques", "7", "&contrib=90"))

    def test_everyone_in_the_split_and_colours_follow_the_person(self):
        people = [{"name": "Lu", "commits": 4, "added": 600, "deleted": 0, "share": 0.6},
                  {"name": "Bo", "commits": 2, "added": 300, "deleted": 5, "share": 0.3},
                  {"name": "Zed", "commits": 1, "added": 60, "deleted": 0, "share": 0.06},
                  {"name": "Yan", "commits": 1, "added": 40, "deleted": 0, "share": 0.04},
                  {"name": "Rien", "commits": 1, "added": 0, "deleted": 9, "share": 0.0}]
        ranking = ["Bo", "Al", "Lu", "Cy", "Di", "Zed", "Yan", "Rien"]  # depuis le début : Bo d'abord, Zed et Yan au-delà de 5
        h = ui.code_block(ready(contributors=people, ranking=ranking,
                                period={"commits": 9, "added": 1000, "deleted": 14, "authors": 5}), "7", "B", {"key": "30"})
        part = h[h.index('id="contributeurs"'):]
        bar = part[part.index('class="langues"'):part.index("</div>", part.index('class="langues"'))]
        self.assertEqual(re.findall(r'background:var\(--l(\d)\)" title="([^:]+) :', bar),
                         [("1", "Bo"), ("3", "Lu"), ("0", "Autres")])
        self.assertIn("Autres : 100 lignes ajoutées (10 %)", bar)
        self.assertIn('aria-label="Lignes ajoutées : Bo 30 %, Lu 60 %, Autres 10 %"', bar)
        rows = re.findall(r'<li class="va"><span class="pastille-l" style="background:var\(--l(\d)\)"></span><div><div class="code-ligne"><a class="nom" href="[^"]+">([^<]+)<', part)
        self.assertEqual(rows, [("3", "Lu"), ("1", "Bo"), ("0", "Zed"), ("0", "Yan"), ("0", "Rien")])  # tous, du plus au moins

    def test_single_repo_says_its_branch_up_top(self):
        one = ready()["repos"][1]
        h = ui.code_block(ready(repos=[dict(one, share=1.0)]), "7")
        self.assertNotIn("Lignes par dépôt", h)
        self.assertIn("main · dernier commit", plain(h[:h.index("langues")]))
        self.assertIn("Branche comptée : main, telle que", plain(h))

    def test_colours_exist_in_both_themes(self):
        for n in range(6):
            self.assertEqual(ui.CSS.count("--l%d:" % n), 2, n)
        self.assertIn("forced-color-adjust:none", ui.CSS)


class FrontWiring(unittest.TestCase):
    def test_range_window_and_cache_folder(self):
        seen = []
        with mock.patch.object(F, "project_roots", return_value={"Boutique": "/x/boutique"}), \
                mock.patch.object(F.codestats, "project_code", side_effect=lambda *a, **k: seen.append((a, k)) or {"state": "none"}):
            F.code_of("Boutique", {"key": "30", "start": 10.0, "end": 20.0})
            F.code_of("Boutique", {"key": "debut", "start": None, "end": None})
            self.assertIsNone(F.code_of("Autre", {"key": "debut"}))
        self.assertEqual(seen[0][0], ("/x/boutique", 10.0, 20.0))
        self.assertEqual(seen[1][0], ("/x/boutique", None, None))
        self.assertEqual(seen[0][1]["cache_dir"], os.path.join(_DATA, "code"))

    def test_contrib_range_from_the_address(self):
        import datetime
        today = datetime.date(2026, 12, 11)
        mid = lambda d: time.mktime(datetime.date(*d).timetuple())  # noqa: E731
        r = F.contrib_range("/p/B/statistiques?periode=7", today)
        self.assertEqual((r["key"], r["start"], r["end"]), ("debut", None, None))
        r = F.contrib_range("/p/B/statistiques?contrib=30", today)
        self.assertEqual((r["key"], r["start"], r["end"]), ("30", mid((2026, 11, 12)), mid((2026, 12, 12))))
        r = F.contrib_range("/p/B/statistiques?contrib=365", today)
        self.assertEqual(r["start"], mid((2025, 12, 12)))
        self.assertEqual(F.contrib_range("/x?contrib=12", today)["key"], "debut")
        r = F.contrib_range("/x?contrib=30&du=2026-11-30&au=2026-11-01", today)  # les dates l'emportent, remises dans l'ordre
        self.assertEqual((r["key"], r["du"], r["au"]), ("dates", "2026-11-01", "2026-11-30"))
        self.assertEqual((r["start"], r["end"]), (mid((2026, 11, 1)), mid((2026, 12, 1))))
        r = F.contrib_range("/x?du=2026-11-01&au=", today)
        self.assertEqual((r["key"], r["end"], r["au"]), ("dates", None, ""))
        self.assertEqual(F.contrib_range("/x?du=pas-une-date", today)["key"], "debut")
        self.assertEqual(F.contrib_range("/x?du=0001-01-01", today)["key"], "debut")

    def test_contributor_page_wiring(self):
        seen = []
        with mock.patch.object(F, "project_roots", return_value={"Boutique": "/x/boutique"}), \
                mock.patch.object(F.codestats, "author_commits",
                                  side_effect=lambda *a, **k: seen.append((a, k)) or commits_data(1)):
            h = F.stats_contributor_page("Boutique", "Hélène", {"key": "30", "start": 1.0, "end": 2.0}, "hier", 1)
        self.assertEqual(seen[0][0], ("/x/boutique", "Hélène", 1.0, 2.0))
        self.assertIn("<h1>Hélène</h1>", h)
        with mock.patch.object(F, "project_roots", return_value={"Boutique": "/x/boutique"}), \
                mock.patch.object(F.codestats, "author_commits", side_effect=OSError("disque")):
            h = F.stats_contributor_page("Boutique", "Hélène", {"key": "debut"}, "7", 1)
        self.assertIn("la lecture a échoué : disque", h)

    def test_a_failure_never_breaks_the_page(self):
        with mock.patch.object(F, "project_roots", side_effect=OSError("disque")):
            r = F.code_of("Boutique", {"key": "debut"})
        self.assertEqual(r["state"], "error")
        self.assertIn("disque", r["note"])


if __name__ == "__main__":
    unittest.main()
