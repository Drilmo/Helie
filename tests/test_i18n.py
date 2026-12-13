"""La langue d'Helie : le module i18n, le catalogue français (locales/fr.json), et les programmes déjà passés à
l'anglais (DONE), qui ne doivent garder aucun texte français ni aucune traduction manquante."""
import datetime
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

os.environ["HELIE_LANG"] = "fr"

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import i18n  # noqa: E402
import i18n_check  # noqa: E402
import planning  # noqa: E402

# Les programmes entièrement traduits ; chaque étape de la traduction en ajoute.
DONE = ["planning.py", "i18n.py", "front.py", "stats.py", "memfile.py", "customview.py", "kb", "planmcp.py", "accounts.py",
        "autoswitch.py", "codestats.py", "webpush.py", "ui.py", "install-coordinator.sh", "front.sh"]


class Catalog(unittest.TestCase):
    def test_catalog_is_valid_sorted_json(self):
        text = open(os.path.join(ROOT, "locales", "fr.json"), encoding="utf-8").read()
        data = json.loads(text)
        self.assertEqual(list(data), sorted(data))
        self.assertTrue(all(isinstance(v, str) and v.strip() for v in data.values()))

    def test_every_language_catalog_is_complete(self):
        fr = json.loads(open(os.path.join(ROOT, "locales", "fr.json"), encoding="utf-8").read())
        for code in i18n.LANGS:
            if code == "en":
                continue
            text = open(os.path.join(ROOT, "locales", "%s.json" % code), encoding="utf-8").read()
            data = json.loads(text)
            self.assertEqual(list(data), sorted(data), code)
            self.assertEqual(set(data), set(fr), code)
            self.assertTrue(all(isinstance(v, str) and v.strip() for v in data.values()), code)
            for key, value in data.items():
                self.assertEqual(i18n_check.problems(key, value), [], "%s: %r" % (code, key))
            report = i18n_check.check([os.path.join(ROOT, f) for f in DONE], data)
            for path, r in report.items():
                self.assertEqual(r["missing"], [], "%s/%s" % (code, os.path.basename(path)))
                self.assertEqual(r["bad"], [], "%s/%s" % (code, os.path.basename(path)))

    def test_done_programs_are_fully_translated(self):
        report = i18n_check.check([os.path.join(ROOT, f) for f in DONE], i18n_check.load_catalog())
        for path, r in report.items():
            name = os.path.basename(path)
            self.assertEqual(r["missing"], [], "%s : textes sans traduction" % name)
            self.assertEqual(r["bad"], [], "%s : placeholders ou balises perdus" % name)
            self.assertEqual([t for t, _l in r["loose"]], [], "%s : texte français resté dans le code" % name)
            self.assertEqual(r["warns"], [], "%s : avertissements" % name)


class Language(unittest.TestCase):
    def test_env_wins_and_override_for_tests(self):
        self.assertEqual(i18n.lang(), "fr")
        with i18n.override("en"):
            self.assertEqual(i18n.lang(), "en")
        self.assertEqual(i18n.lang(), "fr")

    def test_lang_file_when_no_env(self):
        import tempfile
        d = tempfile.mkdtemp()
        old = dict(os.environ)
        try:
            os.environ.pop("HELIE_LANG")
            os.environ["HELIE_DATA"] = d
            i18n._state["lang"] = None
            i18n.set_lang("en")
            self.assertEqual(open(os.path.join(d, "lang")).read().strip(), "en")
            i18n._state["lang"] = None
            self.assertEqual(i18n.lang(), "en")
        finally:
            os.environ.clear()
            os.environ.update(old)
            i18n._state["lang"] = None
        self.assertEqual(i18n.lang(), "fr")

    def test_untranslated_text_falls_back_to_english(self):
        self.assertEqual(i18n._("Text without translation"), "Text without translation")
        self.assertEqual(i18n._("never"), "jamais")
        with i18n.override("en"):
            self.assertEqual(i18n._("never"), "never")


