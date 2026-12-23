"""Tests du relais vers le coordinateur (front.py) : python3 -m unittest discover tests (non installés).

Aucun appel à claude, gh ni au réseau : tout ce que front.py va chercher hors du dossier du projet est remplacé."""
import importlib.util
import json
import os
import shutil

os.environ["HELIE_LANG"] = "fr"  # ces tests lisent le français ; test_i18n vérifie l'anglais
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
_DATA = tempfile.mkdtemp(prefix="helie-relais-")
os.environ["HELIE_DATA"] = _DATA  # avant l'import : front.py y range ses fichiers
_spec = importlib.util.spec_from_file_location("front_relais", os.path.join(ROOT, "front.py"))
F = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(F)

REAL_ACTIVITY = F.activity_of  # les tests la remplacent
FMT = "%Y-%m-%dT%H:%M:%S"
SLUG = "p"
B = time.mktime(time.strptime("2026-12-06T19:51:01", FMT))   # le superviseur écrit l'événement
SENT = B + 38                                                 # le front le remet
ENDED = B + 79                                                # le coordinateur finit son tour
LIBRE = ENDED + F.RELAY_GRACE                                 # l'enfant aurait été rendu
DUE = LIBRE + F.RELAY_REMIND                                  # le rappel est dû


def iso(t):
    return time.strftime(FMT, time.localtime(t))


def row(t, event, child="t4-a7", detail="conflit sur CHANGELOG.md"):
    return {"t": iso(t), "child": child, "event": event, "detail": detail}


def kid(name="t4-a7", **kw):
    c = {"name": name, "title": "A7 : vue de reprise", "group": "En attente de toi", "state": "done",
         "mergeError": "conflit sur CHANGELOG.md", "activeAt": iso(B - 600)}
    c.update(kw)
    return c


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.coord = os.path.join(self._tmp.name, "coord")
        self.root = os.path.join(self._tmp.name, "root")
        os.makedirs(os.path.join(self.coord, "children", "t4-a7"))
        os.makedirs(self.root)
        F._EVENT_ROWS.clear()
        self.act = "idle"
        self.watch = ""
        patches = [
            mock.patch.object(F, "projects", lambda: [(SLUG, self.coord)]),
            mock.patch.object(F, "project_roots", lambda: {SLUG: self.root}),
            mock.patch.object(F, "coordinator_session", lambda root, force=False, wait=True: {"sessionId": "coord"}),
            mock.patch.object(F, "activity_of", lambda s: self.act),
            mock.patch.object(F, "config_line", lambda root, key: self.watch if key == "PR_WATCH" else ""),
            mock.patch.object(F, "asks_of", lambda slug: {}),
            mock.patch.object(F, "accounts", lambda force=False: {}),
            mock.patch.object(F, "claude", mock.Mock(side_effect=RuntimeError("claude appelé"))),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self._tmp.cleanup)

    # --- fabrication du projet -------------------------------------------------
    def log(self, rows, seen=None, batches=None):
        with open(os.path.join(self.coord, "events.log"), "w", encoding="utf-8") as f:
            for r in rows:
                f.write((json.dumps(r, ensure_ascii=False) if isinstance(r, dict) else r) + "\n")
        with open(os.path.join(self.coord, "events.offset"), "w") as f:
            f.write("%d\n" % (len(rows) if seen is None else seen))
        F.relay_save(self.coord, batches if batches is not None else [])
        F._EVENT_ROWS.clear()  # deux écritures dans le même tic d'horloge ont mêmes date et taille : cache périmé

    def batch(self, lo, hi, at=SENT, ended=ENDED):
        return {"from": lo, "upto": hi, "at": at, "ended": ended}

    def overview(self, *kids):
        data = {"children": list(kids) or [kid()]}
        with open(os.path.join(self.coord, "overview.json"), "w", encoding="utf-8") as f:
            json.dump(data, f)
        return data

    def toi(self, text, at, child="t4-a7"):
        path = os.path.join(self.coord, "children", child, "TOI")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        os.utime(path, (at, at))

    def a7(self, **kw):
        """Le cas réel : l'événement part, le tour du coordinateur finit, l'enfant ne bouge pas."""
        self.log([row(B, "merge_refused"), row(B, "ci_failed")], batches=[self.batch(0, 2)], **kw)
        self.overview()

    def view(self, now, data=None):
        with mock.patch.object(F.time, "time", return_value=now):
            out = F.with_relay(SLUG, data or self.overview())
        return out["children"][0]

    def rows_on_disk(self):
        with open(os.path.join(self.coord, "events.log"), encoding="utf-8") as f:
            return [json.loads(ln) for ln in f.read().split("\n") if ln]

    def remind(self, now):
        with mock.patch.object(F.time, "time", return_value=now):
            return F.relay_remind(SLUG, self.root, self.coord, now)

    def reminders(self):
        return [r for r in self.rows_on_disk() if r.get("event") == "rappel"]


