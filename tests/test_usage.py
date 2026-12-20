"""Tests de la marge de la semaine (stats.consumption, relevé et réglage de front.py) : python3 -m unittest discover tests.

Aucun appel à cswap, au réseau ni aux vrais dossiers : les comptes sont simulés, les fichiers vont dans un dossier temporaire."""
import importlib.util
import io
import json
import os

os.environ["HELIE_LANG"] = "fr"  # ces tests lisent le français ; test_i18n vérifie l'anglais
import re
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
_DATA = tempfile.mkdtemp(prefix="helie-marge-")
os.environ["HELIE_DATA"] = _DATA  # avant l'import : front.py y range ses fichiers
sys.path.insert(0, ROOT)
import stats  # noqa: E402
_spec = importlib.util.spec_from_file_location("front_marge", os.path.join(ROOT, "front.py"))
F = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(F)

def tearDownModule():
    shutil.rmtree(_DATA, ignore_errors=True)   # le dossier de mkdtemp ci-dessus


FMT = "%Y-%m-%dT%H:%M:%S"
HOUR = 3600
DAY = 86400


def T(s):
    return time.mktime(time.strptime(s, FMT))


def iso(t):
    return time.strftime(FMT, time.localtime(t))


NOW = T("2026-12-07T12:30:00")


def acc(number, pct, reset, active=False, label=None, **kw):
    a = {"number": number, "label": label, "active": active, "weekPct": pct,
         "weekResetsAt": iso(reset) if isinstance(reset, (int, float)) else reset}
    a.update(kw)
    return a


def sample(t, n, pct, reset, active=True):
    return {"t": int(t), "n": n, "pct": float(pct), "reset": float(reset), "active": active}


def real_case(**kw):
    """Le scénario réel : compte 2 actif à 76 %, reset dans 5 j 3 h ; compte 1 à 0 % ; 55 fusions depuis le début de la semaine."""
    reset2 = NOW + 5 * DAY + 3 * HOUR
    ws = reset2 - 7 * DAY
    accounts = [acc(1, 0, NOW + 6 * DAY, label="claire.martin"), acc(2, 76, reset2, True, label="perso")]
    merged = [ws + (NOW - ws) * (i + 0.5) / 55 for i in range(55)]
    args = dict(accounts=accounts, history=[], merged_ts=merged, open_children=3, now=NOW,
                switch=(2, T("2026-12-02T17:47:26")), setting=None)
    args.update(kw)
    return stats.consumption(args["accounts"], args["history"], args["merged_ts"], args["open_children"], args["now"],
                             args["switch"], args["setting"])


def cost_case(per_task, accounts, open_children=0, setting=None, now=NOW):
    """Un coût par tâche voulu : 100 fusions et per_task x 100 points sur la semaine du compte actif."""
    return stats.consumption(accounts, [], [now - 3600 * i for i in range(1, 101)], open_children, now, None, setting)


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        d = self._tmp.name
        self._patches = [mock.patch.object(F, name, os.path.join(d, fn)) for name, fn in (
            ("USAGE_HISTORY", "usage-history.jsonl"), ("MARGE", "marge.json"), ("LAUNCH", "launch.json"),
            ("SWITCH_STATUS", "switch-status.json"))]
        self._patches.append(mock.patch.object(F, "FRONT", d))
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in self._patches:
            p.stop()
        self._tmp.cleanup()


class TestFormats(unittest.TestCase):
    def test_epoch(self):
        self.assertEqual(stats._epoch("2026-12-12T13:00:00Z"), stats._epoch("2026-12-12T13:00:00+00:00"))
        self.assertEqual(stats._epoch("2026-12-12T14:00:00+01:00"), stats._epoch("2026-12-12T13:00:00+00:00"))
        self.assertEqual(stats._epoch("2026-12-12T13:00:00.123456+00:00"), stats._epoch("2026-12-12T13:00:00+00:00") + 0.123456)
        self.assertEqual(stats._epoch("2026-12-12T13:00:00"), T("2026-12-12T13:00:00"))
        self.assertEqual(stats._epoch(12.5), 12.5)
        self.assertEqual(stats._epoch(7), 7.0)
        for bad in (None, "", "pas une date", True, [], float("nan")):
            self.assertIsNone(stats._epoch(bad))

    def test_when(self):
        self.assertEqual(stats._when(T("2026-12-07T15:20:00"), NOW), "aujourd'hui vers 15:20")
        self.assertEqual(stats._when(T("2026-12-08T03:10:00"), NOW), "demain vers 03:10")
        self.assertEqual(stats._when(T("2026-12-12T14:00:00"), NOW), "samedi 12 décembre vers 14:00")
        self.assertEqual(stats._when(T("2027-01-01T09:05:00"), NOW), "vendredi 1er janvier vers 09:05")

    def test_launched_count(self):
        a = {"current": {"groups": [{"name": "En cours", "count": 3}, {"name": "Résolu", "count": 40},
                                    {"name": "Pas encore lancé", "count": 2}, {"name": "Arrêté", "count": 1}]}}
        b = {"current": {"groups": [{"name": "En pause", "count": 2}]}}
        self.assertEqual(stats.launched_count([a, b]), 6)
        self.assertEqual(stats.launched_count([("x", a), ("y", b)]), 6)
        self.assertEqual(stats.launched_count([]), 0)


class TestThreshold(unittest.TestCase):
    def test_auto_threshold(self):
        self.assertEqual([stats.auto_threshold(n, 1.4) for n in (0, 2, 4, 8)], [97, 93, 89, 81])

    def test_bounds(self):
        self.assertEqual(stats.auto_threshold(0, 0.1), 98)
        self.assertEqual(stats.auto_threshold(60, 2.0), 0)

    def test_can_launch_auto_and_fixed(self):
        self.assertEqual(stats._can_launch(80, "auto", None, 1.4, 2), 7)   # floor(20 / 2,1) = 9, moins 2
        self.assertEqual(stats._can_launch(80, "fixe", 90, 1.4, 2), 5)     # floor(10 / 1,4) = 7 - 2
        self.assertEqual(stats._can_launch(95, "fixe", 90, 1.4, 0), 0)
        self.assertEqual(stats._can_launch(100, "auto", None, 1.4, 0), 0)

    def test_auto_equivalence(self):
        """En auto, pour un P entier, N >= 1 équivaut à P <= T (hors bornes 0 et 98)."""
        for c in (0.9, 1.4, 2.0, 3.3):
            for n_open in range(0, 12):
                raw = 100 - (n_open + 1) * c * stats.SAFETY
                if not 0 <= raw <= 98:
                    continue
                t = stats.auto_threshold(n_open, c)
                for p in range(0, 101):
                    self.assertEqual(stats._can_launch(p, "auto", None, c, n_open) >= 1, p <= t, (c, n_open, p))

    def test_fixed_can_be_zero_before_threshold(self):
        r = stats.consumption([acc(2, 86, NOW + DAY, True)], [], [], 4, NOW, None, {"mode": "fixe", "fixed": 90})
        l = r["launch"]
        self.assertEqual(l["can_launch"], 0)
        self.assertEqual(l["threshold"], 90)
        self.assertIn("au-delà du seuil de 90 % (fixé par toi)", l["text"])
        self.assertIn("4 enfants lancés devraient déjà amener le compte 2 vers 94 %", l["text"])

    def test_unknown_cost_uses_default(self):
        l = stats.consumption([acc(2, 50, NOW + DAY, True)], [], [], 2, NOW)["launch"]
        self.assertEqual(l["cost"], stats.TASK_COST_DEFAULT)
        self.assertTrue(l["cost_default"])
        self.assertEqual(l["suggested"], 91)   # 100 - 3 x 2 x 1,5
        self.assertIn("faute de mesure", l["text"])

    def test_zero_cost_keeps_default_for_launch(self):
        accounts = [acc(2, 0, NOW + 3 * DAY, True)]
        r = stats.consumption(accounts, [], [NOW - 3600 * i for i in range(1, 8)], 1, NOW, None, None)
        self.assertIsNone(r["cost"]["per_task"])   # 0 % mesuré : trop peu pour estimer (F10)
        self.assertEqual(r["cost"]["text"], "0 % mesuré pour 7 PR fusionnées : trop peu pour estimer ; coût par défaut : 2 % par tâche.")
        self.assertEqual(r["launch"]["cost"], stats.TASK_COST_DEFAULT)
        self.assertTrue(r["launch"]["cost_default"])
        self.assertEqual(r["accounts"][0]["tasks_limit"], 47)   # floor(94 / 2) : le coût par défaut sert

    def test_switch_to(self):
        accounts = [acc(2, 95, NOW + 2 * DAY, True, label="perso"), acc(1, 0, NOW + 6 * DAY, label="claire.martin"),
                    acc(3, 60, NOW + 5 * DAY, label="trois"), acc(4, 0, NOW + 5 * DAY, disabled=True),
                    acc(5, 0, NOW + 5 * DAY, status="relogin_required")]
        r = stats.consumption(accounts, [], [], 2, NOW)
        l = r["launch"]
        self.assertEqual(l["can_launch"], 0)
        self.assertEqual(l["switch_to"], 1)   # 3 aussi serait possible, mais 1 permet plus ; 4 et 5 ne sont jamais proposés
        self.assertIn("Le compte 1 (claire.martin), à 0 %, en permettrait encore", l["text"])
        self.assertIn("bascule dessus depuis l'accueil", l["text"])
        self.assertNotIn(") (", l["text"])

    def test_no_switch_to_when_active_can_launch(self):
        r = stats.consumption([acc(2, 10, NOW + DAY, True), acc(1, 0, NOW + DAY)], [], [], 0, NOW)
        self.assertGreaterEqual(r["launch"]["can_launch"], 1)
        self.assertIsNone(r["launch"]["switch_to"])

    def test_texts(self):
        l = stats.consumption([acc(2, 80, NOW + 5 * DAY, True, label="perso")], [], [NOW - 3600 * i for i in range(1, 51)],
                              2, NOW, None, None)["launch"]
        # 80 points pour 50 fusions : 1,6 par tâche
        self.assertTrue(l["text"].startswith("Tu peux lancer encore"), l["text"])
        self.assertIn("sur le compte 2 (perso) : seuil", l["text"])
        self.assertIn("(automatique, pour 2 enfants lancés), le compte est à 80 %.", l["text"])
        none = stats.consumption([], [], [], 0, NOW)["launch"]
        self.assertEqual(none["text"], "La limite de la semaine n'est pas mesurée : applique la règle des 80 %.")
        self.assertIsNone(none["pct"])
        self.assertIsNone(none["can_launch"])

    def test_suggested_in_fixed_mode(self):
        l = stats.consumption([acc(2, 10, NOW + DAY, True)], [], [], 2, NOW, None, {"mode": "fixe", "fixed": 70})["launch"]
        self.assertEqual((l["mode"], l["threshold"], l["fixed"]), ("fixe", 70, 70))
        self.assertEqual(l["suggested"], 91)

    def test_bad_setting_means_auto(self):
        for s in ({"mode": "fixe"}, {"mode": "fixe", "fixed": 49}, {"mode": "fixe", "fixed": "90"}, {"mode": "x"}, "n"):
            self.assertEqual(stats.consumption([], [], [], 0, NOW, None, s)["launch"]["mode"], "auto")


