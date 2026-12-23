"""Statistiques d'Helie : le calcul seul, sans HTML, sans réseau, sans gh, sans transcript.

Ce module ne dépend ni de front ni de ui. Il lit, en lecture seule, events.log, overview.json
(déjà chargé par l'appelant, passé en `data`), usage.json et les dates des fichiers de
children/<nom>/. Le rendu (ui.py) se fait à partir de CETTE documentation seule.

Règles générales du contrat
---------------------------
* Toutes les durées sont en SECONDES (float ou int). Tous les instants sont des epoch en
  secondes (float, heure locale du système pour les bornes de jours).
* Les textes (`text`, `title`, `note`, `label`, `kind_label`) sont DÉJÀ EN FRANÇAIS et prêts à
  afficher, sans HTML : le rendu doit les échapper. Les clés (`key`, `kind`, `unit`) sont
  des identifiants techniques, à ne jamais afficher.
* Les proportions (`share`, `ratio`, `change`) sont des fractions (0,32 = 32 %), pas des
  pourcentages.
* None veut dire « on ne sait pas » ou « pas assez de données » : le rendu doit l'afficher
  par un tiret ou le texte de `note`, jamais par 0.
* Les résultats de cached() sont partagés entre appels : ne jamais les modifier.
* `periode` vaut toujours la chaîne "jour" (aujourd'hui), "hier", "7", "30" ou "tout" dans les
  résultats. En entrée on accepte aussi les entiers 7 et 30 ; toute autre valeur vaut "7".
  DAY_PERIODS = ("jour", "hier") : les périodes d'une seule journée (graphique par heure).
* « Référence » : la fenêtre à laquelle on compare la période. "7" et "30" : la période
  précédente ; "jour" : hier jusqu'à la même heure (same_time_yesterday(now)) ; "hier" :
  avant-hier en entier ; "tout" : aucune. REF_DE donne la forme à employer après « de »
  (« de la période précédente », « d'hier à la même heure », « d'avant-hier »).

summary(values) -> dict   (« résumé statistique »)
-------------------------
    n          int   nombre de valeurs utilisées (valeurs négatives et None exclues)
    mean       float|None   moyenne ; None si n < 3
    median     float|None   médiane ; None si n < 3
    p90        float|None   90e centile, interpolation linéaire ; None si n < 10
    negatives  int   valeurs négatives exclues (à signaler à part si > 0)
    skewed     bool  vrai si la moyenne dépasse le double de la médiane : afficher la note
                     « tirée vers le haut par quelques tâches longues »
    note       str|None   « pas assez de données (n = 2) » si n < 3, sinon None
    total      float  somme des valeurs utilisées (utile pour les tokens)
    Unités : celles des valeurs données (secondes pour les délais, tokens pour les tokens).

project_stats(coord, data, now, periode="7", stall_minutes=45, birth=None) -> dict
--------------------------
    Appels : cached(coord, data, now, periode, stall_minutes) (même résultat, avec cache) ;
    global_stats(items, now, periode) ; windows(now, periode, first_ts) ; summary(values).
    periode  str   "jour", "hier", "7", "30" ou "tout"
    now      float instant du calcul
    start    float début de la période (minuit local, inclus)
    end      float fin de la période (minuit local de demain, exclu ; pour "hier" : minuit
             d'aujourd'hui)
    days     int   nombre de jours de la période, aujourd'hui compris
    n_total_merged int  fusions depuis le début (événements dédoublonnés + « date inconnue »)

    throughput  (débit sur la période)
        merged             int   PR fusionnées dans la période (événements dédoublonnés,
                                 enfants supprimés compris)
        merged_unknown_date int  PR fusionnées sans événement `merged` (date inconnue) : à
                                 afficher « N fusionnées, date inconnue » si > 0. Ne dépend
                                 pas de la période ; absentes du graphique par jour.
        avg_per_day        float|None  merged / days ; None si days vaut 0
        avg_per_active_day float|None  merged / jours actifs ; None si aucun jour actif
        active_days        int   jours ayant au moins une fusion ou une création
        created            int   tâches créées dans la période
        resolved           int   tâches résolues dans la période
        evolution          dict  {available bool, previous int|None, ratio float|None
                                 (merged / previous), change float|None ((P - Pprec)/Pprec,
                                 0,25 = +25 %), note str|None, ref str|None, diff int|None}
                           ref : la référence en toutes lettres (« la période précédente »,
                           « hier à la même heure », « avant-hier » ; None pour "tout") ;
                           diff : merged - previous (None si previous est None).
                           "7" et "30" : available est faux si la période précédente n'est pas
                           complète (projet plus jeune, ou période « tout ») : alors note vaut
                           « pas de période précédente complète ». Si elle est complète mais
                           compte moins de 5 fusions : available faux et note None
                           (évolution masquée, rien à afficher).
                           "jour" et "hier" : available dès que la référence est complète
                           (même si previous vaut 0) ; previous = fusions dans la référence ;
                           ratio et change seulement si previous > 0 ; note None. Référence
                           incomplète : available faux, note « pas de veille complète » ("jour")
                           ou « pas d'avant-veille complète » ("hier").
        remaining          int   enfants non résolus et non en pause (reste à faire)
        estimate_days      int|None   reste / moyenne par jour, arrondi au jour ; None si
                                 moyenne = 0 ou reste = 0
        estimate_text      str|None   « à ce rythme, environ 2 j pour finir ce qui est
                                 ouvert » (ou « moins d'un jour »). Pour "jour" et "hier" la
                                 moyenne est celle des 7 derniers jours et le texte devient
                                 « au rythme des 7 derniers jours, environ 2 j pour finir ce
                                 qui est ouvert » (ou « …, moins d'un jour pour finir… »).
        Pour "jour" et "hier", avg_per_day, active_days… restent calculés (days = 1) mais ne
        sont pas à afficher.

    per_day  (graphique « PR fusionnées par jour »)
        unit       str   "heure" (périodes "jour" et "hier"), "jour" ou "semaine" (semaines du
                         lundi, seulement si plus de 90 jours)
        columns    list  de {start float, end float (exclu), days int, n int, today bool,
                         future bool}.
                         today est vrai pour la colonne qui contient maintenant : sa valeur
                         est partielle (« Aujourd'hui n'est pas fini. »). future est vrai si le
                         début de la colonne est après now. Unité "heure" : une colonne par heure
                         d'horloge (23 ou 25 un jour de changement d'heure), days vaut 0.
        total      int   somme des colonnes (égale à throughput.merged)
        max        int   plus grande valeur d'une colonne
        max_start  float|None   début de la colonne du maximum ; None si max vaut 0

    delays  (délais des enfants dont la fusion tombe dans la période)
        steps      list  dans cet ordre fixe, de {key, label, summary, note} :
                   wait "Attente avant départ" (dossier créé -> lancement, sans relancés),
                   work "Travail jusqu'à la PR" (lancement -> PR, sans relancés),
                   pr_done "PR → annoncé fini", done_merge "Fini → fusionné",
                   pr_merge "PR → fusion" (indicateur principal), e2e "De bout en bout".
                   `summary` est un résumé (voir summary) en secondes. `note` est un texte
                   ou None (relancés exclus, plancher du superviseur, biais de création).
        relaunched_excluded int  enfants relancés après leur PR, exclus de wait et work
        chart_ok   bool  vrai s'il y a au moins 3 étapes avec n >= 3 (graphique 2 affichable)
        La médiane se met en avant, la moyenne en second.

    quality  (cohorte = enfants existants dont la PR est créée dans la période)
        cohort            int   taille de la cohorte
        ci_failed         {count int, share float|None, events int, per_pr float|None}
                          PR avec au moins un échec de CI ; events = échecs au total
        merge_refused     {count int, share float|None, conflict int}
                          enfants avec au moins un refus ; conflict = ceux dont un refus
                          parle de « conflit »
        closed_unmerged   int   PR fermées sans fusion
        review            {changes_requested int, new_comments int (événements dans la
                          période), pr_comments int (somme des commentaires de la cohorte)}
        resumed_after_done int  reprises après « fini » (done au-delà du premier, dans la période)
        relaunched        int   relances après la PR (cohorte)
        blocked           int   demandes d'autorisation dans la période
        failed_stopped    int   échecs ou arrêts d'enfant dans la période
        stalled           int   stagnations dans la période
        clean_refused     int   nettoyages refusés dans la période
        note              str   « hors enfants supprimés »

    current  (maintenant, indépendant de la période)
        groups           list de {name str, count int}, ordre de ui.GROUPS, groupes vides omis
        remaining        int   voir throughput.remaining
        paused_project   bool  le projet est en pause
        oldest_waiting   {name, title, seconds}|None  plus ancien « En attente de toi »
        stalled          list de {name, title, seconds}  enfants qui stagnent depuis
        late_waits       list de {name, title}   attentes en retard
        open_prs         {count int, oldest_seconds float|None, oldest_name str|None}
                         (PR ouvertes des enfants non résolus)

    usage
        tokens        résumé (voir summary, plus `total`) des tokens produits (sortie) par PR
                      fusionnée dans la période, en tokens ; à lire avec ui.short
        coordinator   dict|None {cost_usd float|None, session_seconds float|None,
                      session_id str|None} lu dans usage.json. Dollars : donnée financière,
                      À N'AFFICHER QUE SI can_act. C'est la session actuelle du coordinateur
                      (« ouverte depuis ... »), pas le total du projet. None si pas de fichier.

    by_repo  list de {repo "owner/nom", merged int, pr_to_merge résumé (secondes),
             ci_failed_count int, ci_failed_share float|None, n int}, triée par `merged`
             décroissant. `n` est la cohorte du dépôt (PR créées dans la période).
             LISTE VIDE s'il y a moins de deux dépôts : alors masquer la section « Par dépôt ».
    longest  list (au plus 5) de {name, title, seconds, pr_url} : tâches fusionnées dans la
             période au plus long « de bout en bout », la plus longue d'abord. Le lien
             /p/<slug>/c/<name> n'est affiché que si can_act.
    greediest list (au plus 5) de {name, title, tokens, pr_url} : tâches fusionnées dans la
             période qui ont produit le plus de tokens (sortie), la plus gourmande d'abord.

    signals  list de 6 dicts {key, label, kind, kind_label, text}, dans l'ordre : rhythm
             "Rythme", merge_delay "Délai de fusion", ci "CI", refusals "Fusions refusées",
             blocks "Blocages actuels", open_prs "PR ouvertes".
             kind : "ok" (bien), "watch" (à surveiller), "bad" (problème), "none" (pas assez
             de données : icône horloge, discrète, hors verdict). kind_label : « bien »,
             « à surveiller », « problème », « pas assez de données ». Toujours afficher
             l'icône ET kind_label.
    verdict  {kind, title, items}
             kind : "ok", "watch", "bad", "none" (pas encore assez de données), "idle"
             (au repos, icône veille). title : « On avance bien », « Ça avance, avec 2
             points à surveiller », « Ça coince », « Pas encore assez de données »,
             « Au repos : rien en cours ». items : les signaux qui expliquent le titre (les
             problèmes pour « Ça coince », les « à surveiller » pour « Ça avance... »,
             les signaux disponibles pour « Pas encore assez de données », sinon vide).
    compare  « Hier et aujourd'hui », indépendant de la période (voir plus bas)
    raw      pour global_stats seulement : ne pas afficher.

compare (project_stats et global_stats)
---------------------------------------
Fenêtres : T = aujourd'hui (minuit à minuit), S = hier jusqu'à la même heure, Y = hier en entier.
    now, today_start, yesterday_start, cut (= same_time_yesterday(now))   float
    available  bool   le projet existait hier (premier événement avant minuit d'aujourd'hui)
    note       str|None   « le projet n'existait pas hier » ou « le projet a démarré hier : la
                          veille n'est pas complète »
    trend      {kind "up"|"down"|"flat"|"none", text}   sur les PR fusionnées, T contre S ;
               texte en français (« En avance sur hier : 24 PR fusionnées, contre 19 à la même
               heure »). none : non disponible (text = note) ou rien ni hier ni aujourd'hui.
    rows       list, ordre fixe, de {key, label, unit "n"|"s"|"tokens", better "up"|"down"|None,
               today, same, yesterday (nombres ou None), n {today, same, yesterday} (unité "s"
               seulement, sinon None), diff (today - same, None si l'un manque)} :
               merged, resolved, created, pr_created, pr_merge (médiane, None si n < 3), e2e
               (idem), ci_failed, merge_refused, blocked, stalled, failed_stopped, tokens.
    series     {today [secondes depuis minuit de chaque fusion d'aujourd'hui, triées],
                yesterday [idem pour hier], now_offset (secondes depuis minuit de now)}
global_stats recalcule compare sur les valeurs concaténées de tous les projets.

global_stats(items, now, periode) -> dict
------------------------------------------
Même forme que project_stats pour throughput, per_day, delays, quality, usage, current, signals,
verdict, longest, greediest, n_total_merged, periode, start, end, days, avec ces écarts :
* delays, usage.tokens et quality sont recalculés sur toutes les valeurs de tous les projets
  (jamais une moyenne de médianes) ;
* signals ne reprend que les signaux des projets actifs (verdict ok, watch ou bad), préfixés
  du nom du projet (« Boutique : CI ») ; chaque signal a en plus la clé `project` (slug) ;
* verdict est le pire de ceux des projets actifs (même format) ;
* current ne contient que groups (sommés), remaining, open_prs et stalled_count (int) ;
* usage.coordinator vaut {cost_usd (somme), session_seconds None, session_id None} ou None :
  même règle can_act ;
* longest et greediest portent en plus `project` (slug) ;
* pas de by_repo ni de raw ;
* `projects` : list de lignes par projet, dans l'ordre reçu : {slug, verdict {kind, title},
  merged int, avg_per_day float|None, previous int|None (throughput.evolution.previous),
  pr_to_merge résumé, ci_failed_share float|None, cohort int, remaining int}.
Le compte (limite de la semaine) n'est pas calculé ici : voir consumption() plus bas.

summary_line(gstats, now=None) -> str : « 18 PR fusionnées aujourd'hui · on avance bien » ; si
compare est disponible : « 24 PR fusionnées aujourd'hui, contre 19 hier à la même heure · on
avance bien » (« …, aucune hier à la même heure · … » si hier à la même heure vaut 0).

consumption(accounts, history, merged_ts, open_children, now, switch=None, setting=None) -> dict
--------------------------------------------------------------------------------------------
La marge de la semaine : où en sont les comptes, ce que coûte une tâche, combien d'enfants on
peut encore lancer. Pur : rien n'est lu ni écrit. Unité : 1 point = 1 % de la limite de la
semaine d'un compte ; les textes disent « % ». On suppose que tous les comptes ont la même
limite (même abonnement). Aide : launched_count(liste des project_stats) -> int, le nombre
d'« enfants lancés » (open) : enfants de TOUS les projets (le compte est partagé) dont le groupe
n'est ni « Résolu » ni « Pas encore lancé » (current["groups"]). Chacun compte pour une tâche
entière (prudent).
Entrées : accounts = accounts()["accounts"] (number, label, active, weekPct 0-100, weekResetsAt
ISO, stale, staleAge, disabled, status) ; history = [{t, n, pct, reset, active}] du relevé ;
merged_ts = instants de toutes les fusions de tous les projets ; open_children ; now ;
switch = (numéro, epoch) de la dernière bascule terminée, ou None ; setting = {"mode": "auto"|
"fixe", "fixed": int 50-100} ou None (= auto).
Résultat : {launch, accounts, cost, open, verdict, since_first (premier échantillon ou None), now}.
Tous les textes sont déjà en français, sans HTML. None = inconnu (jamais 0).

    launch  (aussi écrit pour les coordinateurs dans launch.json)
        mode "auto"|"fixe" ; threshold int (T, le seuil appliqué) ; suggested int (T_auto, toujours
        calculé) ; fixed int|None (la valeur fixe enregistrée) ; open int ; cost float (C utilisé) ;
        cost_default bool (C = TASK_COST_DEFAULT faute de mesure) ; safety float (K) ;
        pct float|None (P du compte actif) ; account str|None (« le compte 2 (perso) ») ;
        can_launch int|None (N ; None si P inconnu) ; switch_to int|None (un autre compte utilisable
        qui permettrait de lancer, le plus généreux, jamais un compte périmé ; seulement si N vaut 0) ;
        switch_label str|None (son nom, pour l'accueil) ; text str ; at float. N est calculé au
        moment `at` : les enfants lancés depuis ne sont pas déduits (retard de quelques minutes).
        T_auto = floor(100 - (open + 1) x C x K), borné à [0, 98] (K = SAFETY = 1,5).
        T = F en mode fixe (F entier de 50 à 100), T_auto en mode auto.
        N auto = max(0, floor((100 - P) / (C x K)) - open) ; N fixe = max(0, floor((F - P) / C) - open).
        N fait foi ; T est le repère affiché. Trois états par rapport à T : sous (P < T), au seuil
        (P == T : on peut encore lancer N enfants, puis plus aucun) et au-dessus (P > T : N vaut 0,
        même quand la borne de 98 laisserait de la place). En auto, pour un P entier, N >= 1
        équivaut donc à P <= T (sauf à la borne 0). En fixe, les enfants lancés sont déduits : N
        peut valoir 0 avant que P atteigne F ; à P == F, N vaut toujours 0. Tous les textes (text,
        verdict, ligne du compte, graphique) disent la même chose, avec un seul nombre d'enfants :
        celui de N (« can_launch » de chaque compte pour les lignes de compte). À 100 %, on dit que
        la limite de la semaine est atteinte. Compte actif périmé : « Mesure d'il y a 2 h. » est
        ajouté au text et au verdict.
    cost  {per_task float|None, points float, merged int, since float|None,
           basis "historique"|"semaine"|None, note str|None, text str}
        « historique » : l'historique couvre au moins 24 h ; points = hausses des comptes depuis
        since = max(premier échantillon, now - 7 j). « semaine » : sur le compte actif depuis le
        début de sa semaine, valable sans changement de compte depuis. Moins de 5 fusions : per_task
        None et note. Rien consommé (0 point pour 5 fusions ou plus) : per_task None, note « 0 %
        mesuré pour 6 PR fusionnées : trop peu pour estimer » ; launch prend le coût par défaut.
    accounts  list (le compte actif d'abord, puis par numéro) de {number, label, active, usable
        (ni disabled ni « relogin_required »), disabled, status, pct, reset, week_start (reset - 7 j),
        elapsed (0-1), reset_pending (la mesure date d'avant un reset passé : pct vaut 0.0, reset
        avancé), stale, stale_age, rate_week, rate_recent, recent_hours, rate (comptes actifs :
        % par heure), basis "recent"|"semaine"|None, at_limit (instant où T sera atteint au rythme
        actuel, avant le reset), at_full (idem pour 100), lasts (reste sous 100 jusqu'au reset),
        room_limit, room_full (% de marge), can_launch (N de ce compte, None si pct inconnu : le
        nombre d'enfants à afficher), tasks_limit, tasks_full (tâches ; calculées mais NON affichées :
        seul can_launch l'est), cost_default, series [[t, pct, mesuré bool]], projection
        [[t, pct]]|None}. Rythme : rate_recent regarde au plus 6 h en arrière et pas avant le début
        de la période active actuelle du compte (premier relevé actif après le dernier relevé
        inactif). Compte reset_pending : ni rythme (rate_week, rate_recent, rate None) ni projection.
    verdict  {kind "ok"|"watch"|"bad"|"none", title, text, can_launch, switch_to}
        Au seuil pile : « watch », « Marge courte » (« … est au seuil de 95 % : tu peux encore lancer
        1 enfant, puis plus aucun. »). N = 0 : « watch » avec un relais (compte utilisable, non périmé,
        avec la place d'un enfant), sinon « bad » : « Tous les comptes ont passé le seuil. » seulement
        si tous l'ont dépassé, sinon « Aucun compte utilisable n'a la place d'un enfant de plus avant
        son seuil. » et la raison. Active inconnue ou non mesurée : « none », la règle des 80 % reste.
    Formats : _epoch(v), _when(ts, now) (« aujourd'hui vers 13:20 », « samedi 12 décembre vers 14:00 »).
"""
import bisect
import datetime as _dt
import json
import math
import os
import re
import threading
import time

