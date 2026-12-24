"""Ce qui t'attend, partout pareil et à jour (front.py, ui.py) : python3 -m unittest discover tests (non installés).

Le suivi écrit overview.json chaque minute ; entre deux passages, une réponse déjà donnée ne doit plus être comptée, et
l'accueil, la colonne de gauche, la barre du haut et les notifications doivent dire la même chose."""
import html
import itertools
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


BUSY = {"state": "working", "group": "En cours"}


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
        F._SESS.update({"data": list(rows), "good": list(rows), "from": at, "t": at + 1})

    def mark(self, name, child="t4-a7", text=""):
        os.makedirs(os.path.join(self.coord, "children", child), exist_ok=True)
        with open(os.path.join(self.coord, "children", child, name), "w", encoding="utf-8") as f:
            f.write(text)

    def sent(self, who="t4-a7", state="sent", ago=5, text="oui"):
        with open(F.outbox_path(self.coord), "w", encoding="utf-8") as f:
            json.dump({who: [{"id": "a" * 12, "text": text, "typed": text, "files": [], "state": state,
                              "at": time.time() - ago, "sent_at": time.time() - ago, "why": "",
                              "alone": ["t4-a7", time.time() - ago]}]}, f)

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
        self.everywhere(0)
        F._SESS.update(lost=time.time(), data=[])  # la commande échoue : la dernière bonne liste reste vraie, il ne revient pas
        self.everywhere(0)

    def talk(self, turn, ended=0):
        """La conversation de l'enfant : son dernier message reçu à l'instant turn, la fin de son tour à ended."""
        path = os.path.join(self._tmp.name, "fil.jsonl")
        with open(path, "w", encoding="utf-8"):
            pass
        os.utime(path, (max(turn, ended), max(turn, ended)))
        return (mock.patch.object(F, "conversation_path", lambda sid: path if sid == SID else None),
                mock.patch.object(F, "thread_reader", lambda p: (
                    mock.Mock(taken=turn, ended=ended, items=[], ends=[ended] if ended else []) if p else None, "1")))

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

    def test_une_commande_n_est_pas_une_reponse(self):
        for state in ("queued", "sent"):
            self.sent(state=state, text="/context")
            self.everywhere(1, state)

    def test_autorisation_puis_autre_chose(self):
        """Autorisation donnée, mais la liste, plus récente que le suivi, dit qu'il attend déjà autre chose, ou a échoué."""
        self.blocked(state="working", ask=1, waitingFor="permission")
        self.live = {}
        for live in (session("blocked", "idle", waitingFor="input needed"), session("failed", None, pid=None)):
            self.listed(live)
            self.assertEqual(self.group(), "En attente de toi", live["state"])

    def test_pause_douce(self):
        """Il finit son tour parce que tu as demandé la pause : sa PR n'est pas « à relire »."""
        self.blocked(pr={"state": "OPEN", "checks": "ok", "url": "https://x/1"})
        self.mark("PAUSED")
        self.listed(session("done", "idle"))
        self.assertEqual(self.group(), "En pause")
        self.assertEqual(F.waiting_items(), [])

    def test_pause_en_cours(self):
        """La pause pose sa marque avant de l'arrêter : rien à te signaler entre les deux."""
        with open(os.path.join(self.coord, "PAUSED"), "w", encoding="utf-8") as f:
            f.write("2026-12-23T10:00:00\n")
        self.mark("PAUSED")
        later = time.time() + 3
        os.utime(os.path.join(self.coord, "children", "t4-a7", "PAUSED"), (later, later))
        self.assertEqual(self.group(), "En pause")
        with open(os.path.join(self.coord, "PAUSED"), "w", encoding="utf-8") as f:
            f.write("soft 2026-12-23T10:00:00\n")  # pause douce : il n'est pas arrêté, sa question reste
        self.assertEqual(self.group(), "En attente de toi")

    def test_sans_identifiant_de_session(self):
        self.blocked(sessionId=None)  # le suivi n'a pas pu lire les sessions à sa dernière passe
        self.everywhere(1)
        self.sent()
        self.everywhere(0)

    def test_le_suivi_n_a_pas_pu_lire_les_sessions(self):
        """Il répète l'état d'avant ta réponse, sans la session : la liste du front, elle, dit qu'il travaille."""
        self.blind(20)
        self.listed(session(cwd=self.root), after=-10)
        self.everywhere(0)
        self.listed(session("blocked", "idle", cwd=self.root), after=-10)
        self.everywhere(1)

    def blind(self, ago):
        """Une passe qui n'a pas pu lire les sessions ; la dernière qui l'a pu les a lues « ago » secondes avant elle."""
        path = os.path.join(self.coord, "overview.json")
        self.blocked(sessionId=None)
        with open(path, encoding="utf-8") as f:
            data = dict(json.load(f), sessions_available=False)
        if ago is not None:
            data["sessions_at"] = os.path.getmtime(path) - ago
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)

    def test_une_question_plus_recente_que_la_liste_reste(self):
        """Le front l'a vu travailler, puis il a posé sa question, que le suivi a vue ; ensuite plus personne ne lit rien."""
        for ago in (20, None, 0):  # None : un suivi plus ancien, qui ne dit pas quand il a lu les sessions
            self.blind(ago)
            for state, status in (("working", "busy"), ("done", "idle")):
                self.listed(session(state, status, cwd=self.root), after=-40)
                self.everywhere(1, (ago, state))
            self.listed(session(cwd=self.root))  # lue après cette passe, elle, elle vaut mieux qu'elle
            self.everywhere(0, ago)

    def test_ta_reponse_pendant_que_plus_rien_ne_se_lit(self):
        self.blind(40)
        self.listed(session("blocked", "idle", cwd=self.root), after=-60)
        conv, reader = self.talk(time.time() - 30)  # arrivée après la dernière lecture, avant cette passe
        with conv, reader:
            self.everywhere(0)

    def test_heure_d_hiver(self):
        """« updated » est à l'heure locale, sans décalage : à l'heure répétée, il se lit une heure trop tôt."""
        self.blocked(state="failed", waitingFor=None)
        path = os.path.join(self.coord, "overview.json")
        data, end = F.read_json(path), os.path.getmtime(path)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(dict(data, updated=R.iso(end - 3600)), f)
        conv, reader = self.talk(end - 700)  # son dernier message date d'avant la passe : il a bien échoué
        with conv, reader:
            self.assertEqual(self.group(), "En attente de toi")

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


    def test_un_message_du_front_n_est_pas_ta_reponse(self):
        with open(F.outbox_path(self.coord), "w", encoding="utf-8") as f:
            json.dump({"coordinateur": [{"id": "a" * 12, "text": "Tâche planifiée", "at": time.time(), "state": "queued", "auto": True}]}, f)
        self.everywhere(1)

    def test_sa_rangee_apres_une_commande(self):
        self.lead = dict(COORD, id="c0", state="working", status="idle")
        for asked, act in ((True, "blocked"), (False, "idle")):
            with mock.patch.object(F, "asked_before_command", lambda s: asked), mock.patch.object(F, "replied", lambda coord, s: False), \
                    mock.patch.object(ui, "project", side_effect=ui.project) as drawn:
                F.project_page(SLUG, self.coord, True)
            self.assertIn(act, [a["activity"] for a in list(drawn.call_args[0]) + list(drawn.call_args[1].values())
                                if isinstance(a, dict) and "activity" in a])

    def test_une_commande_ne_fait_pas_oublier_sa_question(self):
        """Après /context, Claude Code dit la session au travail alors qu'aucun tour ne tourne."""
        self.lead = dict(COORD, id="c0", state="working", status="idle")
        os.makedirs(os.path.join(self._tmp.name, "jobs", "c0"))
        def noted(state):
            with open(os.path.join(self._tmp.name, "jobs", "c0", "timeline.jsonl"), "w", encoding="utf-8") as f:
                f.write(json.dumps({"state": "working", "at": "x"}) + "\n" + json.dumps({"state": state, "at": "x"}) + "\n{coupé")
        for state, turn, status, n in (("blocked", 20, "idle", 1), ("done", 20, "idle", 0), ("blocked", 10, "idle", 0), ("blocked", 20, "busy", 0)):
            noted(state)
            self.lead["status"] = status
            reader = mock.Mock(turn_at=turn, taken=10, items=[], asked=[], ends=[15])
            with mock.patch.object(F, "CLAUDE_HOME", self._tmp.name), mock.patch.object(F, "thread_reader", lambda p: (reader, "1")):
                self.everywhere(n, (state, turn, status))