class TestCoordinateurBloque(Base):
    """Le coordinateur arrêté sur une question ou une autorisation t'attend autant qu'un enfant."""

    def waits(self, session, live=None, **child):
        self.overview(kid(**dict({"group": "En cours", "mergeError": None}, **child)))
        with mock.patch.object(F, "coordinator_session", lambda root, force=False, wait=True: session), \
                mock.patch.object(F, "asks_of", lambda slug: live or {}):
            items = [i for i in F.waiting_items() if "/coordinateur/" in i["key"]]
            glob = F.global_info()
            with mock.patch.object(F, "autoswitch_info", lambda: None), mock.patch.object(F, "helie_info", lambda: None), \
                    mock.patch.object(F, "notify_state", lambda: {}):
                home = F.index_page(True)
        return items, glob, home

    def test_question_autorisation_ou_rien(self):
        base = {"sessionId": "coord", "kind": "background", "state": "blocked", "pid": 1, "status": "idle"}
        ask = {"coord": [{"id": "0" * 8, "session_id": "coord", "tool_name": "Bash", "tool_input": {"command": "ls"}}]}
        for session, live, key, said, told in (
                (base, None, "p/coordinateur/attend", "Le coordinateur attend ta réponse", "attend ta réponse"),
                (dict(base, pid=None, status=None), None, "p/coordinateur/attend", "Le coordinateur attend ta réponse", "attend ta réponse"),
                (dict(base, status="waiting", waitingFor="input needed"), None, "p/coordinateur/attend",
                 "Le coordinateur attend ta réponse", "attend ta réponse"),
                (dict(base, status="waiting", waitingFor="permission prompt"), None, "p/coordinateur/permission",
                 "Le coordinateur attend ton autorisation", "attend une autorisation"),
                (base, ask, "p/coordinateur/autorisation", "Le coordinateur demande", "attend une autorisation")):
            self.act = "blocked"
            items, glob, home = self.waits(session, live)
            self.assertEqual([i["key"] for i in items], [key])
            self.assertIn(said, items[0]["body"])
            self.assertTrue(items[0]["url"].startswith("/p/p/coordinateur"))
            self.assertEqual((glob["waiting"], glob["projects"][0]["waiting"]), (1, 1))  # compté une seule fois
            self.assertIn("1&nbsp;coordinateur attend ta réponse.", home)
            self.assertIn('<ul class="panneau urgent"><li><a class="ligne va" href="/p/p/coordinateur">', home)
            self.assertIn("p, " + told, home)
            self.assertIn("coordinateur en attente de toi</span>, 1 en cours", home)
        for act in ("busy", "idle", "asleep", "terminal", "none"):
            self.act = act
            items, glob, home = self.waits(base if act != "none" else None)
            self.assertEqual((items, glob["waiting"]), ([], 0), act)
            self.assertNotIn("panneau urgent", home)

    def test_une_seule_attente_quand_il_te_laisse_un_enfant(self):
        self.act = "blocked"
        base = {"sessionId": "coord", "kind": "background", "state": "blocked", "pid": 1, "status": "idle"}
        name = kid()["name"]
        toi = os.path.join(self.coord, "children", name, "TOI")
        os.makedirs(os.path.dirname(toi), exist_ok=True)
        with open(toi, "w", encoding="utf-8") as f:
            f.write("Postgres ou SQLite ?\n")
        os.utime(toi, (5000, 5000))
        prompt = dict(base, waitingFor="permission prompt")
        for began, session, child, keys, count in (
                (4000, base, {}, [], 1),  # il te l'a laissé pendant le tour qu'il vient de finir : une seule réponse à donner
                (6000, base, {}, ["p/coordinateur/attend"], 2),  # il te l'a laissé hier : sa question est une autre
                (0, base, {}, ["p/coordinateur/attend"], 2),  # conversation illisible : dans le doute, on le dit
                (4000, base, {"relayFrom": "rappel"}, ["p/coordinateur/attend"], 2),
                (4000, base, {"group": "Prêt pour relecture"}, ["p/coordinateur/attend"], 1),
                (4000, prompt, {}, ["p/coordinateur/permission"], 2)):
            with mock.patch.object(F, "thread_reader", lambda path: (mock.Mock(turn_at=began), "1")):
                items, glob, _home = self.waits(session, **dict({"group": "En attente de toi", "relayBack": True}, **child))
            self.assertEqual(([i["key"] for i in items], glob["waiting"]), (keys, count), (began, child))

    def test_la_demande_d_une_autre_session_ne_le_cache_pas(self):
        self.act = "blocked"
        ask = {"neuve": [{"id": "0" * 8, "session_id": "neuve", "tool_name": "Bash", "tool_input": {"command": "ls"}}]}
        items, glob, _home = self.waits({"sessionId": "coord", "state": "blocked", "pid": 1, "status": "idle"}, ask)
        self.assertEqual([i["key"] for i in items], ["p/coordinateur/attend", "p/coordinateur/autorisation"])
        self.assertEqual(glob["waiting"], 2)

    def test_projet_en_pause(self):
        self.act = "blocked"
        with open(os.path.join(self.coord, "PAUSED"), "w", encoding="utf-8"):
            pass
        self.assertEqual(self.waits({"sessionId": "coord", "state": "blocked"})[0], [])