class Formats(unittest.TestCase):
    def test_numbers(self):
        self.assertEqual((i18n.thousands(926069), i18n.decimal(3.25, 1), i18n.percent(32), i18n.money(120.05)),
                         ("926 069", "3,2", "32 %", "120,05 $"))
        with i18n.override("en"):
            self.assertEqual((i18n.thousands(926069), i18n.decimal(3.25, 1), i18n.percent(32), i18n.money(120.05)),
                             ("926,069", "3.2", "32%", "$120.05"))

    def test_dates_and_clock(self):
        d = datetime.datetime(2026, 12, 1, 9, 4)
        self.assertEqual((i18n.date_text(d, weekday=True, year=True), i18n.clock(9, 4), i18n.clock(9, 0)),
                         ("mardi 1er décembre 2026", "9 h 04", "9 h"))
        with i18n.override("en"):
            self.assertEqual((i18n.date_text(d, weekday=True, year=True), i18n.clock(9, 4), i18n.clock(9, 0),
                              i18n.date_text(d, short=True)),
                             ("Tuesday, December 1, 2026", "9:04", "9:00", "Dec 1"))

    def test_spanish_numbers_dates_and_plurals(self):
        d = datetime.datetime(2026, 12, 1, 9, 4)
        with i18n.override("es"):
            self.assertEqual(i18n.lang(), "es")
            self.assertEqual(i18n._("Projects"), "Proyectos")
            self.assertEqual((i18n.thousands(926069), i18n.decimal(3.25, 1), i18n.percent(32), i18n.money(120.05)),
                             ("926.069", "3,2", "32 %", "120,05 $"))
            self.assertEqual((i18n.date_text(d, weekday=True, year=True), i18n.clock(9, 4), i18n.clock(9, 0),
                              i18n.date_text(d, short=True), i18n.day_unit()),
                             ("martes 1 de diciembre de 2026", "9:04", "9:00", "1 de dic.", "d"))
            self.assertEqual(i18n.form(1, "never", "every hour"), "nunca")
            self.assertEqual(i18n.form(0, "never", "every hour"), "cada hora")
            self.assertEqual(i18n.day_name(2), "miércoles")
            self.assertEqual(i18n.month_name(9), "septiembre")

    def test_plural_forms(self):
        # en français, zero_one met 0 au singulier ; en anglais, seul 1 l'est
        self.assertEqual(i18n.form(0, "never", "every hour", zero_one=True), "jamais")
        self.assertEqual(i18n.form(0, "never", "every hour"), "toutes les heures")
        with i18n.override("en"):
            self.assertEqual(i18n.form(0, "never", "every hour", zero_one=True), "every hour")
            self.assertEqual(i18n.form(1, "never", "every hour"), "never")


class Planning(unittest.TestCase):
    def test_describe_in_both_languages(self):
        week = {"every": "week", "weekday": 0, "hour": 9, "minute": 0}
        self.assertEqual(planning.describe(week), "chaque lundi à 9 h")
        with i18n.override("en"):
            self.assertEqual(planning.describe(week), "every Monday at 9:00")
            self.assertEqual(planning.describe({"every": "hours", "hours": 6}), "every 6 hours")
        with i18n.override("es"):
            self.assertEqual(planning.describe(week), "cada lunes en 9:00")

    def test_spanish_command_words(self):
        d = tempfile.mkdtemp()
        with i18n.override("es"):
            self.assertEqual(planning.main(["--dir", d, "add", "semana", "miércoles", "09:00", "Informe"]), 0)
            tasks = planning.load(d)
            self.assertEqual(len(tasks), 1)
            self.assertEqual(tasks[0]["weekday"], 2)
            self.assertEqual(planning.describe(tasks[0]), "cada miércoles en 9:00")