class TestLaisseParLeCoordinateur(Waiting):
    """Il t'a laissé un enfant (fichier TOI) : ta réponse va au coordinateur, pas à l'enfant."""

    def setUp(self):
        super().setUp()
        now = self.now = time.time()
        self.lead = dict(COORD)
        self.log([R.row(now - 900, "blocked", detail="Postgres ou SQLite ?")], batches=[self.batch(0, 1, now - 890, now - 800)])
        self.toi("Postgres ou SQLite ?", now - 810)
        self.reader = mock.Mock(taken=now - 890, ended=now - 800, items=[], asked=[], ends=[now - 800])
        self.talks = {}  # la conversation d'un enfant, par session ; celle du coordinateur est self.reader
        for name, fake in (("conversation_path", lambda sid: sid),
                           ("thread_reader", lambda path: (self.reader if path == "coord" else self.talks.get(path), "1"))):
            p = mock.patch.object(F, name, fake)
            p.start()
            self.addCleanup(p.stop)

    def told(self, ago, handled=0, status="busy", text="oui", alone="t4-a7"):
        """Ton message, arrivé dans la conversation du coordinateur. alone : le seul enfant qui t'attendait quand tu l'as
        envoyé ; None : le front n'en sait rien de plus (tapé dans un terminal, ou déjà noté par le test)."""
        if alone is not None:
            self.note(text, ago + 1, False, alone)
        self.reader = mock.Mock(taken=self.now - ago, ended=handled, items=[{"role": "me", "text": text, "at": self.now - ago}],
                                asked=[self.now - ago], ends=[self.now - 800] + ([handled] if handled else []))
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

    def note(self, text, ago, auto, alone="t4-a7"):
        with mock.patch.object(F.time, "time", return_value=self.now - ago):
            F.sent_note(self.coord, "coordinateur", text, auto, alone and [alone, self.now - ago])

    def test_un_message_automatique_n_est_pas_ta_reponse(self):
        self.note("Tâche planifiée (chaque jour) : fais le point", 601, True)
        self.told(600, text="Tâche planifiée (chaque jour) : fais le point", alone=None)
        self.everywhere(1)
        with open(F.outbox_path(self.coord), "w", encoding="utf-8") as f:  # le même, encore dans la file
            json.dump({"coordinateur": [{"id": "a" * 12, "text": "fais le point", "at": self.now, "state": "queued", "auto": True}]}, f)
        self.everywhere(1)

    def test_un_message_ecrit_avant_et_remis_apres(self):
        self.note("continue", 850, False)  # écrit avant qu'il te laisse l'enfant, remis à la fin de son tour
        self.told(600, text="continue", alone=None)
        self.everywhere(1)
        self.note("Postgres", 610, False)
        self.told(600, text="continue\n\nPostgres", alone=None)  # remis avec ta réponse, elle, écrite après
        self.everywhere(0)

    def test_une_tache_planifiee_apres_ta_reponse_ne_la_prolonge_pas(self):
        self.note("Tâche planifiée", 100, True)
        self.told(600, handled=self.now - 400)
        self.reader.items.append({"role": "me", "text": "Tâche planifiée", "at": self.now - 100})
        self.reader.asked.append(self.now - 100)
        self.everywhere(1)  # son tour à lui dure encore, le tien est fini depuis longtemps

    def test_une_commande_au_coordinateur_n_est_pas_ta_reponse(self):
        self.sent("coordinateur", text="/compact")
        self.everywhere(1)
        os.remove(F.outbox_path(self.coord))
        self.told(60, text="/context")
        self.reader.asked = []  # ThreadReader n'y met pas les commandes de Claude Code
        self.everywhere(1)

    def test_le_message_de_relance_n_est_pas_ta_reponse(self):
        self.told(60, text="Ta session a été relancée dans une copie, avec les réglages actuels du projet. Relis coord/config.env.")
        self.everywhere(1)
        with open(os.path.join(R.ROOT, "templates", "coord", "start-coordinator.sh"), encoding="utf-8") as f:
            src = f.read()
        with open(os.path.join(R.ROOT, "locales", "fr.json"), encoding="utf-8") as f:
            fr = json.load(f)
        said = [m for m in re.findall(r'(?:MSG|FIRST)="\$\(t "([^"]+)"', src)]
        self.assertGreaterEqual(len(said), 4)
        for text in said:  # tout ce que ce script écrit lui-même au coordinateur est reconnu, dans les deux langues
            self.assertTrue(text.startswith(F.SERVICE_TEXTS), text)
            self.assertTrue(fr[text].startswith(F.SERVICE_TEXTS), fr[text])

    def test_oui_deja_envoye_un_autre_jour(self):
        self.note("oui", 90000, False)
        self.told(60, text="oui")
        self.reader.items.insert(0, {"role": "me", "text": "oui", "at": self.now - 89990})  # celui de la veille, déjà arrivé
        self.everywhere(0)

    def test_tape_dans_un_terminal(self):
        """Helie ne sait pas qui t'attendait alors : seul un message qui désigne l'enfant compte."""
        self.told(60, text="Postgres", alone=None)
        self.everywhere(1)
        self.told(60, text="Pour t4-a7 : Postgres", alone=None)
        self.everywhere(0)

    def test_un_message_court_n_en_cache_pas_un_autre(self):
        self.note("ok", 700, False)
        self.note("Tâche planifiée (chaque jour) : relis les tokens, ok ?", 601, True)
        self.told(600, text="Tâche planifiée (chaque jour) : relis les tokens, ok ?", alone=None)
        self.everywhere(1)
        self.note("va", 850, False)  # écrit avant qu'il te laisse l'enfant
        self.told(600, text="t4-a7 : prends Postgres, on va au plus simple", alone=None)  # tapé dans un terminal
        self.everywhere(0)

    def test_un_tour_sans_fin_te_le_rend(self):
        self.told(F.TOLD_MAX - 30 if F.TOLD_MAX < 800 else 700)
        self.everywhere(0)
        with mock.patch.object(F, "TOLD_MAX", 600):
            self.everywhere(1)

    def scene(self, *left, **others):
        """left : les enfants qu'il t'a laissés ; others : nom=ce qui change, pour les autres (« _ » vaut « - »)."""
        self.handed = left
        kids = dict({n: {} for n in left}, **{n.replace("_", "-"): kw for n, kw in others.items()})
        self.overview(*[R.kid(n, **dict({"title": "Titre de " + n, "state": "blocked", "mergeError": None, "sessionId": n}, **kw))
                        for n, kw in kids.items()])
        self.hand_over()

    def hand_over(self):
        now, left = self.now, self.handed
        self.log([R.row(now - 900, "blocked", n, detail="?") for n in left], batches=[self.batch(0, len(left), now - 890, now - 800)])
        for n in left:
            self.toi("?", now - 810, n)

    def writes(self, text):
        """Tu envoies ce message au coordinateur depuis sa page ; il est encore dans sa file."""
        self.assertTrue(F.post_message(self.root, self.coord, "coordinateur", text)[0])

    def arrives(self):
        """Toute la file arrive dans sa conversation, et il s'y met."""
        rows = F.outbox(self.coord)["coordinateur"]
        self.reader = mock.Mock(taken=rows[-1]["at"], ended=0, ends=[], asked=[r["at"] for r in rows],
                                items=[{"role": "me", "text": r["text"], "at": r["at"]} for r in rows])
        self.lead = dict(COORD, state="working", status="busy")
        os.remove(F.outbox_path(self.coord))

    def forget(self):
        self.lead, self.reader = dict(COORD), mock.Mock(items=[], asked=[], ends=[], taken=0)
        for path in (F.outbox_path(self.coord), F.sent_path(self.coord)):
            if os.path.exists(path):
                os.remove(path)

    def left(self):
        data = F.with_asks(SLUG, F.read_json(os.path.join(self.coord, "overview.json")))[0]
        return [c["name"] for c in data["children"] if c["group"] == "En attente de toi"]

    def test_plusieurs_enfants_laisses(self):
        """Ta réponse ne retire que ceux dont elle parle."""
        self.scene("base", "domaine")
        for text, left in (("fais le point", "base domaine"), ("Pour base : Postgres", "domaine"), ("Titre de domaine : example.com", "base"),
                           ("base : Postgres, domaine : example.com", ""), ("la database est lente", "base domaine"),
                           ("Pour base, prends Postgres", "domaine"), ("on garde la base actuelle", "base domaine")):
            self.forget()
            self.writes(text)
            self.assertEqual(self.left(), left.split(), text)
            self.arrives()
            self.assertEqual(self.left(), left.split(), text)

    def test_deux_messages_a_la_suite(self):
        self.scene("base", "domaine")
        self.writes("Pour base : Postgres")
        self.writes("example.com")  # il ne restait que lui
        self.assertEqual(self.left(), [])
        self.arrives()
        self.assertEqual(self.left(), [])
        self.scene("domaine", base=BUSY)  # « base » est relancée la première
        self.assertEqual(self.left(), [])
        self.forget()
        self.scene("base", "domaine")
        self.writes("example.com")  # l'inverse : il en restait deux
        self.writes("Pour base : Postgres")
        self.assertEqual(self.left(), ["domaine"])
        self.arrives()
        self.assertEqual(self.left(), ["domaine"])

    def test_ce_qui_change_apres_ton_message(self):
        """Il vaut pour qui t'attendait quand tu l'as envoyé, quoi que deviennent les autres ensuite."""
        closed = {"state": "done", "group": "Résolu", "pr": {"state": "CLOSED", "url": "u"}}
        self.scene("base", "domaine")
        self.writes("laisse tomber celle-là")
        self.arrives()
        for later in (BUSY, closed, {"state": "done", "group": "Inactif"}):
            self.scene("domaine", base=later)
            self.assertEqual(self.left(), ["domaine"], later)
        self.forget()
        for before in (BUSY, closed, {"state": "done", "group": "Inactif"}, {"group": "Prêt pour relecture", "state": "done"}):
            self.scene("domaine", base=before)
            self.writes("example.com")
            self.arrives()
            self.assertEqual(self.left(), [], before)
            self.scene("domaine", base={})  # l'autre se met à t'attendre : il ne te rend pas celui à qui tu as répondu
            self.assertEqual(self.left(), ["base"], before)
            self.scene("domaine", base=BUSY)
            self.assertEqual(self.left(), [], before)
            self.forget()

    def test_le_seul_qui_t_attendait(self):
        ask = {"ask": 1, "waitingFor": "permission"}
        who = lambda: (F.only_waiting(self.coord) or [None])[0]
        for left, others, alone in ((("base",), {}, "base"), (("base", "domaine"), {}, None), (("base",), {"front": BUSY}, "base"), ((), {"front": BUSY}, None),
                                    (("base",), {"front": {}}, None),  # bloqué aussi, sans t'avoir été laissé
                                    (("base",), {"front": ask}, "base"),  # une autorisation se donne dans sa fenêtre
                                    (("base",), {"front": {"waitingFor": "permission prompt"}}, "base")):
            self.live = asks(*[n for n, kw in others.items() if kw.get("ask")])
            self.scene(*left, **others)
            self.assertEqual(who(), alone, (left, others))
        self.live = {}
        self.scene("base")
        with mock.patch.object(F, "coordinator_waits", lambda *a, **k: ("answer", False)):  # sa propre question : ta réponse peut être pour lui
            self.assertIsNone(who())
            self.writes("oui")
        self.assertEqual(self.left(), ["base"])
        with mock.patch.object(F, "coordinator_waits", lambda *a, **k: ("failed", False)):  # arrêté sur une erreur : ce n'est pas une question
            self.assertEqual(who(), "base")
        for broken in ("", "[]", '{"children": 3}', '{"children": [3]}'):  # rien de tout cela n'empêche un envoi
            with open(os.path.join(self.coord, "overview.json"), "w", encoding="utf-8") as f:
                f.write(broken)
            self.assertIsNone(who(), broken)
            self.writes("encore")
        self.assertIsNone(F.only_waiting(self.coord + "x"))

    def later(self, seconds):
        """Le temps passe : tout ce qui est noté, et les conversations, vieillissent d'autant."""
        self.now -= seconds
        for path in (F.outbox_path(self.coord), F.sent_path(self.coord)):
            data = F.read_json(path)
            for r in [r for rows in (data or {}).values() for r in rows]:
                r["at"] -= seconds
                if r.get("alone"):
                    r["alone"][1] -= seconds
            if data:
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(data, f)
        self.reader.ends = [t - seconds for t in self.reader.ends]
        self.reader.asked = [t - seconds for t in self.reader.asked]
        self.reader.items = [dict(it, at=it["at"] - seconds) for it in self.reader.items]
        self.hand_over()

    def answers(self):
        """Il finit son tour, et ne relance personne."""
        self.reader.ends = self.reader.ends + [time.time()]
        self.lead = dict(COORD)

    def test_un_echange_a_plusieurs_messages(self):
        """Après ton premier message plus rien n'est affiché ; la suite de l'échange porte sur le même enfant."""
        self.scene("base")
        self.writes("quelle différence entre les deux ?")
        self.arrives()
        self.later(20)
        self.answers()
        self.later(100)
        self.writes("Postgres")
        self.arrives()
        self.later(F.RELAY_GRACE)  # il travaille sur ta vraie réponse, le premier tour est fini depuis longtemps
        self.assertEqual(self.left(), [])
        self.answers()
        self.later(F.RELAY_GRACE + 20)
        self.assertEqual(self.left(), ["base"])  # il n'en a rien fait
        self.forget()
        self.writes("fais le point")
        for _turn in range(5):  # on parle longtemps d'autre chose : il ne reste pas caché tant que dure la conversation
            self.arrives()
            self.later(20)
            self.answers()
            self.later(170)
            self.writes("et ensuite ?")
        self.assertEqual(F.only_waiting(self.coord), None)
        self.arrives()
        self.later(30)
        self.assertEqual(self.left(), ["base"])

    def test_le_meme_mot_deux_fois(self):
        self.scene("base")
        self.writes("oui")
        self.scene("base", "domaine")
        self.assertEqual(self.left(), ["domaine"])
        self.writes("oui")  # remis d'un bloc avec le premier : chacun vaut pour le sien
        self.arrives()
        self.assertEqual(self.left(), [])
        self.reader.items = [{"role": "me", "text": "oui\n\noui", "at": self.reader.asked[-1]}]
        self.reader.asked = self.reader.asked[-1:]
        self.assertEqual(self.left(), [])

    def test_reessayer(self):
        """Il repart maintenant : il vaut pour qui t'attend maintenant."""
        self.scene("base")
        self.writes("Postgres")
        box = F.outbox(self.coord)
        box["coordinateur"][0].update(state="failed", why="panne")
        F.outbox_save(self.coord, box)
        self.assertEqual(self.left(), ["base"])
        send_id = box["coordinateur"][0]["id"]
        self.scene("base", "domaine")
        self.assertTrue(F.cancel_message(SLUG, self.root, self.coord, "coordinateur", send_id, "reessayer")[0])
        self.assertEqual(self.left(), ["base", "domaine"])
        self.arrives()
        self.assertEqual(self.left(), ["base", "domaine"])

    def test_un_message_a_propos_d_un_autre_enfant(self):
        done = {"state": "done", "group": "Résolu", "resolved": True}
        self.scene("base", front=BUSY, t12_login=dict(BUSY, pr={"state": "OPEN", "url": "https://github.com/a/b/pull/45"}),
                   t7_menu=dict(done, title="Accueil"), t3_s3_upload=dict(done, title="Mode sombre"), fix_node_20=done)
        for text in ("relance front, il est figé", "Demande à front où il en est", "dis à Front de continuer", "relance login", "les logins cassent",
                     "où en est t12 ?", "fusionne la #45", "regarde la PR 45", "fusionne la PR n° 45", "fusionne la 45",
                     "t7-menu : il manque un test", "rouvre t7", "« Accueil » : à refaire"):
            self.forget()
            self.writes(text)
            self.assertEqual(self.left(), ["base"], text)
        for text in ("Postgres", "la base doit être Postgres", "oui, fais au plus simple", "l'accueil attendra, prends SQLite", "mets-les sur S3",
                     "20 Mo maximum", "en mode sombre aussi", "prends la version 46"):
            self.forget()
            self.writes(text)
            self.assertEqual(self.left(), [], text)

    def test_ce_qui_n_est_pas_ta_reponse(self):
        self.told(60, text="/kb range la mémoire", alone="t4-a7")  # un skill, arrivé dans sa conversation
        self.everywhere(1)
        self.told(60, text="[Request interrupted by user]")  # à la même seconde qu'un vrai message
        self.everywhere(1)
        text = "Tâche planifiée (chaque jour) : fais le point"  # deux fois la même, la seconde écrite pendant la remise de la première
        self.note(text, 215, True)
        self.note(text, 203, True)
        self.told(60, text=text, alone=None)
        self.reader.items.insert(0, {"role": "me", "text": text, "at": self.now - 200})
        self.reader.asked.append(self.now - 200)
        self.everywhere(1)

    def test_un_long_journal_colle(self):
        self.scene("base", api=dict(BUSY, title="Connexion"))
        began = time.process_time()
        self.writes("Regarde ce journal :\n" + "2026-12-23 10:00:00 GET /v1/api: /users 200 api ok\n" * 6000)
        self.assertEqual(self.left(), ["base"])
        self.assertLess(time.process_time() - began, 5)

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


    def test_une_seule_relecture_a_la_fois(self):
        seen = []

        def slow(args, **kw):
            F._SESS["t"] = time.time() - F.SHOWN_AGE - 1
            F._SESS_WANT.clear()
            F.sessions(wait=False)  # une page lit la liste pendant que la commande tourne
            seen.append(F._SESS_WANT.is_set())
            return 0, json.dumps([session()])
        with mock.patch.object(F, "claude", slow), mock.patch.object(F, "SESSIONS_KEPT", os.path.join(self._tmp.name, "s.json")):
            F.read_sessions()
        self.assertEqual((seen, F._SESS["reading"]), ([False], False))

    def test_un_echec_ne_rajeunit_ni_n_efface_la_liste(self):
        kept = os.path.join(self._tmp.name, "s.json")
        with mock.patch.object(F, "SESSIONS_KEPT", kept):
            with mock.patch.object(F, "claude", lambda args, **kw: (0, json.dumps([session()]))):
                F.read_sessions()
            began = F._SESS["from"]
            with mock.patch.object(F, "claude", lambda args, **kw: (1, "")):
                F.read_sessions()
        self.assertEqual((F._SESS["from"], F.read_json(kept)), (began, [session()]))