class TestRealScenario(unittest.TestCase):
    def test_numbers(self):
        r = real_case()
        c, l = r["cost"], r["launch"]
        self.assertEqual(c["basis"], "semaine")
        self.assertAlmostEqual(c["per_task"], 76 / 55.0, places=6)
        self.assertEqual(c["merged"], 55)
        self.assertEqual(l["threshold"], 91)
        self.assertEqual(l["can_launch"], 8)
        self.assertEqual(l["open"], 3)
        self.assertFalse(l["cost_default"])
        self.assertEqual(r["accounts"][0]["number"], 2)
        self.assertEqual(r["verdict"]["can_launch"], 8)
        self.assertIn(r["verdict"]["kind"], ("ok", "watch"))
        self.assertIn("1,4 % de la limite de la semaine : 76 % pour 55 PR fusionnées depuis", c["text"])

    def test_verdict_is_short_margin(self):
        """76 % en 45 h : 1,7 % par heure, le seuil de 91 % tombe avant le reset."""
        v = real_case()["verdict"]
        self.assertEqual((v["kind"], v["title"]), ("watch", "Marge courte"))
        self.assertTrue(v["text"].startswith("Tu peux encore lancer 8 enfants. Au rythme actuel (1,7 % par heure)"), v["text"])
        self.assertIn("Ensuite, le compte 1 (claire.martin), à 0 %, peut prendre le relais.", v["text"])

    def test_account_fields(self):
        a = real_case()["accounts"][0]
        self.assertAlmostEqual(a["elapsed"], 45.0 / 168)
        self.assertEqual(a["week_start"], a["reset"] - 7 * DAY)
        self.assertEqual(a["room_limit"], 15.0)
        self.assertEqual(a["room_full"], 24.0)
        self.assertEqual(a["tasks_limit"], 10)   # floor(15 / 1,38)
        self.assertTrue(a["usable"])


class TestCost(unittest.TestCase):
    def test_bootstrap_invalid_after_switch(self):
        r = real_case(switch=(2, NOW - DAY))
        self.assertIsNone(r["cost"]["per_task"])
        self.assertIn("pas encore assez de mesures depuis le changement de compte du", r["cost"]["note"])
        self.assertTrue(r["launch"]["cost_default"])

    def test_bootstrap_invalid_other_active_sample(self):
        reset2 = NOW + 5 * DAY + 3 * HOUR
        hist = [sample(NOW - 3 * HOUR, 1, 10, NOW + 6 * DAY, True)]
        r = real_case(history=hist)
        self.assertIsNone(r["cost"]["per_task"])
        self.assertIsNone(r["cost"]["basis"])

    def test_switch_to_other_account_is_fine(self):
        self.assertIsNotNone(real_case(switch=(1, NOW - DAY))["cost"]["per_task"])

    def test_fewer_than_five_merges(self):
        r = real_case(merged_ts=[NOW - HOUR] * 3)
        self.assertIsNone(r["cost"]["per_task"])
        self.assertIn("pas assez de fusions depuis le", r["cost"]["note"])
        self.assertIn("(n = 3)", r["cost"]["note"])

    def test_reset_pending(self):
        old = NOW - 3 * HOUR
        accounts = [acc(2, 97, old, True), acc(1, 5, NOW + DAY)]
        r = stats.consumption(accounts, [], [NOW - HOUR] * 9, 0, NOW)
        a = r["accounts"][0]
        self.assertTrue(a["reset_pending"])
        self.assertEqual(a["pct"], 0.0)
        self.assertGreater(a["reset"], NOW)
        self.assertEqual(a["reset"], old + 7 * DAY)
        self.assertEqual(r["cost"]["note"], "le compte vient d'être réinitialisé")
        self.assertEqual(r["launch"]["pct"], 0.0)

    def test_reset_pending_several_weeks(self):
        a = stats.consumption([acc(2, 50, NOW - 15 * DAY, True)], [], [], 0, NOW)["accounts"][0]
        self.assertTrue(a["reset_pending"])
        self.assertEqual(a["reset"], NOW - 15 * DAY + 21 * DAY)

    def test_history_ten_days(self):
        reset = NOW + 3 * DAY
        hist = [sample(NOW - 10 * DAY, 2, 0, reset - 10 * DAY + 3 * DAY - 7 * DAY * 0, True)]
        hist = [sample(NOW - 10 * DAY + 3600 * i, 2, i, reset, True) for i in range(0, 5)]
        r = stats.consumption([acc(2, 20, reset, True)], hist, [NOW - DAY * i / 10.0 for i in range(1, 30)], 0, NOW)
        self.assertEqual(r["cost"]["basis"], "historique")
        self.assertEqual(r["cost"]["since"], NOW - 7 * DAY)
        self.assertEqual(r["since_first"], hist[0]["t"])

    def test_history_with_reset_in_the_middle_and_two_accounts(self):
        r1, r2 = NOW - 2 * DAY, NOW + 5 * DAY       # le compte 2 s'est réinitialisé il y a deux jours
        hist = [sample(NOW - 3 * DAY, 2, 80, r1, True), sample(NOW - 2.5 * DAY, 2, 90, r1, True),
                sample(NOW - 1 * DAY, 2, 10, r2, True), sample(NOW - 1.5 * DAY, 1, 40, NOW + DAY, False),
                sample(NOW - 0.5 * DAY, 1, 50, NOW + DAY, False)]
        accounts = [acc(2, 30, r2, True), acc(1, 52, NOW + DAY)]
        r = stats.consumption(accounts, hist, [NOW - 3600 * i for i in range(1, 11)], 0, NOW)
        c = r["cost"]
        self.assertEqual(c["basis"], "historique")
        # compte 2 : 80 -> 90 (+10), puis nouvelle semaine 10 (reset différent : +10), puis 10 -> 30 (+20) = 40 ;
        # compte 1 : 40 -> 50 (+10) -> 52 (+2) = 12
        self.assertAlmostEqual(c["points"], 52.0)
        self.assertEqual(c["merged"], 10)
        self.assertAlmostEqual(c["per_task"], 5.2)

    def test_history_shorter_than_a_day_uses_week(self):
        hist = [sample(NOW - 3 * HOUR, 2, 70, NOW + 5 * DAY + 3 * HOUR, True)]
        self.assertEqual(real_case(history=hist)["cost"]["basis"], "semaine")


class TestRate(unittest.TestCase):
    def setUp(self):
        self.reset = NOW + 3 * DAY
        self.ws = self.reset - 7 * DAY

    def acct(self, hist, pct=50, now=NOW, reset=None):
        r = stats.consumption([acc(2, pct, reset or self.reset, True)], hist, [], 0, now)
        return r["accounts"][0]

    def test_recent_slope(self):
        a = self.acct([sample(NOW - 4 * HOUR, 2, 42, self.reset)], 50)
        self.assertAlmostEqual(a["rate_recent"], 2.0)
        self.assertAlmostEqual(a["recent_hours"], 4.0)
        self.assertEqual(a["basis"], "recent")
        self.assertEqual(a["rate"], a["rate_recent"])

    def test_less_than_two_hours(self):
        a = self.acct([sample(NOW - 1 * HOUR, 2, 49, self.reset)])
        self.assertIsNone(a["rate_recent"])
        self.assertEqual(a["basis"], "semaine")
        self.assertEqual(a["rate"], a["rate_week"])

    def test_other_week_ignored(self):
        a = self.acct([sample(NOW - 4 * HOUR, 2, 5, self.reset - 7 * DAY)])
        self.assertIsNone(a["rate_recent"])

    def test_reset_shifted_by_30s_is_same_week(self):
        a = self.acct([sample(NOW - 4 * HOUR, 2, 42, self.reset + 30)])
        self.assertAlmostEqual(a["rate_recent"], 2.0)

    def test_negative_slope_is_zero(self):
        a = self.acct([sample(NOW - 4 * HOUR, 2, 60, self.reset)], 50)
        self.assertEqual(a["rate_recent"], 0.0)
        self.assertIsNone(a["at_limit"])

    def test_week_started_three_hours_ago(self):
        reset = NOW + 7 * DAY - 3 * HOUR
        a = self.acct([sample(NOW - 600, 2, 5, reset)], 6, reset=reset)
        self.assertAlmostEqual(a["recent_hours"], 3.0)
        self.assertAlmostEqual(a["rate_recent"], 2.0)

    def test_rate_week_needs_an_hour(self):
        reset = NOW + 7 * DAY - 1800
        a = self.acct([], 3, reset=reset)
        self.assertIsNone(a["rate_week"])
        self.assertIsNone(a["rate"])
        self.assertIsNone(a["basis"])

    def test_only_active_has_rate(self):
        r = stats.consumption([acc(2, 50, self.reset, True), acc(1, 20, self.reset)], [], [], 0, NOW)
        other = [a for a in r["accounts"] if not a["active"]][0]
        self.assertIsNone(other["rate"])
        self.assertIsNone(other["projection"])
        self.assertIsNotNone(other["rate_week"])

    def test_at_limit_and_projection(self):
        a = self.acct([sample(NOW - 4 * HOUR, 2, 42, self.reset)], 50)     # 2 % par heure ; T = 100 - 1 x 2 x 1,5 = 97
        self.assertAlmostEqual(a["at_limit"], NOW + (97 - 50) / 2.0 * HOUR)
        self.assertAlmostEqual(a["at_full"], NOW + 25 * HOUR)
        self.assertTrue(a["at_limit"] < a["at_full"])
        self.assertFalse(a["lasts"])
        self.assertEqual(a["projection"][0], [NOW, 50.0])
        self.assertAlmostEqual(a["projection"][1][0], a["at_full"])
        self.assertAlmostEqual(a["projection"][1][1], 100.0)

    def test_lasts_until_reset(self):
        a = self.acct([sample(NOW - 4 * HOUR, 2, 49.5, self.reset)], 50)   # 0,125 % par heure
        self.assertIsNone(a["at_full"])
        self.assertTrue(a["lasts"])
        self.assertEqual(a["projection"][1][0], self.reset)

    def test_series(self):
        hist = [sample(NOW - 4 * HOUR, 2, 42, self.reset), sample(NOW - HOUR, 2, 48, self.reset),
                sample(NOW + HOUR, 2, 55, self.reset),                     # après maintenant : exclu
                sample(NOW - 2 * HOUR, 2, 5, self.reset - 7 * DAY)]         # autre semaine
        s = self.acct(hist, 50)["series"]
        self.assertEqual(s[0], [self.ws, 0.0, False])
        self.assertEqual([p[0] for p in s], sorted(p[0] for p in s))
        self.assertEqual([p[1] for p in s], [0.0, 42.0, 48.0, 50.0])
        self.assertEqual([p[2] for p in s], [False, True, True, False])
        self.assertEqual(len(set(p[0] for p in s)), len(s))

    def test_series_empty_without_reset(self):
        r = stats.consumption([acc(2, 50, None, True)], [], [], 0, NOW)
        self.assertEqual(r["accounts"][0]["series"], [])
        self.assertIsNone(r["accounts"][0]["week_start"])


