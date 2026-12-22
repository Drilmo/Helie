"""Les pages autres que l'accueil, refaites à son langage : des sections titrées, des panneaux à rangées, des annonces
teintées. Ces tests tiennent leur structure et ce qu'elles ne doivent jamais perdre (liens, actions réservées à qui
peut agir, échappement, repli des groupes mémorisé par data-k)."""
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


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t))


def plain(h):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h)))


def child(name, group, title=None, **kw):
    c = {"name": name, "group": group, "title": title or name, "activeAt": iso(NOW - 600), "last": "Lit le code."}
    c.update(kw)
    return c


KIDS = [child("a", "En attente de toi", "Corriger les frais", waitingFor="permission"),
        child("b", "Arrêté", "Migrer la base"),
        child("d", "Prêt pour relecture", "Nouvelle page",
              pr={"url": "https://github.com/x/y/pull/12", "number": 12, "checks": "échec"}),
        child("e", "Résolu", "Ancienne tâche")]
SETTINGS = {"coord_model": "opus", "coord_effort": "high", "child_model": "sonnet", "child_effort": "medium",
            "ultracode": False, "max_children": 3, "auto_merge": False, "merge_method": "squash"}
COORD = {"activity": "busy", "last": "Je lance deux enfants.", "activeAt": NOW - 120}


def project(data=None, can_act=True, coordinator=COORD, **kw):
    data = {"children": KIDS} if data is None else data
    return ui.project("Boutique", data, 20, "bypassPermissions", coordinator, can_act, None, now=NOW,
                      token="T" if can_act else "", settings=SETTINGS, **kw)