class TestMemeRegleQueLeSuivi(unittest.TestCase):
    def test_group_for(self):
        """Le front et le suivi rangent un enfant pareil, quel que soit son état."""
        with open(os.path.join(R.ROOT, "templates", "coord", "overview.py"), encoding="utf-8") as f:
            src = f.read()
        ns = {}
        exec(compile(src[src.index("def group_of("):src.index("def accounts_info(")], "overview.py", "exec"), ns)
        prs = [None, {"state": "MERGED"}] + [{"state": "OPEN", "checks": k, "review": r} for k in ("ok", "échec")
                                            for r in (None, "APPROVED", "CHANGES_REQUESTED")]
        for state, waits, ask, paused, yours, auto, err, pr, done in itertools.product(
                ("working", "blocked", "failed", "done", "stopped", None), (None, "pending", "merged", "closed", "late"),
                (None, 1), (False, True), (False, True), (False, True), (None, "conflit"), prs, (False, True)):
            c = {"state": state, "waits": waits, "ask": ask, "paused": paused, "yours": yours, "autoMerge": auto, "mergeError": err,
                 "pr": pr, "resolved": done}
            if F.group_for(c) != ns["group_of"](c):
                self.fail("%s : %s ici, %s dans le suivi" % (c, F.group_for(c), ns["group_of"](c)))