class TestVerdict(unittest.TestCase):
    def test_switch_when_no_room(self):
        accounts = [acc(2, 91, NOW + 5 * DAY, True, label="perso"), acc(1, 0, NOW + 6 * DAY, label="claire.martin")]
        v = stats.consumption(accounts, [], [NOW - 3600 * i for i in range(1, 51)], 4, NOW)["verdict"]
        self.assertEqual((v["kind"], v["title"]), ("watch", "Change de compte"))
        self.assertEqual(v["switch_to"], 1)
        self.assertEqual(v["can_launch"], 0)
        self.assertIn("Le compte 2 (perso) a passé le seuil de", v["text"])
        self.assertIn("(automatique, pour 4 enfants lancés) : le coordinateur ne lance plus d'enfant.", v["text"])
        self.assertIn("Le compte 1 (claire.martin), à 0 %, en permettrait encore", v["text"])

    def test_wait_for_reset(self):
        accounts = [acc(2, 95, NOW + 2 * DAY, True), acc(1, 99, NOW + DAY, label="x")]
        v = stats.consumption(accounts, [], [], 1, NOW)["verdict"]
        self.assertEqual((v["kind"], v["title"]), ("bad", "Attends la réinitialisation"))
        self.assertTrue(v["text"].startswith("Tous les comptes ont passé le seuil."), v["text"])
        self.assertIn("Le premier à repartir : le compte 1 (x), demain vers", v["text"])
        self.assertIsNone(v["switch_to"])

    def test_wait_for_reset_utilisables(self):
        accounts = [acc(2, 95, NOW + 2 * DAY, True), acc(1, 0, NOW + DAY, disabled=True)]
        v = stats.consumption(accounts, [], [], 1, NOW)["verdict"]
        self.assertEqual(v["kind"], "bad")
        self.assertTrue(v["text"].startswith("Tous les comptes utilisables ont passé le seuil."), v["text"])

    def test_other_without_room_for_a_child_not_offered(self):
        accounts = [acc(2, 99, NOW + 2 * DAY, True), acc(1, 98, NOW + 4 * DAY)]
        v = stats.consumption(accounts, [], [], 0, NOW)["verdict"]
        self.assertEqual(v["kind"], "bad")
        self.assertIsNone(v["switch_to"])

    def test_unusable_never_offered(self):
        accounts = [acc(2, 95, NOW + 2 * DAY, True), acc(1, 0, NOW + DAY, disabled=True),
                    acc(3, 0, NOW + DAY, status="relogin_required")]
        r = stats.consumption(accounts, [], [], 0, NOW)
        self.assertIsNone(r["launch"]["switch_to"])
        self.assertIsNone(r["verdict"]["switch_to"])
        self.assertEqual([a["usable"] for a in r["accounts"]], [True, False, False])

    def test_short_margin(self):
        reset = NOW + 3 * DAY
        accounts = [acc(2, 50, reset, True, label="perso"), acc(1, 0, NOW + 5 * DAY, label="claire.martin")]
        hist = [sample(NOW - 4 * HOUR, 2, 42, reset)]
        v = stats.consumption(accounts, hist, [NOW - 3600 * i for i in range(1, 51)], 1, NOW)["verdict"]
        self.assertEqual((v["kind"], v["title"]), ("watch", "Marge courte"))
        self.assertIn("Au rythme actuel (2 % par heure), le compte 2 (perso) atteint le seuil de", v["text"])
        self.assertIn("avant sa réinitialisation (", v["text"])
        self.assertIn("Ensuite, le compte 1 (claire.martin), à 0 %, peut prendre le relais.", v["text"])
        self.assertIsNone(v["switch_to"])

    def test_ok_with_rate(self):
        reset = NOW + 3 * DAY
        v = stats.consumption([acc(2, 20, reset, True)], [sample(NOW - 4 * HOUR, 2, 19, reset)],
                              [NOW - 3600 * i for i in range(1, 51)], 0, NOW)["verdict"]
        self.assertEqual(v["kind"], "ok")
        self.assertIn("reste sous le seuil jusqu'à sa réinitialisation", v["text"])

    def test_no_active_account(self):
        v = stats.consumption([acc(1, 0, NOW + DAY, label="x"), acc(2, 5, NOW + DAY)], [], [], 0, NOW)["verdict"]
        self.assertEqual((v["kind"], v["title"]), ("none", "Compte actif inconnu"))
        self.assertIn("Le compte actif n'est pas reconnu.", v["text"])
        self.assertIsNone(v["can_launch"])

    def test_no_account(self):
        for accounts in ([], [acc(1, None, None, True)], None):
            r = stats.consumption(accounts, [], [], 0, NOW)
            self.assertEqual((r["verdict"]["kind"], r["verdict"]["title"]), ("none", "Pas de mesure"))
            self.assertIsNone(r["launch"]["can_launch"])

    def test_stale_flags(self):
        a = stats.consumption([acc(2, 50, NOW + DAY, True, stale=True, staleAge=7200)], [], [], 0, NOW)["accounts"][0]
        self.assertTrue(a["stale"])
        self.assertEqual(a["stale_age"], 7200.0)


class TestUsageFile(Base):
    def setUp(self):
        super().setUp()
        self.reset = NOW + 3 * DAY
        self.data = {"accounts": [acc(2, 40, self.reset, True), acc(1, 5, self.reset + DAY),
                                  acc(3, 9, self.reset, stale=True), acc(4, None, None), acc(5, 10, "n'importe quoi")]}

    def lines(self):
        try:
            with open(F.USAGE_HISTORY, encoding="utf-8") as f:
                return f.read().splitlines()
        except OSError:
            return []

    def record(self, data=None, t=None, now=None):
        with mock.patch.object(F, "accounts_at", return_value=(data or self.data, t or NOW)):
            return F.usage_record(now or NOW)

    def test_samples(self):
        s = F.usage_samples(self.data, NOW + 0.7)
        self.assertEqual([(x["n"], x["pct"], x["active"], x["t"]) for x in s], [(2, 40.0, True, int(NOW)), (1, 5.0, False, int(NOW))])
        self.assertEqual(s[0]["reset"], stats._epoch(iso(self.reset)))
        self.assertEqual(F.usage_samples({}, NOW), [])
        self.assertEqual(F.usage_samples(None, NOW), [])

    def test_due(self):
        s = sample(NOW, 2, 40, self.reset)
        self.assertTrue(F.usage_due(None, s))
        self.assertFalse(F.usage_due(dict(s, t=NOW - 600), s))
        self.assertTrue(F.usage_due(dict(s, t=NOW - 3600), s))
        self.assertTrue(F.usage_due(dict(s, pct=39.0), s))
        self.assertTrue(F.usage_due(dict(s, reset=s["reset"] + 1), s))
        self.assertTrue(F.usage_due(dict(s, active=False), s))

    def test_history_skips_unreadable(self):
        good = sample(NOW - 100, 2, 40, self.reset)
        with open(F.USAGE_HISTORY, "w", encoding="utf-8") as f:
            f.write("pas du json\n" + json.dumps(good) + "\n" + '{"t": 1}\n' + "\n" + "[1, 2]\n"
                    + json.dumps(sample(NOW - 36 * DAY, 2, 1, self.reset)) + "\n"
                    + json.dumps(sample(NOW - 200, 1, 3, self.reset, False)) + "\n")
        h = F.usage_history(NOW)
        self.assertEqual([x["n"] for x in h], [1, 2])
        self.assertEqual(F.usage_history(NOW)[0]["t"], NOW - 200)

    def test_history_missing_file(self):
        self.assertEqual(F.usage_history(NOW), [])

    def test_record_appends_without_duplicates(self):
        self.assertEqual(self.record(), 2)
        self.assertEqual(len(self.lines()), 2)
        self.assertEqual(self.record(t=NOW + 600, now=NOW + 600), 0)   # rien n'a changé
        self.assertEqual(len(self.lines()), 2)
        changed = {"accounts": [acc(2, 41, self.reset, True), self.data["accounts"][1]]}
        self.assertEqual(self.record(changed, NOW + 1200, NOW + 1200), 1)
        self.assertEqual(len(self.lines()), 3)

    def test_record_hourly_beat(self):
        self.record()
        self.assertEqual(self.record(t=NOW + 3600, now=NOW + 3600), 2)

    def test_record_time_never_after_now(self):
        self.record(t=NOW + 500, now=NOW)
        self.assertTrue(all(json.loads(ln)["t"] <= NOW for ln in self.lines()))

    def test_record_prunes_by_first_readable_line(self):
        old = sample(NOW - 36 * DAY, 2, 1, self.reset)
        with open(F.USAGE_HISTORY, "w", encoding="utf-8") as f:
            f.write(json.dumps(old) + "\n" + json.dumps(sample(NOW - 600, 2, 40, self.reset)) + "\n")
        self.assertEqual(self.record(), 1)    # le compte 1 seulement : le 2 est déjà relevé à l'identique
        ts = [json.loads(ln)["t"] for ln in self.lines()]
        self.assertEqual(len(ts), 2)
        self.assertTrue(all(t >= NOW - 35 * DAY for t in ts))

    def test_record_rewrites_when_unreadable_lines(self):
        with open(F.USAGE_HISTORY, "w", encoding="utf-8") as f:
            f.write("illisible\n" + json.dumps(sample(NOW - 600, 2, 40, self.reset)) + "\n" + "{\n")
        self.record()
        for ln in self.lines():
            json.loads(ln)
        self.assertEqual(len(self.lines()), 2)   # la ligne gardée + le compte 1 (le compte 2 n'a pas changé)
        self.assertFalse(os.path.exists(F.USAGE_HISTORY + ".tmp"))

    def test_no_record_during_recent_switch(self):
        with open(F.SWITCH_STATUS, "w", encoding="utf-8") as f:
            json.dump({"state": "running", "target": 1}, f)
        self.assertEqual(self.record(), 0)
        self.assertEqual(self.lines(), [])

    def test_record_after_old_running_switch(self):
        with open(F.SWITCH_STATUS, "w", encoding="utf-8") as f:
            json.dump({"state": "running", "target": 1}, f)
        old = time.time() - 400
        os.utime(F.SWITCH_STATUS, (old, old))
        self.assertEqual(self.record(), 2)

    def test_last_switch(self):
        self.assertIsNone(F.last_switch())
        with open(F.SWITCH_STATUS, "w", encoding="utf-8") as f:
            json.dump({"state": "done", "target": 2, "started": "2026-12-02T17:47:26"}, f)
        self.assertEqual(F.last_switch(), (2, T("2026-12-02T17:47:26")))
        with open(F.SWITCH_STATUS, "w", encoding="utf-8") as f:
            json.dump({"state": "failed", "target": 2, "started": "2026-12-02T17:47:26"}, f)
        self.assertIsNone(F.last_switch())


