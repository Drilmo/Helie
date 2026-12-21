"""Tests de l'onglet Contexte : l'état de la recherche (RAG) et son suivi, le tri des artefacts, la consolidation de la
mémoire, l'archivage d'un fichier de mémoire et overview.brief.json.

Ni Ollama, ni kb, ni session : tout ce qui sortirait du dossier temporaire est simulé."""
import importlib.util
import json
import os

os.environ["HELIE_LANG"] = "fr"
import re
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
_DATA = tempfile.mkdtemp(prefix="helie-contexte-")
os.environ["HELIE_DATA"] = _DATA
sys.path.insert(0, ROOT)
import memfile  # noqa: E402
import ui  # noqa: E402
_spec = importlib.util.spec_from_file_location("front_contexte", os.path.join(ROOT, "front.py"))
F = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(F)


def tearDownModule():
    shutil.rmtree(_DATA, ignore_errors=True)


def plain(h):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h)).replace("&#x27;", "'").replace("&quot;", '"')


HEALTHY = {"files": 10, "passages": 200, "keywords": True, "ollama": True, "semantic": True, "semantic_why": "",
           "semantic_off": False, "model": "bge-m3", "wanted": 150, "vectors": 150, "words_only": 3, "db_bytes": 2 << 20,
           "embed_ms": 120}