class TestCites(unittest.TestCase):
    def test_cited(self):
        kids = [{"name": n, "title": t} for n, t in (("t1-login", "Connexion"), ("t2-google", "Connexion Google"), ("front", "Tarif"), ("api", ""))]
        for text, names in (("Connexion Google : oui, garde OAuth", {"t2-google"}), ("Pour connexion : non. connexion google : oui", {"t1-login", "t2-google"}),
                            ("Pour api : garde les routes du front actuel", {"api"}), ("la tarification attendra", set()), ("le tarif est bon", set()),
                            ("« Tarif » : 9 €", {"front"}), ("t1-login et t2-google : oui", {"t1-login", "t2-google"}), ("xt1-login", set()),
                            ("for front use Vite", {"front"}), ("", set())):
            self.assertEqual(F.cited(F.flat(text), kids)[0], names, text)

    def test_peut_etre(self):
        kids = [{"name": n, "title": t, "group": g} for n, t, g in (
            ("t1-login", "Connexion", "En cours"), ("t2-menu", "Connexion", "Résolu"), ("front", "Site", "En cours"), ("kb", "Accueil", "Résolu"))]
        kids[0]["pr"], kids[1]["pr"] = ({"url": "https://github.com/a/b/pull/%d" % n, "state": st} for n, st in ((46, "OPEN"), (45, "MERGED")))
        for text, may in (("fusionne la 46", [{"t1-login"}]), ("relance front", [{"front"}]), ("où en est t2 ?", [{"t2-menu"}]), ("le login casse", [{"t1-login"}]), ("le menu casse", []),
                          ("voir #45", [{"t2-menu"}]), ("voir la PR 45", [{"t2-menu"}]), ("il en reste 45", []), ("l'accueil", []),
                          ("« connexion » : oui", [{"t1-login", "t2-menu"}]), ("vas-y", [])):
            named, maybe = F.cited(F.flat(text), kids)
            self.assertEqual((named, sorted(maybe, key=sorted)), (set(), may), text)

    def test_sans_les_pieces_jointes(self):
        self.assertEqual(F.own_words("Postgres\n\n%s\n- /x/site/inbox/a.png" % F.ATTACH_HEAD), "Postgres")