class TestCoordinateurEnEchec(Base):
    """Le coordinateur dont la session s'est arrêtée sur une erreur : signalé, et vraiment remis au travail."""
    FAILED = {"id": "c0", "sessionId": "coord", "kind": "background", "state": "failed", "pid": None, "status": None}
    OPEN = dict(FAILED, pid=1, status="idle")  # une erreur de l'API finit le tour : la session reste ouverte
    waits = TestCoordinateurBloque.waits

    def outbox(self, **row):
        with open(F.outbox_path(self.coord), "w", encoding="utf-8") as f:
            json.dump({"coordinateur": [dict({"id": "a" * 12, "text": "t", "at": 1}, **row)]} if row else {}, f)

    def keys(self, session):
        self.act = REAL_ACTIVITY(session)
        return [i["key"] for i in self.waits(session)[0]]

    def test_signale_partout(self):
        for session in (self.FAILED, self.OPEN):
            self.act = REAL_ACTIVITY(session)
            items, glob, home = self.waits(session)
            self.assertEqual([(i["key"], i["title"], i["url"]) for i in items],
                             [("p/coordinateur/echec", "p : le coordinateur s'est arrêté", "/p/p/coordinateur#raison")])
            self.assertEqual((glob["waiting"], glob["projects"][0]["waiting"]), (1, 1))
            self.assertIn("p, arrêté sur une erreur", home)
            self.assertIn("coordinateur arrêté sur une erreur</span>, 1 en cours", home)
            with mock.patch.object(F, "coordinator_session", lambda root, force=False, wait=True: session):
                page = F.project_page(SLUG, self.coord, True)
            self.assertIn("Il s&#x27;est arrêté sur une erreur : relance-le depuis son fil.", page)

    def test_rien_a_signaler(self):
        for state in ("working", "done", "stopped"):  # working sans processus : Claude Code est en train de le relancer
            self.assertEqual(self.keys(dict(self.FAILED, state=state)), [], state)
        self.assertEqual(self.keys(dict(self.OPEN, status="busy")), [])  # il a repris
        for row in ({"state": "queued"}, {"state": "sending"}, {"state": "sent", "sent_at": time.time()}):
            self.outbox(**row)
            self.assertEqual(self.keys(self.FAILED), [], row)  # un message va le relancer
        for row in ({"state": "failed"}, {"state": "sent", "sent_at": time.time() - F.BOX_NEXT - 1}):
            self.outbox(**row)
            self.assertEqual(self.keys(self.FAILED), ["p/coordinateur/echec"], row)
        self.outbox()
        with open(os.path.join(self.coord, "PAUSED"), "w", encoding="utf-8"):
            pass
        self.assertEqual(self.keys(self.FAILED), [])

    def thread(self, session):
        self.act = REAL_ACTIVITY(session)
        with mock.patch.object(F, "coordinator_session", lambda root, force=False, wait=True: session), \
                mock.patch.object(F, "thread_reader", lambda path: (None, "0")), \
                mock.patch.object(F, "sessions", lambda *a, **k: [session]), mock.patch.object(F, "asks_of", lambda slug: {}):
            return F.chat_view(SLUG, self.root, self.coord, "coordinateur")

    def test_le_fil_propose_de_le_relancer(self):
        for session in (self.FAILED, self.OPEN):
            view = self.thread(session)
            self.assertIn("arrêtée sur une erreur", view["status"])
            self.assertEqual(view["statusKind"], "stop")  # ni « terminé » ni « endormi »
            block = F.ui.reason_block(SLUG, "coordinateur", view["why"], view["resumable"], "T")
            self.assertIn('name="action" value="relancer"', block)
            self.assertIn("Relancer cette session", block)
        self.outbox(state="queued")
        self.assertIsNone(self.thread(self.FAILED)["why"])
        self.assertIsNone(self.thread(dict(self.OPEN, state="done"))["why"])

    def test_le_bouton_lui_ecrit_au_lieu_de_le_rouvrir(self):
        started = []

        def press(session):
            self.act = REAL_ACTIVITY(session)
            with mock.patch.object(F, "coordinator_session", lambda root, force=False, wait=True: session), \
                    mock.patch.object(F, "start_coordinator", lambda root, first: started.append(first) or (True, "")):
                return F.resume_coordinator(self.root, self.coord)
        for session in (self.FAILED, self.OPEN):
            self.outbox()
            self.assertTrue(press(session)[0])
            self.assertTrue(press(session)[0])  # un second appui n'écrit pas deux fois
            rows = F.outbox(self.coord)["coordinateur"]
            self.assertEqual([r["text"] for r in rows], [F._(F.BROKE_TEXT)])
        self.outbox()
        with open(os.path.join(self.coord, "PAUSED"), "w", encoding="utf-8"):
            pass
        ok, why = press(self.FAILED)
        self.assertEqual((ok, F.outbox(self.coord)), (False, {}))
        self.assertIn("lève la pause", why)
        self.assertEqual(started, [])
        with mock.patch.dict(F._SESS, {"lost": 1.0}):  # liste illisible : rien n'est rouvert à l'aveugle
            self.assertFalse(press(None)[0])
        self.assertEqual(started, [])
        press(dict(self.FAILED, state="stopped"))  # arrêté par toi : sa session est rouverte, comme avant
        self.assertEqual(started, [""])

    def test_un_enfant_en_echec_confie_au_coordinateur(self):
        for group, said, kind in (("Chez le coordinateur", "Transmis au coordinateur", "relay"),
                                  ("En attente de toi", "arrêtée sur une erreur", "stop")):
            self.act = REAL_ACTIVITY(self.OPEN)
            data = {"children": [kid(group=group, state="failed", mergeError=None)]}
            with mock.patch.object(F, "find_session", lambda *a, **k: self.OPEN), mock.patch.object(F, "sessions", lambda *a, **k: []), \
                    mock.patch.object(F, "with_relay", lambda slug, d: data), \
                    mock.patch.object(F, "thread_reader", lambda path: (None, "0")):
                view = F.chat_view(SLUG, self.root, self.coord, "t4-a7")
            self.assertIn(said, view["status"])
            self.assertEqual(view["statusKind"], kind)


