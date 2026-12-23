"""L'accueil, refait pour se lire d'un coup d'œil : trois blocs (ce qui t'attend, les projets, les comptes), chacun
dans un panneau à rangées. Ces tests tiennent sa structure, ses états rares et ce qu'il ne doit jamais perdre
(échappement, actions réservées à qui peut agir, reconnexion en vue)."""
import html
import os

os.environ["HELIE_LANG"] = "fr"  # ces tests lisent le français ; test_i18n vérifie l'anglais
import re
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import ui  # noqa: E402

NOW = time.time()
DAY = 86400


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t))


def plain(h):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h)))


def account(number, pct, active=False, label=None, **kw):
    a = {"number": number, "label": label or "compte%d" % number, "active": active, "weekPct": pct,
         "weekResetsAt": iso(NOW + 3 * DAY)}
    a.update(kw)
    return a


def child(name, group, title=None, wait=""):
    return {"name": name, "group": group, "title": title or name, "activeAt": iso(NOW - 600), "waitingFor": wait}


ACC = {"tool": True, "accounts": [account(1, 40, True, "perso", fivePct=12, plan="Max"), account(2, 97, label="pro")]}
PROJECTS = [
    {"slug": "Alpha", "mode": "bypassPermissions", "age": 10, "quiet": 30,
     "data": {"children": [child("a", "En attente de toi", "Une question"), child("b", "En cours")]}},
    {"slug": "beta", "mode": "auto", "age": 4000, "quiet": 9000, "data": {"paused": True, "children": [child("c", "Résolu")]}},
]
LAUNCH = {"mode": "auto", "threshold": 90, "can_launch": 3, "switch_to": None}


def home(acc=ACC, projects=PROJECTS, can_act=True, banners=(), **kw):
    kw.setdefault("launch", LAUNCH)
    return ui.index(acc, projects, can_act, list(banners), None, now=NOW, token="T" if can_act else "", **kw)


class Structure(unittest.TestCase):
    def test_three_blocks_in_panels(self):
        h = home(notify={"on": True, "to": "x"})
        for sid, title in (("projets", "Projets"), ("comptes", "Comptes"), ("notifications", "Notifications")):
            self.assertRegex(h, r'<section class="bloc" id="%s"><h2 class="bloc-titre">%s</h2>' % (sid, title))
        self.assertLess(h.index('id="projets"'), h.index('id="comptes"'))
        self.assertGreaterEqual(h.count('class="panneau'), 4)
        self.assertIn('class="etat-du-moment accueil-tete"', h)

    def test_waiting_first_in_amber_panel(self):
        h = home()
        self.assertIn('<ul class="panneau urgent">', h)
        self.assertLess(h.index("panneau urgent"), h.index('id="projets"'))
        self.assertIn('href="/p/Alpha/c/a"', h)                         # s'ouvre d'ici, en un toucher
        viewer = home(can_act=False)
        self.assertIn('href="/p/Alpha/"', viewer)
        self.assertNotIn('href="/p/Alpha/c/a"', viewer)

    def test_nothing_waiting_no_urgent_panel(self):
        h = home(projects=[PROJECTS[1]])
        self.assertNotIn("panneau urgent", h)

    def test_banners_tinted_by_kind(self):
        h = home(banners=[("ok", "Fait.", ""), ("bad", "Raté.", "détail"), ("run", "En cours…", ""), ("x", "Autre.", "")])
        for tint in ("a-ok", "a-bad", "a-run", "a-autre"):
            self.assertIn('class="panneau annonce %s"' % tint, h)

    def test_headline_keeps_number_with_noun(self):
        h = home()
        self.assertIn("1&nbsp;enfant attend ta réponse.", h)

    def test_reload_waits_for_an_open_account(self):
        self.assertIn("details:not([data-k])", ui.SCRIPT)
        self.assertIn("deplie<120000", ui.SCRIPT)