def _clean_env(**extra):
    """Un environnement sans réglage d'Helie hérité (ce module impose HELIE_LANG=fr)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("HELIE_", "ORBITE_", "I18N_", "FRONT_"))}
    env.update(extra)
    return env


class DataFolder(unittest.TestCase):
    """Un dossier de données autre que le défaut (HELIE_DATA à l'installation) : sa langue gagne tout ce que le projet
    lance, et front.sh parle la langue d'Helie."""

    def test_mirror_identical(self):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "mirror.py"), "check", ROOT],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("i18n.sh ", r.stdout)

    def test_i18n_sh_exports_the_project_folder(self):
        home = tempfile.mkdtemp(prefix="helie-i18n-")
        sh = os.path.join(ROOT, "i18n.sh")
        script = '. "%s"; printf "%%s|%%s" "${HELIE_DATA:-}" "$I18N_LANG"' % sh
        for front, given, want in (("/tmp/helie-autre", "", "/tmp/helie-autre"),
                                   (home + "/.claude-coord/_front", "", ""),
                                   ("/tmp/helie-autre", "/tmp/donnee", "/tmp/donnee")):
            env = _clean_env(HOME=home, FRONT_DIR=front, HELIE_LANG="en")
            if given:
                env["HELIE_DATA"] = given
            out = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True).stdout
            self.assertEqual(out, "%s|en" % want)

    def test_front_sh_speaks_helie_language(self):
        home = tempfile.mkdtemp(prefix="helie-front-")
        data = os.path.join(home, "donnees")
        os.makedirs(data)
        with open(os.path.join(data, "config.env"), "w") as f:
            f.write("FRONT_PORT='abc'\nFRONT_TAILSCALE='off'\n")
        for code, want in (("fr", "FRONT_PORT et FRONT_TS_PORT doivent être des nombres."),
                           ("en", "FRONT_PORT and FRONT_TS_PORT must be numbers."),
                           ("es", "FRONT_PORT y FRONT_TS_PORT deben ser números.")):
            with open(os.path.join(data, "lang"), "w") as f:
                f.write(code + "\n")
            r = subprocess.run(["bash", os.path.join(ROOT, "front.sh"), "status"], capture_output=True, text=True,
                               env=_clean_env(HOME=home, HELIE_DATA=data, PATH=os.environ["PATH"]))
            self.assertEqual((r.returncode, r.stderr.strip()), (1, want))

    def test_i18n_sh_looks_up_spanish(self):
        sh = os.path.join(ROOT, "i18n.sh")
        script = '. "%s"; t "Add a project"' % sh
        env = _clean_env(HELIE_LANG="es", KB_BIN=os.path.join(ROOT, "kb"))
        out = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True)
        self.assertEqual(out.stdout.strip(), "Agregar un proyecto")

    def test_session_context_knows_spanish(self):
        head = "tool coord/%s <<'__END__'"
        lines = open(os.path.join(ROOT, "install-coordinator.sh"), encoding="utf-8").read().split("\n")
        i = lines.index(head % "session-context.py")
        ns = {"__name__": "coord_test"}
        exec(compile("\n".join(lines[i + 1:lines.index("__END__", i + 1)]), "session-context.py", "exec"), ns)
        self.assertEqual(ns["LANG_NAMES"]["es"], "Spanish")
        with mock.patch.dict(os.environ, {"HELIE_LANG": "es"}, clear=False):
            self.assertEqual(ns["lang_code"]({}), "es")
        text = "\n".join(lines)
        self.assertIn('[ "$HELIE_LANG" != "es" ]', text)
        self.assertIn("Eres el coordinador del proyecto.", text)

    def test_coord_python_takes_the_project_folder(self):
        head = "tool coord/%s <<'__END__'"
        lines = open(os.path.join(ROOT, "install-coordinator.sh"), encoding="utf-8").read().split("\n")
        other = tempfile.mkdtemp(prefix="helie-data-")
        for name in ("overview.py", "session-context.py"):
            i = lines.index(head % name)
            ns = {"__name__": "coord_test"}
            exec(compile("\n".join(lines[i + 1:lines.index("__END__", i + 1)]), name, "exec"), ns)
            for front, given, want in ((other, None, other), (os.path.expanduser("~/.claude-coord/_front"), None, None),
                                       (other, "/tmp/donnee", "/tmp/donnee")):
                env = {k: v for k, v in os.environ.items() if k not in ("HELIE_DATA", "ORBITE_DATA")}
                if given:
                    env["HELIE_DATA"] = given
                with mock.patch.dict(os.environ, env, clear=True):
                    ns["use_i18n"]({"FRONT_DIR": front, "KB_BIN": os.path.join(ROOT, "kb")})
                    self.assertEqual(os.environ.get("HELIE_DATA"), want, name)


if __name__ == "__main__":
    unittest.main()