class TestDecoupage(unittest.TestCase):
    def test_sent_parts(self):
        def note(text, at=1):
            return {"text": text[:200], "size": len(text), "at": at, "auto": False}
        long = "mot " * 80 + "fin"
        parts = lambda text, *rows: (lambda got: got and [p for _r, p in got])(F.sent_parts([note(r) for r in rows], text, 10))
        self.assertEqual(parts("ok", "ok"), ["ok"])
        self.assertEqual(parts("un deux trois", "un", "deux trois"), ["un", "deux trois"])
        self.assertEqual(parts("ok ok", "ok", "ok ok"), ["ok ok"])
        self.assertEqual(parts(long + " oui", "oui", long), [long, "oui"])
        for text in ("tokens", "les ok", "ok bien", ""):
            self.assertIsNone(parts(text, "ok"), text)
        self.assertIsNone(F.sent_parts([note("ok", at=60)], "ok", 10))  # écrit après
        twice = [note("oui", at=1), note("oui", at=50), note("tâche", at=51)]  # à texte égal, le plus récent
        self.assertEqual([r["at"] for r, _p in F.sent_parts(twice, "oui tâche", 60)], [50, 51])
        self.assertEqual([r["at"] for r, _p in F.sent_parts(twice, "oui", 60)], [50])
        self.assertIsNone(parts("ok " * 2000 + "x", "ok", "ok ok"))  # sans y passer la journée