import i18n
from i18n import _, N_  # noqa: F401  (le code s'écrit en anglais ; voir docs/i18n.md)

MAX_LOG = 20 * 1024 * 1024
STALL_MINUTES = 45

# Même ordre que ui.GROUPS (copié : ce module n'importe pas ui). Un groupe inconnu va à la fin.
GROUP_ORDER = [
    "En attente de toi", "Prêt pour relecture", "En cours", "Chez le coordinateur",  # i18n-ok : identifiants (groupes
    "En cours de fusion", "Attend une autre PR", "Arrêté", "En pause", "Inactif",  # i18n-ok : de overview.json,
    "Pas encore lancé", "Résolu",  # i18n-ok : rangés sur disque et comparés
]
WAITING = "En attente de toi"  # i18n-ok : identifiant (groupe de overview.json)
NOT_OPEN = ("Résolu", "Pas encore lancé")  # i18n-ok : identifiants (groupes de overview.json) qui ne consomment plus ou pas encore
TASK_COST_DEFAULT = 2.0  # % de la limite par tâche, faute de mesure
SAFETY = 1.5             # marge de sécurité du seuil automatique
PAUSED_GROUP = "En pause"  # i18n-ok : identifiant (groupe de overview.json)

DAY_PERIODS = ("jour", "hier")  # i18n-ok : identifiants (valeurs de periode= dans les URL)
REF_DE = {"7": N_("of the previous period"), "30": N_("of the previous period"),
          "jour": N_("of yesterday at the same time"), "hier": N_("of the day before yesterday")}  # i18n-ok : clés = périodes
REF_PHRASE = {"7": N_("the previous period"), "30": N_("the previous period"),
              "jour": N_("yesterday at the same time"), "hier": N_("the day before yesterday")}  # i18n-ok : clés = périodes