class TestListeDesSessions(unittest.TestCase):
    """La liste des sessions quand « claude agents » échoue, et pour ce que toutes les pages montrent."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="helie-sessions-")
        self.addCleanup(shutil.rmtree, self.tmp)
        self.now, self.answers, self.calls = 1000.0, [], 0
        for p in (mock.patch.object(F, "_SESS", {"t": 0.0, "data": []}),
                  mock.patch.object(F, "SESSIONS_KEPT", os.path.join(self.tmp, "sessions.json")),
                  mock.patch.object(F, "claude", self.claude), mock.patch.object(F.time, "time", lambda: self.now)):
            p.start()
            self.addCleanup(p.stop)

    def claude(self, args, **kw):
        self.calls += 1
        return self.answers.pop(0)

    def test_un_echec_ne_rend_jamais_une_liste_perimee(self):
        self.answers = [(0, '[{"name": "a"}]'), (124, "timed out"), (1, ""), (0, "[]")]
        self.assertEqual((F.read_sessions(), F._SESS["lost"]), ([{"name": "a"}], 0))
        self.now += 5
        self.assertEqual((F.sessions(force=True), F._SESS["lost"]), ([], 1005.0))
        self.now += 5
        self.assertEqual((F.sessions(force=True), F._SESS["lost"]), ([], 1005.0))  # depuis la première fois
        self.assertEqual((F.read_sessions(), F._SESS["lost"]), ([], 0))

    def test_une_lecture_ratee_ne_fait_pas_redire_la_meme_chose(self):
        waits = [{"key": "p/coordinateur/attend", "title": "t", "body": "b", "url": "/"}]
        told, passes = [], iter([(waits, 0), ([], 1), (waits, 0), ([], 700), (waits, 0)])

        def sleep(_s):
            try:
                self.items, ago = next(passes)
            except StopIteration:
                raise SystemExit  # la boucle n'arrête que les Exception
            F._SESS["lost"] = self.now - ago if ago else 0
        with mock.patch.object(F, "waiting_items", lambda held=False: self.items), mock.patch.object(F.time, "sleep", sleep), \
                mock.patch.object(F, "NOTIFIED", os.path.join(self.tmp, "notified.json")), \
                mock.patch.object(F, "notify_state", lambda: {"on": True}), mock.patch.object(F, "notify_config", lambda: {}), \
                mock.patch.object(F, "_NOTIFY_FAIL", {"t": 0}), \
                mock.patch.object(F, "notify_all", lambda *a: told.append(a[3]) or (True, [])):
            self.assertRaises(SystemExit, F.notify_worker)
        self.assertEqual(len(told), 2)  # au passage 1 ; puis au 5, la panne ayant duré plus de dix minutes au 4

    def test_wait_false_n_attend_jamais_la_commande(self):
        self.answers = [(0, '[{"name": "a"}]')]
        self.assertEqual((F.sessions(wait=False), self.calls), ([], 0))
        F.sessions()
        self.now += 3600
        F._SESS_WANT.clear()
        self.assertEqual((F.sessions(wait=False), self.calls), ([{"name": "a"}], 1))
        self.assertTrue(F._SESS_WANT.is_set())  # la relecture est demandée
        F._SESS_WANT.clear()


class TestRelais(Base):
    def test_a_cas_a7_il_a_choisi_d_attendre(self):
        self.a7()
        c = self.view(LIBRE + 60)
        self.assertEqual(c["group"], "Chez le coordinateur")
        self.assertTrue(c.get("relayHeld"))
        self.assertFalse(c.get("relayBack"))
        self.assertEqual(c["relay"], "merge_refused")
        with mock.patch.object(F.time, "time", return_value=LIBRE + 60):
            keys = [i["key"] for i in F.waiting_items()]
        self.assertFalse([k for k in keys if "/relais" in k], keys)
        self.assertIn("Fusion refusée : le coordinateur s&#x27;en occupe, rien à faire", F.ui.waiting_word(c))
        self.assertIn("a choisi d'attendre", F.child_reason(c, False, SLUG)["text"])
        for ev in ("failed", "blocked", "waits_late"):  # la cause ne se lit jamais comme un échec du coordinateur
            self.assertNotIn("(il ", F.ui.waiting_word(dict(c, relay=ev)))

    def test_b_toi_valide(self):
        self.a7()
        self.toi("\n  Il me faut ton accord   pour   forcer la fusion <b>.\nsuite ignorée\n", ENDED + 5)
        c = self.view(ENDED + 10)  # tour pas encore tout à fait réglé : le marqueur suffit
        self.assertTrue(c.get("relayBack"))
        self.assertNotEqual(c["group"], "Chez le coordinateur")
        self.assertEqual(c["relayWhy"], "Il me faut ton accord pour forcer la fusion <b>.")
        with mock.patch.object(F.time, "time", return_value=ENDED + 10):
            items = [i for i in F.waiting_items() if "/relais" in i["key"]]
        self.assertEqual(len(items), 1)
        self.assertRegex(items[0]["key"], "^p/t4-a7/relais/[0-9a-f]{8}$")
        self.assertIn("Il me faut ton accord pour forcer la fusion <b>.", items[0]["body"])
        html = F.ui.waiting_word(c)
        self.assertIn("&lt;b&gt;", html)
        self.assertNotIn("<b>", html)
        reason = F.child_reason(c, False, SLUG)
        self.assertIn("Il me faut ton accord", reason["text"])
        self.assertNotIn("<b>", F.ui.reason_block(SLUG, "t4-a7", reason, False, "x"))

    def test_b_toi_long_est_coupe(self):
        self.a7()
        self.toi("x" * 500, ENDED + 5)
        self.assertEqual(len(self.view(ENDED + 10)["relayWhy"]), 200)

    def test_c_toi_plus_vieux_que_l_evenement(self):
        self.a7()
        self.toi("vieux", B - 1)
        c = self.view(LIBRE + 60)
        self.assertTrue(c.get("relayHeld"))
        self.assertFalse(c.get("relayBack"))
        self.assertTrue(os.path.exists(os.path.join(self.coord, "children", "t4-a7", "TOI")))  # jamais supprimé

    def test_d_toi_puis_activite_de_l_enfant(self):
        self.a7()
        self.toi("attends-moi", ENDED + 5)
        # le journal montre qu'il a fini un nouveau tour après le marqueur : ignoré
        self.log([row(B, "merge_refused"), row(B, "ci_failed"), row(ENDED + 20, "done")],
                 batches=[self.batch(0, 2)], seen=2)
        c = self.view(ENDED + 30, self.overview(kid(activeAt=iso(ENDED + 20))))
        self.assertFalse(c.get("relayBack"))
        self.assertEqual(c["group"], "Chez le coordinateur")

    def test_d_toi_survit_a_un_activeat_sans_travail(self):
        # activeAt = mtime de la conversation, retouché sans travail : le marqueur reste valable
        self.a7()
        self.toi("décide pour la fusion", ENDED + 5)
        c = self.view(ENDED + 3000, self.overview(kid(activeAt=iso(ENDED + 2000))))
        self.assertTrue(c.get("relayBack"))
        self.assertEqual(c["relayWhy"], "décide pour la fusion")
        # une ligne de travail d'un AUTRE enfant ne compte pas
        self.log([row(B, "merge_refused"), row(B, "ci_failed"), row(ENDED + 20, "done", child="autre")],
                 batches=[self.batch(0, 2)], seen=2)
        self.assertTrue(self.view(ENDED + 3000)["relayBack"])

    def test_e_rappel_du_une_seule_ligne(self):
        self.a7()
        self.assertEqual(self.remind(DUE - 5), [])  # pas encore dû
        self.assertEqual(self.reminders(), [])
        self.assertEqual(self.view(DUE - 5)["relayHeld"], True)
        self.overview()
        self.assertEqual(self.remind(DUE + 1), ["t4-a7"])
        r = self.reminders()
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0]["child"], "t4-a7")
        self.assertEqual(r[0]["t"], iso(DUE + 1))
        self.assertTrue(r[0]["detail"].startswith("merge_refused : conflit sur CHANGELOG.md (signalé à "))
        self.assertTrue(r[0]["detail"].endswith("la cause est toujours là depuis ta réponse)"))
        self.assertNotIn("n'est pas reparti", r[0]["detail"])
        # un second passage, avec un cache qui n'a pas vu la ligne (clé réelle du journal, lignes sans le rappel) : rien de plus
        stale = F.event_rows(self.coord)[0][:2]
        stt = os.stat(os.path.join(self.coord, "events.log"))
        F._EVENT_ROWS[self.coord] = ((stt.st_mtime_ns, stt.st_size), stale)
        self.assertEqual(len(F.event_rows(self.coord)[0]), 2)  # le cache est bien pris pour bon
        self.assertEqual(self.remind(DUE + 2), [])
        self.assertEqual(len(self.reminders()), 1)
        self.assertEqual(self.remind(DUE + 40), [])
        self.assertEqual(len(self.reminders()), 1)
        self.assertEqual(F.EVENT_WORDS["rappel"], "rappel au coordinateur")
        self.assertNotIn("rappel", F.EVENT_QUIET)

    def test_e_rappel_ajoute_un_saut_de_ligne_manquant(self):
        self.a7()
        with open(os.path.join(self.coord, "events.log"), "a", encoding="utf-8") as f:
            f.write(json.dumps(row(B + 1, "done", "autre")))  # pas de saut de ligne final
        self.assertEqual(self.remind(DUE + 1), ["t4-a7"])
        self.assertEqual([r["event"] for r in self.rows_on_disk()],
                         ["merge_refused", "ci_failed", "done", "rappel"])

    def test_f_rappel_pas_remis_ou_lot_pas_fini(self):
        self.a7()
        self.remind(DUE + 1)
        # la ligne du rappel n'est pas encore partie (offset en deçà)
        with open(os.path.join(self.coord, "events.offset"), "w") as f:
            f.write("2\n")
        c = self.view(DUE + 100)
        self.assertEqual((c["group"], c.get("relayHeld")), ("Chez le coordinateur", True))
        # remis, mais le tour n'est pas fini
        with open(os.path.join(self.coord, "events.offset"), "w") as f:
            f.write("3\n")
        F.relay_save(self.coord, [self.batch(0, 2), self.batch(2, 3, at=DUE + 20, ended=0)])
        c = self.view(DUE + 100)
        self.assertEqual((c["group"], c.get("relayHeld")), ("Chez le coordinateur", True))
        # fini depuis moins de RELAY_GRACE
        F.relay_save(self.coord, [self.batch(0, 2), self.batch(2, 3, at=DUE + 20, ended=DUE + 60)])
        c = self.view(DUE + 100)
        self.assertEqual((c["group"], c.get("relayHeld")), ("Chez le coordinateur", True))

    def test_g_rappel_traite_enfant_immobile(self):
        self.a7()
        self.remind(DUE + 1)
        with open(os.path.join(self.coord, "events.offset"), "w") as f:
            f.write("3\n")
        F.relay_save(self.coord, [self.batch(0, 2), self.batch(2, 3, at=DUE + 20, ended=DUE + 60)])
        c = self.view(DUE + 60 + F.RELAY_GRACE + 1)
        self.assertTrue(c.get("relayBack"))
        self.assertEqual(c["relayFrom"], "rappel")
        self.assertNotIn("relayWhy", c)  # ce n'est pas lui qui te le laisse
        self.assertNotEqual(c["group"], "Chez le coordinateur")
        self.assertNotIn("te le laisse", F.ui.waiting_word(c))
        self.assertIn("même après un rappel", F.ui.waiting_word(c))
        self.assertIn("Fusion refusée", F.ui.waiting_word(c))
        self.assertIn("même après un rappel", F.child_reason(c, False, SLUG)["text"])
        with mock.patch.object(F.time, "time", return_value=DUE + 400):
            items = [i for i in F.waiting_items() if i["key"] == "p/t4-a7/relais/00000000"]
        self.assertEqual(len(items), 1)
        self.assertIn("merge_refused".replace("merge_refused", "fusion refusée"), items[0]["body"])
        self.assertIn("resté sans suite après un rappel", items[0]["body"])
        self.assertEqual(self.remind(DUE + 400), [])  # jamais de second rappel

    def test_h_enfant_relance_puis_rappel_unique(self):
        # relancé par le coordinateur : le suivi l'a vu finir de nouveau (ligne « done » du journal)
        active = ENDED + 100
        self.log([row(B, "merge_refused"), row(B, "ci_failed"), row(active, "done", detail="")],
                 batches=[self.batch(0, 2), self.batch(2, 3, at=active + 30, ended=active + 40)])
        kids = self.overview()
        # GRACE + LAG après sa dernière activité : le coordinateur s'en occupe encore
        c = self.view(active + F.RELAY_GRACE + F.RELAY_LAG - 5, kids)
        self.assertEqual((c["group"], c.get("relayHeld")), ("Chez le coordinateur", None))
        # le délai est passé : il a choisi d'attendre, pas de notification
        libre = active + F.RELAY_GRACE + F.RELAY_LAG
        c = self.view(libre + 5, kids)
        self.assertEqual((c["group"], c.get("relayHeld")), ("Chez le coordinateur", True))
        self.assertEqual(self.remind(libre + F.RELAY_REMIND - 5), [])
        self.assertEqual(self.remind(libre + F.RELAY_REMIND + 1), ["t4-a7"])
        self.assertEqual(self.remind(libre + F.RELAY_REMIND + 60), [])
        self.assertEqual(len(self.reminders()), 1)
        # le rappel traité, l'enfant retravaille : GRACE + LAG après sa nouvelle fin, puis relayBack
        tail = libre + F.RELAY_REMIND + 1
        worked = tail + 100
        self.log(self.rows_on_disk() + [row(worked, "done", detail="")], seen=5,
                 batches=[self.batch(0, 2), self.batch(2, 3, at=active + 30, ended=active + 40),
                          self.batch(3, 4, at=tail + 20, ended=tail + 60),
                          self.batch(4, 5, at=worked + 30, ended=worked + 40)])
        kids = self.overview()
        c = self.view(worked + F.RELAY_GRACE + F.RELAY_LAG - 5, kids)
        self.assertEqual((c["group"], c.get("relayBack")), ("Chez le coordinateur", None))
        c = self.view(worked + F.RELAY_GRACE + F.RELAY_LAG + 5, kids)
        self.assertTrue(c.get("relayBack"))
        self.assertEqual(self.remind(worked + 5000), [])
        self.assertEqual(len(self.reminders()), 1)

    def test_h2_activeAt_retouche_ne_repousse_pas_le_rappel(self):
        # Claude Code retouche la conversation à la mise en veille (cas réel, 20:27) : ce n'est pas un travail
        self.a7()
        kids = self.overview(kid(activeAt=iso(ENDED + 900)))
        self.assertTrue(self.view(LIBRE + 60, kids).get("relayHeld"))
        self.assertEqual(self.remind(DUE + 1), ["t4-a7"])

    def test_i_nouvel_evenement_nouveau_cycle(self):
        self.a7()
        self.remind(DUE + 1)
        later = DUE + 4000
        rows = self.rows_on_disk() + [row(later, "merge_refused", detail="nouveau conflit")]
        self.log(rows, seen=3, batches=[self.batch(0, 2), self.batch(2, 3, at=DUE + 20, ended=DUE + 60)])
        self.log(rows, seen=4, batches=[self.batch(0, 2), self.batch(2, 3, at=DUE + 20, ended=DUE + 60),
                                        self.batch(3, 4, at=later + 10, ended=later + 50)])
        data = self.overview(kid(mergeError="nouveau conflit"))
        self.assertEqual(self.view(later + 50 + F.RELAY_GRACE + 10, data)["relayHeld"], True)  # pas rendu
        self.assertEqual(self.remind(later + 50 + F.RELAY_GRACE + F.RELAY_REMIND + 1), ["t4-a7"])
        r = self.reminders()
        self.assertEqual(len(r), 2)
        self.assertIn("nouveau conflit", r[1]["detail"])

    def test_j_pause_ou_coordinateur_absent(self):
        self.a7()
        open(os.path.join(self.coord, "PAUSED"), "w").close()
        self.overview()
        self.assertEqual(self.remind(DUE + 1), [])
        os.remove(os.path.join(self.coord, "PAUSED"))
        for act in ("none", "terminal"):
            self.act = act
            self.assertEqual(self.remind(DUE + 1), [])
            self.assertEqual(self.view(DUE + 1).get("relayHeld"), None)
        self.assertEqual(self.reminders(), [])
        self.act = "idle"
        self.assertEqual(self.remind(DUE + 1), ["t4-a7"])

    def test_k_demande_d_autorisation(self):
        self.log([row(B, "blocked", detail="autorisation : npm test")], batches=[self.batch(0, 1)])
        c = kid(state="blocked", mergeError=None, waitingFor="permission")
        self.assertIsNone(F.relay_event(c, False))
        self.overview(c)
        self.assertEqual(self.remind(DUE + 1), [])
        self.assertEqual(self.view(DUE + 1)["group"], "En attente de toi")
        self.assertEqual(self.reminders(), [])
        # un enfant dont une autorisation est à donner n'est jamais concerné non plus
        self.assertIsNone(F.relay_event(kid(ask=1), False))

    def test_l_evenement_en_route(self):
        self.log([row(B, "merge_refused")], seen=0)
        c = self.view(DUE + 5000)
        self.assertEqual(c["group"], "Chez le coordinateur")
        self.assertFalse(c.get("relayHeld"))
        self.assertEqual(self.remind(DUE + 5000), [])

    def test_l_remis_sans_trace_inchange(self):
        self.log([row(B, "merge_refused")], batches=[])
        self.assertEqual(self.view(DUE + 5000)["group"], "En attente de toi")
        self.assertEqual(self.remind(DUE + 5000), [])

    def test_o_worker_emet_le_rappel(self):
        self.a7()
        sleeps = []

        def sleep(_n):
            sleeps.append(1)
            if len(sleeps) > 1:
                raise KeyboardInterrupt  # sort de la boucle infinie après un tour

        with mock.patch.object(F.time, "sleep", sleep), mock.patch.object(F.time, "time", return_value=DUE + 1), \
                mock.patch.object(F, "events_pass", lambda *a: None), mock.patch.object(F, "relay_turns", lambda *a: None):
            with self.assertRaises(KeyboardInterrupt):
                F.events_worker()
        self.assertEqual(len(self.reminders()), 1)

    def test_p_un_projet_qui_plante_ne_bloque_pas_les_autres(self):
        seen, sleeps = [], []
        other = os.path.join(self._tmp.name, "autre")
        os.makedirs(other)

        def sleep(_n):
            sleeps.append(1)
            if len(sleeps) > 1:
                raise KeyboardInterrupt

        def remind(slug, root, coord, now=None):
            if slug == "A":
                raise TypeError("donnée malformée")

        with mock.patch.object(F.time, "sleep", sleep), \
                mock.patch.object(F, "projects", lambda: [("A", self.coord), ("B", other)]), \
                mock.patch.object(F, "project_roots", lambda: {"A": self.root, "B": self.root}), \
                mock.patch.object(F, "events_pass", lambda slug, root, coord: seen.append(slug)), \
                mock.patch.object(F, "relay_turns", lambda *a: None), mock.patch.object(F, "relay_remind", remind):
            with self.assertRaises(KeyboardInterrupt):
                F.events_worker()
        self.assertEqual(seen, ["A", "B"])

    def test_q_donnees_malformees_sans_exception(self):
        self.log([row(B, "merge_refused")], batches=[self.batch(0, 1)])
        bad = [{"children": 5}, {"children": "abc"}, {"children": [kid(name=7)]},
               {"children": [{"name": "t4-a7", "group": "Prêt pour relecture", "pr": "x"}]}]
        for data in bad:
            with open(os.path.join(self.coord, "overview.json"), "w") as f:
                json.dump(data, f)
            self.assertEqual(self.remind(DUE + 1), [])
            F.with_relay(SLUG, data)
        F.relay_save(self.coord, [{"from": None, "upto": 1, "at": 1, "ended": 1}, {"from": 0, "upto": "x"}])
        self.overview()
        self.remind(DUE + 1)
        F.with_relay(SLUG, self.overview())

    def test_r_rappel_lu_sans_remise_garde_le_delai(self):
        self.a7()
        self.remind(DUE + 1)
        with open(os.path.join(self.coord, "events.offset"), "w") as f:
            f.write("3\n")  # le coordinateur a lancé events.sh lui-même : le front n'a laissé aucun lot pour le rappel
        c = self.view(DUE + 31)
        self.assertEqual((c["group"], c.get("relayHeld")), ("Chez le coordinateur", True))
        c = self.view(DUE + 1 + F.RELAY_GRACE + F.RELAY_LAG + 5)
        self.assertTrue(c.get("relayBack"))
        self.assertEqual(c["relayFrom"], "rappel")

    def test_s_relance_apres_rappel_garde_grace_lag(self):
        self.a7()
        self.remind(DUE + 1)
        rt = DUE + 1
        ended = rt + 60
        base = self.rows_on_disk()

        def relaunched(acted):
            self.log(base + [row(acted, "done", detail="")], seen=4,
                     batches=[self.batch(0, 2), self.batch(2, 3, at=rt + 20, ended=ended),
                              self.batch(3, 4, at=acted + 30, ended=acted + 40)])
            return self.overview()

        acted = ended + 500  # rbatch.ended > rt et acted > ended : l'enfant a travaillé longtemps après le rappel
        kids = relaunched(acted)
        self.assertEqual(self.view(acted + F.RELAY_GRACE + F.RELAY_LAG - 5, kids)["group"], "Chez le coordinateur")
        self.assertTrue(self.view(acted + F.RELAY_GRACE + F.RELAY_LAG + 5, kids).get("relayBack"))
        # acted entre le rappel et la fin de son lot : le délai compte depuis la fin du lot
        acted = rt + 30
        kids = relaunched(acted)
        self.assertEqual(self.view(ended + F.RELAY_GRACE + F.RELAY_LAG - 5, kids)["group"], "Chez le coordinateur")
        self.assertTrue(self.view(ended + F.RELAY_GRACE + F.RELAY_LAG + 5, kids).get("relayBack"))

    def test_t_reemissions_rapprochees_un_seul_cycle(self):
        # le superviseur réémet merge_refused toutes les ~31 min : le rappel part quand même
        gap = 1853
        times = [B, B + gap, B + 2 * gap]
        rows = [row(t, "merge_refused") for t in times]
        batches = [self.batch(i, i + 1, at=t + 38, ended=t + 79) for i, t in enumerate(times)]
        self.log(rows, batches=batches)
        kids = self.overview()
        states = set()
        t = B + 100
        while t < times[2] + 3600:
            seen = sum(1 for tt in times if tt + 38 <= t)
            with open(os.path.join(self.coord, "events.offset"), "w") as f:
                f.write("%d\n" % seen)
            with mock.patch.object(F.time, "time", return_value=t):
                inputs = F.relay_inputs(self.coord, self.root, kids)
                rws, sn, bs, todo = inputs
                bs = [b for b in bs if b["at"] <= t]
                rws = [r for r, tt in zip(rws, times) if tt <= t]
                states.add(F.relay_states(rws, sn, bs, todo, t, self.coord)["t4-a7"]["state"])
            t += 20
        self.assertIn("rappel_du", states)
        # des lignes éloignées (plus que le délai du rappel) restent des cycles distincts
        far = [row(B, "merge_refused"), row(B + 7200, "merge_refused")]
        out = F.relay_states(far, 2, [self.batch(0, 1), self.batch(1, 2, at=B + 7238, ended=B + 7279)],
                             [(kid(), "merge_refused")], B + 7279 + F.RELAY_GRACE + 60, self.coord)
        self.assertEqual(out["t4-a7"]["state"], "attend")

    def test_m_message_avec_la_phrase_toi(self):
        text = F.event_message(self.coord, ['{"event": "merge_refused"}'])
        self.assertIn("crée %s/children/<nom>/TOI avec, en une ligne, ce que tu attends de moi" % self.coord, text)
        self.assertIn("Sinon, le front considère que tu t'en occupes.", text)
        self.assertTrue(text.startswith(F.EVENT_MARK))
        note = text.index("supprime-la")
        self.assertLess(text.index("/TOI"), note)  # avant la note events.push-noted
        open(os.path.join(self.coord, "events.push-noted"), "w").close()
        self.assertIn("/children/<nom>/TOI", F.event_message(self.coord, ["x"]))

    def test_m2_message_du_rappel_se_suffit(self):
        """Un coordinateur lancé avec l'ancienne consigne reçoit, avec un rappel, de quoi le traiter."""
        line = json.dumps({"t": "2026-12-06T20:31:24", "child": "c1", "event": "rappel",
                           "detail": "merge_refused : conflit (signalé à 19:51)"}, ensure_ascii=False)
        text = F.event_message(self.coord, [line])
        self.assertIn(os.path.join(self.coord, "children") + "/<nom>/WAIT", text)
        self.assertIn("jamais la sienne", text)
        plain = F.event_message(self.coord, [json.dumps({"t": "2026-12-06T20:31:24", "child": "c1", "event": "done",
                                                         "detail": ""})])
        self.assertNotIn("/<nom>/WAIT", plain)

    def test_n_consigne_du_coordinateur(self):
        with open(os.path.join(ROOT, "templates", "agents", "coordinator.md"), encoding="utf-8") as f:
            body = f.read()
        self.assertIn("<COORD_DIR>/children/<name>/TOI", body)
        self.assertIn("  - `rappel`: the front reminds you of an event left without follow-up.", body)
        self.assertIn("There is only one reminder per event.", body)
        self.assertNotIn("@@", body)
        self.assertIn("create its TOI file and tell me which permission or which answer it is waiting for", body)
        self.assertIn("as “Automatic follow-up” says", body)
        self.assertIn("with the other PR's URL, never its own", body)
        self.assertIn("relaunch it at `waits_merged` so that it fixes its own", body)
        self.assertIn("no TOI file", body)

    def test_n2_superviseur_wait_sur_pr_ouverte_bloquee(self):
        """Une PR ouverte en conflit (ou en échec, ou refusée) ne perd pas son WAIT en silence : waits_merged part."""
        with open(os.path.join(ROOT, "templates", "coord", "overview.py"), encoding="utf-8") as f:
            body = f.read()
        k = body.index('child["waits"] = "pending"')
        block = body[k:body.index('child["waits"] = "merged"', k)]
        for cond in ('pr.get("mergeable") == "CONFLICTING"', 'pr.get("checks") == "échec"',
                     'pr.get("review") == "CHANGES_REQUESTED"', 'before.get("merge_error")'):
            self.assertIn(cond, block)
        compile(body, "overview.py", "exec")