class ProjectPage(unittest.TestCase):
    def test_sections_in_order(self):
        h = project()
        self.assertLess(h.index('class="panneau coordinateur"'), h.index('id="enfants"'))
        self.assertLess(h.index('id="enfants"'), h.index('id="reglages"'))
        self.assertLess(h.index('id="reglages"'), h.index('class="panneau pause-projet"'))
        self.assertIn('<h2 class="bloc-titre">Enfants</h2>', h)
        self.assertIn('<h2 class="bloc-titre">Réglages du projet</h2>', h)

    def test_coordinator_row_leads_to_its_thread(self):
        h = project()
        row = re.search(r'<ul class="panneau coordinateur">.*?</ul>', h).group(0)
        self.assertIn('class="ligne va" href="/p/Boutique/coordinateur"', row)
        self.assertIn("va-signe", row)
        self.assertIn("Je lance deux enfants.", row)

    def test_start_form_in_a_panel_when_no_coordinator(self):
        h = project(coordinator=None)
        self.assertRegex(h, r'<ul class="panneau coordinateur"><li class="ligne">.*?action="/p/Boutique/coordinateur/demarrer"')

    def test_viewer_has_neither_start_nor_pause_nor_edit(self):
        h = project(can_act=False, coordinator=None)
        self.assertNotIn("demarrer", h)
        self.assertNotIn("pause-projet", h)
        self.assertNotIn('href="/p/Boutique/reglages"', h)
        self.assertNotIn('href="/p/Boutique/mode"', h)
        self.assertNotIn("panneau coordinateur", h)  # il tourne peut-être : en lecture seule, le front n'en dit rien

    def test_groups_are_panels_and_remember_their_fold(self):
        h = project()
        for key in ("En attente de toi", "Arrêté", "Prêt pour relecture", "Résolu"):
            self.assertIn('<details class="groupe enfants" data-k="%s"' % key, h)
        self.assertRegex(h, r'data-k="Résolu"><summary class="groupe-titre">Résolu <span class="nombre">· 1</span>')
        self.assertIn('<ul class="panneau serre">', h)  # les résolus, serrés
        self.assertNotIn('class="lignes', h.split('id="enfants"')[1].split("</section>")[0])

    def test_child_row_opens_its_thread_with_a_chevron(self):
        h = project()
        row = re.search(r'<li class="ligne va">.*?Corriger les frais.*?</li>', h).group(0)
        self.assertIn('<a class="ouvre" href="/p/Boutique/c/a">Corriger les frais</a>', row)
        self.assertIn('class="ligne-titre fort"', row)
        self.assertIn("va-signe", row)
        self.assertIn("Attend une autorisation.", row)
        self.assertNotIn("coude", row)

    def test_pr_chips_keep_their_own_link(self):
        h = project()
        self.assertIn('href="https://github.com/x/y/pull/12" target="_blank"', h)
        self.assertIn("CI en échec", h)

    def test_resolved_row_is_one_link(self):
        h = project()
        self.assertRegex(h, r'<li><a class="ligne seule va" href="/p/Boutique/c/e">.*?Ancienne tâche.*?va-signe')

    def test_notices_each_in_a_tinted_panel(self):
        h = project(banner=("ok", "Réglages enregistrés."))
        self.assertIn('<ul class="panneau annonce a-ok"><li class="ligne" role="status" data-genre="ok">', h)
        self.assertRegex(h, r'<ul class="panneau annonce a-pause"><li class="ligne coude coude-action" role="status" '
                            r'data-genre="pause">.*?b s\'est arrêté avant d\'avoir fini')
        self.assertIn('action="/p/Boutique/relancer"', h)
        self.assertLess(h.index("annonce a-ok"), h.index("panneau coordinateur"))
        self.assertNotIn('class="lignes haut"', h)

    def test_paused_project_says_so_and_offers_no_pause(self):
        h = project(data={"children": KIDS, "paused": True})
        self.assertIn("Projet en pause", h)
        self.assertIn("Lever la pause", h)
        self.assertNotIn("pause-projet", h)

    def test_settings_facts_with_their_links(self):
        h = project()
        sec = h.split('id="reglages"')[1].split("</section>")[0]
        self.assertIn('<a class="lien-discret" href="/p/Boutique/reglages">Modifier</a>', sec)
        self.assertIn('<dl class="faits">', sec)
        self.assertIn('<dd class="lien-a-cote"><span class="insecable c-rouge">Mode sans garde-fou</span>'
                      '<a href="/p/Boutique/mode">Changer</a></dd>', sec)
        self.assertIn("3 enfants au plus", plain(sec))

    def test_pause_row_posts_the_same_form(self):
        h = project()
        row = re.search(r'<ul class="panneau pause-projet">.*?</ul>', h).group(0)
        self.assertIn('<form method="post" action="/p/Boutique/pause"><input type="hidden" name="token" value="T">'
                      '<input type="hidden" name="action" value="pause"><button class="ligne" type="submit">', row)
        self.assertIn("Mettre le projet en pause", row)
        self.assertIn("jusqu'à ce que tu la lèves", plain(row))

    def test_sort_button_only_with_two_children(self):
        self.assertIn('class="vue-enfants"', project())
        self.assertNotIn('class="vue-enfants"', project(data={"children": KIDS[:1]}))

    def test_empty_project(self):
        h = project(data={"children": []})
        self.assertIn("Aucun enfant pour l'instant", plain(h))
        self.assertNotIn('id="enfants"', h)

    def test_titles_are_escaped(self):
        h = project(data={"children": [child("x", "En cours", "<b>gras</b>"), child("y", "Résolu", "a & b")]})
        self.assertIn("&lt;b&gt;gras&lt;/b&gt;", h)
        self.assertIn("a &amp; b", h)
        self.assertNotIn("<b>gras</b>", h)

    def test_untrusted_repos_notice_keeps_its_link(self):
        h = project(extra={"untrusted": ["Boutique"], "root": "/x y"})
        self.assertIn('href="/confiance?dossier=/x%20y"', h)
        self.assertIn("annonce a-autre", h)

    def test_standalone_page_has_no_links_nor_nested_lists(self):
        h = ui.project("Boutique", {"children": KIDS}, 20, "", None, False, None, now=NOW, standalone=True)
        self.assertNotIn("href=\"/p/", h)
        self.assertNotIn("va-signe", h)
        self.assertIn('<details class="groupe enfants" data-k="Résolu" open>', h)
        self.assertNotRegex(h, r"<ul[^>]*>\s*<ul")

    def test_panel_fields_and_chips_stand_out_in_dark(self):
        self.assertIn(".panneau .saisie,.panneau .texte-long,.panneau .pastille:not(.p-vert)", ui.CSS)
        self.assertIn("--fond:#000000", ui.CSS)
        self.assertIn(".panneau .saisie::placeholder,.panneau .texte-long::placeholder{color:var(--indice-panneau)}", ui.CSS)
        self.assertNotIn("line-clamp", ui.CSS)  # un titre d'enfant est son seul nom : jamais coupé

    def test_inline_fact_links_are_tall_enough_to_touch(self):
        self.assertIn(".faits dd a{display:inline-flex;align-items:center;min-height:44px;", ui.CSS)