class TestSetting(Base):
    def test_default_is_auto(self):
        self.assertEqual(F.launch_setting(), {"mode": "auto"})

    def test_unreadable_is_auto(self):
        for text in ("pas du json", "[]", '{"mode": "bizarre"}', '{"mode": "fixe"}', '{"mode": "fixe", "fixed": 12}'):
            with open(F.MARGE, "w", encoding="utf-8") as f:
                f.write(text)
            self.assertEqual(F.launch_setting(), {"mode": "auto"}, text)

    def test_save_valid(self):
        ok, _why = F.save_launch_setting("fixe", "90")
        self.assertTrue(ok)
        s = F.launch_setting()
        self.assertEqual((s["mode"], s["fixed"]), ("fixe", 90))
        self.assertIn("updated", s)
        self.assertTrue(F.save_launch_setting("fixe", 100)[0])
        self.assertTrue(F.save_launch_setting("fixe", 50)[0])
        self.assertTrue(F.save_launch_setting("auto", "")[0])
        s = F.launch_setting()
        self.assertEqual((s["mode"], s["fixed"]), ("auto", 50))   # la valeur fixe est gardée
        self.assertFalse(os.path.exists(F.MARGE + ".tmp"))

    def test_save_refuses(self):
        for mode, value in (("bizarre", 90), ("fixe", 49), ("fixe", 101), ("fixe", "abc"), ("fixe", ""), ("fixe", "90.5"),
                            ("fixe", None), ("fixe", True)):
            ok, why = F.save_launch_setting(mode, value)
            self.assertFalse(ok, (mode, value))
            self.assertTrue(why)
        self.assertEqual(F.save_launch_setting("fixe", 101)[1], "Donne un seuil entier entre 50 et 100.")
        self.assertFalse(os.path.exists(F.MARGE))


class _Handler(F.Handler):
    """Un Handler sans socket : on lui donne le corps d'un formulaire et on lit ce qu'il répond."""

    def __init__(self, path, form):
        body = F.urllib.parse.urlencode(form).encode("utf-8")
        self.path = path
        self.headers = {"Content-Length": str(len(body)), "Content-Type": "application/x-www-form-urlencoded"}
        self.rfile = io.BytesIO(body)
        self.sent = None

    def may_act(self):
        return True

    def host_ok(self):
        return True

    def redirect(self, where, extra=None):
        self.sent = ("redirect", where)

    def reply(self, code, body, ctype=None, *a, **k):
        self.sent = ("reply", code)


class TestRoute(Base):
    def setUp(self):
        super().setUp()
        self._acc = mock.patch.object(F, "accounts", return_value={"accounts": [acc(2, 50, NOW + 3 * DAY, True)]})
        self._acc.start()

    def tearDown(self):
        self._acc.stop()
        super().tearDown()

    def post(self, form):
        h = _Handler("/marge/seuil", form)
        h.do_POST()
        return h.sent

    def test_refused_without_token(self):
        self.assertEqual(self.post({"mode": "fixe", "valeur": "90"}), ("reply", 403))
        self.assertEqual(self.post({"mode": "fixe", "valeur": "90", "token": "faux"}), ("reply", 403))
        self.assertFalse(os.path.exists(F.MARGE))

    def test_redirect_with_token_and_file_written(self):
        self.assertEqual(self.post({"mode": "fixe", "valeur": "90", "token": F.TOKEN}), ("redirect", "/statistiques?seuil=fixe#marge"))
        self.assertEqual(F.launch_setting()["fixed"], 90)
        launch = json.load(open(F.LAUNCH, encoding="utf-8"))   # launch_record() tout de suite
        self.assertEqual((launch["mode"], launch["threshold"]), ("fixe", 90))
        self.assertEqual(self.post({"mode": "auto", "token": F.TOKEN}), ("redirect", "/statistiques?seuil=auto#marge"))

    def test_bad_value_refused(self):
        self.assertEqual(self.post({"mode": "fixe", "valeur": "49", "token": F.TOKEN}), ("reply", 403))
        self.assertEqual(self.post({"mode": "fixe", "valeur": "abc", "token": F.TOKEN}), ("reply", 403))
        self.assertFalse(os.path.exists(F.MARGE))


class _JsonHandler(_Handler):
    """La page qui envoie par elle-même : elle demande du JSON, et on garde le corps et le type de la réponse."""

    def __init__(self, path, form, accept="application/json"):
        super().__init__(path, form)
        if accept:
            self.headers["Accept"] = accept

    def reply(self, code, body, ctype="text/html; charset=utf-8", *a, **k):
        self.sent, self.body, self.ctype = ("reply", code), body, ctype


class TestRefusals(Base):
    """Un refus lu par la page (message, dictée, geste) arrive en JSON avec sa raison, pas en page HTML."""

    def test_expired_page_says_so_in_json(self):
        h = _JsonHandler("/marge/seuil", {"mode": "fixe", "valeur": "90", "token": "ancien"})
        h.do_POST()
        self.assertEqual(h.sent, ("reply", 403))
        self.assertTrue(h.ctype.startswith("application/json"))
        d = json.loads(h.body)
        self.assertFalse(d["ok"])
        self.assertIn("recharge-la", d["message"])
        self.assertFalse(os.path.exists(F.MARGE))

    def test_form_post_still_gets_a_page(self):
        h = _JsonHandler("/marge/seuil", {"mode": "fixe", "valeur": "90", "token": "ancien"}, accept="text/html")
        h.do_POST()
        self.assertEqual(h.sent, ("reply", 403))
        self.assertTrue(h.ctype.startswith("text/html"))
        self.assertIn("reviens à l&#x27;accueil", h.body)   # la page HTML échappe l'apostrophe


class TestFormToken(unittest.TestCase):
    """Le jeton des formulaires survit à une relance du front : une page déjà ouverte peut encore envoyer."""

    def test_kept_between_starts_and_private(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "form-token.txt")
            first = F.form_token(path)
            self.assertEqual(F.form_token(path), first)
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
            self.assertGreaterEqual(len(first), 32)

    def test_renewed_when_unreadable(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "form-token.txt")
            with open(path, "w") as f:
                f.write("pas un jeton\n")
            fresh = F.form_token(path)
            self.assertNotEqual(fresh, "pas un jeton")
            self.assertEqual(F.form_token(path), fresh)


class TestLaunchRecord(Base):
    def setUp(self):
        super().setUp()
        self._acc = mock.patch.object(F, "accounts", return_value={"accounts": [acc(2, 50, time.time() + 3 * DAY, True)]})
        self._acc.start()

    def tearDown(self):
        self._acc.stop()
        super().tearDown()

    def test_writes_then_waits(self):
        self.assertTrue(F.launch_record())
        first = json.load(open(F.LAUNCH, encoding="utf-8"))
        self.assertEqual(set(first), {"mode", "threshold", "suggested", "fixed", "open", "cost", "cost_default", "safety",
                                      "pct", "account", "can_launch", "switch_to", "switch_label", "text", "at"})
        self.assertEqual(first["pct"], 50.0)
        before = os.stat(F.LAUNCH).st_mtime_ns
        self.assertFalse(F.launch_record())      # rien n'a changé : pas de réécriture
        self.assertEqual(os.stat(F.LAUNCH).st_mtime_ns, before)

    def test_rewrites_on_change(self):
        F.launch_record()
        F.save_launch_setting("fixe", 70)
        self.assertTrue(F.launch_record())
        self.assertEqual(json.load(open(F.LAUNCH, encoding="utf-8"))["threshold"], 70)

    def test_rewrites_after_ten_minutes(self):
        F.launch_record()
        d = json.load(open(F.LAUNCH, encoding="utf-8"))
        d["at"] -= 700
        json.dump(d, open(F.LAUNCH, "w", encoding="utf-8"))
        self.assertTrue(F.launch_record())
        self.assertGreater(json.load(open(F.LAUNCH, encoding="utf-8"))["at"], d["at"] + 600)

    def test_no_write_during_switch(self):
        with open(F.SWITCH_STATUS, "w", encoding="utf-8") as f:
            json.dump({"state": "running"}, f)
        self.assertFalse(F.launch_record())
        self.assertFalse(os.path.exists(F.LAUNCH))

    def test_consumption_of_never_raises(self):
        self.assertIsNone(F.consumption_of({"accounts": []}, [{"nothing": 1}]))
        self.assertIsNone(F.consumption_of(None, None))

    def two_accounts(self):
        return {"accounts": [acc(2, 50, time.time() + 3 * DAY, True), acc(1, 10, time.time() + 5 * DAY)]}

    def test_auto_switch_flag(self):
        with mock.patch.object(F, "accounts", return_value=self.two_accounts()), \
                mock.patch.object(F.auto, "enabled", return_value=True):
            self.assertTrue(F.launch_record())
        d = json.load(open(F.LAUNCH, encoding="utf-8"))
        self.assertIs(d["auto_switch"], True)
        self.assertEqual(d["text"], "La bascule automatique de compte est active : lance autant d'enfants que le permet "
                                    "le nombre d'enfants en parallèle réglé pour le projet, sans regarder l'usage.")

    def test_auto_switch_needs_two_usable_accounts(self):
        with mock.patch.object(F.auto, "enabled", return_value=True):
            self.assertTrue(F.launch_record())                      # un seul compte (setUp) : le seuil reste
        self.assertNotIn("auto_switch", json.load(open(F.LAUNCH, encoding="utf-8")))
        os.remove(F.LAUNCH)
        rows = self.two_accounts()
        rows["accounts"][1]["status"] = "relogin_required"           # le second compte ne peut pas prendre le relais
        with mock.patch.object(F, "accounts", return_value=rows), mock.patch.object(F.auto, "enabled", return_value=True):
            self.assertTrue(F.launch_record())
        self.assertNotIn("auto_switch", json.load(open(F.LAUNCH, encoding="utf-8")))

    def test_auto_switch_off_keeps_threshold(self):
        with mock.patch.object(F, "accounts", return_value=self.two_accounts()), \
                mock.patch.object(F.auto, "enabled", return_value=False):
            self.assertTrue(F.launch_record())
        self.assertNotIn("auto_switch", json.load(open(F.LAUNCH, encoding="utf-8")))

    def test_auto_switch_without_margin(self):
        # Pas de calcul de marge : launch.json dit quand même la bascule, sinon les coordinateurs appliqueraient les 80 %.
        with mock.patch.object(F, "consumption_now", return_value=None), \
                mock.patch.object(F, "accounts", return_value=self.two_accounts()), \
                mock.patch.object(F.auto, "enabled", return_value=True):
            self.assertTrue(F.launch_record())
        d = json.load(open(F.LAUNCH, encoding="utf-8"))
        self.assertEqual(set(d), {"auto_switch", "can_launch", "text", "at"})
        self.assertIsNone(d["can_launch"])
        os.remove(F.LAUNCH)
        with mock.patch.object(F, "consumption_now", return_value=None), mock.patch.object(F.auto, "enabled", return_value=False):
            self.assertFalse(F.launch_record())
        self.assertFalse(os.path.exists(F.LAUNCH))

    def test_auto_switch_verdict(self):
        c = {"launch": {"can_launch": 0, "switch_to": None}, "verdict": {"kind": "bad", "title": "x", "text": "y"}}
        F.with_auto_switch(c)
        self.assertEqual((c["verdict"]["kind"], c["verdict"]["title"]), ("watch", "Comptes presque épuisés"))
        self.assertIn("reprendront leur tâche à la réinitialisation", c["verdict"]["text"])
        c = {"launch": {"can_launch": 0, "switch_to": 1}, "verdict": {"kind": "watch", "title": "x", "text": "y"}}
        F.with_auto_switch(c)
        self.assertEqual((c["verdict"]["kind"], c["verdict"]["title"]), ("ok", "Lancements sans limite d'usage"))
        self.assertIsNone(F.with_auto_switch(None))