class TestMemeNombre(Waiting):
    def test_la_demande_d_une_session_toute_neuve(self):
        """La liste des sessions date d'avant sa naissance : on ne l'attribue pas au coordinateur, on attend de savoir."""
        self.blocked(group="En cours", state="working", waitingFor=None)
        self.mark("TASK.md", "neuf")
        self.live = asks("neuve")
        self.live["neuve"][0]["asked_at"] = time.time() - 10
        F._SESS_WANT.clear()
        self.assertEqual(F.waiting_items(), [])
        self.assertTrue(F._SESS_WANT.is_set())
        self.everywhere(1)
        self.listed(session(sid="neuve", name="neuf"))
        self.assertEqual([i["key"] for i in F.waiting_items()], ["p/neuf/autorisation"])
        F._SESS_WANT.clear()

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
        self.assertEqual(reader.taken, F.stamp_seconds(at(4)))
        for text in ("<command-name>/context</command-name>", "<local-command-stdout>rien</local-command-stdout>"):
            reader.line(user(7, text))  # une commande de Claude Code ne la met pas au travail
        self.assertEqual((reader.taken, len(reader.asked)), (F.stamp_seconds(at(4)), 2))
        reader.line(user(8, "et ça ?"))
        reader.line(user(9, "[Request interrupted by user]"))  # ni une consigne, ni du travail : la fin de ce tour
        self.assertEqual((reader.taken, len(reader.asked), reader.ends[-1]), (F.stamp_seconds(at(8)), 3, F.stamp_seconds(at(9))))


if __name__ == "__main__":
    unittest.main()