GLOB = {"account": {"label": "perso", "weekPct": 40, "weekResetsAt": ""}, "waiting": 0}


class SettingsPages(unittest.TestCase):
    """Lot 2 : les pages de réglages. Annonces teintées, sections de formulaire en cartes, mêmes champs et mêmes envois."""

    def test_notice_carries_its_kind(self):
        self.assertIn('role="status" data-genre="ok"', ui.notice("ok", "x"))
        self.assertIn('data-genre="autre"', ui.notice("", "x"))
        self.assertIn('data-genre="bad"', ui.notice("bad", "x"))
        self.assertIn(".lignes>li.ligne[data-genre=ok]{background:var(--vert-fond)}", ui.CSS)
        self.assertIn(".lignes.formulaire>li.ligne{padding:var(--e4);border-radius:16px;background:var(--panneau)", ui.CSS)

    def test_project_settings_keep_their_form_and_get_panels(self):
        s = dict(SETTINGS, supported=True, prompt="")
        h = ui.settings("Boutique", s, "acceptEdits", "T", GLOB, default_prompt="x",
                        connectors={"rows": [{"key": "k1", "label": "Notes", "local": "extension"}], "kept": ["k1"]})
        self.assertIn('<form method="post" action="/p/Boutique/reglages"><input type="hidden" name="token" value="T">'
                      '<ul class="lignes formulaire">', h)
        for name in ("coord_modele", "coord_effort", "enfant_modele", "enfant_effort", "enfants", "ultracode", "consigne",
                     "fusion", "methode"):
            self.assertIn('name="%s"' % name, h)
        self.assertIn('<h2 class="bloc-titre" id="connecteurs"', h)
        self.assertIn('<ul class="panneau connecteurs">', h)
        self.assertIn('name="garder" value="k1" type="checkbox" role="switch" checked', h)
        self.assertRegex(h, r'<ul class="panneau action-seule"><li><a class="ligne va" href="/p/Boutique/supprimer">.*?'
                            r'<span class="ligne-titre c-rouge">Retirer ce projet du suivi</span>')

    def test_autoswitch_sections(self):
        info = {"on": False, "running": False, "settings": {}, "policies": {"1": {"priority": 3}},
                "accounts": [{"number": 1, "label": "perso"}], "history": []}
        h = ui.autoswitch(info, "T", GLOB, can_act=True, now=NOW)
        self.assertIn('<ul class="lignes haut"><li class="ligne" data-genre="neutre">', h)
        self.assertIn('<section class="bloc" id="reglages"><h2 class="bloc-titre">Réglages de la bascule</h2>'
                      '<div class="panneau panneau-texte"><form class="ligne-suite" method="post" action="/comptes/auto">', h)
        self.assertIn('<div class="deux-champs"><div class="pile"><label for="a-s1">', h)
        self.assertIn('name="priorite-1" inputmode="numeric" autocomplete="off" value="3"', h)
        self.assertIn('<section class="bloc" id="historique"><h2 class="bloc-titre">Historique</h2>', h)
        self.assertIn("Rien pour l'instant.", plain(h))

    def test_notifications_keep_what_the_script_reads(self):
        h = ui.notifications({"on": True, "to": "+33612345678"}, "T", GLOB, push={"key": "K", "devices": ["iPhone"]})
        for ident in ('id="push" data-key="K" data-token="T"', 'id="push-etat"', 'id="push-aide"', 'id="push-on"',
                      'id="push-off"', 'id="push-suite"', 'id="n-to"'):
            self.assertIn(ident, h)
        self.assertIn('<section class="bloc" id="push"', h)
        self.assertIn('<details class="avance panneau" open><summary class="ligne va">', h)
        self.assertNotIn("+33612345678</", h)  # le numéro n'apparaît qu'en clair dans son champ, masqué ailleurs

    def test_schedule_panels_keep_the_form(self):
        tasks = [{"id": "1", "text": "Point du matin", "when": "chaque jour à 8 h", "active": True}]
        h = ui.schedule("Boutique", tasks, "T", GLOB, now=NOW)
        self.assertIn('<section class="bloc" id="taches"><h2 class="bloc-titre">Tâches planifiées</h2><ul class="panneau">', h)
        self.assertIn('<form class="planif" data-freq="jour" method="post" action="/p/Boutique/programme">', h)
        for name in ("texte", "frequence", "jour", "heure", "intervalle"):
            self.assertIn('name="%s"' % name, h)
        self.assertIn('name="action" value="supprimer"', h)
        self.assertIn("Aucune tâche planifiée", plain(ui.schedule("Boutique", [], "T", GLOB, now=NOW)))

    def test_new_project_lists_are_panels(self):
        view = {"path": "/Users/x", "short": "~", "parent": None, "kind": "", "repos": [], "name": "x", "taken": False,
                "entries": [{"name": "Git", "link": "/Users/x/Git", "repo": False, "repos": True}],
                "recents": [{"link": "/Users/x/a", "short": "~/a"}], "can_repo": False}
        h = ui.new_project(view, "T", GLOB)
        self.assertIn('<ul class="panneau serre"', h)
        self.assertIn('<section class="bloc"><h2 class="bloc-titre">Dossiers déjà ouverts dans Claude Code</h2>', h)
        self.assertNotIn('class="lignes serre"', h)
        self.assertRegex(h, r'<a class="ligne seule va" href="/projets/nouveau\?dossier=/Users/x/Git">.*?va-signe')
        self.assertRegex(h, r'<a class="ligne seule va" href="/projets/nouveau\?dossier=/Users/x/a">.*?va-signe')

    def test_select_never_overflows_its_row(self):
        self.assertIn(".champ{grid-template-columns:minmax(0,1fr) minmax(0,max-content)}", ui.CSS)
        self.assertIn(".champ select{min-width:0;width:100%;overflow:hidden;text-overflow:ellipsis", ui.CSS)
        self.assertNotIn("minmax(40%,1fr)", ui.CSS)

    def test_unguarded_mode_stays_red_even_when_current(self):
        h = ui.mode("Boutique", "bypassPermissions", "T", GLOB)
        row = h.split("Mode sans garde-fou")[0].rsplit("<li", 1)[1]
        self.assertIn('class="ic c-rouge"', row)


