"""Tests de stats.py : python3 -m unittest discover tests (non installés)."""
import json
import os

os.environ["HELIE_LANG"] = "fr"  # ces tests lisent le français ; test_i18n vérifie l'anglais
import re
import sys
import tempfile
import time
import subprocess
import unittest
import zlib
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import stats  # noqa: E402

FMT = "%Y-%m-%dT%H:%M:%S"
MIN = 60
HOUR = 3600
DAY = 86400


def T(s):
    return time.mktime(time.strptime(s, FMT))


NOW = T("2026-12-06T12:00:00")
URL = "https://github.com/acme/%s/pull/%d"


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.coord = self._tmp.name
        os.makedirs(os.path.join(self.coord, "children"))
        stats._CACHE.clear()

    def tearDown(self):
        self._tmp.cleanup()

    def reset(self):
        """Repart d'un projet vide au milieu d'un test."""
        self.tearDown()
        self.births = {}
        self.setUp()

    def child(self, name, started=None, pr_at=None, url=None, state="MERGED", out=None, done=None,
              resolved=None, group="Résolu", created=None, comments=0, repo="app", **extra):
        """Construit un enfant : dossier, fichiers DONE/RESOLVED, entrée d'overview. Renvoie le dict."""
        folder = os.path.join(self.coord, "children", name)
        os.makedirs(folder, exist_ok=True)
        for fname, ts in (("DONE", done), ("RESOLVED", resolved)):
            if ts is not None:
                p = os.path.join(folder, fname)
                open(p, "w").close()
                os.utime(p, (ts, ts))
        d = {"name": name, "title": "Titre " + name, "group": group, "tokens": {"in": 1, "out": out or 0},
             "startedAt": started * 1000 if started else None, "paused": False}
        if pr_at is not None or url:
            n = zlib.crc32(name.encode()) % 900000
            d["pr"] = {"url": url or (URL % (repo, n)), "state": state, "created": pr_at, "comments": comments}
        d.update(extra)
        self.births = getattr(self, "births", {})
        if created is not None:
            self.births[folder] = created
        return d

    def birth(self, path):
        return getattr(self, "births", {}).get(path)

    def log(self, *rows):
        with open(os.path.join(self.coord, "events.log"), "a", encoding="utf-8") as f:
            for ts, child, event, detail in rows:
                f.write(json.dumps({"t": time.strftime(FMT, time.localtime(ts)), "child": child,
                                    "event": event, "detail": detail}) + "\n")

    def stats(self, children, periode="7", now=NOW):
        data = {"children": children}
        return stats.project_stats(self.coord, data, now, periode, birth=self.birth)

    def merged_child(self, name, delay_min, merged_ts, repo="app"):
        """Enfant fusionné `delay_min` minutes après sa PR, avec l'événement merged."""
        c = self.child(name, started=merged_ts - delay_min * MIN - HOUR, pr_at=merged_ts - delay_min * MIN,
                       created=merged_ts - delay_min * MIN - 2 * HOUR, repo=repo)
        self.log((merged_ts, name, "merged", c["pr"]["url"]))
        return c


class TestBasics(Base):
    def test_01_empty_project(self):
        for data in (None, {}, {"children": []}):
            st = stats.project_stats(self.coord, data, NOW, "7")
            self.assertEqual(st["verdict"]["kind"], "none")
            self.assertEqual(st["verdict"]["title"], "Pas encore assez de données")
            self.assertEqual(st["throughput"]["merged"], 0)
            self.assertEqual(st["quality"]["cohort"], 0)
            self.assertTrue(all(s["summary"]["n"] == 0 for s in st["delays"]["steps"]))
            self.assertEqual(st["usage"]["tokens"]["n"], 0)
            self.assertIsNone(st["usage"]["coordinator"])
            self.assertEqual(st["by_repo"], [])
            self.assertEqual(st["longest"], [])
            self.assertEqual(len(st["per_day"]["columns"]), 7)
        for p in ("30", "tout", "n'importe quoi"):
            stats.project_stats(self.coord, None, NOW, p)

    def test_02_unreadable_lines(self):
        with open(os.path.join(self.coord, "events.log"), "w") as f:
            f.write("pas du json\n{\"t\": \"hier\", \"child\": \"a\", \"event\": \"merged\"}\n\n[1, 2]\n")
            f.write(json.dumps({"t": "2026-12-06T10:00:00", "child": "a", "event": "merged", "detail": "u"}) + "\n")
        ev = stats.parse_events(os.path.join(self.coord, "events.log"))
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["ts"], T("2026-12-06T10:00:00"))

    def test_02b_big_log_keeps_the_tail(self):
        rows = [(NOW - i * MIN, "c%d" % i, "done", "") for i in range(50)]
        self.log(*rows)
        with mock.patch.object(stats, "MAX_LOG", 600):
            ev = stats.parse_events(os.path.join(self.coord, "events.log"))
        self.assertTrue(0 < len(ev) < 50)
        self.assertEqual(ev[-1]["child"], "c49")

    def test_03_template_excluded(self):
        kids = [self.child("_template", started=NOW - HOUR, pr_at=NOW - HOUR, state="OPEN", group="En cours"),
                self.child("vrai", started=NOW - HOUR, pr_at=NOW - 1800, state="OPEN", group="En cours")]
        facts = stats.child_facts(self.coord, {"children": kids}, [], self.birth)
        self.assertEqual([f["name"] for f in facts], ["vrai"])

    def test_04_duplicate_merged(self):
        c = self.child("a", started=NOW - 5 * HOUR, pr_at=NOW - 4 * HOUR)
        url = c["pr"]["url"]
        self.log((NOW - 3 * HOUR, "a", "merged", url), (NOW - 2 * HOUR, "a", "merged", url))
        st = self.stats([c])
        self.assertEqual(st["throughput"]["merged"], 1)
        self.assertEqual(st["n_total_merged"], 1)
        facts = stats.child_facts(self.coord, {"children": [c]}, stats.parse_events(
            os.path.join(self.coord, "events.log")), self.birth)
        self.assertEqual(facts[0]["merged_at"], NOW - 3 * HOUR)

    def test_05_three_done(self):
        c = self.child("a", started=NOW - 5 * HOUR, pr_at=NOW - 4 * HOUR)
        self.log(*[(NOW - h * HOUR, "a", "done", "") for h in (3, 2, 1)])
        st = self.stats([c])
        self.assertEqual(st["quality"]["resumed_after_done"], 2)
        self.assertEqual(st["throughput"]["merged"], 0)

    def test_06_deleted_child(self):
        self.log((NOW - HOUR, "supprime", "merged", URL % ("app", 7)))
        st = self.stats([])
        self.assertEqual(st["throughput"]["merged"], 1)
        self.assertEqual(st["per_day"]["total"], 1)
        self.assertEqual(st["delays"]["steps"][4]["summary"]["n"], 0)
        self.assertEqual(st["quality"]["cohort"], 0)

    def test_07_relaunched(self):
        ok = self.child("ok", started=NOW - 5 * HOUR, pr_at=NOW - 4 * HOUR, created=NOW - 5 * HOUR)
        late = self.child("late", started=NOW - 2 * HOUR, pr_at=NOW - 4 * HOUR, created=NOW - 6 * HOUR)
        self.log((NOW - HOUR, "ok", "merged", ok["pr"]["url"]), (NOW - HOUR, "late", "merged", late["pr"]["url"]))
        st = self.stats([ok, late])
        work = st["delays"]["steps"][1]
        self.assertEqual(work["summary"]["n"], 1)
        self.assertEqual(st["delays"]["relaunched_excluded"], 1)
        self.assertIn("1 relancé après leur PR, exclus", work["note"])
        self.assertEqual(st["quality"]["relaunched"], 1)
        self.assertEqual(st["delays"]["steps"][4]["summary"]["n"], 2)

    def test_08_merged_without_event(self):
        c = self.child("a", started=NOW - 5 * HOUR, pr_at=NOW - 4 * HOUR)
        st = self.stats([c])
        self.assertEqual(st["throughput"]["merged_unknown_date"], 1)
        self.assertEqual(st["throughput"]["merged"], 0)
        self.assertEqual(st["per_day"]["total"], 0)
        self.assertEqual(st["n_total_merged"], 1)

    def test_09_closed(self):
        c = self.child("a", started=NOW - 5 * HOUR, pr_at=NOW - 4 * HOUR, state="CLOSED")
        self.assertEqual(self.stats([c])["quality"]["closed_unmerged"], 1)

    def test_10_window_edges(self):
        start = T("2026-11-30T00:00:00")
        self.log((start - 1, "a", "merged", "u1"), (start, "b", "merged", "u2"),
                 (T("2026-12-06T11:59:00"), "c", "merged", "u3"))
        st = self.stats([])
        self.assertEqual(st["start"], start)
        self.assertEqual(st["throughput"]["merged"], 2)
        cols = st["per_day"]["columns"]
        self.assertEqual([c["n"] for c in cols], [1, 0, 0, 0, 0, 0, 1])
        self.assertTrue(cols[-1]["today"])
        self.assertEqual(st["n_total_merged"], 3)

    def test_11_daylight_saving(self):
        old = os.environ.get("TZ")
        os.environ["TZ"] = "Europe/Paris"
        time.tzset()
        try:
            now = T("2026-10-27T12:00:00")
            start, end, prev, days = stats.windows(now, "7", None)
            starts = stats.day_starts(start, days)
            self.assertEqual(days, 7)
            self.assertEqual(len(set(starts)), 7)
            gaps = [b - a for a, b in zip(starts + [end], (starts + [end])[1:])]
            self.assertIn(25 * HOUR, gaps)
            self.assertEqual(time.strftime("%H:%M", time.localtime(starts[0])), "00:00")
            self.assertEqual(time.strftime("%H:%M", time.localtime(end)), "00:00")
            self.assertEqual(len(stats.project_stats(self.coord, None, now, "7")["per_day"]["columns"]), 7)
        finally:
            if old is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = old
            time.tzset()

    def test_12_summary(self):
        s = stats.summary([1, 2])
        self.assertEqual(s["n"], 2)
        self.assertIsNone(s["median"])
        self.assertEqual(s["note"], "pas assez de données (n = 2)")
        s = stats.summary(range(1, 10))
        self.assertEqual(s["n"], 9)
        self.assertIsNone(s["p90"])
        self.assertEqual(s["median"], 5)
        s = stats.summary(range(1, 11))
        self.assertAlmostEqual(s["p90"], 9.1)
        self.assertAlmostEqual(s["median"], 5.5)
        s = stats.summary([-5, 1, 2, 3, None])
        self.assertEqual((s["n"], s["negatives"], s["median"]), (3, 1, 2))
        self.assertTrue(stats.summary([1, 1, 1, 100])["skewed"])
        self.assertFalse(stats.summary([1, 2, 3])["skewed"])