class Script(unittest.TestCase):
    """Les textes du JavaScript des pages : tx('English') dans ui.SCRIPT, traduits par le catalogue que page() pose."""

    def test_catalog_follows_language(self):
        import ui
        keep = ui.JS_TEXTS
        try:
            ui.JS_TEXTS = ["no detail", "not in the catalog"]
            with i18n.override("fr"):
                self.assertEqual(json.loads(ui.js_catalog()), {"no detail": "aucun détail"})
            with i18n.override("en"):
                self.assertEqual(ui.js_catalog(), "{}")
        finally:
            ui.JS_TEXTS = keep

    def test_page_carries_catalog_before_script(self):
        import ui
        with i18n.override("fr"):
            html = ui.page("t", "<p>x</p>")
        self.assertIn("<script>var HELIE_T={", html)
        self.assertIn("function tx(s)", html)

    def test_checker_reads_script_texts(self):
        import ast
        src = 'X = """\nfunction f(){var a=1; show(tx(\'Sending…\')); say(\'Le message est parti.\'); /* l\'envoi */}\n"""\n'
        tree = ast.parse(src)
        blocks = i18n_check.code_blocks(tree)
        self.assertEqual(blocks, [])  # trop court pour un bloc de code
        src = src.replace("function f(){", "function f(){" + "var pad=0;" * 60)
        path = os.path.join(os.path.dirname(__file__), "_i18n_sample.py")
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(src)
            keys, loose, warns = i18n_check.scan(path)
        finally:
            os.remove(path)
        self.assertEqual([k for k, __ in keys], ["Sending…"])
        self.assertEqual([t for t, __ in loose], ["Le message est parti."])


class Source(unittest.TestCase):
    def test_no_invalid_escape(self):
        """Un « \\s » ou « \\u0300 » écrit pour le JavaScript dans une chaîne Python non brute : Python l'interprète (ou
        avertit, puis refusera). Chaque programme se compile sans avertissement."""
        import warnings
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for name in ("ui.py", "front.py", "stats.py", "memfile.py", "customview.py", "kb", "planmcp.py", "accounts.py",
                     "autoswitch.py", "codestats.py", "webpush.py", "planning.py", "i18n.py"):
            with open(os.path.join(root, name), encoding="utf-8") as f:
                src = f.read()
            with warnings.catch_warnings():
                warnings.simplefilter("error")
                compile(src, name, "exec")


class Units(unittest.TestCase):
    def tearDown(self):
        i18n.set_lang(self.before, persist=False)

    def setUp(self):
        self.before = i18n.lang()

    def test_durations_and_capitals(self):
        """« 1 h 53 » en français, « 1 h 53 min » en anglais ; une capitale en tête sans changer le reste (« December »)."""
        import ui
        i18n.set_lang("fr", persist=False)
        self.assertEqual(ui.lapse(113 * 60), "1 h 53")
        self.assertEqual(i18n.upper_first("samedi 12 décembre"), "Samedi 12 décembre")
        i18n.set_lang("en", persist=False)
        self.assertEqual(ui.lapse(113 * 60), "1 h 53 min")
        self.assertEqual(ui.lapse(3 * 3600), "3 h")
        self.assertEqual(i18n.upper_first("every Monday at 9:00"), "Every Monday at 9:00")
        self.assertEqual(i18n.upper_first(""), "")


class Display(unittest.TestCase):
    def setUp(self):
        self.before = i18n.lang()

    def tearDown(self):
        i18n.set_lang(self.before, persist=False)

    def test_proper_names_and_percent(self):
        """Un nom propre dans un menu n'est pas traduit (« Projects » reste « Projects ») ; les parts suivent la langue."""
        import ui
        i18n.set_lang("fr", persist=False)
        self.assertIn(">Projects<", ui.choice("proprietaire", "x", [("Projects", "Projects")], "", translate=False))
        self.assertIn(">Projets<", ui.choice("x", "x", [("p", "Projects")], ""))
        self.assertEqual((ui.share_text(0.45), ui.share_text(0.001)), ("45 %", "< 1 %"))
        self.assertEqual(json.loads(ui.manifest())["lang"], "fr")
        i18n.set_lang("en", persist=False)
        self.assertEqual((ui.share_text(0.45), ui.share_text(0.001)), ("45%", "< 1%"))
        self.assertEqual(json.loads(ui.manifest())["lang"], "en")