class StatsPages(unittest.TestCase):
    """Lot 3 : les statistiques. Titres de section comme à l'accueil, chiffres et listes en panneaux, graphiques sur le fond."""

    def now(self, **cur):
        base = {"groups": [{"name": "En cours", "count": 2}], "open_prs": {"count": 0}}
        base.update(cur)
        return ui.now_block("Boutique", base, True)

    def test_section_titles_and_panels_in_css(self):
        self.assertIn("h2.groupe-titre{min-height:0;margin-bottom:var(--e3);font-size:20px", ui.CSS)
        self.assertIn(".tuile,.stat-projet,.stat-top,.stat-liste{background:var(--panneau)", ui.CSS)
        self.assertIn(".stat-projet .meter{background:var(--pastille-panneau)}", ui.CSS)

    def test_now_block_counts_and_rows_are_panels(self):
        h = self.now(oldest_waiting={"name": "a", "title": "Corriger", "seconds": 600})
        self.assertIn('<ul class="panneau serre"><li class="ligne">', h)
        self.assertRegex(h, r'<ul class="panneau"><li><a class="ligne va" href="[^"]*">.*?Corriger.*?va-signe')
        self.assertNotIn('class="lignes', h)

    def test_paused_project_is_an_annonce_before_the_panels(self):
        h = self.now(paused_project=True)
        self.assertIn('<ul class="panneau annonce a-pause">', h)
        self.assertLess(h.index("annonce a-pause"), h.index("panneau serre"))

    def test_now_block_renders_every_kind_of_row(self):
        h = self.now(oldest_waiting={"name": "a", "title": "A", "seconds": 60},
                     stalled=[{"name": "b", "title": "B", "seconds": 120}], late_waits=[{"name": "c", "title": "C"}],
                     open_prs={"count": 2, "oldest_seconds": 3600, "oldest_name": "d"})
        self.assertEqual(h.count('class="ligne va"'), 4)
        self.assertEqual(h.count("va-signe"), 4)
        for text in ("Le plus ancien en attente de toi", "Ne bouge plus", "Attente en retard", "2 PR ouvertes", "la plus ancienne"):
            self.assertIn(text, plain(h))

    def test_top_list_rows_are_whole_links_only_for_who_can_act(self):
        items = [{"name": "a", "title": "Longue tâche", "project": "Boutique", "seconds": 7200}]
        h = ui.top_list(items, "longest", True)
        self.assertIn('<li class="va"><span class="top-val">', h)
        self.assertIn('<a href="/p/Boutique/c/a">Longue tâche</a>', h)
        self.assertIn("va-signe", h)
        h = ui.top_list(items, "longest", False)
        self.assertNotIn("va-signe", h)
        self.assertNotIn("<a ", h)
        self.assertIn(".stat-top li.va a::after,.stat-projet-nom a::after{content:\"\";position:absolute;inset:0}", ui.CSS)

    def test_signal_word_readable_on_tinted_notice(self):
        self.assertIn(".lignes>li.ligne[data-genre] .signal-mot{color:var(--texte-2)}", ui.CSS.replace(
            ".lignes>li.ligne[data-genre] .ligne-statut,", ""))

    def test_section_spacing_only_for_titled_sections(self):
        self.assertIn("section.groupe:has(>h2.groupe-titre){margin-top:var(--e8)}", ui.CSS)
        self.assertNotIn("\nsection.groupe{", ui.CSS)

    def test_now_block_empty(self):
        self.assertIn("Rien d'ouvert pour le moment.", plain(ui.now_block("Boutique", {"groups": [], "open_prs": {"count": 0}}, True)))