KIND_LABEL = {"ok": N_("good"), "watch": N_("to watch"), "bad": N_("problem"), "none": N_("not enough data")}
RANK = {"ok": 0, "watch": 1, "bad": 2}

STEPS = [
    ("wait", N_("Wait before start")),
    ("work", N_("Work until the PR")),
    ("pr_done", N_("PR → announced done")),
    ("done_merge", N_("Done → merged")),
    ("pr_merge", N_("PR → merge")),
    ("e2e", N_("End to end")),
]

_PR_URL = re.compile(r"^https?://[^/\s]+/([^/\s]+)/([^/\s]+)/pull/\d+")


# --------------------------------------------------------------------------- petits outils

def _norm(periode):
    s = str(periode).strip().lower()
    return s if s in ("jour", "hier", "7", "30", "tout") else "7"  # i18n-ok : identifiants (periode=)


def _fr(x, digits=1):
    """Nombre à la française : 8,6 ; entier sans décimale."""
    if x is None:
        return "-"
    if abs(x - round(x)) < 10 ** -digits / 2:
        return str(int(round(x)))
    return i18n.decimal(x, digits)


def _lapse(seconds):
    """Durée courte, même règle que ui.lapse : « 6 min », « 1 h 53 », « 11 h », « 2 j 4 h »."""
    if seconds < 60:
        return "%d s" % round(max(0, seconds))
    m = int(round(seconds / 60.0))
    if m < 60:
        return "%d min" % m
    h, mm = divmod(m, 60)
    if h < 10:
        return i18n.hours_minutes(h, mm) if mm else "%d h" % h
    if h < 24:
        return "%d h" % h
    d, hh = divmod(h, 24)
    unit = i18n.day_unit()
    return "%d %s %d h" % (d, unit, hh) if hh else "%d %s" % (d, unit)


def _plural(n, one, many):
    """« 0 PR fusionnée » : en français, 0 et 1 au singulier ; en anglais, seul 1 (one et many en anglais, traduits)."""
    return "%d %s" % (n, i18n.form(n, one, many, zero_one=True))


def _mtime(path):
    try:
        return os.stat(path).st_mtime
    except OSError:
        return None


def _birth(path):
    try:
        return os.stat(path).st_birthtime
    except (OSError, AttributeError):
        return None


def _in(x, a, b):
    return x is not None and a <= x < b


def _midnight(d):
    return _dt.datetime.combine(d, _dt.time.min).timestamp()


def repo_of(url):
    """« owner/nom » tiré de l'URL d'une PR, ou None."""
    m = _PR_URL.match(url or "")
    return "%s/%s" % (m.group(1), m.group(2)) if m else None


def _read_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


# --------------------------------------------------------------------------- lecture

def parse_events(path):
    """Événements de events.log : [{ts, child, event, detail}]. Lignes illisibles ignorées.
    Au-delà de 20 Mo, seuls les 20 derniers Mo sont lus."""
    try:
        size = os.path.getsize(path)
        cut = size > MAX_LOG
        with open(path, "rb") as f:
            if cut:
                f.seek(size - MAX_LOG)
            raw = f.read()
    except OSError:
        return []
    if cut:
        nl = raw.find(b"\n")
        raw = raw[nl + 1:] if nl >= 0 else b""
    out = []
    for line in raw.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if not isinstance(d, dict):
            continue
        try:
            ts = time.mktime(time.strptime(d.get("t"), "%Y-%m-%dT%H:%M:%S"))
        except (TypeError, ValueError, OverflowError):
            continue
        detail = d.get("detail")
        out.append({"ts": ts, "child": str(d.get("child") or "-"), "event": str(d.get("event") or ""),
                    "detail": "" if detail is None else str(detail)})
    return out


def merged_events(events):
    """Fusions dédoublonnées sur (child, detail), au premier ts : [{ts, child, url}] par ts."""
    first = {}
    for e in events:
        if e["event"] != "merged":
            continue
        k = (e["child"], e["detail"])
        if k not in first or e["ts"] < first[k]:
            first[k] = e["ts"]
    return sorted(({"ts": ts, "child": c, "url": u} for (c, u), ts in first.items()), key=lambda m: m["ts"])


def child_facts(coord, data, events, birth=None):
    """Une fiche par enfant de data["children"] (sauf _template). `birth(path)` donne la date de
    création du dossier (None si inconnue) ; remplaçable pour les tests."""
    birth = birth or _birth
    merged_by_url = {}
    for m in merged_events(events):
        if m["url"] not in merged_by_url:
            merged_by_url[m["url"]] = m["ts"]
    per_child = {}
    for e in events:
        c = per_child.setdefault(e["child"], {"done": 0, "ci": {}, "refused": 0, "conflict": False})
        if e["event"] == "done":
            c["done"] += 1
        elif e["event"] == "ci_failed":
            c["ci"][e["detail"]] = c["ci"].get(e["detail"], 0) + 1
        elif e["event"] == "merge_refused":
            c["refused"] += 1
            if "conflit" in e["detail"] or "conflict" in e["detail"]:  # i18n-ok : identifiant (le détail d'un refus, écrit en français ou en anglais dans events.log)
                c["conflict"] = True
    facts = []
    children = (data or {}).get("children") or []
    for ch in children:
        if not isinstance(ch, dict):
            continue
        name = ch.get("name")
        if not name or name == "_template":
            continue
        folder = os.path.join(coord, "children", name)
        pr = ch.get("pr") if isinstance(ch.get("pr"), dict) else {}
        url = pr.get("url") or ""
        started = ch.get("startedAt")
        started = started / 1000.0 if isinstance(started, (int, float)) and started > 0 else None
        pr_at = pr.get("created") if isinstance(pr.get("created"), (int, float)) else None
        created = birth(folder)
        if created is None:
            created = _mtime(os.path.join(folder, "TASK.md"))
        if started is not None and (created is None or created > started):
            created = started
        resolved_at = _mtime(os.path.join(folder, "RESOLVED"))
        ev = per_child.get(name, {"done": 0, "ci": {}, "refused": 0, "conflict": False})
        tokens = ch.get("tokens") if isinstance(ch.get("tokens"), dict) else {}
        out = tokens.get("out")
        facts.append({
            "name": name,
            "title": ch.get("title") or name,
            "group": ch.get("group") or "",
            "pr_url": url,
            "pr_state": pr.get("state") or "",
            "repo": repo_of(url),
            "created": created,
            "started": started,
            "pr_at": pr_at,
            "done_at": _mtime(os.path.join(folder, "DONE")),
            "resolved_at": resolved_at,
            "merged_at": merged_by_url.get(url) if url else None,
            "tokens_out": out if isinstance(out, (int, float)) else None,
            "relaunched": started is not None and pr_at is not None and started > pr_at,
            "resolved": bool(ch.get("resolved")) or resolved_at is not None or ch.get("group") == "Résolu",  # i18n-ok : identifiant (groupe)
            "paused": bool(ch.get("paused")) or ch.get("group") == PAUSED_GROUP,
            "comments": pr.get("comments") if isinstance(pr.get("comments"), int) else 0,
            "ci_failed": ev["ci"].get(url, 0) if url else 0,
            "merge_refused": ev["refused"],
            "merge_conflict": ev["conflict"],
            "done_count": ev["done"],
            "active_at": ch.get("activeAt") if isinstance(ch.get("activeAt"), (int, float)) else None,
            "stalled_for": ch.get("stalledFor") if isinstance(ch.get("stalledFor"), (int, float)) else None,
            "waits": ch.get("waits"),
        })
    return facts


# --------------------------------------------------------------------------- statistiques

def summary(values):
    """n, moyenne, médiane, p90 (voir l'en-tête du module)."""
    vals = []
    neg = 0
    for v in values:
        if v is None:
            continue
        if v < 0:
            neg += 1
        else:
            vals.append(float(v))
    vals.sort()
    n = len(vals)
    out = {"n": n, "mean": None, "median": None, "p90": None, "negatives": neg, "skewed": False,
           "note": None, "total": sum(vals)}
    if n < 3:
        out["note"] = _("not enough data (n = %d)") % n
        return out
    out["mean"] = sum(vals) / n
    out["median"] = _quantile(vals, 0.5)
    if n >= 10:
        out["p90"] = _quantile(vals, 0.9)
    out["skewed"] = out["median"] > 0 and out["mean"] > 2 * out["median"]
    return out


def _quantile(sorted_vals, q):
    k = (len(sorted_vals) - 1) * q
    lo = int(k)
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (k - lo)


def windows(now, periode, first_ts):
    """(start, end, prev_start, days) : bornes en minuit local. end est exclu. prev_start est
    None pour « tout ». days est le nombre de jours, aujourd'hui compris."""
    p = _norm(periode)
    today = _dt.date.fromtimestamp(now)
    end = _midnight(today + _dt.timedelta(days=1))
    if p == "jour":
        return _midnight(today), end, _midnight(today - _dt.timedelta(days=1)), 1
    if p == "hier":
        return (_midnight(today - _dt.timedelta(days=1)), _midnight(today),
                _midnight(today - _dt.timedelta(days=2)), 1)
    if p == "tout":
        first = _dt.date.fromtimestamp(first_ts) if first_ts is not None else today
        first = min(first, today)
        return _midnight(first), end, None, (today - first).days + 1
    n = int(p)
    start = _midnight(today - _dt.timedelta(days=n - 1))
    prev = _midnight(today - _dt.timedelta(days=2 * n - 1))
    return start, end, prev, n


def same_time_yesterday(now):
    """Le même instant d'horloge locale, la veille. Si cette heure n'existe pas (lendemain du passage à
    l'heure d'été), on prend le début de l'heure qui suit le saut."""
    naive = _dt.datetime.fromtimestamp(now) - _dt.timedelta(days=1)
    ts = naive.timestamp()
    back = _dt.datetime.fromtimestamp(ts)
    if back != naive:
        return back.replace(minute=0, second=0, microsecond=0).timestamp()
    return ts


def reference(now, periode, win):
    """(début, fin, phrase) de la référence de la période, ou None pour « tout »."""
    p = _norm(periode)
    start, end, prev_start, days = win
    if p == "tout" or prev_start is None:
        return None
    return prev_start, (same_time_yesterday(now) if p == "jour" else start), _(REF_PHRASE[p])  # i18n-ok : REF_PHRASE vient de N_()


def secs_of_day(ts):
    d = _dt.datetime.fromtimestamp(ts)
    return d.hour * 3600 + d.minute * 60 + d.second


def day_starts(start, days):
    """Les `days` minuits locaux à partir de `start` (respecte les changements d'heure)."""
    d0 = _dt.date.fromtimestamp(start)
    return [_midnight(d0 + _dt.timedelta(days=i)) for i in range(days)]


# --------------------------------------------------------------------------- débit

def _hour_columns(sorted_ts, start, end, now):
    bounds = []
    b = start
    while b < end:
        bounds.append(b)
        b += 3600
    bounds.append(end)
    cols = []
    for s, e in zip(bounds, bounds[1:]):
        n = bisect.bisect_left(sorted_ts, e) - bisect.bisect_left(sorted_ts, s)
        cols.append({"start": s, "end": e, "days": 0, "n": n, "today": s <= now < e, "future": s > now})
    return cols