class TestEventMessage(Base):
    def put(self, **kw):
        launch = {"mode": "auto", "threshold": 93, "can_launch": 3, "pct": 80.0, "text": "Ne lance plus d'enfant sur le compte 2.",
                  "at": time.time() - 60}
        launch.update(kw)
        with open(F.LAUNCH, "w", encoding="utf-8") as f:
            json.dump(launch, f)

    def msg(self):
        return F.event_message(self._tmp.name, ['{"event": "merged"}'])

    def test_absent(self):
        self.assertNotIn("Lancements", self.msg())

    def test_recent_with_room(self):
        self.put()
        self.assertIn("Lancements : tu peux lancer au plus 3 nouveaux enfants (seuil 93 %, automatique, compte à 80 %). "
                      "Ce nombre compte les enfants lancés jusqu'à ", self.msg())
        self.assertIn("retire ceux que tu as lancés depuis. Cette règle remplace celle des 80 % de ta consigne.", self.msg())

    def test_recent_fixed(self):
        self.put(mode="fixe", threshold=90)
        self.assertIn("(seuil 90 %, fixé par moi, compte à 80 %)", self.msg())

    def test_recent_without_room(self):
        self.put(can_launch=0, text="Ne lance plus d'enfant sur le compte 2 : il est à 91 %, au-delà du seuil de 90 % (fixé par toi).")
        self.assertIn("Lancements : n'en lance plus aucun pour l'instant et dis-le moi : il est à 91 %, au-delà du seuil de 90 % "
                      "(fixé par moi). Cette règle remplace celle des 80 % de ta consigne.", self.msg())

    def test_auto_switch(self):
        self.put(auto_switch=True, can_launch=0)
        m = self.msg()
        self.assertIn("Lancements : la bascule automatique de compte est active : lance autant d'enfants que le permet le "
                      "nombre d'enfants en parallèle réglé pour le projet, sans regarder l'usage. Cette règle remplace le "
                      "seuil et celle des 80 % de ta consigne.", m)
        self.assertNotIn("n'en lance plus", m)
        self.assertNotIn("au plus", m)

    def test_old_or_unreadable_or_unmeasured(self):
        self.put(at=time.time() - 1000)
        self.assertNotIn("Lancements", self.msg())
        with open(F.LAUNCH, "w", encoding="utf-8") as f:
            f.write("{pas du json")
        self.assertNotIn("Lancements", self.msg())
        self.put(can_launch=None)
        self.assertNotIn("Lancements", self.msg())


def _template(rel):
    """Un fichier que l'installeur écrit dans chaque projet (templates/coord/…, templates/agents/…)."""
    with open(os.path.join(ROOT, "templates", rel), encoding="utf-8") as f:
        return f.read()


def _plain(h):
    """Le texte d'une page : balises ôtées, entités et espaces insécables ramenés à des espaces simples."""
    import html
    import re
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h)))


class TestRender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import ui
        cls.ui = ui
        cls._coord = tempfile.mkdtemp(prefix="helie-marge-coord-")
        cls.addClassCleanup(shutil.rmtree, cls._coord, True)
        cls.st = stats.project_stats(cls._coord, {"children": []}, NOW, "7")
        cls.g = stats.global_stats([("p", cls.st)], NOW, "7")
        reset = NOW + 5 * DAY + 3 * HOUR
        hist = [sample(NOW - h * HOUR - 60, 2, 76 - 1.7 * h, reset) for h in (5, 4, 3, 2, 1)]
        cls.c = real_case(history=hist)

    def glob(self, c, can_act=True, token="tok"):
        return self.ui.stats_global(self.g, {}, can_act, None, "7", now=NOW, details={"p": self.st}, consumption=c, token=token)

    def test_section_with_form(self):
        h = self.glob(self.c)
        self.assertIn('id="marge"', h)
        self.assertIn("Marge de la semaine", h)
        self.assertIn(self.c["verdict"]["title"], h)
        self.assertIn('action="/marge/seuil"', h)
        self.assertIn('name="token" value="tok"', h)
        self.assertIn('name="valeur" step="1"', h)         # automatique : pas de bornes sur le champ (R2)
        self.assertIn("Automatique — suggéré maintenant : 91 % pour 3 enfants lancés", _plain(h))
        self.assertIn("seuil = 100 − (enfants lancés + 1) × 1,4 % × 1,5", _plain(h))
        self.assertLess(h.index('id="marge"'), h.index("<h2 class=\"groupe-titre\">Maintenant"))

    def test_global_page_sections_match_the_project_page(self):
        h = self.glob(self.c)
        self.assertIn('<section class="groupe"><h2 class="groupe-titre">Délais</h2>', h)     # le graphique a sa section
        now = h.split('<h2 class="groupe-titre">Maintenant</h2>')[1].split("</section>")[0]
        self.assertTrue('<ul class="panneau serre"><li class="ligne">' in now or "Rien d'ouvert." in now)
        self.assertNotIn('class="stat-liste"', now)                                          # même rendu que la page d'un projet

    def test_section_without_form_when_cannot_act(self):
        h = self.glob(self.c, can_act=False, token="")
        self.assertIn('id="marge"', h)
        self.assertNotIn("/marge/seuil", h)
        self.assertIn("Seuil d'arrêt des lancements : 91 % (automatique, pour 3 enfants lancés)", _plain(h))

    def test_fixed_setting_prefills(self):
        c = real_case(setting={"mode": "fixe", "fixed": 88})
        h = self.glob(c)
        self.assertIn('value="88"', h)
        self.assertRegex(h, r'value="fixe" checked')

    def test_chart(self):
        h = self.glob(self.c)
        self.assertIn("au rythme actuel", h)
        self.assertIn("seuil 91 %", h)
        self.assertIn("pas mesuré", h)               # un jour sans relevé
        self.assertIn("à venir", h)
        self.assertIn('class="g-estime"', h)           # du départ au premier relevé
        self.assertIn('class="g-ligne"', h)
        self.assertIn("sous le seuil", h)
        self.assertEqual(h[h.index('id="marge"'):].count('class="g-col"'), 8)             # un survol par jour, de samedi à samedi
        self.assertIn("Voir les chiffres", h)
        self.assertIn("lun. 7 déc. 11:29", h)

    def test_chart_over_threshold(self):
        c = real_case(accounts=[acc(2, 95, NOW + 5 * DAY + 3 * HOUR, True, label="perso")])
        h = self.glob(c)
        self.assertIn("seuil dépassé", h)
        self.assertNotIn("sous le seuil", h)

    def test_chart_one_row_per_label(self):
        reset = NOW + 5 * DAY
        hist = [sample(NOW - 600 * i, 2, 70 + i * 0.01, reset) for i in range(3)]
        c = stats.consumption([acc(2, 70, reset, True)], hist, [], 0, NOW, None, None)
        h = self.glob(c)
        labels = [x for x in __import__("re").findall(r"<th scope=\"row\">([^<]+)</th>", h) if "déc." in x]
        self.assertEqual(len(labels), len(set(labels)))

    def test_account_lines(self):
        t = _plain(self.glob(self.c))
        self.assertIn("Compte 2 · perso", t)
        self.assertIn("76 % utilisés pour 27 % de la semaine écoulés", t)
        self.assertIn("Réinitialisation samedi 12 décembre vers 15:30, dans 5 j 3 h.", t)
        self.assertIn("Rythme : 1,7 % par heure sur les 5 dernières heures (moyenne de la semaine : 1,7 %).", t)
        self.assertIn("Marge : 15 % avant le seuil de 91 %, 24 % avant la limite ; de quoi lancer encore 8 enfants (3 déjà lancés).", t)
        self.assertIn("Marge : 91 % avant le seuil de 91 %, 100 % avant la limite ; de quoi lancer 45 enfants si tu bascules dessus.", t)
        self.assertIn("Une tâche fusionnée coûte en moyenne 1,4 % de la limite de la semaine", t)
        self.assertIn("Cette section ne dépend pas de la période choisie.", t)

    def test_unusable_and_pending_lines(self):
        reset = NOW + 3 * DAY
        c = stats.consumption([acc(1, 10, reset, True, label="a"), acc(2, 5, reset, disabled=True),
                               acc(3, 5, reset, status="relogin_required"), acc(4, 50, NOW - 100)], [], [], 0, NOW)
        t = _plain(self.glob(c))
        self.assertIn("Désactivé dans claude-swap", t)
        self.assertIn("À reconnecter", t)
        self.assertIn("Réinitialisé, nouvelle mesure attendue.", t)

    def test_without_consumption(self):
        for c in (None, {}, stats.consumption([], [], [], 0, NOW)):
            h = self.glob(c)
            self.assertIn('id="marge"', h)
            self.assertIn("La limite de la semaine n'est pas mesurée", _plain(h))

    def test_escaped(self):
        c = real_case(accounts=[acc(2, 40, NOW + 3 * DAY, True, label="<b>x</b>")])
        h = self.glob(c)
        self.assertNotIn("<b>x", h)

    def test_project_block(self):
        h = self.ui.stats_project("p", self.st, True, None, "7", now=NOW, consumption=self.c)
        self.assertIn(self.c["verdict"]["title"], h)
        self.assertIn('href="/statistiques#marge"', h)
        self.assertIn("Voir la marge de la semaine et régler le seuil", h)
        self.assertLess(h.index("Voir la marge"), h.index("Tokens produits en tout"))
        self.assertNotIn("<svg viewBox=\"0 0 320 160\" role=\"img\" aria-label=\"Limite de la semaine", h)
        self.assertNotIn("Voir la marge", self.ui.stats_project("p", self.st, True, None, "7", now=NOW, consumption=None))
        self.ui.stats_project("p", self.st, False, None, "7", now=NOW)

    def test_index_line(self):
        a = {"accounts": [acc(2, 80, NOW + 3 * DAY, True, label="perso"), acc(1, 0, NOW + 4 * DAY, label="b")], "tool": True}
        launch = {"mode": "auto", "threshold": 93, "can_launch": 3, "switch_to": None}
        t = _plain(self.ui.index(a, [], True, [], None, now=NOW, launch=launch))
        self.assertIn("Lancements encore 3 enfants seuil 93 %, automatique Régler le seuil", t)
        h = self.ui.index(a, [], True, [], None, now=NOW, launch=launch)
        self.assertEqual(h.count("Lancements"), 1)               # seulement sous le compte actif
        self.assertIn('<a class="lien-discret" href="/statistiques#marge">Régler le seuil</a>', h)
        one = self.ui.index(a, [], True, [], None, now=NOW, launch=dict(launch, can_launch=1))
        self.assertIn("encore 1 enfant seuil", _plain(one))
        none = _plain(self.ui.index(a, [], True, [], None, now=NOW, launch=dict(launch, can_launch=0, switch_to=1, switch_label="b",
                                                                                 mode="fixe", threshold=90)))
        self.assertIn("Lancements plus aucun — bascule sur b seuil 90 %, fixé par toi", none)   # le libellé, pas le numéro

    def test_index_without_launch(self):
        a = {"accounts": [acc(2, 80, NOW + 3 * DAY, True)], "tool": True}
        for launch in (None, {}, {"can_launch": None, "threshold": 90}, "x"):
            self.assertNotIn("Lancements", self.ui.index(a, [], True, [], None, now=NOW, launch=launch))

    def test_glue(self):
        self.assertEqual(self.ui.glue("80 % de la limite"), "80&nbsp;% de la limite")
        self.assertEqual(self.ui.glue("dans 5 j 3 h."), "dans 5&nbsp;j 3&nbsp;h.")
        self.assertEqual(self.ui.glue("5 jours, 3 heures"), "5 jours, 3 heures")
        self.assertEqual(self.ui.glue("12 min."), "12&nbsp;min.")