class TestVerdict(Base):
    def merged_set(self, delay_min, count=6):
        kids = [self.merged_child("m%d" % i, delay_min, NOW - (i + 1) * HOUR) for i in range(count)]
        return kids

    def test_13_merge_delay_thresholds(self):
        for delay, kind in ((60, "ok"), (61, "watch"), (241, "bad")):
            self.reset()
            st = self.stats(self.merged_set(delay))
            sig = [s for s in st["signals"] if s["key"] == "merge_delay"][0]
            self.assertEqual(sig["kind"], kind, delay)
            self.assertEqual(sig["kind_label"], {"ok": "bien", "watch": "à surveiller", "bad": "problème"}[kind])

    def test_13_merge_delay_needs_five(self):
        sig = self.stats(self.merged_set(30, 4))["signals"][1]
        self.assertEqual(sig["kind"], "none")

    def ci_cohort(self, total, failed):
        kids = []
        for i in range(total):
            c = self.child("c%d" % i, started=NOW - 5 * HOUR, pr_at=NOW - 4 * HOUR, state="OPEN", group="En cours")
            kids.append(c)
            if i < failed:
                self.log((NOW - 3 * HOUR, c["name"], "ci_failed", c["pr"]["url"]))
        return kids

    def test_13_ci_thresholds(self):
        for total, failed, kind in ((20, 7, "ok"), (25, 9, "watch"), (10, 7, "bad"), (4, 4, "none")):
            self.reset()
            st = self.stats(self.ci_cohort(total, failed))
            sig = [s for s in st["signals"] if s["key"] == "ci"][0]
            self.assertEqual(sig["kind"], kind, (total, failed))

    def test_13_refusals(self):
        kids = []
        for i in range(10):
            c = self.child("r%d" % i, started=NOW - 5 * HOUR, pr_at=NOW - 4 * HOUR, state="OPEN", group="En cours")
            kids.append(c)
            if i < 3:
                self.log((NOW - 3 * HOUR, c["name"], "merge_refused", "la PR est en conflit"))
        st = self.stats(kids)
        self.assertEqual(st["signals"][3]["kind"], "watch")
        self.assertEqual(st["quality"]["merge_refused"]["conflict"], 3)

    def test_13_verdict_titles(self):
        sig = lambda k: {"kind": k}
        self.assertEqual(stats.verdict([sig("ok")], 3), ("none", "Pas encore assez de données"))
        self.assertEqual(stats.verdict([sig("ok"), sig("watch"), sig("watch")], 9),
                         ("watch", "Ça avance, avec 2 points à surveiller"))
        self.assertEqual(stats.verdict([sig("watch")], 9)[1], "Ça avance, avec 1 point à surveiller")
        self.assertEqual(stats.verdict([sig("bad"), sig("watch")], 9), ("bad", "Ça coince"))
        self.assertEqual(stats.verdict([sig("none"), sig("ok")], 9), ("ok", "On avance bien"))
        self.assertEqual(stats.verdict([], 9, idle=True), ("idle", "Au repos : rien en cours"))

    def test_13_blocks_and_open_prs(self):
        waiting = self.child("w", started=NOW - 9 * HOUR, group="En attente de toi", activeAt=NOW - 31 * MIN)
        st = self.stats([waiting])
        self.assertEqual(st["signals"][4]["kind"], "watch")
        waiting["activeAt"] = NOW - 5 * HOUR
        self.assertEqual(self.stats([waiting])["signals"][4]["kind"], "bad")
        stuck = self.child("s", started=NOW - 9 * HOUR, group="En cours", stalledFor=134)
        self.assertEqual(self.stats([stuck])["signals"][4]["kind"], "watch")
        stuck["stalledFor"] = 135
        self.assertEqual(self.stats([stuck])["signals"][4]["kind"], "bad")
        late = self.child("l", group="Attend une autre PR", waits="late")
        self.assertEqual(self.stats([late])["signals"][4]["kind"], "watch")
        old = self.child("o", started=NOW - 40 * HOUR, pr_at=NOW - 25 * HOUR, state="OPEN", group="En cours")
        self.assertEqual(self.stats([old])["signals"][5]["kind"], "watch")
        old["pr"]["created"] = NOW - 73 * HOUR
        self.assertEqual(self.stats([old])["signals"][5]["kind"], "bad")

    def test_13_rhythm(self):
        kids = self.merged_set(30, 6)
        kids.append(self.child("open", started=NOW - HOUR, group="En cours"))
        self.assertEqual(self.stats(kids)["signals"][0]["kind"], "ok")
        # dernière fusion il y a plus de 24 h avec du travail ouvert
        self.reset()
        kids = [self.merged_child("m%d" % i, 30, NOW - 25 * HOUR - i * HOUR) for i in range(6)]
        kids.append(self.child("open", started=NOW - HOUR, group="En cours"))
        self.assertEqual(self.stats(kids)["signals"][0]["kind"], "watch")
        self.reset()
        kids = [self.merged_child("m%d" % i, 30, NOW - 73 * HOUR - i * HOUR) for i in range(6)]
        kids.append(self.child("open", started=NOW - HOUR, group="En cours"))
        self.assertEqual(self.stats(kids)["signals"][0]["kind"], "bad")

    def test_13_rhythm_text(self):
        kids = self.merged_set(30, 6)
        self.log((NOW - 40 * DAY, "vieux", "done", ""))  # projet plus vieux que la période
        txt = self.stats(kids)["signals"][0]["text"]
        self.assertTrue(txt.startswith("6 PR fusionnées en 7 j, 0,9 par jour"), txt)

    def test_13_delay_doubles(self):
        # médiane de la période : 100 min ; période précédente : 40 min -> au moins « à surveiller »
        self.log((NOW - 30 * DAY, "x", "done", ""))
        kids = []
        for i in range(6):
            kids.append(self.merged_child("p%d" % i, 40, NOW - 9 * DAY - i * HOUR))
        for i in range(6):
            kids.append(self.merged_child("n%d" % i, 50, NOW - (i + 1) * HOUR))
        st = self.stats(kids)
        self.assertEqual(st["signals"][1]["kind"], "ok")
        self.reset()
        kids = [self.merged_child("p%d" % i, 20, NOW - 9 * DAY - i * HOUR) for i in range(6)]
        kids += [self.merged_child("n%d" % i, 50, NOW - (i + 1) * HOUR) for i in range(6)]
        st = self.stats(kids)
        self.assertEqual(st["signals"][1]["kind"], "watch")
        self.assertIn("double", st["signals"][1]["text"])

    def test_14_idle(self):
        kids = [self.merged_child("m%d" % i, 30, NOW - 10 * DAY - i * HOUR) for i in range(6)]
        st = self.stats(kids)
        self.assertEqual(st["throughput"]["merged"], 0)
        self.assertEqual(st["verdict"]["kind"], "idle")
        self.assertEqual(st["verdict"]["title"], "Au repos : rien en cours")
        st = self.stats(kids, periode="tout")
        self.assertEqual(st["verdict"]["kind"], "ok")

    def test_15_evolution(self):
        old = [self.merged_child("o%d" % i, 30, NOW - 20 * DAY - i * HOUR) for i in range(2)]
        now_kids = [self.merged_child("n%d" % i, 30, NOW - (i + 1) * HOUR) for i in range(6)]
        prev4 = [self.merged_child("p%d" % i, 30, NOW - 10 * DAY - i * HOUR) for i in range(4)]
        evo = self.stats(old + now_kids + prev4)["throughput"]["evolution"]
        self.assertFalse(evo["available"])
        self.assertIsNone(evo["note"])
        prev5 = [self.merged_child("q%d" % i, 30, NOW - 11 * DAY - i * HOUR) for i in range(5)]
        evo = self.stats(old + now_kids + prev4 + prev5)["throughput"]["evolution"]
        self.assertTrue(evo["available"])
        self.assertEqual(evo["previous"], 9)
        self.assertAlmostEqual(evo["change"], (6 - 9) / 9.0)

    def test_15_young_project(self):
        kids = [self.merged_child("n%d" % i, 30, NOW - (i + 1) * HOUR) for i in range(6)]
        evo = self.stats(kids)["throughput"]["evolution"]
        self.assertFalse(evo["available"])
        self.assertEqual(evo["note"], "pas de période précédente complète")
        evo = self.stats(kids, "tout")["throughput"]["evolution"]
        self.assertEqual(evo["note"], "pas de période précédente complète")

    def test_15_rhythm_drop(self):
        old = [self.merged_child("o%d" % i, 30, NOW - 20 * DAY - i * HOUR) for i in range(2)]
        prev = [self.merged_child("p%d" % i, 30, NOW - 10 * DAY - i * HOUR) for i in range(10)]
        now_kids = [self.merged_child("n%d" % i, 30, NOW - (i + 1) * HOUR) for i in range(4)]
        st = self.stats(old + prev + now_kids)
        self.assertEqual(st["signals"][0]["kind"], "watch")
        self.assertIn("en baisse", st["signals"][0]["text"])