def _columns(merged_ts, start, end, days, now, hourly=False):
    sorted_ts = sorted(merged_ts)
    if hourly:
        cols = _hour_columns(sorted_ts, start, end, now)
        top = max([c["n"] for c in cols] or [0])
        first_top = next((c["start"] for c in cols if c["n"] == top), None) if top else None
        return {"unit": "heure", "columns": cols, "total": sum(c["n"] for c in cols), "max": top,
                "max_start": first_top}
    starts = day_starts(start, days)
    bounds = starts + [end]
    dates = [_dt.date.fromtimestamp(s) for s in starts]
    weekly = days > 90
    groups = []
    for i, d in enumerate(dates):
        if not groups or not weekly or d.weekday() == 0:
            groups.append([i, i])
        else:
            groups[-1][1] = i
    cols = []
    for a, b in groups:
        s, e = bounds[a], bounds[b + 1]
        n = bisect.bisect_left(sorted_ts, e) - bisect.bisect_left(sorted_ts, s)
        cols.append({"start": s, "end": e, "days": b - a + 1, "n": n, "today": s <= now < e, "future": s > now})
    top = max([c["n"] for c in cols] or [0])
    first_top = next((c["start"] for c in cols if c["n"] == top), None) if top else None
    return {"unit": "semaine" if weekly else "jour", "columns": cols, "total": sum(c["n"] for c in cols),
            "max": top, "max_start": first_top}


def _effective_days(first_ts, end, days):
    if first_ts is None:
        return days
    since = (_dt.date.fromtimestamp(end - 1) - _dt.date.fromtimestamp(first_ts)).days + 1
    return max(1, min(days, since))


def _throughput(p, now, win, first_ts, merged_ts, created_ts, resolved_ts, remaining, unknown):
    start, end, prev_start, days = win
    in_p = [t for t in merged_ts if start <= t < end]
    per_day = _columns(in_p, start, end, days, now, hourly=p in DAY_PERIODS)
    bounds = day_starts(start, days) + [end]
    active = set()
    for t in in_p + [t for t in created_ts if start <= t < end]:
        active.add(bisect.bisect_right(bounds, t) - 1)
    merged = len(in_p)
    eff = _effective_days(first_ts, end, days)
    avg = merged / float(eff) if eff else None
    ref = reference(now, p, win)
    evo = {"available": False, "previous": None, "ratio": None, "change": None,
           "note": _("no complete previous period"), "ref": ref[2] if ref else None, "diff": None}
    if p in DAY_PERIODS:
        evo["note"] = _("no full yesterday") if p == "jour" else _("no full day before yesterday")
        if first_ts is not None and first_ts <= ref[0]:
            prev = len([t for t in merged_ts if ref[0] <= t < ref[1]])
            evo.update({"available": True, "previous": prev, "diff": merged - prev, "note": None})
            if prev > 0:
                evo.update({"ratio": merged / float(prev), "change": (merged - prev) / float(prev)})
    elif prev_start is not None and first_ts is not None and first_ts <= prev_start:
        prev = len([t for t in merged_ts if prev_start <= t < start])
        evo["note"] = None
        if prev >= 5:
            evo.update({"available": True, "previous": prev, "ratio": merged / float(prev),
                        "change": (merged - prev) / float(prev), "diff": merged - prev})
    est = est_text = None
    rate, week_rate = avg, False
    if p in DAY_PERIODS:
        w7 = windows(now, "7", first_ts)
        eff7 = _effective_days(first_ts, w7[1], w7[3])
        rate = len([t for t in merged_ts if w7[0] <= t < w7[1]]) / float(eff7)
        week_rate = True
    if remaining and rate:
        est = int(round(remaining / rate))
        if week_rate:
            est_text = (_("at the pace of the last 7 days, about %d d to finish what's open") % est) if est >= 1 else \
                _("at the pace of the last 7 days, less than a day to finish what's open")
        else:
            est_text = (_("at this pace, about %d d to finish what's open") % est) if est >= 1 else \
                _("at this pace, less than a day to finish what's open")
    tp = {
        "merged": merged, "merged_unknown_date": unknown, "avg_per_day": avg, "effective_days": eff,
        "avg_per_active_day": merged / float(len(active)) if active else None,
        "active_days": len(active),
        "created": len([t for t in created_ts if start <= t < end]),
        "resolved": len([t for t in resolved_ts if start <= t < end]),
        "evolution": evo, "remaining": remaining, "estimate_days": est, "estimate_text": est_text,
    }
    return tp, per_day


# --------------------------------------------------------------------------- délais

def _delay_values(facts):
    """Valeurs (secondes) par étape pour ces fiches, et nombre de relancés exclus."""
    vals = dict((k, []) for k, __ in STEPS)
    relaunched = 0
    for f in facts:
        if f["relaunched"]:
            relaunched += 1
        else:
            if f["created"] is not None and f["started"] is not None:
                vals["wait"].append(f["started"] - f["created"])
            if f["started"] is not None and f["pr_at"] is not None:
                vals["work"].append(f["pr_at"] - f["started"])
        if f["pr_at"] is not None and f["done_at"] is not None:
            vals["pr_done"].append(f["done_at"] - f["pr_at"])
        if f["done_at"] is not None and f["merged_at"] is not None:
            vals["done_merge"].append(f["merged_at"] - f["done_at"])
        if f["pr_at"] is not None and f["merged_at"] is not None:
            vals["pr_merge"].append(f["merged_at"] - f["pr_at"])
        if f["created"] is not None and f["merged_at"] is not None:
            vals["e2e"].append(f["merged_at"] - f["created"])
    return vals, relaunched


def _delays_block(vals, relaunched):
    steps = []
    for key, label in STEPS:
        s = summary(vals.get(key) or [])
        note = None
        if key == "work" and relaunched:
            note = _("%s after their PR, excluded") % _plural(relaunched, "relaunched child", "relaunched children")
        elif key == "done_merge" and s["n"] and s["median"] is not None and s["median"] < 300:
            note = _("the measurement can't go below a minute, the supervisor runs once a minute")
        elif key == "e2e":
            note = _("the folder's creation date may be off (bulk creation)")
        steps.append({"key": key, "label": _(label), "summary": s, "note": note})  # i18n-ok : STEPS vient de N_()
    return {"steps": steps, "relaunched_excluded": relaunched,
            "chart_ok": len([s for s in steps if s["summary"]["n"] >= 3]) >= 3}


# --------------------------------------------------------------------------- qualité

def _share(count, cohort):
    return count / float(cohort) if cohort else None


def _finish_quality(q):
    c = q["cohort"]
    q["ci_failed"]["share"] = _share(q["ci_failed"]["count"], c)
    q["ci_failed"]["per_pr"] = _share(q["ci_failed"]["events"], c)
    q["merge_refused"]["share"] = _share(q["merge_refused"]["count"], c)
    return q


def _quality(cohort, events, start, end):
    q = {
        "cohort": len(cohort),
        "ci_failed": {"count": len([f for f in cohort if f["ci_failed"] > 0]), "share": None,
                      "events": sum(f["ci_failed"] for f in cohort), "per_pr": None},
        "merge_refused": {"count": len([f for f in cohort if f["merge_refused"] > 0]), "share": None,
                          "conflict": len([f for f in cohort if f["merge_refused"] > 0 and f["merge_conflict"]])},
        "closed_unmerged": len([f for f in cohort if f["pr_state"] == "CLOSED"]),
        "review": {"changes_requested": 0, "new_comments": 0, "pr_comments": sum(f["comments"] for f in cohort)},
        "resumed_after_done": 0, "relaunched": len([f for f in cohort if f["relaunched"]]),
        "blocked": 0, "failed_stopped": 0, "stalled": 0, "clean_refused": 0,
        "note": _("excluding deleted children"),
    }
    done_per_child = {}
    for e in events:
        if not _in(e["ts"], start, end):
            continue
        ev = e["event"]
        if ev == "changes_requested":
            q["review"]["changes_requested"] += 1
        elif ev == "new_comments":
            q["review"]["new_comments"] += 1
        elif ev == "blocked":
            q["blocked"] += 1
        elif ev in ("failed", "stopped"):
            q["failed_stopped"] += 1
        elif ev == "stalled":
            q["stalled"] += 1
        elif ev == "clean_refused":
            q["clean_refused"] += 1
        elif ev == "done":
            done_per_child[e["child"]] = done_per_child.get(e["child"], 0) + 1
    q["resumed_after_done"] = sum(max(0, n - 1) for n in done_per_child.values())
    return _finish_quality(q)


def _merge_quality(qs):
    out = _quality([], [], 0, 0)
    for q in qs:
        out["cohort"] += q["cohort"]
        for k in ("count", "events"):
            out["ci_failed"][k] += q["ci_failed"][k]
        for k in ("count", "conflict"):
            out["merge_refused"][k] += q["merge_refused"][k]
        for k in ("changes_requested", "new_comments", "pr_comments"):
            out["review"][k] += q["review"][k]
        for k in ("closed_unmerged", "resumed_after_done", "relaunched", "blocked", "failed_stopped",
                  "stalled", "clean_refused"):
            out[k] += q[k]
    return _finish_quality(out)


# --------------------------------------------------------------------------- maintenant

def _current(facts, data, now):
    order = dict((g, i) for i, g in enumerate(GROUP_ORDER))
    counts = {}
    for f in facts:
        if f["group"]:
            counts[f["group"]] = counts.get(f["group"], 0) + 1
    groups = [{"name": g, "count": n} for g, n in
              sorted(counts.items(), key=lambda kv: (order.get(kv[0], len(order)), kv[0]))]
    waiting = [f for f in facts if f["group"] == WAITING and f["active_at"] is not None]
    oldest = None
    if waiting:
        f = min(waiting, key=lambda x: x["active_at"])
        oldest = {"name": f["name"], "title": f["title"], "seconds": max(0.0, now - f["active_at"])}
    opened = [f for f in facts if f["pr_state"] == "OPEN" and not f["resolved"]]
    ages = [(now - f["pr_at"], f["name"]) for f in opened if f["pr_at"] is not None]
    old = max(ages) if ages else None
    return {
        "groups": groups,
        "remaining": len([f for f in facts if not f["resolved"] and not f["paused"]]),
        "paused_project": bool((data or {}).get("paused")),
        "oldest_waiting": oldest,
        "stalled": [{"name": f["name"], "title": f["title"], "seconds": f["stalled_for"] * 60.0}
                    for f in facts if f["stalled_for"]],
        "late_waits": [{"name": f["name"], "title": f["title"]} for f in facts if f["waits"] == "late"],
        "open_prs": {"count": len(opened), "oldest_seconds": max(0.0, old[0]) if old else None,
                     "oldest_name": old[1] if old else None},
    }


# --------------------------------------------------------------------------- signaux et verdict