class FilesPages(unittest.TestCase):
    """Lot 4 : le contexte, les dossiers, les fichiers d'un enfant, l'ajout de contexte et les dépôts GitHub."""

    def info(self, **kw):
        mem = [{"name": "MEMORY.md", "size": 15000, "mtime": NOW - 300},
               {"name": "deploiement.md", "size": 900, "mtime": NOW - 7200, "forme": ["la description manque"]}] + \
              [{"name": "sujet-%d.md" % i, "size": 500, "mtime": NOW - 86400 * i} for i in range(1, 8)]
        tree = [{"name": "docs", "rel": "docs", "dir": True, "mtime": NOW - 3600, "children": [
                    {"name": "guide.md", "rel": "docs/guide.md", "dir": False, "mtime": NOW - 3600}]},
                {"name": "plan.pdf", "rel": "plan.pdf", "dir": False, "mtime": NOW - 86400}]
        d = {"instructions": 12, "memory": mem, "index_limit": 16000, "tree": tree, "ask": "send",
             "outputs": [{"name": "notes.md", "rel": "t1/notes.md", "mtime": NOW - 60, "by": "t1"}],
             "linked": [{"name": "doc", "short": "~/Git/doc-produit/references", "zone": "lien-1", "exists": True}],
             "total": 14, "complete": True}
        d.update(kw)
        return d

    def test_section_is_a_folding_group_over_a_panel(self):
        h = ui.section("memoire", "Mémoire", 3, ["<li>x</li>"], before="<p>avant</p>", after="Une note.")
        self.assertTrue(h.startswith('<details class="groupe liste" data-k="ctx-memoire" open>'))
        self.assertIn("Mémoire <span class=\"nombre\">· 3</span>", h)
        self.assertLess(h.index("<p>avant</p>"), h.index('<ul class="panneau serre"><li>x</li></ul>'))
        self.assertIn('</ul><p class="bloc-pied">Une note.</p></details>', h)
        self.assertNotIn("bloc-pied", ui.section("a", "A", 0, []))

    def test_entry_rows_lead_somewhere_with_a_chevron(self):
        h = ui.entry("/x", ui.ic("doc", "c-calme"), "a.md", "1 h")
        self.assertIn('<a class="ligne seule va" href="/x">', h)
        self.assertIn("va-signe", h)
        self.assertNotIn("va-signe", ui.entry("/x", "", "a", go=False))

    def test_context_page(self):
        h = ui.context("Boutique", self.info(), "tok", None, now=NOW)
        mem = h.split('data-k="ctx-memoire"')[1].split("</details>\n")[0]
        self.assertLess(mem.index("panneau annonce"), mem.index('<ul class="panneau serre">'))   # la remise en forme d'abord
        self.assertIn("1 fichier à remettre en forme", plain(mem))
        self.assertIn('name="action" value="forme"', mem)
        self.assertIn('<details class="suite"><summary class="ligne seule">', mem)
        self.assertIn('<ul class="imbrique">', mem)                                              # « Afficher 2 de plus »
        self.assertIn('class="bloc-pied">Le coordinateur et les enfants écrivent tous ici', h)
        self.assertIn('<span class="ligne-statut libre coupe">Lu sur place sur cet ordinateur : ~/Git/doc-produit/references</span>', h)
        self.assertIn('<details class="branche" data-k="arbre-docs"><summary class="ligne seule va">', h)
        self.assertNotIn(".branche[open]>summary>.ic{", ui.CSS)                # le dossier ouvert pivote son chevron, comme toute rangée dépliable
        self.assertNotIn(".ligne-statut.chemin", ui.CSS)          # .chemin est le fil d'Ariane
        self.assertIn('href="/p/Boutique/fichier?z=fichiers&amp;f=docs/guide.md"', h)
        self.assertIn('<a class="ligne va" href="/p/Boutique/fichier?z=artefacts&amp;f=t1/notes.md">', h)
        self.assertIn("Écrit par t1", h)
        self.assertNotIn('style="padding:10px 0', h)
        for k in ("instructions", "memoire", "fichiers", "artefacts"):
            self.assertIn('data-k="ctx-%s"' % k, h)

    def test_context_empty_artefacts(self):
        h = ui.context("Boutique", self.info(outputs=[], linked=[], tree=[], memory=[]), "tok", None, now=NOW)
        self.assertIn('<li class="vide">Les notes, analyses et comptes rendus', h)

    def test_nested_list_class_does_not_clash(self):
        self.assertIn(".sous{display:flex", ui.CSS)          # une autre rangée du site porte déjà ce nom
        self.assertNotIn("ul.sous", ui.CSS)
        self.assertIn(".panneau ul.imbrique>li::before", ui.CSS)

    def test_folder_page(self):
        files = [{"name": "a.md", "mtime": NOW - 60}]
        h = ui.folder("Boutique", "artefacts", "t1", "Artéfacts", [{"name": "img", "mtime": NOW}], files, None, now=NOW, token="tok")
        self.assertIn('<ul class="panneau serre" style="margin-top:var(--e3)">', h)
        self.assertIn('<ul class="panneau action-seule"><li><form method="post" action="/p/Boutique/fichier">', h)
        self.assertIn('name="action" value="retirer"', h)
        self.assertIn('name="f" value="t1"', h)
        self.assertIn('<button class="ligne" type="submit">', h)
        self.assertIn("Retirer ce dossier", h)
        self.assertNotIn("Retirer ce dossier", ui.folder("Boutique", "artefacts", "t1", "Artéfacts", [], files, None, now=NOW))
        h = ui.folder("Boutique", "fichiers", "", "Fichiers", [], [], None, now=NOW, token="tok")
        self.assertIn("Ce dossier est vide.", h)
        self.assertIn('<ul class="lignes formulaire">', h)
        self.assertNotIn("Retirer ce dossier", h)                   # pas à la racine

    def test_memory_request_in_a_panel(self):
        h = ui.memory_request("Boutique", "memoire", "", "tok", "send", whole=True)
        self.assertTrue(h.startswith('<div class="panneau panneau-texte demande-memoire"><form method="post" action="/p/Boutique/fichier">'))
        self.assertIn('name="action" value="demander"', h)
        self.assertTrue(h.endswith("</form></div>"))
        self.assertEqual(ui.memory_request("Boutique", "memoire", "", "", "send"), "")

    def test_add_context_linked_folders(self):
        h = ui.add_context("Boutique", [{"short": "~/Notes", "path": "/Users/x/Notes"}], "tok", None)
        self.assertIn('<section class="bloc" id="lies"><h2 class="bloc-titre">Dossiers liés</h2><ul class="panneau">', h)
        self.assertIn('name="action" value="delier"', h)
        self.assertIn('name="chemin" value="/Users/x/Notes"', h)

    def test_github_repos_in_a_panel(self):
        view = {"path": "/Users/x/Git/b", "short": "~/Git/b"}
        repos = [{"name": "o/a", "private": True, "archived": False, "about": ""},
                 {"name": "o/b", "private": False, "archived": True, "about": "Vieux."}]
        h = ui.github_repos(view, repos, 2, 2, "", "", {"b"}, None, "tok", None)
        self.assertIn('<ul class="panneau serre"><li><label class="coche"', h)
        self.assertIn('name="depot" value="o/a">', h)
        self.assertIn('name="depot" value="o/b" disabled>', h)
        self.assertIn(".panneau>li>label.coche{margin:0;padding:var(--e3) var(--e4)}", ui.CSS)
        self.assertIn('<span class="coche-nom">o/b</span>', h)
        self.assertIn(".coche:has(input:disabled) input{opacity:.45}", ui.CSS)   # seule la case pâlit : le texte reste lisible
        self.assertNotIn(".coche:has(input:disabled){opacity", ui.CSS)