class Projects(unittest.TestCase):
    def test_row(self):
        h = home()
        row = re.search(r'<li data-nom="alpha">.*?</li>', h).group(0)
        self.assertIn('class="ligne va" href="/p/Alpha/"', row)
        self.assertIn('class="ligne-titre fort">Alpha<', row)
        self.assertIn('<span class="etiquette c-rouge">mode sans garde-fou</span>', row)
        self.assertNotIn("pastille", row)                                 # plus de pastilles pleines sur l'accueil
        self.assertNotIn("coude", row)
        self.assertIn('<span class="c-ambre">1 en attente de toi</span>', row)
        beta = re.search(r'<li data-nom="beta">.*?</li>', h).group(0)
        self.assertIn('<span class="etiquette c-ambre">en pause</span>', beta)
        self.assertIn("suivi arrêté depuis", beta)
        self.assertIn('<span class="etiquette ">mode automatique</span>', beta)

    def test_search_filters(self):
        h = home(query="bet")
        self.assertIn('<li data-nom="alpha" hidden>', h)
        self.assertIn('<li data-nom="beta">', h)
        self.assertIn('id="q-vide" hidden', h)
        none = home(query="zzz")
        self.assertRegex(none, r'id="q-vide">Aucun projet ne porte ce nom')
        self.assertNotIn('id="q"', home(projects=PROJECTS[:1]))          # un seul projet : pas de recherche

    def test_stats_line_whole(self):
        h = home(stats_line="7 PR fusionnées aujourd'hui, contre 11 hier à la même heure")
        self.assertIn('href="/statistiques?periode=jour"', h)
        self.assertIn('<span class="ligne-statut libre">7 PR fusionnées aujourd&#x27;hui, contre 11 hier à la même heure</span>', h)
        self.assertNotIn("Statistiques", home(projects=[]))

    def test_waiting_coordinators_come_first(self):
        self.assertIn("2&nbsp;sessions attendent ta réponse.", home(projects=[dict(PROJECTS[0], coordinator="answer"), PROJECTS[1]]))
        many = [dict(PROJECTS[0], slug="p%d" % n, coordinator="answer") for n in range(3)]
        h = home(projects=many)
        rows = re.search(r'<ul class="panneau urgent">(.*?)</ul>', h).group(1)
        self.assertEqual(re.findall(r'<a [^>]*href="([^"]+)"', rows), ["/p/p0/coordinateur", "/p/p1/coordinateur", "/p/p2/coordinateur", "/p/p0/c/a"])
        self.assertIn('href="/p/p0/"', home(projects=many, can_act=False))  # le fil du coordinateur n'est montré qu'à toi
        self.assertNotIn("/coordinateur", home(projects=many, can_act=False))

    def test_broken_coordinators(self):
        kidless = dict(PROJECTS[0], data={"children": []})
        one = home(projects=[dict(kidless, coordinator="failed")])
        self.assertIn("1&nbsp;coordinateur s&#x27;est arrêté sur une erreur.", one)
        self.assertIn(", arrêté sur une erreur</span>", re.search(r'<ul class="panneau urgent">(.*?)</ul>', one).group(1))
        self.assertIn('<span class="c-ambre">coordinateur arrêté sur une erreur</span>', one)
        self.assertNotIn("attend ta réponse", one)
        two = [dict(kidless, slug="p%d" % n, coordinator="failed") for n in range(2)]
        self.assertIn("2&nbsp;coordinateurs se sont arrêtés sur une erreur.", home(projects=two))
        self.assertIn("2&nbsp;coordinateurs attendent ta réponse.", home(projects=[two[0], dict(two[1], coordinator="answer")]))

    def test_expired_account_explains_a_broken_coordinator(self):
        gone = {"tool": True, "accounts": [{"number": 1, "label": "a", "active": True, "status": "relogin_required"}]}
        kidless = dict(PROJECTS[0], data={"children": []})
        for waits, said in (("failed", True), ("answer", False)):  # relancé sans compte, il échouerait encore
            h = home(acc=gone, projects=[dict(kidless, coordinator=waits)])
            self.assertEqual("<h1>Le compte actif doit être reconnecté.</h1>" in h, said, waits)
            self.assertIn("/coordinateur", h)

    def test_escaped(self):
        bad = [{"slug": "<b>x</b>", "mode": "<i>m</i>", "age": 0, "quiet": 5,
                "data": {"children": [child("<s>", "En attente de toi", "<script>t</script>")]}}]
        h = home(projects=bad)
        for raw in ("<b>x</b>", "<i>m</i>", "<script>t</script>"):
            self.assertNotIn(raw, h)

    def test_empty(self):
        self.assertIn("Aucun projet pour l'instant.", plain(home(projects=[])))
        self.assertIn("install-coordinator.sh", home(projects=[], can_act=False))