def _signal(key, label, kind, text):
    return {"key": key, "label": label, "kind": kind, "kind_label": _(KIND_LABEL[kind]), "text": text}  # i18n-ok : KIND_LABEL vient de N_()


def _by_thresholds(count, cohort, ok_pct, watch_pct):
    if count * 100 <= ok_pct * cohort:
        return "ok"
    return "watch" if count * 100 <= watch_pct * cohort else "bad"


def _rhythm(tp, cur, last_merge, now, n_total, days_label, periode="7"):
    merged = tp["merged"]
    evo = tp["evolution"]
    day = periode in DAY_PERIODS
    if day:
        text = (_("%s today") if periode == "jour" else _("%s yesterday")) % _plural(merged, "PR merged", "PRs merged")
    else:
        text = _("%s in %s") % (_plural(merged, "PR merged", "PRs merged"), days_label)
        if tp["avg_per_day"] is not None:
            text += _(", %s per day") % _fr(tp["avg_per_day"])
        if evo["available"]:
            ch = evo["change"]
            text += _(", up") if ch > 0.1 else (_(", down") if ch < -0.1 else _(", steady"))
    if n_total == 0:
        return _signal("rhythm", _("Rhythm"), "none", _("no PR merged yet"))
    kind = "ok"
    tail = ""
    if cur["remaining"] > 0 and last_merge is not None:
        age = now - last_merge
        if age > 72 * 3600:
            kind = "bad"
        elif age > 24 * 3600:
            kind = "watch"
        if kind != "ok":
            tail = _(". Last merge %s ago") % _lapse(age)
    drop = False
    if kind == "ok" and evo["available"]:
        if day:
            drop = evo["previous"] >= 5 and merged < evo["previous"] / 2.0
        else:
            drop = evo["ratio"] < 0.5
    if drop:
        kind = "watch"
    if day and evo["available"]:
        text += (_(" (less than half %s)") % _(REF_DE[periode])) if drop else _(" (%d, %s)") % (evo["previous"], evo["ref"])  # i18n-ok : REF_DE vient de N_()
        text += tail
    else:
        text += tail
        if drop:
            text += _(" (less than half %s)") % _(REF_DE[periode])  # i18n-ok : REF_DE vient de N_()
    return _signal("rhythm", _("Rhythm"), kind, text)


def _merge_delay(cur_vals, prev_vals, ref_de=REF_DE["7"]):
    s = summary(cur_vals)
    if s["n"] < 5:
        return _signal("merge_delay", _("Merge delay"), "none",
                       _("not enough data (n = %d)") % s["n"])
    med = s["median"]
    mn = med / 60.0
    kind = "ok" if mn <= 60 else ("watch" if mn <= 240 else "bad")
    text = _("median PR → merge: %s") % _lapse(med)
    ps = summary(prev_vals) if prev_vals is not None else None
    if ps and ps["n"] >= 5 and ps["median"] > 0 and med > 2 * ps["median"]:
        text += _(", more than double %s (%s)") % (_(ref_de), _lapse(ps["median"]))  # i18n-ok : ref_de vient de REF_DE (N_)
        if kind == "ok":
            kind = "watch"
    return _signal("merge_delay", _("Merge delay"), kind, text)


def _rate_signal(key, label, count, cohort, ok_pct, watch_pct, what):
    if cohort < 5:
        return _signal(key, label, "none", _("not enough data (n = %d)") % cohort)
    kind = _by_thresholds(count, cohort, ok_pct, watch_pct)
    return _signal(key, label, kind, _("%d%% of PRs %s (%d of %d)") % (round(100.0 * count / cohort), what, count, cohort))


def _blocks(cur, stall_minutes):
    kind, bits = "ok", []

    def raise_to(k):
        return k if RANK[k] > RANK[kind] else kind

    w = cur["oldest_waiting"]
    if w and w["seconds"] > 30 * 60:
        kind = raise_to("bad" if w["seconds"] > 4 * 3600 else "watch")
        bits.append(_("%s has been waiting for your answer for %s") % (w["name"], _lapse(w["seconds"])))
    for s in cur["stalled"]:
        kind = raise_to("bad" if s["seconds"] >= 3 * stall_minutes * 60 else "watch")
        bits.append(_("%s hasn't moved for %s") % (s["name"], _lapse(s["seconds"])))
    if cur["late_waits"]:
        kind = raise_to("watch")
        bits.append(_plural(len(cur["late_waits"]), "late wait", "late waits"))
    return _signal("blocks", _("Current blockers"), kind, "; ".join(bits) if bits else _("nothing is blocking"))


def _open_prs(cur):
    o = cur["open_prs"]
    if not o["count"]:
        return _signal("open_prs", _("Open PRs"), "ok", _("no open PR"))
    age = o["oldest_seconds"]
    text = _plural(o["count"], "open PR", "open PRs")
    if age is None:
        return _signal("open_prs", _("Open PRs"), "ok", text)
    kind = "bad" if age > 72 * 3600 else ("watch" if age > 24 * 3600 else "ok")
    return _signal("open_prs", _("Open PRs"), kind, _("%s, the oldest for %s") % (text, _lapse(age)))


def verdict(signals, n_total_merged=None, idle=False):
    """(kind, title). Voir l'en-tête du module. n_total_merged : fusions depuis le début ;
    idle : aucun travail ouvert et aucune fusion dans la période."""
    if n_total_merged is not None and n_total_merged < 5:
        return "none", _("Not enough data yet")
    if idle:
        return "idle", _("Idle: nothing in progress")
    if any(s["kind"] == "bad" for s in signals):
        return "bad", _("Stuck")
    n = len([s for s in signals if s["kind"] == "watch"])
    if n:
        return "watch", _("Moving along, with %s to watch") % _plural(n, "point", "points")
    return "ok", _("Going well")


def _verdict_block(signals, n_total, idle):
    kind, title = verdict(signals, n_total, idle)
    if kind == "bad":
        items = [s for s in signals if s["kind"] == "bad"]
    elif kind == "watch":
        items = [s for s in signals if s["kind"] == "watch"]
    elif kind == "none":
        items = [s for s in signals if s["kind"] != "none"]
    else:
        items = []
    return {"kind": kind, "title": title, "items": items}


# --------------------------------------------------------------------------- comparatif

EVENT_KEYS = ("ci_failed", "merge_refused", "blocked", "stalled", "failed_stopped")


def _compare_raw(events, facts):
    """Ce qu'il faut garder d'un projet pour recalculer le comparatif (global_stats concatène)."""
    ev = dict((k, []) for k in EVENT_KEYS)
    for e in events:
        k = "failed_stopped" if e["event"] in ("failed", "stopped") else e["event"]
        if k in ev:
            ev[k].append(e["ts"])
    return {"pr_ts": [f["pr_at"] for f in facts if f["pr_at"] is not None], "events": ev,
            "mc": [(f["merged_at"], f["pr_at"], f["created"], f["tokens_out"]) for f in facts
                   if f["merged_at"] is not None]}


COMPARE_ROWS = (
    ("merged", N_("Merged PRs"), "n", "up"), ("resolved", N_("Resolved tasks"), "n", "up"),
    ("created", N_("Created tasks"), "n", None), ("pr_created", N_("Created PRs"), "n", None),
    ("pr_merge", N_("PR → merge, median"), "s", "down"), ("e2e", N_("End to end, median"), "s", "down"),
    ("ci_failed", N_("CI failures"), "n", "down"), ("merge_refused", N_("Merge refusals"), "n", "down"),
    ("blocked", N_("Permission requests"), "n", None), ("stalled", N_("Stalls"), "n", "down"),
    ("failed_stopped", N_("Child failures or stops"), "n", "down"), ("tokens", N_("Tokens of merged PRs"), "tokens", None),
)


def _trend(available, note, today, same):
    if not available:
        return {"kind": "none", "text": note or ""}
    if today == 0 and same == 0:
        return {"kind": "none", "text": _("No PR merged yesterday by this time or today")}
    diff = today - same
    body = _("%s, against %d at the same time yesterday") % (_plural(today, "PR merged", "PRs merged"), same)
    if abs(diff) <= max(1, int(round(0.1 * same))):
        return {"kind": "flat", "text": _("Same pace as yesterday: %s") % body}
    if diff > 0:
        return {"kind": "up", "text": _("Ahead of yesterday: %s") % body}
    return {"kind": "down", "text": _("Behind yesterday: %s") % body}


def _compare(now, first_ts, raw):
    """Le comparatif « hier et aujourd'hui » (voir l'en-tête du module), sur des valeurs brutes."""
    today = _dt.date.fromtimestamp(now)
    t0 = _midnight(today)
    t1 = _midnight(today + _dt.timedelta(days=1))
    y0 = _midnight(today - _dt.timedelta(days=1))
    cut = same_time_yesterday(now)
    wins = (("today", t0, t1), ("same", y0, cut), ("yesterday", y0, t0))

    def count(ts):
        return dict((k, len([t for t in ts if a <= t < b])) for k, a, b in wins)

    counts = {"merged": count(raw["merged_ts"]), "resolved": count(raw["resolved_ts"]),
              "created": count(raw["created_ts"]), "pr_created": count(raw["pr_ts"])}
    for k in EVENT_KEYS:
        counts[k] = count(raw["events"][k])
    mc = raw["mc"]
    sums, ns = {}, {}
    for key, idx in (("pr_merge", 1), ("e2e", 2)):
        sums[key], ns[key] = {}, {}
        for k, a, b in wins:
            sm = summary([m[0] - m[idx] for m in mc if a <= m[0] < b and m[idx] is not None])
            sums[key][k], ns[key][k] = sm["median"], sm["n"]
    counts["tokens"] = {}
    for k, a, b in wins:
        inwin = [m for m in mc if a <= m[0] < b]
        vals = [m[3] for m in inwin if m[3] is not None]
        # None (tiret) si des fusions existent mais qu'aucune n'a de tokens connus
        counts["tokens"][k] = sum(vals) if vals else (0 if not inwin else None)
    rows = []
    for key, label, unit, better in COMPARE_ROWS:
        vals = sums[key] if key in sums else counts[key]
        diff = vals["today"] - vals["same"] if vals["today"] is not None and vals["same"] is not None else None
        rows.append({"key": key, "label": _(label), "unit": unit, "better": better, "today": vals["today"],  # i18n-ok : COMPARE_ROWS vient de N_()
                     "same": vals["same"], "yesterday": vals["yesterday"], "n": ns.get(key), "diff": diff})
    available = first_ts is not None and first_ts < t0
    note = None
    if not available:
        note = _("the project didn't exist yesterday")
    elif first_ts > y0:
        note = _("the project started yesterday: yesterday is not complete")
    m = counts["merged"]
    return {
        "now": now, "today_start": t0, "yesterday_start": y0, "cut": cut, "available": available, "note": note,
        "trend": _trend(available, note, m["today"], m["same"]), "rows": rows,
        "series": {"today": sorted(secs_of_day(t) for t in raw["merged_ts"] if t0 <= t < t1),
                   "yesterday": sorted(secs_of_day(t) for t in raw["merged_ts"] if y0 <= t < t0),
                   "now_offset": secs_of_day(now)},
    }