class ChatPages(unittest.TestCase):
    """Lot 5 : le fil du coordinateur et ceux des enfants."""

    def test_start_form_in_a_panel(self):
        h = ui.chat("Boutique", "coordinateur", "Boutique", "", [], "r1", "none", "Aucune session pour l'instant.", None, "tok", None,
                    tab="coordinateur", starter=True, now=NOW)
        self.assertIn('<ul class="panneau coordinateur">', h)
        self.assertIn('action="/p/Boutique/coordinateur/demarrer"', h)
        self.assertIn('id="state"', h)
        self.assertIn('id="controls"', h)
        self.assertIn('<div class="fil" id="thread"', h)

    def test_ask_block_is_a_card_keeping_its_ids(self):
        asks = [{"id": 7, "session_id": "s1", "tool": "Bash", "input": {"command": "git push", "description": "Pousser"}}]
        h = ui.ask_block("Boutique", "t1", asks, "tok")
        self.assertTrue(h.startswith('<ul class="lignes formulaire" data-ids="7">'))   # le script compare data-ids avant de redessiner
        self.assertIn('<pre class="terminal">git push</pre>', h)
        self.assertIn('name="reponse" value="autoriser"', h)
        self.assertIn('name="reponse" value="refuser"', h)
        self.assertEqual(ui.ask_block("Boutique", "t1", [], "tok"), "")
        self.assertIn(".lignes.formulaire .terminal,.panneau .terminal{background:var(--pastille-panneau)}", ui.CSS)

    def chat_page(self, dictation):
        return ui.chat("Boutique", "t1", "Tâche", "", [], "r1", "idle", "Disponible.", "Écrire à t1", "tok",
                       {"dictation": dictation}, now=NOW)

    def test_dictation_band_only_with_the_microphone(self):
        h = self.chat_page(True)
        band = h.index('<div class="dictee" id="dictee" aria-hidden="true" hidden>')
        self.assertLess(band, h.index('<div class="saisir">'))   # au-dessus du champ, pas à sa place : le texte et sa sélection restent
        self.assertIn('<canvas class="dictee-onde"></canvas><span class="dictee-temps">0:00</span>', h)
        self.assertIn('id="micro"', h)
        h = self.chat_page(False)
        self.assertNotIn('id="dictee"', h)
        self.assertNotIn('id="micro"', h)

    def test_dictation_wave_follows_the_microphone(self):
        js = ui.SCRIPT
        # Le contexte audio naît dans le geste, avant la demande du micro : Safari ne le laisse démarrer qu'ainsi.
        self.assertIn("tell(''); waveReady();\n      navigator.mediaDevices.getUserMedia", js)
        self.assertIn("getFloatTimeDomainData", js)
        self.assertIn("waveEnd(); if(band)band.classList.add('transcrit');", js)   # l'arrêt fige l'onde et libère le micro
        self.assertIn("if(rec.state!=='inactive')rec.stop()", js)
        self.assertIn("if(n>=180&&rec&&rec.state!=='inactive')rec.stop();", js)   # la limite de trois minutes reste
        self.assertNotIn("'Dictée en cours, '+", js)   # la durée est dans la bande, plus lue à voix haute chaque seconde
        self.assertNotIn("@keyframes bat", ui.CSS)
        self.assertIn(".dictee[hidden]{display:none}", ui.CSS)
        # Des pastilles pleines, pas des traits : Safari ne dessine pas un trait de longueur nulle, le silence y était vide.
        self.assertIn("g.arc(x,top,r,0,Math.PI,true)", js)
        self.assertNotIn("lineCap='round'", js)

    def test_enter_sends_and_shift_enter_goes_to_the_line(self):
        js = ui.SCRIPT
        rule = js.index("ta.addEventListener('keydown',function(ev){\n    if(ev.key!=='Enter'")
        body = js[rule:rule + 300]
        for guard in ("ev.defaultPrevented", "ev.isComposing", "ev.keyCode===229", "ev.shiftKey", "ev.altKey"):
            self.assertIn(guard, body)   # Maj+Entrée, une saisie en cours ou un choix dans la liste « / » : pas d'envoi
        self.assertIn("if(ev.metaKey||ev.ctrlKey||!touch){ev.preventDefault();f.requestSubmit()}", body)
        # La liste des commandes prend Entrée avant : elle est écoutée la première.
        self.assertLess(js.index("cmdAccept(active)}"), rule)


if __name__ == "__main__":
    unittest.main()
