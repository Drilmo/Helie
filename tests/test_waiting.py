"""Ce qui t'attend, partout pareil et à jour (front.py, ui.py) : python3 -m unittest discover tests (non installés).

Le suivi écrit overview.json chaque minute ; entre deux passages, une réponse déjà donnée ne doit plus être comptée, et
l'accueil, la colonne de gauche, la barre du haut et les notifications doivent dire la même chose."""
import html
import json
import os
import re
import time
import unittest
from unittest import mock

import test_relay as R

F, SLUG, ui = R.F, R.SLUG, R.F.ui
SID = "0000000a-0000-4000-8000-000000000000"
COORD = {"sessionId": "coord", "kind": "background", "state": "done", "status": "idle", "pid": 1}


def session(state="working", status="busy", sid=SID, name="t4-a7", **kw):
    return dict({"sessionId": sid, "name": name, "kind": "background", "state": state, "status": status, "pid": 2}, **kw)


def asks(*sids):
    return {sid: [{"id": "0" * 8, "session_id": sid, "tool_name": "Bash", "tool_input": {"command": "ls"}}] for sid in sids}


class Waiting(R.Base):
    """Un projet, un enfant bloqué sur une question à la dernière passe du suivi, un coordinateur au repos."""

    def setUp(self):
        super().setUp()
        self.lead, self.live, self.acc = COORD, {}, {}
        for name, fake in (("coordinator_session", lambda root, force=False, wait=True: self.lead), ("activity_of", R.REAL_ACTIVITY),
                           ("asks_of", lambda slug: self.live), ("accounts", lambda force=False: self.acc),
                           ("autoswitch_info", lambda: None), ("helie_info", lambda: None), ("notify_state", lambda: {})):
            p = mock.patch.object(F, name, fake)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.dict(F._SESS, {"t": 0.0, "data": [], "from": 0, "lost": 0})
        p.start()
        self.addCleanup(p.stop)
        self.blocked()

    def blocked(self, **kw):
        self.overview(R.kid(**dict({"state": "blocked", "mergeError": None, "sessionId": SID, "waitingFor": "input needed"}, **kw)))

    def listed(self, *rows, after=5):
        """La liste des sessions, demandée « after » secondes après la dernière passe du suivi."""
        at = os.path.getmtime(os.path.join(self.coord, "overview.json")) + after
        F._SESS.update({"data": list(rows), "from": at, "t": at + 1})

    def sent(self, who="t4-a7", state="sent", ago=5):
        with open(F.outbox_path(self.coord), "w", encoding="utf-8") as f:
            json.dump({who: [{"id": "a" * 12, "text": "oui", "typed": "oui", "files": [], "state": state,
                              "at": time.time() - ago, "sent_at": time.time() - ago, "why": ""}]}, f)

    def group(self):
        return F.with_asks(SLUG, F.read_json(os.path.join(self.coord, "overview.json")))[0]["children"][0]["group"]

    def places(self):
        """Le nombre que dit chaque endroit : la colonne (accueil, projet), la barre, le titre de l'accueil, la page ouverte."""
        page = F.index_page(True)
        side = dict(re.findall(r'data-ici="([^"]*)"[^>]*>.*?</span>(?:<span class="cote-nombre"[^>]*>(\d+)</span>)?</a>', page))
        bar = re.search(r'class="barre-attente"[^>]*>(\d+)', page)
        said = html.unescape(re.search(r"<h1>(.*?)</h1>", page).group(1)).replace("\xa0", " ")
        marks = ui.waiting_marks(F.global_info())
        first = re.search(r"^\d+", said)
        num = lambda m: int(m or 0)
        self.assertEqual({k: v["etat"] for k, v in marks["liens"].items()},  # la page qu'on vient d'ouvrir n'a rien à redessiner
                         dict(re.findall(r'data-ici="([^"]*)" data-etat="([^"]*)"', page)))
        return {"accueil": num(side["/"]), "projet": num(side["/p/p/"]), "barre": num(bar and bar.group(1)),
                "titre": int(first.group()) if first and "travaill" not in said else 0,
                "relu": num(re.sub(r"\D", "", re.sub(r"<[^>]*>", "", marks["liens"]["/"]["nombre"])))}

    def everywhere(self, n, why=None):
        self.assertEqual(self.places(), dict.fromkeys(("accueil", "projet", "barre", "titre", "relu"), n), why)