# --------------------------------------------------------------------------- projet

def _usage_file(coord):
    d = _read_json(os.path.join(coord, "usage.json"))
    if not isinstance(d, dict):
        return None
    cost = d.get("cost") if isinstance(d.get("cost"), dict) else {}
    usd, ms = cost.get("total_cost_usd"), cost.get("total_duration_ms")
    return {"cost_usd": usd if isinstance(usd, (int, float)) else None,
            "session_seconds": ms / 1000.0 if isinstance(ms, (int, float)) else None,
            "session_id": d.get("session_id") if isinstance(d.get("session_id"), str) else None}


def project_stats(coord, data, now, periode="7", stall_minutes=STALL_MINUTES, birth=None):
    """Toutes les statistiques d'un projet (voir l'en-tête du module pour chaque clé)."""
    p = _norm(periode)
    events = parse_events(os.path.join(coord, "events.log"))
    facts = child_facts(coord, data, events, birth)
    merges = merged_events(events)
    merged_ts = [m["ts"] for m in merges]
    created_ts = [f["created"] for f in facts if f["created"] is not None]
    # date de repli d'une tâche résolue sans fichier RESOLVED : la fusion de sa PR
    resolved_ts = [f["resolved_at"] if f["resolved_at"] is not None else f["merged_at"]
                   for f in facts if f["resolved"] and (f["resolved_at"] is not None or f["merged_at"] is not None)]
    firsts = created_ts + [e["ts"] for e in events]
    first_ts = min(firsts) if firsts else None
    win = windows(now, p, first_ts)
    start, end, prev_start, days = win
    unknown = len([f for f in facts if f["pr_state"] == "MERGED" and f["merged_at"] is None])
    cur = _current(facts, data, now)
    tp, per_day = _throughput(p, now, win, first_ts, merged_ts, created_ts, resolved_ts, cur["remaining"], unknown)
    n_total = len(merges) + unknown

    done = [f for f in facts if _in(f["merged_at"], start, end)]
    vals, relaunched = _delay_values(done)
    delays = _delays_block(vals, relaunched)
    prev_vals = None
    ref = reference(now, p, win)
    if ref is not None:
        prev_vals = _delay_values([f for f in facts if _in(f["merged_at"], ref[0], ref[1])])[0]["pr_merge"]

    cohort = [f for f in facts if _in(f["pr_at"], start, end)]
    quality = _quality(cohort, events, start, end)

    tok_vals = [f["tokens_out"] for f in done if f["tokens_out"] is not None]
    usage = {"tokens": summary(tok_vals), "coordinator": _usage_file(coord)}

    repos = {}
    for m in merges:
        r = repo_of(m["url"])
        if r and _in(m["ts"], start, end):
            repos.setdefault(r, {"merged": 0, "done": [], "cohort": []})["merged"] += 1
    for f in done:
        if f["repo"]:
            repos.setdefault(f["repo"], {"merged": 0, "done": [], "cohort": []})["done"].append(f)
    for f in cohort:
        if f["repo"]:
            repos.setdefault(f["repo"], {"merged": 0, "done": [], "cohort": []})["cohort"].append(f)
    by_repo = []
    if len(repos) >= 2:
        for r, v in repos.items():
            pm = [f["merged_at"] - f["pr_at"] for f in v["done"] if f["pr_at"] is not None]
            ci = len([f for f in v["cohort"] if f["ci_failed"] > 0])
            by_repo.append({"repo": r, "merged": v["merged"], "pr_to_merge": summary(pm),
                            "ci_failed_count": ci, "ci_failed_share": _share(ci, len(v["cohort"])),
                            "n": len(v["cohort"])})
        by_repo.sort(key=lambda x: (-x["merged"], x["repo"]))

    e2e = [f for f in done if f["created"] is not None and f["merged_at"] - f["created"] >= 0]
    longest = [{"name": f["name"], "title": f["title"], "seconds": f["merged_at"] - f["created"],
                "pr_url": f["pr_url"]} for f in sorted(e2e, key=lambda f: f["merged_at"] - f["created"], reverse=True)[:5]]
    tokened = [f for f in done if f["tokens_out"]]
    greediest = [{"name": f["name"], "title": f["title"], "tokens": f["tokens_out"], "pr_url": f["pr_url"]}
                 for f in sorted(tokened, key=lambda f: f["tokens_out"], reverse=True)[:5]]

    signals = [
        _rhythm(tp, cur, max(merged_ts) if merged_ts else None, now, n_total, "%d %s" % (tp["effective_days"], i18n.day_unit()), p),
        _merge_delay(vals["pr_merge"], prev_vals, REF_DE.get(p, REF_DE["7"])),
        _rate_signal("ci", _("CI"), quality["ci_failed"]["count"], quality["cohort"], 35, 60, _("had a CI failure")),
        _rate_signal("refusals", _("Merge refusals"), quality["merge_refused"]["count"], quality["cohort"],
                     20, 40, _("had a merge refusal")),
        _blocks(cur, stall_minutes),
        _open_prs(cur),
    ]
    idle = cur["remaining"] == 0 and tp["merged"] == 0
    raw = {"first_ts": first_ts, "merged_ts": merged_ts, "created_ts": created_ts,
           "resolved_ts": resolved_ts, "delays": vals, "relaunched": relaunched, "tokens": tok_vals,
           "unknown": unknown}
    raw.update(_compare_raw(events, facts))
    return {
        "periode": p, "now": now, "start": start, "end": end, "days": days, "n_total_merged": n_total,
        "throughput": tp, "per_day": per_day, "delays": delays, "quality": quality, "current": cur,
        "usage": usage, "by_repo": by_repo, "longest": longest, "greediest": greediest,
        "signals": signals, "verdict": _verdict_block(signals, n_total, idle),
        "compare": _compare(now, first_ts, raw), "raw": raw,
    }


# --------------------------------------------------------------------------- global

def _top_merge(items, key, field):
    rows = []
    for slug, st in items:
        for r in st[key]:
            d = dict(r)
            d["project"] = slug
            rows.append(d)
    rows.sort(key=lambda r: r[field], reverse=True)
    return rows[:5]


def global_stats(items, now, periode="7"):
    """Cumul de plusieurs projets : items = [(slug, project_stats)]. Voir l'en-tête du module."""
    p = _norm(periode)
    firsts = [st["raw"]["first_ts"] for __, st in items if st["raw"]["first_ts"] is not None]
    first_ts = min(firsts) if firsts else None
    win = windows(now, p, first_ts)
    start, end, prev_start, days = win
    cat = lambda k: [t for __, st in items for t in st["raw"][k]]
    remaining = sum(st["current"]["remaining"] for __, st in items)
    unknown = sum(st["raw"]["unknown"] for __, st in items)
    tp, per_day = _throughput(p, now, win, first_ts, cat("merged_ts"), cat("created_ts"), cat("resolved_ts"),
                              remaining, unknown)
    vals = dict((k, []) for k, __ in STEPS)
    for __, st in items:
        for k in vals:
            vals[k].extend(st["raw"]["delays"][k])
    delays = _delays_block(vals, sum(st["raw"]["relaunched"] for __, st in items))
    quality = _merge_quality([st["quality"] for __, st in items])

    groups = {}
    for __, st in items:
        for g in st["current"]["groups"]:
            groups[g["name"]] = groups.get(g["name"], 0) + g["count"]
    order = dict((g, i) for i, g in enumerate(GROUP_ORDER))
    cur = {
        "groups": [{"name": g, "count": n} for g, n in
                   sorted(groups.items(), key=lambda kv: (order.get(kv[0], len(order)), kv[0]))],
        "remaining": remaining,
        "open_prs": {"count": sum(st["current"]["open_prs"]["count"] for __, st in items),
                     "oldest_seconds": max([st["current"]["open_prs"]["oldest_seconds"] for __, st in items
                                            if st["current"]["open_prs"]["oldest_seconds"] is not None] or [None]),
                     "oldest_name": None},
        "stalled_count": sum(len(st["current"]["stalled"]) for __, st in items),
    }
    costs = [st["usage"]["coordinator"]["cost_usd"] for __, st in items
             if st["usage"]["coordinator"] and st["usage"]["coordinator"]["cost_usd"] is not None]
    usage = {"tokens": summary(_cat_tokens(items)),
             "coordinator": {"cost_usd": sum(costs), "session_seconds": None, "session_id": None} if costs else None}

    active = [(s, st) for s, st in items if st["verdict"]["kind"] in RANK]
    signals = []
    for s, st in active:
        for sig in st["signals"]:
            d = dict(sig)
            d["project"] = s
            d["label"] = _("%s: %s") % (s, sig["label"])
            signals.append(d)
    n_total = sum(st["n_total_merged"] for __, st in items)
    if active:
        kind, title = verdict(signals)
        verdict_ = {"kind": kind, "title": title, "items": [s for s in signals if s["kind"] == kind] if kind in ("bad", "watch") else []}
    else:
        idle = items and all(st["verdict"]["kind"] == "idle" for __, st in items)
        if idle:
            verdict_ = {"kind": "idle", "title": _("Idle: nothing in progress"), "items": []}
        else:
            verdict_ = {"kind": "none", "title": _("Not enough data yet"), "items": []}
    rows = []
    for s, st in items:
        rows.append({"slug": s, "verdict": {"kind": st["verdict"]["kind"], "title": st["verdict"]["title"]},
                     "merged": st["throughput"]["merged"], "avg_per_day": st["throughput"]["avg_per_day"],
                     "previous": st["throughput"]["evolution"]["previous"],
                     "pr_to_merge": st["delays"]["steps"][4]["summary"],
                     "ci_failed_share": st["quality"]["ci_failed"]["share"], "cohort": st["quality"]["cohort"],
                     "remaining": st["current"]["remaining"]})
    return {
        "periode": p, "now": now, "start": start, "end": end, "days": days, "n_total_merged": n_total,
        "throughput": tp, "per_day": per_day, "delays": delays, "quality": quality, "current": cur,
        "usage": usage, "longest": _top_merge(items, "longest", "seconds"),
        "greediest": _top_merge(items, "greediest", "tokens"),
        "signals": signals, "verdict": verdict_, "projects": rows,
        "compare": _compare(now, first_ts, {
            "merged_ts": cat("merged_ts"), "resolved_ts": cat("resolved_ts"), "created_ts": cat("created_ts"),
            "pr_ts": cat("pr_ts"), "mc": [m for __, st in items for m in st["raw"]["mc"]],
            "events": dict((k, [t for __, st in items for t in st["raw"]["events"][k]]) for k in EVENT_KEYS)}),
    }


def _cat_tokens(items):
    return [t for __, st in items for t in st["raw"]["tokens"]]


_SHORT = {"ok": N_("going well"), "watch": N_("points to watch"), "bad": N_("stuck"),
          "none": N_("not enough data yet"), "idle": N_("idle")}