class Accounts(unittest.TestCase):
    def test_active_meter(self):
        h = home()
        block = re.search(r'<li class="compte-actif">.*?</li>', h, re.S).group(0)
        self.assertIn('<h3 class="ca-nom">perso</h3><span class="pastille">actif · Max</span>', block)
        self.assertIn('<span class="ca-pct c-calme">40&nbsp;%</span>', block)
        self.assertIn("jauge-grande", block)
        t = plain(block)
        self.assertIn("Fenêtre de 5 h 12 % utilisés", t)
        self.assertIn("Lancements encore 3 enfants seuil 90 %, automatique", t)
        self.assertIn("Réinitialisation", t)
        self.assertIn('href="/accounts/rename?n=1"', block)

    def test_reset_never_split_inside_the_clock(self):
        t = NOW + 3 * DAY
        when = ui.reset_when(t)
        self.assertIn(ui.nb(ui.clock(t)), when)
        self.assertNotIn(" " + ui.clock(t).split(" ")[-1], when.split(" à ")[-1])

    def test_other_account_folds_its_actions(self):
        h = home()
        other = re.search(r'<li><details class="compte">.*?</details></li>', h, re.S).group(0)
        self.assertIn('<summary class="ligne va">', other)
        self.assertIn('<span class="ligne-age pct c-rouge" title="de la limite de la semaine">97&nbsp;%'
                      '<span class="lecteur"> de la limite de la semaine</span></span>', other)
        for href in ("/switch?account=2", "/accounts/rename?n=2", "/accounts/remove?n=2"):
            self.assertIn(href, other)

    def test_plan_of_other_accounts(self):
        acc = {"tool": True, "accounts": [account(1, 40, True), account(2, 10, plan="Pro <x>")]}
        h = home(acc=acc)
        self.assertIn("Pro &lt;x&gt; · Réinitialisation", h)

    def test_tags_keep_their_colour(self):
        self.assertNotIn(".etiquette.c-rouge,.etiquette.c-ambre{color:var(--texte-2)}", ui.CSS)
        self.assertIn(".panneau>li:not([hidden])~li:not([hidden])::before", ui.CSS)   # pas de filet au-dessus du 1er visible

    def test_viewer_sees_no_actions(self):
        h = home(can_act=False)
        self.assertNotIn("<details", h)
        for href in ("/switch?account=", "/accounts/rename", "/accounts/remove", "/accounts/add", "/statistiques#marge"):
            self.assertNotIn(href, h)
        self.assertIn("Changer ou ajouter un compte se fait depuis cet ordinateur", h)

    def test_relogin_stays_in_view(self):
        acc = {"tool": True, "accounts": [account(1, 40, True), account(2, 10, status="relogin_required")]}
        h = home(acc=acc)
        row = re.search(r'<li><div class="ligne">.*?</li>', h, re.S).group(0)
        self.assertNotIn("<details", row)
        self.assertIn('action="/accounts/login/start"', row)
        self.assertIn("Connexion expirée", row)
        viewer = home(acc=acc, can_act=False)
        self.assertIn('<p class="relogin-note">La reconnexion se fait depuis cet ordinateur', viewer)

    def test_active_relogin(self):
        acc = {"tool": True, "accounts": [account(1, 40, True, status="relogin_required")]}
        self.assertIn("2&nbsp;choses t&#x27;attendent.", home(acc=acc))  # l'enfant et le compte : le nombre de la colonne
        h = home(acc=acc, projects=PROJECTS[1:])
        self.assertIn("Le compte actif doit être reconnecté.", h)
        self.assertIn('href="#comptes"', h)
        block = re.search(r'<li class="compte-actif">.*?</li>', h, re.S).group(0)
        self.assertIn('action="/accounts/login/start"', block)
        self.assertNotIn("Lancements", block)                            # pas de lancements sur un compte à reconnecter
        self.assertNotIn("Régler le seuil", block)

    def test_states_without_figures(self):
        acc = {"tool": True, "accounts": [account(1, None, True), account(2, None)]}
        t = plain(home(acc=acc))
        self.assertEqual(t.count("Pas encore de mesure de la semaine."), 2)
        self.assertIn("uv tool install claude-swap", home(acc={"tool": False}))
        self.assertIn("La liste des comptes ne répond pas.", home(acc={"tool": True, "error": "x", "accounts": []}))

    def test_labels_escaped(self):
        acc = {"tool": True, "accounts": [account(1, 40, True, "<b>a</b>", plan="<i>p</i>"), account(2, 5, label="<u>b</u>")]}
        h = home(acc=acc)
        for raw in ("<b>a</b>", "<i>p</i>", "<u>b</u>"):
            self.assertNotIn(raw, h)

    def test_state_colour_wins_over_grey(self):
        self.assertIn(".ligne-age.c-ambre{color:var(--ambre)}", ui.CSS)
        h = home(auto={"on": True, "running": False})
        self.assertRegex(h, r'<span class="ligne-age c-ambre">arrêtée</span>')

    def test_notifications_row(self):
        self.assertIn("activées", plain(home(notify={"on": True, "to": "x"})))
        self.assertIn("à régler", plain(home(notify=None)))
        self.assertNotIn('id="notifications"', home(can_act=False))