class TestDejaRepondu(Waiting):
    def test_il_attend(self):
        self.everywhere(1)
        self.listed(session("blocked", "idle"))
        self.everywhere(1)

    def test_ta_reponse_le_retire_partout_sans_attendre_le_suivi(self):
        for state in ("queued", "delivering", "sending", "sent"):
            self.sent(state=state)
            self.assertEqual(self.group(), "En cours", state)
            self.everywhere(0, state)
        self.assertEqual(F.waiting_items(), [])

    def test_un_envoi_rate_ou_ancien_ne_le_retire_pas(self):
        self.sent(state="failed")
        self.everywhere(1)
        self.sent(ago=F.BOX_NEXT + 5)  # parti il y a plus d'une minute, et toujours bloqué : il attend bien quelque chose
        self.everywhere(1)

    def test_projet_en_pause(self):
        self.sent(state="queued")  # la file attend la levée de la pause : rien ne va partir
        with open(os.path.join(self.coord, "PAUSED"), "w", encoding="utf-8"):
            pass
        self.assertEqual(self.group(), "En attente de toi")

    def test_arrete_par_la_pause_ou_par_toi(self):
        for mark, group in (("PAUSED", "En pause"), ("STOPPED", "Arrêté"), (None, "En attente de toi")):
            self.blocked()
            self.listed(session("stopped", None, pid=None))  # sans marque (un changement de mode, une panne) : le suivi le dira
            path = os.path.join(self.coord, "children", "t4-a7", mark or "RIEN")
            with open(path, "w", encoding="utf-8"):
                pass
            self.assertEqual(self.group(), group, mark)
            if mark == "PAUSED":
                self.assertEqual(F.waiting_items(), [])  # la pause ne se signale pas comme un arrêt
            os.remove(path)

    def test_ce_que_dit_la_liste_des_sessions(self):
        pr = {"state": "OPEN", "checks": "ok", "url": "https://x/1"}
        for live, child, group in (
                (session(), {}, "En cours"),
                (session("working", "idle"), {}, "En attente de toi"),  # une commande « / » la dit au travail : le suivi sait que non
                (session("done", "idle"), {}, "Inactif"),  # il a répondu et déjà fini
                (session("done", "idle"), {"pr": pr}, "Prêt pour relecture"),
                (session("done", "idle"), {"pr": pr, "autoMerge": True}, "En cours de fusion"),
                (session("done", "idle"), {"pr": dict(pr, checks="échec"), "autoMerge": True}, "Prêt pour relecture"),
                (session("done", "idle"), {"pr": pr, "mergeError": "conflit"}, "En attente de toi"),
                (session("failed", None, pid=None), {}, "En attente de toi"),
                (session(), {"state": "failed"}, "En cours"),
                (session(), {"state": "done", "waits": "late"}, "En cours"),
                (session("done", "idle"), {"state": "done", "waits": "late"}, "En attente de toi"),
                (session(), {"state": "done", "group": "Prêt pour relecture", "pr": pr}, "En cours"),
                (session("done", "idle"), {"state": "done", "group": "Prêt pour relecture", "pr": pr}, "Prêt pour relecture")):
            self.blocked(**child)
            self.listed(live)
            self.assertEqual(self.group(), group, (live["state"], live["status"], child))

    def test_une_liste_plus_ancienne_que_le_suivi_ne_prouve_rien(self):
        self.listed(session(), after=-5)
        self.everywhere(1)
        self.listed(session())
        F._SESS["lost"] = time.time()  # la commande échoue : on ne sait pas
        self.everywhere(1)

    def talk(self, turn, ended=0):
        """La conversation de l'enfant : son dernier message reçu à l'instant turn, la fin de son tour à ended."""
        path = os.path.join(self._tmp.name, "fil.jsonl")
        with open(path, "w", encoding="utf-8"):
            pass
        os.utime(path, (max(turn, ended), max(turn, ended)))
        return (mock.patch.object(F, "conversation_path", lambda sid: path if sid == SID else None),
                mock.patch.object(F, "thread_reader", lambda p: (mock.Mock(turn_at=turn, ended=ended, items=[], ends=[]) if p else None, "1")))

    def test_le_message_arrive_dans_la_conversation(self):
        now = os.path.getmtime(os.path.join(self.coord, "overview.json"))
        for turn, ended, group in ((now + 2, 0, "En cours"), (now + 2, now + 9, "En attente de toi"), (now - 300, 0, "En attente de toi")):
            path, reader = self.talk(turn, ended)
            with path, reader:
                self.assertEqual(self.group(), group, (turn - now, ended))

    def test_arrive_pendant_une_passe_longue(self):
        """Le suivi lit les sessions au début de sa passe et n'écrit la vue qu'à la fin : 30 secondes après, ici."""
        path = os.path.join(self.coord, "overview.json")
        data = F.read_json(path)
        end = os.path.getmtime(path)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(dict(data, updated=R.iso(end - 30)), f)
        conv, reader = self.talk(end - 20)
        with conv, reader:
            self.assertEqual(self.group(), "En cours")

    def test_une_nouvelle_question_reste_a_traiter(self):
        """Il a reçu ton message, puis a posé une question sans finir son tour : la liste, plus récente, le dit bloqué."""
        now = os.path.getmtime(os.path.join(self.coord, "overview.json"))
        self.listed(session("blocked", "idle"), after=30)
        path, reader = self.talk(now + 2)
        with path, reader:
            self.assertEqual(self.group(), "En attente de toi")

    def test_autorisation(self):
        self.blocked(state="working", ask=1, waitingFor="permission")
        self.live = asks(SID)
        self.everywhere(1)
        self.live = {}  # tu as répondu : la demande a disparu, le suivi la montre encore
        self.assertEqual(self.group(), "En cours")
        self.everywhere(0)

    def test_un_message_ne_repond_pas_a_une_fenetre_d_autorisation(self):
        self.blocked(waitingFor="permission prompt")
        self.sent()
        self.everywhere(1)

    def test_les_statistiques_suivent(self):
        path = os.path.join(self.coord, "overview.json")
        waiting = lambda: {g["name"]: g["count"] for g in F.stats_of(self.coord, F.with_asks(SLUG, F.read_json(path))[0], "7")["current"]["groups"]}
        self.assertEqual(waiting(), {"En attente de toi": 1})
        self.sent()
        self.assertEqual(waiting(), {"En cours": 1})