def summary_line(gstats, now=None):
    """Résumé de l'accueil : « 18 PR fusionnées aujourd'hui · on avance bien »."""
    cols = gstats["per_day"]["columns"]
    today = next((c["n"] for c in cols if c["today"]), 0)
    cmp_ = gstats.get("compare")
    row = next((r for r in (cmp_ or {}).get("rows", []) if r["key"] == "merged"), None)
    if cmp_ and cmp_.get("available") and row and row.get("today") is not None:
        today = row["today"]
    left = _("no PR merged today") if today == 0 else _("%s today") % _plural(today, "PR merged", "PRs merged")
    if cmp_ and cmp_.get("available"):
        same = row["same"] if row else None
        if same is not None:
            left += _(", against %d yesterday at the same time") % same if same else _(", none yesterday at the same time")
    kind = gstats["verdict"]["kind"]
    if kind == "watch":
        n = len(gstats["verdict"].get("items") or [])
        right = _("%s to watch") % (_plural(n, "point", "points") if n else _("some points"))
    else:
        right = _(_SHORT.get(kind, ""))  # i18n-ok : _SHORT vient de N_()
    return "%s · %s" % (left, right)


# --------------------------------------------------------------------------- marge de la semaine

_WEEK = 7 * 86400


def _epoch(v):
    """Instant en epoch : nombre tel quel, ISO avec ou sans fuseau (naïf = heure locale), sinon None."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(v) else None
    if not isinstance(v, str) or not v.strip():
        return None
    s = v.strip()
    if s[-1] in "zZ":
        s = s[:-1] + "+00:00"
    s = re.sub(r"(\.\d+)", lambda m: (m.group(1) + "000000")[:7], s, count=1)
    try:
        d = _dt.datetime.fromisoformat(s)
        return time.mktime(d.timetuple()) if d.tzinfo is None else d.timestamp()
    except (ValueError, OverflowError):
        return None


def _long(ts):
    """« samedi 12 décembre vers 14:00 » (jamais relatif)."""
    d = _dt.datetime.fromtimestamp(ts)
    return _("%s around %02d:%02d") % (i18n.date_text(d, weekday=True), d.hour, d.minute)


def _when(ts, now):
    """« aujourd'hui vers 13:20 », « demain vers 03:10 », sinon la date en toutes lettres."""
    gap = (_dt.datetime.fromtimestamp(ts).date() - _dt.datetime.fromtimestamp(now).date()).days
    if gap == 0:
        return _("today around %s") % _long(ts)[-5:]
    if gap == 1:
        return _("tomorrow around %s") % _long(ts)[-5:]
    return _long(ts)


def launched_count(items):
    """Enfants lancés, tous projets : ceux dont le groupe n'est ni « Résolu » ni « Pas encore lancé ».
    `items` : les project_stats, ou des couples (slug, project_stats)."""
    n = 0
    for it in items or []:
        st = it[1] if isinstance(it, (tuple, list)) else it
        for g in ((st or {}).get("current") or {}).get("groups") or []:
            if g.get("name") not in NOT_OPEN:
                n += int(g.get("count") or 0)
    return n


def _setting(setting):
    """(mode, fixed) : la valeur fixe n'est gardée que si c'est un entier de 50 à 100."""
    s = setting if isinstance(setting, dict) else {}
    f = s.get("fixed")
    f = f if isinstance(f, int) and not isinstance(f, bool) and 50 <= f <= 100 else None
    return ("fixe" if s.get("mode") == "fixe" and f is not None else "auto"), f  # i18n-ok : identifiant (mode de marge.json)


def auto_threshold(n_open, cost):
    """Seuil suggéré : de quoi finir chaque enfant lancé, plus le prochain, avec la marge SAFETY."""
    return int(max(0, min(98, math.floor(100 - (n_open + 1) * cost * SAFETY + 1e-9))))


def _can_launch(pct, mode, fixed, cost, n_open, limit=None):
    if limit is None:
        limit = fixed if mode == "fixe" else auto_threshold(n_open, cost)
    if pct > limit:  # au-delà du seuil appliqué (en auto, borné à 98) : plus aucun lancement
        return 0
    if mode == "fixe":
        room = math.floor((fixed - pct) / cost + 1e-9)
    else:
        room = math.floor((100 - pct) / (cost * SAFETY) + 1e-9)
    return int(max(0, room - n_open))


def _name(a):
    label = a.get("label")
    return _("account %s (%s)") % (a.get("number"), label) if label else _("account %s") % a.get("number")


def _cap(s):
    return s[:1].upper() + s[1:]


def _sum_points(history, accounts, since, now):
    """Hausses de pourcentage de tous les comptes depuis `since` (une nouvelle semaine repart de 0)."""
    points = 0.0
    for num in set(str(h["n"]) for h in history):
        rows = sorted((h["t"], h["pct"], h["reset"]) for h in history if str(h["n"]) == num and since <= h["t"] <= now)
        a = next((x for x in accounts if str(x["number"]) == num), None)
        if a is not None and a["pct"] is not None and a["reset"] is not None and not a["stale"]:
            rows.append((now, a["pct"], a["reset"]))
        for before, after in zip(rows, rows[1:]):
            if abs(after[2] - before[2]) <= 60:
                points += max(0.0, after[1] - before[1])
            else:
                points += after[1]
    return points


def _cost(accounts, history, merged, now, switch):
    first = min([h["t"] for h in history]) if history else None
    out = {"per_task": None, "points": 0.0, "merged": 0, "since": None, "basis": None, "note": None, "text": ""}
    if first is not None and now - first >= 86400:
        since = max(first, now - _WEEK)
        out.update(basis="historique", since=since, points=_sum_points(history, accounts, since, now))
    else:
        a = next((x for x in accounts if x["active"] and x["pct"] is not None and x["reset"] is not None), None)
        if a is None:
            out["note"] = _("the active account isn't measured")
        elif a["reset_pending"]:
            out["note"] = _("the account has just been reset")
        else:
            ws = a["week_start"]
            moved = [t for t in ([switch[1]] if switch and str(switch[0]) == str(a["number"]) else [])
                     if t > ws]
            moved += [h["t"] for h in history if h["active"] and str(h["n"]) != str(a["number"]) and h["t"] > ws]
            if moved:
                out["note"] = _("not enough measurements since the account change on %s") % _long(max(moved))
            else:
                out.update(basis="semaine", since=ws, points=a["pct"])
    if out["since"] is not None:
        out["merged"] = len([t for t in merged if out["since"] <= t <= now])
        if out["merged"] < 5:
            out["note"] = _("not enough merges since %s (n = %d)") % (_long(out["since"]), out["merged"])
        elif out["points"] <= 0:
            out["note"] = _("%s%% measured for %s: too little to estimate") % (_fr(out["points"], 0), _plural(out["merged"], "PR merged", "PRs merged"))
        else:
            out["per_task"] = out["points"] / out["merged"]
    if out["per_task"] is not None:
        out["text"] = (_("A merged task costs %s%% of the weekly limit on average: %s%% for %s since %s, "
                         "all included (coordinators, children and your other sessions on the same account).")
                       % (_fr(out["per_task"]), _fr(out["points"], 0),
                          _plural(out["merged"], "PR merged", "PRs merged"), _long(out["since"])))
    elif out["merged"] >= 5 and out["points"] <= 0:
        out["text"] = _("%s; default cost: %s%% per task.") % (out["note"], _fr(TASK_COST_DEFAULT))
    else:
        out["text"] = (_("The cost of a task isn't known yet: %s. Default cost, for lack of a measurement: %s%% per task.")
                       % (out["note"], _fr(TASK_COST_DEFAULT)))
    return out


def _account_base(a, now):
    pct = a.get("weekPct")
    pct = float(pct) if isinstance(pct, (int, float)) and not isinstance(pct, bool) and math.isfinite(pct) else None
    reset = _epoch(a.get("weekResetsAt"))
    pending = False
    if pct is not None and reset is not None and reset <= now:
        pending, pct = True, 0.0
        reset += _WEEK * math.ceil((now - reset) / _WEEK + 1e-9)
    ws = reset - _WEEK if reset is not None else None
    age = a.get("staleAge")
    status = a.get("status") if isinstance(a.get("status"), str) else None
    return {
        "number": a.get("number"), "label": a.get("label") or None, "active": bool(a.get("active")),
        "usable": not a.get("disabled") and status != "relogin_required", "disabled": bool(a.get("disabled")),
        "status": status, "pct": pct, "reset": reset, "week_start": ws,
        "elapsed": min(1.0, max(0.0, (now - ws) / _WEEK)) if ws is not None else None,
        "reset_pending": pending, "stale": bool(a.get("stale")),
        "stale_age": float(age) if isinstance(age, (int, float)) and not isinstance(age, bool) else None,
    }


def _number_key(a):
    n = a["number"]
    return (not a["active"], 0, n, "") if isinstance(n, int) else (not a["active"], 1, 0, str(n))


def _account_detail(a, history, limit, cost, now):
    """Rythme, échéances, marges, courbe et projection d'un compte (a est modifié)."""
    pct, reset, ws = a["pct"], a["reset"], a["week_start"]
    rows = sorted((h["t"], h["pct"], h["active"]) for h in history
                  if str(h["n"]) == str(a["number"]) and reset is not None and abs(h["reset"] - reset) <= 60 and h["t"] <= now)
    mine = [(t, p) for t, p, _on in rows]
    hours = (now - ws) / 3600.0 if ws is not None else 0
    pending = a["reset_pending"]  # pas de rythme ni de projection tant que la nouvelle semaine n'est pas mesurée
    a["rate_week"] = pct / hours if pct is not None and hours >= 1 and not pending else None
    a["rate_recent"] = a["recent_hours"] = None
    if a["active"] and pct is not None and ws is not None and not pending:
        # La fenêtre : 6 h au plus, et depuis que ce compte est actif (premier relevé actif après le dernier inactif).
        begin = now - 6 * 3600
        off = max([t for t, _p, on in rows if not on], default=None)
        if off is not None:
            begin = max(begin, min([t for t, _p, on in rows if on and t > off], default=now))
        cand = [(t, p) for t, p in mine if t >= begin]
        if ws >= begin:
            cand.append((ws, 0.0))
        if cand:
            t0, p0 = min(cand)
            if now - t0 >= 2 * 3600:
                a["recent_hours"] = (now - t0) / 3600.0
                a["rate_recent"] = max(0.0, (pct - p0) / a["recent_hours"])
    a["rate"] = a["basis"] = None
    if a["active"]:
        a["rate"] = a["rate_recent"] if a["rate_recent"] is not None else a["rate_week"]
        a["basis"] = None if a["rate"] is None else ("recent" if a["rate_recent"] is not None else "semaine")
    rate = a["rate"]

    def reach(level):
        if pct is None or reset is None or rate is None or rate <= 0 or pct >= level:
            return None
        at = now + (level - pct) / rate * 3600
        return at if at <= reset else None

    a["at_limit"], a["at_full"] = reach(limit), reach(100)
    a["lasts"] = None if pct is None or rate is None else (False if pct >= 100 else a["at_full"] is None)
    a["room_limit"] = max(0.0, limit - pct) if pct is not None else None
    a["room_full"] = max(0.0, 100 - pct) if pct is not None else None
    per = cost["per_task"]
    c = per if per else TASK_COST_DEFAULT
    a["cost_default"] = not per
    for key, room in (("tasks_limit", a["room_limit"]), ("tasks_full", a["room_full"])):
        a[key] = int(math.floor(room / c + 1e-9)) if room is not None and c > 0 else None
    a["series"], a["projection"] = [], None
    if pct is not None and ws is not None:
        pts = {}
        for t, p in mine:
            if ws < t < now:
                pts[t] = [t, p, True]
        fresh = any(abs(t - now) < 1 for t, _p in mine) or any(
            p == pct and now - t <= 3600 for t, p in mine)
        pts.pop(now, None)
        a["series"] = [[ws, 0.0, False]] + [pts[t] for t in sorted(pts)] + [[now, pct, fresh]]
        if a["active"] and rate and rate > 0 and pct < 100 and reset is not None:
            end = min(a["at_full"] or reset, reset)
            a["projection"] = [[now, pct], [end, min(100.0, pct + rate * (end - now) / 3600.0)]]