class TestOverviewAndRule(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = _template("coord/overview.py")

    def load(self):
        ns = {"__name__": "overview_test"}
        exec(compile(self.src, "overview.py", "exec"), ns)
        return ns

    def test_compiles(self):
        compile(self.src, "overview.py", "exec")
        self.assertIn('"launch": launch_info(cfg, now)', self.src)

    def test_launch_info(self):
        with tempfile.TemporaryDirectory() as d:
            info = self.load()["launch_info"]
            cfg = {"FRONT_DIR": d}
            now = time.time()
            self.assertIsNone(info(cfg, now))                       # pas de fichier
            path = os.path.join(d, "launch.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"can_launch": 3, "at": now - 60}, f)
            self.assertEqual(info(cfg, now)["can_launch"], 3)
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"can_launch": 3, "at": now - 901}, f)
            self.assertIsNone(info(cfg, now))                       # trop vieux
            with open(path, "w", encoding="utf-8") as f:
                f.write("{pas du json")
            self.assertIsNone(info(cfg, now))
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"can_launch": 3}, f)
            self.assertIsNone(info(cfg, now))                       # sans « at »
            self.assertIsNone(info({}, now))

    def test_launch_info_front_from_front_sh(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "bin"))
            os.makedirs(os.path.join(d, "_front"))
            with open(os.path.join(d, "_front", "launch.json"), "w", encoding="utf-8") as f:
                json.dump({"can_launch": 1, "at": time.time()}, f)
            got = self.load()["launch_info"]({"FRONT_SH": os.path.join(d, "bin", "front.sh")}, time.time())
            self.assertEqual(got["can_launch"], 1)

    def test_coordinator_rule(self):
        text = _template("agents/coordinator.md")
        self.assertIn("read `launch` in `<COORD_DIR>/overview.brief.json`", text)
        self.assertIn("`can_launch`", text)
        self.assertIn("Never launch more than `can_launch`", text)
        self.assertIn("apply the old rule: above 80% of the weekly limit, do not launch a new child", text)
        for line in text.split("\n"):
            self.assertFalse(line.startswith("- Above 80% of the weekly limit, do not launch"), line)
        self.assertNotIn("@@", text)


class Cases(unittest.TestCase):
    """Fabrique de cas pour les corrections de la liste fix-marge (F1 à F15, R1 à R5)."""

    def case(self, pct, open_children=4, cost=1.4, setting=None, others=(), reset=None, now=NOW, history=(), **kw):
        """Compte 2 (perso) actif à pct ; le coût voulu vient de pct / cost fusions, tout depuis le début de sa semaine."""
        reset = reset or now + 5 * DAY + 3 * HOUR
        ws = reset - 7 * DAY
        merged = [ws + 60 + i for i in range(int(round(pct / cost)) if pct else 0)] if cost else []
        accounts = [acc(2, pct, reset, True, "perso", **kw)] + list(others)
        return stats.consumption(accounts, list(history), merged, open_children, now, None, setting)

    @staticmethod
    def active(c):
        return next(a for a in c["accounts"] if a["active"])


class TestAtThreshold(Cases):
    """F1, F2, F4 : sous, au seuil, au-dessus ; un seul récit dans tous les textes."""

    def test_f1_exactly_at_threshold(self):
        c = self.case(89, 4, 1.4)
        l, v = c["launch"], c["verdict"]
        self.assertEqual((l["threshold"], l["pct"]), (89, 89.0))
        self.assertGreaterEqual(l["can_launch"], 1)                       # le lancement reste permis
        self.assertEqual((v["kind"], v["title"]), ("watch", "Marge courte"))
        self.assertIn("Le compte 2 (perso) est au seuil de 89 % : tu peux encore lancer 1 enfant, puis plus aucun.", v["text"])
        self.assertNotIn("reste sous le seuil", v["text"])
        self.assertIn("100 %", v["text"])                                  # « 100 % <quand> » au rythme actuel
        self.assertIn("au seuil de 89 %", l["text"])
        self.assertNotIn("au-delà", l["text"])

    def test_f1_ui_three_states(self):
        import ui
        for pct, word, aria, absent in ((89, "Seuil atteint.", "au seuil", "Seuil dépassé"), (90, "Seuil dépassé.", "seuil dépassé", "Seuil atteint"),
                                        (80, "", "sous le seuil", "Seuil atteint")):
            c = self.case(pct, 4, 1.4)
            a, launch = self.active(c), c["launch"]
            lines = _plain(" ".join(ui.marge_lines(a, launch, NOW)))
            if word:
                self.assertIn(word, lines, pct)
            self.assertNotIn(absent, lines, pct)
            self.assertNotIn("Seuil dépassé", _plain(" ".join(ui.marge_lines(a, launch, NOW))) if pct < 90 else "", pct)
            self.assertIn("(%s)" % aria, __import__("html").unescape(ui.chart_marge(a, launch, NOW)), pct)

    def test_f2_over_threshold_means_zero(self):
        c = self.case(99, 0, 0.5)                          # la borne 98 laisserait de la place : non
        self.assertEqual((c["launch"]["threshold"], c["launch"]["can_launch"]), (98, 0))
        self.assertNotEqual(c["verdict"]["kind"], "ok")
        self.assertIn("au-delà du seuil de 98 %", c["launch"]["text"])

    def test_f2_auto_n_matches_threshold_for_integers(self):
        for cost in (0.4, 0.9, 1.4, 2.0, 3.3):
            for n_open in (0, 1, 3, 8):
                for pct in range(0, 101):
                    n = stats._can_launch(float(pct), "auto", None, cost, n_open)
                    top = stats.auto_threshold(n_open, cost)
                    if top > 0:                                 # à la borne 0, le seuil ne dit rien
                        self.assertEqual(n >= 1, pct <= top, (cost, n_open, pct))

    def test_f4_full_limit(self):
        c = self.case(100, 4, 1.4, others=[acc(1, 0, NOW + 6 * DAY, label="b")])
        self.assertIn("a atteint sa limite de la semaine", c["verdict"]["text"])
        self.assertIn("atteint sa limite de la semaine", c["launch"]["text"])
        c = self.case(100, 4, 1.4)
        self.assertIn("a atteint sa limite de la semaine", c["verdict"]["text"])


class TestFixedMode(Cases):
    """F3 : mode fixe, N = 0 avant d'atteindre le seuil."""
    FIXED = {"mode": "fixe", "fixed": 90}

    def test_projection_plural_and_singular(self):
        c = self.case(85, 4, 1.4, self.FIXED)
        self.assertEqual(c["launch"]["can_launch"], 0)
        self.assertIn("les 4 enfants lancés devraient déjà amener le compte 2 (perso) vers 90,6 %, au-delà du seuil de 90 % (fixé par toi)",
                      c["launch"]["text"])
        v = c["verdict"]
        self.assertEqual(v["kind"], "bad")
        self.assertIn("Aucun compte utilisable n'a la place d'un enfant de plus avant son seuil.", v["text"])
        self.assertIn("devraient déjà amener", v["text"])
        self.assertNotIn("Tous les comptes ont passé", v["text"])           # faux : P < F
        c = self.case(89, 1, 1.4, self.FIXED)
        self.assertIn("l'enfant lancé devrait déjà amener", c["launch"]["text"])

    def test_no_projection_without_open_children(self):
        c = self.case(89.5, 0, 1.4, self.FIXED)
        self.assertEqual(c["launch"]["can_launch"], 0)
        self.assertIn("n'a plus la place d'un enfant de plus avant le seuil de 90 %", c["launch"]["text"])
        self.assertNotIn("0 enfant", c["launch"]["text"])
        self.assertNotIn("devrait", c["launch"]["text"])

    def test_at_fixed_value_and_above(self):
        c = self.case(90, 0, 1.4, self.FIXED)
        self.assertIn("est au seuil de 90 %", c["launch"]["text"])
        self.assertNotIn("0 enfant", c["launch"]["text"])
        c = self.case(93, 2, 1.4, self.FIXED)
        self.assertIn("Tous les comptes ont passé le seuil.", c["verdict"]["text"])     # vrai ici
        self.assertIn("au-delà du seuil de 90 %", c["launch"]["text"])

    def test_relay_and_reason_in_verdict(self):
        c = self.case(85, 4, 1.4, self.FIXED, others=[acc(1, 0, NOW + 6 * DAY, label="b")])
        v = c["verdict"]
        self.assertEqual((v["kind"], v["switch_to"]), ("watch", 1))
        self.assertIn("devraient déjà amener le compte 2 (perso) vers 90,6 %", v["text"])
        self.assertIn("Le compte 1 (b), à 0 %%, en permettrait encore %d" % c["accounts"][1]["can_launch"], v["text"])


class TestOneNumber(Cases):
    """F13 : le nombre d'enfants vient de la même fonction partout (can_launch)."""

    def test_lines_use_can_launch(self):
        import ui
        c = self.case(82, 1, 1.4, others=[acc(1, 0, NOW + 6 * DAY, label="b")])
        mine, other = c["accounts"]
        l1 = _plain(" ".join(ui.marge_lines(mine, c["launch"], NOW)))
        l2 = _plain(" ".join(ui.marge_lines(other, c["launch"], NOW)))
        self.assertIn("Marge : 13 %% avant le seuil de 95 %%, 18 %% avant la limite ; de quoi lancer encore %d enfants (1 déjà lancé)." % mine["can_launch"], l1)
        self.assertIn("avant la limite ; de quoi lancer %d enfants si tu bascules dessus." % other["can_launch"], l2)
        for t in (l1, l2):
            self.assertNotIn("environ", t)
            self.assertNotIn("tâche", t)
        self.assertEqual(mine["can_launch"], c["launch"]["can_launch"])

    def test_relay_number_equals_its_line(self):
        import ui
        c = self.case(96, 3, 1.4, others=[acc(1, 20, NOW + 6 * DAY, label="b")])
        relay = c["accounts"][1]
        self.assertIn("en permettrait encore %d :" % relay["can_launch"], c["verdict"]["text"])
        self.assertIn("de quoi lancer %d enfants si tu bascules" % relay["can_launch"], _plain(" ".join(ui.marge_lines(relay, c["launch"], NOW))))

    def test_singular_zero_and_open_count(self):
        import ui
        c = self.case(88, 4, 1.4)
        self.assertEqual(c["launch"]["can_launch"], 1)
        t = _plain(" ".join(ui.marge_lines(self.active(c), c["launch"], NOW)))
        self.assertIn("de quoi lancer encore 1 enfant (4 déjà lancés).", t)
        c = self.case(92, 4, 1.4)
        t = _plain(" ".join(ui.marge_lines(self.active(c), c["launch"], NOW)))
        self.assertIn("pas de quoi lancer un enfant de plus (4 déjà lancés).", t)

    def test_docstring_keeps_tasks_but_does_not_show_them(self):
        self.assertIn("NON affichées", stats.__doc__)
        c = self.case(80, 1)
        self.assertIn("tasks_limit", self.active(c))