class TestCoordinateur(Waiting):
    def setUp(self):
        super().setUp()
        self.blocked(group="En cours", state="working", waitingFor=None)
        self.lead = dict(COORD, state="blocked")

    def test_ta_reponse_le_retire(self):
        self.everywhere(1)
        self.sent("coordinateur")
        self.everywhere(0)

    def test_sauf_une_autorisation_dans_sa_fenetre(self):
        self.lead = dict(self.lead, waitingFor="permission prompt")
        self.sent("coordinateur")
        self.everywhere(1)


class TestLaisseParLeCoordinateur(Waiting):
    """Il t'a laissé un enfant (fichier TOI) : ta réponse va au coordinateur, pas à l'enfant."""

    def setUp(self):
        super().setUp()
        now = self.now = time.time()
        self.lead = dict(COORD)
        self.log([R.row(now - 900, "blocked", detail="Postgres ou SQLite ?")], batches=[self.batch(0, 1, now - 890, now - 800)])
        self.toi("Postgres ou SQLite ?", now - 810)
        self.reader = mock.Mock(turn_at=now - 890, ended=now - 800, items=[], ends=[now - 800])
        p = mock.patch.object(F, "thread_reader", lambda path: (self.reader, "1"))
        p.start()
        self.addCleanup(p.stop)

    def told(self, ago, handled=0, status="busy", text="oui"):
        self.reader = mock.Mock(turn_at=self.now - ago, ended=handled, items=[{"role": "me", "text": text, "at": self.now - ago}],
                                ends=[self.now - 800] + ([handled] if handled else []))
        self.lead = dict(COORD, state="working" if status == "busy" else "done", status=status)

    def test_il_te_le_laisse(self):
        self.everywhere(1)
        self.assertEqual([i["key"].rsplit("/", 1)[0] for i in F.waiting_items()], ["p/t4-a7/relais"])
        self.told(850)  # ton message date d'avant : il ne répondait pas à cette question
        self.everywhere(1)

    def test_ta_reponse_au_coordinateur_le_retire(self):
        key = F.waiting_items()[0]["key"]
        self.sent("coordinateur")
        self.everywhere(0)
        os.remove(F.outbox_path(self.coord))
        self.told(600)  # il y travaille encore, dix minutes après
        self.everywhere(0)
        self.assertEqual(F.waiting_items(), [])
        self.assertEqual(F.waiting_items(held=True), [{"key": key, "held": True}])  # la même question ne sera pas redite
        page = F.project_page(SLUG, self.coord)
        self.assertIn("Tu as répondu au coordinateur", html.unescape(page))

    def test_il_revient_si_l_enfant_n_est_pas_reparti(self):
        self.told(600, handled=self.now - F.RELAY_GRACE + 30, status="idle")
        self.everywhere(0)
        self.told(600, handled=self.now - F.RELAY_GRACE - 30, status="idle")
        self.everywhere(1)
        self.told(600, handled=self.now - F.RELAY_GRACE - 30)  # occupé à autre chose, bien après ta réponse
        self.everywhere(1)

    def test_il_te_le_laisse_de_nouveau(self):
        key = F.waiting_items()[0]["key"]
        self.told(600)
        self.toi("Et la version ?", self.now - 60)
        self.everywhere(1)
        self.assertNotEqual(F.waiting_items()[0]["key"], key)  # une autre question : elle se signale à son tour

    def note(self, text, ago, auto):
        with mock.patch.object(F.time, "time", return_value=self.now - ago):
            F.sent_note(self.coord, "coordinateur", text, auto)

    def test_un_message_automatique_n_est_pas_ta_reponse(self):
        self.note("Tâche planifiée (chaque jour) : fais le point", 601, True)
        self.told(600, text="Tâche planifiée (chaque jour) : fais le point")
        self.everywhere(1)
        with open(F.outbox_path(self.coord), "w", encoding="utf-8") as f:  # le même, encore dans la file
            json.dump({"coordinateur": [{"id": "a" * 12, "text": "fais le point", "at": self.now, "state": "queued", "auto": True}]}, f)
        self.everywhere(1)

    def test_un_message_ecrit_avant_et_remis_apres(self):
        self.note("continue", 850, False)  # écrit avant qu'il te laisse l'enfant, remis à la fin de son tour
        self.told(600, text="continue")
        self.everywhere(1)
        self.note("Postgres", 610, False)
        self.told(600, text="continue\n\nPostgres")  # remis avec ta réponse, elle, écrite après
        self.everywhere(0)

    def test_une_tache_planifiee_apres_ta_reponse_ne_la_prolonge_pas(self):
        self.note("Tâche planifiée", 100, True)
        self.told(600, handled=self.now - 400)
        self.reader.items.append({"role": "me", "text": "Tâche planifiée", "at": self.now - 100})
        self.everywhere(1)  # son tour à lui dure encore, le tien est fini depuis longtemps

    def test_ce_que_dit_le_front_est_marque(self):
        with mock.patch.object(F, "coordinator_session", lambda root, force=False, wait=True: COORD):
            F.say(self.root, self.coord, "coordinateur", "consigne")
            F.post_message(self.root, self.coord, "coordinateur", "ma réponse")
        self.assertEqual([(r["text"], r["auto"]) for r in F.sent_log(self.coord, "coordinateur")], [("consigne", True), ("ma réponse", False)])
        self.assertEqual([r["auto"] for r in F.outbox(self.coord)["coordinateur"]], [True, False])

    def test_une_pr_qu_il_te_laisse_compte_aussi(self):
        self.watch = "on"
        self.log([R.row(self.now - 900, "ci_failed")], batches=[self.batch(0, 1, self.now - 890, self.now - 800)])
        self.blocked(group="Prêt pour relecture", state="done", waitingFor=None, pr={"state": "OPEN", "checks": "échec", "url": "https://x/1"})
        self.everywhere(1)
        self.assertEqual([i["key"].rsplit("/", 1)[0] for i in F.waiting_items()], ["p/t4-a7/relais"])