class TestAggregates(Base):
    def test_throughput_numbers(self):
        kids = [self.merged_child("m%d" % i, 30, NOW - i * HOUR) for i in range(3)]
        self.log((NOW - 40 * DAY, "vieux", "done", ""))  # projet plus vieux que la période
        kids.append(self.child("open", started=NOW - HOUR, group="En cours"))
        kids.append(self.child("pause", group="En pause", paused=True))
        tp = self.stats(kids)["throughput"]
        self.assertEqual(tp["merged"], 3)
        self.assertEqual(tp["remaining"], 1)
        self.assertAlmostEqual(tp["avg_per_day"], 3 / 7.0)
        self.assertEqual(tp["active_days"], 1)
        self.assertAlmostEqual(tp["avg_per_active_day"], 3.0)
        self.assertEqual(tp["estimate_days"], 2)
        self.assertEqual(tp["estimate_text"], "à ce rythme, environ 2 j pour finir ce qui est ouvert")

    def test_delays_values(self):
        pr_at = NOW - 3 * HOUR
        c = self.child("a", started=NOW - 5 * HOUR, pr_at=pr_at, created=NOW - 6 * HOUR, done=pr_at + 10 * MIN)
        self.log((pr_at + 40 * MIN, "a", "merged", c["pr"]["url"]))
        steps = dict((s["key"], s["summary"]) for s in self.stats([c])["delays"]["steps"])
        self.assertEqual(steps["wait"]["n"], 1)
        self.assertEqual(steps["pr_done"]["total"], 10 * MIN)
        self.assertEqual(steps["done_merge"]["total"], 30 * MIN)
        self.assertEqual(steps["pr_merge"]["total"], 40 * MIN)
        self.assertEqual(steps["e2e"]["total"], 6 * HOUR - 3 * HOUR + 40 * MIN - 0)

    def test_created_not_after_started(self):
        c = self.child("a", started=NOW - 5 * HOUR, created=NOW - HOUR)
        f = stats.child_facts(self.coord, {"children": [c]}, [], self.birth)[0]
        self.assertEqual(f["created"], f["started"])

    def test_chart_ok(self):
        st = self.stats([self.merged_child("m%d" % i, 30, NOW - (i + 1) * HOUR) for i in range(4)])
        self.assertTrue(st["delays"]["chart_ok"])
        self.assertFalse(self.stats([])["delays"]["chart_ok"])

    def test_by_repo(self):
        kids = [self.merged_child("a%d" % i, 30, NOW - (i + 1) * HOUR, repo="un") for i in range(3)]
        kids += [self.merged_child("b%d" % i, 90, NOW - (i + 1) * HOUR, repo="deux") for i in range(2)]
        self.log((NOW - HOUR, "gone", "merged", URL % ("deux", 99)))
        self.log((NOW - HOUR, kids[0]["name"], "ci_failed", kids[0]["pr"]["url"]))
        rows = self.stats(kids)["by_repo"]
        self.assertEqual([r["repo"] for r in rows], ["acme/deux", "acme/un"])
        by = dict((r["repo"], r) for r in rows)
        self.assertEqual(by["acme/un"]["merged"], 3)
        self.assertEqual(by["acme/deux"]["merged"], 3)
        self.assertEqual(by["acme/un"]["pr_to_merge"]["median"], 30 * MIN)
        self.assertEqual((by["acme/un"]["n"], by["acme/un"]["ci_failed_count"]), (3, 1))
        self.assertAlmostEqual(by["acme/un"]["ci_failed_share"], 1 / 3.0)
        # un seul dépôt : section masquée
        self.reset()
        only = [self.merged_child("c%d" % i, 30, NOW - (i + 1) * HOUR) for i in range(3)]
        self.assertEqual(self.stats(only)["by_repo"], [])

    def test_longest_and_greediest(self):
        kids = []
        for i in range(7):
            c = self.merged_child("t%d" % i, 30, NOW - HOUR, repo="app")
            c["tokens"]["out"] = (i + 1) * 1000
            self.births[os.path.join(self.coord, "children", c["name"])] = NOW - (i + 2) * 2 * HOUR
            kids.append(c)
        kids.append(self.merged_child("hors", 30, NOW - 20 * DAY))
        st = self.stats(kids)
        self.assertEqual(len(st["longest"]), 5)
        self.assertEqual([x["name"] for x in st["longest"]][:2], ["t6", "t5"])
        self.assertEqual(st["longest"][0]["seconds"], NOW - HOUR - (NOW - 8 * 2 * HOUR))
        self.assertEqual([x["name"] for x in st["greediest"]], ["t6", "t5", "t4", "t3", "t2"])
        self.assertEqual(st["greediest"][0]["tokens"], 7000)
        self.assertEqual(st["longest"][0]["title"], "Titre t6")
        self.assertEqual(st["usage"]["tokens"]["n"], 7)

    def test_weekly_columns(self):
        self.log((T("2026-01-05T10:00:00"), "a", "done", ""))
        st = self.stats([], "tout")
        self.assertEqual(st["per_day"]["unit"], "semaine")
        cols = st["per_day"]["columns"]
        self.assertEqual(sum(c["days"] for c in cols), st["days"])
        self.assertEqual(time.strftime("%A", time.localtime(cols[1]["start"])), "Monday")
        self.assertTrue(cols[-1]["today"])

    def test_current(self):
        kids = [self.child("w", group="En attente de toi", activeAt=NOW - 600),
                self.child("w2", group="En attente de toi", activeAt=NOW - 1200),
                self.child("r", group="En cours"), self.child("d", group="Résolu"),
                self.child("s", group="En cours", stalledFor=50)]
        cur = self.stats(kids)["current"]
        self.assertEqual([g["name"] for g in cur["groups"]], ["En attente de toi", "En cours", "Résolu"])
        self.assertEqual(cur["oldest_waiting"]["name"], "w2")
        self.assertEqual(cur["oldest_waiting"]["seconds"], 1200)
        self.assertEqual(cur["stalled"][0]["seconds"], 3000)

    def test_usage_file(self):
        with open(os.path.join(self.coord, "usage.json"), "w") as f:
            json.dump({"session_id": "abc", "cost": {"total_cost_usd": 12.5, "total_duration_ms": 90000}}, f)
        co = self.stats([])["usage"]["coordinator"]
        self.assertEqual(co, {"cost_usd": 12.5, "session_seconds": 90.0, "session_id": "abc"})

    def test_16_cache(self):
        data = {"children": []}
        self.log((NOW - HOUR, "a", "done", ""))
        real = stats.project_stats
        with mock.patch.object(stats, "project_stats", side_effect=real) as m:
            a = stats.cached(self.coord, data, NOW, "7")
            b = stats.cached(self.coord, data, NOW + 20, "7")
            self.assertEqual(m.call_count, 1)
            self.assertIs(a, b)
            self.log((NOW - 60, "a", "done", ""))
            stats.cached(self.coord, data, NOW + 30, "7")
            self.assertEqual(m.call_count, 2)
            stats.cached(self.coord, data, NOW + 30, "30")
            self.assertEqual(m.call_count, 3)
            stats.cached(self.coord, data, NOW + 90, "30")
            self.assertEqual(m.call_count, 4)

    def test_17_global(self):
        a_dir = self.coord
        a = [self.merged_child("a%d" % i, 10, NOW - (i + 1) * HOUR) for i in range(3)]
        sa = self.stats(a)
        self._tmp2 = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp2.cleanup)
        self.coord = self._tmp2.name
        os.makedirs(os.path.join(self.coord, "children"))
        b = [self.merged_child("b%d" % i, 100, NOW - (i + 1) * DAY // 2) for i in range(5)]
        sb = self.stats(b)
        g = stats.global_stats([("A", sa), ("B", sb)], NOW, "7")
        step = g["delays"]["steps"][4]["summary"]
        self.assertEqual(step["n"], 8)
        self.assertEqual(step["median"], 100 * MIN)
        self.assertNotEqual(step["median"], (10 + 100) / 2.0 * MIN)
        self.assertEqual(g["throughput"]["merged"], 8)
        for col, x, y in zip(g["per_day"]["columns"], sa["per_day"]["columns"], sb["per_day"]["columns"]):
            self.assertEqual(col["n"], x["n"] + y["n"])
        self.assertEqual(g["per_day"]["total"], 8)
        self.assertEqual(g["n_total_merged"], 8)
        self.assertEqual([r["slug"] for r in g["projects"]], ["A", "B"])
        self.assertTrue(all(s["label"].startswith(s["project"] + " : ") for s in g["signals"]))
        line = stats.summary_line(g)
        self.assertIn("aujourd'hui", line)
        self.assertEqual(g["quality"]["cohort"], sa["quality"]["cohort"] + sb["quality"]["cohort"])

    def test_17_global_verdict_worst(self):
        ok = self.stats([self.merged_child("m%d" % i, 30, NOW - (i + 1) * HOUR) for i in range(6)])
        bad_st = self.stats([self.merged_child("n%d" % i, 300, NOW - (i + 1) * HOUR) for i in range(6)])
        g = stats.global_stats([("ok", ok), ("bad", bad_st)], NOW, "7")
        self.assertEqual(g["verdict"]["kind"], "bad")
        self.assertEqual(g["verdict"]["title"], "Ça coince")
        self.assertTrue(any(s["label"] == "bad : Délai de fusion" for s in g["verdict"]["items"]))
        self.reset()
        empty = stats.project_stats(self.coord, None, NOW, "7")
        g = stats.global_stats([("vide", empty)], NOW, "7")
        self.assertEqual(g["verdict"]["kind"], "none")
        self.assertEqual(stats.global_stats([], NOW, "7")["verdict"]["kind"], "none")


class TestRound2(Base):
    def test_young_project_average(self):
        ts = [NOW - i * HOUR for i in range(1, 4)]
        kids = [self.merged_child("y%d" % i, 20, t) for i, t in enumerate(ts)]
        st = self.stats(kids, "30")
        self.assertEqual(st["throughput"]["effective_days"], 1)
        self.assertAlmostEqual(st["throughput"]["avg_per_day"], 3.0)
        r = [s for s in st["signals"] if s["key"] == "rhythm"][0]
        self.assertIn("en 1 j", r["text"])

    def test_summary_line_singular(self):
        g = {"per_day": {"columns": [{"n": 2, "today": True}]},
             "verdict": {"kind": "watch", "items": [{"x": 1}]}}
        self.assertIn("1 point à surveiller", stats.summary_line(g))

    def test_resolved_without_file_uses_merge_date(self):
        c = self.merged_child("r", 20, NOW - HOUR)
        st = self.stats([c], "7")
        self.assertEqual(st["throughput"]["resolved"], 1)


class TestDay(Base):
    """Périodes « jour » et « hier », référence, comparatif hier / aujourd'hui."""
    T0 = T("2026-12-06T00:00:00")   # minuit d'aujourd'hui
    Y0 = T("2026-12-05T00:00:00")

    def old(self):
        self.log((T("2026-11-01T10:00:00"), "vieux", "done", ""))

    def merges(self, prefix, hours, day, delay=30):
        return [self.merged_child("%s%d" % (prefix, i), delay, T("2026-12-%02dT%s" % (day, h)))
                for i, h in enumerate(hours)]

    def test_norm(self):
        for p in ("jour", "hier", "7", "30", "tout"):
            self.assertEqual(stats._norm(p), p)
        self.assertEqual(stats._norm(7), "7")
        self.assertEqual(stats._norm(30), "30")
        for p in ("", "x", "Jour ", "1"):
            self.assertEqual(stats._norm(p), "7" if p != "Jour " else "jour")
        self.assertEqual(stats.DAY_PERIODS, ("jour", "hier"))

    def test_windows(self):
        self.assertEqual(stats.windows(NOW, "jour", None),
                         (self.T0, T("2026-12-07T00:00:00"), self.Y0, 1))
        self.assertEqual(stats.windows(NOW, "hier", None),
                         (self.Y0, self.T0, T("2026-12-04T00:00:00"), 1))
        self.assertEqual(stats.same_time_yesterday(NOW), T("2026-12-05T12:00:00"))
        self.assertEqual(stats.same_time_yesterday(T("2026-12-06T19:28:10")), T("2026-12-05T19:28:10"))

    def test_hourly_columns(self):
        self.old()
        kids = self.merges("a", ["01:10:00", "01:50:00", "12:00:00"], 6)
        st = self.stats(kids, "jour")
        pd = st["per_day"]
        self.assertEqual(pd["unit"], "heure")
        self.assertEqual(len(pd["columns"]), 24)
        self.assertEqual(pd["total"], 3)
        self.assertEqual(pd["total"], st["throughput"]["merged"])
        self.assertEqual(pd["max"], 2)
        self.assertEqual(pd["max_start"], T("2026-12-06T01:00:00"))
        c = pd["columns"]
        self.assertTrue(all(x["days"] == 0 for x in c))
        self.assertEqual([i for i, x in enumerate(c) if x["today"]], [12])
        self.assertEqual([i for i, x in enumerate(c) if x["future"]], list(range(13, 24)))
        self.assertEqual(c[12]["n"], 1)
        hier = self.stats(kids, "hier")["per_day"]
        self.assertEqual(len(hier["columns"]), 24)
        self.assertFalse(any(x["today"] or x["future"] for x in hier["columns"]))
        # les autres unités portent aussi `future`
        self.assertTrue(all("future" in x for x in self.stats(kids, "7")["per_day"]["columns"]))

    def test_hourly_dst(self):
        # 29 mars 2026 : 23 heures en Europe ; on ne dépend pas du fuseau, on compare au calcul des bornes
        now = T("2026-03-29T12:00:00")
        start, end, _p, _d = stats.windows(now, "jour", None)
        pd = stats._columns([], start, end, 1, now, hourly=True)
        self.assertEqual(len(pd["columns"]), int(round((end - start) / 3600.0)))

    def test_hourly_dst_paris(self):
        # sous un vrai fuseau : 23 colonnes le 29 mars 2026, 25 le 25 octobre, fin à minuit local du lendemain
        code = (
            "import sys, time; sys.path.insert(0, %r); import stats\n"
            "for d, n, nd in (('2026-03-29', 23, 30), ('2026-10-25', 25, 26), ('2026-12-06', 24, 7)):\n"
            "    now = time.mktime(time.strptime(d + 'T12:00:00', '%%Y-%%m-%%dT%%H:%%M:%%S'))\n"
            "    s, e, _p, _d = stats.windows(now, 'jour', None)\n"
            "    pd = stats._columns([], s, e, 1, now, hourly=True)\n"
            "    lt = time.localtime(e)\n"
            "    assert len(pd['columns']) == n, (d, len(pd['columns']))\n"
            "    assert lt[3:6] == (0, 0, 0) and lt.tm_mday == nd, (d, lt)\n"
            "print('ok')\n" % ROOT)
        env = dict(os.environ, TZ="Europe/Paris")
        out = subprocess.run([sys.executable, "-c", code], env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(out.stdout.strip(), "ok", out.stderr)

    def test_same_time_yesterday_dst_gap(self):
        # lendemain du passage à l'heure d'été : 02:30 n'existait pas hier, on coupe à 03:00 CEST
        code = (
            "import sys, time; sys.path.insert(0, %r); import stats\n"
            "now = time.mktime(time.strptime('2026-03-30T02:30:00', '%%Y-%%m-%%dT%%H:%%M:%%S'))\n"
            "c = stats.same_time_yesterday(now)\n"
            "t = time.localtime(c)\n"
            "assert (t.tm_mday, t.tm_hour, t.tm_min) == (29, 3, 0), t\n"
            "print('ok')\n" % ROOT)
        env = dict(os.environ, TZ="Europe/Paris")
        out = subprocess.run([sys.executable, "-c", code], env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(out.stdout.strip(), "ok", out.stderr)
        self.assertEqual(stats.same_time_yesterday(NOW), T("2026-12-05T12:00:00"))

    def test_evolution_jour(self):
        self.old()
        kids = (self.merges("t", ["08:00:00", "09:00:00", "10:00:00"], 6)
                + self.merges("s", ["09:00:00", "11:00:00"], 5)
                + self.merges("l", ["15:00:00"], 5))
        evo = self.stats(kids, "jour")["throughput"]["evolution"]
        self.assertTrue(evo["available"])
        self.assertEqual((evo["previous"], evo["diff"]), (2, 1))
        self.assertEqual(evo["ref"], "hier à la même heure")
        self.assertAlmostEqual(evo["ratio"], 1.5)
        self.assertIsNone(evo["note"])
        # référence vide : disponible quand même, sans ratio
        self.reset()
        self.old()
        kids = self.merges("t", ["08:00:00"], 6) + self.merges("l", ["15:00:00"], 5)
        evo = self.stats(kids, "jour")["throughput"]["evolution"]
        self.assertTrue(evo["available"])
        self.assertEqual((evo["previous"], evo["diff"]), (0, 1))
        self.assertIsNone(evo["ratio"])
        self.assertIsNone(evo["change"])
        # hier : avant-hier en entier
        self.reset()
        self.old()
        kids = self.merges("y", ["10:00:00", "20:00:00"], 5) + self.merges("b", ["23:00:00"], 4)
        evo = self.stats(kids, "hier")["throughput"]["evolution"]
        self.assertEqual((evo["available"], evo["previous"], evo["diff"], evo["ref"]), (True, 1, 1, "avant-hier"))
        # référence incomplète
        self.reset()
        kids = self.merges("t", ["08:00:00"], 6)
        evo = self.stats(kids, "jour")["throughput"]["evolution"]
        self.assertFalse(evo["available"])
        self.assertEqual(evo["note"], "pas de veille complète")
        self.assertIsNone(evo["diff"])
        evo = self.stats(kids, "hier")["throughput"]["evolution"]
        self.assertEqual(evo["note"], "pas d'avant-veille complète")
        # 7, 30, tout : ref et diff
        self.assertEqual(self.stats(kids, "7")["throughput"]["evolution"]["ref"], "la période précédente")
        self.assertIsNone(self.stats(kids, "tout")["throughput"]["evolution"]["ref"])

    def test_evolution_7_diff(self):
        old = [self.merged_child("o%d" % i, 30, NOW - 20 * DAY - i * HOUR) for i in range(2)]
        now_kids = [self.merged_child("n%d" % i, 30, NOW - (i + 1) * HOUR) for i in range(6)]
        prev = [self.merged_child("p%d" % i, 30, NOW - 10 * DAY - i * HOUR) for i in range(9)]
        evo = self.stats(old + now_kids + prev)["throughput"]["evolution"]
        self.assertEqual((evo["previous"], evo["diff"]), (9, -3))

    def test_estimate_seven_days(self):
        self.old()
        kids = self.merges("t", ["08:00:00"], 6) + [self.merged_child("w%d" % i, 30, NOW - (i + 2) * DAY) for i in range(5)]
        kids += [self.child("o%d" % i, started=NOW - HOUR, group="En cours") for i in range(3)]
        tp = self.stats(kids, "jour")["throughput"]
        self.assertEqual(tp["remaining"], 3)
        # 6 fusions sur 7 jours : 3 / (6 / 7) = 3,5 -> 4 j
        self.assertEqual(tp["estimate_days"], 4)
        self.assertEqual(tp["estimate_text"], "au rythme des 7 derniers jours, environ 4 j pour finir ce qui est ouvert")
        self.assertEqual(self.stats(kids, "hier")["throughput"]["estimate_text"], tp["estimate_text"])
        self.assertTrue(self.stats(kids, "7")["throughput"]["estimate_text"].startswith("à ce rythme"))
        self.reset()
        self.old()
        kids = [self.merged_child("w%d" % i, 30, NOW - (i + 2) * HOUR) for i in range(30)]
        kids.append(self.child("o", started=NOW - HOUR, group="En cours"))
        self.assertEqual(self.stats(kids, "jour")["throughput"]["estimate_text"],
                         "au rythme des 7 derniers jours, moins d'un jour pour finir ce qui est ouvert")

    def test_rhythm_texts(self):
        self.old()
        kids = (self.merges("t", ["08:00:00", "09:00:00"], 6) + self.merges("s", ["09:00:00", "10:00:00", "11:00:00"], 5))
        kids.append(self.child("open", started=NOW - HOUR, group="En cours"))
        st = self.stats(kids, "jour")
        sig = st["signals"][0]
        self.assertEqual(sig["text"], "2 PR fusionnées aujourd'hui (3 hier à la même heure)")
        self.assertEqual(sig["kind"], "ok")
        self.assertNotIn("par jour", sig["text"])
        st = self.stats(kids, "hier")
        self.assertEqual(st["signals"][0]["text"], "3 PR fusionnées hier (0 avant-hier)")
        # moins de la moitié
        self.reset()
        self.old()
        kids = (self.merges("t", ["08:00:00", "09:00:00"], 6)
                + self.merges("s", ["06:00:00", "07:00:00", "08:00:00", "09:00:00", "10:00:00", "11:00:00"], 5))
        sig = self.stats(kids, "jour")["signals"][0]
        self.assertEqual(sig["kind"], "watch")
        self.assertIn("(moins de la moitié d'hier à la même heure)", sig["text"])
        self.reset()
        self.old()
        kids = (self.merges("y", ["08:00:00"], 5) + self.merges("b", ["06:00:00", "07:00:00", "08:00:00", "09:00:00", "10:00:00"], 4))
        sig = self.stats(kids, "hier")["signals"][0]
        self.assertEqual(sig["kind"], "watch")
        self.assertIn("(moins de la moitié d'avant-hier)", sig["text"])
        # 7 j : inchangé
        self.assertIn("par jour", self.stats(kids, "7")["signals"][0]["text"])

    def test_merge_delay_texts(self):
        self.old()
        kids = (self.merges("t", ["08:00:00", "08:10:00", "08:20:00", "08:30:00", "08:40:00"], 6, delay=60)
                + self.merges("s", ["08:00:00", "08:10:00", "08:20:00", "08:30:00", "08:40:00"], 5, delay=20)
                + self.merges("b", ["08:00:00", "08:10:00", "08:20:00", "08:30:00", "08:40:00"], 4, delay=20))
        sig = self.stats(kids, "jour")["signals"][1]
        self.assertEqual(sig["kind"], "watch")
        self.assertIn("plus du double d'hier à la même heure (20 min)", sig["text"])
        # « hier » compare hier à avant-hier : 20 min contre 20 min, rien
        self.assertNotIn("double", self.stats(kids, "hier")["signals"][1]["text"])
        sig = self.stats(kids, "7")["signals"][1]
        self.assertNotIn("double", sig["text"])

    # ---- comparatif

    def project(self):
        """Aujourd'hui avant midi : 3 fusions ; hier avant 12 h : 2 ; hier après : 2."""
        self.old()
        kids = (self.merges("t", ["08:00:00", "09:00:00", "10:00:00"], 6, delay=10)
                + self.merges("s", ["09:30:00", "11:00:00"], 5, delay=40)
                + self.merges("l", ["15:00:00", "20:00:00"], 5, delay=90))
        return kids

    def test_compare_basics(self):
        kids = self.project()
        c = self.stats(kids, "7")["compare"]
        self.assertTrue(c["available"])
        self.assertIsNone(c["note"])
        self.assertEqual(c["cut"], T("2026-12-05T12:00:00"))
        self.assertEqual(c["today_start"], self.T0)
        self.assertEqual(c["yesterday_start"], self.Y0)
        self.assertEqual([r["key"] for r in c["rows"]],
                         ["merged", "resolved", "created", "pr_created", "pr_merge", "e2e", "ci_failed",
                          "merge_refused", "blocked", "stalled", "failed_stopped", "tokens"])
        rows = dict((r["key"], r) for r in c["rows"])
        m = rows["merged"]
        self.assertEqual((m["today"], m["same"], m["yesterday"], m["diff"]), (3, 2, 4, 1))
        self.assertEqual((m["unit"], m["better"]), ("n", "up"))
        # PR -> fusion : 3 aujourd'hui (10 min), 2 avant l'heure (n < 3), 4 hier
        pm = rows["pr_merge"]
        self.assertAlmostEqual(pm["today"], 600)
        self.assertIsNone(pm["same"])
        self.assertIsNone(pm["diff"])
        self.assertEqual(pm["n"], {"today": 3, "same": 2, "yesterday": 4})
        self.assertAlmostEqual(pm["yesterday"], (40 * 60 + 90 * 60) / 2.0)
        self.assertEqual(rows["e2e"]["today"], 3 * HOUR - 0 + 0 - 3 * HOUR + 10 * 60 + 2 * HOUR)
        self.assertEqual(rows["pr_created"]["today"], 3)
        self.assertEqual(rows["created"]["yesterday"], 4)
        s = c["series"]
        self.assertEqual(s["today"], [8 * HOUR, 9 * HOUR, 10 * HOUR])
        self.assertEqual(s["yesterday"], [9.5 * HOUR, 11 * HOUR, 15 * HOUR, 20 * HOUR])
        self.assertEqual(s["now_offset"], 12 * HOUR)
        # indépendant de la période
        self.assertEqual(self.stats(kids, "jour")["compare"]["rows"], c["rows"])
        self.assertEqual(self.stats(kids, "tout")["compare"]["trend"], c["trend"])

    def test_compare_events_and_tokens(self):
        kids = self.project()
        kids[0]["tokens"]["out"] = 1000
        kids[5]["tokens"]["out"] = 400
        self.log((T("2026-12-06T07:00:00"), "x", "ci_failed", "u"), (T("2026-12-06T07:30:00"), "x", "ci_failed", "u"),
                 (T("2026-12-05T07:00:00"), "x", "ci_failed", "u"), (T("2026-12-05T18:00:00"), "x", "ci_failed", "u"),
                 (T("2026-12-06T06:00:00"), "x", "merge_refused", "conflit"),
                 (T("2026-12-05T06:00:00"), "x", "stalled", ""), (T("2026-12-06T06:00:00"), "x", "blocked", ""),
                 (T("2026-12-06T06:10:00"), "x", "failed", ""), (T("2026-12-05T06:10:00"), "x", "stopped", ""),
                 (T("2026-12-05T06:20:00"), "x", "failed", ""))
        rows = dict((r["key"], r) for r in self.stats(kids)["compare"]["rows"])
        self.assertEqual((rows["ci_failed"]["today"], rows["ci_failed"]["same"], rows["ci_failed"]["yesterday"],
                          rows["ci_failed"]["diff"]), (2, 1, 2, 1))
        self.assertEqual(rows["merge_refused"]["today"], 1)
        self.assertEqual((rows["stalled"]["today"], rows["stalled"]["same"]), (0, 1))
        self.assertEqual(rows["blocked"]["today"], 1)
        self.assertEqual((rows["failed_stopped"]["today"], rows["failed_stopped"]["same"], rows["failed_stopped"]["yesterday"]), (1, 2, 2))
        self.assertEqual((rows["tokens"]["today"], rows["tokens"]["same"], rows["tokens"]["yesterday"]), (1000, 0, 400))
        self.assertEqual(rows["tokens"]["unit"], "tokens")

    def test_compare_tokens_unknown_is_none(self):
        self.old()
        kids = self.merges("t", ["08:00:00", "09:00:00"], 6) + self.merges("s", ["09:30:00"], 5)
        for k in kids:
            del k["tokens"]
        rows = dict((r["key"], r) for r in self.stats(kids)["compare"]["rows"])
        t = rows["tokens"]
        self.assertEqual((t["today"], t["same"], t["yesterday"], t["diff"]), (None, None, None, None))
        # une fenêtre sans aucune fusion : 0 ; avec des fusions dont une connue : somme des connues
        self.reset()
        self.old()
        kids = self.merges("t", ["08:00:00", "09:00:00"], 6)
        del kids[0]["tokens"]
        kids[1]["tokens"]["out"] = 700
        rows = dict((r["key"], r) for r in self.stats(kids)["compare"]["rows"])
        self.assertEqual((rows["tokens"]["today"], rows["tokens"]["same"], rows["tokens"]["yesterday"]), (700, 0, 0))

    def test_compare_negative_durations_excluded(self):
        self.old()
        kids = self.merges("t", ["08:00:00", "09:00:00", "10:00:00"], 6, delay=10)
        kids.append(self.child("neg", started=T("2026-12-06T07:00:00"), pr_at=T("2026-12-06T11:00:00"),
                               created=T("2026-12-06T06:00:00")))
        self.log((T("2026-12-06T10:30:00"), "neg", "merged", kids[-1]["pr"]["url"]))
        pm = [r for r in self.stats(kids)["compare"]["rows"] if r["key"] == "pr_merge"][0]
        self.assertEqual(pm["n"]["today"], 3)

    def trend(self, today_h, same_h, y_extra=()):
        self.reset()
        self.old()
        kids = (self.merges("t", today_h, 6) + self.merges("s", same_h, 5) + self.merges("l", list(y_extra), 5))
        return self.stats(kids)["compare"]["trend"]

    def test_compare_trend(self):
        hrs = lambda n: ["%02d:%02d:00" % (1 + i // 6, (i % 6) * 10) for i in range(n)]
        self.assertEqual(self.trend(hrs(24), hrs(19)),
                         {"kind": "up", "text": "En avance sur hier : 24 PR fusionnées, contre 19 à la même heure"})
        self.assertEqual(self.trend(hrs(8), hrs(12))["text"], "En retard sur hier : 8 PR fusionnées, contre 12 à la même heure")
        self.assertEqual(self.trend(hrs(8), hrs(12))["kind"], "down")
        t = self.trend(hrs(12), hrs(11))
        self.assertEqual((t["kind"], t["text"]), ("flat", "Au même rythme qu'hier : 12 PR fusionnées, contre 11 à la même heure"))
        # accords : n < 2 au singulier
        self.assertEqual(self.trend(hrs(1), hrs(5))["text"], "En retard sur hier : 1 PR fusionnée, contre 5 à la même heure")
        self.assertEqual(self.trend(hrs(5), hrs(1))["text"], "En avance sur hier : 5 PR fusionnées, contre 1 à la même heure")
        self.assertEqual(self.trend(hrs(1), hrs(0))["text"], "Au même rythme qu'hier : 1 PR fusionnée, contre 0 à la même heure")
        # rien ni hier ni aujourd'hui
        t = self.trend([], [], ["15:00:00"])
        self.assertEqual((t["kind"], t["text"]), ("none", "Aucune PR fusionnée hier à cette heure-ci ni aujourd'hui"))

    def test_compare_unavailable(self):
        kids = self.merges("t", ["08:00:00"], 6)   # le projet commence aujourd'hui
        c = self.stats(kids)["compare"]
        self.assertFalse(c["available"])
        self.assertEqual(c["note"], "le projet n'existait pas hier")
        self.assertEqual(c["trend"], {"kind": "none", "text": "le projet n'existait pas hier"})
        self.reset()
        self.log((T("2026-12-05T08:00:00"), "x", "done", ""))
        kids = self.merges("t", ["08:00:00"], 6)
        c = self.stats(kids)["compare"]
        self.assertTrue(c["available"])
        self.assertEqual(c["note"], "le projet a démarré hier : la veille n'est pas complète")
        # aucun événement du tout
        self.reset()
        c = self.stats([])["compare"]
        self.assertFalse(c["available"])
        self.assertEqual(c["series"], {"today": [], "yesterday": [], "now_offset": 12 * HOUR})

    def test_compare_global(self):
        a, b = self.coord, None
        kids_a = self.project()
        st_a = self.stats(kids_a, "jour")
        self.reset()
        self.old()
        # 2 fusions aujourd'hui (5 min), 1 hier avant l'heure (100 min), 3 hier avant l'heure (20 min)
        kids_b = (self.merges("u", ["08:00:00", "09:00:00"], 6, delay=5) + self.merges("v", ["09:00:00"], 5, delay=100)
                  + self.merges("w", ["10:00:00", "10:10:00", "10:20:00"], 5, delay=20))
        st_b = self.stats(kids_b, "jour")
        g = stats.global_stats([("a", st_a), ("b", st_b)], NOW, "jour")
        rows = dict((r["key"], r) for r in g["compare"]["rows"])
        self.assertEqual(rows["merged"]["today"], 5)
        self.assertEqual(rows["merged"]["same"], 2 + 4)
        self.assertEqual(rows["merged"]["yesterday"], 4 + 4)
        self.assertEqual(rows["merged"]["diff"], -1)
        # médiane sur les valeurs concaténées : aujourd'hui 10, 10, 10, 5, 5 min -> 10 min (pas la moyenne des médianes)
        self.assertAlmostEqual(rows["pr_merge"]["today"], 600)
        self.assertEqual(rows["pr_merge"]["n"]["today"], 5)
        # même heure hier : a = 40, 40 ; b = 100, 20, 20, 20 -> 6 valeurs, médiane 30 min
        self.assertEqual(rows["pr_merge"]["n"]["same"], 6)
        self.assertAlmostEqual(rows["pr_merge"]["same"], 30 * 60)
        self.assertTrue(g["compare"]["available"])
        self.assertEqual(len(g["compare"]["series"]["today"]), 5)
        self.assertEqual(g["compare"]["trend"]["kind"], "flat" if abs(-1) <= 1 else "down")
        self.assertEqual([p["previous"] for p in g["projects"]], [2, 4])

    def test_summary_line_compare(self):
        kids = self.project()
        st = self.stats(kids)
        g = stats.global_stats([("p", st)], NOW, "7")
        line = stats.summary_line(g)
        self.assertTrue(line.startswith("3 PR fusionnées aujourd'hui, contre 2 hier à la même heure · "), line)
        # hier à la même heure : zéro
        self.reset()
        self.old()
        kids = self.merges("t", ["08:00:00"], 6) + self.merges("l", ["15:00:00"], 5)
        g = stats.global_stats([("p", self.stats(kids))], NOW, "7")
        self.assertTrue(stats.summary_line(g).startswith("1 PR fusionnée aujourd'hui, aucune hier à la même heure · "))
        # non disponible : inchangé
        self.reset()
        g = stats.global_stats([("p", self.stats(self.merges("t", ["08:00:00"], 6)))], NOW, "7")
        self.assertTrue(stats.summary_line(g).startswith("1 PR fusionnée aujourd'hui · "))

    def test_summary_line_compare_jour(self):
        # avec la période "jour", per_day est horaire : « aujourd'hui » vient du comparatif
        kids = self.project()
        g = stats.global_stats([("p", self.stats(kids, "jour"))], NOW, "jour")
        self.assertTrue(stats.summary_line(g).startswith("3 PR fusionnées aujourd'hui, contre 2 hier à la même heure · "),
                        stats.summary_line(g))

    def test_hourly_render(self):
        import ui
        A = lambda t: t.replace("&#x27;", "'").replace("&nbsp;", " ")
        self.old()
        kids = self.project()
        kids.append(self.child("<b>x", started=NOW - HOUR, group="En cours", title="<b>x"))
        kids[-1]["title"] = "<b>x"
        stats._CACHE.clear()
        for p in ("jour", "hier", "7"):
            st = self.stats(kids, p)
            g = stats.global_stats([("p", st)], NOW, p)
            for can_act in (False, True):
                h = ui.stats_project("p", st, can_act, None, p, now=NOW)
                self.assertIn('aria-current="page"', h)
                self.assertNotIn("<b>x", h)
                hg = ui.stats_global(g, {}, can_act, None, p, now=NOW, details={"p": st})
                self.assertNotIn("<b>x", hg)
                if p in ("jour", "hier"):
                    for page in (A(h), A(hg)):
                        self.assertIn("Hier et aujourd'hui", page)
                        self.assertIn("PR fusionnées par heure", page)
                        self.assertIn("Hier, même h.", page)
                        self.assertIn("Écart : aujourd'hui moins hier à la même heure.", page)
                    self.assertIn("Hier, même heure" if p == "jour" else "Avant-hier", A(hg))
                    self.assertIn("3 PR fusionnées, contre 2 à la même heure", h)
                    self.assertIn("L'heure en cours n'est pas finie." if p == "jour" else "Hier, ", A(h))
                else:
                    self.assertNotIn("Hier et aujourd'hui", h)
        h = ui.stats_project("p", self.stats(kids, "jour"), True, None, "jour", now=NOW)
        self.assertIn("+1 par rapport à hier à la même heure", A(h))
        self.assertIn("Aujourd'hui, dimanche 6 déc., jusqu'à 12 h", A(h))
        self.assertIn("de 8 h à 9 h : 1 PR fusionnée", A(h))
        self.assertIn("au plus 1, de 8 h à 9 h", A(h))
        self.assertIn("PR fusionnées depuis minuit : aujourd'hui 3 à 12 h, hier 2 à la même heure et 4 sur la journée", A(h))
        self.assertIn("à 15 h : aujourd'hui –, hier 3", A(h))
        self.assertIn("à 10 h : aujourd'hui 3, hier 1", A(h))
        self.assertIn("+1, mieux", A(h))
        self.assertIn("hier en tout : 4", A(h))
        h = ui.stats_project("p", self.stats(kids, "hier"), False, None, "hier", now=NOW)
        self.assertIn("Hier, samedi 5 déc. :", A(h))
        # projet qui n'existait pas hier : page rendue, note affichée
        self.reset()
        st = self.stats(self.merges("t", ["08:00:00"], 6), "jour")
        h = ui.stats_project("p", st, False, None, "jour", now=NOW)
        self.assertIn("Le projet n'existait pas hier", A(h))

    def test_diff_html_breaks_only_between_words(self):
        import ui
        h = ui.diff_html({"available": True, "diff": 8, "ref": "hier à la même heure"})
        self.assertIn("+8 par rapport à hier à la même heure", h)
        self.assertNotIn("&nbsp;", h)
        self.assertIn("−2 par rapport à avant-hier", ui.diff_html({"available": True, "diff": -2, "ref": "avant-hier"}))
        self.assertIn("autant qu&#x27;hier à la même heure", ui.diff_html({"available": True, "diff": 0, "ref": "hier à la même heure"}))

    def test_trend_none_capitalized_and_plural_zero(self):
        import ui
        self.reset()
        st = self.stats(self.merges("t", ["08:00:00"], 6), "jour")
        h = ui.stats_project("p", st, False, None, "jour", now=NOW)
        self.assertIn("<span>Le projet n&#x27;existait pas hier</span>", h)
        self.assertEqual(ui.plural0(0, "PR fusionnée", "PR fusionnées"), "0 PR fusionnée")
        self.assertEqual(ui.plural0(2, "tâche", "tâches"), "2 tâches")
        self.reset()
        h = ui.period_line(self.stats([], "jour"))
        self.assertIn("0 tâche créée, 0 tâche résolue", h)

    def test_compare_current_hour_and_label_placement(self):
        import ui
        A = lambda t: t.replace("&#x27;", "'").replace("&nbsp;", " ")
        now = T("2026-12-06T19:38:00")
        ts = [8 * HOUR + i * 600 for i in range(15)]
        ys = [8 * HOUR + i * 600 for i in range(17)] + [19 * HOUR + 40 * 60 + 60 * i for i in range(1)] + [21 * HOUR] * 0
        ys = [9 * HOUR + i * 1500 for i in range(10)]
        for tsx, ysx in ((ts, ys), ([x for x in ys], list(ys)), (ts[:15], ys[:3])):
            c = {"now": now, "series": {"today": list(tsx), "yesterday": list(ysx), "now_offset": 19 * HOUR + 38 * 60}}
            svg = A(ui.chart_compare(c))
            # l'heure en cours : valeurs à 19 h 38, pas à 20 h
            self.assertIn("à 19 h 38 : aujourd'hui %d, hier %d" % (len(tsx), len([t for t in ysx if t <= 19 * HOUR + 38 * 60])), svg)
            self.assertNotIn("à 20 h :", svg)
            self.assertIn("<td class=\"num\">–</td>", svg)
            # l'étiquette d'aujourd'hui ne touche ni le point creux ni « hier N »
            m = re.search(r'<circle class="g-creux" cx="([\d.]+)" cy="([\d.]+)"', svg)
            cx, cy = float(m.group(1)), float(m.group(2))
            m = re.search(r'g-fort g-halo" x="([\d.]+)" y="([\d.]+)" text-anchor="(\w+)">(auj\. \d+)<', svg)
            x, y, anchor, txt = float(m.group(1)), float(m.group(2)), m.group(3), m.group(4)
            w = 6.4 * len(txt)
            x0 = x - w if anchor == "end" else x
            self.assertFalse(x0 < cx + 6 and x0 + w > cx - 6 and y - 11 < cy + 6 and y + 4 > cy - 6, (x0, y, cx, cy))

    def test_home_link_points_to_day(self):
        """Le lien Statistiques de l'accueil ouvre la journée quand le résumé parle d'aujourd'hui, dans les deux langues."""
        import ui
        projects = [{"slug": "A", "mode": "auto", "age": 20, "quiet": 60, "data": {"children": []}}]
        for line, day in (("18 PR fusionnées aujourd'hui · on avance bien", True), ("18 PRs merged today", True),
                          ("3 PR fusionnées cette semaine", False)):
            h = ui.index({"tool": False, "accounts": []}, projects, True, [], None, now=time.time(), token="T", stats_line=line)
            self.assertEqual('href="/statistiques?periode=jour"' in h, day, line)
            self.assertIn('href="/statistiques', h)

    def test_compare_gap_format(self):
        import ui
        g = lambda unit, d, better=None: ui.compare_gap({"unit": unit, "diff": d, "better": better})
        self.assertEqual(g("n", 6), "+6")
        self.assertEqual(g("n", -2), "−2")
        self.assertEqual(g("n", 0), "=")
        self.assertEqual(g("n", None), "–")
        self.assertEqual(g("n", 3, "up"), "+3, mieux")
        self.assertEqual(g("n", -3, "up"), "−3, moins bien")
        self.assertEqual(g("n", 3, "down"), "+3, moins bien")
        self.assertEqual(g("n", -3, "down"), "−3, mieux")
        self.assertEqual(g("n", 0, "down"), "=")
        self.assertEqual(g("s", 720, "down"), "+12 min, moins bien")
        self.assertEqual(g("s", -3900, "down"), "−1 h 05, mieux")
        self.assertEqual(g("tokens", 120000), "+120 k")
        self.assertEqual(g("tokens", -500), "−500")


class TestSources(unittest.TestCase):
    def test_19_no_markers(self):
        with open(os.path.join(ROOT, "stats.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertNotIn("@@", src)
        self.assertFalse([l for l in src.splitlines() if l.strip() == "__END__"])
        self.assertFalse(re.search(r"^\s*(import|from)\s+(front|ui)\b", src, re.M))

    def test_18_render(self):
        try:
            import ui
        except ImportError:
            self.skipTest("ui indisponible")
        if not hasattr(ui, "stats_project"):
            self.skipTest("ui.stats_project pas encore écrit")
        with tempfile.TemporaryDirectory() as coord:
            os.makedirs(os.path.join(coord, "children"))
            empty = stats.project_stats(coord, None, NOW, "7")
            html = ui.stats_project("p", empty, False, [], "7", now=NOW)
            self.assertIn("Statistiques", html)
            self.assertIn("aria-current", html)
            name = "<b>x"
            folder = os.path.join(coord, "children", name)
            os.makedirs(folder)
            url = URL % ("app", 1)
            t0 = NOW - 3 * HOUR
            with open(os.path.join(coord, "events.log"), "w") as f:
                f.write(json.dumps({"t": time.strftime(FMT, time.localtime(t0 + HOUR)), "child": name,
                                    "event": "merged", "detail": url}) + "\n")
            child = {"name": name, "title": "<b>x", "group": "Résolu", "tokens": {"in": 1, "out": 5000},
                     "startedAt": t0 * 1000, "pr": {"url": url, "state": "MERGED", "created": t0 + 600}}
            st = stats.project_stats(coord, {"children": [child]}, NOW, "7")
            self.assertTrue(st["longest"] and st["greediest"])
            html = ui.stats_project("p", st, True, [], "7", now=NOW)
            self.assertIn("Statistiques", html)
            self.assertIn("aria-current", html)
            self.assertIn("&lt;b&gt;x", html)
            self.assertNotIn("<b>x", html)

    def test_18b_render_more(self):
        import ui
        with tempfile.TemporaryDirectory() as coord:
            os.makedirs(os.path.join(coord, "children"))
            st = stats.project_stats(coord, {"children": [{"name": "<i>z</i>", "title": "<i>z</i>"}]}, NOW, "30")
            for can_act in (False, True):
                h = ui.stats_project("p", st, can_act, None, "30", now=NOW)
                self.assertIn('aria-current="page">30 j', h)
                self.assertNotIn("<i>z</i>", h)
            g = stats.global_stats([("p", st)], NOW, "7")
            h = ui.stats_global(g, {}, False, None, "7", now=NOW, details={"p": st})
            self.assertIn("Statistiques", h)
            self.assertEqual(ui.lapse(113 * 60), "1 h 53")
            self.assertEqual(ui.lapse(11 * 3600), "11 h")
            self.assertEqual(ui.lapse(100800), "1 j 4 h")
            self.assertEqual(ui.money(120.05), "120,05 $")
            for sec in (0, 59, 276, 3599, 6780, 39600, 100800, 400000):
                self.assertEqual(stats._lapse(sec), ui.lapse(sec))
            self.assertEqual(stats._lapse(276), "5 min")


class TestCopies(unittest.TestCase):
    def test_copies_identical(self):
        """front.py, ui.py et stats.py sont identiques à leur copie dans install-coordinator.sh."""
        lines = open(os.path.join(ROOT, "install-coordinator.sh"), encoding="utf-8").read().split("\n")
        for name in ("front.py", "ui.py", "stats.py"):
            head = "tool \"$FRONT_BIN_DIR/%s\" <<'__END__'" % name
            self.assertEqual(lines.count(head), 1, name)
            i = lines.index(head)
            body = "\n".join(lines[i + 1:lines.index("__END__", i + 1)]) + "\n"
            disk = open(os.path.join(ROOT, name), encoding="utf-8").read()
            self.assertTrue(body == disk, "%s : la copie de install-coordinator.sh diffère" % name)


if __name__ == "__main__":
    unittest.main()
