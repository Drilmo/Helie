"""Tests de la base de connaissances (kb) : ce qui entre dans l'index, une mise à jour à la fois, l'état pour le front.

Aucun appel à Ollama : il est simulé, absent ou présent. Les fichiers vont dans un dossier temporaire."""
import importlib.machinery
import importlib.util
import io
import json
import os

os.environ["HELIE_LANG"] = "fr"
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
_loader = importlib.machinery.SourceFileLoader("kb_tests", os.path.join(ROOT, "kb"))
_spec = importlib.util.spec_from_loader("kb_tests", _loader)
K = importlib.util.module_from_spec(_spec)
_loader.exec_module(K)


def no_ollama(*a, **kw):
    raise OSError("connection refused")


def fake_ollama(path, payload=None, timeout=120):
    """Un Ollama qui a le modèle et renvoie un vecteur par texte."""
    if path == "/api/tags":
        return {"models": [{"name": "bge-m3:latest"}]}
    return {"embeddings": [[1.0, 0.0, 0.0] for __ in payload["input"]]}


class Base(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix="helie-kb-")
        self.addCleanup(shutil.rmtree, self.base, True)
        for d in ("knowledge", "outputs", "project", "kb"):
            os.makedirs(os.path.join(self.base, d))
        p = mock.patch.object(K, "ollama", side_effect=no_ollama)
        p.start()
        self.addCleanup(p.stop)

    def put(self, rel, data):
        path = os.path.join(self.base, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(data)
        return path

    def con(self):
        c = K.connect(self.base)
        self.addCleanup(c.close)
        return c

    def quiet(self, fn, *a):
        with redirect_stdout(io.StringIO()) as out:
            r = fn(*a)
        return r, out.getvalue()


class TestArtifactsFilter(Base):
    def test_what_enters(self):
        words = "compte rendu de la tâche, décisions et conventions. " * 20
        self.put("outputs/t1/rapport.md", words)
        self.put("outputs/t1/sortie.txt", "ligne de journal\n" * 9000)            # plus de 128 Ko
        self.put("outputs/t1/mesures.json", '{"x": 1}\n' * 9000)                   # plus de 64 Ko
        self.put("outputs/t1/petit.json", '{"x": 1}')
        self.put("outputs/t1/run.log", "log")
        self.put("outputs/t1/heap.heapsnapshot", "{}")
        self.put("outputs/t1/outil.py", "def f():\n    return 1\n")
        self.put("outputs/t1/__pycache__/outil.cpython-312.pyc", "x")
        self.put("outputs/brouillons/note.md", words)
        self.put("kb/ignore.txt", "brouillons/\n")
        self.put("knowledge/donnees.json", '{"x": 1}\n' * 9000)                    # déposé par toi : gardé
        found = K.walk(self.base)
        self.assertEqual(found["outputs/t1/rapport.md"][1], 1)                     # par le sens aussi
        self.assertEqual(found["outputs/t1/sortie.txt"][1], 0)                     # mots-clés seulement
        self.assertEqual(found["outputs/t1/petit.json"][1], 0)
        self.assertEqual(found["outputs/t1/outil.py"][1], 0)
        for gone in ("mesures.json", "run.log", "heap.heapsnapshot"):
            self.assertNotIn("outputs/t1/" + gone, found)
        self.assertFalse([k for k in found if "__pycache__" in k or "brouillons" in k])
        self.assertEqual(found["knowledge/donnees.json"][1], 1)

    def test_bulk_data_folders_stay_out(self):
        for i in range(K.BULK_DATA_FILES):
            self.put("outputs/t1/etats/%04d.json" % i, '{"pas": %d}' % i)
        self.put("outputs/t1/etats/lisez-moi.md", "à quoi servent ces états " * 20)
        for i in range(K.BULK_DATA_FILES - 1):
            self.put("outputs/t2/mesures/%04d.json" % i, '{"pas": %d}' % i)
        self.put("knowledge/a/%s.json" % "x", "{}")
        found = K.walk(self.base)
        self.assertFalse([k for k in found if k.startswith("outputs/t1/etats/") and k.endswith(".json")])
        self.assertIn("outputs/t1/etats/lisez-moi.md", found)                      # le reste du dossier entre
        self.assertEqual(len([k for k in found if k.startswith("outputs/t2/mesures/")]), K.BULK_DATA_FILES - 1)

    def test_removed_files_leave_the_index(self):
        self.put("outputs/a.md", "premier compte rendu " * 50)
        b = self.put("outputs/b.md", "second compte rendu " * 50)
        con = self.con()
        self.quiet(K.index, con, self.base)
        os.remove(b)
        removed, __ = self.quiet(K.index, con, self.base)
        self.assertGreaterEqual(removed, 1)
        self.assertEqual([r[0] for r in con.execute("SELECT path FROM files")], ["outputs/a.md"])

    def test_compact_only_after_a_big_cleanup(self):
        self.put("outputs/a.md", "texte " * 300)
        con = self.con()
        self.quiet(K.index, con, self.base)
        self.assertFalse(K.compact(con, 10))
        with mock.patch.object(K, "COMPACT_MIN", 1):
            self.assertFalse(K.compact(con, 0))
            self.assertTrue(K.compact(con, 5))                                      # 5 retirés pour 1 restant


class TestUpdate(Base):
    def test_one_update_at_a_time(self):
        self.put("outputs/a.md", "texte " * 300)
        held = K.take_lock(self.base)
        self.addCleanup(held.close)
        self.assertTrue(K.updating(self.base))
        __, out = self.quiet(K.cmd_index, self.con(), self.base)
        self.assertIn("déjà", out)
        self.assertEqual(self.con().execute("SELECT COUNT(*) FROM files").fetchone()[0], 0)
        held.close()
        self.assertFalse(K.updating(self.base))

    def test_state_without_ollama(self):
        self.put("outputs/a.md", "texte " * 300)
        self.quiet(K.cmd_index, self.con(), self.base)
        st = K.read_state(self.base)
        self.assertEqual(st["phase"], "")
        self.assertTrue(st["ended"] >= st["started"])
        self.assertEqual(st["error"], "")
        self.assertIn("Ollama", st["vectors_skipped"])
        self.assertFalse(K.updating(self.base))

    def test_vectors_with_ollama(self):
        self.put("outputs/a.md", "texte " * 3000)
        with mock.patch.object(K, "ollama", side_effect=fake_ollama):
            __, out = self.quiet(K.cmd_index, self.con(), self.base)
            h = K.cmd_health(self.con(), self.base)
        self.assertIn("Vecteurs à jour", out)
        self.assertTrue(h["semantic"])
        self.assertEqual(h["vectors"], h["wanted"])
        self.assertGreater(h["wanted"], 1)
        st = K.read_state(self.base)
        self.assertEqual((st["phase"], st["error"], st["done"]), ("", "", h["wanted"]))

    def test_total_known_before_the_first_batch(self):
        self.put("outputs/a.md", "texte " * 3000)
        seen = []

        def spy(*a, **kw):
            seen.append(dict(K.read_state(self.base)))
            return fake_ollama(*a, **kw)
        with mock.patch.object(K, "ollama", side_effect=spy):
            self.quiet(K.cmd_index, self.con(), self.base)
        first = [st for st in seen if st.get("phase") == "vectors"][0]
        self.assertGreater(first["todo"], 0)
        self.assertEqual(first["done"], 0)

    def test_error_is_noted(self):
        self.put("outputs/a.md", "texte " * 300)
        with mock.patch.object(K, "index", side_effect=RuntimeError("disque plein")):
            with self.assertRaises(RuntimeError):
                self.quiet(K.cmd_index, self.con(), self.base)
        self.assertEqual(K.read_state(self.base)["error"], "disque plein")
        self.assertFalse(K.updating(self.base))


class TestHealth(Base):
    def test_empty_base(self):
        h = K.cmd_health(self.con(), self.base)
        self.assertEqual((h["files"], h["passages"], h["keywords"]), (0, 0, None))
        self.assertFalse(h["ollama"])
        self.assertFalse(h["semantic"])
        self.assertIn("Ollama", h["semantic_why"])

    def test_keywords_tried_for_real(self):
        self.put("outputs/a.md", "Coordination des enfants et fusion des pull requests. " * 30)
        con = self.con()
        self.quiet(K.index, con, self.base)
        h = K.cmd_health(con, self.base)
        self.assertTrue(h["keywords"])
        self.assertGreater(h["passages"], 0)
        self.assertEqual(h["vectors"], 0)
        self.assertGreater(h["wanted"], 0)
        json.dumps(h)                                                               # le front le lit en JSON

    def test_model_missing_and_off(self):
        def tags_only(path, payload=None, timeout=120):
            return {"models": [{"name": "autre:latest"}]}
        with mock.patch.object(K, "ollama", side_effect=tags_only):
            h = K.cmd_health(self.con(), self.base)
        self.assertTrue(h["ollama"])
        self.assertFalse(h["semantic"])
        self.assertIn("ollama pull bge-m3", h["semantic_why"])
        self.put("kb/embed-model", "off")
        h = K.cmd_health(self.con(), self.base)
        self.assertTrue(h["semantic_off"])


if __name__ == "__main__":
    unittest.main()