class TestListeIllisible(Waiting):
    def test_la_derniere_bonne_liste_reste_affichee(self):
        def read(rc, rows):
            with mock.patch.object(F, "claude", lambda args, **kw: (rc, json.dumps(rows) if rows else "")), \
                    mock.patch.object(F, "SESSIONS_KEPT", os.path.join(self._tmp.name, "s.json")):
                return F.read_sessions()
        read(0, [session()])
        read(1, [])  # la commande échoue
        self.assertEqual(F.sessions(wait=False), [session()])
        self.assertEqual(F.sessions(), [])  # une action, elle, ne part jamais d'une liste périmée
        F._SESS["lost"] = time.time() - 601
        self.assertEqual(F.sessions(wait=False), [])

    def test_les_pages_ouvertes_ne_relancent_pas_la_commande_a_chaque_lecture(self):
        for age, wait, asked in ((5, False, False), (5, True, True), (F.SHOWN_AGE + 1, False, True)):
            F._SESS["t"] = time.time() - age
            F._SESS_WANT.clear()
            F.sessions(wait=wait)
            self.assertEqual(F._SESS_WANT.is_set(), asked, (age, wait))
        F._SESS_WANT.clear()


class TestMemeNombre(Waiting):
    def test_enfant_coordinateur_session_neuve_et_compte(self):
        os.makedirs(os.path.join(self.coord, "children", "neuf"))
        self.lead = dict(COORD, state="blocked")
        self.live = asks("neuve")
        self.listed(session("blocked", "idle"), session(sid="neuve", name="neuf"))
        self.acc = {"accounts": [{"number": 1, "label": "perso", "active": True, "status": "relogin_required"}]}
        got = self.places()
        self.assertEqual(got, {"accueil": 4, "projet": 3, "barre": 4, "titre": 4, "relu": 4})
        page = F.index_page(True)
        self.assertIn('href="/p/p/c/neuf"', page)  # la demande mène à celui qui la fait, pas au coordinateur
        items = {i["key"]: i["url"] for i in F.waiting_items()}
        self.assertEqual(items["p/neuf/autorisation"], "/p/p/c/neuf#asks")
        self.assertEqual(len(items), 4)

    def test_la_demande_du_coordinateur_compte_une_fois(self):
        self.blocked(group="En cours", state="working", waitingFor=None)
        self.live = asks("coord")
        self.everywhere(1)

    def test_au_dela_de_quatre(self):
        self.overview(*[R.kid("e%d" % n, state="blocked", mergeError=None, sessionId="%08d" % n) for n in range(6)])
        self.everywhere(6)
        self.assertIn("2 autres choses t&#x27;attendent", F.index_page(True).replace("&nbsp;", " "))

    def test_l_etat_change_avec_ce_qui_attend(self):
        state = lambda: ui.waiting_marks(F.global_info())["liens"]["/p/p/"]["etat"]
        self.overview(R.kid("a", sessionId="a"))
        first = state()
        self.assertEqual(first, state())
        self.overview(R.kid("b", sessionId="b"))  # le même nombre, mais ce n'est plus le même enfant
        self.assertNotEqual(first, state())


class TestFinDuTour(unittest.TestCase):
    def test_ends(self):
        at = lambda n: "2026-12-23T09:00:%02d.000Z" % n
        user = lambda n, text: {"type": "user", "timestamp": at(n), "message": {"content": text}}
        said = lambda n, stop="end_turn": {"type": "assistant", "timestamp": at(n), "message": {
            "stop_reason": stop, "content": [{"type": "text", "text": "ok"}]}}
        reader = F.ThreadReader()
        for line, n in ((user(1, "bonjour"), 0), (said(2, "tool_use"), 0), (said(3), 1), (user(4, "encore"), 1), (said(5), 2)):
            reader.line(line)
            self.assertEqual(len(reader.ends), n, line)
        self.assertEqual(reader.ends, [F.stamp_seconds(at(3)), F.stamp_seconds(at(5))])


if __name__ == "__main__":
    unittest.main()