def consumption(accounts, history, merged_ts, open_children, now, switch=None, setting=None):
    """La marge de la semaine (voir l'en-tête du module)."""
    rows = [_account_base(a, now) for a in accounts or [] if isinstance(a, dict)]
    rows.sort(key=_number_key)
    hist = []
    for h in history or []:
        try:
            t, pct, reset = float(h["t"]), float(h["pct"]), float(h["reset"])
            hist.append({"t": t, "n": h["n"], "pct": pct, "reset": reset, "active": bool(h.get("active"))})
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    hist.sort(key=lambda h: h["t"])
    merged = sorted(float(t) for t in merged_ts or [])
    n_open = max(0, int(open_children or 0))
    mode, fixed = _setting(setting)

    cost = _cost(rows, hist, merged, now, switch)
    per = cost["per_task"]
    c = per if per else TASK_COST_DEFAULT
    cost_default = not per
    suggested = auto_threshold(n_open, c)
    limit = fixed if mode == "fixe" else suggested
    how = _("set by you") if mode == "fixe" else _("automatic, for %s") % _plural(n_open, "launched child", "launched children")

    def room(a):
        return _can_launch(a["pct"], mode, fixed, c, n_open, limit) if a["pct"] is not None else None

    for a in rows:
        _account_detail(a, hist, limit, cost, now)
        a["can_launch"] = room(a)
    active = next((a for a in rows if a["active"]), None)
    shown = active if active is not None and active["pct"] is not None else None
    n_active = room(shown) if shown else None
    # Un compte périmé n'est jamais proposé comme relais : sa mesure peut avoir changé depuis.
    other = [(a["can_launch"], a) for a in rows if a is not active and a["usable"] and not a["stale"] and a["pct"] is not None]
    other = [(n, a) for n, a in other if n >= 1]
    best = max(other, key=lambda x: (x[0], -rows.index(x[1])), default=None)
    relay = (_("%s, at %s%%, would still allow %d") % (_cap(_name(best[1])), _fr(best[1]["pct"]), best[0])) if best else None

    def why(a, verdict):
        """Pourquoi un compte n'a plus de lancement : « il est à 91 %, au-delà du seuil… » (launch.text) ou
        « le compte 2 a passé le seuil… » (verdict). Trois états : sous, au seuil, au-dessus."""
        p, name = a["pct"], _name(a)
        if p >= 100:
            return _("%s has reached its weekly limit") % name if verdict else _("it has reached its weekly limit")
        if p > limit:
            return (_("%s is past the %d%% threshold (%s)") % (name, limit, how) if verdict
                    else _("it is at %s%%, past the %d%% threshold (%s)") % (_fr(p), limit, how))
        if p == limit:
            return _("%s is at the %d%% threshold (%s)") % (name, limit, how) if verdict else _("it is at the %d%% threshold (%s)") % (limit, how)
        if mode == "fixe" and n_open > 0 and p + n_open * c >= limit:
            if n_open == 1:
                return (_("the launched child should already take %s to %s%%, past the %d%% threshold (%s)")
                        % (name, _fr(p + n_open * c), limit, how))
            return (_("the %d launched children should already take %s to %s%%, past the %d%% threshold (%s)")
                    % (n_open, name, _fr(p + n_open * c), limit, how))
        if verdict:
            return _("%s has no room left for one more child before the %d%% threshold (%s)") % (name, limit, how)
        return _("it has no room left for one more child before the %d%% threshold (%s)") % (limit, how)

    def stale_note(a):
        return _(" Measured %s ago.") % _lapse(a["stale_age"]) if a["stale"] and a["stale_age"] is not None else (
            _(" Old measurement.") if a["stale"] else "")

    text = _("The weekly limit isn't measured: apply the rule of 80%.")
    if active is not None and active["pct"] is None and any(a["pct"] is not None for a in rows):
        text = _("The active account's limit isn't measured: apply the rule of 80%.")
    elif active is None and any(a["pct"] is not None for a in rows):
        text = _("The active account isn't recognized: apply the rule of 80%.")
    if shown is not None:
        who, p = _name(shown), shown["pct"]
        if n_active >= 1:
            if p == limit:
                text = (_("You can still launch %s on %s, then no more: it is at the %d%% threshold (%s).")
                        % (_plural(n_active, "child", "children"), who, limit, how))
            else:
                text = (_("You can still launch %s on %s: threshold %d%% (%s), the account is at %s%%.")
                        % (_plural(n_active, "child", "children"), who, limit, how, _fr(p)))
        else:
            text = _("Don't launch any more children on %s: %s.") % (who, why(shown, False))
            if relay:
                text += _(" %s: switch to it from the home page.") % relay
        text += stale_note(shown)
        if cost_default:
            text += _(" Cost per task: %s%% by default, for lack of a measurement.") % _fr(c)
    launch = {"mode": mode, "threshold": int(limit), "suggested": suggested, "fixed": fixed, "open": n_open,
              "cost": float(c), "cost_default": cost_default, "safety": SAFETY,
              "pct": shown["pct"] if shown else None, "account": _name(shown) if shown else None,
              "can_launch": n_active,
              "switch_to": best[1]["number"] if best and n_active == 0 else None,
              "switch_label": (best[1]["label"] if best and n_active == 0 else None), "text": text, "at": now}

    measured = [a for a in rows if a["pct"] is not None]
    wait = _(" For now, the %d%% rule applies.") % 80
    verdict = {"kind": "none", "title": _("No measurement"), "text": _("The weekly limit isn't measured yet.") + wait,
               "can_launch": None, "switch_to": None}
    if measured and shown is None:
        if active is None:
            verdict.update(title=_("Unknown active account"), text=_("The active account isn't recognized."))
        else:
            verdict.update(title=_("Active account not measured"), text=_("The active account's limit isn't measured."))
        verdict["text"] += (" %s." % relay if relay else "") + wait
    elif shown is not None:
        verdict["can_launch"] = n_active
        p = shown["pct"]
        if n_active == 0:
            if best:
                verdict.update(kind="watch", title=_("Switch account"), switch_to=best[1]["number"],
                               text=_("%s: the coordinator won't launch any more children. %s: switch to it from the home page.")
                               % (_cap(why(shown, True)), relay))
            else:
                usable = [a for a in rows if a["usable"] and a["reset"] is not None]
                first = min(usable, key=lambda a: a["reset"], default=None)
                hidden = any(not a["usable"] and a["pct"] is not None and a["can_launch"] >= 1 for a in rows)
                every = [a for a in rows if a["usable"]]
                if every and all(a["pct"] is not None and a["pct"] > limit for a in every):
                    head = _("All usable accounts have passed the threshold.") if hidden else _("All accounts have passed the threshold.")
                    if p >= 100:
                        head = "%s. %s" % (_cap(why(shown, True)), head)
                else:
                    head = _("No usable account has room for one more child before its threshold. %s.") % _cap(why(shown, True))
                verdict.update(kind="bad", title=_("Wait for the reset"),
                               text=head + (_(" The first to start again: %s, %s.") % (_name(first), _when(first["reset"], now)) if first else ""))
        else:
            head = _("You can still launch %s.") % _plural(n_active, "child", "children")
            ending = _(" Then %s, at %s%%, can take over.") % (_name(best[1]), _fr(best[1]["pct"])) if best else ""
            if p == limit:  # au seuil pile : on peut encore lancer, puis plus rien
                head = _("%s is at the %d%% threshold: you can still launch %s, then no more.") % (
                    _cap(_name(shown)), limit, _plural(n_active, "child", "children"))
                if shown["at_full"] is not None:
                    head += _(" At the current pace (%s%% per hour), it reaches 100%% %s.") % (_fr(shown["rate"]), _when(shown["at_full"], now))
                verdict.update(kind="watch", title=_("Tight margin"), text=head + ending)
            elif shown["at_limit"] is not None:
                verdict.update(kind="watch", title=_("Tight margin"),
                               text=_("%s At the current pace (%s%% per hour), %s reaches the %d%% threshold %s, before its "
                                      "reset (%s).%s") % (head, _fr(shown["rate"]), _name(shown), limit,
                                                              _when(shown["at_limit"], now), _when(shown["reset"], now), ending))
            else:
                if shown["rate"] is not None and shown["reset"] is not None:
                    more = (_(" At the current pace, %s stays under the threshold until its reset (%s).")
                            % (_name(shown), _when(shown["reset"], now)))
                else:
                    more = _(" %s is at %s%%.") % (_cap(_name(shown)), _fr(p))
                verdict.update(kind="ok", title=_("You can launch children"), text=head + more)
        verdict["text"] += stale_note(shown)
    return {"launch": launch, "accounts": rows, "cost": cost, "open": n_open, "verdict": verdict,
            "since_first": hist[0]["t"] if hist else None, "now": now}


# --------------------------------------------------------------------------- cache

_CACHE = {}
_LOCK = threading.Lock()


def _signature(coord):
    def one(path, size=False):
        try:
            st = os.stat(path)
            return (st.st_size, st.st_mtime_ns) if size else st.st_mtime_ns
        except OSError:
            return None
    return (one(os.path.join(coord, "events.log"), True), one(os.path.join(coord, "overview.json")),
            one(os.path.join(coord, "children")))


def cached(coord, data, now, periode="7", stall_minutes=STALL_MINUTES):
    """project_stats avec cache : une entrée par (coord, periode), valable une minute tant que
    events.log, overview.json, children/ et l'état des enfants dans data ne changent pas."""
    p = _norm(periode)
    # L'état des enfants : le front le corrige de ce que le suivi n'a pas encore vu (une réponse que tu viens de donner).
    kids = hash(tuple((c.get("name"), c.get("group")) for c in (data or {}).get("children") or [] if isinstance(c, dict)))
    key = (coord, p, int(now // 60), _signature(coord), kids, i18n.lang())  # la langue : les textes sont déjà traduits
    with _LOCK:
        hit = _CACHE.get((coord, p))
        if hit and hit[0] == key:
            return hit[1]
        res = project_stats(coord, data, now, p, stall_minutes)
        _CACHE[(coord, p)] = (key, res)
        return res