class TestTexts(Cases):
    """F5 à F7, F10, F12, F14, F15."""

    def test_f6_unknown_active_text(self):
        c = stats.consumption([acc(1, 10, NOW + 3 * DAY)], [], [], 0, NOW)
        self.assertEqual(c["launch"]["text"], "Le compte actif n'est pas reconnu : applique la règle des 80 %.")
        self.assertIsNone(c["launch"]["can_launch"])
        self.assertIn("règle des 80 %", c["verdict"]["text"])
        c = stats.consumption([], [], [], 0, NOW)
        self.assertEqual(c["launch"]["text"], "La limite de la semaine n'est pas mesurée : applique la règle des 80 %.")

    def test_f6_no_account_section(self):
        import ui
        c = stats.consumption([], [], [], 0, NOW)
        self.assertIn("La règle des 80 % s'applique en attendant.", _plain(ui.marge_section(c, False, "", NOW)))

    def test_f6_f7_rule_text(self):
        text = _template("agents/coordinator.md")
        self.assertIn("If `launch` is missing or null, or if its `can_launch` is null, apply the old rule", text)
        self.assertIn("`can_launch` counts the children launched up to `at`: subtract those you have launched since.", text)

    def test_auto_switch_rule_text(self):
        text = _template("agents/coordinator.md")
        self.assertIn("  - If its `auto_switch` is `true`, the automatic account switch is on: launch as many children as the "
                      "parallelism set for the project allows", text)
        self.assertIn("the switch changes account by itself: do not warn me.", text)

    def test_auto_switch_launch_line(self):
        import ui
        h = _plain(ui.launch_line({"auto_switch": True, "can_launch": 0, "threshold": 90}))
        self.assertIn("Lancements", h)
        self.assertIn("sans limite d'usage", h)
        self.assertIn("bascule automatique de compte", h)
        self.assertNotIn("plus aucun", h)

    def test_auto_switch_threshold_note(self):
        import ui
        launch = {"auto_switch": True, "mode": "auto", "threshold": 90, "suggested": 90, "open": 1, "cost": 2.0, "safety": 1.5}
        note = "il ne s'applique pas tant que la bascule automatique de compte est active"
        self.assertIn(note, _plain(ui.marge_threshold(launch, False, "")))
        self.assertIn(note, _plain(ui.marge_threshold(launch, True, "jeton")))
        self.assertIn("<form", ui.marge_threshold(launch, True, "jeton"))         # le seuil reste réglable
        self.assertIn(note, _plain(ui.marge_threshold({"auto_switch": True, "can_launch": None}, True, "jeton")))
        self.assertNotIn(note, _plain(ui.marge_threshold(dict(launch, auto_switch=False), False, "")))

    def test_auto_switch_unmeasured_section(self):
        import ui
        c = stats.consumption([], [], [], 0, NOW)
        c["launch"]["auto_switch"] = True
        t = _plain(ui.marge_section(c, False, "", NOW))
        self.assertIn("La limite de la semaine n'est pas mesurée (claude-swap ne donne rien).", t)
        self.assertNotIn("règle des 80", t)

    def test_f7_event_message_delay_sentence(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(F, "LAUNCH", os.path.join(d, "launch.json")):
            with open(F.LAUNCH, "w", encoding="utf-8") as f:
                json.dump({"mode": "auto", "threshold": 93, "can_launch": 1, "pct": 80.0, "at": time.time() - 30}, f)
            m = F.event_message(d, ['{"event": "merged"}'])
            self.assertIn("au plus 1 nouvel enfant (", m)                        # pluriel accordé (F5)
            self.assertIn("retire ceux que tu as lancés depuis", m)

    def test_f5_event_message_voice(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(F, "LAUNCH", os.path.join(d, "launch.json")):
            c = self.case(85, 4, 1.4, {"mode": "fixe", "fixed": 90})
            with open(F.LAUNCH, "w", encoding="utf-8") as f:
                json.dump(dict(c["launch"], at=time.time()), f)
            m = F.event_message(d, ['{"event": "merged"}'])
            self.assertIn("Lancements : n'en lance plus aucun pour l'instant et dis-le moi : les 4 enfants lancés devraient déjà amener", m)
            self.assertIn("(fixé par moi)", m)
            self.assertNotIn("fixé par toi", m)
            self.assertNotIn("; Ne", m)

    def test_f10_zero_measured_cost(self):
        r = stats.consumption([acc(2, 0, NOW + 3 * DAY, True)], [], [NOW - 3600 * i for i in range(1, 7)], 1, NOW)
        self.assertEqual(r["cost"]["text"], "0 % mesuré pour 6 PR fusionnées : trop peu pour estimer ; coût par défaut : 2 % par tâche.")
        self.assertTrue(r["launch"]["cost_default"])
        self.assertIn("Coût par tâche : 2 % par défaut", r["launch"]["text"])

    def test_f12_stale_never_a_relay(self):
        stale = acc(1, 0, NOW + 6 * DAY, label="vieux", stale=True, staleAge=3 * DAY)
        c = self.case(95, 2, 1.4, others=[stale])
        self.assertIsNone(c["launch"]["switch_to"])
        self.assertEqual(c["verdict"]["kind"], "bad")
        self.assertNotIn("vieux", c["verdict"]["text"])
        self.assertNotIn("vieux", c["launch"]["text"])

    def test_f12_stale_active_says_so(self):
        c = self.case(60, 1, 1.4, stale=True, staleAge=2 * HOUR)
        self.assertIn("Mesure d'il y a 2 h.", c["launch"]["text"])
        self.assertIn("Mesure d'il y a 2 h.", c["verdict"]["text"])

    def test_f14_reset_pending_has_no_rate_or_projection(self):
        import ui
        c = stats.consumption([acc(2, 70, NOW - 100, True, label="perso")], [], [], 0, NOW)
        a = c["accounts"][0]
        self.assertTrue(a["reset_pending"])
        self.assertTrue(all(a[k] is None for k in ("rate", "rate_week", "rate_recent", "projection", "at_limit", "at_full")))
        t = _plain(" ".join(ui.marge_lines(a, c["launch"], NOW)))
        self.assertNotIn("par heure", t)
        self.assertNotIn("sous le seuil", t)
        self.assertNotIn("sous le seuil", c["verdict"]["text"])
        self.assertIn("Réinitialisé, nouvelle mesure attendue.", t)

    def test_f15_aria_label(self):
        import ui
        c = self.case(80, 1)
        svg = ui.chart_marge(self.active(c), c["launch"], NOW)
        self.assertIn("Limite de la semaine du compte 2 (perso) :", svg)
        self.assertNotIn("de le compte", svg)


class TestRecentRate(Cases):
    """F11 et la fenêtre de 6 h."""

    def hist(self, rows, reset):
        return [sample(NOW - h * HOUR, 2, pct, reset, active) for h, pct, active in rows]

    def test_sample_8h_ago_is_ignored(self):
        reset = NOW + 5 * DAY
        h = self.hist([(8, 10, True), (3, 40, True)], reset)
        a = self.active(self.case(55, 0, 1.4, reset=reset, history=h))
        self.assertAlmostEqual(a["recent_hours"], 3.0, places=2)                  # pas 8 h : la fenêtre est de 6 h
        self.assertAlmostEqual(a["rate_recent"], 5.0, places=2)

    def test_window_starts_with_current_active_period(self):
        reset = NOW + 5 * DAY
        # actif depuis 3 h seulement : avant, le compte était inactif (donc sans consommation à lui)
        h = self.hist([(5, 30, False), (4, 30, False), (3, 30, True), (1, 36, True)], reset)
        a = self.active(self.case(39, 0, 1.4, reset=reset, history=h))
        self.assertAlmostEqual(a["recent_hours"], 3.0, places=2)
        self.assertAlmostEqual(a["rate_recent"], 3.0, places=2)                   # (39 - 30) / 3 h
        # sans cette règle, le premier relevé de la fenêtre (-5 h) donnerait 5 h
        h = self.hist([(5, 30, True), (4, 30, True), (3, 30, True), (1, 36, True)], reset)
        self.assertAlmostEqual(self.active(self.case(39, 0, 1.4, reset=reset, history=h))["recent_hours"], 5.0, places=2)

    def test_just_switched_has_no_recent_rate(self):
        reset = NOW + 5 * DAY
        h = self.hist([(5, 30, False), (1, 30, False)], reset)                    # aucun relevé actif depuis la bascule
        a = self.active(self.case(32, 0, 1.4, reset=reset, history=h))
        self.assertIsNone(a["rate_recent"])


class TestRace(Base):
    """F9 : écritures concurrentes de launch.json et marge.json."""

    def test_unique_temporary_names(self):
        names = set()
        t = threading.Thread(target=lambda: names.add(F._tmp("x")))
        t.start()
        t.join()
        names.add(F._tmp("x"))
        self.assertEqual(len(names), 2)
        self.assertIn(str(os.getpid()), F._tmp("x"))

    def test_concurrent_writes_leave_valid_files(self):
        errors = []
        with mock.patch.object(F, "accounts", return_value={"accounts": [acc(2, 50, time.time() + 3 * DAY, True)]}):
            def work(i):
                try:
                    for k in range(15):
                        F.save_launch_setting("fixe" if (i + k) % 2 else "auto", 60 + k)
                        F.launch_record()
                except Exception as exc:       # noqa: BLE001
                    errors.append(repr(exc))
            threads = [threading.Thread(target=work, args=(i,)) for i in range(6)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(errors, [])
        json.load(open(F.MARGE, encoding="utf-8"))
        json.load(open(F.LAUNCH, encoding="utf-8"))
        self.assertEqual([n for n in os.listdir(os.path.dirname(F.MARGE)) if n.endswith(".tmp")], [])


class TestOverviewFuture(unittest.TestCase):
    def test_f8_slightly_future_at_is_accepted(self):
        ns = {"__name__": "overview_test"}
        exec(compile(_template("coord/overview.py"), "overview.py", "exec"), ns)
        with tempfile.TemporaryDirectory() as d:
            now = time.time()
            for delta, ok in ((5, True), (119, True), (200, False)):
                with open(os.path.join(d, "launch.json"), "w", encoding="utf-8") as f:
                    json.dump({"can_launch": 2, "at": now + delta}, f)
                self.assertEqual(ns["launch_info"]({"FRONT_DIR": d}, now) is not None, ok, delta)


def _boxes(svg):
    """Les étiquettes du graphique, avec le modèle de boîte du vérificateur : 6,4 px par caractère, 15 px de haut."""
    out = []
    for m in re.finditer(r'<text class="g-txt g-val[^"]*" x="([\d.-]+)" y="([\d.-]+)" text-anchor="(\w+)">([^<]*)</text>', svg):
        x, y, anchor, txt = float(m.group(1)), float(m.group(2)), m.group(3), m.group(4).replace("&amp;", "&")
        w = 6.4 * len(txt)
        x0 = x - w if anchor == "end" else x
        out.append((txt, (x0, y - 11, x0 + w, y + 4)))
    return out


def _paths(svg, cls):
    return [[tuple(map(float, xy.split())) for xy in re.findall(r"[ML]([\d.]+ [\d.]+)", m.group(1))]
            for m in re.finditer(r'<path class="%s" d="([^"]+)"/>' % cls, svg)]


def _label_problems(svg):
    """Ce qu'une étiquette touche : une autre étiquette, le point, le trait du seuil, la ligne 100, la courbe, la projection."""
    import ui
    probs = []
    boxes = _boxes(svg)
    ty = float(re.search(r'stroke-dasharray="2 3" style="stroke:var\(--texte-3\)" x1="[\d.]+" x2="[\d.]+" y1="([\d.]+)"', svg).group(1))
    left, right, top = 26.0, 318.0, 14.0
    pt = re.search(r'<circle class="g-pt" cx="([\d.]+)" cy="([\d.]+)"', svg)
    px, py = float(pt.group(1)), float(pt.group(2))
    lines = {"ligne 100": [[(left, top), (right, top)]], "courbe": _paths(svg, "g-ligne") + _paths(svg, "g-estime"),
             "projection": _paths(svg, "g-ref"), "seuil": [[(left, ty), (right, ty)]]}
    for txt, b in boxes:
        for name, polys in lines.items():
            if any(ui.seg_hits_box(p, q, b) for pl in polys for p, q in zip(pl, pl[1:])):
                probs.append("%s touche %s" % (txt, name))
        if b[0] < px + 8 and b[2] > px - 8 and b[1] < py + 8 and b[3] > py - 8:
            probs.append("%s touche le point" % txt)
        if b[0] < 0 or b[2] > 320 or b[1] < 0:
            probs.append("%s hors du cadre" % txt)
    for i, (t1, b1) in enumerate(boxes):
        for t2, b2 in boxes[i + 1:]:
            if b1[0] < b2[2] and b1[2] > b2[0] and b1[1] < b2[3] and b1[3] > b2[1]:
                probs.append("%s chevauche %s" % (t1, t2))
    return probs


class TestChartLabels(Cases):
    """R1 : balayage de cas réalistes (comme verif-rendu/sweep2.py), zéro étiquette qui en touche une autre ou un trait."""

    def scenario(self, pct, elapsed, mult, n_open, setting):
        reset = NOW + (1 - elapsed) * 7 * DAY
        ws = reset - 7 * DAY
        avg = pct / ((NOW - ws) / 3600.0)
        hist, t = [], ws + 600
        while t < NOW - 60:
            v = pct - avg * mult * (NOW - t) / 3600.0 if NOW - t <= 6 * HOUR else (pct - avg * mult * 6) * (t - ws) / max(1, NOW - 6 * HOUR - ws)
            hist.append(sample(t, 2, max(0, min(pct, round(v))), reset))
            t += 600
        accounts = [acc(2, float(pct), reset, True, "perso"), acc(1, 0.0, reset + DAY, label="pro")]
        merged = [ws + (NOW - ws) * (i + 0.5) / 60 for i in range(60)]
        return stats.consumption(accounts, hist, merged, n_open, NOW, None, setting)

    def test_sweep_no_overlap(self):
        import ui
        total, bad = 0, []
        for setting in ({"mode": "auto"}, {"mode": "fixe", "fixed": 90}):
            for n_open in (1, 2, 4):
                for elapsed in (0.2, 0.5, 0.8, 0.9):
                    for mult in (0.3, 1.0, 1.5):
                        for pct in range(10, 100, 3):
                            c = self.scenario(pct, elapsed, mult, n_open, setting)
                            svg = ui.chart_marge(c["accounts"][0], c["launch"], NOW)
                            if not svg:
                                continue
                            total += 1
                            bad += [(p, setting["mode"], n_open, elapsed, mult, pct) for p in _label_problems(svg)]
        self.assertGreater(total, 500)
        self.assertEqual(bad[:5], [])

    def test_threshold_label_goes_below_when_it_would_touch_line_100(self):
        import ui
        c = self.case(60, 0, 0.5)          # coût faible : seuil de 98 %
        self.assertEqual(c["launch"]["threshold"], 98)
        svg = ui.chart_marge(self.active(c), c["launch"], NOW)
        self.assertEqual(_label_problems(svg), [])
        y = float(re.search(r'<text class="g-txt g-val g-halo" x="[\d.]+" y="([\d.]+)"[^>]*>seuil 98', svg).group(1))
        self.assertGreater(y, 20)             # sous sa ligne, pas au-dessus

    def test_projection_label_dropped_when_nothing_is_free(self):
        import ui
        c = self.case(60, 1)
        a = self.active(c)
        self.assertIn("au rythme actuel</text>", ui.chart_marge(a, c["launch"], NOW))
        real = ui.seg_hits_box
        calls = []

        def busy(p, q, b, pad=0.0):
            calls.append(b)
            return True                    # tout touche : plus aucune place
        with mock.patch.object(ui, "seg_hits_box", busy):
            svg = ui.chart_marge(a, c["launch"], NOW)
        self.assertTrue(calls)
        self.assertNotIn("au rythme actuel</text>", svg)
        self.assertIn('class="g-ref"', svg)                                      # la projection reste


class TestFormAndPages(Cases):
    """R2, R3, R4, R5."""

    def setUp(self):
        import ui
        self.ui = ui
        coord = tempfile.mkdtemp(prefix="helie-marge-coord-")
        self.addCleanup(shutil.rmtree, coord, True)
        self.st = stats.project_stats(coord, {"children": []}, NOW, "7")
        self.g = stats.global_stats([("p", self.st)], NOW, "7")

    def page(self, c, **kw):
        return self.ui.stats_global(self.g, {}, True, None, "7", now=NOW, details={"p": self.st}, consumption=c, token="tok", **kw)

    @staticmethod
    def form(h):
        i = h.index('class="marge-form"')
        return h[i:h.index("</form>", i)]

    def test_r2_bounds_only_when_fixed(self):
        self.assertNotIn('min="50"', self.form(self.page(self.case(80, 1))))
        self.assertIn('min="50" max="100"', self.form(self.page(self.case(80, 1, setting={"mode": "fixe", "fixed": 88}))))

    def test_r2_script_checks_fixed_on_click_or_typing(self):
        js = self.ui.SCRIPT
        self.assertIn("document.querySelector('.marge-form')", js)
        self.assertIn("['click','input']", js)
        self.assertIn("r.checked=true", js)
        self.assertIn("n.removeAttribute('min')", js)

    def test_r2_saved_message(self):
        c = self.case(80, 1, setting={"mode": "fixe", "fixed": 90})
        self.assertIn("Seuil enregistré : 90 % (fixe).", _plain(self.page(c, saved="fixe")))
        self.assertIn("Seuil automatique enregistré.", _plain(self.page(self.case(80, 1), saved="auto")))
        self.assertNotIn("Seuil enregistré", _plain(self.page(c)))
        self.assertNotIn("Seuil enregistré", _plain(self.page(c, saved="<b>")))

    def test_r2_refusal_page_goes_back_to_the_margin(self):
        class H(_Handler):
            def reply(self, code, body, ctype=None, *a, **k):
                self.sent = ("reply", code, body)
        with mock.patch.object(F, "global_info", return_value=None):
            h = H("/marge/seuil", {"mode": "fixe", "valeur": "12", "token": F.TOKEN})
            h.do_POST()
        self.assertEqual(h.sent[1], 403)
        self.assertIn('href="/statistiques#marge"', h.sent[2])
        self.assertIn("Donne un seuil entier entre 50 et 100.", h.sent[2])

    def test_r2_saved_param_is_read_by_the_page(self):
        seen = {}

        class H(F.Handler):
            def __init__(s, path):
                s.path = path

            def may_act(s):
                return True

            def host_ok(s):
                return True

            def reply(s, code, body, *a, **k):
                s.sent = body

        def fake(can_act, periode, saved=""):
            seen["saved"] = saved
            return "x"
        with mock.patch.object(F, "stats_global_page", fake):
            for path, want in (("/statistiques?seuil=fixe", "fixe"), ("/statistiques?seuil=auto&periode=30", "auto"), ("/statistiques?seuil=zz", "")):
                seen.clear()
                H(path).do_GET()
                self.assertEqual(seen["saved"], want, path)

    def test_r3_css(self):
        css = "".join(v for v in vars(self.ui).values() if isinstance(v, str) and ".marge-form" in v)
        self.assertIn(".marge-form .coche{align-items:center;margin-bottom:0;", css)
        self.assertIn("width:76px;height:44px", css)

    def test_r4_index_line(self):
        launch = {"mode": "auto", "threshold": 89, "can_launch": 0, "switch_to": 1, "switch_label": "claire.martin"}
        a = self.ui.launch_line(launch)
        self.assertIn("bascule sur claire.martin", _plain(a))
        self.assertNotIn("compte 1", _plain(a))                              # l'accueil n'affiche pas les numéros
        self.assertIn('class="c-ambre"', a)
        self.assertNotIn("href", a)                                          # le lien est sous les faits du compte
        acc_ = {"accounts": [acc(2, 80, NOW + 3 * DAY, True, label="perso")], "tool": True}
        h = self.ui.index(acc_, [], True, [], None, now=NOW, launch=launch)
        self.assertIn('class="lien-discret" href="/statistiques#marge"', h)   # 44 px de haut (.lien-discret)
        self.assertNotIn("/statistiques#marge", self.ui.index(acc_, [], False, [], None, now=NOW, launch=launch))
        self.assertIn('class="c-rouge"', self.ui.launch_line(dict(launch, switch_to=None)))
        self.assertNotIn("c-ambre", self.ui.launch_line(dict(launch, can_launch=2)))
        self.assertIn("bascule sur l'autre compte", _plain(self.ui.launch_line(dict(launch, switch_label=None))))
        css = "".join(v for v in vars(self.ui).values() if isinstance(v, str) and ".lien-discret{" in v)
        self.assertIn("min-height:44px", css)

    def test_r4_index_hides_link_for_viewers(self):
        a = {"accounts": [acc(2, 80, NOW + 3 * DAY, True, label="perso")], "tool": True}
        launch = {"mode": "auto", "threshold": 93, "can_launch": 3}
        self.assertNotIn("/statistiques#marge", self.ui.index(a, [], False, [], None, now=NOW, launch=launch))
        self.assertIn("Lancements encore 3 enfants", _plain(self.ui.index(a, [], False, [], None, now=NOW, launch=launch)))

    def test_r5_hover_of_current_day(self):
        reset = NOW + 5 * DAY + 3 * HOUR
        stamp = NOW - 50 * 60                                                 # 11:40, dernier relevé du jour : 81 %
        c = self.case(82, 1, history=[sample(stamp, 2, 81, reset)], reset=reset)
        svg = self.ui.chart_marge(self.active(c), c["launch"], NOW)
        self.assertIn("82 % maintenant (dernier relevé 81 % à 11:40)", svg)
        c = self.case(82, 1, reset=reset)
        svg = self.ui.chart_marge(self.active(c), c["launch"], NOW)
        self.assertIn("82 % maintenant (pas encore de relevé ce jour)", svg)
        self.assertIn("pas mesuré", svg)                                      # les autres jours passés restent comme avant


if __name__ == "__main__":
    unittest.main()