if __name__ == "__main__":
    unittest.main()


class Sidebar(unittest.TestCase):
    """La colonne de gauche (grand écran) : la recherche de projets n'y est que s'il y a plusieurs projets ; chaque
    projet porte son nom simplifié (sans majuscules ni accents) pour le filtre de la page."""

    def glob(self, slugs):
        return {"waiting": 0, "projects": [{"slug": s, "counts": {}, "waiting": 0} for s in slugs]}

    def test_search_with_several_projects(self):
        h = ui.sidebar(self.glob(["Élan", "atlas"]), NOW)
        self.assertIn('id="cote-q"', h)
        self.assertIn('aria-controls="cote-liste-projets"', h)
        self.assertIn('id="cote-liste-projets"', h)
        self.assertEqual(re.findall(r'data-nom="([^"]*)"', h), ["atlas", "elan"])  # rangés par nom, sans accent
        self.assertIn('id="cote-vide" hidden', h)

    def test_no_search_for_one_project(self):
        h = ui.sidebar(self.glob(["seul"]), NOW)
        self.assertNotIn('id="cote-q"', h)
        self.assertIn('data-nom="seul"', h)

    def test_home_search_filters_only_home_rows(self):
        self.assertIn("querySelectorAll('#projets [data-nom]')", ui.SCRIPT)
        self.assertIn("querySelectorAll('.cote [data-nom]')", ui.SCRIPT)


class Language(unittest.TestCase):
    """Le choix de la langue sur l'accueil : un formulaire vers /langue, avec le jeton et la page de retour ; la langue
    affichée est pressée ; chaque langue se nomme dans sa propre langue."""

    def setUp(self):
        self.before = ui.i18n.lang()

    def tearDown(self):
        ui.i18n.set_lang(self.before, persist=False)

    def test_block(self):
        for code in ("fr", "en"):
            ui.i18n.set_lang(code, persist=False)
            h = ui.language_block("tok", "/p/x/")
            self.assertIn('action="/langue"', h)
            self.assertIn('name="token" value="tok"', h)
            self.assertIn('name="retour" value="/p/x/"', h)
            self.assertEqual(re.findall(r'value="(\w+)" lang="\w+" aria-pressed="true"', h), [code])
            self.assertIn('lang="fr" aria-pressed="%s">Français<' % ("true" if code == "fr" else "false"), h)
            self.assertIn('>English<', h)
        ui.i18n.set_lang("fr", persist=False)
        self.assertIn(">Langue<", ui.language_block("tok"))