if __name__ == "__main__":
    unittest.main()


class Translation(unittest.TestCase):
    """Les identifiants et les parseurs que la traduction ne doit pas changer (revue de logique.diff)."""

    def test_with_asks_keeps_ask_count(self):
        live = {"sess-1": [{"id": "a"}, {"id": "b"}]}
        data = {"children": [{"name": "c1", "sessionId": "sess-1", "group": "En cours"},
                             {"name": "c2", "sessionId": "sess-2", "group": "En cours"}]}
        with mock.patch.object(F, "asks_of", lambda slug: live), mock.patch.object(F, "with_relay", lambda slug, d: d):
            out, got = F.with_asks(SLUG, data)
        c1, c2 = out["children"]
        self.assertEqual((c1["group"], c1["ask"], c1["waitingFor"]), ("En attente de toi", 2, "permission"))
        self.assertNotIn("ask", c2)
        self.assertIs(got, live)

    def test_about_permission_reads_supervisor_line_only(self):
        self.assertTrue(F.about_permission("autorisation à donner depuis le front"))
        self.assertTrue(F.about_permission("permission to give from the front"))
        self.assertFalse(F.about_permission("permission"))  # le waitingFor d'une invite de Claude Code
        self.assertFalse(F.about_permission(""))

    def test_command_groups_stay_identifiers(self):
        for lang in ("fr", "en"):
            with F.i18n.override(lang):
                proj = F.command_entry({"name": "deploy", "description": "Déployer (project)", "descriptionEnding": "(project)"})
                mine = F.command_entry({"name": "notes", "description": "Mes notes (user)", "descriptionEnding": "(user)"})
                other = F.command_entry({"name": "zz", "description": "Autre chose"})
            self.assertEqual((proj["group"], mine["group"], other["group"]), ("Projet", "Tes commandes", "Autres"), lang)
            self.assertEqual(mine["tag"], {"fr": "perso", "en": "personal"}[lang])