class Tmp(unittest.TestCase):
    def setUp(self):
        self.coord = tempfile.mkdtemp(prefix="helie-coord-")
        self.addCleanup(shutil.rmtree, self.coord, True)
        for d in ("outputs", "project", "kb"):
            os.makedirs(os.path.join(self.coord, d))

    def put(self, rel, data="x", age=3600):
        path = os.path.join(self.coord, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(data)
        t = time.time() - age
        os.utime(path, (t, t))
        return path

    def children(self, *kids):
        with open(os.path.join(self.coord, "overview.json"), "w", encoding="utf-8") as f:
            json.dump({"children": [{"name": n, "group": g} for n, g in kids]}, f)


class TestRagState(unittest.TestCase):
    def test_works_fully(self):
        st = F.rag_state(HEALTHY)
        self.assertEqual((st["kind"], st["pct"], st["actions"]), ("ok", 100, []))
        self.assertEqual(st["title"], "La recherche fonctionne entièrement")

    def test_ollama_down(self):
        h = dict(HEALTHY, ollama=False, semantic=False)
        st = F.rag_state(h, installed=True, auto=True)
        self.assertEqual((st["kind"], st["actions"]), ("watch", ["ollama"]))
        self.assertIn("rouvre de lui-même", st["text"])
        self.assertEqual(F.rag_state(h, installed=False)["actions"], [])
        self.assertIn("ollama.com", F.rag_state(h, installed=False)["text"])

    def test_model_missing_and_pulling(self):
        h = dict(HEALTHY, semantic=False, semantic_why="modèle absent, installe-le avec : ollama pull bge-m3")
        self.assertEqual(F.rag_state(h)["actions"], ["modele"])
        self.assertEqual(F.rag_state(h, pulling="bge-m3")["kind"], "run")

    def test_vectors_behind(self):
        h = dict(HEALTHY, vectors=30)
        st = F.rag_state(h)
        self.assertEqual((st["kind"], st["pct"], st["actions"]), ("watch", 20, ["maj"]))
        st = F.rag_state(h, {"running": True, "done": 40, "todo": 120})
        self.assertEqual((st["kind"], st["actions"]), ("run", []))
        self.assertIn("40 des 120", st["text"])
        st = F.rag_state(h, {"running": True, "phase": "vectors", "done": 0, "todo": 0})     # avant le premier lot
        self.assertIn("120 passages restent à calculer", st["text"])
        self.assertIn("lecture", F.rag_state(h, {"running": True, "phase": "index"})["text"])

    def test_broken_or_empty(self):
        self.assertEqual(F.rag_state({"error": "x"})["actions"], ["reconstruire"])
        self.assertEqual(F.rag_state(dict(HEALTHY, keywords=False))["kind"], "bad")
        self.assertEqual(F.rag_state(dict(HEALTHY, passages=0))["kind"], "none")
        self.assertEqual(F.rag_state(None)["actions"], ["verifier"])
        self.assertEqual(F.rag_state(dict(HEALTHY, semantic_off=True, semantic=False))["actions"], [])


class TestTend(unittest.TestCase):
    """Un passage du suivi : Ollama rouvert s'il le faut, la base mise à jour à son heure."""

    def setUp(self):
        F._KB_RUN.clear()
        F._OLLAMA["started"] = 0.0
        self.update = mock.patch.object(F, "kb_update").start()
        self.start = mock.patch.object(F, "ollama_start").start()
        mock.patch.object(F, "ollama_installed", return_value=True).start()
        mock.patch.object(F, "ollama_unit", return_value=False).start()
        mock.patch.object(F, "kb_progress", return_value={"running": False}).start()
        mock.patch.object(F, "rag_settings", return_value={"auto_ollama": True}).start()
        self.addCleanup(mock.patch.stopall)

    def health(self, **kw):
        return mock.patch.object(F, "kb_health", return_value=dict(HEALTHY, **kw))

    def test_reopens_ollama_once_per_delay(self):
        with self.health(ollama=False, semantic=False):
            self.assertEqual(F.kb_tend("/r", "/c", now=1000.0), "ollama")
            F._OLLAMA["started"] = 1000.0
            self.assertNotEqual(F.kb_tend("/r", "/c", now=1100.0), "ollama")
        self.start.assert_called_once()

    def test_not_when_turned_off(self):
        with self.health(ollama=False, semantic=False), \
                mock.patch.object(F, "rag_settings", return_value={"auto_ollama": False}):
            self.assertNotEqual(F.kb_tend("/r", "/c", now=1000.0), "ollama")
        with self.health(ollama=False, semantic=False, semantic_off=True):
            self.assertNotEqual(F.kb_tend("/r", "/c", now=1000.0), "ollama")
        self.start.assert_not_called()

    def test_update_rhythm(self):
        with self.health():
            self.assertEqual(F.kb_tend("/r", "/c", now=10000.0), "update")
            F._KB_RUN["/c"] = 10000.0
            self.assertEqual(F.kb_tend("/r", "/c", now=10000.0 + 300), "idle")            # à jour : toutes les 10 min
            self.assertEqual(F.kb_tend("/r", "/c", now=10000.0 + F.KB_EVERY), "update")
        F._KB_RUN["/c"] = 10000.0
        with self.health(vectors=10):                                                    # en retard : relancée plus tôt
            self.assertEqual(F.kb_tend("/r", "/c", now=10000.0 + F.KB_RETRY), "update")

    def test_checked_time_kept_after_an_update(self):
        F._KB.clear()
        calls = []
        with mock.patch.object(F, "run_script", side_effect=lambda *a, **kw: calls.append(1) or (0, json.dumps(HEALTHY))):
            mock.patch.stopall()                                     # le vrai kb_health, avec run_script simulé
            self.update = mock.patch.object(F, "kb_update").start()
            mock.patch.object(F, "ollama_installed", return_value=True).start()
            mock.patch.object(F, "kb_progress", return_value={"running": False}).start()
            mock.patch.object(F, "rag_settings", return_value={"auto_ollama": True}).start()
            before = time.time()
            self.assertEqual(F.kb_tend("/r", "/c", now=1e9), "update")
            got = F.kb_cached("/c")
            self.assertGreaterEqual(got["checked"], before)          # jamais 0 : la page dirait « 1er janv. »
            F.kb_health("/r", "/c")                                  # relue après la mise à jour, malgré le délai
            self.assertEqual(len(calls), 2)
            F.kb_health("/r", "/c")
            self.assertEqual(len(calls), 2)
        F._KB.clear()

    def test_running_or_broken(self):
        with self.health(), mock.patch.object(F, "kb_progress", return_value={"running": True}):
            self.assertEqual(F.kb_tend("/r", "/c", now=1e6), "running")
        with mock.patch.object(F, "kb_health", return_value={"error": "x"}):
            self.assertEqual(F.kb_tend("/r", "/c", now=1e6), "error")
        self.update.assert_not_called()


class TestProgress(Tmp):
    def test_running_only_while_its_process_lives(self):
        path = os.path.join(self.coord, "kb", "state.json")
        with open(path, "w") as f:
            json.dump({"pid": os.getpid(), "ended": None, "phase": "vectors", "done": 3, "todo": 9}, f)
        self.assertTrue(F.kb_progress(self.coord)["running"])
        with open(path, "w") as f:
            json.dump({"pid": os.getpid(), "ended": time.time()}, f)
        self.assertFalse(F.kb_progress(self.coord)["running"])
        os.remove(path)
        self.assertFalse(F.kb_progress(self.coord)["running"])

    def test_rebuild_moves_the_base_to_the_trash(self):
        self.put("kb/index.sqlite", "base")
        with mock.patch.object(F, "kb_update") as up:
            ok, __ = F.kb_rebuild("/r", self.coord)
        self.assertTrue(ok)
        up.assert_called_once()
        self.assertFalse(os.path.exists(os.path.join(self.coord, "kb", "index.sqlite")))
        self.assertTrue(any(n.endswith("index.sqlite") for n in os.listdir(os.path.join(self.coord, "corbeille"))))


class TestSort(Tmp):
    def test_what_is_proposed(self):
        self.put("outputs/t1/rapport.md", "compte rendu")
        self.put("outputs/t1/run.log", "log " * 10)
        self.put("outputs/t1/mesures.json", "{}" * 40000)                         # plus de 64 Ko
        self.put("outputs/t1/petit.json", "{}")
        self.put("outputs/archives-tmp/a/b.txt", "brouillon")
        self.put("outputs/t2/__pycache__/x.pyc", "c")
        self.put("outputs/t2/copie.md", "compte rendu", age=60 * 60)               # copie exacte, plus récente
        self.put("outputs/t2/frais.log", "en cours", age=10)                       # écrit à l'instant : laissé
        self.put("outputs/encours/run.log", "log")                                 # enfant en cours : laissé
        self.put("outputs/t1/rapport.md", "compte rendu", age=2 * 3600)
        scan = F.tri_scan(self.coord, busy=["encours"])
        ids = {g["id"]: g for g in scan["groups"]}
        self.assertEqual(set(ids), {"t:archives-tmp", "cache", "raw", "dup"})
        self.assertEqual(ids["cache"]["paths"], [os.path.join("t2", "__pycache__")])
        self.assertEqual(sorted(ids["raw"]["paths"]), [os.path.join("t1", "mesures.json"), os.path.join("t1", "run.log")])
        self.assertEqual([t for t, __ in ids["raw"]["where"]], ["t1"])
        self.assertEqual(ids["dup"]["paths"], [os.path.join("t2", "copie.md")])        # la plus ancienne reste
        self.assertEqual(scan["busy"], ["encours"])
        self.assertTrue(scan["complete"])

    def test_bulk_data_folders(self):
        for i in range(F.TRI_BULK):
            self.put("outputs/t1/etats/%04d.json" % i, '{"pas": %d}' % i)
        self.put("outputs/t1/etats/lisez-moi.md", "à quoi servent ces états")
        for i in range(F.TRI_BULK - 1):
            self.put("outputs/t2/mesures/%04d.json" % i, '{"pas": %d}' % (i + 1000))
        ids = {g["id"]: g for g in F.tri_scan(self.coord)["groups"]}
        self.assertEqual(ids["bulk"]["count"], F.TRI_BULK)
        self.assertEqual((ids["bulk"]["dirs"], ids["bulk"]["where"][0][0]), (1, "t1"))
        self.assertFalse([p for p in ids["bulk"]["paths"] if not p.startswith(os.path.join("t1", "etats"))])
        count, __, trash = F.tri_apply(self.coord, {"bulk"})
        self.assertEqual(count, F.TRI_BULK)
        self.assertTrue(os.path.isfile(os.path.join(self.coord, "outputs", "t1", "etats", "lisez-moi.md")))  # il reste
        self.assertEqual(len(os.listdir(os.path.join(self.coord, "outputs", "t2", "mesures"))), F.TRI_BULK - 1)

    def test_apply_moves_only_the_choice(self):
        self.put("outputs/t1/run.log", "log")
        self.put("outputs/tmp/x.txt", "x")
        count, size, trash = F.tri_apply(self.coord, {"raw"})
        self.assertEqual(count, 1)
        self.assertTrue(os.path.isfile(os.path.join(trash, "t1", "run.log")))
        self.assertFalse(os.path.exists(os.path.join(self.coord, "outputs", "t1", "run.log")))
        self.assertTrue(os.path.exists(os.path.join(self.coord, "outputs", "tmp", "x.txt")))
        self.assertEqual(F.tri_apply(self.coord, {"raw"}), (0, 0, ""))

    def test_busy_children(self):
        self.children(("a", "En cours"), ("b", "Résolu"), ("c", "Arrêté"))
        self.assertEqual(F.busy_children(self.coord), ["a", "c"])


class TestOutputs(Tmp):
    def test_counts_everything_and_keeps_the_most_recent(self):
        for i in range(150):
            self.put("outputs/t%d/f%03d.md" % (i % 7, i), "x" * i, age=10000 - i * 10)
        a = F.outputs_info(os.path.join(self.coord, "outputs"), keep=20)
        self.assertEqual((a["files"], a["dirs"], a["complete"]), (150, 7, True))
        self.assertEqual(a["size"], sum(range(150)))
        self.assertEqual([f["name"] for f in a["recent"]][:3], ["f149.md", "f148.md", "f147.md"])
        self.assertEqual(len(a["recent"]), 20)
        self.assertEqual(a["recent"][0]["by"], "t2")

    def test_context_shows_the_real_count(self):
        now = time.time()
        recent = [{"rel": "t1/r%d.md" % i, "name": "r%d.md" % i, "by": "t1", "size": 10, "mtime": now - i} for i in range(60)]
        info = {"memory": [], "tree": [], "outputs": recent, "outputs_total": 14999, "outputs_size": 749 << 20, "linked": [],
                "index_limit": 16384, "total": 16000, "complete": True, "instructions": 0}
        t = plain(ui.context("p", info, "jeton", None, now=now))
        self.assertIn("Artéfacts · 14 999", t)
        self.assertIn("Voir les 14 999 artéfacts", t)
        self.assertIn("Les 60 plus récents", t)
        self.assertIn("16 000 fichiers et dossiers", t)
        self.assertIn("hors journaux et données brutes", t)
        h = ui.context("p", dict(info, consolidate={"files": 9, "tasks_done": 30, "tasks_busy": [], "index_size": 1,
                                                     "index_pct": 1, "advised": True, "asked": None}), "jeton", None, now=now)
        bars = re.findall(r'<div class="rangee actions-groupe">(.*?)</div>', h)
        self.assertEqual(len(bars), 3)                                        # Mémoire, Fichiers, Artéfacts
        self.assertEqual(h.count('class="bouton action"'), 5)
        self.assertIn('/p/p/tri"', bars[2])
        self.assertIn("conseillé", plain(bars[0]))
        for bar in bars:                                                      # en tête : avant la liste de la section
            self.assertLess(h.index(bar), h.index('<ul class="panneau serre">', h.index(bar)))
        info.update(outputs=recent[:3], outputs_total=3)
        t = plain(ui.context("p", info, "jeton", None, now=now))
        self.assertNotIn("Voir les", t)
        self.assertNotIn("Les 60 plus récents", t)


class TestConsolidate(Tmp):
    def test_info_and_request(self):
        self.children(("encours", "En cours"), ("fini", "Résolu"))
        for name in ("tache-encours", "tache-fini", "tache-vieux", "regles"):
            memfile.new(self.coord, name, "project", "sujet " + name)
        info = F.consolidate_info(self.coord)
        self.assertEqual((info["files"], info["tasks_done"], info["tasks_busy"]), (4, 2, ["tache-encours.md"]))
        self.assertFalse(info["advised"])
        text = F.consolidate_request(self.coord, info)
        self.assertIn("tache-encours.md", text)
        self.assertIn("coord/memory.sh archive", text)
        self.assertIn("N'efface jamais", text)
        self.assertIn(str(F.MEMORY_INDEX_LIMIT), text)
        with mock.patch.object(F, "CONSOLIDATE_TASKS", 2):                 # deux tâches finies : de quoi consolider
            self.assertTrue(F.consolidate_info(self.coord)["advised"])
        with mock.patch.object(F, "CONSOLIDATE_TASKS", 3):
            self.assertFalse(F.consolidate_info(self.coord)["advised"])

    def test_not_advised_once_consolidated(self):
        for i in range(60):                                                  # les fichiers par thème qu'elle a laissés
            memfile.new(self.coord, "theme-%d" % i, "project", "thème %d" % i)
        memfile.new(self.coord, "tache-fini", "project", "fini")
        index = os.path.join(self.coord, "project", "MEMORY.md")
        with open(index, "a", encoding="utf-8") as f:                        # rempli à 90 %, sous sa limite
            f.write("x" * max(0, int(F.MEMORY_INDEX_LIMIT * 0.9) - os.path.getsize(index)))
        self.assertFalse(F.consolidate_info(self.coord)["advised"])
        with open(index, "a", encoding="utf-8") as f:                        # au-delà de sa limite
            f.write("x" * (F.MEMORY_INDEX_LIMIT // 5))
        self.assertTrue(F.consolidate_info(self.coord)["advised"])

    def test_archive(self):
        memfile.new(self.coord, "tache-a", "project", "a")
        memfile.new(self.coord, "tache-b", "project", "b")
        done = memfile.archive(self.coord, ["tache-a"])
        self.assertTrue(os.path.isfile(done[0][1]))
        index = open(os.path.join(self.coord, "project", "MEMORY.md"), encoding="utf-8").read()
        self.assertNotIn("tache-a.md", index)
        self.assertIn("tache-b.md", index)
        with self.assertRaises(ValueError):
            memfile.archive(self.coord, ["MEMORY.md"])
        with self.assertRaises(ValueError):
            memfile.archive(self.coord, ["absent"])


class TestBrief(unittest.TestCase):
    def test_keeps_the_recent_resolved_only(self):
        with open(os.path.join(ROOT, "templates", "coord", "overview.py"), encoding="utf-8") as f:
            ns = {"__name__": "overview_brief"}
            exec(compile(f.read(), "overview.py", "exec"), ns)
        kids = [{"name": "r%d" % i, "group": "Résolu", "activeAt": float(i)} for i in range(15)]
        kids += [{"name": "actif", "group": "En cours", "startedAt": 5000}]
        b = ns["brief"]({"launch": {"x": 1}, "children": kids})
        names = [c["name"] for c in b["children"]]
        self.assertEqual(len(names), ns["BRIEF_RESOLVED"] + 1)
        self.assertIn("actif", names)
        self.assertNotIn("r0", names)
        self.assertIn("r14", names)
        self.assertEqual(b["resolved_hidden"], 15 - ns["BRIEF_RESOLVED"])
        self.assertEqual(b["launch"], {"x": 1})


class TestPages(unittest.TestCase):
    def rag(self, **kw):
        h = dict(HEALTHY, checked=time.time() - 30, **kw)
        return {"health": h, "progress": {"running": False, "ended": time.time() - 120}, "state": F.rag_state(h),
                "auto": True, "installed": True}

    def test_rag_section(self):
        t = plain(ui.rag_section("p", self.rag(), "jeton", time.time()))
        for words in ("Recherche dans la base", "La recherche fonctionne entièrement", "Par mots-clés", "fonctionne, modèle bge-m3",
                      "100&nbsp;%", "Si la recherche a un souci", "coord/kb.sh index", "Rouvrir Ollama s'il s'arrête"):
            self.assertIn(words, t)
        t = plain(ui.rag_section("p", self.rag(ollama=False, semantic=False, semantic_why="Ollama ne répond pas"), "jeton", time.time()))
        self.assertIn("Ouvrir Ollama", t)
        self.assertNotIn("<button", ui.rag_section("p", self.rag(ollama=False, semantic=False), "", time.time()))  # sans jeton

    def test_banner_only_when_it_does_not_work(self):
        self.assertEqual(ui.rag_banner("p", self.rag()), "")
        self.assertIn("Voir la recherche", plain(ui.rag_banner("p", self.rag(keywords=False))))

    def test_sort_page(self):
        scan = {"groups": [{"id": "t:archives-tmp", "kind": "temp", "label": "archives-tmp", "count": 3, "size": 3 << 20, "paths": ["archives-tmp"]},
                           {"id": "cache", "kind": "cache", "label": "", "count": 4, "size": 4096, "paths": ["a/__pycache__", "b/__pycache__"], "where": []},
                           {"id": "raw", "kind": "raw", "label": "", "count": 9, "size": 9 << 20, "paths": ["t1/run.log"], "where": [("t1", 9 << 20)]},
                           {"id": "bulk", "kind": "bulk", "label": "", "count": 8000, "size": 3 << 20, "paths": ["t9/e/1.json"],
                            "where": [("t9", 3 << 20)], "dirs": 8},
                           {"id": "dup", "kind": "dup", "label": "", "count": 2, "size": 2048, "paths": ["a/x.md", "b/y.md"]}],
                "count": 5, "size": (3 << 20) + 2048, "complete": False, "busy": ["encours"]}
        h = ui.sort_page("p", scan, "jeton", None)
        t = plain(h)
        self.assertEqual(h.count('name="g"'), 5)
        self.assertEqual(h.count('<ul class="panneau connecteurs">'), 3)        # caches et dossiers temporaires, brut et masse
        self.assertIn("8 dossiers d'au moins 200 fichiers de données chacun", plain(h))
        self.assertIn("Surtout dans : t1 9,0 Mo", plain(h))
        for words in ("Trier les artéfacts", "archives-tmp/", "Copies exactes", "Mettre la sélection à la corbeille",
                      "25 secondes", "encours", "rien n'est effacé"):
            self.assertIn(words, t)
        self.assertIn("Rien à trier", plain(ui.sort_page("p", {"groups": [], "count": 0, "size": 0}, "jeton", None)))

    def test_consolidate_page(self):
        info = {"files": 630, "tasks_done": 400, "tasks_busy": ["tache-a.md"], "index_size": 15000, "index_pct": 91, "asked": None}
        t = plain(ui.consolidate_page("p", info, "send", "jeton", None))
        self.assertIn("Demander la consolidation", t)
        self.assertIn("tache-a.md", t)
        self.assertIn("Ça consomme des tokens", t)
        self.assertIn("Démarrer et consolider", plain(ui.consolidate_page("p", info, "start", "jeton", None)))
        self.assertNotIn("Demander la consolidation", plain(ui.consolidate_page("p", dict(info, asked=30), "send", "jeton", None)))
        self.assertIn("terminal", plain(ui.consolidate_page("p", info, "terminal", "jeton", None)))


if __name__ == "__main__":
    unittest.main()
