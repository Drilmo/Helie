#!/usr/bin/env python3
"""Mise en page du front de suivi : une feuille de style et les fonctions qui fabriquent les pages.

Aucune logique ici. Les fonctions reçoivent des données simples et renvoient du HTML.
Le langage visuel reprend celui de l'application mobile Claude, avec une seule échelle
d'espacements (4 8 12 16 20 24 32 40) et de tailles (13 15 17 22), et deux graisses.
Trois idées tiennent la mise en page :
  - une barre globale, présente sur toutes les pages : la limite de la semaine du compte
    actif avec son repère de rythme, et ce qui attend une réponse ;
  - un seul gabarit pour tout ce qui est de premier rang, la « ligne » : signe d'état, titre,
    âge à droite, statut grisé, puis un filet coudé vers ce qui en dépend (pastilles, action) ;
  - des fils de discussion (coordinateur, enfants) avec une zone de réponse.
"""
import datetime
import hashlib
import html
import json
import math
import os
import re
import sys
import time
import unicodedata
import urllib.parse
import zlib

import i18n
from i18n import _, N_, p_  # noqa: F401  (le code s'écrit en anglais ; voir docs/i18n.md)

e = html.escape

# Ordre d'urgence des états, et le genre de signe de chacun.
GROUPS = [
    ("En attente de toi", "wait"),  # i18n-ok : groupe d'overview.json
    ("Prêt pour relecture", "ready"),  # i18n-ok : groupe d'overview.json
    ("En cours", "run"),  # i18n-ok : groupe d'overview.json
    ("Chez le coordinateur", "relay"),  # i18n-ok : groupe d'overview.json
    ("En cours de fusion", "merge"),  # i18n-ok : groupe d'overview.json
    ("Attend une autre PR", "after"),  # i18n-ok : groupe d'overview.json
    ("Arrêté", "stop"),  # i18n-ok : groupe d'overview.json
    ("En pause", "held"),  # i18n-ok : groupe d'overview.json
    ("Inactif", "idle"),  # i18n-ok : groupe d'overview.json
    ("Pas encore lancé", "idle"),  # i18n-ok : groupe d'overview.json
    ("Résolu", "done"),  # i18n-ok : groupe d'overview.json
]
KIND = dict(GROUPS)
GROUP_LABELS = {  # i18n-ok : les clés sont les groupes d'overview.json (identifiants) ; voir group_label()
    "En attente de toi": N_("Waiting on you"), "Prêt pour relecture": N_("Ready for review"), "En cours": N_("In progress"),  # i18n-ok : clés
    "Chez le coordinateur": N_("With the coordinator"), "En cours de fusion": N_("Merging"),  # i18n-ok : clés
    "Attend une autre PR": N_("Waiting for another PR"), "Arrêté": N_("Stopped"), "En pause": N_("Paused"),  # i18n-ok : clés
    "Inactif": N_("Idle"), "Pas encore lancé": N_("Not started yet"), "Résolu": N_("Resolved"),  # i18n-ok : clés
}


def group_label(group):
    """Le libellé d'un groupe d'overview.json (« En attente de toi ») dans la langue d'Helie ; un groupe inconnu tel quel."""
    return _(GROUP_LABELS[group]) if group in GROUP_LABELS else group  # i18n-ok : libellé venu de N_()
CLOSED_BY_DEFAULT = {"Résolu"}  # i18n-ok : groupe d'overview.json
SIGNS = {  # genre -> (dessin, couleur)
    "wait": ("attend", "c-ambre"), "ready": ("relire", "c-vert"), "run": ("cours", "c-calme tourne"),  # i18n-ok : nom de dessin (sprite)
    "merge": ("fusion", "c-violet"), "after": ("fusion", "c-discret"), "relay": ("coord", "c-calme"), "stop": ("arrete", "c-rouge"), "held": ("pause", "c-ambre"), "idle": ("veille", "c-discret"),
    "done": ("resolu", "c-discret"), "chat": ("coord", "c-calme"), "sleep": ("lune", "c-discret"),
}

MODES = {  # clé -> (nom, description), en anglais : mode_label() et mode_desc() les traduisent
    "auto": (N_("automatic"), N_("No routine requests. A Claude Code check blocks the actions it judges risky.")),
    "acceptEdits": (N_("with requests"), N_("Any command outside the allowed list waits for your approval. The child waits until you open its session.")),
    "bypassPermissions": (N_("no guardrails"), N_("No more requests or checks. This is Claude Code's “dangerously skip permissions”.")),
}
MODELS = (("fable", "Fable"), ("opus", "Opus"), ("sonnet", "Sonnet"), ("haiku", "Haiku"))


def mode_label(mode):
    """« automatique » / « automatic » ; une clé inconnue telle quelle."""
    return _(MODES[mode][0]) if mode in MODES else mode  # i18n-ok : MODES vient de N_()


def mode_desc(mode):
    return _(MODES[mode][1]) if mode in MODES else ""  # i18n-ok : MODES vient de N_()
# Les libellés de ces listes sont en anglais (N_) : options() et effort_name() les traduisent à l'affichage.
EFFORTS = (("low", N_("low")), ("medium", N_("medium")), ("high", N_("high")), ("xhigh", N_("very high")), ("max", N_("maximum")))
MERGE_METHODS = (("merge", N_("merge commit")), ("squash", N_("squash (a single commit)")), ("rebase", "rebase"))

CSS = """
:root{
  color-scheme:light dark;
  --fond:#faf9f5;--surface:#efede6;--surface-2:#ffffff;--surface-3:#ffffff;--bord:#e2dfd5;--trait:#e7e4da;--filet:#cfccc2;
  --texte:#141413;--texte-2:#45443f;--texte-3:#6f6e68;
  --donnee:var(--violet);--vert:#2c7a1c;--vert-fond:#e2efdb;--violet:#5646c2;--violet-fond:#e8e5fa;--bleu:#2a62c2;
  --ambre:#8a5a00;--ambre-fond:#f5e8cc;--ambre-vif:#b56b00;--rouge:#b23a2a;--rouge-fond:#f8e0da;
  --envoi:#c6613f;--blanc:#ffffff;--ombre:0 1px 2px rgba(20,20,19,.06);
  --bulle-moi:#f2dcd5;--bulle-ia:#ffffff;--bulle-code:#efede6;
  --panneau:#ffffff;--pastille-panneau:var(--surface);--indice-panneau:#63625c;--survol:rgba(20,20,19,.035);--survol-appui:rgba(20,20,19,.07);
  --e1:4px;--e2:8px;--e3:12px;--e4:16px;--e5:20px;--e6:24px;--e7:32px;--e8:40px;
  --marge:var(--e5);--retrait:32px;
  --police:-apple-system,BlinkMacSystemFont,system-ui,"SF Pro Text","Helvetica Neue",Helvetica,Arial,sans-serif;
  --mono:ui-monospace,"SF Mono",Menlo,monospace;
  --cote-fond:#f3f1eb;--cote-ici:#ffffff;
}
/* Mode sombre : le fond est un vrai noir (#000) ; sur un écran OLED, ses pixels restent éteints. Les panneaux et
   les champs s'en détachent en gris très sombre, comme les listes groupées d'iOS. */
@media (prefers-color-scheme:dark){:root{
  --fond:#000000;--surface:#202020;--surface-2:#333333;--surface-3:#4d4d4d;--bord:transparent;--trait:#2a2a2a;--filet:#444444;
  --texte:#f9faf9;--texte-2:#cdcec8;--texte-3:#91928e;
  --donnee:var(--violet);--vert:#5bad41;--vert-fond:#152511;--violet:#a59be6;--violet-fond:#1c1746;--bleu:#7ca7e9;
  --ambre:#dba642;--ambre-fond:#2b2110;--ambre-vif:#dba642;--rouge:#ea7460;--rouge-fond:#331612;
  --ombre:none;--bulle-moi:#41281f;--bulle-ia:#262626;--bulle-code:#1a1a1a;
  --panneau:#1f1f1e;--pastille-panneau:#333333;--indice-panneau:#a3a49f;--survol:rgba(255,255,255,.04);--survol-appui:rgba(255,255,255,.08);
  --cote-fond:#0d0d0d;--cote-ici:#262626;
}}
@media (max-width:359px){:root{--marge:var(--e4)}}
@media (min-width:420px){:root{--marge:var(--e6)}}

*,*::before,*::after{box-sizing:border-box}
html{-webkit-text-size-adjust:100%;text-size-adjust:100%}
body{margin:0;background:var(--fond);color:var(--texte);font:400 17px/24px var(--police);-webkit-font-smoothing:antialiased;overflow-wrap:break-word}
h1,h2,h3,h4,p,ul,ol,dl,dd,figure{margin:0;padding:0}
a{color:inherit;text-decoration:none}
button,input,select,textarea{font:inherit;color:inherit;margin:0}
svg{display:block;flex:none}
.sprite{position:absolute;width:0;height:0;overflow:hidden}
:focus-visible{outline:2px solid var(--bleu);outline-offset:2px}
.ic{width:20px;height:20px;fill:none;stroke:currentColor;stroke-width:1.75;stroke-linecap:round;stroke-linejoin:round}
@media (prefers-reduced-motion:no-preference){.ic.tourne{animation:tourne 1.8s linear infinite}}
@keyframes tourne{to{transform:rotate(360deg)}}
/* L'étoile de travail : un dessin (jamais un caractère : sur iPhone, « ✳ » devient l'emoji ✳️) qui tourne et respire.
   Le script cale chaque nouvelle étoile sur l'horloge : redessinée, elle reprend où elle en était, sans à-coup. */
.ic.etoile{width:16px;height:16px;stroke-width:2.6;color:var(--envoi)}
@media (prefers-reduced-motion:no-preference){.ic.etoile{animation:etoile-tourne 3s linear infinite,etoile-souffle 1.5s ease-in-out infinite alternate}}
@keyframes etoile-tourne{to{rotate:360deg}}
@keyframes etoile-souffle{from{scale:.78;opacity:.75}to{scale:1;opacity:1}}

/* Couleurs d'état : un signe, une pastille, un mot. */
.c-vert{color:var(--vert)}.c-violet{color:var(--violet)}.c-ambre{color:var(--ambre)}.c-rouge{color:var(--rouge)}
.c-calme{color:var(--texte-2)}.c-discret{color:var(--texte-3)}

/* Barre globale, sur toutes les pages */
/* Le bandeau et le haut de page sont ancrés à l'écran, pas au contenu. Collants (position:sticky), ils partaient
   avec la page quand elle rebondit en bout de course sur un téléphone, et une conversation passait à leur place.
   Ne rien leur ajouter qui suive visualViewport : sur iPhone, son décalage n'est pas nul pendant le rebond, alors
   que l'élément ancré, lui, ne bouge pas. Le bandeau descendait au milieu de l'écran. */
.barre{position:fixed;top:0;left:0;right:0;z-index:10;padding-top:env(safe-area-inset-top);background:var(--fond);
  border-bottom:1px solid var(--trait)}
body{padding-top:var(--barre,calc(49px + env(safe-area-inset-top)))}
.barre-dedans{display:flex;align-items:center;gap:var(--e4);max-width:720px;min-height:48px;margin:0 auto;
  padding:0 max(var(--marge),env(safe-area-inset-right)) 0 max(var(--marge),env(safe-area-inset-left))}
.barre-nom{font-weight:600;line-height:44px}
.barre-limite{flex:1;min-width:0;max-width:340px;min-height:44px;margin-left:auto;display:grid;grid-template-columns:auto minmax(0,1fr);
  align-content:center;align-items:baseline;column-gap:var(--e2);row-gap:5px}
.barre-pct{font-size:15px;line-height:16px;font-weight:600}
.barre-qui{font-size:13px;line-height:16px;color:var(--texte-3);text-align:right;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.barre-limite .jauge{grid-column:1/-1}
.barre-limite.seul{display:flex;align-items:center;justify-content:flex-end}
.barre-attente{position:relative;flex:none;height:28px;padding:0 10px;border-radius:14px;background:var(--ambre-fond);color:var(--ambre);
  font-size:13px;line-height:28px;font-weight:600;white-space:nowrap}
.barre-attente::after{content:"";position:absolute;inset:-8px -4px}

/* Jauge de la semaine. --u : part de la limite utilisée ; --t : part de la semaine écoulée, le repère de rythme.
   Plein jusqu'au repère, ambre au-delà : l'ambre est l'avance sur le rythme. */
.jauge{--h:6px;position:relative;display:block;height:var(--h)}
.jauge-piste{position:absolute;inset:0;overflow:hidden;border-radius:3px;background:var(--filet)}
.jauge-fait,.jauge-avance{position:absolute;top:0;bottom:0}
.jauge-fait{left:0;width:calc(min(var(--u),var(--t))*1%);background:var(--texte)}
.jauge-avance{left:calc(var(--t)*1%);width:calc(max(min(var(--u),100) - var(--t),0)*1%);background:var(--ambre-vif)}
.jauge.chaud .jauge-fait,.jauge.chaud .jauge-avance{background:var(--rouge)}
.jauge-repere{position:absolute;left:calc(var(--t)*1%);top:-4px;bottom:-4px;width:2px;margin-left:-1px;border-radius:1px;
  background:var(--texte);box-shadow:0 0 0 1.5px var(--fond)}
.jauge.sans-repere .jauge-repere{display:none}
.jauge-grande{--h:10px;margin:var(--e4) 0 var(--e8)}
.jauge-grande .jauge-piste{border-radius:5px}
.jauge-grande::after{content:"";position:absolute;left:0;right:0;top:calc(100% + 3px);height:3px;
  background:repeating-linear-gradient(90deg,var(--texte-3) 0 1px,transparent 1px calc((100% - 1px)/7))}
.jauge-grande .jauge-repere{bottom:-26px}
.jauge-drapeau{position:absolute;left:calc(var(--t)*1%);top:calc(100% + 10px);padding-left:7px;font-size:13px;line-height:16px;
  color:var(--texte-3);white-space:nowrap}
.jauge-grande.vers-gauche .jauge-drapeau{left:auto;right:calc(100% - var(--t)*1%);padding:0 7px 0 0}

/* Page */
.page{max-width:720px;margin:0 auto;padding:var(--e2) var(--marge) var(--e8)}
/* Le titre de la page et ses onglets restent sous le bandeau pendant qu'on fait défiler : on change d'onglet ou on
   revient en arrière sans remonter toute une conversation. Ancrés à l'écran, ils ne tiennent plus de place dans la
   page : une copie invisible (.tete-cale) la réserve, à la bonne hauteur quel que soit le titre.
   --barre et --tete sont mesurés par le script. */
html{scroll-padding-top:calc(var(--barre,49px) + var(--tete,0px))}
/* Écran d'ouverture. Quand on lance l'app depuis l'écran d'accueil : le plan de l'orbite bascule face à toi sur le
   fond de l'icône, l'anneau se trace, le centre s'allume, l'enfant en ambre fait son tour, le nom s'écrit lettre à
   lettre. Puis on traverse l'anneau : le fond s'ouvre en rond sur la page, le nom vient se poser sur celui de la barre
   et le contenu arrive, un bloc après l'autre. Une fois par lancement : le script de l'en-tête pose la classe
   « ouverture » avant le premier affichage, celui de la page la retire quand tout est fini. Le conteneur n'est pas
   positionné, exprès : le nom se mélange ainsi avec ce qu'il survole, page comprise (clair sur sombre, sombre sur clair). */
.ouverture-ecran{display:none}
html.ouverture .ouverture-ecran{display:block;animation:ouv-repere 2.75s linear forwards}
.o-sol,.o-fond,.o-scene,.o-nom{position:fixed}
.o-sol{inset:0;z-index:-1;background:var(--fond)}
/* La barre d'état d'une app de l'écran d'accueil prend, sur les iOS récents, la couleur du fond de la page (theme-color
   n'y est plus lu) : claire en mode clair, elle faisait un bandeau blanc au-dessus de l'ouverture. Le fond de la page
   est donc sombre tant que l'ouverture le couvre (classe o-sombre, posée avec « ouverture » et retirée quand la page
   apparaît). Rien n'en paraît dans la page : .o-sol la peint de sa couleur habituelle, sous le contenu. */
html.o-sombre{background:#000000}
html.o-sombre body{background:transparent}
.o-fond{left:0;right:0;top:-20%;height:120%;z-index:1000;overflow:hidden;background:#000000;
  -webkit-mask-image:radial-gradient(circle closest-side,#000 calc(100% - 1.5px),transparent 100%),linear-gradient(#000,#000);
  mask-image:radial-gradient(circle closest-side,#000 calc(100% - 1.5px),transparent 100%),linear-gradient(#000,#000);
  -webkit-mask-position:center;mask-position:center;-webkit-mask-repeat:no-repeat;mask-repeat:no-repeat;
  -webkit-mask-size:0 0,100% 100%;mask-size:0 0,100% 100%;-webkit-mask-composite:xor;mask-composite:exclude;
  animation:ouv-trou .68s ease-out 1.5s forwards,ouv-part .2s linear 2s forwards}
.o-ciel{position:absolute;left:0;top:calc(100%/6);width:2px;height:2px;border-radius:50%;opacity:0;transform-origin:50vw 40vh}
.o-ciel.loin{animation:ouv-ciel 1.1s ease-out forwards,ouv-fuite-a .68s cubic-bezier(.6,0,.9,.4) 1.5s forwards;box-shadow:
  90.7vw 46.8vh 0 -.5px rgba(244,240,230,0.43),58.4vw 20.4vh 0 -.5px rgba(244,240,230,0.43),62.5vw 77.5vh 0 -.5px rgba(244,240,230,0.28),31.1vw 11.5vh 0 -.5px rgba(244,240,230,0.53),
  68.6vw 6.9vh 0 -.5px rgba(244,240,230,0.59),94.6vw 64.5vh 0 -.5px rgba(244,240,230,0.47),17.1vw 4.4vh 0 -.5px rgba(244,240,230,0.43),7.7vw 20.9vh 0 -.5px rgba(244,240,230,0.33),
  4.9vw 46.6vh 0 -.5px rgba(244,240,230,0.40),82.9vw 51.8vh 0 -.5px rgba(244,240,230,0.47),50.0vw 65.3vh 0 -.5px rgba(244,240,230,0.41),28.7vw 96.8vh 0 -.5px rgba(244,240,230,0.60),
  82.7vw 69.5vh 0 -.5px rgba(244,240,230,0.36),24.0vw 30.2vh 0 -.5px rgba(244,240,230,0.27),75.6vw 40.6vh 0 -.5px rgba(244,240,230,0.55),39.1vw 93.1vh 0 -.5px rgba(244,240,230,0.55),
  2.1vw 22.7vh 0 -.5px rgba(244,240,230,0.57),47.1vw 95.2vh 0 -.5px rgba(244,240,230,0.39),9.0vw 62.2vh 0 -.5px rgba(244,240,230,0.52),27.9vw 11.2vh 0 -.5px rgba(244,240,230,0.37),
  94.6vw 74.3vh 0 -.5px rgba(244,240,230,0.29),25.7vw 12.5vh 0 -.5px rgba(244,240,230,0.27),78.5vw 19.7vh 0 -.5px rgba(244,240,230,0.45),45.0vw 20.9vh 0 -.5px rgba(244,240,230,0.51),
  14.6vw 63.5vh 0 -.5px rgba(244,240,230,0.29),42.4vw 23.0vh 0 -.5px rgba(244,240,230,0.34),95.2vw 78.5vh 0 -.5px rgba(244,240,230,0.36),86.9vw 22.8vh 0 -.5px rgba(244,240,230,0.39),
  84.0vw 63.3vh 0 -.5px rgba(244,240,230,0.29),97.0vw 23.0vh 0 -.5px rgba(244,240,230,0.34),76.2vw 33.9vh 0 -.5px rgba(244,240,230,0.35),9.0vw 11.5vh 0 -.5px rgba(244,240,230,0.45),
  25.3vw 59.5vh 0 -.5px rgba(244,240,230,0.38),45.5vw 93.2vh 0 -.5px rgba(244,240,230,0.42),57.2vw 84.5vh 0 -.5px rgba(244,240,230,0.31),16.8vw 88.4vh 0 -.5px rgba(244,240,230,0.54),
  26.0vw 20.8vh 0 -.5px rgba(244,240,230,0.51),92.3vw 21.5vh 0 -.5px rgba(244,240,230,0.58),86.7vw 59.7vh 0 -.5px rgba(244,240,230,0.40),12.0vw 6.6vh 0 -.5px rgba(244,240,230,0.59),
  24.9vw 69.2vh 0 -.5px rgba(244,240,230,0.34),81.1vw 59.1vh 0 -.5px rgba(244,240,230,0.35),18.8vw 70.7vh 0 -.5px rgba(244,240,230,0.27),23.9vw 55.6vh 0 -.5px rgba(244,240,230,0.55)}
.o-ciel.pres{animation:ouv-ciel 1.3s ease-out .1s forwards,ouv-fuite-b .68s cubic-bezier(.6,0,.9,.4) 1.5s forwards;box-shadow:
  61.8vw 72.7vh 0 0 rgba(208,154,44,0.87),92.5vw 72.6vh 0 0 rgba(208,154,44,0.92),4.8vw 46.8vh 0 0 rgba(244,240,230,0.93),64.3vw 87.7vh 0 0 rgba(244,240,230,0.60),
  47.0vw 26.2vh 0 0 rgba(244,240,230,0.77),57.1vw 4.2vh 0 0 rgba(244,240,230,0.64),28.8vw 89.1vh 0 0 rgba(244,240,230,0.86),17.3vw 77.9vh 0 0 rgba(244,240,230,0.61),
  61.3vw 14.9vh 0 0 rgba(244,240,230,0.55),85.7vw 22.7vh 0 0 rgba(244,240,230,0.64),96.3vw 85.0vh 0 0 rgba(244,240,230,0.67),94.3vw 53.7vh 0 0 rgba(244,240,230,0.82),
  21.7vw 91.5vh 0 0 rgba(244,240,230,0.83),94.8vw 87.0vh 0 0 rgba(244,240,230,0.67)}
.o-scene{left:50%;top:40%;z-index:1001;width:168px;height:168px;margin:-84px 0 0 -84px;pointer-events:none}
.o-halo{position:absolute;left:50%;top:50%;width:440px;height:440px;margin:-220px 0 0 -220px;border-radius:50%;opacity:0;
  background:radial-gradient(closest-side,rgba(208,154,44,.24),rgba(208,154,44,.07) 48%,rgba(208,154,44,0));
  animation:ouv-halo 1.2s cubic-bezier(.2,.7,.2,1) .14s forwards,ouv-part .22s linear 1.5s forwards}
.o-scene svg{position:absolute;left:0;top:0;width:168px;height:168px;overflow:visible;opacity:0;
  animation:ouv-plan 1.05s cubic-bezier(.16,.8,.2,1) forwards,ouv-recul .16s ease-in-out 1.34s forwards,ouv-traverse .68s ease-out 1.5s forwards}
.o-loin{fill:none;stroke:#4a4844;stroke-width:1;stroke-dasharray:1.5 8;stroke-linecap:round;opacity:0;transform-origin:100px 100px;
  animation:ouv-loin 1.4s ease-out .3s forwards}
.o-anneau{fill:none;stroke:#55534e;stroke-width:2;stroke-dasharray:390;stroke-dashoffset:390;transform:rotate(-90deg);
  transform-origin:100px 100px;animation:ouv-trace .6s cubic-bezier(.3,0,.2,1) .1s forwards}
.o-centre{fill:#f4f0e6;transform-box:fill-box;transform-origin:center;transform:scale(0);
  animation:ouv-pose .5s cubic-bezier(.2,1.5,.4,1) .16s forwards,ouv-coeur .2s ease-in 1.5s forwards}
.o-onde,.o-ping{fill:none;vector-effect:non-scaling-stroke;transform-box:fill-box;transform-origin:center;opacity:0}
.o-onde{stroke:#f4f0e6;stroke-width:1.5;animation:ouv-onde .9s cubic-bezier(.1,.6,.2,1) .24s forwards}
.o-ping{stroke:#d09a2c;stroke-width:2;animation:ouv-ping .55s ease-out 1.1s forwards}
.o-tour{transform-origin:100px 100px;opacity:0}
.o-or{animation:ouv-tour-a .9s cubic-bezier(.3,.6,.25,1.05) .24s forwards}
.o-petit{animation:ouv-tour-b .8s cubic-bezier(.2,.7,.2,1) .36s forwards}
.o-grain{animation:ouv-tour-c 1.2s cubic-bezier(.2,.7,.2,1) .3s forwards}
.o-queue{fill:none;stroke:url(#o-queue);stroke-width:5;stroke-linecap:round;animation:ouv-queue .9s linear .24s forwards}
.o-nom{left:0;right:0;top:calc(40% + 104px);z-index:1002;text-align:center;font:600 30px/36px var(--police);color:#fff;
  mix-blend-mode:difference;pointer-events:none}
.o-cale,.o-mot,.o-mot i{display:inline-block}
.o-mot{animation:ouv-vol var(--vol,.62s) var(--vol-courbe,cubic-bezier(.6,0,.15,1)) 1.5s forwards}
.o-mot i{font-style:normal;opacity:0;animation:ouv-lettre .46s cubic-bezier(.2,.8,.2,1) .72s both}
.o-mot i:nth-child(2){animation-delay:.765s}.o-mot i:nth-child(3){animation-delay:.81s}.o-mot i:nth-child(4){animation-delay:.855s}
.o-mot i:nth-child(5){animation-delay:.9s}.o-mot i:nth-child(6){animation-delay:.945s}
html.ouverture .barre{animation:ouv-la .35s ease-out 1.7s both}
html.ouverture .barre-nom{animation:ouv-la .08s linear 2.08s both}
html.ouverture main.page>*{animation:ouv-entre .6s cubic-bezier(.2,.7,.2,1) 1.68s both}
html.ouverture main.page>:nth-child(2){animation-delay:1.735s}html.ouverture main.page>:nth-child(3){animation-delay:1.79s}
html.ouverture main.page>:nth-child(4){animation-delay:1.845s}html.ouverture main.page>:nth-child(5){animation-delay:1.9s}
html.ouverture main.page>:nth-child(6){animation-delay:1.955s}html.ouverture main.page>:nth-child(n+7){animation-delay:2.01s}
html.ouverture main.page>.tete,html.ouverture main.page>.tete-cale,html.ouverture main.page>.reponse{animation-name:ouv-la}
@keyframes ouv-repere{to{outline-offset:1px}}
@keyframes ouv-part{to{opacity:0;visibility:hidden}}
@keyframes ouv-la{from{opacity:0}to{opacity:1}}
@keyframes ouv-entre{from{opacity:0;transform:translateY(22px)}to{opacity:1;transform:none}}
@keyframes ouv-ciel{from{opacity:0;transform:scale(1.3)}to{opacity:1;transform:scale(1)}}
@keyframes ouv-fuite-a{from{transform:scale(1)}to{transform:scale(1.7)}}
@keyframes ouv-fuite-b{from{transform:scale(1)}to{transform:scale(3)}}
@keyframes ouv-halo{from{opacity:0;transform:scale(.3)}30%{opacity:1}to{opacity:.7;transform:scale(1)}}
@keyframes ouv-plan{from{opacity:0;transform:perspective(520px) rotateX(66deg) rotateZ(-80deg) scale(.5)}30%{opacity:1}
  to{opacity:1;transform:perspective(520px) rotateX(0deg) rotateZ(0deg) scale(1)}}
@keyframes ouv-recul{from{transform:scale(1)}to{transform:scale(.93)}}
@keyframes ouv-traverse{0%{transform:scale(.93)}20%{transform:scale(1);animation-timing-function:cubic-bezier(.6,0,.9,.4)}
  to{transform:scale(27);visibility:hidden}}
@keyframes ouv-trou{0%{-webkit-mask-size:0 0,100% 100%;mask-size:0 0,100% 100%}
  20%{-webkit-mask-size:104.2px 104.2px,100% 100%;mask-size:104.2px 104.2px,100% 100%;animation-timing-function:cubic-bezier(.6,0,.9,.4)}
  to{-webkit-mask-size:2812px 2812px,100% 100%;mask-size:2812px 2812px,100% 100%}}
@keyframes ouv-loin{from{opacity:0;transform:rotate(-40deg)}to{opacity:1;transform:rotate(0)}}
@keyframes ouv-trace{to{stroke-dashoffset:0}}
@keyframes ouv-pose{to{transform:scale(1)}}
@keyframes ouv-coeur{from{transform:scale(1)}to{opacity:0;transform:scale(.4)}}
@keyframes ouv-onde{from{opacity:.7;transform:scale(1)}to{opacity:0;transform:scale(5.2)}}
@keyframes ouv-ping{from{opacity:.9;transform:scale(1)}to{opacity:0;transform:scale(3.4)}}
@keyframes ouv-tour-a{from{opacity:0;transform:rotate(-450deg)}10%{opacity:1}to{opacity:1;transform:rotate(0)}}
@keyframes ouv-tour-b{from{opacity:0;transform:rotate(220deg)}15%{opacity:1}to{opacity:1;transform:rotate(0)}}
@keyframes ouv-tour-c{from{opacity:0;transform:rotate(-120deg)}20%{opacity:1}to{opacity:1;transform:rotate(0)}}
@keyframes ouv-queue{0%,55%{opacity:1}to{opacity:0}}
@keyframes ouv-lettre{from{opacity:0;transform:translateY(16px) scale(1.15);filter:blur(8px)}to{opacity:1;transform:none;filter:blur(0)}}
@keyframes ouv-vol{0%{opacity:1;transform:translate(0,0) scale(1)}90%{opacity:var(--o,0)}
  to{opacity:0;transform:translate(var(--dx,0px),var(--dy,-40px)) scale(var(--s,.7));visibility:hidden}}
/* Animations réduites sur le téléphone : le logo posé, puis un simple fondu. */
@media (prefers-reduced-motion:reduce){
  html.ouverture .ouverture-ecran{animation:ouv-part .4s linear .9s forwards!important}
  .o-scene svg,.o-ciel,.o-loin,.o-tour,.o-mot i{opacity:1}
  .o-halo{opacity:.7}
  .o-anneau{stroke-dashoffset:0}
  .o-centre{transform:none}
  .o-queue{opacity:0}
}
.tete{position:fixed;top:var(--barre,calc(49px + env(safe-area-inset-top)));left:0;right:0;z-index:9;background:var(--fond)}
.tete-dedans{max-width:720px;margin:0 auto;padding:var(--e2) var(--marge)}
.tete-cale{visibility:hidden;pointer-events:none;margin-top:calc(var(--e2)*-1);padding:var(--e2) 0}
.tete::after{content:"";position:absolute;left:0;right:0;top:100%;height:var(--e3);pointer-events:none;
  background:linear-gradient(var(--fond),transparent)}
.entete{display:grid;grid-template-columns:44px minmax(0,1fr) 44px;align-items:center;gap:var(--e2);margin:0 -4px}
.entete h1{grid-column:2;text-align:center;font-size:17px;line-height:24px;font-weight:600;overflow-wrap:anywhere;text-wrap:balance}
.rond{display:grid;place-items:center;width:44px;height:44px;border-radius:50%;background:var(--surface-2);border:1px solid var(--bord);
  box-shadow:var(--ombre);color:var(--texte);padding:0;cursor:pointer}
.intro{margin-top:var(--e4);font-size:15px;line-height:22px;color:var(--texte-3)}
.intro code,.ligne-statut code,.vide code{font:400 .9em/1 var(--mono);color:var(--texte-2);overflow-wrap:anywhere}
.vide{font-size:15px;line-height:22px;color:var(--texte-3)}
/* Attente d'une page : dès le clic, l'onglet visé s'allume et des lignes grises tiennent la place du contenu. */
.squelette{display:none;margin-top:var(--e5);opacity:.5}
body.charge .squelette{display:block}
body.charge .page>*:not(.tete):not(.tete-cale):not(.entete):not(.onglets):not(.squelette),body.charge.tout .page>*:not(.squelette){display:none}
.squelette i{display:block;border-radius:7px;background:var(--filet)}
.sq-tete,.sq-onglets{display:none}
body.tout .squelette{margin-top:0}
body.tout.projet .sq-tete{display:grid;grid-template-columns:44px minmax(0,1fr) 44px;align-items:center;gap:var(--e2);margin:0 -4px}
.sq-tete .sq-rond{width:44px;height:44px;border-radius:50%}
.sq-tete .sq-titre{justify-self:center;width:38%;height:14px}
body.tout.projet .sq-onglets{display:block;max-width:460px;height:44px;margin:var(--e4) auto var(--e5);border-radius:22px;background:var(--filet)}
.sq-ligne{display:grid;grid-template-columns:20px minmax(0,1fr);column-gap:var(--e3);row-gap:var(--e2);padding:var(--e3) 0}
.sq-ligne .sq-signe{grid-row:1/span 2;width:20px;height:20px;border-radius:50%}
.sq-ligne .sq-a{width:62%;height:14px}
.sq-ligne .sq-b{width:86%;height:12px;opacity:.6}
.sq-ligne:nth-child(odd) .sq-a{width:46%}
.sq-ligne:nth-child(3n) .sq-b{width:70%}
@media (prefers-reduced-motion:no-preference){body.charge .squelette{animation:souffle 1.4s ease-in-out infinite}}
@keyframes souffle{50%{opacity:.25}}
[hidden]{display:none!important}
/* Recherche de projets : un champ au-dessus de la liste, qui la filtre à la frappe. */
.cherche{margin-bottom:var(--e2)}
.cherche-champ{display:flex;align-items:center;gap:var(--e3);height:44px;padding:0 var(--e4);border-radius:22px;background:var(--surface);
  color:var(--texte-3)}
.cherche-champ:focus-within{outline:2px solid var(--bleu);outline-offset:2px}
.cherche-champ input{flex:1;min-width:0;height:100%;padding:0;border:0;border-radius:0;background:none;color:var(--texte);font-size:17px;
  outline:none;-webkit-appearance:none;appearance:none}
.cherche-champ input::placeholder{color:var(--texte-3)}
.bouton.danger{color:var(--rouge)}
.marche{margin:var(--e3) 0 0;padding-left:var(--e6);font-size:15px;line-height:22px;color:var(--texte-2)}
.marche li+li{margin-top:var(--e1)}
.coche{display:flex;align-items:flex-start;gap:var(--e3);margin-bottom:var(--e4);font-size:15px;line-height:20px;color:var(--texte-2)}
.coche input{flex:none;width:20px;height:20px;margin:0;accent-color:var(--rouge)}
/* Bouton dont l'action est partie : il s'estompe et ne se presse pas deux fois. */
button.occupe{opacity:.55;pointer-events:none}
@media (prefers-reduced-motion:no-preference){button.occupe::after{content:"";display:inline-block;width:12px;height:12px;margin-left:8px;
  border:2px solid currentColor;border-right-color:transparent;border-radius:50%;vertical-align:-1px;animation:tourne .8s linear infinite}}
/* Cinq onglets ne tiennent pas sur un téléphone : la rangée défile, l'onglet courant est amené à l'écran. */
.onglets{display:flex;flex:none;width:fit-content;max-width:100%;align-self:center;overflow-x:auto;scrollbar-width:none;
  margin:var(--e4) auto 0;padding:2px;border-radius:22px;background:var(--surface)}
.onglets::-webkit-scrollbar{display:none}
.onglets a{position:relative;flex:none;display:grid;place-items:center;min-height:40px;padding:0 12px;border-radius:20px;font-size:15px;
  line-height:20px;color:var(--texte-2);white-space:nowrap}
.vue{display:block;width:calc(100% + 2*var(--marge));margin:var(--e3) calc(var(--marge)*-1) 0;height:calc(100vh - 230px);
  height:calc(100dvh - 230px);min-height:420px;border:0;border-top:1px solid var(--trait);border-bottom:1px solid var(--trait);background:var(--fond)}
.planif[data-freq="jour"] .f-jour,.planif[data-freq="jour"] .f-intervalle,.planif[data-freq="semaine"] .f-intervalle,
.planif[data-freq="heures"] .f-jour,.planif[data-freq="heures"] .f-heure{display:none}
.onglets a::before{content:"";position:absolute;inset:-2px 0}
.onglets a[aria-current]{background:var(--surface-3);color:var(--texte);font-weight:600;box-shadow:var(--ombre)}
.etat-du-moment{padding-top:var(--e4)}
.etat-du-moment h1{font-size:22px;line-height:28px;font-weight:600;letter-spacing:-.2px;text-wrap:balance}
.etat-du-moment p{margin-top:var(--e1);font-size:15px;line-height:20px;color:var(--texte-3)}
/* Une couleur d'état posée sur l'âge d'une ligne l'emporte sur son gris (elle venait avant dans la feuille). */
.ligne-age.c-ambre{color:var(--ambre)}.ligne-age.c-rouge{color:var(--rouge)}.ligne-age.c-vert{color:var(--vert)}

/* Accueil. Trois blocs nets, chacun dans un panneau à rangées : ce qui t'attend, les projets, les comptes. Les
   rangées gardent le gabarit de la ligne (signe, titre, âge, statut) ; un filet en retrait les sépare. */
.accueil-tete h1{font-size:28px;line-height:34px;letter-spacing:-.4px}
.accueil-tete p{margin-top:var(--e2)}
.bloc{margin-top:var(--e8)}
.bloc-titre{margin-bottom:var(--e3);font-size:20px;line-height:26px;font-weight:600;letter-spacing:-.2px}
.bloc .cherche{margin-bottom:var(--e3)}
/* Le champ de recherche prend la matière des panneaux : le texte d'invite y garde son contraste (5,2:1). */
.bloc .cherche-champ{background:var(--panneau);border:1px solid var(--bord);box-shadow:var(--ombre)}
.panneau{list-style:none;border-radius:16px;background:var(--panneau);border:1px solid var(--bord);box-shadow:var(--ombre);overflow:hidden}
:is(.page,.col)>.panneau{margin-top:var(--e5)}
.panneau+.panneau{margin-top:var(--e3)}
.panneau>li{position:relative}
.panneau>li:not([hidden])~li:not([hidden])::before{content:"";position:absolute;z-index:1;top:0;left:calc(var(--e4) + 20px + var(--e3));right:0;height:1px;
  background:var(--trait);pointer-events:none}
.panneau>li>.ligne,.panneau>li.ligne,.panneau>li>details>summary,.panneau>li.vide{padding:var(--e3) var(--e4)}
.panneau a.ligne.seule{margin:0;padding:var(--e3) var(--e4)}
.panneau a.ligne{border-radius:0;transition:background-color .15s ease-out}
.panneau summary{list-style:none;cursor:pointer;transition:background-color .15s ease-out}
.panneau summary::-webkit-details-marker{display:none}
@media (hover:hover){.panneau a.ligne:hover,.panneau summary:hover{background:var(--survol)}}
.panneau a.ligne:active,.panneau summary:active{background:var(--survol-appui)}
.panneau a.ligne:active .ligne-titre{opacity:1}
.panneau :focus-visible{outline-offset:-2px}
.ligne-titre.fort{font-weight:600}
/* Rangée qui mène ailleurs (chevron) ou qui se déplie (flèche vers le bas) : une quatrième colonne. */
.ligne.va{grid-template-columns:20px minmax(0,1fr) auto 14px}
.ligne.va>.ic.va-signe{grid-column:4;grid-row:1/span 3;align-self:center;width:14px;height:14px;margin:0;color:var(--texte-3);stroke-width:2}
details[open]>summary .va-signe{transform:rotate(180deg)}
@media (prefers-reduced-motion:no-preference){.va-signe{transition:transform .2s ease-out}}
/* Réglages et soucis d'un projet : de petites étiquettes, chacune précédée d'un point à la couleur de son état. */
.etiquettes{grid-column:2/4;grid-row:3;display:flex;flex-wrap:wrap;gap:0 var(--e4);margin-top:var(--e1);font-size:13px;line-height:20px;
  color:var(--texte-2)}
.etiquette{display:inline-flex;align-items:center;gap:6px;white-space:nowrap}
.etiquette::before{content:"";flex:none;width:6px;height:6px;border-radius:50%;background:var(--texte-3)}
.etiquette.c-rouge::before{background:var(--rouge)}.etiquette.c-ambre::before{background:var(--ambre-vif)}
/* Ce qui t'attend : bordé d'ambre. Les annonces (bascule de compte, ajout) : teintées selon leur genre. */
.panneau.urgent{border-color:var(--ambre-vif)}
.panneau.annonce{border-color:transparent;box-shadow:none;background:var(--surface)}
.panneau.annonce .ligne-statut{color:var(--texte-2)}
.annonce.a-ok{background:var(--vert-fond)}.annonce.a-bad{background:var(--rouge-fond)}.annonce.a-pause,.annonce.a-autre{background:var(--ambre-fond)}
/* Le compte actif : un compteur. Grand pourcentage, jauge et repère de rythme, puis les faits en deux colonnes. */
.compte-actif{padding:var(--e4)}
.ca-tete{display:flex;align-items:center;justify-content:space-between;gap:var(--e3);min-width:0}
.ca-nom{min-width:0;font-size:17px;line-height:24px;font-weight:600;overflow-wrap:anywhere}
.ca-tete .pastille{flex:none;background:var(--pastille-panneau)}
.ca-chiffre{display:flex;flex-wrap:wrap;align-items:baseline;gap:0 var(--e2);margin-top:var(--e2)}
.ca-pct{font-size:34px;line-height:40px;font-weight:600;letter-spacing:-.6px;font-variant-numeric:tabular-nums}
.ca-pct.c-calme{color:var(--texte)}
.ca-unite{font-size:15px;line-height:20px;color:var(--texte-3)}
.compte-actif .jauge-grande{margin:var(--e3) 0 var(--e7)}
.compte-actif .jauge-repere{box-shadow:0 0 0 1.5px var(--panneau)}
.ca-note{margin-top:var(--e2);font-size:15px;line-height:20px;color:var(--texte-3)}
.ca-note+.ca-note{margin-top:var(--e1)}
.faits{display:grid;grid-template-columns:auto minmax(0,1fr);gap:var(--e2) var(--e4);margin-top:var(--e4);padding-top:var(--e4);
  border-top:1px solid var(--trait);font-size:15px;line-height:20px}
.faits dt{color:var(--texte-3)}
.faits dd{min-width:0;color:var(--texte)}
.faits .fait-plus{display:block;color:var(--texte-3)}
.rangee.ca-liens{gap:0 var(--e5);margin-top:var(--e2)}
.compte-actif form{margin-top:var(--e4)}
.rangee.compte-actions{gap:var(--e2) var(--e5);padding:0 var(--e4) var(--e4) calc(var(--e4) + 20px + var(--e3))}
.panneau .pct{font-weight:600;color:var(--texte);font-variant-numeric:tabular-nums}
.panneau .pct.c-rouge{color:var(--rouge)}.panneau .pct.c-ambre{color:var(--ambre)}
.compte-relogin{padding:0 var(--e4) var(--e4) calc(var(--e4) + 20px + var(--e3))}
.helie-action{padding:0 var(--e4) var(--e4) calc(var(--e4) + 20px + var(--e3))}
.relogin-note{font-size:15px;line-height:20px;color:var(--texte-3)}
/* Les autres pages, au langage de l'accueil : un titre de section avec son lien à droite, des panneaux de texte, des
   annonces sans filet coudé, des rangées qui s'ouvrent par leur titre, des actions posées comme des rangées. */
.bloc-tete{display:flex;align-items:center;justify-content:space-between;gap:var(--e3);margin-bottom:var(--e3)}
.bloc-tete>.bloc-titre{margin-bottom:0}
.bloc-tete>.lien-discret{flex:none}
.bloc-pied{margin-top:var(--e3);font-size:13px;line-height:18px;color:var(--texte-3)}
.panneau-texte{padding:var(--e4)}
.panneau-texte>.faits:first-child{margin-top:0;padding-top:0;border-top:0}
.faits dd a{display:inline-flex;align-items:center;min-height:44px;margin-block:-12px;margin-left:var(--e3);color:var(--texte-2);text-decoration:underline;text-underline-offset:3px;text-decoration-color:var(--filet)}
.panneau.annonce .ligne.coude::before{display:none}
.panneau>li.ligne .ligne-suite{margin-top:var(--e3)}
.panneau>li.ligne .ouvre::after{inset:0;border-radius:0}
@media (hover:hover){.panneau>li.ligne:has(.ouvre:hover){background:var(--survol)}}
.panneau>li.ligne:has(.ouvre:active){background:var(--survol-appui)}
.panneau>li.ligne .ouvre:active{opacity:1}
.panneau button.ligne{width:100%;margin:0;padding:var(--e3) var(--e4);border:0;border-radius:0;background:none;text-align:left;
  font:inherit;color:inherit;cursor:pointer;-webkit-appearance:none;appearance:none;transition:background-color .15s ease-out}
@media (hover:hover){.panneau button.ligne:hover{background:var(--survol)}}
.panneau button.ligne:active{background:var(--survol-appui)}
.panneau.serre>li>.ligne,.panneau.serre>li.ligne{padding-top:10px;padding-bottom:10px}
/* Les enfants d'un projet : un sous-titre par groupe, qui se replie, puis son panneau. */
.groupe.enfants,.groupe.liste{margin-top:var(--e5)}
.groupe.liste>summary.groupe-titre,.groupe.enfants>summary.groupe-titre{margin-bottom:var(--e1);font-size:17px;line-height:24px;font-weight:600;color:var(--texte)}
.groupe-titre .nombre{font-weight:400;color:var(--texte-3)}
.bloc>.vue-enfants>.vue-bouton{margin-top:0;background:var(--panneau);border:1px solid var(--bord);box-shadow:var(--ombre)}
.bloc>.vue-enfants{margin-bottom:var(--e1)}
.groupe.liste>.panneau.annonce{margin-bottom:var(--e3)}
.panneau.serre>li>details>summary{padding-top:10px;padding-bottom:10px}
.panneau ul.imbrique{list-style:none}
.panneau ul.imbrique>li{position:relative}
.panneau ul.imbrique>li::before{content:"";position:absolute;z-index:1;top:0;left:calc(var(--e4) + 20px + var(--e3));right:0;height:1px;
  background:var(--trait);pointer-events:none}
.panneau ul.imbrique>li>.ligne,.panneau ul.imbrique>li>details>summary{margin:0;padding:10px var(--e4)}
:is(.page,.col)>.demande-memoire{margin-top:var(--e6)}
.ligne-statut.coupe{overflow-wrap:anywhere}
#lies .ligne{align-items:center}
#lies .ligne>.ic{margin-top:0}
#lies .ligne-titre{overflow-wrap:anywhere}
.panneau>li>label.coche{margin:0;padding:var(--e3) var(--e4)}
.panneau>li .ligne-age>form{display:inline}
.panneau.coordinateur,:is(.page,.col)>.panneau.pause-projet{margin-top:var(--e5)}
:is(.page,.col)>.panneau.pause-projet{margin-top:var(--e8)}
.panneau button.ligne.occupe::after{position:absolute;right:var(--e4);top:50%;margin:-6px 0 0}
/* Dans un panneau, champs et pastilles neutres prennent un fond qui s'en détache aussi en sombre. */
.panneau .saisie,.panneau .texte-long,.panneau .pastille:not(.p-vert):not(.p-violet):not(.p-ambre):not(.p-rouge){background:var(--pastille-panneau)}
.panneau .saisie::placeholder,.panneau .texte-long::placeholder{color:var(--indice-panneau)}
.faits .insecable{white-space:nowrap}
.faits dd.lien-a-cote{display:flex;flex-wrap:wrap;gap:0 var(--e3)}
.faits dd.lien-a-cote>a{margin-left:0}
.compte-actif .relogin-note{margin-top:var(--e4)}

/* Groupes */
.groupe{margin-top:var(--e5)}
.groupe-titre{display:flex;align-items:center;gap:var(--e1);min-height:44px;margin-bottom:var(--e2);font-size:15px;line-height:20px;
  font-weight:400;color:var(--texte-3)}
summary.groupe-titre{list-style:none;cursor:pointer;width:fit-content;padding-right:var(--e3)}
summary.groupe-titre::-webkit-details-marker{display:none}
.groupe-titre .ic{width:16px;height:16px}
.vue-bouton{list-style:none;display:inline-flex;align-items:center;gap:var(--e2);max-width:100%;min-height:40px;margin:var(--e4) 0 var(--e2);
  padding:0 var(--e4) 0 var(--e3);border-radius:20px;background:var(--surface);color:var(--texte);font-size:15px;line-height:20px;cursor:pointer}
.vue-bouton::-webkit-details-marker{display:none}
.vue-bouton .ic{width:16px;height:16px;flex:none}
.vue-bouton .vue-choix{min-width:0;overflow:hidden;white-space:nowrap;text-overflow:ellipsis;color:var(--texte-3)}
details:not([open])>summary .chevron{transform:rotate(-90deg)}
details:not([open])>summary.groupe-titre{margin-bottom:0}
.groupe-lien{margin-left:auto}

/* La ligne, gabarit unique :  signe | titre ........ âge
                                     | statut grisé
                                coude└ pastilles ou action */
.lignes{display:grid;gap:var(--e6);list-style:none}
.lignes.haut{margin-top:var(--e6)}
.ligne{position:relative;display:grid;grid-template-columns:20px minmax(0,1fr) auto;column-gap:var(--e3);align-items:start}
a.ligne{border-radius:var(--e2)}
a.ligne:active .ligne-titre{opacity:.6}
a.ligne.seule{padding:10px 0;margin:-10px 0}
.ligne>.ic{margin-top:2px;grid-row:1;grid-column:1}
.ligne-titre{grid-column:2;grid-row:1;font-size:17px;line-height:24px;font-weight:400;color:var(--texte);align-self:baseline;text-wrap:pretty;min-width:0}
.ligne-titre.large{grid-column:2/4}
.ligne-titre.c-calme{color:var(--texte-2)}
.ligne-titre.c-discret{color:var(--texte-3)}
.ligne-age{grid-column:3;grid-row:1;font-size:15px;line-height:24px;color:var(--texte-3);white-space:nowrap;padding-left:var(--e1);align-self:baseline}
.ligne-statut{grid-column:2/4;grid-row:2;font-size:15px;line-height:22px;color:var(--texte-3);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ligne-statut.libre{white-space:normal;overflow:visible}
.ligne-statut ul{list-style:none;display:grid;gap:var(--e1);margin-top:var(--e1)}
.ligne-titre ul{list-style:none;display:grid;gap:var(--e1);margin-top:var(--e1);font-size:15px;line-height:22px;color:var(--texte-3)}
.ligne-suite{grid-column:2/4;grid-row:3;margin-top:var(--e3);min-width:0}
.pastilles{display:flex;flex-wrap:wrap;gap:var(--e2)}
.ligne.coude::before,.ligne.bascule.lie::before{content:"";grid-column:1;grid-row:1/3;align-self:stretch;justify-self:start;width:17px;
  margin:25px 0 calc(-12.75px - var(--fin-coude,12px)) 9px;border:solid var(--filet);border-width:0 0 1.5px 1.5px;
  border-bottom-left-radius:7px;pointer-events:none}
.ligne.coude-action{--fin-coude:22px}
.pastille{display:inline-flex;align-items:center;gap:var(--e1);height:24px;padding:0 var(--e2);border-radius:12px;font-size:13px;
  line-height:24px;white-space:nowrap;background:var(--surface);color:var(--texte-2)}
.pastille .ic{width:14px;height:14px;stroke-width:1.6}
.p-vert{background:var(--vert-fond);color:var(--vert)}.p-violet{background:var(--violet-fond);color:var(--violet)}
.p-ambre{background:var(--ambre-fond);color:var(--ambre)}.p-rouge{background:var(--rouge-fond);color:var(--rouge)}
/* Une ligne qui s'ouvre par son titre : les pastilles posées dessus restent des liens à part. */
.ouvre::after{content:"";position:absolute;inset:-6px 0;border-radius:var(--e2)}
.ouvre:active{opacity:.6}
.ligne-suite a.pastille,.ligne-suite form,.ligne-suite .bouton,.ligne-age form{position:relative;z-index:1}
a.pastille::before{content:"";position:absolute;inset:-10px -2px}
.ligne-statut a{color:var(--texte-2);text-decoration:underline;text-underline-offset:3px;text-decoration-color:var(--filet)}
.terminal{margin:0;padding:var(--e3) var(--e4);border-radius:14px;background:var(--surface);border:1px solid var(--bord);
  font:13px/20px var(--mono);white-space:pre-wrap;overflow-wrap:anywhere;color:var(--texte-2)}
.terminal+.pile,.terminal+.rangee{margin-top:var(--e3)}
.actions{display:flex;flex-wrap:wrap;gap:0 var(--e5);margin-top:var(--e1);padding-left:var(--retrait)}
.actions:empty{display:none}
input[type=file]{max-width:100%;font-size:15px;line-height:20px;color:var(--texte-2)}
input[type=file]::file-selector-button{margin-right:var(--e3);min-height:44px;padding:0 var(--e5);border-radius:22px;border:1px solid var(--bord);
  background:var(--surface-2);color:var(--texte);font:600 15px/20px var(--police)}
.branche>summary{list-style:none;cursor:pointer;padding:10px 0}
.branche>summary::-webkit-details-marker{display:none}
.branche>ul{margin-left:var(--e5)}
.suite>summary{list-style:none;cursor:pointer;color:var(--texte-3)}
.suite>summary::-webkit-details-marker{display:none}
.suite[open]>summary{display:none}
.mesure{display:flex;flex-wrap:wrap;align-items:center;gap:var(--e1) var(--e3);margin-top:var(--e3);font-size:15px;line-height:20px;color:var(--texte-3)}
.mesure>span{white-space:nowrap}
.mesure>span.libre{white-space:normal}
.mesure .jauge{flex:none;width:96px}
.lecture{margin-top:var(--e5)}
.lignes.serre{gap:0}
.lignes.serre a.ligne.seule{margin:0}
.lignes.serre>li.ligne{padding:10px 0}
.lignes.formulaire{gap:var(--e7);margin-top:var(--e7)}

/* Boutons et liens */
.bouton{display:inline-flex;align-items:center;justify-content:center;gap:var(--e2);min-height:44px;padding:0 var(--e5);border-radius:22px;
  border:1px solid var(--bord);background:var(--surface-2);box-shadow:var(--ombre);font-size:15px;line-height:20px;font-weight:600;
  color:var(--texte);cursor:pointer;-webkit-appearance:none;appearance:none}
.bouton.plein{background:var(--texte);border-color:var(--texte);color:var(--fond)}
.bouton.danger{background:transparent;border-color:var(--rouge);color:var(--rouge);box-shadow:none}
.bouton-principal{display:flex;width:100%;min-height:52px;border-radius:26px;margin-top:var(--e7);font-size:17px;line-height:24px}
.rangee{display:flex;flex-wrap:wrap;gap:var(--e2);align-items:center}
/* Les actions d'une section de l'onglet Contexte : en tête, sous le titre, des boutons et non des lignes de fichiers */
.actions-groupe{margin:var(--e1) 0 var(--e3)}
.bouton.action{padding:0 var(--e4) 0 var(--e3);font-weight:500}
.bouton.action .ic{width:18px;height:18px;flex:none;color:var(--texte-2)}
.pastille{display:inline-flex;align-items:center;min-height:20px;padding:0 var(--e2);border-radius:10px;font-size:12px;line-height:16px;
  font-weight:600;background:var(--surface);color:var(--texte-2)}
.pastille.ambre{background:var(--ambre-fond);color:var(--ambre)}
.lien-discret{display:inline-flex;align-items:center;min-height:44px;padding:0;border:0;background:none;font-size:15px;line-height:20px;
  color:var(--texte-2);cursor:pointer;text-decoration:underline;text-underline-offset:3px;text-decoration-color:var(--filet)}
.ligne-age>.lien-discret{margin:-12px 0}

/* Résumé des réglages d'un projet */
.resume{display:grid;grid-template-columns:auto minmax(0,1fr);gap:var(--e2) var(--e4);padding-left:var(--retrait);font-size:15px;line-height:20px}
.resume dt{color:var(--texte-3)}
.resume dd{display:flex;flex-wrap:wrap;gap:0 var(--e3)}
.resume dd a{color:var(--texte-2);text-decoration:underline;text-underline-offset:3px;text-decoration-color:var(--filet)}
.pied{margin-top:var(--e5);padding-left:var(--retrait);font-size:13px;line-height:18px;color:var(--texte-3)}

/* Conversation */
.page.parle{display:flex;flex-direction:column;min-height:calc(100vh - 49px);min-height:calc(100dvh - 49px);padding-bottom:0}
/* Une conversation s'ouvre sur son dernier message. Tant que le script ne l'y a pas placée, son contenu reste
   invisible : sinon on en voit un instant le début, puis elle saute en bas. Sans script, il apparaît au bout de 2 s. */
.page.parle:not(.pret)>*:not(.tete):not(.tete-cale):not(.reponse){visibility:hidden;animation:apparait 0s linear 2s forwards}
@keyframes apparait{to{visibility:visible}}
.fil-etat{display:flex;align-items:flex-start;gap:var(--e3);margin-top:var(--e5);font-size:15px;line-height:20px;color:var(--texte-3)}
.fil{display:grid;gap:var(--e6);align-content:start;margin-top:var(--e6);flex:1}
/* Le fil se lit comme une messagerie : tes messages dans des bulles teintées à droite, ses réponses dans des bulles
   à gauche, les actions et les notes du système en petit entre elles. */
.moi{justify-self:end;max-width:86%;padding:10px var(--e4);border-radius:22px;border-bottom-right-radius:var(--e2);background:var(--bulle-moi);
  border:1px solid transparent;white-space:pre-wrap;overflow-wrap:anywhere}
.ia-tour{justify-items:start}
.bulle{max-width:min(92%,640px);padding:10px var(--e4);border-radius:22px;border-bottom-left-radius:var(--e2);background:var(--bulle-ia);
  border:1px solid var(--bord);box-shadow:var(--ombre)}
.bulle.prose{line-height:25px}
.bulle.prose code,.bulle.prose pre{background:var(--bulle-code)}
.image-fichier{margin:var(--e4) 0 0;padding:0}
.image-fichier a{display:inline-block;max-width:100%;line-height:0;border:1px solid var(--trait);border-radius:12px;overflow:hidden;background:var(--surface)}
.image-fichier img{display:block;max-width:100%;height:auto}
.image-fichier.vectoriel a{display:block}
.image-fichier[data-album]{touch-action:pan-y pinch-zoom}
.rond.eteint{opacity:.35;pointer-events:none}
.image-fichier.vectoriel img{width:100%}
.bouton[hidden]{display:none}
.bulle.prose pre{margin-left:calc(var(--e2) * -1);margin-right:calc(var(--e2) * -1)}
.ia-tour+.ia-tour,.moi-tour+.moi-tour{margin-top:calc(var(--e2) - var(--e6))}
.ia-tour>.heure{padding-left:var(--e2)}
/* Sous une bulle : l'heure, puis « Copier ». Le bouton garde une zone de toucher de 44 px sans élargir la ligne. */
.sous{display:flex;align-items:center;flex-wrap:wrap}
.copier{display:inline-flex;align-items:center;justify-content:center;flex:none;width:44px;height:44px;margin:-13px -14px -13px -2px;
  padding:0;border:0;background:none;font:inherit;color:var(--texte-3);cursor:pointer;-webkit-tap-highlight-color:transparent}
.sous>.copier:first-child{margin-left:-14px}
.heure .copier .ic{display:block;width:15px;height:15px;margin:0}  /* plus fort que « .heure .ic », écrit plus bas */
.heure .copier .ic-fait,.heure .copier.copie .ic-copier{display:none}
.heure .copier.copie .ic-fait{display:block}
.copier.copie{color:var(--vert)}
.copier.rate{color:var(--rouge)}
@media (hover:hover){.copier:hover{color:var(--texte-2)}}
.moi-tour>.heure{padding-right:var(--e2)}
.moi.en-attente{background:none;border:1.5px dashed var(--filet);color:var(--texte-2)}
/* Un message qui part : à sa place dans le fil dès le tap, un peu effacé tant que la session ne l'a pas. */
.moi.en-route{opacity:.6}
.moi.rate{background:none;border:1.5px solid var(--rouge);color:var(--texte-2)}
.geste{margin:-13px 0 -13px var(--e3);padding:13px 0;border:0;background:none;font:inherit;color:var(--texte-2);
  text-decoration:underline;text-underline-offset:2px;cursor:pointer}
.geste:disabled{opacity:.5;cursor:default}
.geste.confirme{color:var(--rouge);font-weight:600}
.arrive{animation:arrive .3s ease-out}
@keyframes arrive{from{opacity:0;transform:translateY(8px)}}
.heure .ic{display:inline-block;width:12px;height:12px;margin-right:var(--e1);vertical-align:-1px}
.prose{line-height:27px;min-width:0}
.prose>*+*{margin-top:var(--e3)}
.prose h3,.prose h4{font-size:17px;line-height:27px;font-weight:600}
.prose ul,.prose ol{list-style:none;display:grid;gap:var(--e1);counter-reset:n}
.prose li{position:relative;padding-left:var(--e6);overflow-wrap:anywhere}
.prose ul>li::before{content:"";position:absolute;left:8px;top:11px;width:5px;height:5px;border-radius:50%;background:currentColor}
.prose ol>li{counter-increment:n}
.prose ol>li::before{content:counter(n) ".";position:absolute;left:0;color:var(--texte-3)}
.prose code,.moi code{font:400 .88em/1 var(--mono);display:inline-block;max-width:100%;vertical-align:baseline;padding:3px 6px;border-radius:6px;
  background:var(--surface);color:var(--texte-2);overflow-wrap:anywhere}
.prose pre{background:var(--surface);border-radius:12px;padding:var(--e3) var(--e4);overflow-x:auto;font:13px/20px var(--mono)}
.prose pre code{display:block;padding:0;background:none;font:inherit;color:var(--texte)}
.prose table{display:block;overflow-x:auto;border-collapse:collapse;font-size:15px;line-height:22px}
.prose td,.prose th{border-bottom:1px solid var(--trait);padding:6px var(--e3) 6px 0;text-align:left;vertical-align:top;font-weight:400}
.prose th{color:var(--texte-3)}
.prose blockquote{margin:0;padding-left:var(--e4);border-left:1.5px solid var(--filet);color:var(--texte-2)}
.prose a{text-decoration:underline;text-underline-offset:3px;text-decoration-color:var(--filet)}
.prose a code,.intro a code{display:inline;text-decoration:underline;text-underline-offset:3px;text-decoration-color:var(--filet);
  -webkit-box-decoration-break:clone;box-decoration-break:clone}
.prose [id^="t-"]{scroll-margin-top:calc(var(--barre,49px) + 72px)}
.sommaire{margin-top:var(--e4)}
.sommaire>summary{list-style:none;cursor:pointer;display:flex;align-items:center;gap:var(--e1);min-height:44px;font-size:15px;line-height:20px;color:var(--texte-3)}
.sommaire>summary::-webkit-details-marker{display:none}
.sommaire .chevron{width:16px;height:16px}
.sommaire:not([open])>summary .chevron{transform:rotate(-90deg)}
.sommaire ul{list-style:none;margin:0;padding:0}
.sommaire li a{display:flex;align-items:center;min-height:44px;padding:4px 0;font-size:15px;line-height:20px;overflow-wrap:anywhere;color:var(--texte-2)}
.sommaire li.n2 a{padding-left:var(--e4)}
.sommaire li.n3 a{padding-left:var(--e7)}
/* Un message d'une autre session : sa bulle, avec qui l'envoie au-dessus, comme dans une conversation de groupe. */
.recu-de{display:flex;align-items:center;gap:var(--e1);padding-left:var(--e2);font-size:13px;line-height:18px;color:var(--texte-3)}
.recu-de .ic{width:14px;height:14px}
.recu-de a{color:var(--texte-2);text-decoration:underline;text-underline-offset:3px;text-decoration-color:var(--filet)}
.activite summary{display:inline-flex;align-items:center;gap:var(--e1);min-height:44px;margin:-12px 0;list-style:none;cursor:pointer;
  font-size:15px;line-height:20px;color:var(--texte-3)}
.activite summary::-webkit-details-marker{display:none}
.activite .ic{width:16px;height:16px}
.activite[open] summary{margin-bottom:0}
.activite ul{list-style:none;display:grid;gap:var(--e1);padding-left:var(--e5);font-size:15px;line-height:20px;color:var(--texte-3);overflow-wrap:anywhere}
.sys{justify-self:center;max-width:86%;font-size:13px;line-height:18px;color:var(--texte-3);text-align:center}
/* L'heure de chaque message, sous lui ; devant le texte pour une ligne du système. */
.tour{display:grid;gap:var(--e1);min-width:0}
.moi-tour{justify-items:end}
.heure{font-size:13px;line-height:18px;color:var(--texte-3);font-variant-numeric:tabular-nums}
.sys .heure{margin-right:var(--e2)}
/* Des passages répétés (« Rien de nouveau. » vingt fois, chacun avec son action) tiennent sur une ligne, à dérouler. */
.calme summary{display:flex;flex-wrap:wrap;align-items:center;gap:2px var(--e2);min-height:44px;margin:-6px 0;list-style:none;cursor:pointer;
  font-size:15px;line-height:20px;color:var(--texte-3)}
.calme summary::-webkit-details-marker{display:none}
.calme-texte{color:var(--texte-2)}
.calme-compte{display:inline-flex;align-items:center;height:22px;padding:0 var(--e2);border-radius:11px;background:var(--surface);
  font-size:13px;line-height:18px;color:var(--texte-2);font-variant-numeric:tabular-nums}
.calme-quand{flex-basis:100%;font-size:13px;line-height:18px}
.calme .chevron{width:16px;height:16px}
.calme ul{list-style:none;display:grid;gap:var(--e2);margin-top:var(--e3);font-size:15px;line-height:20px;color:var(--texte-3);overflow-wrap:anywhere}
.calme li{display:grid;grid-template-columns:minmax(64px,auto) minmax(0,1fr);column-gap:var(--e3);align-items:baseline}
.sys a{text-decoration:underline;text-underline-offset:3px}
.reponse{position:sticky;bottom:0;z-index:5;margin:var(--e4) calc(var(--marge)*-1) 0;
  padding:var(--e5) var(--marge) calc(var(--e3) + env(safe-area-inset-bottom));background:linear-gradient(to top,var(--fond) 72%,transparent)}
.reponse form{position:relative;padding:var(--e1);border-radius:26px;background:var(--surface-2);border:1px solid var(--bord);box-shadow:var(--ombre)}
.saisir{display:flex;align-items:flex-end;gap:2px}
/* Les boutons ronds du champ : joindre à gauche, dicter à droite. */
.touche{flex:none;display:grid;place-items:center;width:44px;height:44px;border-radius:50%;border:0;padding:0;background:none;
  color:var(--texte-2);cursor:pointer}
.touche:active{background:var(--surface)}
.touche:focus-visible{outline:2px solid var(--bleu);outline-offset:-2px}
.touche .ic-arret,.touche .ic-attente{display:none}
.touche.enregistre{background:var(--rouge);color:var(--blanc)}
.touche.enregistre .ic-micro{display:none}
.touche.enregistre .ic-arret{display:block}
/* La dictée en cours : au-dessus du champ, un point rouge, l'onde du micro et la durée. L'onde suit le niveau de ce que le
   micro capte : plate dans le silence, elle monte quand tu parles. C'est elle qui dit que ça tourne : le point rouge reste
   fixe. Le point s'aligne sur « + », l'onde sur le texte. */
.dictee{display:grid;grid-template-columns:44px minmax(0,1fr) auto;align-items:center;column-gap:6px;min-height:40px;
  padding-right:var(--e4)}
.dictee[hidden]{display:none}
.dictee-point{justify-self:center;width:8px;height:8px;border-radius:50%;background:var(--rouge)}
.dictee-onde{display:block;width:100%;height:32px;color:var(--texte-2);
  -webkit-mask-image:linear-gradient(to right,transparent,#000 40px);mask-image:linear-gradient(to right,transparent,#000 40px)}
.dictee-temps{font-size:15px;line-height:20px;color:var(--texte);font-variant-numeric:tabular-nums}
/* Pendant la transcription, l'onde enregistrée reste, figée et estompée, avec sa durée. */
.dictee.transcrit .dictee-point{background:var(--texte-3)}
.dictee.transcrit .dictee-onde{opacity:.45}
.dictee.transcrit .dictee-temps{color:var(--texte-3)}
/* Pendant la transcription, le micro laisse sa place au signe d'attente : jamais deux signes dans le bouton. */
.touche.transcrit{pointer-events:none}
.touche.transcrit .ic-micro{display:none}
.touche.transcrit .ic-attente{display:block}
/* Les pièces choisies, avant l'envoi. */
.joints{display:flex;flex-wrap:wrap;gap:var(--e2);padding:var(--e2) var(--e2) var(--e1)}
.joints[hidden]{display:none}
.joint{display:flex;align-items:center;gap:var(--e2);max-width:100%;min-height:44px;padding:4px 2px 4px var(--e2);border-radius:14px;
  background:var(--surface);border:1px solid var(--bord);font-size:13px;line-height:18px}
.joint img{width:34px;height:34px;border-radius:8px;object-fit:cover;flex:none}
.joint .ic{flex:none;color:var(--texte-3)}
.joint span{min-width:0;max-width:150px;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.joint button{flex:none;display:grid;place-items:center;width:36px;height:36px;border:0;border-radius:50%;background:none;
  color:var(--texte-3);font-size:20px;line-height:1;cursor:pointer}
/* Les pièces d'un message déjà envoyé. */
.joints-lus{display:flex;flex-wrap:wrap;gap:var(--e2);margin-top:var(--e2);white-space:normal}
.joint-lu{display:inline-flex;align-items:center;gap:var(--e2);max-width:100%;padding:6px var(--e3) 6px var(--e2);border-radius:12px;
  background:var(--surface-2);border:1px solid var(--bord);font-size:13px;line-height:18px;text-decoration:none;color:inherit}
.joint-lu span{min-width:0;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.joint-lu.image{padding:0;overflow:hidden}
.joint-lu.image img{display:block;width:96px;height:96px;object-fit:cover}
/* Les commandes « / » : leur liste s'ouvre au-dessus du champ, filtrée à mesure qu'on tape ; la ligne d'aide, au-dessus
   du texte, rappelle les arguments de la commande écrite. Lignes de 44 px pour le doigt ; la liste défile seule. */
.commandes{position:absolute;left:0;right:0;bottom:calc(100% + var(--e2));z-index:6;max-height:360px;overflow-y:auto;
  overscroll-behavior:contain;margin:0;padding:var(--e1);list-style:none;border-radius:20px;background:var(--surface-2);
  border:1px solid var(--bord);box-shadow:var(--ombre)}
.commandes[hidden]{display:none}
.commande{display:grid;grid-template-columns:minmax(0,1fr) auto;column-gap:var(--e3);align-items:baseline;min-height:44px;
  padding:var(--e2) var(--e3);border-radius:14px;cursor:pointer}
.commande[aria-selected=true]{background:var(--surface)}
@media (hover:hover){.commande:hover{background:var(--surface)}}
.commande-tete{min-width:0;overflow:hidden;white-space:nowrap;text-overflow:ellipsis;font-size:15px;line-height:20px}
.commande-nom{font-weight:600}
.commande-arg{margin-left:var(--e2);font:13px/20px var(--mono);color:var(--texte-3)}
.commande-source{font-size:13px;line-height:18px;color:var(--texte-3)}
.commande-desc{grid-column:1/-1;overflow:hidden;white-space:nowrap;text-overflow:ellipsis;font-size:13px;line-height:18px;color:var(--texte-2)}
.commandes-groupe{padding:var(--e3) var(--e3) var(--e1);font-size:13px;line-height:18px;font-weight:600;color:var(--texte-3)}
.commandes-groupe:first-child{padding-top:var(--e2)}
.commandes-note{padding:var(--e3);font-size:15px;line-height:20px;color:var(--texte-2)}
.commande-aide{padding:var(--e2) var(--e3) 0;overflow:hidden;white-space:nowrap;text-overflow:ellipsis;font-size:13px;line-height:18px;
  color:var(--texte-3)}
.commande-aide[hidden]{display:none}
.commande-aide b{font:600 13px/18px var(--mono);color:var(--texte-2)}
/* Ce qu'une commande « / » a affiché, dans le fil : comme dans le terminal, sans ses couleurs. */
.sortie{max-height:24em;overflow:auto}
.reponse textarea{flex:1;min-width:0;min-height:44px;max-height:168px;padding:10px var(--e1);border:0;background:none;resize:none;outline:none;
  font-size:17px;line-height:24px;field-sizing:content}
.reponse textarea::placeholder,.saisie::placeholder,.texte-long::placeholder{color:var(--texte-3);opacity:1}
.reponse form:focus-within{outline:2px solid var(--bleu);outline-offset:2px}
.envoi{display:grid;place-items:center;width:44px;height:44px;border-radius:50%;border:0;padding:0;background:var(--envoi);color:var(--blanc);cursor:pointer}
.envoi .ic-attente{display:none}
.envoi.part{pointer-events:none;opacity:.75}
.envoi.part .ic-envoi{display:none}
.envoi.part .ic-attente{display:block}
.envoi:active{transform:scale(.94)}
.lecteur{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
.reponse:not(:has(form,.plan,.travail)){display:none}
/* L'indicateur de travail : une étoile qui tourne (le script fait défiler ses formes), ce qu'elle fait, depuis quand ;
   dessous, la phrase où Claude Code résume où elle en est. */
.travail{display:flex;align-items:flex-start;gap:var(--e2);padding:0 var(--e3) var(--e2);font-size:14px;line-height:20px;color:var(--texte-2)}
.travail-ligne{display:flex;align-items:baseline;gap:6px;min-width:0}
.travail-verbe{min-width:0;overflow:hidden;white-space:nowrap;text-overflow:ellipsis;color:var(--texte)}
.travail-depuis{flex:none;font-variant-numeric:tabular-nums;color:var(--texte-3)}
.travail-detail{font-size:13px;line-height:18px;color:var(--texte-3);
  overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.travail-signe{flex:none;display:flex;align-items:center;justify-content:center;width:20px;height:20px}
.travail-signe .horloge{width:15px;height:15px;color:var(--texte-3)}
.travail-texte{min-width:0;flex:1}
.agents summary .ic.etoile{margin:0 3px}
.agents-liste li.agents-groupe{display:block;margin-top:var(--e2);font-size:13px;line-height:18px;color:var(--texte-3)}
.agents-liste li.agents-groupe:first-child{margin-top:0}
.agents-liste li.agent>span{display:grid;min-width:0}
.agent-nom{overflow-wrap:anywhere}
.agent-meta,.agent-outil{font-size:13px;line-height:18px;color:var(--texte-3);font-variant-numeric:tabular-nums}
.agent-outil{overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.agents-liste li.fait .agent-nom,.agents-liste li.echec .agent-nom,.agents-liste li.arrete .agent-nom{color:var(--texte-2)}
/* Le plan d'une session : replié, un anneau et un compte ; ouvert, ses étapes. */
.plan{margin-bottom:var(--e2);border-radius:22px;background:var(--surface-2);border:1px solid var(--bord);box-shadow:var(--ombre)}
.reponse:not(:has(form)) .plan{margin-bottom:0}
.plan summary{display:flex;align-items:center;gap:var(--e3);min-height:44px;padding:0 var(--e4) 0 var(--e3);list-style:none;cursor:pointer;
  font-size:15px;line-height:20px;border-radius:22px}
.plan summary::-webkit-details-marker{display:none}
.plan summary:focus-visible{outline:2px solid var(--bleu);outline-offset:2px}
.plan .anneau{width:22px;height:22px;flex:none;fill:none;stroke:var(--texte);stroke-width:2.4;stroke-linecap:round}
.plan .anneau circle[stroke-dasharray^="0 "]{stroke-opacity:0}
.plan-compte{flex:none;font-variant-numeric:tabular-nums;color:var(--texte-2)}
.plan-titre{flex:1;min-width:0;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.plan summary .chevron{flex:none;width:16px;height:16px;color:var(--texte-3);transform:rotate(180deg)}
.plan[open] summary .chevron{transform:none}
.plan-liste{list-style:none;display:grid;gap:var(--e2);max-height:38vh;max-height:38dvh;overflow-y:auto;margin:0;
  padding:var(--e1) var(--e4) var(--e3) var(--e3);font-size:15px;line-height:22px}
.plan-liste li{display:grid;grid-template-columns:22px minmax(0,1fr);column-gap:var(--e3);align-items:start;overflow-wrap:anywhere}
.plan-liste li .ic{margin-top:1px}
.plan-liste li.fait,.plan-liste li.attente{color:var(--texte-3)}
.envoye{min-height:18px;padding:var(--e1) var(--e5) 0;font-size:13px;line-height:18px;color:var(--texte-3)}
.envoye:empty{min-height:0;padding:0}
/* Clavier du téléphone ouvert : il recouvre la barre d'accueil, la marge qu'on lui réservait sous le champ ne sert plus.
   Sans cela le champ flottait à près de 70 px au-dessus du clavier (ligne d'état vide comprise). La classe « clavier »
   est posée par le script quand la zone visible rétrécit.
   Jamais de mise en page liée au focus ici : sur iOS, toucher un bouton retire le focus du champ AVANT le clic. Une
   marge qui change à cet instant déplace la barre de 38 px sous le doigt, et le clic tombe à côté du bouton : il
   fallait toucher deux fois « + », le micro ou l'envoi quand le clavier était ouvert.
   Et jamais de changement de hauteur : la marge retirée en bas est rendue en haut, la barre garde sa taille. Sinon la
   page raccourcit, son défilement recule tout seul, et ce recul annule celui qu'iOS fait au même moment pour remonter
   le champ au-dessus du clavier : le champ restait caché derrière. */
body.clavier .reponse{padding-top:calc(var(--e5) + var(--e3) + env(safe-area-inset-bottom) - var(--e2));padding-bottom:var(--e2)}
/* Le bouton reçoit le toucher lui-même, pas le dessin qu'il contient. */
.touche svg,.envoi svg{pointer-events:none}

/* Formulaires. Choisir : le nom à gauche, la valeur à droite. Écrire : un champ sur surface, son nom au-dessus. */
.champs{display:grid}
.champ{position:relative;display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:center;column-gap:var(--e4);min-height:44px}
.champ>label{font-size:15px;line-height:20px;color:var(--texte-2)}
.champ select{-webkit-appearance:none;appearance:none;min-height:44px;max-width:100%;padding:0 22px 0 var(--e2);border:0;border-radius:var(--e2);
  background:transparent;font-size:15px;line-height:20px;font-weight:600;color:var(--texte);text-align:right;text-align-last:right;cursor:pointer}
.champ>.ic{position:absolute;right:0;top:50%;width:16px;height:16px;margin-top:-8px;color:var(--texte-3);pointer-events:none}
.pile{display:grid;gap:var(--e2)}
.pile+.pile,.pile+.avance,.champs+.pile{margin-top:var(--e5)}
.pile>label{font-size:15px;line-height:20px;color:var(--texte-3)}
.saisie,.texte-long{-webkit-appearance:none;appearance:none;display:block;width:100%;border:1px solid var(--bord);background:var(--surface);
  border-radius:14px;font-size:17px;line-height:24px}
.saisie{height:48px;padding:0 var(--e4)}
.texte-long{padding:var(--e3) var(--e4);min-height:96px;field-sizing:content;resize:vertical;font-size:15px;line-height:22px}
.coche{display:grid;grid-template-columns:22px minmax(0,1fr);column-gap:var(--e3);align-items:start;padding:11px 0;font-size:15px;line-height:22px;
  color:var(--texte-2);cursor:pointer}
.coche input{width:22px;height:22px;margin:0;accent-color:var(--vert)}
.coche:has(input:disabled){color:var(--texte-3);cursor:default}
.coche:has(input:disabled) input{opacity:.45}
.coche-nom{color:var(--texte);font-size:17px;overflow-wrap:anywhere}
.coche:has(input:disabled) .coche-nom{color:var(--texte-3)}
.interrupteur{-webkit-appearance:none;appearance:none;flex:none;position:relative;width:52px;height:32px;border-radius:16px;margin:0;
  background:var(--filet);cursor:pointer;transition:background-color .15s}
.interrupteur::before{content:"";position:absolute;inset:-6px 0}
.interrupteur::after{content:"";position:absolute;left:3px;top:3px;width:26px;height:26px;border-radius:50%;background:var(--blanc);
  box-shadow:0 1px 3px rgba(0,0,0,.3);transition:transform .15s}
.interrupteur:checked{background:var(--vert)}
.interrupteur:checked::after{transform:translateX(20px)}
/* La consigne dépend de l'interrupteur : elle disparaît, et le filet avec elle, quand il est éteint. */
.langue>.ligne-age{display:flex;align-items:center;margin:-6px 0;align-self:center}
.langue .periode{margin:0}
.bascule{--fin-coude:10px}
.bascule>.ligne-age{display:flex;align-items:center;height:44px;margin:-10px 0;align-self:start}
.bascule>.ligne-statut{margin-top:var(--e1)}
.bascule label{cursor:pointer}
.bascule:has(.interrupteur:not(:checked)) .depend{display:none}
.bascule.lie:has(.interrupteur:not(:checked))::before{display:none}
.depend .lien-discret{margin-top:var(--e1)}
.chemin{display:flex;flex-wrap:wrap;align-items:center;font-size:15px;line-height:20px;color:var(--texte-3)}
.chemin a{display:inline-flex;align-items:center;justify-content:center;min-height:44px;min-width:44px;padding:0 var(--e2);color:var(--texte-2);
  text-decoration:underline;text-underline-offset:3px;text-decoration-color:var(--filet)}
.chemin a[aria-current]{color:var(--texte);font-weight:600;text-decoration:none}
.avance>summary{list-style:none;cursor:pointer;min-height:44px}
.avance>summary::-webkit-details-marker{display:none}
.avance>summary .ligne-age{align-self:center;line-height:0}
.avance[open]>summary .ligne-statut{display:none}
.avance .lignes.formulaire{margin-top:var(--e5)}
.etape{display:inline-grid;place-items:center;width:20px;height:20px;margin-top:2px;border-radius:50%;background:var(--surface);
  font-size:13px;line-height:20px;color:var(--texte-2);grid-row:1;grid-column:1}
@media (prefers-reduced-motion:reduce){*,*::before,*::after{transition:none!important;animation:none!important}}

/* Statistiques : une seule teinte de données (--donnee), le reste en gris ; le vert, l'ambre et le rouge restent aux états. */
.periode{display:flex;width:fit-content;max-width:100%;margin:var(--e4) auto 0;padding:2px;border-radius:18px;background:var(--surface);overflow-x:auto;scrollbar-width:none}
.periode::-webkit-scrollbar{display:none}
.periode a,.periode button{position:relative;flex:none;display:grid;place-items:center;min-height:32px;padding:0 var(--e3);border-radius:16px;font-size:13px;line-height:18px;color:var(--texte-2);white-space:nowrap}
.periode a::before{content:"";position:absolute;inset:-6px 0}
.periode button{border:0;background:none;font-family:inherit;cursor:pointer}
.periode a[aria-current],.periode button[aria-pressed=true]{background:var(--surface-3);color:var(--texte);font-weight:600;box-shadow:var(--ombre)}
.verdict{padding-top:var(--e5)}
.verdict h1{display:flex;align-items:center;gap:var(--e3);font-size:22px;line-height:28px;font-weight:600;letter-spacing:-.2px;text-wrap:balance}
.verdict h1 .ic{width:28px;height:28px}
.verdict .lignes{margin-top:var(--e5)}
.signal-mot{color:var(--texte-3);font-size:15px}
.tuiles{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:var(--e3);margin-top:var(--e5)}
@media (min-width:600px){.tuiles{grid-template-columns:repeat(3,minmax(0,1fr))}}
.tuile{background:var(--surface);border-radius:12px;padding:var(--e3)}
.tuile p+p{margin-top:2px}
.tuile-nom,.tuile-note{font-size:13px;line-height:18px;color:var(--texte-3)}
.tuile-val{font-size:28px;line-height:34px;font-weight:600}
.tuile-delta{font-size:13px;line-height:18px;font-weight:600}
.graph{margin-top:var(--e6)}
.graph figcaption{margin-bottom:var(--e2);font-size:15px;line-height:20px;color:var(--texte-3)}
.graph svg{width:100%;max-width:400px;height:auto;overflow:visible}
.g-barre{fill:var(--donnee)}
.g-auj{opacity:.55}
.g-grille{stroke:var(--trait);stroke-width:1}
.g-txt{fill:var(--texte-3);font-size:12px;font-variant-numeric:tabular-nums}
.g-lib{fill:var(--texte-2);font-size:12px}
.g-val{fill:var(--texte-2)}
.g-p90{stroke:var(--texte-2);stroke-width:2}
.g-zone{fill:transparent}
.g-col:hover .g-barre,.g-col:focus .g-barre{opacity:.75}
.g-col:focus{outline:none}
.g-col:focus-visible .g-zone{stroke:var(--bleu);stroke-width:2}
.g-chiffres{margin-top:var(--e2)}
.g-chiffres>summary{display:inline-flex;align-items:center;min-height:44px;list-style:none;cursor:pointer;font-size:13px;color:var(--texte-3)}
.g-chiffres>summary::-webkit-details-marker{display:none}
.g-chiffres>summary::after{content:"";width:6px;height:6px;margin-left:var(--e2);border:solid var(--texte-3);border-width:0 1.5px 1.5px 0;transform:rotate(45deg) translateY(-2px)}
.g-chiffres[open]>summary::after{transform:rotate(-135deg)}
.t-defile{overflow-x:auto}
.t-stats{width:100%;border-collapse:collapse;font-size:13px;line-height:18px;font-variant-numeric:tabular-nums}
.t-stats th,.t-stats td{padding:6px var(--e2);border-bottom:1px solid var(--trait);text-align:left;font-weight:400;white-space:nowrap}
.t-stats thead th{color:var(--texte-3)}
.t-stats .num{text-align:right}
.t-cmp th:first-child,.t-cmp td:first-child{position:sticky;left:0;background:var(--fond)}
@media (max-width:560px){.t-cmp th,.t-cmp td{vertical-align:top;padding-left:6px;padding-right:6px}
.t-cmp th:first-child,.t-cmp td:nth-child(4){white-space:normal}.t-cmp th:first-child{max-width:96px}.t-cmp td:nth-child(4){min-width:72px}}
.t-stats caption{text-align:left;color:var(--texte-3);padding-bottom:var(--e1)}
.stat-liste{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:var(--e3) var(--e4);font-size:15px;line-height:20px}
.stat-liste dd{text-align:right;font-weight:600;font-variant-numeric:tabular-nums}
.stat-n{display:block;font-size:13px;line-height:18px;color:var(--texte-3);font-weight:400}
.stat-note{margin-top:var(--e2);font-size:13px;line-height:18px;color:var(--texte-3)}
.stat-top{display:grid;gap:var(--e3);list-style:none;font-size:15px;line-height:20px}
.stat-top li{display:grid;grid-template-columns:auto minmax(0,1fr);gap:var(--e3)}
.stat-top .top-val{font-weight:600;font-variant-numeric:tabular-nums}
.stat-top a{text-decoration:underline;text-underline-offset:3px;text-decoration-color:var(--filet)}
.stat-projets{display:grid;gap:var(--e3)}
.stat-projet{background:var(--surface);border-radius:12px;padding:var(--e3)}
.stat-projet-nom{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:var(--e2);font-size:17px;line-height:24px;font-weight:600}
.stat-etat{display:inline-flex;align-items:center;gap:var(--e1);font-size:13px;line-height:18px;font-weight:400;color:var(--texte-2)}
.stat-etat .ic{width:16px;height:16px}
.meter{display:block;height:8px;margin:var(--e2) 0 var(--e3);border-radius:4px;background:var(--trait);overflow:hidden}
.meter-fill{display:block;height:100%;border-radius:4px;background:var(--donnee)}
.stat-grille{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:var(--e1) var(--e4);font-size:13px;line-height:18px}
.stat-grille dt{color:var(--texte-3)}
.stat-grille dd{text-align:right;font-variant-numeric:tabular-nums}
.g-ligne{fill:none;stroke:var(--donnee);stroke-width:2}
.g-ref{fill:none;stroke:var(--texte-3);stroke-width:2;stroke-dasharray:4 3}
.g-pt{fill:var(--donnee);stroke:var(--fond);stroke-width:2}
.g-creux{fill:var(--fond);stroke:var(--texte-3);stroke-width:2}
.g-fort{font-weight:600}
.g-halo{paint-order:stroke;stroke:var(--fond);stroke-width:3px;stroke-linejoin:round}
.g-legende{display:flex;gap:var(--e4);margin-bottom:var(--e2);font-size:13px;line-height:18px;color:var(--texte-2)}
.g-legende span{display:inline-flex;align-items:center;gap:var(--e2)}
.g-legende svg{width:20px;height:8px}
.stat-phrase{display:flex;align-items:flex-start;gap:var(--e3);margin-top:var(--e3);font-size:15px;line-height:20px}
.stat-phrase .ic{flex:none;width:20px;height:20px}
.groupe>.t-defile{margin-top:var(--e4)}
.g-estime{fill:none;stroke:var(--texte-3);stroke-width:1.5;stroke-dasharray:2 4}
.marge-verdict{display:flex;align-items:flex-start;gap:var(--e3);margin-top:var(--e2)}
.marge-verdict>.ic{flex:none;width:24px;height:24px}
.marge-verdict>div{min-width:0}
.marge-titre{font-size:17px;line-height:24px;font-weight:600}
.marge-verdict p+p,.marge-texte{margin-top:var(--e1);font-size:15px;line-height:22px;color:var(--texte-2)}
.marge-texte{margin-top:var(--e4)}
.marge-verdict a,.marge-lien{text-decoration:underline;text-underline-offset:3px;text-decoration-color:var(--filet)}
.marge-verdict .marge-bas{margin-top:var(--e3);margin-bottom:var(--e5)}
.marge-form{margin-top:var(--e5)}
.marge-form fieldset{min-width:0;border:0;padding:0}
.marge-form legend{padding:0;font-size:15px;line-height:20px;font-weight:600}
.marge-form .coche{align-items:center;margin-bottom:0;padding:6px 0}
.marge-form .coche>span{display:inline-flex;flex-wrap:wrap;align-items:center}
.coche input.marge-nombre{display:inline-block;width:76px;height:44px;margin:0 var(--e1);padding:0 var(--e2);border:1px solid var(--bord);
  border-radius:var(--e2);background:var(--surface);font-size:15px;line-height:20px;accent-color:auto}
.marge-form .rangee{margin-top:var(--e3)}
.marge-details{display:grid;gap:var(--e1);margin-top:var(--e3);font-size:15px;line-height:22px;color:var(--texte-2)}
@media (forced-colors:active){.g-barre,.meter-fill{fill:CanvasText;background:CanvasText}
  .g-ligne,.g-ref,.g-creux,.g-estime{stroke:CanvasText}.g-pt{fill:CanvasText;stroke:Canvas}.g-creux{fill:Canvas}}

/* Pages : les annonces et les formulaires au langage de l'accueil. Une annonce est un panneau teinté selon son genre ;
   une section de formulaire est une carte blanche (gris très sombre en mode sombre) ; ses champs s'en détachent. */
.lignes.haut{gap:var(--e3);margin-top:var(--e5)}
.lignes>li.ligne[data-genre]{padding:var(--e3) var(--e4);border-radius:16px;background:var(--surface)}
.lignes>li.ligne[data-genre=ok]{background:var(--vert-fond)}
.lignes>li.ligne[data-genre=bad]{background:var(--rouge-fond)}
.lignes>li.ligne[data-genre=pause],.lignes>li.ligne[data-genre=autre]{background:var(--ambre-fond)}
.lignes>li.ligne[data-genre]::before{display:none}
.lignes>li.ligne[data-genre] .ligne-statut,.lignes>li.ligne[data-genre] .signal-mot{color:var(--texte-2)}
.lignes.formulaire{gap:var(--e3);margin-top:var(--e5)}
.lignes.formulaire>li.ligne{padding:var(--e4);border-radius:16px;background:var(--panneau);border:1px solid var(--bord);box-shadow:var(--ombre)}
.lignes.formulaire>li.ligne::before{display:none}
.lignes.formulaire .champs>.champ+.champ{border-top:1px solid var(--trait)}
.lignes.formulaire .saisie,.lignes.formulaire .texte-long,.panneau-texte .saisie,.panneau-texte .texte-long{background:var(--pastille-panneau)}
.lignes.formulaire .saisie::placeholder,.lignes.formulaire .texte-long::placeholder{color:var(--indice-panneau)}
.lignes.formulaire .terminal,.panneau .terminal{background:var(--pastille-panneau)}
.lignes.formulaire+.bouton-principal,form>.bouton-principal{margin-top:var(--e5)}
.panneau-texte>form.ligne-suite{margin-top:0}
.panneau-texte .pied{padding-left:0}
.bloc>.intro:first-of-type{margin-top:calc(-1 * var(--e1))}
:is(.page,.col)>.panneau.action-seule{margin-top:var(--e8)}
.ligne-titre.c-rouge{color:var(--rouge)}
.deux-champs{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:var(--e3)}
.sous-titre{font-size:15px;line-height:20px;color:var(--texte-3)}
.sous-titre.fort{font-size:17px;line-height:24px;font-weight:600;color:var(--texte)}
.panneau.avance>summary{padding:var(--e3) var(--e4)}
.panneau.avance>:not(summary){margin-left:var(--e4);margin-right:var(--e4)}
.panneau.avance>:last-child{margin-bottom:var(--e4)}
/* Statistiques : les titres de section comme à l'accueil ; les chiffres, les projets et les listes en panneaux. Les
   graphiques restent sur le fond de la page, où leurs points et leurs halos prennent sa couleur. */
section.groupe:has(>h2.groupe-titre){margin-top:var(--e8)}
h2.groupe-titre{min-height:0;margin-bottom:var(--e3);font-size:20px;line-height:26px;font-weight:600;letter-spacing:-.2px;color:var(--texte)}
h3.groupe-titre{min-height:0;margin:var(--e6) 0 var(--e3);font-size:17px;line-height:24px;font-weight:600;color:var(--texte)}
.tuile,.stat-projet,.stat-top,.stat-liste{background:var(--panneau);border:1px solid var(--bord);box-shadow:var(--ombre);border-radius:16px}
.tuile{padding:var(--e3) var(--e4)}
.stat-projet{padding:var(--e4)}
.stat-projet .meter{background:var(--pastille-panneau)}
.stat-top{gap:0}
.stat-top li{position:relative;padding:var(--e3) var(--e4)}
.stat-top li+li::before{content:"";position:absolute;top:0;left:var(--e4);right:0;height:1px;background:var(--trait)}
.stat-liste{padding:var(--e4)}
.stat-liste+.stat-liste{margin-top:var(--e3)}
.stat-top li.va{grid-template-columns:auto minmax(0,1fr) 14px}
.stat-top li.va>.va-signe{align-self:center;width:14px;height:14px;color:var(--texte-3);stroke-width:2}
.stat-top li.va a::after,.stat-projet-nom a::after{content:"";position:absolute;inset:0}
.stat-top li.va a:focus-visible,.stat-projet-nom a:focus-visible{outline:none}
.stat-top li.va:has(a:focus-visible),.stat-projet:has(.stat-projet-nom a:focus-visible){outline:2px solid var(--bleu);outline-offset:-2px}
@media (hover:hover){.stat-top li.va:has(a:hover),.stat-projet:has(.stat-projet-nom a:hover){background:var(--survol)}}
.stat-top li.va:has(a:active),.stat-projet:has(.stat-projet-nom a:active){background:var(--survol-appui)}
.stat-top li.va a,.stat-projet-nom a{text-decoration:none}
.stat-projet{position:relative}
.stat-projet-nom>a{display:inline-flex;align-items:center;gap:var(--e2)}
.stat-projet-nom .va-signe{width:14px;height:14px;color:var(--texte-3);stroke-width:2}
.stat-projet .stat-etat{position:relative;z-index:1;pointer-events:none}
/* Code : lignes, langages, dépôts et contributeurs. Une couleur par langage, la même partout sur la page (le rang du
   langage dans le projet, jamais dans un dépôt) ; les couleurs sont vérifiées pour les trois daltonismes, et chaque
   part est aussi écrite en toutes lettres. */
:root{--l1:#5646c2;--l2:#16878a;--l3:#e0823a;--l4:#8c2f6a;--l5:#63a9e8;--l0:#bdb9ae}
@media (prefers-color-scheme:dark){:root{--l1:#a59be6;--l2:#5cc8c0;--l3:#f2a25e;--l4:#c0508e;--l5:#2f72c4;--l0:#5a5955}}
.code-carte{padding:var(--e4);background:var(--panneau);border:1px solid var(--bord);box-shadow:var(--ombre);border-radius:16px}
.code-total{display:flex;flex-wrap:wrap;align-items:baseline;column-gap:var(--e2);font-size:17px;line-height:24px;color:var(--texte-2)}
.code-total strong{font-size:28px;line-height:34px;font-weight:600;color:var(--texte);font-variant-numeric:tabular-nums}
.code-sous{margin-top:2px;font-size:13px;line-height:18px;color:var(--texte-3)}
.langues{display:flex;gap:2px;height:12px;margin:var(--e4) 0 var(--e3);border-radius:4px;overflow:hidden}
.langues>span{display:block;min-width:2px;flex-basis:0;flex-shrink:1}
.langues.fin{height:6px;margin:var(--e2) 0 var(--e1);border-radius:3px}
.langues-legende{display:grid;gap:var(--e1) var(--e4);max-width:560px;grid-template-columns:repeat(auto-fill,minmax(136px,1fr));list-style:none;font-size:15px;line-height:20px}
.langues-legende li{display:flex;align-items:center;gap:var(--e2);min-width:0}
.langues-legende .nom{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.langues-legende .part{margin-left:auto;font-weight:600;font-variant-numeric:tabular-nums}
.pastille-l{flex:none;width:10px;height:10px;border-radius:3px}
.langues>span,.pastille-l{forced-color-adjust:none}
.code-carte .stat-note{margin-top:var(--e3)}
.code-liste li{display:block}
.stat-note+.code-liste{margin-top:var(--e3)}
.code-ligne{display:flex;align-items:baseline;justify-content:space-between;gap:var(--e3)}
.code-ligne .nom{min-width:0;font-weight:600;overflow-wrap:anywhere}
.code-ligne .val{flex:none;font-weight:600;font-variant-numeric:tabular-nums}
.code-detail{font-size:13px;line-height:18px;color:var(--texte-3);font-variant-numeric:tabular-nums}
.code-liste .meter{margin:var(--e2) 0 var(--e1);height:6px;background:var(--pastille-panneau)}
.code-plus{color:var(--vert)}.code-moins{color:var(--rouge)}
.periode.gauche{margin:0}
.contrib-dates{margin:var(--e1) 0 var(--e2)}
.contrib-dates>summary{display:inline-flex;align-items:center;min-height:44px;list-style:none;cursor:pointer;font-size:15px;line-height:20px;
  color:var(--texte-2);text-decoration:underline;text-underline-offset:3px;text-decoration-color:var(--filet)}
.contrib-dates>summary::-webkit-details-marker{display:none}
.contrib-dates form{display:flex;flex-wrap:wrap;align-items:flex-end;gap:var(--e3);margin-top:var(--e1)}
.contrib-dates label{display:grid;gap:var(--e1);font-size:13px;line-height:18px;color:var(--texte-3)}
.contrib-dates .saisie{width:auto;min-width:150px;height:44px;padding:0 var(--e3);font-size:15px;color:var(--texte)}
.contrib-liste{list-style:none;margin:var(--e1) calc(-1 * var(--e4)) calc(-1 * var(--e3))}
.contrib-liste li{position:relative;display:grid;grid-template-columns:10px minmax(0,1fr);column-gap:var(--e3);padding:var(--e3) var(--e4)}
.contrib-liste li.va{grid-template-columns:10px minmax(0,1fr) 14px}
.contrib-liste li+li::before{content:"";position:absolute;top:0;left:calc(var(--e4) + 22px);right:var(--e4);height:1px;background:var(--trait)}
.contrib-liste .pastille-l{margin-top:7px}
.contrib-liste .va-signe{align-self:center;width:14px;height:14px;color:var(--texte-3);stroke-width:2}
.contrib-liste a.nom{text-decoration:none}
.contrib-liste a.nom::after,.commit-liste a::after{content:"";position:absolute;inset:0}
.contrib-liste a.nom:focus-visible,.commit-liste a:focus-visible{outline:none}
.contrib-liste li:has(a:focus-visible),.commit-liste li:has(a:focus-visible){outline:2px solid var(--bleu);outline-offset:-2px;border-radius:8px}
@media (hover:hover){.contrib-liste li:has(a:hover){background:var(--survol)}}
.contrib-liste li:has(a:active){background:var(--survol-appui)}
.commit-liste li{display:block}
.commit-liste li.va{display:grid;grid-template-columns:minmax(0,1fr) 14px;gap:var(--e3);align-items:center}
.commit-titre{display:block;overflow-wrap:anywhere;font-size:15px;line-height:20px}
.commit-liste a{text-decoration:none}
.commit-sha{font-family:var(--mono);font-size:12px}
.haut-contrib{margin-top:var(--e5)}
.contrib-resume{display:flex;align-items:baseline;gap:var(--e2)}
.contrib-resume .pastille-l{position:relative;top:1px}
h2.jour-commits{margin:var(--e6) 0 var(--e3);font-size:17px;line-height:24px}
.pages-commits{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:var(--e3);margin-top:var(--e5)}
.code-carte>.langues:first-child{margin-top:0}
.deux-champs>.pile{margin-top:0}
.panneau-texte .pile>.pied{margin-top:0}
.champ{grid-template-columns:minmax(0,1fr) minmax(0,max-content)}
.champ>label{min-width:7.5em}
.champ select{min-width:0;width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.panneau-texte .champs>.champ+.champ{border-top:1px solid var(--trait)}
.panneau-texte .saisie::placeholder,.panneau-texte .texte-long::placeholder{color:var(--indice-panneau)}
.titre-liste{margin:var(--e6) 0 var(--e2);font-size:17px;line-height:24px;font-weight:600}
.bloc>.panneau+.bouton-principal{margin-top:var(--e5)}
/* Avec une souris ou un pavé tactile : chaque commande répond au survol, et s'enfonce un peu sous le clic. Sur un
   écran tactile (pointeur grossier, sans survol), rien de ceci ne s'applique. */
@media (hover:hover) and (pointer:fine){
  .bouton,.rond,.onglets a,.periode a,.lien-discret{transition:background-color .15s ease-out,color .15s ease-out,
    text-decoration-color .15s ease-out,transform .1s ease-out,box-shadow .15s ease-out}
  .bouton:hover,.rond:hover{background:var(--surface)}
  .bouton.plein:hover{background:color-mix(in srgb,var(--texte) 84%,var(--fond));border-color:transparent}
  .bouton.danger:hover{background:var(--rouge-fond)}
  .bouton:active,.rond:active{transform:scale(.97)}
  .onglets a:not([aria-current]):hover,.periode a:not([aria-current]):hover,.periode button[aria-pressed=false]:hover{color:var(--texte);background:var(--survol-appui)}
  .lien-discret:hover{color:var(--texte);text-decoration-color:currentColor}
}
/* Grand écran (1024 px et plus). Sur un téléphone, rien de ce bloc ne change l'affichage : la colonne de gauche reste
   cachée, et les enveloppes de colonnes (.col) s'effacent (display:contents) : leurs blocs s'enchaînent comme avant.
   Sur un ordinateur, l'app devient un poste de travail : une colonne de navigation fixe à gauche (l'accueil et ce qui
   t'y attend, les statistiques, chaque projet et son état, la limite de la semaine en bas) remplace la barre du haut ;
   le titre de la page s'aligne à gauche au-dessus de ses onglets ; le contenu prend la largeur : deux colonnes à
   l'accueil et sur un projet, une grille de tableau de bord pour les statistiques, une colonne de lecture ailleurs. */
.cote{display:none}
.col{display:contents}
html.ouverture main.page>.col>*{animation:ouv-entre .6s cubic-bezier(.2,.7,.2,1) 1.735s both}
html.ouverture main.page>.col>:nth-child(2){animation-delay:1.79s}html.ouverture main.page>.col>:nth-child(3){animation-delay:1.845s}
html.ouverture main.page>.col>:nth-child(n+4){animation-delay:1.9s}
html.ouverture main.page>.col-b>:nth-child(n){animation-delay:1.955s}
html.ouverture main.page>.col{animation:none}
@media (min-width:1024px){
  :root{--cote-l:224px;--marge:var(--e7);--cadre:1240px;--lecture:760px}
  /* La barre du haut cède sa place à la colonne de gauche, qui reprend la limite et ce qui attend. */
  .barre{display:none}
  body{padding-top:0}
  body.avec-cote{padding-left:var(--cote-l)}
  html{scroll-padding-top:var(--tete,0px)}
  .tete{top:0}
  body.avec-cote .tete{left:var(--cote-l)}
  .page.parle{min-height:100vh;min-height:100dvh}
  html.ouverture .cote{animation:ouv-la .35s ease-out 1.7s both}
  html.ouverture .cote-nom-mot{animation:ouv-la .08s linear calc(1.48s + var(--vol,.62s)) both}
  /* La recherche de la colonne remplace, sur l'accueil, celle de la liste : une seule recherche à l'écran. */
  body.avec-cote #projets>.cherche{display:none}

  .cote{position:fixed;z-index:11;top:0;bottom:0;left:0;width:var(--cote-l);display:flex;flex-direction:column;
    padding:var(--e3) var(--e3) 0;background:var(--cote-fond);border-right:1px solid var(--trait)}
  .cote-nom{display:flex;align-items:center;gap:10px;min-height:44px;margin-bottom:var(--e4);padding:0 var(--e2);
    font-size:17px;line-height:24px;font-weight:600;letter-spacing:-.1px;border-radius:10px}
  .cote-logo{flex:none;width:28px;height:28px;border-radius:7px;background:center/cover no-repeat}
  .cote-nom:has(+.cote-cherche){margin-bottom:var(--e3)}
  .cote-cherche{margin-bottom:var(--e3)}
  .cote-cherche-champ{display:flex;align-items:center;gap:var(--e2);height:36px;padding:0 var(--e2) 0 10px;border-radius:10px;
    background:var(--cote-ici);border:1px solid var(--bord);color:var(--texte-3);cursor:text;
    transition:border-color .15s ease-out,background-color .15s ease-out}
  .cote-cherche-champ .ic{width:16px;height:16px;flex:none}
  .cote-cherche-champ:focus-within{border-color:transparent;outline:2px solid var(--bleu);outline-offset:0}
  .cote-cherche-champ input{flex:1;min-width:0;height:100%;padding:0;border:0;border-radius:0;background:none;color:var(--texte);
    font-size:15px;line-height:20px;outline:none;-webkit-appearance:none;appearance:none}
  .cote-cherche-champ input::placeholder{color:var(--texte-3)}
  .cote-cherche-champ input::-webkit-search-cancel-button{display:none}
  .cote-touche{flex:none;min-width:20px;height:20px;padding:0 5px;border:1px solid var(--filet);border-radius:5px;font:500 12px/18px var(--police);
    color:var(--texte-3);text-align:center;transition:opacity .15s ease-out}
  .cote-cherche-champ:focus-within .cote-touche,.cote-cherche-champ.rempli .cote-touche{opacity:0}
  .cote-vide{padding:var(--e2);font-size:14px;line-height:20px;color:var(--texte-3)}
  .cote-defile{flex:1;min-height:0;margin:0 calc(var(--e3)*-1);padding:0 var(--e3) var(--e4);overflow-y:auto;
    overscroll-behavior:contain;scrollbar-width:thin;scrollbar-color:var(--filet) transparent}
  .cote-liste{display:grid;gap:2px;list-style:none}
  .cote-titre{margin:var(--e6) var(--e2) var(--e2);font-size:13px;line-height:18px;font-weight:600;color:var(--texte-3)}
  .cote-lien{display:grid;grid-template-columns:20px minmax(0,1fr) auto;align-items:center;column-gap:var(--e3);min-height:36px;
    padding:var(--e2);border-radius:10px;font-size:15px;line-height:20px;color:var(--texte-2);
    transition:background-color .15s ease-out,color .15s ease-out}
  .cote-mot{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .cote-lien[aria-current]{background:var(--cote-ici);color:var(--texte);font-weight:600;box-shadow:var(--ombre)}
  .cote-nombre{min-width:20px;height:20px;padding:0 6px;border-radius:10px;background:var(--ambre-fond);color:var(--ambre);
    font-size:12px;line-height:20px;font-weight:600;text-align:center;font-variant-numeric:tabular-nums}
  .cote-pied{margin:0 calc(var(--e3)*-1);padding:var(--e2) var(--e3) var(--e3);border-top:1px solid var(--trait)}
  .cote .barre-limite{max-width:none;min-height:52px;margin:0;padding:var(--e2);border-radius:10px;transition:background-color .15s ease-out}
  .cote .barre-limite.seul{justify-content:flex-start}
  .cote .barre-limite.seul .barre-qui{text-align:left;white-space:normal}
  @media (hover:hover){
    .cote-lien:hover,.cote-nom:hover,.cote .barre-limite:hover{background:var(--survol)}
    .cote-cherche-champ:hover:not(:focus-within){border-color:var(--filet)}
    .cote-lien[aria-current]:hover{background:var(--cote-ici)}
  }
  .cote-lien:active,.cote-nom:active,.cote .barre-limite:active{background:var(--survol-appui)}
  .cote :focus-visible{outline-offset:-2px}

  /* Le cadre : le haut de page et le contenu partagent le même bord gauche, d'un onglet à l'autre. */
  .page{max-width:var(--cadre);padding:var(--e2) var(--marge) 64px}
  .page:not(.stats):not(.large)>:not(.tete):not(.tete-cale){max-width:var(--lecture)}
  .tete-dedans{max-width:var(--cadre);padding:var(--e5) var(--marge) var(--e3)}
  .tete-cale{padding:var(--e5) 0 var(--e3)}
  .entete{grid-template-columns:44px minmax(0,1fr) auto;column-gap:var(--e4);margin:0}
  .entete h1{text-align:left;font-size:22px;line-height:28px;letter-spacing:-.2px}
  .onglets{margin:var(--e4) 0 0}
  body.tout.projet .sq-tete{grid-template-columns:44px minmax(0,1fr) 44px;margin:0}
  .sq-tete .sq-titre{justify-self:start;width:24%}
  body.tout.projet .sq-onglets{margin:var(--e4) 0 var(--e5)}
  .reponse{margin-left:0;margin-right:0;padding-left:0;padding-right:0}
  .periode{margin-left:0}

  .page.stats>.periode{justify-self:start}
  .page.stats .verdict .lignes{grid-template-columns:repeat(auto-fill,minmax(300px,1fr))}
  .page.stats .tuiles{grid-template-columns:repeat(3,minmax(0,1fr))}
  .stat-projets{grid-template-columns:repeat(auto-fill,minmax(300px,1fr))}
}
/* 1280 px et plus : la place des colonnes. En dessous, la colonne principale serait trop étroite : une seule colonne. */
@media (min-width:1280px){
  :root{--cote-l:248px;--marge:var(--e8)}
  /* Deux colonnes : l'accueil (ce qui attend et les projets | les comptes) et un projet (coordinateur et enfants | réglages). */
  .page.accueil,.page.projet{display:grid;grid-template-columns:minmax(0,1fr) minmax(320px,380px);column-gap:var(--e8);align-items:start}
  .page.accueil>*,.page.projet>*{grid-column:1/-1}
  .page.accueil>.col,.page.projet>.col{display:block;grid-column:auto;min-width:0;max-width:none}
  .page.accueil>.col>:first-child{margin-top:var(--e7)}
  .page.projet>.col>:first-child{margin-top:var(--e5)}
  .page.projet>.col-b>.bloc:first-child .bloc-tete,.page.projet>.col-b>.bloc:first-child>.bloc-titre{min-height:44px}
  /* Statistiques : un tableau de bord. Verdict et tuiles sur toute la largeur, puis les graphes et les groupes deux à deux. */
  .page.stats{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));column-gap:var(--e8);align-items:start}
  .page.stats>*{grid-column:1/-1;min-width:0}
  .page.stats>.graph,.page.stats>.groupe{grid-column:auto}
  .page.stats>#code,.page.stats>.groupe:has(.stat-projets){grid-column:1/-1}
}
@media (min-width:1440px){.page.stats .tuiles{grid-template-columns:repeat(6,minmax(0,1fr))}}
"""

SCRIPT = """
// Les textes que le script montre s'écrivent en anglais dans tx(…), entre apostrophes : la page apporte leur traduction (HELIE_T, posé par
// page() dans la langue d'Helie). Un texte sans traduction reste en anglais. Pas d'échappement dans ces textes.
function tx(s){var T=window.HELIE_T;return (T&&T[s])||s}
(function(){
  // iOS 26, surtout dans l'app installée : après la fermeture du clavier (même ouvert sur une autre page de l'app), la
  // zone visible reste parfois décalée ou rétrécie. Ce qui est collé en bas de l'écran (le champ de saisie) flotte
  // alors à mi-hauteur et le fil passe dessous. Quand aucun champ n'a le focus, il n'y a pas de clavier : la zone
  // visible doit couvrir toute la fenêtre. Sinon on force le navigateur à la recalculer (un pixel de défilement, puis
  // au besoin un nouveau rendu), et le front note les mesures, pour savoir ce qu'iOS a fait (fichier viewport.log).
  (function(){
    var vv=window.visualViewport, m=window.matchMedia;
    if(!vv||!m||!m('(hover:none) and (pointer:coarse)').matches)return;
    var solo=navigator.standalone===true||m('(display-mode: standalone)').matches, last=0, tries=0, told=0, soon=0;
    function typing(){
      var a=document.activeElement; if(!a)return false;
      return a.tagName==='TEXTAREA'||a.isContentEditable||(a.tagName==='INPUT'&&!/^(button|submit|checkbox|radio|file|hidden|range|color|reset|image)$/.test(a.type));
    }
    function tall(){var w=screen.width,h=screen.height; return window.innerWidth>window.innerHeight?Math.min(w,h):Math.max(w,h)}
    function off(){
      if(document.hidden||typing()||vv.scale>1.05)return '';
      if(vv.offsetTop>2)return 'decale';
      if(window.innerHeight-vv.height>80)return 'clavier-fantome';
      if(solo&&tall()-window.innerHeight>120)return 'retreci';
      return '';
    }
    function sizes(){
      return {ih:window.innerHeight,iw:window.innerWidth,vh:Math.round(vv.height),vw:Math.round(vv.width),vt:Math.round(vv.offsetTop),
              sc:Math.round(vv.scale*100)/100,sh:screen.height,sw:screen.width,sy:Math.round(window.scrollY),
              dh:document.documentElement.scrollHeight,solo:solo};
    }
    function report(why,before,after){
      var t=document.querySelector('input[name=token]'); if(!t||!window.fetch)return;
      var d=sizes(); d.why=why; d.after=after||'ok'; d.before=before;
      fetch('/diag',{method:'POST',keepalive:true,headers:{'Content-Type':'application/x-www-form-urlencoded'},
        body:'token='+encodeURIComponent(t.value)+'&d='+encodeURIComponent(JSON.stringify(d))}).catch(function(){});
    }
    function fix(){
      var why=off(); if(!why){tries=0;return}
      if(Date.now()-last<1500||tries>=3)return;
      last=Date.now(); tries++;
      var before=sizes(), y=window.scrollY, root=document.documentElement, low=window.innerHeight+y>=root.scrollHeight-120;
      window.scrollTo(window.scrollX,y+1); window.scrollTo(window.scrollX,y);
      if(tries>1){
        var b=document.body; b.style.display='none'; void b.offsetHeight; b.style.display='';
        window.scrollTo(window.scrollX,low?root.scrollHeight:y);
      }
      setTimeout(function(){var after=off(); if(Date.now()-told>60000){told=Date.now(); report(why,before,after)}},400);
    }
    function later(ms){clearTimeout(soon); soon=setTimeout(fix,ms)}
    vv.addEventListener('resize',function(){later(350)});
    vv.addEventListener('scroll',function(){later(350)});
    window.addEventListener('focusout',function(){later(600)});
    window.addEventListener('focusin',function(){tries=0});
    window.addEventListener('pageshow',function(){later(300)});
    window.addEventListener('orientationchange',function(){tries=0; later(700)});
    document.addEventListener('visibilitychange',function(){if(!document.hidden){tries=0; later(300)}});
    setInterval(function(){if(!document.hidden)fix()},2000);
    later(500);
  })();
  // Ouverture de l'app : on dit au nom où se poser (sur celui de la barre, ou de la colonne de gauche), et on range
  // l'écran quand tout est fini.
  (function(){
    var h=document.documentElement, o=document.querySelector('.ouverture-ecran');
    if(!o||!h.classList.contains('ouverture'))return;
    var a=o.querySelector('.o-cale'), t=[].filter.call(document.querySelectorAll('.cote-nom-mot,.barre-nom'),function(x){return x.offsetWidth})[0];
    var b=t&&t.getBoundingClientRect(); a=a&&a.getBoundingClientRect();
    if(a&&b&&a.width&&b.width){
      o.style.setProperty('--dx',(b.left+b.width/2-a.left-a.width/2)+'px');
      o.style.setProperty('--dy',(b.top+b.height/2-a.top-a.height/2)+'px');
      o.style.setProperty('--s',String(b.width/a.width)); o.style.setProperty('--o','1');
      // Sur un ordinateur, le nom va jusqu'à la colonne de gauche, presque deux fois plus loin que sur un téléphone :
      // à durée égale, il sautait plus qu'il ne volait. Son vol dure selon la distance, sur une courbe plus douce, et
      // le nom de la colonne n'apparaît qu'à son arrivée (--vol, lu aussi par .cote-nom-mot).
      if(t.classList.contains('cote-nom-mot')){
        var far=Math.sqrt(Math.pow(b.left-a.left,2)+Math.pow(b.top-a.top,2));
        h.style.setProperty('--vol',Math.min(1.05,Math.max(.62,far/900)).toFixed(2)+'s');
        h.style.setProperty('--vol-courbe','cubic-bezier(.45,0,.2,1)');
      }
    }
    // La barre d'état reprend sa couleur quand le trou s'est ouvert sur la page, avant le fondu de l'écran.
    var teinte=function(){if(window.helieTeinte)window.helieTeinte()};
    o.addEventListener('animationend',function(ev){
      if(ev.animationName==='ouv-trou')teinte();
      if(ev.target===o){h.classList.remove('ouverture'); teinte()}
    });
  })();
  // Seuil des lancements : toucher le champ « Fixe » coche « Fixe » ; ses bornes ne comptent que si « Fixe » est coché.
  (function(){
    var f=document.querySelector('.marge-form'); if(!f)return;
    var n=f.querySelector('.marge-nombre'), r=f.querySelector('input[value=fixe]'); if(!n||!r)return;
    function sync(){
      if(r.checked){n.min='50'; n.max='100'; n.required=true}
      else{n.removeAttribute('min'); n.removeAttribute('max'); n.required=false}
    }
    ['click','input'].forEach(function(t){n.addEventListener(t,function(){r.checked=true; sync()})});
    f.addEventListener('change',sync); sync();
  })();
  // Groupes repliés : on retient ton choix d'une visite à l'autre.
  document.querySelectorAll('details[data-k]').forEach(function(d){
    var k='groupe:'+d.dataset.k, v=null;
    try{v=localStorage.getItem(k)}catch(e){}
    if(v==='0')d.open=false; if(v==='1')d.open=true;
    d.addEventListener('toggle',function(){try{localStorage.setItem(k,d.open?'1':'0')}catch(e){}});
  });
  // Vue des enfants : changer une liste applique le choix tout de suite.
  document.querySelectorAll('form.vue-enfants select').forEach(function(sel){
    sel.addEventListener('change',function(){gone=Date.now()+150000; sel.form.submit()});
  });
  // L'onglet courant est amené au milieu de la rangée d'onglets, sans faire défiler la page.
  var tab=document.querySelector('.onglets a[aria-current]');
  if(tab)tab.parentNode.scrollLeft=tab.offsetLeft-tab.parentNode.offsetLeft-(tab.parentNode.clientWidth-tab.clientWidth)/2;
  // Tâche planifiée : seuls les champs de la fréquence choisie restent à l'écran.
  var freq=document.getElementById('p-freq');
  if(freq){var showFreq=function(){freq.form.setAttribute('data-freq',freq.value)}; freq.addEventListener('change',showFreq); showFreq()}
  // Consigne de workflows : remettre le texte proposé par défaut.
  document.querySelectorAll('[data-defaut-pour]').forEach(function(b){
    b.addEventListener('click',function(){var t=document.getElementById(b.dataset.defautPour); if(t){t.value=b.dataset.defaut; t.focus()}});
  });
  // Le haut de page (bandeau, titre, onglets) reste à l'écran : sa hauteur réelle sert à le caler, et à ne pas
  // cacher dessous ce vers quoi on fait défiler.
  var bar=document.querySelector('.barre'), head=document.querySelector('.tete'), frame=document.querySelector('iframe.vue');
  function place(){
    var st=document.documentElement.style;
    if(bar)st.setProperty('--barre',bar.offsetHeight+'px');
    st.setProperty('--tete',(head?head.offsetHeight:0)+'px');
    // Vue personnalisée : le cadre occupe exactement ce qui reste de l'écran sous le haut de page.
    if(frame)frame.style.height=Math.max(420,window.innerHeight-(frame.getBoundingClientRect().top+window.scrollY)-12)+'px';
  }
  place(); window.addEventListener('resize',place);
  // Attente d'une page. Le réseau peut faire attendre : dès le clic, l'onglet visé s'allume et des lignes grises
  // tiennent la place du contenu, pour qu'on sache que le clic est parti.
  var main=document.querySelector('main.page'), nav=document.querySelector('.onglets'), wait=null;
  if(main){
    var sq=document.createElement('div'), rows='';
    for(var n=0;n<5;n++)rows+='<div class="sq-ligne"><i class="sq-signe"></i><i class="sq-a"></i><i class="sq-b"></i></div>';
    sq.className='squelette'; sq.setAttribute('aria-hidden','true');
    sq.innerHTML='<div class="sq-tete"><i class="sq-rond"></i><i class="sq-titre"></i><i class="sq-rond"></i></div><div class="sq-onglets"></div>'+rows;
    if(nav&&nav.parentNode===main)main.insertBefore(sq,nav.nextSibling); else main.appendChild(sq);
  }
  var cote=document.querySelector('.cote');
  function ici(){
    if(!cote)return;
    var here=location.pathname, best=null, size=-1;
    cote.querySelectorAll('.cote-lien[data-ici]').forEach(function(x){
      var p=x.getAttribute('data-ici'); x.removeAttribute('aria-current');
      if((p==='/'?here==='/':here.indexOf(p)===0)&&p.length>size){best=x; size=p.length}
    });
    if(best)best.setAttribute('aria-current','page');
  }
  ici();
  // Sur un ordinateur, la touche « / » mène à la recherche de projets (celle de la colonne de gauche, sinon celle de
  // l'accueil), comme sur la plupart des sites.
  document.addEventListener('keydown',function(ev){
    var q=[document.getElementById('cote-q'),document.getElementById('q')].filter(function(x){return x&&x.offsetParent})[0], t=ev.target;
    if(ev.key!=='/'||!q||ev.metaKey||ev.ctrlKey||ev.altKey||(t&&(/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName)||t.isContentEditable)))return;
    ev.preventDefault(); q.focus(); q.select();
  });
  function settle(){
    clearTimeout(wait); document.body.classList.remove('charge','tout','projet'); ici();  // i18n-ok : classe CSS
    if(main)main.removeAttribute('aria-busy');
    if(nav){nav.querySelectorAll('a').forEach(function(x){x.removeAttribute('aria-current')}); if(tab)tab.setAttribute('aria-current','page')}
    document.querySelectorAll('button.occupe').forEach(function(b){b.classList.remove('occupe'); b.disabled=false});
  }
  document.addEventListener('click',function(ev){
    if(ev.defaultPrevented||ev.button||ev.metaKey||ev.ctrlKey||ev.shiftKey||ev.altKey||!main)return;
    var a=ev.target.closest?ev.target.closest('a[href]'):null;
    if(!a||a.target||a.hasAttribute('download')||a.origin!==location.origin)return;
    if(a.pathname===location.pathname&&a.search===location.search&&a.hash)return;
    if(nav&&nav.contains(a)){
      nav.querySelectorAll('a').forEach(function(x){x.removeAttribute('aria-current')}); a.setAttribute('aria-current','page');
      nav.scrollLeft=a.offsetLeft-nav.offsetLeft-(nav.clientWidth-a.clientWidth)/2;
    }
    else{
      document.body.classList.add('tout'); if(a.pathname.indexOf('/p/')===0)document.body.classList.add('projet');  // i18n-ok : classe CSS
      if(cote&&cote.contains(a)&&a.classList.contains('cote-lien')){
        cote.querySelectorAll('[aria-current]').forEach(function(x){x.removeAttribute('aria-current')}); a.setAttribute('aria-current','page');
      }
    }
    document.body.classList.add('charge'); main.setAttribute('aria-busy','true');
    clearTimeout(wait); wait=setTimeout(settle,20000);  // la page n'est jamais arrivée : on rend la main
  });
  document.addEventListener('submit',function(ev){
    if(ev.defaultPrevented)return;
    var b=ev.submitter||ev.target.querySelector('button[type=submit],button:not([type])');
    if(b&&b.tagName==='BUTTON'){b.classList.add('occupe'); setTimeout(function(){b.disabled=true},0)}
    // Sa réponse peut prendre trois minutes : la page ne se recharge pas à sa place. Si elle n'est jamais venue (envoi
    // arrêté), la page reprend son cours, et ce qui était écrit dans ce formulaire est parti avec lui.
    ev.target.parti=true; gone=Date.now()+150000; setTimeout(settle,180000);
  });
  // Tu y écris de nouveau (envoi arrêté) : ce texte-là n'est pas parti, la page ne doit pas l'emporter.
  document.addEventListener('input',function(ev){var f=ev.target&&ev.target.form; if(f&&f.parti)f.parti=false});
  // Retour arrière : le navigateur peut rendre la page telle qu'on l'a quittée, attente comprise.
  window.addEventListener('pageshow',function(ev){if(ev.persisted){gone=0; settle()}});
  // Une notification touchée pendant que l'app est ouverte : son programme nous dit quelle page afficher.
  if('serviceWorker' in navigator)navigator.serviceWorker.addEventListener('message',function(ev){
    if(!ev.data||typeof ev.data.go!=='string'||ev.data.go.charAt(0)!=='/')return;
    var a=document.createElement('a'); a.href=ev.data.go;
    // Déjà sur cette page : on va à l'endroit visé sans la recharger (elle peut venir d'un envoi de formulaire).
    if(a.pathname===location.pathname&&a.search===location.search){
      if(a.hash){location.hash=''; location.hash=a.hash}
    }else location.href=ev.data.go;
  });
  // Notifications du site : cet appareil s'abonne auprès du service de son navigateur, et le front garde l'abonnement.
  var pz=document.getElementById('push');
  if(pz){
    var pEtat=document.getElementById('push-etat'), pOn=document.getElementById('push-on'), pOff=document.getElementById('push-off'),
        pAide=document.getElementById('push-aide');
    var pSay=function(t){pEtat.textContent=t};
    // Après chaque changement, le front renvoie la suite de la page (appareils abonnés, essai) : elle est remplacée sur place.
    var pSuite=function(d){var z=document.getElementById('push-suite'); if(z&&d&&typeof d.html==='string'&&z.innerHTML!==d.html)z.innerHTML=d.html; return d};
    var pPost=function(action,sub){
      return fetch('/notifications/abonnement',{method:'POST',headers:{'Accept':'application/json'},
        body:new URLSearchParams({token:pz.dataset.token,action:action,abonnement:JSON.stringify(sub)})}).then(function(r){return r.json()});
    };
    var pKey=function(){
      var s=pz.dataset.key.replace(/-/g,'+').replace(/_/g,'/'), raw=atob(s+'==='.slice((s.length+3)%4)), a=new Uint8Array(raw.length);
      for(var i=0;i<raw.length;i++)a[i]=raw.charCodeAt(i);
      return a;
    };
    if(!('serviceWorker' in navigator)||!('PushManager' in window)||!('Notification' in window)){
      pAide.hidden=false;
      pSay(tx('This browser doesn’t offer site notifications here. On an iPhone, the site must first be on the Home Screen:'));
    }else{
      navigator.serviceWorker.register('/sw.js').then(function(reg){return reg.pushManager.getSubscription()}).then(function(sub){
        // L'appareil se dit abonné : le front le connaît-il encore ? S'il l'a oublié (« Oublier tous les appareils »,
        // liste perdue), l'appareil se désabonne lui aussi. Il ne se réinscrit jamais tout seul.
        if(sub){
          return pPost('verifier',sub).then(function(d){
            pSuite(d);
            if(d.known!==false){pSay(tx('Enabled on this device.')); pOff.hidden=false; return}
            return sub.unsubscribe().then(function(){pSay(tx('Not enabled on this device yet.')); pOn.hidden=false});
          },function(){pSay(tx('Enabled on this device.')); pOff.hidden=false});
        }
        else{
          pSay(Notification.permission==='denied'?tx('This site’s notifications are blocked in this device’s settings: that’s where they are restored.'):tx('Not enabled on this device yet.'));
          pOn.hidden=Notification.permission==='denied';
        }
      }).catch(function(){pSay(tx('The notification service couldn’t start on this device.'))});
      pOn.addEventListener('click',function(){
        pOn.classList.add('occupe');
        Notification.requestPermission().then(function(p){
          if(p!=='granted')throw new Error('refus');
          return navigator.serviceWorker.ready;
        }).then(function(reg){return reg.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:pKey()})})
        .then(function(sub){return pPost('ajouter',sub)}).then(function(d){
          pOn.classList.remove('occupe'); pSuite(d);
          if(d.ok){pOn.hidden=true; pOff.hidden=false; pSay(tx('Enabled on this device. Send a test to check.'))}
          else pSay(d.message||tx('The subscription wasn’t saved.'));
        }).catch(function(err){
          pOn.classList.remove('occupe');
          pSay(err&&err.message==='refus'?tx('You declined notifications: they can be restored in the device settings.'):tx('Activation didn’t succeed on this device.'));
        });
      });
      pOff.addEventListener('click',function(){
        navigator.serviceWorker.ready.then(function(reg){return reg.pushManager.getSubscription()}).then(function(sub){
          if(!sub)return;
          return pPost('retirer',sub).then(function(d){pSuite(d); return sub.unsubscribe()});
        }).then(function(){pOff.hidden=true; pOn.hidden=false; pSay(tx('Disabled on this device.'))})
        .catch(function(){pSay(tx('Deactivation didn’t succeed: reload the page and try again.'))});
      });
    }
  }
  // Recherche de projets sur l'accueil : la liste se filtre à la frappe, sans majuscules ni accents. L'adresse garde
  // la recherche, pour qu'un rechargement de la page la conserve.
  var q=document.getElementById('q');
  if(q){
    var qPlain=function(t){return t.toLowerCase().normalize('NFD').replace(/[\\u0300-\\u036f]/g,'')};
    var qRows=document.querySelectorAll('#projets [data-nom]'), qNone=document.getElementById('q-vide');
    var qFilter=function(){
      var words=qPlain(q.value).split(/\\s+/).filter(Boolean), shown=0;
      qRows.forEach(function(r){var ok=words.every(function(w){return r.getAttribute('data-nom').indexOf(w)>=0}); r.hidden=!ok; if(ok)shown++});
      if(qNone)qNone.hidden=shown>0;
      try{history.replaceState(null,'',q.value?'/?q='+encodeURIComponent(q.value):'/')}catch(e){}
    };
    q.addEventListener('input',qFilter);
    q.form.addEventListener('submit',function(ev){ev.preventDefault(); q.blur()});
  }
  // Recherche de la colonne de gauche (ordinateur) : elle filtre la liste des projets de la colonne, et sur l'accueil
  // celle de la page, dont le champ est alors caché. Entrée ouvre le premier projet trouvé ; la flèche du bas passe aux
  // résultats, et les flèches s'y promènent (celle du haut revient au champ) ; Échap efface, puis quitte le champ.
  var cq=document.getElementById('cote-q');
  if(cq){
    var cPlain=function(t){return t.toLowerCase().normalize('NFD').replace(/[\\u0300-\\u036f]/g,'')};
    var cRows=[].slice.call(document.querySelectorAll('.cote [data-nom]')), cNone=document.getElementById('cote-vide');
    var cShown=function(){return cRows.filter(function(r){return !r.hidden}).map(function(r){return r.querySelector('a')})};
    var cFilter=function(){
      var words=cPlain(cq.value).split(/\\s+/).filter(Boolean), shown=0;
      cRows.forEach(function(r){var ok=words.every(function(w){return r.getAttribute('data-nom').indexOf(w)>=0}); r.hidden=!ok; if(ok)shown++});
      if(cNone)cNone.hidden=shown>0;
      cq.parentNode.classList.toggle('rempli',!!cq.value);
      if(q&&!q.offsetParent&&q.value!==cq.value){q.value=cq.value; qFilter()}
    };
    if(q&&q.value&&!q.offsetParent){cq.value=q.value; cFilter()}  // l'accueil ouvert sur /?q=… : la recherche est reprise
    try{  // la page s'est rechargée d'elle-même pendant une recherche (fresh)
      var kept=sessionStorage.getItem('cote-q'); sessionStorage.removeItem('cote-q');  // i18n-ok : clé
      if(kept&&!cq.value){cq.value=kept; cFilter()}
    }catch(e){}
    cq.addEventListener('input',cFilter);
    cq.form.addEventListener('submit',function(ev){
      ev.preventDefault(); var go=cShown()[0];
      if(go&&cq.value.trim())go.click(); else cq.blur();
    });
    cq.addEventListener('keydown',function(ev){
      if(ev.key==='Escape'){ev.preventDefault(); if(cq.value){cq.value=''; cFilter()}else cq.blur()}
      else if(ev.key==='ArrowDown'){var go=cShown()[0]; if(go){ev.preventDefault(); go.focus()}}
    });
    var cList=document.getElementById('cote-liste-projets');
    if(cList)cList.addEventListener('keydown',function(ev){
      if(ev.key!=='ArrowDown'&&ev.key!=='ArrowUp'&&ev.key!=='Escape')return;
      var all=cShown(), i=all.indexOf(document.activeElement); if(i<0)return;
      ev.preventDefault();
      if(ev.key==='Escape'){cq.focus(); return}
      var next=all[i+(ev.key==='ArrowDown'?1:-1)];
      if(next)next.focus(); else if(ev.key==='ArrowUp')cq.focus();
    });
  }
  // Les pages qui se tiennent à jour se rechargent d'elles-mêmes, mais pas pendant qu'on écrit, ni pendant un
  // chargement, ni en arrière-plan : au retour sur l'app, elles se rechargent aussitôt si elles ont vieilli.
  // gone : quand la page est partie se recharger, ou un formulaire partir. Une page lente n'est pas redemandée avant
  // trente secondes : chaque demande annulerait la précédente, et aucune n'arriverait.
  var every=parseInt(document.body.getAttribute('data-recharge')||'0',10), loaded=Date.now(), gone=0;
  // Ce que tu viens de déplier (un compte, les chiffres d'un graphique) ne se replie pas sous tes doigts : la page
  // attend deux minutes. Les groupes à data-k se souviennent d'eux-mêmes.
  var deplie=0;
  document.addEventListener('toggle',function(ev){
    var x=ev.target;
    if(x.open&&x.matches&&x.matches('details:not([data-k])')&&Date.now()-loaded>400){x.parToi=true; deplie=Date.now()}
  },true);
  function occupied(){
    var a=document.activeElement;
    if(a&&/^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName))return true;
    if(Date.now()-deplie<120000&&[].some.call(document.querySelectorAll('details[open]'),function(x){return x.parToi}))return true;
    return [].some.call(document.querySelectorAll('input,textarea'),function(x){  // les recherches, elles, sont reprises
      return x!==q&&x!==cq&&!(x.form&&x.form.parti)&&!/^(hidden|checkbox|radio|file|submit|button|range)$/.test(x.type)&&x.value!==x.defaultValue;
    });
  }
  function free(){return !(document.hidden||document.body.classList.contains('charge')||Date.now()-gone<30000||occupied())}
  // On ne part que si le front répond à cet instant : arrêté, ou en plein redémarrage après une mise à jour, il
  // laisserait la place à la page d'erreur du navigateur, dont rien ne ramène.
  function fresh(){
    if(!free())return;
    var me=gone=Date.now();
    fetch('/healthz',{cache:'no-store'}).then(function(r){  // i18n-ok : adresse
      if(!r.ok)throw 0;
      if(gone!==me)return;  // un formulaire est parti entre-temps
      gone=0; if(!free())return;
      gone=me; try{if(cq&&!q&&cq.value)sessionStorage.setItem('cote-q',cq.value)}catch(e){}  // i18n-ok : clé
      location.reload();
    }).catch(function(){if(gone===me)gone=0});
  }
  if(every>0){
    setInterval(fresh,every*1000);
    document.addEventListener('visibilitychange',function(){if(!document.hidden&&!remark&&Date.now()-loaded>every*1000)fresh()});
  }
  // Ce qui t'attend (la barre du haut, la colonne de gauche) se relit tant que la page est à l'écran, toutes les cinq
  // secondes et dès qu'on y revient : ce à quoi tu viens de répondre n'attend pas que tu changes de page pour partir.
  // Une page qui se tient à jour se recharge dès que ce qui attend chez elle a changé, ou qu'elle a vieilli. L'accueil
  // remplace sur place son titre, sa liste et l'état des projets (swap) : ils disent toujours la même chose.
  var marks=[].slice.call(document.querySelectorAll('.cote-lien[data-etat]')), marking=false, remark=null;
  if(marks.length&&window.fetch){
    var home=marks.filter(function(a){return a.getAttribute('data-ici')==='/'})[0];
    var mine=location.pathname==='/'?home:null, swapping=false;
    marks.forEach(function(a){if(a!==home&&location.pathname.indexOf(a.getAttribute('data-ici'))===0)mine=a});
    var drawn=mine&&mine.getAttribute('data-etat');
    var swap=function(){
      if(swapping)return;
      swapping=true;
      fetch(location.pathname+location.search,{cache:'no-store'}).then(function(r){if(!r.ok)throw 0; return r.text()}).then(function(t){
        var d=new DOMParser().parseFromString(t,'text/html'), side=d.querySelector('.cote-lien[data-ici="/"]');
        var h=document.querySelector('.accueil-tete h1'), h2=d.querySelector('.accueil-tete h1'), col=document.querySelector('.col-a');  // i18n-ok : sélecteurs
        if(!side||!h||!h2||!col)return;
        var u=col.querySelector('.urgent'), v=d.querySelector('.col-a .urgent'), at=document.activeElement, to=at&&at.getAttribute('href');
        var put=function(x,y){  // le lien qui avait le focus le garde
          var had=x.contains(at); x.innerHTML=y.innerHTML;
          if(had)[].some.call(x.querySelectorAll('a'),function(l){if(l.getAttribute('href')===to){l.focus(); return true}});
        };
        put(h,h2);
        if(u&&v)put(u,v); else if(u)u.parentNode.removeChild(u); else if(v)col.insertBefore(document.importNode(v,true),col.firstChild);
        var now={}; d.querySelectorAll('#projets [data-nom]').forEach(function(x){now[x.getAttribute('data-nom')]=x});
        document.querySelectorAll('#projets [data-nom]').forEach(function(x){var y=now[x.getAttribute('data-nom')]; if(y&&y.innerHTML!==x.innerHTML)put(x,y)});
        drawn=side.getAttribute('data-etat');
      }).catch(function(){}).then(function(){swapping=false});
    };
    remark=function(){
      if(marking||document.hidden||document.body.classList.contains('charge'))return;
      marking=true;
      var ctl=window.AbortController?new AbortController():null, guard=setTimeout(function(){if(ctl)ctl.abort()},25000);
      var ask=fetch('/attente',{cache:'no-store',signal:ctl?ctl.signal:undefined});  // i18n-ok : adresse
      ask.then(function(r){return r.ok?r.json():null}).then(function(d){
        if(!d||!d.liens)return;
        marks.forEach(function(a){
          var x=d.liens[a.getAttribute('data-ici')], n=a.querySelector('.cote-nombre'), i=a.querySelector('.ic');
          if(!x||x.etat===a.getAttribute('data-etat'))return;
          a.setAttribute('data-etat',x.etat);
          if(n)n.parentNode.removeChild(n);
          if(i)i.outerHTML=x.signe;
          a.insertAdjacentHTML('beforeend',x.nombre);
        });
        var top=document.querySelector('.barre-dedans'), was=top&&top.querySelector('.barre-attente');
        if(top&&(was?was.outerHTML:'')!==d.barre){if(was)was.parentNode.removeChild(was); top.insertAdjacentHTML('beforeend',d.barre)}
        if(every>0&&mine&&mine.getAttribute('data-etat')!==drawn){if(mine===home)swap(); else fresh()}
        else if(every>0&&Date.now()-loaded>Math.max(every,30)*1000)fresh();
      }).catch(function(){}).then(function(){clearTimeout(guard); marking=false});
    };
    setInterval(remark,5000);
    document.addEventListener('visibilitychange',function(){if(!document.hidden)remark()});
    window.addEventListener('pageshow',function(ev){if(ev.persisted)remark()});
  }
  var box=document.getElementById('thread');
  if(!box)return;
  var rev=box.dataset.rev, src=box.dataset.src, state=document.getElementById('state'), sent=document.getElementById('sent');
  var asks=document.getElementById('asks'), controls=document.getElementById('controls'), plan=document.getElementById('plan');
  var work=document.getElementById('travail'), crew=document.getElementById('agents');
  var planNow=plan?plan.innerHTML:'', workNow=work?work.innerHTML:'', crewNow=crew?crew.innerHTML:'';
  // Le plan et les agents restent ouverts ou fermés comme tu les as laissés, d'une lecture et d'une page à l'autre.
  function keepOpen(zone,key){
    var d=zone&&zone.querySelector('details'), v=null; if(!d)return;
    try{v=localStorage.getItem('groupe:'+key)}catch(e){}
    d.open=v==='1';
    d.addEventListener('toggle',function(){try{localStorage.setItem('groupe:'+key,d.open?'1':'0')}catch(e){}});
  }
  function planKeep(){keepOpen(plan,'plan')}
  function crewKeep(){keepOpen(crew,'agents')}
  // Le compteur « depuis » de l'indicateur et des agents qui tournent avance chaque seconde, sans relire le front.
  function lasted(sec){
    sec=Math.max(0,Math.floor(sec)); var p=function(n){return (n<10?'0':'')+n};
    if(sec<60)return sec+String.fromCharCode(160)+'s';
    if(sec<3600)return Math.floor(sec/60)+String.fromCharCode(160)+'min'+String.fromCharCode(160)+p(sec%60)+String.fromCharCode(160)+'s';
    return Math.floor(sec/3600)+String.fromCharCode(160)+'h'+String.fromCharCode(160)+p(Math.floor(sec/60)%60)+String.fromCharCode(160)+'min';
  }
  function clocks(){
    var now=Date.now()/1000;
    document.querySelectorAll('[data-depuis]').forEach(function(x){var t=lasted(now-Number(x.getAttribute('data-depuis'))); if(x.textContent!==t)x.textContent=t});
  }
  clocks(); setInterval(function(){if(!document.hidden)clocks()},1000);
  // Ce qui tourne (l'étoile, la roue d'un envoi) est calé sur l'horloge : un élément redessiné reprend la phase de
  // celui qu'il remplace, rien ne saute ni ne clignote.
  function sync(zone){
    var t=Date.now();
    (zone||document).querySelectorAll('.ic.etoile:not([data-cale]),.ic.tourne:not([data-cale])').forEach(function(x){
      x.style.animationDelay='-'+(t%(x.classList.contains('etoile')?3000:1800))+'ms'; x.setAttribute('data-cale','1');
    });
  }
  // Le message qu'on vient d'envoyer : son brouillon prend sa place tout de suite, avec l'identifiant et l'allure que
  // le front lui donnera, puis la version du front le remplace sans que rien ne bouge. ghostAck : le numéro de la
  // dernière lecture partie avant que le front l'ait pris ; une lecture plus récente qui ne le montre plus veut dire
  // qu'il est déjà arrivé dans la conversation.
  var ghost=null, ghostAck=0;
  function low(){return window.innerHeight+window.scrollY>=document.documentElement.scrollHeight-120}
  function down(){window.scrollTo(0,document.documentElement.scrollHeight)}
  // Le fil se met à jour élément par élément : ce qui n'a pas changé reste en place (rien ne clignote), ce qui est
  // nouveau arrive en douceur. parts garde l'écriture de chaque élément tel que le front l'a envoyé.
  var parts=[].map.call(box.children,function(n){return n.outerHTML}), first=false, hot=0, working=false;  // la page arrive déjà remplie
  function paint(html){
    var t=document.createElement('div'); t.innerHTML=html;
    var fresh=[].slice.call(t.children), olds=[].slice.call(box.children).filter(function(n){return n!==ghost}), i=0, k;
    var mine=ghost&&ghost.getAttribute('data-envoi');
    if(parts.length!==olds.length)parts=[];
    while(i<parts.length&&i<fresh.length&&parts[i]===fresh[i].outerHTML)i++;
    for(k=olds.length-1;k>=i;k--)box.removeChild(olds[k]);
    if(ghost&&ghost.parentNode)ghost.parentNode.removeChild(ghost);
    parts.length=i;
    for(k=i;k<fresh.length;k++){
      parts.push(fresh[k].outerHTML);
      // le message qui remplace son brouillon est déjà à l'écran : il n'arrive pas une seconde fois
      if(!first&&k>=olds.length&&!(mine&&fresh[k].getAttribute('data-envoi')===mine))fresh[k].classList.add('arrive');
      box.appendChild(fresh[k]);
    }
    first=false;
  }
  // Rythme : chaque seconde tant que la session travaille ou vient d'écrire, toutes les quatre secondes au calme.
  // Une seule lecture à la fois : quand le front est lent, elles ne s'empilent plus, et une réponse ancienne ne vient
  // jamais défaire une plus récente (le message qui disparaissait puis revenait). Au-delà de 25 secondes, on abandonne
  // la lecture et on en relance une.
  var timer=0, asking=false, again=false, nth=0;
  function next(){
    clearTimeout(timer);
    var quick=!document.hidden&&(working||Date.now()-hot<20000);
    timer=setTimeout(tick,quick?1000:4000);
  }
  function tick(){
    if(asking){again=true;return}
    asking=true; clearTimeout(timer);
    var n=++nth, ctl=window.AbortController?new AbortController():null, guard=setTimeout(function(){if(ctl)ctl.abort()},25000);
    fetch(src,{cache:'no-store',signal:ctl?ctl.signal:undefined}).then(function(r){return r.json()}).then(function(d){
      working=/-busy-/.test(d.rev||'');
      if(d.rev===rev)return;
      var stick=low(), opened=[]; rev=d.rev; hot=Date.now();
      var mine=ghost&&ghost.getAttribute('data-envoi');
      var keep=mine&&d.html.indexOf('data-envoi="'+mine+'"')<0&&!(ghostAck&&n>ghostAck);
      box.querySelectorAll('details[open][data-cle]').forEach(function(x){opened.push(x.getAttribute('data-cle'))});
      paint(d.html); sync(box);
      if(keep)box.appendChild(ghost); else if(mine){ghost=null; ghostAck=0}
      mark();
      opened.forEach(function(k){var x=box.querySelector('details[data-cle="'+k+'"]'); if(x)x.open=true});
      if(plan&&d.plan!==undefined&&d.plan!==planNow){planNow=d.plan;plan.innerHTML=d.plan;planKeep()}
      if(work&&d.work!==undefined&&d.work!==workNow){
        // même état (elle réfléchit, un outil tourne…) : seul le texte change, l'étoile n'est pas recréée
        var w=document.createElement('div'), was=work.querySelector('.travail'), now; w.innerHTML=d.work; now=w.querySelector('.travail');
        if(was&&now&&was.className===now.className)was.querySelector('.travail-texte').innerHTML=now.querySelector('.travail-texte').innerHTML;
        else{work.innerHTML=d.work; sync(work)}
        workNow=d.work; clocks();
      }
      if(crew&&d.agents!==undefined&&d.agents!==crewNow){
        // la liste ouverte garde sa position de défilement quand elle se redessine
        var l=crew.querySelector('.agents-liste'), top=l?l.scrollTop:0;
        crewNow=d.agents;crew.innerHTML=d.agents;crewKeep();sync(crew);clocks();
        l=crew.querySelector('.agents-liste'); if(l)l.scrollTop=top;
      }
      if(state)state.innerHTML=d.state;
      if(controls&&d.controls!==undefined)controls.innerHTML=d.controls;
      var why=document.getElementById('raison'); if(why&&d.why!==undefined&&why.innerHTML!==d.why)why.innerHTML=d.why;
      // Une demande d'autorisation n'est redessinée que si elle a changé : on ne t'efface pas ce que tu tapes.
      if(asks&&d.asks!==undefined){var t=document.createElement('div'); t.innerHTML=d.asks;
        var a=t.firstElementChild, b=asks.firstElementChild;
        if((a&&a.dataset.ids)!==(b&&b.dataset.ids))asks.innerHTML=d.asks;}
      if(stick)down();
    }).catch(function(){}).then(function(){clearTimeout(guard); asking=false; if(again){again=false; tick()} else next()});
  }
  // De retour sur la page (autre onglet, autre app) : le fil se relit aussitôt.
  document.addEventListener('visibilitychange',function(){if(!document.hidden)tick()});
  // « Interrompre » arrête la session : il se confirme d'une seconde touche, dans les cinq secondes. Le fil peut se
  // redessiner entre les deux : mark redonne au nouveau bouton son état.
  var sure=null;
  function mark(){
    if(!sure)return;
    if(Date.now()>sure.until){sure=null;return}
    var b=box.querySelector('.geste[data-geste="interrompre"][data-id="'+sure.id+'"]');
    if(b&&!b.disabled){b.classList.add('confirme'); b.textContent=tx('Confirm the interruption')}
  }
  next(); down(); sync(); if(main)main.classList.add('pret');
  // Le bouton de copie sous une bulle : son texte va dans le presse-papiers, le dessin devient une coche une seconde et demie.
  function copyText(t){
    if(navigator.clipboard&&window.isSecureContext)return navigator.clipboard.writeText(t);
    return new Promise(function(ok,ko){  // navigateur ancien, ou page servie sans HTTPS
      var a=document.createElement('textarea'), done=false;
      a.value=t; a.setAttribute('readonly',''); a.style.position='fixed'; a.style.top='0'; a.style.opacity='0';
      document.body.appendChild(a); a.select(); try{a.setSelectionRange(0,t.length); done=document.execCommand('copy')}catch(e){}
      document.body.removeChild(a); if(done)ok(); else ko();
    });
  }
  box.addEventListener('click',function(ev){
    var b=ev.target&&ev.target.closest?ev.target.closest('button.copier'):null; if(!b)return;
    copyText(b.getAttribute('data-texte')||'').then(function(){
      if(navigator.vibrate)navigator.vibrate(12);
      b.classList.add('copie'); b.setAttribute('aria-label',tx('Copied'));
    },function(){b.classList.add('rate'); b.setAttribute('aria-label',tx('Couldn’t copy'))}).then(function(){
      clearTimeout(b._copie);
      b._copie=setTimeout(function(){b.classList.remove('copie','rate'); b.setAttribute('aria-label',tx('Copy the message'))},1500);
    });
  });
  var f=document.getElementById('say'); if(!f)return;
  var ta=f.querySelector('textarea'), token=f.querySelector('[name=token]').value, who=f.querySelector('[name=qui]').value;
  // Brouillon : ce que tu as commencé à écrire reste dans ce navigateur, conversation par conversation, jusqu'à l'envoi.
  // Quitter la page, la recharger ou fermer l'app ne le perd pas. Un texte qui revient (annulé, pas parti) redevient le
  // brouillon ; un brouillon oublié s'efface au bout de trente jours. Les pièces jointes, elles, ne se gardent pas.
  var keep='brouillon:'+f.getAttribute('action')+':'+who, MONTH=2592000000;
  try{
    var kept=JSON.parse(localStorage.getItem(keep)||'null');
    if(kept&&typeof kept.v==='string'&&Date.now()-(kept.t||0)<MONTH){if(!ta.value)ta.value=kept.v}else localStorage.removeItem(keep);
    for(var ki=localStorage.length-1;ki>=0;ki--){
      var kk=localStorage.key(ki); if(!kk||kk.indexOf('brouillon:')!==0||kk===keep)continue;
      try{var ko=JSON.parse(localStorage.getItem(kk)); if(!ko||Date.now()-(ko.t||0)>MONTH)localStorage.removeItem(kk)}catch(e){localStorage.removeItem(kk)}
    }
  }catch(e){}
  function save(){try{if(ta.value.trim())localStorage.setItem(keep,JSON.stringify({t:Date.now(),v:ta.value}));else localStorage.removeItem(keep)}catch(e){}}
  function fit(){var stick=low(); slash(); ta.style.height='auto'; ta.style.height=Math.min(ta.scrollHeight,168)+'px'; if(stick)down(); save()}
  function tell(t){if(sent)sent.textContent=t||''}
  // Clavier du téléphone ouvert ? La zone visible rétrécit alors que la page garde sa hauteur (hors zoom).
  var vv=window.visualViewport, touch=window.matchMedia&&matchMedia('(hover:none) and (pointer:coarse)').matches;
  if(vv){
    // Référence : la plus grande hauteur vue à cette largeur (selon le navigateur, la fenêtre rétrécit ou non avec le clavier).
    var full=0, wide=0;
    var kb=function(){
      if(vv.width!==wide){wide=vv.width; full=0}
      if(vv.scale<1.05)full=Math.max(full,vv.height,window.innerHeight);
      document.body.classList.toggle('clavier',vv.scale<1.05&&vv.height<full-120);
    };
    vv.addEventListener('resize',kb); kb();
  }
  // Les commandes « / ». Un texte qui commence par « / » ouvre, au-dessus du champ, la liste des commandes que connaît
  // la session à qui tu écris (celles de Claude Code, les tiennes, celles de son dossier et des plugins), filtrée à
  // mesure que tu tapes : la meilleure en tête, déjà choisie. Flèches pour en choisir une autre, Tab ou Entrée pour la
  // compléter, Échap pour fermer ; au doigt, on touche sa ligne. « / » seul montre tout : tes récentes d'abord, puis
  // chaque rubrique. Une fois la commande écrite, la ligne d'aide rappelle ses arguments. La liste vient du front
  // (/p/<projet>/commandes), qui la tient de Claude Code et la prépare dès l'ouverture du fil ; la page la demande quand
  // on entre dans le champ.
  var menu=document.getElementById('commandes'), aide=document.getElementById('commande-aide');
  var cmds=null, cmdsWhy='', cmdsAt=0, cmdsBusy=false, shown=[], active=-1, lastQ=null, shut=null;
  var RECENT='commandes:recentes', GROUPS=['Projet','Tes commandes','Plugins','Claude Code','Autres'];  // i18n-ok : identifiants envoyés par front.py
  var GROUP_T={'recent':tx('Recent'),'Projet':tx('Project'),'Tes commandes':tx('Your commands'),'Autres':tx('Other')};  // i18n-ok : clés = identifiants des groupes
  var cmdsUrl=f.getAttribute('action').replace(/dire$/,'commandes')+'?qui='+encodeURIComponent(who);
  function cmdLoad(){
    if(!menu||cmds||cmdsBusy||Date.now()-cmdsAt<15000)return;  // après un échec, on réessaie au bout de quinze secondes
    cmdsBusy=true; cmdsAt=Date.now();
    fetch(cmdsUrl,{cache:'no-store',headers:{'Accept':'application/json'}}).then(function(r){return r.json()}).then(function(d){
      if(d.ok&&d.commands){
        cmds=d.commands.slice().sort(function(a,b){return a.name<b.name?-1:a.name>b.name?1:0}); cmdsWhy='';
      }else cmdsWhy=d.message||tx('The command list is unavailable.');
    }).catch(function(){cmdsWhy=tx('The command list is unavailable: the front isn’t responding.')}).then(function(){
      cmdsBusy=false; lastQ=null; slash();
    });
  }
  function cmdRecent(){try{var r=JSON.parse(localStorage.getItem(RECENT)||'[]'); return Array.isArray(r)?r:[]}catch(e){return []}}
  function cmdFind(name){  // par son nom, sinon par un de ses alias
    name=String(name||'').toLowerCase();
    var i, k;
    for(i=0;cmds&&i<cmds.length;i++)if(cmds[i].name.toLowerCase()===name)return cmds[i];
    for(i=0;cmds&&i<cmds.length;i++)for(k=0;k<(cmds[i].aliases||[]).length;k++)if(cmds[i].aliases[k].toLowerCase()===name)return cmds[i];
    return null;
  }
  function cmdUsed(text){  // une commande envoyée prend la tête des récentes
    var m=/^\\/(\\S+)/.exec(text||''), c=m&&cmdFind(m[1]); if(!c)return;
    var r=cmdRecent().filter(function(n){return n!==c.name}); r.unshift(c.name);
    try{localStorage.setItem(RECENT,JSON.stringify(r.slice(0,6)))}catch(e){}
  }
  // Le rang d'une commande pour ce qu'on a tapé : 0 son nom exact, 1 son nom commence ainsi, 2 un mot de son nom (après
  // « : », « - »…) commence ainsi, 3 son nom le contient ; un cran plus bas par un alias ; 5 sa description le contient ;
  // -1 rien de tout cela.
  function cmdRank(c,q){
    var names=[c.name].concat(c.aliases||[]), best=-1;
    for(var k=0;k<names.length;k++){
      var n=names[k].toLowerCase();
      var s=n===q?0:n.indexOf(q)===0?1:n.split(/[:_.-]/).some(function(p){return p.indexOf(q)===0})?2:n.indexOf(q)>=0?3:-1;
      if(s>=0&&k)s++;
      if(s>=0&&(best<0||s<best))best=s;
    }
    if(best<0&&q.length>2&&String(c.text||'').toLowerCase().indexOf(q)>=0)best=5;
    return best;
  }
  function cmdPick(q){  // [{c: commande, g: rubrique à afficher au-dessus, ou rien}]
    var recent=cmdRecent(), out=[], seen={};
    if(!q){
      recent.forEach(function(n){var c=cmdFind(n); if(c&&!seen[c.name]){seen[c.name]=1; out.push({c:c,g:'recent'})}});
      GROUPS.forEach(function(g){cmds.forEach(function(c){
        if(!seen[c.name]&&(c.group===g||(g==='Autres'&&GROUPS.indexOf(c.group)<0))){seen[c.name]=1; out.push({c:c,g:g})}
      })});
      return out;
    }
    cmds.forEach(function(c){var s=cmdRank(c,q); if(s>=0)out.push({c:c,s:s,r:recent.indexOf(c.name)})});
    out.sort(function(a,b){
      return a.s-b.s||(a.r<0?99:a.r)-(b.r<0?99:b.r)||a.c.name.length-b.c.name.length||(a.c.name<b.c.name?-1:1);
    });
    return out;
  }
  function cmdNote(t){var li=document.createElement('li'); li.className='commandes-note'; li.setAttribute('role','presentation'); li.textContent=t; menu.appendChild(li)}
  function cmdShow(q){
    lastQ=q; shown=[]; active=-1; menu.textContent=''; ta.removeAttribute('aria-activedescendant');
    if(!cmds)cmdNote(cmdsBusy||!cmdsWhy?tx('Loading commands…'):cmdsWhy);
    else{
      var list=cmdPick(q), g=null;
      if(!list.length)cmdNote(tx('No command in this session matches “/%s”.').replace('%s',function(){return q}));
      list.forEach(function(x){
        if(x.g&&x.g!==g){
          g=x.g; var h=document.createElement('li'); h.className='commandes-groupe'; h.setAttribute('role','presentation'); h.textContent=GROUP_T[g]||g; menu.appendChild(h);
        }
        var li=document.createElement('li'), head=document.createElement('span'), nm=document.createElement('span');
        li.className='commande'; li.id='commande-'+shown.length; li.setAttribute('role','option'); li.setAttribute('aria-selected','false');
        li.setAttribute('data-i',shown.length);
        head.className='commande-tete'; nm.className='commande-nom'; nm.textContent='/'+x.c.name; head.appendChild(nm);
        if(x.c.hint){var a=document.createElement('span'); a.className='commande-arg'; a.textContent=x.c.hint; head.appendChild(a)}
        li.appendChild(head);
        if(x.c.tag){var t=document.createElement('span'); t.className='commande-source'; t.textContent=x.c.tag; li.appendChild(t)}
        if(x.c.text){var d=document.createElement('span'); d.className='commande-desc'; d.textContent=x.c.text; li.appendChild(d)}
        menu.appendChild(li); shown.push(x.c);
      });
    }
    menu.hidden=false; cmdRoom();
    menu.scrollTop=0;
    if(shown.length)cmdMove(0);
  }
  // Sa hauteur : ce qui reste de la zone visible entre le haut de page fixe (bandeau, en-tête et onglets) et le champ,
  // clavier du téléphone compris. Recalculée quand la zone visible change (clavier qui s'ouvre, écran qui tourne).
  function cmdRoom(){
    var edge=vv?vv.offsetTop:0;
    document.querySelectorAll('.barre,.tete').forEach(function(x){edge=Math.max(edge,x.getBoundingClientRect().bottom)});
    menu.style.maxHeight=Math.max(88,Math.min(360,f.getBoundingClientRect().top-edge-8))+'px';
  }
  function cmdMove(i){
    var was=menu.querySelector('[aria-selected=true]'), li=document.getElementById('commande-'+i);
    if(was)was.setAttribute('aria-selected','false');
    active=li?i:-1;
    if(!li){ta.removeAttribute('aria-activedescendant');return}
    li.setAttribute('aria-selected','true'); ta.setAttribute('aria-activedescendant',li.id);
    if(!i)menu.scrollTop=0;  // la première garde sa rubrique en vue
    else if(li.offsetTop<menu.scrollTop)menu.scrollTop=li.offsetTop-4;
    else if(li.offsetTop+li.offsetHeight>menu.scrollTop+menu.clientHeight)menu.scrollTop=li.offsetTop+li.offsetHeight-menu.clientHeight+4;
  }
  function cmdClose(){
    if(!menu)return;
    if(!menu.hidden){menu.hidden=true; menu.textContent=''}
    shown=[]; active=-1; lastQ=null; ta.removeAttribute('aria-activedescendant');
  }
  function cmdAccept(i){  // la commande choisie remplace le nom tapé, suivie d'une espace : il reste ses arguments à écrire
    var c=shown[i]; if(!c)return;
    var v=ta.value, head=/^\\/\\S*/.exec(v), rest=v.slice(head?head[0].length:0).replace(/^ /,''), lead='/'+c.name+' ';
    ta.value=lead+rest; shut=null; cmdClose();
    try{ta.setSelectionRange(lead.length,lead.length)}catch(e){}
    fit();
  }
  // La ligne d'aide : la commande écrite en tête du champ, ses arguments et ce qu'elle fait. Un nom que la session ne
  // connaît pas est signalé. Elle n'est récrite que si elle change : un lecteur d'écran ne la relit pas à chaque touche.
  function cmdHint(head,open){
    if(!aide)return;
    var c=head&&!open&&cmds?cmdFind(head[1]):null;
    var odd=!c&&head&&!open&&cmds&&/^[\\w:.-]+$/.test(head[1]);
    var key=c?'c:'+c.name:odd?'?:'+head[1]:'';
    if(aide.getAttribute('data-k')===key)return;
    aide.setAttribute('data-k',key); aide.textContent='';
    if(c){
      var b=document.createElement('b'); b.textContent='/'+c.name+(c.hint?' '+c.hint:''); aide.appendChild(b);
      if(c.text)aide.appendChild(document.createTextNode(' · '+c.text));
    }else if(odd)aide.textContent=tx('“/%s” isn’t in this session’s command list.').replace('%s',function(){return head[1]});
    aide.hidden=!key;
  }
  // À chaque changement du champ (voir fit) et de la position du curseur : la liste s'ouvre tant que le curseur est dans
  // le nom de la commande, en tête du texte, et se ferme au-delà.
  function slash(){
    if(!menu)return;
    var v=ta.value, head=/^\\/(\\S*)/.exec(v), at=ta.selectionStart, q=null;
    if(head&&document.activeElement===ta&&at===ta.selectionEnd&&at>=1&&at<=head[0].length)q=head[1].toLowerCase();
    if(!head)shut=null;
    if(head&&!cmds)cmdLoad();
    if(q!==null&&q===shut)q=null;  // fermée avec Échap : elle reste fermée tant que le nom ne change pas
    if(q===null)cmdClose(); else if(q!==lastQ||menu.hidden)cmdShow(q);
    cmdHint(head,q!==null);
  }
  if(menu){
    ta.addEventListener('keydown',function(ev){
      // keyCode 229 : la touche qui valide une saisie en cours (clavier chinois, japonais…), que Safari ne dit pas
      // « isComposing » : elle n'est pas un choix dans la liste.
      if(menu.hidden||ev.isComposing||ev.keyCode===229||ev.metaKey||ev.ctrlKey||ev.altKey)return;
      var n=shown.length;
      if(ev.key==='ArrowDown'&&n){ev.preventDefault(); cmdMove((active+1)%n)}
      else if(ev.key==='ArrowUp'&&n){ev.preventDefault(); cmdMove((active-1+n)%n)}
      else if((ev.key==='Enter'||ev.key==='Tab')&&!ev.shiftKey&&active>=0){ev.preventDefault(); cmdAccept(active)}
      else if(ev.key==='Escape'){ev.preventDefault(); shut=lastQ; cmdClose(); cmdHint(/^\\/(\\S*)/.exec(ta.value),false)}
    });
    ta.addEventListener('keyup',function(ev){if(/^(Arrow(Left|Right)|Home|End)$/.test(ev.key))slash()});
    ta.addEventListener('click',slash);
    ta.addEventListener('focus',function(){cmdLoad(); slash()});
    ta.addEventListener('blur',function(){setTimeout(function(){if(document.activeElement!==ta)cmdClose()},150)});
    var reroom=function(){if(!menu.hidden)cmdRoom()};
    if(vv)vv.addEventListener('resize',reroom);
    window.addEventListener('resize',reroom);
    // Toucher la liste ne retire pas le focus du champ : le clavier du téléphone reste ouvert.
    menu.addEventListener('mousedown',function(ev){ev.preventDefault()});
    menu.addEventListener('click',function(ev){
      var li=ev.target&&ev.target.closest?ev.target.closest('.commande'):null;
      if(li)cmdAccept(Number(li.getAttribute('data-i')));
    });
  }
  ta.addEventListener('input',fit);
  if(ta.value){  // un brouillon retrouvé : le champ prend sa hauteur, et la reprend une fois la page et ses polices en place
    fit(); window.addEventListener('load',fit);
    if(document.fonts&&document.fonts.ready)document.fonts.ready.then(fit);
  }
  // Entrée envoie, Maj+Entrée va à la ligne (Cmd ou Ctrl+Entrée envoient aussi). Sur un téléphone, la touche retour du
  // clavier reste un retour à la ligne : il n'y a pas de Maj+retour, et le bouton d'envoi est sous le pouce.
  // Jamais pendant une saisie en cours (accents composés, clavier japonais : keyCode 229 sous Safari), ni quand la liste
  // des commandes « / » a pris la touche pour choisir une commande.
  ta.addEventListener('keydown',function(ev){
    if(ev.key!=='Enter'||ev.defaultPrevented||ev.isComposing||ev.keyCode===229||ev.shiftKey||ev.altKey)return;
    if(ev.metaKey||ev.ctrlKey||!touch){ev.preventDefault();f.requestSubmit()}
  });
  // Pièces jointes : choisies avec le « + » (ou collées), montrées en étiquettes, envoyées avec le message.
  var pick=document.getElementById('fichiers'), add=document.getElementById('joindre'), strip=document.getElementById('joints');
  var picked=[], busy=false;
  function draw(){
    var stick=low(); strip.textContent=''; strip.hidden=!picked.length;
    picked.forEach(function(file,i){
      var chip=document.createElement('span'); chip.className='joint';
      if(file.type.indexOf('image/')===0){var im=document.createElement('img'); im.alt=''; im.src=URL.createObjectURL(file);
        im.onload=function(){URL.revokeObjectURL(im.src)}; chip.appendChild(im)}
      var name=document.createElement('span'); name.textContent=file.name; chip.appendChild(name);
      var x=document.createElement('button'); x.type='button'; x.setAttribute('aria-label',tx('Remove %s').replace('%s',function(){return file.name})); x.textContent='×';
      x.addEventListener('click',function(){picked.splice(i,1);draw()}); chip.appendChild(x);
      strip.appendChild(chip);
    });
    if(stick)down();
  }
  function take(list){
    Array.prototype.forEach.call(list||[],function(file){
      var size=picked.reduce(function(n,x){return n+x.size},0);
      if(picked.length>=10){tell(tx('Ten attachments at most per message.'));return}
      if(size+file.size>28*1024*1024){tell(tx('Too large: 28 MB at most per message.'));return}
      if(!picked.some(function(x){return x.name===file.name&&x.size===file.size&&x.lastModified===file.lastModified}))picked.push(file);
    });
    draw();
  }
  if(add&&pick&&strip){
    // Le « + » ne retire pas le focus du champ : clavier ouvert, il le reste, et le menu d'iOS s'ouvre contre le bouton.
    // Sans cela le clavier se refermait pendant que le menu s'ouvrait, la barre redescendait et le menu restait au milieu.
    add.addEventListener('mousedown',function(ev){ev.preventDefault()});
    add.addEventListener('click',function(){pick.click()});
    pick.addEventListener('change',function(){tell('');take(pick.files);pick.value=''});
    ta.addEventListener('paste',function(ev){var fs=ev.clipboardData&&ev.clipboardData.files; if(fs&&fs.length){ev.preventDefault();tell('');take(fs)}});
  }
  // Retour sous le doigt. Android : une courte vibration. iPhone : une page web n'a pas le droit de vibrer, mais un
  // interrupteur natif donne son déclic quand il bascule ; on en bascule un, invisible, le temps du geste.
  function buzz(){
    try{
      if(navigator.vibrate){navigator.vibrate(12);return}
      var l=document.createElement('label'), i=document.createElement('input');
      l.setAttribute('aria-hidden','true'); l.style.display='none'; i.type='checkbox'; i.setAttribute('switch','');
      l.appendChild(i); document.head.appendChild(l); l.click(); document.head.removeChild(l);
    }catch(e){}
  }
  var go=f.querySelector('button.envoi'), posting=null, NL=String.fromCharCode(10);
  // Un texte qui revient dans le champ (message annulé, pas parti, interrompu) : devant ce que tu as commencé à taper.
  function restore(text){
    if(!text)return;
    ta.value=ta.value.trim()?text+NL+NL+ta.value:text; fit();
    if(!touch){ta.focus(); try{ta.setSelectionRange(text.length,text.length)}catch(e){}}
  }
  function rid(){
    var a=new Uint8Array(6), c=window.crypto||window.msCrypto;
    if(c&&c.getRandomValues)c.getRandomValues(a); else for(var i=0;i<6;i++)a[i]=Math.floor(Math.random()*256);
    return [].map.call(a,function(x){return ('0'+x.toString(16)).slice(-2)}).join('');
  }
  // Le brouillon d'un message : la même écriture que celle que le front rendra pour lui (voir thread_html).
  function draft(id,text,files){
    var g=document.createElement('div'), said=document.createElement('p'), st=document.createElement('span'), x=document.createElement('button');
    g.className='tour moi-tour'; g.setAttribute('data-envoi',id);
    said.className='moi en-route'; said.textContent=text.trim()||(files.length===1?files[0].name:tx('%s attachments').replace('%s',files.length));
    st.className='heure';
    st.innerHTML='<svg class="ic tourne" aria-hidden="true"><use href="#i-cours"/></svg>';
    st.appendChild(document.createTextNode(files.length?(files.length===1?tx('Sending the attachment…'):tx('Sending %s attachments…').replace('%s',files.length)):tx('Sending…')));
    x.type='button'; x.className='geste'; x.setAttribute('data-geste','annuler'); x.setAttribute('data-id',id); x.textContent=tx('Cancel');
    st.appendChild(x); g.appendChild(said); g.appendChild(st);
    return g;
  }
  f.addEventListener('submit',function(ev){
    ev.preventDefault(); if(busy||(!ta.value.trim()&&!picked.length))return;
    var text=ta.value, files=picked.slice(), id=rid(), tries=0;
    cmdUsed(text);
    buzz(); busy=true; hot=Date.now(); if(go)go.classList.add('part');
    // Le message prend sa place dans le fil tout de suite. Le front répond aussitôt qu'il l'a pris ; sa remise à la
    // session, qui prend des secondes, se lit ensuite sous le message : en attente, envoi, remis, reçu.
    if(ghost&&ghost.parentNode)ghost.parentNode.removeChild(ghost);
    ghost=draft(id,text,files); ghostAck=0;
    var none=box.querySelector('.vide'); if(none)none.remove();
    box.appendChild(ghost); ta.value=''; picked=[]; draw(); fit(); tell(''); down();
    function done(){posting=null; busy=false; if(go)go.classList.remove('part')}
    function back(why){  // pas parti : le texte et les pièces reviennent dans le champ, rien n'est perdu
      if(ghost&&ghost.getAttribute('data-envoi')===id){if(ghost.parentNode)ghost.parentNode.removeChild(ghost); ghost=null; ghostAck=0}
      restore(text); if(!picked.length&&files.length){picked=files; draw()}
      tell(why); tick();
    }
    function send(){
      var body=new FormData(), ctl=window.AbortController?new AbortController():null;
      body.append('token',token); body.append('qui',who); body.append('texte',text); body.append('envoi',id);
      files.forEach(function(file){body.append('fichiers',file,file.name)});
      posting={id:id,ctl:ctl,done:done,back:back};
      fetch(f.action,{method:'POST',body:body,headers:{'Accept':'application/json'},signal:ctl?ctl.signal:undefined}).then(function(r){return r.json()}).then(function(d){
        if(!posting||posting.id!==id)return;  // annulé entre-temps
        done();
        if(!d.ok){back(d.message||tx('The message wasn’t sent.'));return}
        ghostAck=nth; tell((d.message||'').indexOf(tx('at most'))<0?'':(d.message||'')); tick(); if(remark)remark();
      }).catch(function(){
        if(!posting||posting.id!==id)return;  // annulé : rien de plus à faire
        // Réseau coupé avant la réponse : on renvoie une fois, avec le même identifiant, que le front ne doublera pas.
        if(++tries<2){setTimeout(send,1500);return}
        done(); back(tx('The message wasn’t sent: the front isn’t responding.'));
      });
    }
    send();
  });
  // Les gestes sur un message qui part. Annuler : il n'est pas encore remis, il quitte la file et son texte revient
  // dans le champ. Réessayer : il n'est pas parti. Interrompre : la session l'a reçu ; elle s'arrête, comme avec Échap
  // dans Claude Code, et son texte revient pour que tu le corriges.
  var gestureUrl=f.getAttribute('action').replace(/dire$/,'geste');
  function gestureSend(g,id,quiet){
    var body=new URLSearchParams(); body.append('token',token); body.append('qui',who); body.append('geste',g); body.append('id',id);
    fetch(gestureUrl,{method:'POST',body:body,headers:{'Accept':'application/json'}}).then(function(r){return r.json()}).then(function(d){
      if(quiet)return;
      if(d.ok&&d.text)restore(d.text);
      tell(d.message||'');
    }).catch(function(){if(!quiet)tell(tx('The action didn’t go through: the front isn’t responding.'))}).then(function(){hot=Date.now(); tick()});
  }
  box.addEventListener('click',function(ev){
    var b=ev.target&&ev.target.closest?ev.target.closest('button.geste'):null; if(!b||b.disabled)return;
    var g=b.getAttribute('data-geste'), id=b.getAttribute('data-id')||'';
    if(g==='annuler'&&posting&&posting.id===id){  // pas encore arrivé au front : on le retient en route
      var p=posting; posting=null; if(p.ctl)p.ctl.abort(); p.done(); p.back(tx('Message cancelled: it wasn’t sent.'));
      gestureSend('annuler',id,true);  // au cas où le front l'aurait reçu juste avant
      return;
    }
    if(g==='interrompre'&&!b.classList.contains('confirme')){
      sure={id:id,until:Date.now()+5000}; mark();
      setTimeout(function(){mark(); if(!sure){var x=box.querySelector('.geste.confirme'); if(x){x.classList.remove('confirme'); x.textContent=tx('Interrupt')}}},5100);
      return;
    }
    sure=null; b.disabled=true; if(g==='interrompre')b.textContent=tx('Interrupting…');
    gestureSend(g,id,false);
  });
  // Dictée : le micro enregistre, le Mac transcrit, le texte arrive dans le champ où tu peux le corriger avant d'envoyer.
  var mic=document.getElementById('micro'), rec=null, chunks=[], stream=null, clock=null, began=0;
  // L'onde : le niveau de ce que le micro capte, mesuré en continu, défile de droite à gauche (une barre toutes les 70 ms).
  // Plate dans le silence, elle monte quand tu parles : on voit que le micro t'entend. Rien n'est envoyé ni gardé de plus.
  // Safari ne laisse démarrer le son que dans le geste : le contexte audio naît au toucher, avant la demande du micro.
  var band=document.getElementById('dictee'), cv=band&&band.querySelector('canvas'), since=band&&band.querySelector('.dictee-temps');
  var AC=window.AudioContext||window.webkitAudioContext, ac=null, raf=0;
  function quiet(p){if(p&&p.catch)p.catch(function(){})}
  function waveReady(){
    if(!AC||!cv||ac)return;
    try{ac=new AC(); if(ac.state==='suspended')quiet(ac.resume())}catch(e){ac=null}
  }
  function waveEnd(){
    if(raf){cancelAnimationFrame(raf);raf=0}
    if(ac){try{quiet(ac.close())}catch(e){} ac=null}
  }
  function waveGo(s){
    if(!band)return;
    if(raf){cancelAnimationFrame(raf);raf=0} // une seule onde à la fois, même après deux touchers rapides
    var stick=low(); band.classList.remove('transcrit'); since.textContent='0:00'; band.hidden=false; if(stick)down();
    var dpr=window.devicePixelRatio||1, r=cv.getBoundingClientRect();
    cv.width=Math.max(1,Math.round(r.width*dpr)); cv.height=Math.max(1,Math.round(r.height*dpr));
    var g=cv.getContext('2d'); if(!g)return;
    var W=cv.width, H=cv.height, w=3*dpr, step=5*dpr, n=Math.ceil(W/step)+2, bars=[], an=null, buf=null, peak=0, STEP=70;
    for(var i=0;i<n;i++)bars.push(0);
    // Lu en nombres décimaux quand c'est possible : sur 8 bits, le moindre souffle plafonne vers -42 dB et dessine des barres.
    var fine=false;
    if(ac&&ac.state!=='running'){try{quiet(ac.resume())}catch(e){}} // Safari peut l'avoir suspendu pendant l'accès au micro
    if(ac){try{var src=ac.createMediaStreamSource(s); an=ac.createAnalyser(); an.fftSize=1024; src.connect(an);
      fine=!!(an.getFloatTimeDomainData&&window.Float32Array); buf=fine?new Float32Array(an.fftSize):new Uint8Array(an.fftSize)}catch(e){an=null}}
    var color=getComputedStyle(cv).color, last=performance.now();
    function frame(now){
      if(an){
        if(fine)an.getFloatTimeDomainData(buf);else an.getByteTimeDomainData(buf);
        var sum=0; for(var j=0;j<buf.length;j++){var v=fine?buf[j]:(buf[j]-128)/128; sum+=v*v}
        // De -55 dB (le calme d'une pièce) à -8 dB (une voix tout près) : 0 à 1.
        var db=20*Math.log(Math.sqrt(sum/buf.length)+1e-7)/Math.LN10;
        peak=Math.max(peak,Math.min(1,Math.max(0,(db+55)/47)));
      }
      if(now-last>1000)last=now-STEP; // retour d'un onglet en arrière-plan : on ne rattrape pas le temps perdu
      while(now-last>=STEP){bars.push(peak); bars.shift(); peak=0; last+=STEP}
      var off=(now-last)/STEP*step, mid=H/2;
      // Chaque barre est une pastille pleine : dans le silence, un point. Pas un trait aux bouts arrondis : Safari ne
      // dessine pas un trait de longueur nulle (la norme l'écarte), et le silence y était vide.
      g.clearRect(0,0,W,H); g.fillStyle=color; g.beginPath();
      for(var k=0;k<bars.length;k++){
        var x=W-w/2-(bars.length-1-k)*step-off; if(x<-w)continue;
        var h=Math.max(0,bars[k])*(H-w), r=w/2, top=mid-h/2, bot=mid+h/2;
        g.moveTo(x+r,top); g.arc(x,top,r,0,Math.PI,true); g.lineTo(x-r,bot); g.arc(x,bot,r,Math.PI,0,true); g.closePath();
      }
      g.fill(); raf=requestAnimationFrame(frame);
    }
    raf=requestAnimationFrame(frame);
  }
  function insert(text){
    var v=ta.value, a=v.length, b=v.length;
    if(document.activeElement===ta&&ta.selectionStart!==undefined){a=ta.selectionStart;b=ta.selectionEnd}
    var before=v.slice(0,a), after=v.slice(b);
    var lead=before&&before.trim().length&&before.replace(/ +$/,'')===before&&before.charCodeAt(before.length-1)!==10?' ':'';
    var trail=after&&after.charAt(0)!==' '&&after.charCodeAt(0)!==10?' ':'';
    ta.value=before+lead+text+trail+after; fit();
    if(!touch){ta.focus(); try{var pos=(before+lead+text).length; ta.setSelectionRange(pos,pos)}catch(e){}}
    else if(document.activeElement===ta&&!document.body.classList.contains('clavier'))ta.blur();
  }
  function heard(){
    if(clock){clearInterval(clock);clock=null}
    waveEnd(); if(band)band.classList.add('transcrit');
    if(stream)stream.getTracks().forEach(function(t){t.stop()}); stream=null;
    mic.classList.remove('enregistre'); mic.setAttribute('aria-pressed','false'); mic.setAttribute('aria-label',tx('Dictate'));
    var type=(rec&&rec.mimeType)||(chunks[0]&&chunks[0].type)||'audio/mp4', blob=new Blob(chunks,{type:type}); rec=null;
    if(!blob.size){if(band)band.hidden=true; tell(tx('I didn’t record anything.'));return}
    var ext=type.indexOf('webm')>=0?'webm':type.indexOf('ogg')>=0?'ogg':type.indexOf('wav')>=0?'wav':'m4a';
    var body=new FormData(); body.append('token',token); body.append('audio',blob,'dictee.'+ext);
    mic.classList.add('transcrit'); mic.setAttribute('aria-label',tx('Transcription in progress')); tell(tx('Transcribing…'));
    fetch('/dicter',{method:'POST',body:body,headers:{'Accept':'application/json'}}).then(function(r){return r.json()}).then(function(d){
      if(d.ok){insert(d.text);tell('')}else tell(d.message||tx('The transcription didn’t succeed.'));
    }).catch(function(){tell(tx('The transcription didn’t succeed: the front isn’t responding.'))}).then(function(){
      mic.classList.remove('transcrit'); mic.setAttribute('aria-label',tx('Dictate')); if(band)band.hidden=true;
    });
  }
  if(mic&&navigator.mediaDevices&&navigator.mediaDevices.getUserMedia&&window.MediaRecorder){
    mic.hidden=false;
    mic.addEventListener('click',function(){
      if(rec){if(rec.state!=='inactive')rec.stop();return}
      tell(''); waveReady();
      navigator.mediaDevices.getUserMedia({audio:true}).then(function(s){
        stream=s; chunks=[];
        var type=['audio/mp4','audio/webm;codecs=opus','audio/webm','audio/ogg'].filter(function(t){return MediaRecorder.isTypeSupported(t)})[0];
        rec=new MediaRecorder(s,type?{mimeType:type}:undefined);
        rec.addEventListener('dataavailable',function(e){if(e.data&&e.data.size)chunks.push(e.data)});
        rec.addEventListener('stop',heard);
        rec.start(); began=Date.now();
        mic.classList.add('enregistre'); mic.setAttribute('aria-pressed','true'); mic.setAttribute('aria-label',tx('Stop dictation'));
        // La durée vit dans la bande ; la ligne d'état le dit une fois (la lire chaque seconde à voix haute serait du bruit).
        tell(tx('Dictation in progress. Tap the square to stop.')); waveGo(s);
        function show(){
          var n=Math.floor((Date.now()-began)/1000);
          if(since)since.textContent=Math.floor(n/60)+':'+('0'+n%60).slice(-2);
          if(n>=180&&rec&&rec.state!=='inactive')rec.stop();
        }
        show(); clock=setInterval(show,1000);
      }).catch(function(){waveEnd(); tell(tx('The microphone isn’t accessible: allow it for this site in the browser settings.'))});
    });
  }
})();
// Partager un fichier (image, PDF...) avec la feuille de partage du système, là où le navigateur sait partager un fichier.
// Safari veut que share() soit appelé dans le geste : le fichier est préparé avant. Une image : une fois affichée (le
// cache la sert, rien n'est téléchargé deux fois). Un autre fichier : au premier appui sur le bouton, pour ne rien
// télécharger d'avance ; s'il n'est pas prêt au toucher, Safari refuse et un second toucher partage.
(function(){
  var btns=document.querySelectorAll('[data-partager]');
  if(!btns.length||!navigator.canShare||!navigator.share)return;
  var say=document.getElementById('partage-dit');
  [].forEach.call(btns,function(b){
    var url=b.getAttribute('data-partager'), nom=b.getAttribute('data-nom'), type=b.getAttribute('data-type'), file=null, loading=null;
    try{if(!navigator.canShare({files:[new File([''],nom,{type:type})]}))return}catch(x){return}
    function fetchFile(){
      if(!loading)loading=fetch(url,{credentials:'same-origin'}).then(function(r){if(!r.ok)throw new Error('http');return r.blob()})
        .then(function(bl){file=new File([bl],nom,{type:type});return file});
      return loading;
    }
    function prepare(){fetchFile().catch(function(){loading=null})}
    function go(f){
      navigator.share({files:[f],title:nom}).then(function(){if(say)say.textContent=''}).catch(function(x){
        if(x&&x.name==='AbortError')return;
        if(x&&x.name==='NotAllowedError'){if(say)say.textContent=tx('Tap Share again: the file is ready.');return}
        if(say)say.textContent=tx('Sharing failed: download the file instead.');
      });
    }
    b.hidden=false;
    var img=document.querySelector('.image-fichier img');
    if(img&&Number(b.getAttribute('data-taille')||0)<=25*1024*1024){
      if(img.complete&&img.naturalWidth)prepare();else img.addEventListener('load',prepare,{once:true});
    }
    b.addEventListener('pointerdown',prepare,{once:true});
    b.addEventListener('click',function(){
      if(say)say.textContent='';
      if(file)return go(file);
      fetchFile().then(go,function(){loading=null;if(say)say.textContent=tx('The file won’t load: download it instead.')});
    });
  });
})();
// Passer d'une image à l'autre d'un même dossier : glisser à gauche ou à droite sur l'image, ses boutons, ou les flèches
// du clavier. L'image suit le doigt ; le défilement vertical reste libre (touch-action:pan-y), le pincement aussi. Un
// geste parti du bord de l'écran est laissé au système (le « retour » d'iOS). Passer d'une image à l'autre remplace la
// page dans l'historique : « retour » ramène au dossier, pas à chaque image vue.
(function(){
  var fig=document.querySelector('figure.image-fichier[data-album]');
  if(!fig)return;
  var prev=fig.getAttribute('data-prec')||'', next=fig.getAttribute('data-suiv')||'', leaving=false;
  var reduce=!!(window.matchMedia&&matchMedia('(prefers-reduced-motion: reduce)').matches);
  function go(url,dir){
    if(!url||leaving)return false;
    leaving=true;
    if(!reduce){fig.style.transition='transform .16s ease-out, opacity .16s ease-out';fig.style.transform='translateX('+(-dir*100)+'%)';fig.style.opacity='0'}
    setTimeout(function(){location.replace(url)},reduce?0:140);
    return true;
  }
  function settle(){
    if(leaving)return;
    fig.style.transition=reduce?'':'transform .16s ease-out';fig.style.transform='';fig.style.opacity='';
  }
  window.addEventListener('pageshow',function(){leaving=false;fig.style.transition='';fig.style.transform='';fig.style.opacity=''});
  [].forEach.call(document.querySelectorAll('a[data-album-va]'),function(a){
    a.addEventListener('click',function(ev){if(go(a.getAttribute('href'),a.getAttribute('data-album-va')==='suiv'?1:-1))ev.preventDefault()});
  });
  var x0=null,y0=0,t0=0,dx=0,locked=false,horiz=false,swiped=0;
  fig.addEventListener('touchstart',function(ev){
    x0=null;
    if(ev.touches.length!==1||(window.visualViewport&&visualViewport.scale>1.01))return;
    var t=ev.touches[0];
    if(t.clientX<24||t.clientX>window.innerWidth-24)return;
    x0=t.clientX;y0=t.clientY;t0=Date.now();dx=0;locked=false;horiz=false;
  },{passive:true});
  fig.addEventListener('touchmove',function(ev){
    if(x0===null)return;
    if(ev.touches.length!==1){x0=null;settle();return}
    var t=ev.touches[0],mx=t.clientX-x0,my=t.clientY-y0;
    if(!locked&&(Math.abs(mx)>10||Math.abs(my)>10)){locked=true;horiz=Math.abs(mx)>Math.abs(my)*1.5}
    if(!horiz)return;
    dx=mx;
    if(!reduce){var end=(dx>0&&!prev)||(dx<0&&!next);fig.style.transition='none';fig.style.transform='translateX('+(end?dx/4:dx)+'px)'}
  },{passive:true});
  function release(){
    if(x0===null)return;
    x0=null;
    if(!horiz)return;
    swiped=Date.now();
    var far=Math.abs(dx)>Math.min(120,window.innerWidth*0.25), fast=Math.abs(dx)>30&&Date.now()-t0<300;
    if(!((far||fast)&&go(dx<0?next:prev,dx<0?1:-1)))settle();
  }
  fig.addEventListener('touchend',release);
  fig.addEventListener('touchcancel',function(){x0=null;settle()});
  fig.addEventListener('click',function(ev){if(Date.now()-swiped<400)ev.preventDefault()},true);
  document.addEventListener('keydown',function(ev){
    if(ev.altKey||ev.ctrlKey||ev.metaKey||ev.shiftKey||ev.defaultPrevented)return;
    var a=document.activeElement;
    if(a&&(/^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName)||a.isContentEditable))return;
    if(ev.key==='ArrowLeft'){if(go(prev,-1))ev.preventDefault()}
    else if(ev.key==='ArrowRight'){if(go(next,1))ev.preventDefault()}
  });
  window.addEventListener('load',function(){
    ['data-prec-brut','data-suiv-brut'].forEach(function(k){var u=fig.getAttribute(k);if(u){var i=new Image();i.decoding='async';i.src=u}});
  });
})();
"""

SPRITE = (
    '<svg class="sprite" aria-hidden="true">'
    '<symbol id="i-coche" viewBox="0 0 20 20"><path d="M4.5 10.5l3.5 3.5 7.5-8"/></symbol>'
    '<symbol id="i-copier" viewBox="0 0 20 20"><rect x="7" y="7" width="9.5" height="9.5" rx="2"/><path d="M13 7V5.5a2 2 0 0 0-2-2H5.5a2 2 0 0 0-2 2V11a2 2 0 0 0 2 2H7"/></symbol>'
    '<symbol id="i-etoile" viewBox="0 0 20 20"><path d="M10 2.75v14.5M3.72 6.38l12.56 7.24M3.72 13.62l12.56-7.24"/></symbol>'
    '<symbol id="i-attend" viewBox="0 0 20 20"><circle cx="10" cy="10" r="8.25"/><path d="M10 5.8v5"/><circle cx="10" cy="14" r="1" fill="currentColor" stroke="none"/></symbol>'
    '<symbol id="i-relire" viewBox="0 0 20 20"><circle cx="10" cy="10" r="8.25"/><path d="M10 10V4.75A5.25 5.25 0 1 1 4.75 10z" fill="currentColor" stroke="none"/></symbol>'
    '<symbol id="i-cours" viewBox="0 0 20 20"><path d="M14.6 3.15A8.25 8.25 0 1 0 18.1 11.4"/></symbol>'
    '<symbol id="i-trier" viewBox="0 0 20 20"><path d="M3.75 4.75h12.5l-4.75 5.5v4.5l-3 1.5v-6z"/></symbol>'
    '<symbol id="i-fusion" viewBox="0 0 20 20"><circle cx="6" cy="5" r="2"/><circle cx="6" cy="15" r="2"/><circle cx="14.5" cy="10" r="2"/><path d="M6 7v6M6 7c0 3 3 3 6.5 3"/></symbol>'
    '<symbol id="i-arrete" viewBox="0 0 20 20"><circle cx="10" cy="10" r="8.25"/><rect x="6.75" y="6.75" width="6.5" height="6.5" rx="1.25" fill="currentColor" stroke="none"/></symbol>'
    '<symbol id="i-resolu" viewBox="0 0 20 20"><circle cx="10" cy="10" r="8.25"/><path d="M6.5 10.3l2.4 2.4 4.6-5"/></symbol>'
    '<symbol id="i-veille" viewBox="0 0 20 20"><circle cx="10" cy="10" r="8.25" stroke-width="2.2" stroke-dasharray="0.01 6.47"/></symbol>'
    '<symbol id="i-lune" viewBox="0 0 20 20"><path d="M16.2 11.6A6.6 6.6 0 0 1 8.4 3.8a6.6 6.6 0 1 0 7.8 7.8z"/></symbol>'
    '<symbol id="i-pause" viewBox="0 0 20 20"><circle cx="10" cy="10" r="8.25"/><path d="M8 7v6M12 7v6"/></symbol>'
    '<symbol id="i-coord" viewBox="0 0 20 20"><path d="M10 2.6c4.3 0 7.4 2.8 7.4 6.6s-3.1 6.6-7.4 6.6c-.9 0-1.8-.1-2.6-.4L3.6 17l.8-3.3c-1.1-1.2-1.8-2.7-1.8-4.5 0-3.8 3.1-6.6 7.4-6.6z"/></symbol>'
    '<symbol id="i-plus" viewBox="0 0 20 20"><circle cx="10" cy="10" r="8.25"/><path d="M10 6.5v7M6.5 10h7"/></symbol>'
    '<symbol id="i-loupe" viewBox="0 0 20 20"><circle cx="8.75" cy="8.75" r="5.5"/><path d="M12.9 12.9l4.35 4.35"/></symbol>'
    '<symbol id="i-retour" viewBox="0 0 20 20"><path d="M12 4.5L6.5 10l5.5 5.5"/></symbol>'
    '<symbol id="i-chevron" viewBox="0 0 20 20"><path d="M5 7.5l5 5 5-5"/></symbol>'
    '<symbol id="i-droite" viewBox="0 0 20 20"><path d="M7.5 4.5L13 10l-5.5 5.5"/></symbol>'
    '<symbol id="i-sortie" viewBox="0 0 20 20"><path d="M7 5h8v8M15 5L5.5 14.5"/></symbol>'
    '<symbol id="i-choix" viewBox="0 0 20 20"><path d="M6 8l4-4 4 4M6 12l4 4 4-4"/></symbol>'
    '<symbol id="i-reglages" viewBox="0 0 20 20"><path d="M3 6.5h7M15.5 6.5H17M3 13.5h1.5M10 13.5h7"/><circle cx="12.75" cy="6.5" r="2.25"/><circle cx="7.25" cy="13.5" r="2.25"/></symbol>'
    '<symbol id="i-pr" viewBox="0 0 20 20"><circle cx="5" cy="4.5" r="1.9"/><circle cx="5" cy="15.5" r="1.9"/><circle cx="14.5" cy="15.5" r="1.9"/><path d="M5 6.4v7.2M14.5 13.6V9a3 3 0 0 0-3-3h-1.3M12.3 3.4L9.7 6l2.6 2.6"/></symbol>'
    '<symbol id="i-depot" viewBox="0 0 20 20"><circle cx="6" cy="4.5" r="1.9"/><circle cx="14.5" cy="11" r="1.9"/><path d="M6 6.4V17M6 14c0-2.4 2.7-3 6.6-3"/></symbol>'
    '<symbol id="i-dossier" viewBox="0 0 20 20"><path d="M2.5 6A1.5 1.5 0 0 1 4 4.5h3.5l1.8 2H16A1.5 1.5 0 0 1 17.5 8v6.5A1.5 1.5 0 0 1 16 16H4a1.5 1.5 0 0 1-1.5-1.5z"/></symbol>'
    '<symbol id="i-note" viewBox="0 0 20 20"><path d="M4 5.5A2.5 2.5 0 0 1 6.5 3h7A2.5 2.5 0 0 1 16 5.5v6L11 17H6.5A2.5 2.5 0 0 1 4 14.5z"/><path d="M16 11.5h-3a2 2 0 0 0-2 2V17"/></symbol>'
    '<symbol id="i-memoire" viewBox="0 0 20 20"><rect x="4.5" y="2.5" width="11" height="15" rx="2"/><path d="M8 2.5v15M11 7h2M11 10.5h2"/></symbol>'
    '<symbol id="i-doc" viewBox="0 0 20 20"><path d="M5.5 2.5h6L15 6v10a1.5 1.5 0 0 1-1.5 1.5h-8A1.5 1.5 0 0 1 4 16V4a1.5 1.5 0 0 1 1.5-1.5z"/><path d="M11.5 2.5V6H15"/></symbol>'
    '<symbol id="i-envoi" viewBox="0 0 20 20"><path d="M10 15.5v-11M5.5 9L10 4.5 14.5 9"/></symbol>'
    '<symbol id="i-cloche" viewBox="0 0 20 20"><path d="M5.25 13.75V9a4.75 4.75 0 0 1 9.5 0v4.75l1.5 1.75H3.75z"/><path d="M8.25 17.25a2 2 0 0 0 3.5 0"/></symbol><symbol id="i-corbeille" viewBox="0 0 20 20"><path d="M3.75 5.75h12.5"/><path d="M8 5.5V3.75h4V5.5"/><path d="M5.25 5.75l.75 10.5h8l.75-10.5"/><path d="M8.5 9v4.25M11.5 9v4.25"/></symbol>'
    '<symbol id="i-joindre" viewBox="0 0 20 20"><path d="M10 4.5v11M4.5 10h11"/></symbol>'
    '<symbol id="i-micro" viewBox="0 0 20 20"><rect x="7.4" y="2.6" width="5.2" height="9" rx="2.6"/>'
    '<path d="M4.6 9.4a5.4 5.4 0 0 0 10.8 0M10 14.8v2.6"/></symbol>'
    '<symbol id="i-carre" viewBox="0 0 20 20"><rect x="6" y="6" width="8" height="8" rx="1.6" fill="currentColor"/></symbol>'
    '<symbol id="i-horloge" viewBox="0 0 20 20"><circle cx="10" cy="10" r="8.25"/><path d="M10 5.8V10l2.7 1.8"/></symbol>'
    '<symbol id="i-langue" viewBox="0 0 20 20"><circle cx="10" cy="10" r="8.25"/><path d="M1.75 10h16.5"/>'
    '<path d="M10 1.75c2.2 2.3 3.3 5 3.3 8.25s-1.1 5.95-3.3 8.25c-2.2-2.3-3.3-5-3.3-8.25S7.8 4.05 10 1.75z"/></symbol>'
    '<symbol id="i-enfants" viewBox="0 0 20 20"><circle cx="10" cy="4.5" r="1.9"/><circle cx="4.5" cy="15.5" r="1.9"/><circle cx="15.5" cy="15.5" r="1.9"/><path d="M10 6.4V10M4.5 13.6V12a2 2 0 0 1 2-2h7a2 2 0 0 1 2 2v1.6"/></symbol>'
    '<symbol id="i-ultra" viewBox="0 0 20 20"><path d="M10 3l7 3.5-7 3.5-7-3.5z"/><path d="M3 10l7 3.5 7-3.5M3 13.5l7 3.5 7-3.5"/></symbol>'
    '<symbol id="i-stats" viewBox="0 0 20 20"><path d="M4.5 16.5V10M10 16.5V3.5M15.5 16.5v-9"/></symbol>'
    '<symbol id="i-accueil" viewBox="0 0 20 20"><path d="M3.75 8.6 10 3.6l6.25 5v7.65h-4.3v-4.6h-3.9v4.6h-4.3z"/></symbol>'
    '<symbol id="i-garde" viewBox="0 0 20 20"><path d="M10 2.5l6 2.2v4.6c0 3.7-2.4 6.7-6 8.2-3.6-1.5-6-4.5-6-8.2V4.7z"/><path d="M7.3 10l1.9 1.9 3.5-3.8"/></symbol>'
    '</svg>'
)


def ic(name, cls=""):
    return '<svg class="ic%s" aria-hidden="true"><use href="#i-%s"/></svg>' % ((" " + cls) if cls else "", name)


def sign(kind):
    return ic(*SIGNS.get(kind, SIGNS["idle"]))


def ring(pct, cls):
    """Signe d'un compte : la part de sa limite déjà consommée."""
    return ('<svg class="ic %s" viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="8.25" stroke="var(--filet)"/>'
            '<circle cx="10" cy="10" r="8.25" pathLength="100" stroke-dasharray="%d 100" transform="rotate(-90 10 10)"/></svg>'
            % (cls, max(0, min(100, round(pct)))))


# ---------------------------------------------------------------------------
# Petits outils de texte
# ---------------------------------------------------------------------------
def parse_time(value):
    """Instant (secondes) à partir d'une date ISO ou d'un nombre ; None si illisible."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return datetime.datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except (ValueError, TypeError):
        return None


def clock(ts):
    d = datetime.datetime.fromtimestamp(ts)
    return i18n.clock(d.hour, d.minute)


def day_time(ts, comma=False):
    """« samedi 12 décembre à 9 h 04 » / « Saturday, December 12 at 9:04 » ; comma : « …, 9 h 04 »."""
    date = i18n.date_text(ts, weekday=True)
    return (_("%s, %s") if comma else _("%s at %s")) % (date, clock(ts))


def nb(text):
    """Texte court dont les espaces ne doivent pas se couper (« 42 min », « 37 % », « 9 h 21 »)."""
    return e(str(text)).replace(" ", "&nbsp;")


def glue(text):
    """Échappe un texte et colle les unités à leur nombre."""
    return re.sub(r"(\d) (%|h|min|k|M|j|d)(?!\w)", r"\1&nbsp;\2", e(str(text)))


def short(n):
    if n >= 1000000:
        return "%s M" % i18n.decimal(n / 1000000.0)
    if n >= 1000:
        return "%d k" % round(n / 1000.0)
    return str(n)


def since(seconds):
    """Âge court : « 26 min », « 8 h », « 6 j » / « 6 d »."""
    minutes = int(max(0, seconds) // 60)
    if minutes < 1:
        return _("just now")
    if minutes < 60:
        return "%d min" % minutes
    hours = minutes // 60
    if hours < 24:
        return "%d h" % hours
    return "%d %s" % (hours // 24, i18n.day_unit())


def plural(n, one, many):
    """« 3 tasks » : one et many en anglais, traduits ; seul 1 est au singulier."""
    return "%d %s" % (n, i18n.form(n, one, many))


def plural0(n, one, many):
    """Comme stats._plural : en français, 0 et 1 au singulier (« 0 PR fusionnée ») ; en anglais, seul 1."""
    return "%d %s" % (n, i18n.form(n, one, many, zero_one=True))


# ---------------------------------------------------------------------------
# Texte des messages : un rendu Markdown réduit, sans jamais laisser passer de HTML
# ---------------------------------------------------------------------------
# Guillemets droits aussi : ui.py lit le texte échappé (&quot;), front.py le texte brut (").
SECTION_CITED = re.compile(r'(?:,| ) ?section (?:« *|“|&quot;|")#* *((?:[^»”&"]|&(?!quot;))*?) *(?:»|”|&quot;|")')  # i18n-ok : lit le français et l'anglais écrits par les sessions (« section « Titre » », section “Title”, section "Title")
EXTERNAL_LINK = re.compile(r"\[([^\[\]]+)\]\((https?://[^\s)]+)\)")  # [^[\]] : linéaire sur « [a[a[a… »


def _marks(s):
    """Gras, italique et code d'un texte déjà échappé."""
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)
    return re.sub(r"(?<![*\w])\*([^*\n]+)\*(?![*\w])", r"<i>\1</i>", s)


def inline(s, links=None):
    """links : {texte d'un passage `code` : adresse} ; un passage cité devient un lien (voir cited_links de front.py)."""
    s = e(s)
    if links:
        return _inline_linked(s, links)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"(?<![*\w])\*([^*\n]+)\*(?![*\w])", r"<i>\1</i>", s)
    s = EXTERNAL_LINK.sub(lambda m: '<a href="%s" target="_blank" rel="noopener noreferrer">%s</a>' % (m.group(2), m.group(1)), s)
    return s


def _inline_linked(s, links):
    """inline sur un texte échappé, avec des liens sur les passages cités. Un lien externe est mis de côté d'abord :
    rien ne s'imbrique dans lui, et son adresse ne peut pas casser l'attribut."""
    s = s.replace("\x00", "")
    kept = []

    def keep(html_text):
        kept.append(html_text)
        return "\x00%d\x00" % (len(kept) - 1)
    s = EXTERNAL_LINK.sub(lambda m: keep('<a href="%s" target="_blank" rel="noopener noreferrer">%s</a>'
                                         % (m.group(2), _marks(m.group(1)))), s)
    keys = dict((e(k), v) for k, v in links.items())

    def cited(m):
        target = keys.get(m.group(1))
        if target is None:
            return m.group(0)
        tail = SECTION_CITED.match(s, m.end())
        if tail and tail.group(1).strip() and "\x00" not in tail.group(1):  # pas une section qui contient un lien
            target += "&s=" + urllib.parse.quote(html.unescape(tail.group(1)).strip(), safe="")
        return keep('<a href="%s"><code>%s</code></a>' % (e(target), m.group(1)))
    s = _marks(re.sub(r"`([^`]+)`", cited, s))
    return re.sub(r"\x00(\d+)\x00", lambda m: kept[int(m.group(1))], s)


def plain_title(html_text):
    """Le texte d'un titre tel qu'il s'affiche : son rendu (inline) sans les balises, non échappé."""
    return " ".join(html.unescape(re.sub(r"<[^>]*>", "", html_text)).split())


def markdown(text, links=None, toc=None):
    """toc : une liste que le rendu remplit de (niveau, texte du titre, id) et dont chaque titre reçoit son id (t-1, t-2...)."""
    lines = str(text).replace("\r", "").split("\n")
    out, para, i = [], [], 0

    def flush():
        if para:
            out.append("<p>%s</p>" % "<br>".join(inline(x, links) for x in para))
            del para[:]

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if stripped.startswith("```"):
            flush()
            block = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                block.append(lines[i])
                i += 1
            out.append("<pre><code>%s</code></pre>" % e("\n".join(block)))
            i += 1
            continue
        if not stripped:
            flush()
            i += 1
            continue
        m = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if m:
            flush()
            tag = 3 if len(m.group(1)) <= 2 else 4
            ident = ""
            if toc is not None:
                ident = ' id="t-%d"' % (len(toc) + 1)
            shown = inline(m.group(2), links)
            if toc is not None:
                toc.append((len(m.group(1)), plain_title(shown), ident[5:-1]))
            out.append("<h%d%s>%s</h%d>" % (tag, ident, shown, tag))
            i += 1
            continue
        if re.match(r"^([-*]|\d+[.)])\s+", stripped):
            flush()
            ordered = bool(re.match(r"^\d", stripped))
            items = []
            while i < len(lines) and (re.match(r"^\s*([-*]|\d+[.)])\s+", lines[i]) or
                                      (lines[i].startswith("  ") and lines[i].strip() and items)):
                mm = re.match(r"^\s*(?:[-*]|\d+[.)])\s+(.*)$", lines[i])
                if mm:
                    items.append(mm.group(1))
                else:
                    items[-1] += " " + lines[i].strip()
                i += 1
            tag = "ol" if ordered else "ul"
            out.append("<%s>%s</%s>" % (tag, "".join("<li>%s</li>" % inline(x, links) for x in items), tag))
            continue
        if stripped.startswith("|") and stripped.endswith("|"):
            flush()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.match(r"^:?-{2,}:?$", c) for c in cells):
                    rows.append(cells)
                i += 1
            body = ""
            for n, cells in enumerate(rows):
                tag = "th" if n == 0 else "td"
                body += "<tr>%s</tr>" % "".join("<%s>%s</%s>" % (tag, inline(c, links), tag) for c in cells)
            out.append("<table>%s</table>" % body)
            continue
        if stripped.startswith(">"):
            flush()
            quote = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote.append(lines[i].strip().lstrip(">").strip())
                i += 1
            out.append("<blockquote>%s</blockquote>" % "<br>".join(inline(x, links) for x in quote))
            continue
        para.append(stripped)
        i += 1
    flush()
    return "".join(out)


# ---------------------------------------------------------------------------
# Cadre des pages, barre globale, jauge
# ---------------------------------------------------------------------------
def week_elapsed(resets, now):
    """Part de la semaine déjà écoulée (0 à 1) ; None si on ne sait pas."""
    end = parse_time(resets)
    if end is None:
        return None
    left = end - now
    if left <= 0 or left > 7 * 86400:
        return None
    return 1 - left / (7 * 86400.0)


def ahead(pct, elapsed):
    """La consommation est-elle en avance sur le rythme de la semaine ?"""
    return elapsed is not None and elapsed > 0.03 and pct < 100 and pct > elapsed * 100 + 3


def level(pct, elapsed):
    if pct >= 90:
        return "c-rouge"
    return "c-ambre" if ahead(pct, elapsed) else "c-calme"


def gauge_bar(pct, elapsed, big=False):
    u = max(0, min(100, round(pct)))
    t = round(elapsed * 100) if elapsed is not None else 100
    cls = "jauge" + ("" if elapsed is not None else " sans-repere") + (" chaud" if pct >= 90 else "")
    label = _("%s of the weekly limit used") % i18n.percent(u)
    flag = ""
    if elapsed is not None:
        label += _(", %s of the week elapsed") % i18n.percent(t)
        if big:
            cls += " jauge-grande" + (" vers-gauche" if t > 55 else "")
            flag = '<span class="jauge-drapeau">%s</span>' % nb(_("%s of the week elapsed") % i18n.percent(t))
    return ('<span class="%s" style="--u:%d;--t:%d" role="img" aria-label="%s"><span class="jauge-piste">'
            '<span class="jauge-fait"></span><span class="jauge-avance"></span></span><span class="jauge-repere"></span>%s</span>'
            % (cls, u, t, e(label), flag))


def week_limit(glob, now):
    """La limite de la semaine du compte actif, en lien vers les comptes : la barre du haut et la colonne de gauche."""
    account = glob.get("account")
    if account is None:
        said = (_("No account registered") if not glob.get("accounts") else
                _("Active account outside claude-swap") if glob.get("unmanaged") else _("Active account not recognized"))
        return '<a class="barre-limite seul" href="/#comptes"><span class="barre-qui">%s</span></a>' % said
    if account.get("weekPct") is None:
        return ('<a class="barre-limite seul" href="/#comptes"><span class="barre-qui">%s</span></a>'
                % e(_("%s, no measurement") % str(account.get("label") or "")))
    return ('<a class="barre-limite" href="/#comptes" title="%s">'
            '<span class="barre-pct">%s</span><span class="barre-qui">%s</span>%s</a>'
            % (_("Weekly limit of the active account"), nb(i18n.percent(round(account["weekPct"]))), e(str(account.get("label") or "")),
               gauge_bar(account["weekPct"], week_elapsed(account.get("weekResetsAt"), now))))


def waiting_link(waiting):
    """Ce qui attend une réponse, dans la barre du haut d'un téléphone ; rien quand rien n'attend."""
    return '<a class="barre-attente" href="/">%s</a>' % (_("%d to deal with") % waiting) if waiting else ""


def side_mark(kind, waiting, who):
    """Ce que montre un lien de la colonne de gauche : (son signe, son nombre, son état). L'état change dès que ce qui
    attend change : c'est lui que la page compare. kind : le signe d'un projet, None pour l'accueil."""
    count = '<span class="cote-nombre" title="%s">%d</span>' % (e(_("%s to deal with") % plural(waiting, "thing", "things")), waiting) if waiting else ""
    state = "%d-%s-%08x" % (waiting, kind or "", zlib.crc32(json.dumps(who, ensure_ascii=False).encode("utf-8")))
    return ic("accueil") if kind is None else sign(kind), count, state


def side_marks(glob):
    """side_mark de l'accueil et de chaque projet, par adresse."""
    rows = glob.get("projects") or []
    out = {"/": side_mark(None, glob.get("waiting", 0), [[p.get("slug"), p.get("who")] for p in rows])}
    for p in rows:
        out["/p/%s/" % p.get("slug", "")] = side_mark(worst_kind(p.get("counts") or {}, p.get("coordinator")), p.get("waiting", 0), p.get("who"))
    return out


def waiting_marks(glob):
    """Ce qu'une page déjà ouverte relit pour rester à jour : la barre du haut et les liens de la colonne de gauche."""
    return {"barre": waiting_link(glob.get("waiting", 0)),
            "liens": {href: {"signe": s, "nombre": n, "etat": state} for href, (s, n, state) in side_marks(glob).items()}}


def topbar(glob, now):
    """Infos globales : limite de la semaine du compte actif, et ce qui attend une réponse (sur un téléphone ; sur un
    grand écran, la colonne de gauche les reprend)."""
    if glob is None:
        return ""
    need = waiting_link(glob.get("waiting", 0))
    return '<header class="barre"><div class="barre-dedans"><a class="barre-nom" href="/">Helie</a>%s%s</div></header>' % (week_limit(glob, now), need)


def sidebar(glob, now):
    """Sur un grand écran, la colonne de gauche, toujours là : l'accueil et ce qui t'y attend, les statistiques, chaque
    projet avec le signe de son état le plus pressant, et en bas la limite de la semaine. Le script allume l'endroit
    où l'on est (data-ici : le début de son adresse). Sur un téléphone, elle reste cachée : la barre du haut suffit."""
    if glob is None:
        return ""
    marks = side_marks(glob)

    def link(href, label, mark, nom=None):
        sign_html, count, state = mark
        return ('<li%s><a class="cote-lien" href="%s" data-ici="%s"%s>%s<span class="cote-mot">%s</span>%s</a></li>'
                % ("" if nom is None else ' data-nom="%s"' % e(plain(nom)), e(href), e(href),
                   ' data-etat="%s"' % e(state) if state else "", sign_html, e(label), count))
    head = [link("/", _("Home"), marks["/"]),
            link("/statistiques", _("Statistics"), (ic("stats"), "", ""))]  # i18n-ok : adresse
    rows = [link("/p/%s/" % p.get("slug", ""), p.get("slug", ""), marks["/p/%s/" % p.get("slug", "")], nom=p.get("slug", ""))
            for p in sorted(glob.get("projects") or [], key=lambda p: str(p.get("slug", "")).lower())]  # un ordre qui ne bouge pas
    # La recherche de projets, dès qu'il y en a plusieurs : elle filtre la liste de la colonne à la frappe (et, sur
    # l'accueil, celle de la page, dont elle prend la place). Sans script, elle mène à l'accueil filtré (/?q=).
    search = ('<form class="cote-cherche" method="get" action="/" role="search"><label class="cote-cherche-champ">%s'
              '<input type="search" id="cote-q" name="q" placeholder="%s" aria-label="%s" '
              'aria-controls="cote-liste-projets" autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false" '
              'enterkeyhint="go" maxlength="80"><kbd class="cote-touche" aria-hidden="true" title="%s">/</kbd></label></form>'
              % (ic("loupe"), _("Find a project"), _("Find a project"), _("Key /")) if len(rows) > 1 else "")
    # L'icône du site en fond d'un span, pas en <img> : une page qui montre un fichier n'a pas d'autre image que lui.
    return ('<nav class="cote" aria-label="%s"><a class="cote-nom" href="/"><span class="cote-logo" aria-hidden="true" '
            'style="background-image:url(%s)"></span><span class="cote-nom-mot">%s</span></a>%s<div class="cote-defile">'
            '<ul class="cote-liste">%s</ul>%s</div><div class="cote-pied">%s</div></nav>'
            % (_("Navigation"), ICON_URL, NAME, search, "".join(head),
               '<h2 class="cote-titre" id="cote-projets">%s</h2><ul class="cote-liste" id="cote-liste-projets" '
               'aria-labelledby="cote-projets">%s<li class="cote-vide" id="cote-vide" hidden>%s</li></ul>'
               % (_("Projects"), "".join(rows), _("No project has that name.")) if rows else "", week_limit(glob, now)))


# Le nom du site, tel qu'il s'affiche sous son icône, dans le bandeau et en tête des notifications. Helie : un
# coordinateur au centre, et les enfants qu'il met en orbite. L'icône dit la même chose, l'enfant en ambre est
# celui qui t'attend (elle se redessine avec design/outils/icone.py).
NAME = "Helie"

# Le site s'installe sur l'écran d'accueil du téléphone (c'est ce qui autorise ses notifications sur un iPhone) :
# son icône, sa fiche d'application et le petit programme qui reçoit les notifications.
ICON_PNG = (
    "iVBORw0KGgoAAAANSUhEUgAAAgAAAAIACAIAAAB7GkOtAABc5ElEQVR42u29d3Rc53nn/946d+5UYAaVAAg2sHdSVDNVSIoqlmVLsi1ZcbKOc9"  # i18n-ok : image PNG en base64
    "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")
# L'adresse de l'icône change avec son dessin : un téléphone qui a gardé l'ancienne en mémoire prend bien la nouvelle.
ICON_URL = "/icone-%s.png" % hashlib.sha256(ICON_PNG.encode("ascii")).hexdigest()[:8]
def manifest():
    """Le manifeste de l'application installable, dans la langue du moment."""
    return json.dumps({"id": "/", "name": NAME, "short_name": NAME, "lang": i18n.lang(), "start_url": "/", "scope": "/",
                       "display": "standalone", "background_color": "#000000",
                       "icons": [{"src": ICON_URL, "sizes": "512x512", "type": "image/png", "purpose": "any"}]})
# Il ne garde aucune page en réserve : il affiche la notification reçue et, au toucher, ouvre la page qu'elle désigne.
WORKER = """
self.addEventListener('install', function () { self.skipWaiting(); });
self.addEventListener('activate', function (e) { e.waitUntil(self.clients.claim()); });
self.addEventListener('push', function (e) {
  var d = {};
  try { d = e.data ? e.data.json() : {}; } catch (x) {}
  e.waitUntil(self.registration.showNotification(d.title || 'Helie', {
    body: d.body || "Quelque chose t'attend.", tag: d.tag || 'suivi', data: { url: d.url || '/' } }));  // i18n-ok : texte de secours du service worker, servi tel quel par front.py (ui.WORKER) ; le front envoie toujours un corps
});
self.addEventListener('notificationclick', function (e) {
  e.notification.close();
  var url = (e.notification.data && e.notification.data.url) || '/';
  // L'app est peut-être déjà ouverte sur une autre page : on l'amène sur celle de la notification. Tous les
  // navigateurs ne savent pas la diriger d'ici ; sinon on le demande à la page elle-même, qui s'y rend.
  e.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(function (list) {
    var c = list[0];
    if (!c) return self.clients.openWindow(url);
    var go = function (w) {
      if (w.navigate) return w.navigate(url).catch(function () { w.postMessage({ go: url }); });
      w.postMessage({ go: url });
    };
    if (!c.focus) return go(c);
    return c.focus().then(function (w) { return go(w || c); }, function () { return self.clients.openWindow(url); });
  }));
});
"""

# Le style est le même sur toutes les pages, et c'est lui qui pèse : il est servi à part, sous une adresse qui
# change avec son contenu, et le navigateur le garde. Une page ne transporte plus que son contenu, ce qui compte
# sur un téléphone, où c'est le réseau qui fait attendre. Le script, plus petit, reste dans la page.
ASSETS = {"app.css": ("text/css; charset=utf-8", CSS)}
ASSET_TAG = hashlib.sha256(CSS.encode("utf-8")).hexdigest()[:12]

# Sur un réseau lent, le navigateur affiche la page pendant qu'elle arrive, donc avant le script placé à sa fin.
# Ce qui doit être en place dès le premier affichage ne peut pas attendre ce script :
# - la rangée d'onglets est amenée sur l'onglet courant par ce petit script, placé juste après elle ;
# - une conversation reste invisible tant qu'elle n'est pas placée sur son dernier message (style .parle).
TABS_SCRIPT = ("<script>(function(){var n=document.querySelector('.onglets'),t=n&&n.querySelector('[aria-current]');"
               "if(t)n.scrollLeft=t.offsetLeft-n.offsetLeft-(n.clientWidth-t.clientWidth)/2})()</script>")


# L'écran d'ouverture ne se montre que dans l'app installée sur l'écran d'accueil, et une fois par lancement : le
# téléphone vide ce que l'app retient pour sa session quand il la relance pour de bon. Le script est dans l'en-tête,
# donc exécuté avant que la page s'affiche : rien ne clignote. C'est le script de la page qui retire l'écran à la fin
# de l'animation ; le délai d'ici n'est qu'un secours, s'il n'a pas pu.
# Sur iPhone, la barre d'état d'une app de l'écran d'accueil prend la couleur du fond de la page (les iOS récents) ou de
# theme-color (les plus anciens), claires en mode clair : au-dessus du fond sombre de l'ouverture, elle faisait un
# bandeau blanc. Les deux passent au sombre le temps de l'ouverture (classe o-sombre, voir .o-sol), et reprennent leur
# couleur quand la page apparaît (helieTeinte, appelée par le script de la page, ou au plus tard avec le filet).
OPENING_HEAD = ("<script>try{var h=document.documentElement,m=window.matchMedia;"
                "if((navigator.standalone===true||(m&&m('(display-mode: standalone)').matches))&&!sessionStorage.getItem('helie:ouvert')){"
                "sessionStorage.setItem('helie:ouvert','1');h.classList.add('ouverture','o-sombre');"
                "var t=document.querySelectorAll('meta[name=theme-color]');"
                "for(var i=0;i<t.length;i++){t[i].setAttribute('data-teinte',t[i].content);t[i].content='#000000'}"
                "window.helieTeinte=function(){h.classList.remove('o-sombre');for(var i=0;i<t.length;i++)t[i].content=t[i].getAttribute('data-teinte')};"
                "setTimeout(function(){h.classList.remove('ouverture');window.helieTeinte()},5200)}}catch(e){}</script>")
OPENING_BODY = ('<div class="ouverture-ecran" aria-hidden="true">'
                '<div class="o-sol"></div><div class="o-fond"><i class="o-ciel loin"></i><i class="o-ciel pres"></i></div>'
                '<div class="o-scene"><i class="o-halo"></i><svg viewBox="0 0 200 200">'
                '<defs><linearGradient id="o-queue" gradientUnits="userSpaceOnUse" x1="64" y1="49" x2="144" y2="56">'
                '<stop offset="0" stop-color="#d09a2c" stop-opacity="0"/><stop offset="1" stop-color="#d09a2c" stop-opacity=".85"/>'
                '</linearGradient></defs>'
                '<circle class="o-loin" cx="100" cy="100" r="92"/><circle class="o-onde" cx="100" cy="100" r="22"/>'
                '<circle class="o-anneau" cx="100" cy="100" r="62"/><circle class="o-centre" cx="100" cy="100" r="22"/>'
                '<g class="o-tour o-grain"><circle cx="100" cy="8" r="2.6" fill="#8d8a82"/></g>'
                '<g class="o-tour o-or"><path class="o-queue" d="M64.44 49.21A62 62 0 0 1 143.84 56.16"/>'
                '<circle cx="143.8" cy="56.2" r="9" fill="#d09a2c"/></g><circle class="o-ping" cx="143.8" cy="56.2" r="9"/>'
                '<g class="o-tour o-petit"><circle cx="56.2" cy="143.8" r="5" fill="#f4f0e6"/></g></svg></div>'
                '<div class="o-nom"><span class="o-cale"><span class="o-mot">%s</span></span></div>'
                '</div>') % "".join("<i>%s</i>" % c for c in NAME)  # une lettre par <i> : elles entrent l'une après l'autre


# Les textes du script : chaque tx('…') de SCRIPT. Leur traduction part avec chaque page (voir js_catalog).
JS_TEXTS = sorted(set(m.group(2) for m in re.finditer(r"""\btx\((['"])((?:(?!\1)[^\\\n])*)\1\)""", SCRIPT)))


def js_catalog():
    """Les traductions des textes du script, en JSON prêt pour une balise <script> ; {} en anglais."""
    pairs = {k: _(k) for k in JS_TEXTS} if i18n.lang() != i18n.SOURCE else {}  # i18n-ok : les clés viennent de tx() dans SCRIPT
    return json.dumps({k: v for k, v in pairs.items() if v != k}, ensure_ascii=False).replace("</", "<\\/")


def page(title, body, glob=None, refresh=0, script=False, now=None, talk=False, layout=""):
    """Une page complète. Le script est commun à toutes les pages (« script » est gardé pour les appels existants).
    layout : la mise en page sur grand écran (accueil, projet, stats ou large) ; sans elle, une colonne de lecture."""
    now = now or time.time()
    # Une page qui se tient à jour est rechargée par le script, qui s'en abstient pendant qu'on écrit dans un champ
    # (la recherche de l'accueil) ; sans script, le navigateur s'en charge.
    meta = '<noscript><meta http-equiv="refresh" content="%d"></noscript>' % refresh if refresh else ""
    mark = ' data-recharge="%d"' % refresh if refresh else ""
    # Le titre de la page et ses onglets restent en haut de l'écran pendant qu'on fait défiler.
    top = re.match(r'\s*<div class="entete">.*?</div><!--/entete-->\s*(?:<nav class="onglets".*?</nav>)?', body, re.S)
    if top:
        block = top.group(0).strip()
        body = ('<div class="tete"><div class="tete-dedans">%s</div></div>%s<div class="tete-cale" aria-hidden="true" inert>%s</div>%s'
                % (block, TABS_SCRIPT if "<nav" in block else "", block, body[top.end():]))
    return ('<!doctype html><html lang="%s"><head><meta charset="utf-8">%s'
            '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">'
            '<meta name="color-scheme" content="light dark">'
            '<meta name="theme-color" content="#faf9f5" media="(prefers-color-scheme: light)">'
            '<meta name="theme-color" content="#000000" media="(prefers-color-scheme: dark)">'
            '<link rel="manifest" href="/manifest.webmanifest"><link rel="apple-touch-icon" href="%s">'
            '<meta name="apple-mobile-web-app-title" content="Helie">%s'
            '<title>%s</title><link rel="stylesheet" href="/assets/%s/app.css"></head><body%s%s>%s%s%s%s<main class="page%s%s">%s</main>'
            '<script>var HELIE_T=%s;%s</script></body></html>'
            % (i18n.lang(), meta, ICON_URL, OPENING_HEAD, e(title), ASSET_TAG, ' class="avec-cote"' if glob is not None else "", mark, OPENING_BODY,
               SPRITE, sidebar(glob, now), topbar(glob, now), " parle" if talk else "", " " + layout if layout else "", body,
               js_catalog(), SCRIPT))


def header(back, back_label, title, right=""):
    """Bouton rond de retour, titre centré, bouton rond d'action s'il y en a un."""
    return ('<div class="entete"><a class="rond" href="%s" aria-label="%s">%s</a><h1>%s</h1>%s</div><!--/entete-->'
            % (e(back), e(back_label), ic("retour"), e(title), right))


def settings_button(slug):
    return '<a class="rond" href="/p/%s/reglages" aria-label="%s">%s</a>' % (e(slug), _("Project settings"), ic("reglages"))


def notice(kind, title_html, text_html="", action_html=""):
    """Une information ou une alerte, au même gabarit que le reste. kind : ok, bad, pause, run (en cours), ou autre (attention)."""
    name, cls = {"ok": ("resolu", "c-vert"), "bad": ("attend", "c-rouge"), "pause": ("pause", "c-ambre"),  # i18n-ok : nom de dessin (sprite)
                 "run": ("cours", "c-calme tourne"), "after": ("fusion", "c-discret"),
                 "relay": ("coord", "c-calme")}.get(kind, ("attend", "c-ambre"))  # i18n-ok : nom de dessin (sprite)
    genre = kind if kind in ("ok", "bad", "pause", "run", "relay", "after") else "autre"
    return ('<li class="ligne%s" role="status" data-genre="%s">%s<div class="ligne-titre large">%s</div>%s%s</li>'
            % (" coude coude-action" if action_html else "", genre, ic(name, cls), title_html,
               '<div class="ligne-statut libre">%s</div>' % text_html if text_html else "",
               '<div class="ligne-suite">%s</div>' % action_html if action_html else ""))


def annonce(kind, title_html, text_html="", action_html=""):
    """Une annonce dans son panneau, teinté selon son genre : ok vert, bad rouge, pause et le reste ambre, run neutre."""
    tint = kind if kind in ("ok", "bad", "pause", "run", "relay", "after") else "autre"
    return '<ul class="panneau annonce a-%s">%s</ul>' % (tint, notice(kind, title_html, text_html, action_html))


def bullet_list(lines):
    return "<ul>%s</ul>" % "".join("<li>%s</li>" % glue(x) for x in lines) if lines else ""


# ---------------------------------------------------------------------------
# Accueil
# ---------------------------------------------------------------------------
def headline(counts, coordinators=0, broken=0, more=0):
    """La phrase en tête de l'accueil. coordinators : combien de coordinateurs t'attendent ; broken : combien d'entre eux
    se sont arrêtés sur une erreur ; more : ce qui t'attend d'autre (un compte à reconnecter, la demande d'une session)."""
    waiting = counts.get("En attente de toi", 0)  # i18n-ok : groupe d'overview.json
    if more:
        n = waiting + coordinators + more
        return _("1 thing is waiting for you.") if n == 1 else _("%d things are waiting for you.") % n
    if coordinators and waiting:
        return _("%d sessions are waiting for your reply.") % (waiting + coordinators)
    if broken and broken == coordinators:
        return _("1 coordinator stopped on an error.") if broken == 1 else _("%d coordinators stopped on an error.") % broken
    if coordinators:
        return (_("1 coordinator is waiting for your reply.") if coordinators == 1
                else _("%d coordinators are waiting for your reply.") % coordinators)
    review = counts.get("Prêt pour relecture", 0)  # i18n-ok : groupe d'overview.json
    running = counts.get("En cours", 0)  # i18n-ok : groupe d'overview.json
    if waiting:
        return _("1 child is waiting for your reply.") if waiting == 1 else _("%d children are waiting for your reply.") % waiting
    if review:
        return _("1 PR is ready for your review.") if review == 1 else _("%d PRs are ready for your review.") % review
    if running:
        return (_("Nothing is waiting for you, 1 child is working.") if running == 1
                else _("Nothing is waiting for you, %d children are working.") % running)
    return _("Nothing is waiting for you.")


def home_title(rows, expired):
    """Le titre de l'accueil, en HTML. rows : [{counts, coordinator, others}], un par projet ; expired : le compte actif
    est à reconnecter."""
    total = {}
    for r in rows:
        for group, n in (r.get("counts") or {}).items():
            total[group] = total.get(group, 0) + n
    stuck = [r["coordinator"] for r in rows if r.get("coordinator")]
    others = sum(len(r.get("others") or ()) for r in rows)  # des sessions que le suivi n'a pas encore vues
    said = headline(total, len(stuck), stuck.count("failed"), others + bool(expired))
    if expired and stuck.count("failed") == len(stuck) and not others and not total.get("En attente de toi"):  # i18n-ok : groupe d'overview.json
        said = _("The active account must be signed in again.")
    return re.sub(r"(\d) ", "\\1&nbsp;", e(said))  # « 4 enfants » ne se coupe pas : le titre passe à la ligne après la virgule


def counts_sentence(counts):
    """Le décompte d'un projet, ce qui t'attend en tête et en couleur."""
    words = {  # clés : groupes d'overview.json ; valeurs : le mot au singulier, au pluriel (traduits à l'usage)
        "En attente de toi": (N_("waiting on you"), N_("waiting on you")),  # i18n-ok : clé
        "Prêt pour relecture": (N_("ready for review"), N_("ready for review")),  # i18n-ok : clé
        "En cours": (N_("running"), N_("running")),  # i18n-ok : clé
        "En cours de fusion": (N_("merging"), N_("merging")),  # i18n-ok : clé
        "Attend une autre PR": (N_("waiting for another PR"), N_("waiting for another PR")),  # i18n-ok : clé
        "Chez le coordinateur": (N_("with the coordinator"), N_("with the coordinator")),  # i18n-ok : clé
        "En pause": (N_("paused"), N_("paused")),  # i18n-ok : clé
        "Arrêté": (N_("stopped"), N_("stopped")),  # i18n-ok : clé
        "Inactif": (N_("inactive"), N_("inactive")),  # i18n-ok : clé
        "Pas encore lancé": (N_("not started yet"), N_("not started yet")),  # i18n-ok : clé
        "Résolu": (N_("resolved"), N_("resolved")),  # i18n-ok : clé
    }
    parts = []
    for group, _kind in GROUPS:
        if counts.get(group):
            n = counts[group]
            one, many = words[group]
            word = _(one) if n == 1 else p_("plural", many)  # i18n-ok : vient de N_()
            text = e("%d %s" % (n, word))
            parts.append('<span class="c-ambre">%s</span>' % text if group == "En attente de toi" else text)  # i18n-ok : groupe
    return ", ".join(parts) if parts else _("No children yet")


def worst_kind(counts, coordinator=""):
    """Le signe de l'état le plus pressant d'un projet. coordinator : ce que son coordinateur attend de toi, ou ""."""
    if coordinator:
        return "wait"
    for group, kind in GROUPS:
        if counts.get(group):
            return kind
    return "idle"


def relogin_form(a, token):
    """Renouveler la connexion d'un compte enregistré : lance la connexion de Claude Code pour ce compte."""
    return ('<form method="post" action="/accounts/login/start"><input type="hidden" name="token" value="%s">'
            '<input type="hidden" name="compte" value="%d"><button class="bouton plein" type="submit">%s</button></form>'
            % (e(token), int(a["number"]), _("Sign in again")))


def launch_line(launch):
    """Le fait « Lancements » du compte actif, pour la liste en deux colonnes : « encore 3 enfants », puis le seuil et
    son mode. Sans lancement possible, la valeur prend le ton d'alerte : ambre si un autre compte prend le relais,
    rouge sinon. Rien quand la donnée manque ou ne se lit pas."""
    try:
        if launch.get("auto_switch") is True:
            return ('<dt>%s</dt><dd>%s<span class="fait-plus">%s</span></dd>'
                    % (_("Launches"), glue(_("no usage limit")), glue(_("automatic account switch"))))
        n, top = launch.get("can_launch"), launch.get("threshold")
        if isinstance(n, bool) or not isinstance(n, int) or not isinstance(top, (int, float)):
            return ""
        how = _("set by you") if launch.get("mode") == "fixe" else _("automatic")  # i18n-ok : valeur d'autoswitch
        head = (i18n.form(n, "%d more child", "%d more children") % n) if n >= 1 else _("no more")
        tone = ""
        if n < 1:
            relay = launch.get("switch_to")
            tone = "c-ambre" if isinstance(relay, int) else "c-rouge"
            if isinstance(relay, int):
                label = str(launch.get("switch_label") or "").strip()
                head += _(" — switches to %s") % (label if label else _("the other account"))
        value = '<span class="%s">%s</span>' % (tone, glue(head)) if tone else glue(head)
        return ('<dt>%s</dt><dd>%s<span class="fait-plus">%s</span></dd>'
                % (_("Launches"), value, glue(_("threshold %s, %s") % (i18n.percent(top), how))))
    except Exception:
        return ""


def account_trouble(a):
    """Ce qui empêche de lire la limite d'un compte, en une phrase (HTML) : connexion expirée, état de claude-swap."""
    if a.get("status") == "relogin_required":
        return _('<span class="c-rouge">Sign-in expired:</span> its limit is no longer read until it is signed in again.')
    if a.get("status") and a["status"] != "ok":
        return swap_status(a)
    return ""


def relogin_action(a, can_act, token):
    """Le bouton qui reconnecte un compte ; sans droit d'agir, où le faire."""
    if can_act and token:
        return relogin_form(a, token)
    return '<p class="relogin-note">%s</p>' % _("Signing in again is done from this computer, or from your own Tailscale user.")


def reset_when(ts):
    """« samedi 12 décembre à 8 h 47 », qui ne se coupe qu'entre ses morceaux : jamais « 8 h » d'un côté, « 47 » de l'autre."""
    d = datetime.datetime.fromtimestamp(ts)
    day, date = i18n.day_name(d.weekday()), nb(i18n.date_text(ts))
    return _("%(weekday)s, %(date)s at %(time)s") % {"weekday": e(day), "date": date, "time": nb(clock(ts))}


def active_account(a, now, can_act, token="", launch=None):
    """Le compte actif, en compteur : son nom, la part de la limite de la semaine utilisée en grand, la jauge et son
    repère de rythme, puis les faits (réinitialisation, fenêtre de 5 heures, lancements) en deux colonnes."""
    n = int(a["number"])
    plan = str(a.get("plan") or "").strip()
    pct = a.get("weekPct")
    relogin = a.get("status") == "relogin_required"
    out = ['<li class="compte-actif"><div class="ca-tete"><h3 class="ca-nom">%s</h3><span class="pastille">%s</span></div>'
           % (e(str(a.get("label") or "")), e(_("active · %s") % plan if plan else _("active")))]
    notes, facts = [], []
    if pct is None:
        notes.append(_("No weekly measurement yet."))
    else:
        elapsed = week_elapsed(a.get("weekResetsAt"), now)
        out.append('<p class="ca-chiffre"><span class="ca-pct %s">%s</span><span class="ca-unite">%s</span></p>%s'
                   % (level(pct, elapsed), nb(i18n.percent(round(pct))), _("of the weekly limit used"), gauge_bar(pct, elapsed, big=True)))
        if pct >= 100:
            notes.append(_('<span class="c-rouge">The weekly limit has been reached.</span>'))
        elif ahead(pct, elapsed):
            notes.append(_('<span class="c-ambre">Too fast: at this pace, the limit will be reached before the reset.</span>'))
        if a.get("stale"):
            notes.append(_("Last known measurement, it may be out of date."))
        end = parse_time(a.get("weekResetsAt"))
        if end:
            facts.append(_("<dt>Reset</dt><dd>%s</dd>") % reset_when(end))
        if a.get("fivePct") is not None:
            facts.append(_("<dt>5-hour window</dt><dd>%s used</dd>") % nb(i18n.percent(round(a["fivePct"]))))
    if launch and not relogin:
        facts.append(launch_line(launch))
    trouble = account_trouble(a)
    if trouble:
        notes.append(trouble)
    out.extend('<p class="ca-note">%s</p>' % x for x in notes)
    facts = [x for x in facts if x]
    if facts:
        out.append('<dl class="faits">%s</dl>' % "".join(facts))
    if relogin:
        out.append(relogin_action(a, can_act, token))
    elif can_act:
        links = (['<a class="lien-discret" href="/statistiques#marge">%s</a>' % _("Set the threshold")]
                 if launch_line(launch or {}) and (launch or {}).get("auto_switch") is not True else [])
        links.append('<a class="lien-discret" href="/accounts/rename?n=%d">%s</a>' % (n, _("Rename")))
        out.append('<div class="rangee ca-liens">%s</div>' % "".join(links))
    out.append("</li>")
    return "".join(out)


def other_account(a, now, can_act, token=""):
    """Un compte qui n'est pas en cours : une rangée (anneau de sa limite, nom, pourcentage, réinitialisation), qui se
    déplie pour ses actions quand on peut agir. La reconnexion, elle, reste en vue."""
    n = int(a["number"])
    pct = a.get("weekPct")
    relogin = a.get("status") == "relogin_required"
    if pct is None:
        mark, figure, said = ring(0, "c-discret"), "", _("No weekly measurement yet.")
    else:
        tone = level(pct, week_elapsed(a.get("weekResetsAt"), now))
        end = parse_time(a.get("weekResetsAt"))
        mark = ring(pct, tone)
        figure = ('<span class="ligne-age pct %s" title="%s">%s<span class="lecteur"> %s</span></span>'
                  % (tone, _("of the weekly limit"), nb(i18n.percent(round(pct))), _("of the weekly limit")))
        said = _("Resets %s.") % reset_when(end) if end else _("Weekly limit.")
    trouble = account_trouble(a)
    plan = str(a.get("plan") or "").strip()
    status = (e(plan) + " · " if plan else "") + said + (" " + trouble if trouble else "")
    actions = can_act and not relogin
    row = ('%s<span class="ligne-titre fort">%s</span>%s%s<span class="ligne-statut libre">%s</span>'
           % (mark, e(str(a.get("label") or "")), figure, ic("chevron", "va-signe") if actions else "", status))
    if relogin:
        return '<li><div class="ligne">%s</div><div class="compte-relogin">%s</div></li>' % (row, relogin_action(a, can_act, token))
    if not actions:
        return '<li><div class="ligne">%s</div></li>' % row
    return ('<li><details class="compte"><summary class="ligne va">%s</summary><div class="rangee compte-actions">'
            '<a class="bouton" href="/switch?account=%d">%s</a>'
            '<a class="lien-discret" href="/accounts/rename?n=%d">%s</a>'
            '<a class="lien-discret" href="/accounts/remove?n=%d">%s</a></div></details></li>'
            % (row, n, _("Switch to this account"), n, _("Rename"), n, _("Remove this account")))


SWAP_STATUS = {  # les états que claude-swap donne à la mesure d'un compte (usageStatus), dits en clair (traduits à l'usage)
    "token_expired": N_("Its token has expired: claude-swap renews it on its next pass."),
    "keychain_unavailable": N_("claude-swap couldn’t read the Mac keychain to measure it."),
    "api_key": N_("API key account: it has no subscription limit to read."),
    "foreign_credential": N_("The credential in place belongs to another account: switching back to this account puts things right."),
    "no_credentials": N_("claude-swap has no credential saved for this account."),
}
SWAP_ERRORS = {"http-429": N_("too many requests, it will try again later"), "timeout": N_("no reply in time")}


def swap_status(a):
    """La phrase qui explique la mesure d'un compte quand claude-swap ne l'a pas relevée normalement."""
    status = str(a.get("status") or "")
    if status in SWAP_STATUS:
        return e(_(SWAP_STATUS[status]))  # i18n-ok : vient de N_()
    if status == "unavailable":
        # La mesure du moment n'a pas pu être relevée : le chiffre montré est la dernière mesure réussie.
        why = _(SWAP_ERRORS.get(a.get("usageError") or "", ""))  # i18n-ok : vient de N_()
        age = a.get("staleAge")
        told = _("claude-swap couldn’t read its usage just now%s") % (" (%s)" % why if why else "")
        if isinstance(age, (int, float)) and a.get("weekPct") is not None:
            return e(told) + _(": figure from its last measurement, %s ago.") % nb(since(age))
        return e(told + ".")
    return _("Status reported by claude-swap: %s.") % e(status.replace("_", " "))


def plain(text):
    """Sans majuscules ni accents : ce que compare la recherche, ici comme dans le navigateur."""
    return "".join(c for c in unicodedata.normalize("NFD", str(text).lower()) if not unicodedata.combining(c))


def project_row(p, words):
    """Une rangée de projet : signe de l'état le plus pressant, nom, dernière activité, décompte des enfants, et ses
    réglages en petites étiquettes. Renvoie (HTML, le projet répond-il à la recherche ?)."""
    data = p.get("data")
    counts = {}
    for c in ((data or {}).get("children") or []):
        counts[c.get("group")] = counts.get(c.get("group"), 0) + 1
    tags = []
    mode = p.get("mode") or ""
    if mode:  # le mode du projet est une information de l'accueil ; il se change sur la page du projet
        tags.append(('c-rouge' if mode == "bypassPermissions" else "", _("%s mode") % mode_label(mode)))
    if data is None:
        last = _("No tracking in this project yet")
    else:
        last = counts_sentence(counts)
        if p.get("coordinator"):
            last = '<span class="c-ambre">%s</span>%s' % (
                _("coordinator stopped on an error") if p["coordinator"] == "failed" else _("coordinator waiting on you"),
                ", " + last if counts else "")
        if data.get("paused"):
            tags.append(("c-ambre", _("paused")))
        if p.get("age", 0) > 180:
            tags.append(("c-ambre", _("tracking stopped for %s") % since(p["age"])))
    # la date de la rangée : la dernière activité du projet (un enfant ou le coordinateur qui a travaillé)
    quiet = p.get("quiet")
    age = ('<span class="ligne-age" title="%s">%s</span>' % (_("Last activity") if quiet < 60 else _("Last activity %s ago") % e(since(quiet)), nb(since(quiet)))
           if quiet is not None else "")
    name = plain(p["slug"])
    match = all(w in name for w in words)
    chips = "".join('<span class="etiquette %s">%s</span>' % (cls, glue(text)) for cls, text in tags)
    return ('<li data-nom="%s"%s><a class="ligne va" href="/p/%s/">%s<span class="ligne-titre fort">%s</span>%s%s'
            '<span class="ligne-statut libre">%s</span>%s</a></li>'
            % (e(name), "" if match else " hidden", e(p["slug"]), sign(worst_kind(counts, p.get("coordinator"))), e(p["slug"]), age,
               ic("droite", "va-signe"), last, '<span class="etiquettes">%s</span>' % chips if chips else "")), match


def index(acc, projects, can_act, banners, glob, now=None, token="", notify=None, query="", stats_line="", launch=None, auto=None,
          helie=None):
    """acc : liste des comptes ; projects : [{slug, mode, data, age}] ; banners : [(genre, titre, détail)], en HTML.
    Trois blocs, chacun dans un panneau : ce qui t'attend (en tête, bordé d'ambre), les projets, les comptes."""
    now = now or time.time()
    expired = next((a for a in (acc.get("accounts") or []) if a.get("active") and a.get("status") == "relogin_required"), None)
    waiting, rows = [], []
    # Un coordinateur arrêté, sur une question ou une erreur, arrête tout son projet : il passe avant les enfants.
    stuck = [(p["slug"], p["coordinator"]) for p in projects if p.get("coordinator")]
    for p in projects:
        counts = {}
        for c in ((p.get("data") or {}).get("children") or []):
            counts[c.get("group")] = counts.get(c.get("group"), 0) + 1
            if c.get("group") == "En attente de toi":  # i18n-ok : groupe d'overview.json
                waiting.append((p["slug"], c))
        rows.append(dict(p, counts=counts))
    others = [(p["slug"], name) for p in projects for name in p.get("others") or ()]  # leurs demandes attendent aussi
    out = ['<div class="etat-du-moment accueil-tete"><h1>%s</h1><p>%s</p></div>'
           % (home_title(rows, expired), i18n.upper_first(glue(day_time(now, comma=True))))]
    # Sur un grand écran, deux colonnes : ce qui attend et les projets, puis les comptes et les notifications. Sur un
    # téléphone, les deux enveloppes (.col) s'effacent (display:contents) : une seule colonne, dans le même ordre.
    out.append('<div class="col col-a">')
    first = []
    if expired:  # ce qui bloque tout le reste se voit d'abord, et mène au compte
        first.append('<li><a class="ligne va" href="#comptes">%s<span class="ligne-titre fort">%s</span>%s'
                     '<span class="ligne-statut">%s</span></a></li>'
                     % (ic("attend", "c-rouge"), _("Reconnect the active account"), ic("droite", "va-signe"),  # i18n-ok : nom de dessin (sprite)
                        e(_("%s, sign-in expired") % str(expired.get("label") or ""))))
    for slug, waits in stuck[:4]:
        first.append('<li><a class="ligne va" href="/p/%s/%s">%s<span class="ligne-titre fort">%s</span>%s'
                     '<span class="ligne-statut">%s, %s</span></a></li>'
                     % (e(slug), "coordinateur" if can_act else "", sign("wait"), _("Coordinator"), ic("droite", "va-signe"),  # i18n-ok : adresse, noms de dessins
                        e(slug), _("waiting for a permission") if waits == "permission" else
                        _("stopped on an error") if waits == "failed" else _("waiting for your reply")))
    for slug, name in others[:max(4 - len(stuck), 0)]:
        first.append('<li><a class="ligne va" href="/p/%s/%s">%s<span class="ligne-titre fort">%s</span>%s'
                     '<span class="ligne-statut">%s, %s</span></a></li>'
                     % (e(slug), ("c/%s" % e(name) if name else "coordinateur") if can_act else "", sign("wait"),  # i18n-ok : adresse, nom de dessin
                        e(name or "") or _("New session"), ic("droite", "va-signe"), e(slug), _("waiting for a permission")))
    shown = waiting[:max(4 - len(stuck) - len(others), 0)]
    for slug, c in shown:  # ce qui t'attend s'ouvre d'ici, en un toucher
        active = parse_time(c.get("activeAt")) or (c.get("startedAt") / 1000.0 if c.get("startedAt") else None)
        why = _("waiting for a permission") if "permission" in str(c.get("waitingFor") or "") else _("waiting for your reply")
        href = "/p/%s/c/%s" % (e(slug), e(c.get("name") or "")) if can_act else "/p/%s/" % e(slug)
        first.append('<li><a class="ligne va" href="%s">%s<span class="ligne-titre fort">%s</span><span class="ligne-age">%s</span>%s'
                     '<span class="ligne-statut">%s, %s</span></a></li>'
                     % (href, sign("wait"), e(c.get("title") or c.get("name") or ""),
                        nb(since(now - active)) if active else "", ic("droite", "va-signe"), e(slug), why))
    rest = max(len(stuck) - 4, 0) + max(len(others) - max(4 - len(stuck), 0), 0) + len(waiting) - len(shown)
    if rest:  # la liste s'arrête à quatre, le nombre annoncé non : la rangée du projet mène au reste
        first.append('<li class="ligne">%s<span class="ligne-titre">%s</span></li>'
                     % (sign("wait"), e(i18n.form(rest, "%d other thing is waiting for you", "%d other things are waiting for you") % rest)))
    if first:
        out.append('<ul class="panneau urgent">%s</ul>' % "".join(first))
    for kind, title, detail in banners:  # une annonce par panneau, teinté selon son genre
        out.append(annonce(kind, title, detail))

    out.append('<section class="bloc" id="projets"><h2 class="bloc-titre">%s</h2>' % _("Projects"))
    words = plain(query).split()
    if len(projects) > 1:  # la liste se filtre à la frappe ; sans script, la touche Entrée fait de même
        out.append('<form class="cherche" method="get" action="/" role="search"><label class="cherche-champ">%s'
                   '<input type="search" id="q" name="q" value="%s" placeholder="%s" aria-label="%s" '
                   'autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false" enterkeyhint="search" maxlength="80">'
                   '</label></form>' % (ic("loupe"), e(query), _("Find a project"), _("Find a project")))
    out.append('<ul class="panneau">')
    shown = 0
    if not projects:
        out.append('<li class="vide">%s</li>'
                   % (_("No projects yet.") if can_act else _("No projects yet. Run <code>install-coordinator.sh</code> in a project to see it here.")))
    for p in projects:
        row, match = project_row(p, words)
        shown += match
        out.append(row)
    if projects:
        out.append('<li class="vide" id="q-vide"%s>%s</li>' % ("" if not shown else " hidden", _("No project has that name.")))
    if can_act:
        out.append('<li><a class="ligne seule" href="/projets/nouveau">%s<span class="ligne-titre c-calme">%s</span></a></li>'
                   % (ic("plus", "c-discret"), _("Add a project")))
    out.append("</ul>")
    if projects:
        out.append('<ul class="panneau"><li><a class="ligne va" href="%s">%s<span class="ligne-titre">%s</span>%s'
                   '<span class="ligne-statut libre">%s</span></a></li></ul>'
                   % ("/statistiques?periode=jour" if ("aujourd'hui" in stats_line or "today" in stats_line) else "/statistiques", ic("stats", "c-calme"),  # i18n-ok : adresse, et texte de stats_line
                      _("Statistics"), ic("droite", "va-signe"), e(stats_line)))
    out.append("</section>")

    rows = acc.get("accounts") or []
    out.append('</div><div class="col col-b">')
    out.append('<section class="bloc" id="comptes"><h2 class="bloc-titre">%s</h2><ul class="panneau">' % _("Accounts"))
    if not acc.get("tool"):
        out.append('<li class="vide">%s</li>' % _("To follow the weekly limit and switch accounts, install the claude-swap tool on this computer: "
                                                    "<code>uv tool install claude-swap</code>"))
    else:
        if acc.get("error"):
            out.append(notice("bad", _("The account list isn’t responding."), e(str(acc["error"]))))
        if not rows and not acc.get("error"):
            out.append('<li class="vide">%s</li>' % _("No account registered. Add yours to see the weekly limit."))
        if acc.get("unmanaged"):  # Claude Code tourne sur un compte que claude-swap ne connaît pas : sa limite n'est pas suivie
            line = ('%s<span class="ligne-titre fort">%s</span>%s'
                    '<span class="ligne-statut libre">%s</span>'
                    % (ic("attend", "c-ambre"), _("Active account outside claude-swap"), ic("droite", "va-signe") if can_act else "",  # i18n-ok : nom de dessin (sprite)
                       _("Claude Code is signed in to an account that isn’t in this list: its limit isn’t tracked. Register it to see it.") if can_act
                       else _("Claude Code is signed in to an account that isn’t in this list: its limit isn’t tracked.")))
            out.append('<li><a class="ligne va" href="/accounts/add">%s</a></li>' % line if can_act else '<li class="ligne">%s</li>' % line)
        for a in sorted(rows, key=lambda a: not a.get("active")):
            out.append(active_account(a, now, can_act, token, launch) if a.get("active") else other_account(a, now, can_act, token))
        out.append(auto_line(auto))
        if can_act:
            out.append('<li><a class="ligne seule" href="/accounts/add">%s<span class="ligne-titre c-calme">%s</span></a></li>'
                       % (ic("plus", "c-discret"), _("Add an account")))
        elif rows:
            out.append('<li class="vide">%s</li>' % _("Switching or adding an account is done from this computer, or from your own Tailscale user."))
    out.append("</ul></section>")
    if can_act:
        to = (notify or {}).get("to")
        state = _("enabled") if (notify or {}).get("on") and to else (_("disabled") if to else _("to set up"))
        out.append('<section class="bloc" id="notifications"><h2 class="bloc-titre">%s</h2><ul class="panneau">'
                   '<li><a class="ligne va" href="/notifications">%s<span class="ligne-titre">%s</span>'
                   '<span class="ligne-age">%s</span>%s</a></li></ul></section>'
                   % (_("Notifications"), ic("cloche", "c-calme"), _("On your phone"), state, ic("droite", "va-signe")))
        out.append(language_block(token))
    if helie:
        out.append(helie_block(helie, token, can_act))
    # Pendant une bascule de compte, la page se relit toutes les deux secondes : on voit la fin arriver ; pendant une
    # mise à jour d'Helie, toutes les cinq secondes.
    busy = any(b[0] == "run" for b in banners)
    out.append("</div>")
    return page(NAME, "\n".join(out), glob, refresh=2 if busy else (5 if (helie or {}).get("running") else 30), script=True,
                now=now, layout="accueil")  # la recherche survit au rechargement : elle est dans l'adresse


# ---------------------------------------------------------------------------
# Page d'un projet : vue d'ensemble
# ---------------------------------------------------------------------------
def tabs(slug, current):
    items = (("", _("Overview")), ("coordinateur", _("Coordinator")), ("statistiques", _("Stats")), ("contexte", _("Context")),  # i18n-ok : adresses
             ("programme", _("Scheduled")), ("vue", _("Custom view")))  # i18n-ok : adresses
    return '<nav class="onglets" aria-label="%s">%s</nav>' % (_("Project sections"), "".join(
        '<a href="/p/%s/%s"%s>%s</a>' % (e(slug), key, ' aria-current="page"' if key == current else "", label)
        for key, label in items))


# ---------------------------------------------------------------------------
# Statistiques : un onglet par projet, et une page pour tous les projets
# Le calcul est dans stats.py ; ici, seulement l'affichage. Les textes que stats.py fournit sont déjà en français,
# sans HTML : on les échappe. Les durées reçues sont en secondes, les proportions en fractions.
# ---------------------------------------------------------------------------
STATS_PERIODS = (("jour", N_("Today")), ("hier", N_("Yesterday")), ("7", N_("7 d")), ("30", N_("30 d")), ("tout", N_("All")))  # i18n-ok : clés = valeurs de periode= des adresses
STATS_SPAN = {"jour": N_("today"), "hier": N_("yesterday"), "7": N_("7 d"), "30": N_("30 d"), "tout": N_("since the beginning")}  # i18n-ok : clés = valeurs de periode=
STATS_DAY = ("jour", "hier")  # i18n-ok : valeurs de periode= (adresses)
STATS_TREND = {"up": ("resolu", "c-vert"), "down": ("attend", "c-ambre"), "flat": ("horloge", "c-discret"),  # i18n-ok : noms d'icônes (identifiants)
               "none": ("horloge", "c-discret")}  # i18n-ok : nom d'icône
STATS_VERDICT = {"ok": ("resolu", "c-vert"), "watch": ("attend", "c-ambre"), "bad": ("attend", "c-rouge"),  # i18n-ok : noms d'icônes
                 "none": ("horloge", "c-discret"), "idle": ("veille", "c-discret")}  # i18n-ok : noms d'icônes
STATS_KIND = {"ok": N_("good"), "watch": N_("to watch"), "bad": N_("problem"), "none": N_("not enough data")}
STATS_STEP_SHORT = {"wait": N_("Wait before start"), "work": N_("Work until the PR"), "pr_done": N_("PR → announced done"),
                    "done_merge": N_("Done → merged"), "pr_merge": N_("PR → merge"), "e2e": N_("End to end")}

def lapse(seconds):
    """Une durée en secondes, lue vite : « 6 min », « 1 h 53 », « 11 h », « 2 j 4 h ». Un tiret si on ne sait pas."""
    if seconds is None:
        return "–"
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
    return "%d %s %d h" % (d, i18n.day_unit(), hh) if hh else "%d %s" % (d, i18n.day_unit())


def money(x):
    """« 120,05 $ » / « $120.05 » ; un tiret si on ne sait pas."""
    return "–" if x is None else i18n.money(x)


def pct(x):
    """Une proportion (0,32) en pourcentage : « 32 % » / « 32% » ; un tiret si on ne sait pas."""
    return "–" if x is None else i18n.percent(round(x * 100))


def dec(x, digits=1):
    return "–" if x is None else i18n.decimal(x, digits)


def prs(n):
    return plural0(n, "PR merged", "PRs merged")


def date_short(ts):
    """« 1er déc. » / « Dec 1 »."""
    return i18n.date_text(ts, short=True)


def date_long(ts):
    """« mardi 1er déc. » / « Tuesday, Dec 1 »."""
    return i18n.date_text(ts, weekday=True, short=True, short_day=False)


LANG_NAMES = (("en", "English"), ("fr", "Français"))  # i18n-ok : chaque langue se nomme dans sa propre langue


def language_block(token, back="/"):
    """Le choix de la langue du front : deux boutons sur une rangée, la langue affichée porte aria-pressed. Le choix vaut
    pour tout le front (fichier lang partagé) ; la page revient où l'on était."""
    cur = i18n.lang()
    buttons = "".join('<button type="submit" name="langue" value="%s" lang="%s" aria-pressed="%s">%s</button>'
                      % (code, code, "true" if code == cur else "false", label) for code, label in LANG_NAMES)
    return ('<section class="bloc" id="langue"><h2 class="bloc-titre">%s</h2><ul class="panneau"><li>'
            '<form class="ligne langue" method="post" action="/langue"><input type="hidden" name="token" value="%s">'
            '<input type="hidden" name="retour" value="%s">%s<span class="ligne-titre">%s</span>'
            '<span class="ligne-age"><span class="periode" role="group" aria-label="%s">%s</span></span></form></li></ul></section>'
            % (p_("interface", "Language"), e(token), e(back), ic("langue", "c-calme"), _("Interface"), p_("interface", "Language"),
               buttons))


def helie_block(info, token="", can_act=False):
    """Helie lui-même, en bas de l'accueil : sa version, et la mise à jour quand une version plus récente est publiée.
    info : {version, channel (uv, pipx, brew, pip, git, clone), commit, latest, running, failed}."""
    info = info or {}
    how = info.get("channel")
    state, cls, action, notes = "", "", "", []
    if how == "git":
        state = _("development copy") + (" · git %s" % info["commit"] if info.get("commit") else "")
    elif how == "clone":
        state = _("installed from a folder")
        notes.append(_("To update it: git pull in that folder, then run its installer again."))
    elif info.get("running"):
        state, cls = _("updating…"), " c-ambre"
        notes.append(_("Helie is updating itself, then its projects; the front restarts by itself."))
    elif info.get("latest"):
        state, cls = _("version %s available") % info["latest"], " c-ambre"
        if can_act and token:
            action = ('<div class="helie-action"><form method="post" action="/helie/mise-a-jour">'
                      '<input type="hidden" name="token" value="%s"><button class="bouton plein" type="submit">%s</button>'
                      '</form></div>' % (e(token), e(_("Update to %s") % info["latest"])))
        else:
            notes.append(_("Updating is done from this computer, or from your own Tailscale user."))
    elif info.get("checked"):
        state = _("up to date")
    if info.get("failed") and not info.get("running"):
        notes.append(_("The last update failed: see %s.") % info["failed"])
    rows = ['<li><div class="ligne">%s<span class="ligne-titre">%s</span><span class="ligne-age%s">%s</span></div>%s</li>'
            % (ic("relire", "c-calme"), e("Helie %s" % (info.get("version") or "?")), cls, glue(state), action)]  # i18n-ok : nom propre
    rows.extend('<li class="vide">%s</li>' % e(n) for n in notes)
    return ('<section class="bloc" id="helie"><h2 class="bloc-titre">%s</h2><ul class="panneau">%s</ul></section>'
            % (_("Version"), "".join(rows)))


def period_switch(base, periode, extra=""):
    """Le choix de la période : cinq liens sur une rangée, celui qui est affiché porte aria-current. extra : la suite de
    l'adresse à garder (« &contrib=30 »)."""
    return ('<nav class="periode" aria-label="%s">%s</nav>'
            % (_("Period"), "".join('<a href="%s?periode=%s%s"%s>%s</a>'
                                    % (e(base), key, e(extra), ' aria-current="page"' if key == periode else "", _(label))  # i18n-ok : vient de N_()
                                    for key, label in STATS_PERIODS)))


def signal_line(sig):
    """Un signal : toujours une icône et le mot (bien, à surveiller, problème, pas assez de données)."""
    kind = sig.get("kind")
    word = sig.get("kind_label") or (_(STATS_KIND[kind]) if kind in STATS_KIND else "")  # i18n-ok : vient de N_()
    title = "%s<span class=\"signal-mot\"> · %s</span>" % (e(sig.get("label") or ""), e(word))
    if kind == "none":
        return ('<li class="ligne" role="status">%s<div class="ligne-titre large c-discret">%s</div>'
                '<div class="ligne-statut libre">%s</div></li>' % (ic("horloge", "c-discret"), title, e(sig.get("text") or "")))
    return notice({"ok": "ok", "bad": "bad"}.get(kind, ""), title, e(sig.get("text") or ""))


def verdict_block(st, signals=None):
    """Le titre « On avance bien ? » et les signaux qui l'expliquent (tous, par défaut)."""
    v = st["verdict"]
    shown = st["signals"] if signals is None else signals
    icon = ic(*STATS_VERDICT.get(v["kind"], STATS_VERDICT["none"]))
    lines = "".join(signal_line(s) for s in shown)
    return ('<section class="verdict"><h1>%s<span>%s</span></h1>%s</section>'
            % (icon, e(v["title"]), '<ul class="lignes">%s</ul>' % lines if lines else ""))


def stat_tile(label, value, delta_html="", note=""):
    """Une tuile chiffrée. label, value et note sont du texte simple (échappé ici) ; delta_html est du HTML déjà prêt."""
    return ('<div class="tuile"><p class="tuile-nom">%s</p><p class="tuile-val">%s</p>%s%s</div>'
            % (e(label), nb(value), '<p class="tuile-delta">%s</p>' % delta_html if delta_html else "",
               '<p class="tuile-note">%s</p>' % glue(note) if note else ""))


def evolution_html(ev):
    """« +12 %, en hausse » : un mot, un signe, et une couleur qui ne porte pas seule le sens."""
    if not ev or not ev.get("available") or ev.get("change") is None:
        return ""
    c = round(ev["change"] * 100)
    if c > 0:
        return '<span class="c-vert">%s</span>' % nb(_("+%d%%, up") % c)
    if c < 0:
        return '<span class="c-rouge">%s</span>' % nb(_("−%d%%, down") % -c)
    return '<span class="c-calme">%s</span>' % nb(_("0%, steady"))


def diff_html(ev):
    """Pour « Aujourd'hui » et « Hier » : l'écart absolu avec la référence, en toutes lettres (« +5 par rapport à hier à la même heure »)."""
    if not ev or not ev.get("available") or ev.get("diff") is None:
        return ""
    d, ref = ev["diff"], ev.get("ref") or ""
    if d > 0:
        return '<span class="c-vert">%s</span>' % (_("%s compared to %s") % (nb("+%d" % d), e(ref)))
    if d < 0:
        return '<span class="c-rouge">%s</span>' % (_("%s compared to %s") % (nb("−%d" % -d), e(ref)))
    return '<span class="c-calme">%s</span>' % e(_("same as %s") % ref)


def nice_top(x):
    """Plus petite graduation « ronde » (1, 2, 3, 4, 5, 6 ou 8 fois une puissance de 10) qui contient x : 21 donne 30,
    pas 50, pour que les colonnes gardent leur hauteur."""
    if x <= 1:
        return 1
    k = 1
    while k * 10 <= x:
        k *= 10
    for m in (1, 2, 3, 4, 5, 6, 8, 10):
        if m * k >= x:
            return m * k


def stats_table(headers, rows, caption="", cls=""):
    """Un tableau de chiffres, qui défile de côté sur un téléphone. Tout le texte est échappé."""
    head = "".join("<th scope=\"col\"%s>%s</th>" % ("" if i == 0 else ' class="num"', e(str(h))) for i, h in enumerate(headers))
    body = "".join("<tr>%s</tr>" % "".join(("<th scope=\"row\">%s</th>" if i == 0 else '<td class="num">%s</td>') % e(str(c))
                                           for i, c in enumerate(row)) for row in rows)
    return ('<div class="t-defile"><table class="t-stats%s">%s<thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>'
            % (" " + cls if cls else "", "<caption>%s</caption>" % e(caption) if caption else "", head, body))


def chart_numbers(table_html):
    """« Voir les chiffres » : le tableau qui double un graphique (les info-bulles ne s'affichent pas sur iPhone)."""
    return '<details class="g-chiffres"><summary>%s</summary>%s</details>' % (_("See the figures"), table_html)


def chart_columns(series, label, now=None):
    """Graphique 1 : une colonne par jour (par semaine au-delà de 90 jours), une seule teinte, un seul axe."""
    cols = series["columns"]
    n = len(cols)
    top = nice_top(series["max"])
    left, right, y0, base = 26.0, 318.0, 14.0, 130.0
    band = (right - left) / max(1, n)
    width = min(24.0, band - 2)
    weekly = series["unit"] == "semaine"  # i18n-ok : valeur de unit fournie par stats.py
    hourly = series["unit"] == "heure"  # i18n-ok : valeur de unit fournie par stats.py
    today_mark = p_("axis", "today")

    def y_of(v):
        return base - (base - y0) * v / float(top)

    def col_title(c):
        if hourly:
            return _("from %s to %s: %s") % (clock(c["start"]), clock(c["end"]), prs(c["n"]))
        if weekly:
            return _("week of %s to %s: %s") % (date_short(c["start"]), date_short(c["end"] - 1), prs(c["n"]))
        return _("%s: %s") % (date_long(c["start"]), prs(c["n"]))

    out = ['<svg viewBox="0 0 320 160" role="img" aria-label="%s">' % e(summary_label(series, label))]
    ticks = [0, top] + ([top // 2] if top % 2 == 0 and top > 1 else [])
    for t in ticks:
        out.append('<line class="g-grille" x1="%.1f" x2="%.1f" y1="%.1f" y2="%.1f"/><text class="g-txt" x="%.1f" y="%.1f" text-anchor="end">%d</text>'
                   % (left, right, y_of(t), y_of(t), left - 6, y_of(t) + 4, t))
    last = max([i for i, c in enumerate(cols) if not c.get("future")] or [n - 1])
    peak = next((i for i, c in enumerate(cols) if series["max_start"] is not None and c["start"] == series["max_start"]), None)
    for i, c in enumerate(cols):
        if c.get("future"):
            continue
        x = left + band * i + (band - width) / 2.0
        cx = left + band * (i + 0.5)
        v = c["n"]
        bar = ""
        if v > 0:
            y = y_of(v)
            r = min(4.0, base - y, width / 2.0)
            bar = ('<path class="g-barre%s" d="M%.1f %.1fV%.1fQ%.1f %.1f %.1f %.1fH%.1fQ%.1f %.1f %.1f %.1fV%.1fZ"/>'
                   % (" g-auj" if c["today"] else "", x, base, y + r, x, y, x + r, y, x + width - r, x + width, y, x + width, y + r, base))
        out.append('<g class="g-col" tabindex="0"><title>%s</title><rect class="g-zone" x="%.1f" y="%.1f" width="%.1f" height="%.1f"/>%s</g>'
                   % (e(col_title(c)), left + band * i, y0 - 10, band, base - y0 + 10 + 30, bar))
        if v > 0 and (i == peak or i == last):
            out.append('<text class="g-txt g-val" x="%.1f" y="%.1f" text-anchor="middle">%d</text>' % (cx, y_of(v) - 5, v))
    # Axe des jours : on n'écrit que ce qui tient sans se toucher ; « auj. » prime.
    marks = []
    seen = set()
    for i, c in enumerate(cols):
        d = datetime.datetime.fromtimestamp(c["start"])
        if hourly:
            if d.hour in (0, 6, 12, 18) and d.minute == 0 and d.hour not in seen:
                seen.add(d.hour)
                marks.append((i, i18n.clock(d.hour, 0)))
        elif c["today"]:
            marks.append((i, today_mark))
        elif n <= 7:
            marks.append((i, i18n.day_name(d.weekday(), short=True)))
        elif weekly:
            if i % max(1, int(round(44 / band))) == 0:
                marks.append((i, date_short(c["start"])))
        elif i == 0 or d.weekday() == 0:
            marks.append((i, date_short(c["start"])))
    keep, lastx = [], -99.0
    today_x = None if hourly else next((left + band * (i + 0.5) for i, c in enumerate(cols) if c["today"]), None)
    for i, text in marks:
        cx = left + band * (i + 0.5)
        if text != today_mark and today_x is not None and abs(cx - today_x) < 36:
            continue
        if text != today_mark and cx - lastx < 36:
            continue
        keep.append((cx, text))
        lastx = cx
    for cx, text in keep:
        anchor = "middle"
        if cx < left + 14:
            anchor = "start"
            cx = left
        elif cx > right - 14:
            anchor = "end"
            cx = right
        out.append('<text class="g-txt" x="%.1f" y="%.1f" text-anchor="%s">%s</text>' % (cx, base + 18, anchor, e(text)))
    out.append("</svg>")
    shown = [c for c in cols if not c.get("future")]
    rows = stats_table([_("Hour") if hourly else (_("Week") if weekly else _("Day")), _("Merged PRs")],
                       [[(_("from %s to %s") % (clock(c["start"]), clock(c["end"]))) if hourly else
                         ((_("week of %s") % date_short(c["start"])) if weekly else date_long(c["start"])), c["n"]] for c in shown])
    today = any(c["today"] for c in cols)
    note = _("The current hour isn't over yet.") if hourly else _("Today isn't over yet.")
    return ('<figure class="graph"><figcaption>%s</figcaption>%s%s%s</figure>'
            % (e(label), "".join(out), '<p class="stat-note">%s</p>' % e(note) if today else "", chart_numbers(rows)))


def summary_label(series, label):
    """Le résumé lu par un lecteur d'écran : total, maximum et jour du maximum."""
    text = _("%s: %s in total") % (label, prs(series["total"]))
    if series["max_start"] is not None:
        if series["unit"] == "heure":  # i18n-ok : valeur de unit fournie par stats.py
            hi = next((c for c in series["columns"] if c["start"] == series["max_start"]), None)
            text += _(", at most %d, from %s to %s") % (series["max"], clock(series["max_start"]), clock(hi["end"]) if hi else "")
        elif series["unit"] == "semaine":  # i18n-ok : valeur de unit fournie par stats.py
            text += _(", at most %d, the week of %s") % (series["max"], date_short(series["max_start"]))
        else:
            text += _(", at most %d, on %s") % (series["max"], date_long(series["max_start"]))
    return text


DELAY_STEPS = (60, 120, 300, 600, 900, 1800, 3600, 7200, 14400, 21600, 43200, 86400, 172800, 345600, 604800, 1209600, 2592000)


def delay_top(x):
    return next((s for s in DELAY_STEPS if s >= x), x)


def chart_delays(delays):
    """Graphique 2 : une barre par étape, la médiane ; un trait pour le p90. Un seul axe, en durée. '' si trop peu de données."""
    if not delays.get("chart_ok"):
        return ""
    steps = [s for s in delays["steps"] if s["summary"]["median"] is not None]
    peak = max([s["summary"]["median"] for s in steps] + [s["summary"]["p90"] or 0 for s in steps])
    top = delay_top(peak)
    left, right, row = 2.0, 318.0, 46
    height = 4 + row * len(steps)

    def x_of(v):
        return left + (right - left) * v / float(top)

    out = ['<svg viewBox="0 0 320 %d" role="img" aria-label="%s">'
           % (height + 22, e(_("Median of each step, from %s to %s") % (lapse(min(s["summary"]["median"] for s in steps)),
                                                                        lapse(max(s["summary"]["median"] for s in steps)))))]
    for t in (0, top / 2.0, top):
        anchor = "start" if t == 0 else ("end" if t == top else "middle")
        out.append('<line class="g-grille" x1="%.1f" x2="%.1f" y1="0" y2="%d"/><text class="g-txt" x="%.1f" y="%d" text-anchor="%s">%s</text>'
                   % (x_of(t), x_of(t), height, x_of(t), height + 16, anchor, e(lapse(t)) if t else "0"))
    for i, s in enumerate(steps):
        sm = s["summary"]
        y = 4 + row * i
        end = max(x_of(sm["median"]), left + 2)
        r = min(4.0, (end - left) / 2.0)
        bar = ('<path class="g-barre" d="M%.1f %dH%.1fQ%.1f %d %.1f %dV%dQ%.1f %d %.1f %dH%.1fZ"/>'
               % (left, y + 22, end - r, end, y + 22, end, y + 22 + r, y + 36 - r, end, y + 36, end - r, y + 36, left))
        mark = ('<line class="g-p90" x1="%.1f" x2="%.1f" y1="%d" y2="%d"/>' % (x_of(sm["p90"]), x_of(sm["p90"]), y + 19, y + 39)
                if sm["p90"] is not None else "")
        # La valeur est toujours au bout de la ligne du nom : au bout de la barre, le trait du p90 la gênait souvent.
        value = '<text class="g-txt g-val" x="%.1f" y="%d" text-anchor="end">%s</text>' % (right, y + 13, e(lapse(sm["median"])))
        tip = _("%s: median %s, mean %s, 9 in 10 under %s, n = %d") % (s["label"], lapse(sm["median"]), lapse(sm["mean"]), lapse(sm["p90"]), sm["n"])
        out.append('<g class="g-col" tabindex="0"><title>%s</title><rect class="g-zone" x="0" y="%d" width="320" height="%d"/>'
                   '<text class="g-lib" x="%.1f" y="%d">%s</text>%s%s%s</g>'
                   % (e(tip), y, row, left, y + 13, e(s["label"]), bar, mark, value))
    out.append("</svg>")
    rows = stats_table([_("Step"), _("Median"), _("Mean"), _("9 in 10 under"), "n"],
                       [[_(STATS_STEP_SHORT[s["key"]]) if s["key"] in STATS_STEP_SHORT else s["label"], lapse(s["summary"]["median"]), lapse(s["summary"]["mean"]),  # i18n-ok : vient de N_()
                         lapse(s["summary"]["p90"]), s["summary"]["n"]] for s in delays["steps"]])
    notes = [_("The line shows the duration under which 9 tasks in 10 finish (if there are at least 10 tasks).")]
    notes += [_("%s: %s.") % (s["label"], s["note"]) for s in delays["steps"] if s.get("note")]
    skewed = [s["label"] for s in delays["steps"] if s["summary"].get("skewed")]
    if skewed:
        notes.append(_("The mean is pulled up by a few long tasks: %s.") % ", ".join(skewed))
    return ('<figure class="graph"><figcaption>%s</figcaption>%s%s%s</figure>'
            % (_("Delays by step, median"), "".join(out), "".join('<p class="stat-note">%s</p>' % glue(n) for n in notes), chart_numbers(rows)))


def stat_rows(rows):
    """Une liste « libellé ... valeur » ; chaque ligne : (libellé, valeur, note ou '')."""
    return '<dl class="stat-liste">%s</dl>' % "".join(
        '<dt>%s%s</dt><dd>%s</dd>' % (e(label), '<span class="stat-n">%s</span>' % glue(note) if note else "", nb(value))
        for label, value, note in rows)


def top_list(items, kind, can_act, slug=""):
    """Les cinq plus longues ou les cinq plus gourmandes. Le lien vers l'enfant n'est donné qu'à qui peut agir."""
    lines = []
    for it in items:
        who = it.get("project") or slug
        title = e(it.get("title") or it.get("name") or "")
        link = bool(can_act and who and it.get("name"))
        if link:
            title = '<a href="/p/%s/c/%s">%s</a>' % (e(who), e(it["name"]), title)
        value = lapse(it["seconds"]) if kind == "longest" else _("%s tokens") % short(it["tokens"])
        proj = '<span class="stat-n">%s</span>' % e(it["project"]) if it.get("project") else ""
        lines.append('<li%s><span class="top-val">%s</span><span class="top-nom">%s%s</span>%s</li>'
                     % (' class="va"' if link else "", nb(value), title, proj, VA if link else ""))
    return '<ol class="stat-top">%s</ol>' % "".join(lines)


def tiles(st, periode):
    tp, dl, q = st["throughput"], st["delays"]["steps"], st["quality"]
    span = _(STATS_SPAN[periode]) if periode in STATS_SPAN else ""  # i18n-ok : vient de N_()
    merged_note = tp["evolution"]["note"] if not tp["evolution"]["available"] and tp["evolution"]["note"] else ""
    day = periode in STATS_DAY
    if day:
        yest = next((r["yesterday"] for r in (st.get("compare") or {}).get("rows", ()) if r["key"] == "merged"), None)
        if not merged_note:
            merged_note = (_("yesterday in total: %d") % yest if yest is not None else span) if periode == "jour" else _("yesterday")  # i18n-ok : valeur de periode=
    if tp.get("merged_unknown_date"):
        unknown = tp["merged_unknown_date"]
        merged_note = (_("1 merged, date unknown. ") if unknown == 1 else _("%d merged, date unknown. ") % unknown) + merged_note
    step = dict((s["key"], s["summary"]) for s in dl)
    pm, e2e = step["pr_merge"], step["e2e"]
    ci = q["ci_failed"]
    if day:
        first = stat_tile(_("Merged PRs"), str(tp["merged"]), diff_html(tp["evolution"]), merged_note.strip() or span)
        second = stat_tile(_("Resolved tasks"), str(tp["resolved"]), "", plural0(tp["created"], "task created", "tasks created"))
    else:
        first = stat_tile(_("Merged PRs"), str(tp["merged"]), evolution_html(tp["evolution"]), merged_note.strip() or span)
        second = stat_tile(_("Per day"), dec(tp["avg_per_day"]), "", (_("%s per active day (%s)") % (dec(tp["avg_per_active_day"]), plural(tp["active_days"], "active day", "active days")))
                           if tp["avg_per_active_day"] is not None else "")
    return ('<div class="tuiles">%s</div>' % "".join([
        first, second,
        stat_tile(_("PR → merge"), lapse(pm["median"]), "", (_("median, n = %d") % pm["n"]) if pm["median"] is not None else (pm["note"] or "")),
        stat_tile(_("End to end"), lapse(e2e["median"]), "", (_("median, n = %d") % e2e["n"]) if e2e["median"] is not None else (e2e["note"] or "")),
        stat_tile(_("PRs with a CI failure"), pct(ci["share"]), "", (_("%d of %d") % (ci["count"], q["cohort"])) if ci["share"] is not None else _("not enough PRs")),
        stat_tile(_("Still to do"), str(tp["remaining"]), "", tp["estimate_text"] or ""),
    ]))


def period_line(st):
    last = st["end"] - 1
    if st.get("periode") in STATS_DAY:
        head = (_("Today, %s, until %s") % (date_long(st["start"]), clock(st.get("now") or time.time()))
                if st["periode"] == "jour" else _("Yesterday, %s") % date_long(st["start"]))  # i18n-ok : valeur de periode=
        return ('<p class="stat-note">%s</p>'
                % (_("%s: %s, %s.") % (e(head), plural0(st["throughput"]["created"], "task created", "tasks created"),
                                       plural0(st["throughput"]["resolved"], "task resolved", "tasks resolved"))))
    return ('<p class="stat-note">%s</p>'
            % (_("From %s to %s: %s, %s.") % (e(date_long(st["start"])), e(date_long(last)),
                                              plural(st["throughput"]["created"], "task created", "tasks created"),
                                              plural(st["throughput"]["resolved"], "task resolved", "tasks resolved"))))


def stair(secs, end_sec, x_of, y_of):
    """Courbe en escalier du cumul : secs triées (secondes depuis minuit), jusqu'à end_sec. Renvoie (tracé, cumul final)."""
    d = "M%.1f %.1f" % (x_of(0), y_of(0))
    k = 0
    for t in secs:
        if t > end_sec:
            break
        k += 1
        d += "H%.1fV%.1f" % (x_of(t), y_of(k))
    return d + "H%.1f" % x_of(end_sec), k


def cum_at(secs, limit):
    return len([t for t in secs if t <= limit])


def chart_compare(c):
    """PR fusionnées depuis minuit, en cumul : hier (pointillé gris, 24 h) et aujourd'hui (trait plein, jusqu'à maintenant)."""
    ser = c["series"]
    ts, ys, now_off = ser["today"], ser["yesterday"], ser["now_offset"]
    top = nice_top(max(len(ts), len(ys)))
    left, right, y0, base = 26.0, 318.0, 14.0, 130.0

    def x_of(sec):
        return left + (right - left) * min(sec, 86400) / 86400.0

    def y_of(v):
        return base - (base - y0) * v / float(top)

    same = cum_at(ys, now_off)
    label = (_("PRs merged since midnight: today %d at %s, yesterday %d at the same time and %d over the whole day")
             % (len(ts), clock(c["now"]), same, len(ys)))
    out = ['<svg viewBox="0 0 320 160" role="img" aria-label="%s">' % e(label)]
    for t in [0, top] + ([top // 2] if top % 2 == 0 and top > 1 else []):
        out.append('<line class="g-grille" x1="%.1f" x2="%.1f" y1="%.1f" y2="%.1f"/><text class="g-txt" x="%.1f" y="%.1f" text-anchor="end">%d</text>'
                   % (left, right, y_of(t), y_of(t), left - 6, y_of(t) + 4, t))
    for h in (0, 6, 12, 18, 24):
        x = x_of(h * 3600)
        out.append('<text class="g-txt" x="%.1f" y="%.1f" text-anchor="%s">%s</text>'
                   % (min(max(x, left), right), base + 18, "start" if h == 0 else ("end" if h == 24 else "middle"), i18n.clock(h, 0)))
    # Une zone de survol par heure ; les chiffres sont des cumuls à la fin de l'heure.
    band = (right - left) / 24.0
    for h in range(24):
        end = (h + 1) * 3600
        if end <= now_off:
            when, mine, theirs = i18n.clock(h + 1, 0), _("today %d") % cum_at(ts, end), cum_at(ys, end)
        elif h * 3600 <= now_off:
            # l'heure en cours n'est pas finie : on compare à l'instant présent, pas à la fin de l'heure
            when, mine, theirs = clock(c["now"]), _("today %d") % cum_at(ts, now_off), cum_at(ys, now_off)
        else:
            when, mine, theirs = i18n.clock(h + 1, 0), _("today –"), cum_at(ys, end)
        out.append('<g class="g-col" tabindex="0"><title>%s</title><rect class="g-zone" x="%.1f" y="%.1f" width="%.1f" height="%.1f"/></g>'
                   % (e(_("at %s: %s, yesterday %d") % (when, mine, theirs)), left + band * h, y0 - 10, band, base - y0 + 40))
    dy, ytot = stair(ys, 86400, x_of, y_of)
    dt, ttot = stair(ts, now_off, x_of, y_of)
    out.append('<path class="g-ref" d="%s"/><path class="g-ligne" d="%s"/>' % (dy, dt))
    px, py = x_of(now_off), y_of(ttot)
    out.append('<circle class="g-creux" cx="%.1f" cy="%.1f" r="4"/><circle class="g-pt" cx="%.1f" cy="%.1f" r="4"/>'
               % (px, y_of(same), px, py))
    # Étiquettes directes. « hier N » finit la courbe d'hier ; « auj. N » prend la première place libre
    # parmi quelques candidates (ni sur le point creux, ni sur son propre point, ni sur « hier N »).
    t_txt, y_txt = p_("axis", "today %d") % ttot, _("yesterday %d") % ytot
    tw, yw = 6.4 * len(t_txt), 6.4 * len(y_txt)
    ylab = y_of(ytot) - 7
    hy = y_of(same)
    avoid = [(right - yw, ylab - 11, right, ylab + 4), (px - 7, hy - 7, px + 7, hy + 7), (px - 6, py - 6, px + 6, py + 6)]

    def hits(cand):
        anchor_, x_, y_ = cand
        x0 = x_ - tw if anchor_ == "end" else x_
        box = (x0, y_ - 11, x0 + tw, y_ + 4)
        return any(box[0] < r[2] and box[2] > r[0] and box[1] < r[3] and box[3] > r[1] for r in avoid)

    cands = [("end", px + 2, py - 11), ("start", px - 2, py - 11), ("end", px + 2, py + 19), ("start", px - 2, py + 19),
             ("end", px - 9, py + 4), ("start", px + 9, py + 4)]
    cands = [k for k in cands if (k[1] - tw if k[0] == "end" else k[1]) >= left - 2
             and (k[1] if k[0] == "end" else k[1] + tw) <= right + 2 and y0 - 6 <= k[2] <= base + 8]
    anchor, tx, ty = next((k for k in cands if not hits(k)), cands[0] if cands else ("end", px - 9, py + 4))
    out.append('<text class="g-txt g-val g-halo" x="%.1f" y="%.1f" text-anchor="end">%s</text>' % (right, ylab, e(y_txt)))
    out.append('<text class="g-txt g-val g-fort g-halo" x="%.1f" y="%.1f" text-anchor="%s">%s</text>' % (tx, ty, anchor, e(t_txt)))
    out.append("</svg>")
    rows = []
    for h in range(24):
        end = (h + 1) * 3600
        if end <= now_off:
            rows.append([i18n.clock(h + 1, 0), cum_at(ys, end), cum_at(ts, end)])
        elif h * 3600 <= now_off:
            rows.append([clock(c["now"]), cum_at(ys, now_off), cum_at(ts, now_off)])
        else:
            rows.append([i18n.clock(h + 1, 0), cum_at(ys, end), "–"])
    legend = ('<p class="g-legende"><span><svg viewBox="0 0 20 8" aria-hidden="true"><line class="g-ligne" x1="1" x2="19" y1="4" y2="4"/></svg>%s</span>'
              '<span><svg viewBox="0 0 20 8" aria-hidden="true"><line class="g-ref" x1="1" x2="19" y1="4" y2="4"/></svg>%s</span></p>'
              % (_("Today"), _("Yesterday")))
    return ('<figure class="graph"><figcaption>%s</figcaption>%s%s%s</figure>'
            % (_("PRs merged since midnight, cumulative"), legend, "".join(out),
               chart_numbers(stats_table([_("Hour"), _("Yesterday"), _("Today")], rows))))


def compare_value(unit, v):
    if v is None:
        return "–"
    return lapse(v) if unit == "s" else (short(int(round(v))) if unit == "tokens" else str(int(round(v))))


def compare_gap(r):
    """L'écart (aujourd'hui moins hier à la même heure) : « +6 », « −2 », « = », « +12 min », avec « , mieux » ou « , moins bien »."""
    d = r["diff"]
    if d is None:
        return "–"
    if r["unit"] == "s":
        body = lapse(abs(d))
        zero = round(abs(d)) == 0
    elif r["unit"] == "tokens":
        body = short(int(round(abs(d))))
        zero = round(abs(d)) == 0
    else:
        body = str(int(abs(d)))
        zero = d == 0
    if zero:
        return "="
    text = ("+" if d > 0 else "−") + body
    if r.get("better") in ("up", "down"):
        good = (d > 0) == (r["better"] == "up")
        text += _(", better") if good else _(", worse")
    return text


def compare_block(st):
    """« Hier et aujourd'hui » : la phrase, le graphique en cumul et le tableau (toujours visible)."""
    c = st.get("compare")
    if not c:
        return ""
    tr = c["trend"]
    out = ['<h2 class="groupe-titre">%s</h2>' % _("Yesterday and today"),
           '<p class="stat-phrase">%s<span>%s</span></p>' % (ic(*STATS_TREND.get(tr["kind"], STATS_TREND["none"])), glue(tr["text"][:1].upper() + tr["text"][1:]))]
    if c.get("note") and c["note"] != tr["text"]:
        out.append('<p class="stat-note">%s</p>' % e(c["note"][:1].upper() + c["note"][1:]))
    out.append(chart_compare(c))
    def tight(t):
        worse = _(", worse")
        return re.sub(r"(\d) (min|h|k|M|j)\b", "\\1\u00a0\\2", t).replace(worse, ", " + worse[2:].replace(" ", "\u00a0"))

    rows = [[r["label"], compare_value(r["unit"], r["today"]), compare_value(r["unit"], r["same"]),
             tight(compare_gap(r)), compare_value(r["unit"], r["yesterday"])] for r in c["rows"]]
    out.append(stats_table([_("Measure"), _("Today"), _("Yesterday, same time"), _("Gap"), _("Yesterday, full day")], rows, cls="t-cmp"))
    out.append('<p class="stat-note">%s</p>' % _("Gap: today minus yesterday at the same time. Medians: at least 3 PRs."))
    return '<section class="groupe">%s</section>' % "".join(out)


def quality_block(q):
    ci, mr, rv = q["ci_failed"], q["merge_refused"], q["review"]
    rows = [
        (_("PRs with at least one CI failure"), pct(ci["share"]), (_("%d of %d, %d failures in total") % (ci["count"], q["cohort"], ci["events"])) if q["cohort"] else ""),
        (_("Merge refusals"), pct(mr["share"]), (_("%d of %d, including %d for conflicts") % (mr["count"], q["cohort"], mr["conflict"])) if q["cohort"] else ""),
        (_("PRs closed without merging"), str(q["closed_unmerged"]), ""),
        (_("Changes requested"), str(rv["changes_requested"]), ""),
        (_("New comments"), str(rv["new_comments"]), _("%d in total on the PRs") % rv["pr_comments"]),
        (_("Resumed after “done”"), str(q["resumed_after_done"]), ""),
        (_("Relaunches after the PR"), str(q["relaunched"]), ""),
        (_("Permission requests"), str(q["blocked"]), ""),
        (_("Child failures or stops"), str(q["failed_stopped"]), ""),
        (_("Stalls"), str(q["stalled"]), ""),
        (_("Refused cleanups"), str(q["clean_refused"]), ""),
    ]
    return ('<section class="groupe"><h2 class="groupe-titre">%s</h2>%s<p class="stat-note">%s</p></section>'
            % (_("Quality"), stat_rows(rows), _("%d PRs created in the period, %s.") % (q["cohort"], e(q.get("note") or ""))))


def child_href(slug, name, can_act):
    return "/p/%s/c/%s" % (e(slug), e(name)) if can_act else "/p/%s/" % e(slug)


def now_block(slug, cur, can_act):
    rows = ['<li class="ligne">%s<span class="ligne-titre">%s</span><span class="ligne-age">%d</span></li>'
            % (sign(KIND.get(g["name"], "idle")), e(group_label(g["name"])), g["count"]) for g in cur["groups"]]
    lines = []
    paused = annonce("pause", _("The project is paused.")) if cur.get("paused_project") else ""
    w = cur.get("oldest_waiting")
    if w:
        lines.append('<li><a class="ligne va" href="%s">%s<span class="ligne-titre">%s</span><span class="ligne-age">%s</span>%s'
                     '<span class="ligne-statut">%s</span></a></li>'
                     % (child_href(slug, w["name"], can_act), sign("wait"), e(w["title"] or w["name"]), nb(since(w["seconds"])), VA,
                        _("Oldest waiting on you")))
    for s in cur.get("stalled") or []:
        lines.append('<li><a class="ligne va" href="%s">%s<span class="ligne-titre">%s</span><span class="ligne-age">%s</span>%s'
                     '<span class="ligne-statut">%s</span></a></li>'
                     % (child_href(slug, s["name"], can_act), sign("stop"), e(s["title"] or s["name"]), nb(since(s["seconds"])), VA,
                        _("Not moving anymore")))
    for s in cur.get("late_waits") or []:
        lines.append('<li><a class="ligne va" href="%s">%s<span class="ligne-titre">%s</span>%s'
                     '<span class="ligne-statut">%s</span></a></li>'
                     % (child_href(slug, s["name"], can_act), sign("wait"), e(s["title"] or s["name"]), VA, _("Overdue wait")))
    op = cur["open_prs"]
    if op["count"]:
        link = child_href(slug, op["oldest_name"], can_act) if op.get("oldest_name") else "/p/%s/" % e(slug)
        lines.append('<li><a class="ligne va" href="%s">%s<span class="ligne-titre">%s</span><span class="ligne-age">%s</span>%s'
                     '<span class="ligne-statut">%s</span></a></li>'
                     % (link, ic("pr", "c-calme"), plural(op["count"], "open PR", "open PRs"),
                        nb(since(op["oldest_seconds"])) if op["oldest_seconds"] is not None else "", VA, _("oldest")))
    inner = paused
    if rows:
        inner += '<ul class="panneau serre">%s</ul>' % "".join(rows)
    if lines:
        inner += '<ul class="panneau">%s</ul>' % "".join(lines)
    if not inner:
        inner = '<p class="vide">%s</p>' % _("Nothing open right now.")
    return '<section class="groupe"><h2 class="groupe-titre">%s</h2>%s</section>' % (_("Now"), inner)


def usage_block(st, can_act, total=False):
    tk = st["usage"]["tokens"]
    rows = []
    if tk["median"] is not None:
        rows.append((_("Tokens produced per merged PR, median"), short(int(round(tk["median"]))), "n = %d" % tk["n"]))
        rows.append((_("Mean"), short(int(round(tk["mean"]))), _("pulled up by a few long tasks") if tk["skewed"] else ""))
    elif tk["n"]:
        rows.append((_("Tokens produced per merged PR"), "–", tk["note"] or ""))
    rows.append((_("Total tokens produced"), short(int(round(tk["total"]))), plural(tk["n"], "PR merged", "PRs merged")))
    co = st["usage"].get("coordinator")
    if can_act and co and co.get("cost_usd") is not None:
        age = co.get("session_seconds")
        if total:
            note = (_("current coordinator sessions, all projects") if age is None
                    else _("current coordinator sessions, all projects, open for %s") % lapse(age))
        else:
            note = _("current coordinator session") if age is None else _("current coordinator session, open for %s") % lapse(age)
        rows.append((_("Coordinators") if total else _("Coordinator"), money(co["cost_usd"]), note))
    return rows


def repo_block(by_repo):
    if not by_repo:
        return ""
    owners = set(r["repo"].split("/")[0] for r in by_repo if "/" in r["repo"])
    same = len(owners) == 1 and all("/" in r["repo"] for r in by_repo)
    rows = [[r["repo"].split("/", 1)[1] if same else r["repo"], r["merged"], lapse(r["pr_to_merge"]["median"]),
             pct(r["ci_failed_share"]), r["n"]] for r in by_repo]
    cap = '<p class="stat-note">%s</p>' % (_("All the repositories belong to %s.") % e(list(owners)[0])) if same else ""
    legend = ('<p class="stat-note">%s</p>'
              % _("PR: merged in the period. Delay: median from the PR to its merge. CI: share of the PRs created in the period "
                  "that had a CI failure, out of n."))
    return ('<section class="groupe"><h2 class="groupe-titre">%s</h2>%s%s%s</section>'
            % (_("By repository"), cap, stats_table([_("Repository"), "PR", _("Delay"), "CI", "n"], rows), legend))


# ---------------------------------------------------------------------------
# Code : lignes, langages, dépôts et contributeurs (codestats.project_code)
# ---------------------------------------------------------------------------
CODE_COLORS = 5  # langages nommés au plus ; les suivants, et ceux sous 1 %, vont dans « Autres »


def thousands(n):
    """926069 -> « 926 069 » (espace fine insécable) / « 926,069 »."""
    return i18n.thousands(n)


def count(n, one, many):
    """« 2 857 fichiers » / « 2,857 files » : plural, avec le séparateur des milliers."""
    return "%s %s" % (thousands(n), i18n.form(n, one, many))


def share_text(x):
    """Une part en pourcentage, « < 1 % » plutôt que « 0 % » pour ce qui existe."""
    if x is None:
        return "–"
    return ("< %s" % i18n.percent(1)) if 0 < x < 0.005 else i18n.percent(round(x * 100))


def code_palette(languages):
    """{langage: n° de couleur} pour les langages nommés du projet (1 à CODE_COLORS) ; les autres prennent 0."""
    named = [l["name"] for l in languages if l["share"] is not None and l["share"] >= 0.01][:CODE_COLORS]
    return dict((name, i + 1) for i, name in enumerate(named))


def code_parts(languages, colors):
    """[(nom, lignes, part, n° de couleur)] dans l'ordre des couleurs du projet, « Autres » à la fin."""
    named = sorted([l for l in languages if l["name"] in colors], key=lambda l: colors[l["name"]])
    rest = [l for l in languages if l["name"] not in colors]
    parts = [(l["name"], l["lines"], l["share"], colors[l["name"]]) for l in named]
    if rest:
        lines = sum(l["lines"] for l in rest)
        share = sum(l["share"] or 0 for l in rest)
        parts.append((_("Other") if len(rest) > 1 else rest[0]["name"], lines, share, 0))
    return parts


def code_bar(parts, fine=False, label=None, unit=None):
    """La répartition en une barre : une part par langage (ou par auteur), 2 px d'écart, le titre de chaque part au survol."""
    label = label or _("Languages")
    unit = unit or _("lines")
    spans = "".join('<span style="flex-grow:%d;background:var(--l%d)" title="%s"></span>'
                    % (lines, color, e(_("%s: %s %s (%s)") % (name, thousands(lines), unit, share_text(share))))
                    for name, lines, share, color in parts if lines > 0)
    label = _("%s: %s") % (label, ", ".join("%s %s" % (name, share_text(share)) for name, _lines, share, _c in parts))
    return '<div class="langues%s" role="img" aria-label="%s">%s</div>' % (" fin" if fine else "", e(label), spans)


CONTRIB_CHIPS = (("7", N_("7 d")), ("30", N_("30 d")), ("90", N_("90 d")), ("365", N_("1 year")), ("debut", N_("Since the beginning")))  # i18n-ok : clés = valeurs de contrib= des adresses
CONTRIB_SPANS = {"7": N_("Over 7 d"), "30": N_("Over 30 d"), "90": N_("Over 90 d"), "365": N_("Over 1 year")}  # i18n-ok : clés = valeurs de contrib=


def date_year(ts):
    """« 1er décembre 2026 » / « December 1, 2026 »."""
    return i18n.date_text(ts, year=True)


def iso_day(text):
    """« 2026-11-01 » -> « 1er novembre 2026 »."""
    y, m, d = (int(x) for x in text.split("-"))
    return i18n.date_text(datetime.date(y, m, d), year=True)


def contrib_span(contrib, first_ts=None):
    """La plage des contributeurs en toutes lettres, avec sa majuscule : « Sur 30 j », « Du 1er novembre 2026 au… »."""
    key = contrib.get("key") or "debut"  # i18n-ok : valeur de contrib= par défaut
    if key == "dates":
        du, au = contrib.get("du"), contrib.get("au")  # i18n-ok : paramètres de l'adresse
        if du and au:
            return _("From %s to %s") % (iso_day(du), iso_day(au))
        return (_("Since %s") % iso_day(du)) if du else (_("Until %s") % iso_day(au))
    if key in CONTRIB_SPANS:
        return _(CONTRIB_SPANS[key])  # i18n-ok : vient de N_()
    return _("Since the first commit, on %s") % date_year(first_ts) if first_ts else _("Since the first commit")


def contrib_query(contrib):
    """La plage des contributeurs à garder dans les liens de la page : « &contrib=30 », « &du=…&au=… », rien par défaut."""
    key = (contrib or {}).get("key") or "debut"  # i18n-ok : valeur de contrib= par défaut
    if key == "dates":
        return "".join("&%s=%s" % (k, urllib.parse.quote(contrib[k])) for k in ("du", "au") if contrib.get(k))  # i18n-ok : paramètres de l'adresse
    return "" if key == "debut" else "&contrib=%s" % urllib.parse.quote(key)  # i18n-ok : valeur de contrib=


def contrib_switch(base, periode, contrib, name=None):
    """Le choix de la plage des contributeurs : cinq liens, et des dates au choix (formulaire GET, rien n'est modifié).
    name : sur la page d'un contributeur, son nom, gardé dans les liens et le formulaire (sans retour à la section)."""
    key = contrib.get("key") or "debut"  # i18n-ok : valeur de contrib= par défaut
    who = "&nom=" + urllib.parse.quote(name) if name is not None else ""  # i18n-ok : paramètre de l'adresse
    anchor = "" if name is not None else "#contributeurs"  # i18n-ok : ancre de la page
    links = "".join('<a href="%s"%s>%s</a>' % (e("%s?periode=%s%s%s%s" % (base, periode, who, "" if k == "debut" else "&contrib=" + k, anchor)),
                                              ' aria-current="page"' if k == key else "", e(_(label))) for k, label in CONTRIB_CHIPS)  # i18n-ok : vient de N_()
    today = datetime.date.today().isoformat()
    form = ('<details class="contrib-dates"%s><summary>%s</summary>'
            '<form method="get" action="%s%s"><input type="hidden" name="periode" value="%s">%s'
            '<label>%s<input class="saisie" type="date" name="du" value="%s" max="%s"></label>'
            '<label>%s<input class="saisie" type="date" name="au" value="%s" max="%s"></label>'
            '<button class="bouton" type="submit">%s</button></form></details>'
            % (" open" if key == "dates" else "", _("Pick dates"), e(base), anchor, e(periode),
               '<input type="hidden" name="nom" value="%s">' % e(name) if name is not None else "",
               p_("date range", "From"), e(contrib.get("du") or ""), today,  # i18n-ok : paramètre de l'adresse
               p_("date range", "To"), e(contrib.get("au") or ""), today, _("Show")))  # i18n-ok : paramètre de l'adresse
    return '<nav class="periode gauche" aria-label="%s">%s</nav>%s' % (_("Contributors range"), links, form)


def contrib_part(code, contrib, slug, periode):
    """Les contributeurs sur leur plage : le choix de la plage, la répartition des lignes ajoutées entre tous, puis
    chacun. La couleur d'une personne vient de son rang depuis le premier commit : elle ne change pas avec la plage."""
    base = "/p/%s/statistiques" % slug  # i18n-ok : adresse
    span = contrib_span(contrib, code.get("first_ts"))
    out = ['<h3 class="groupe-titre" id="contributeurs">%s</h3>' % _("Contributors"), contrib_switch(base, periode, contrib)]
    per, people = code["period"], code["contributors"]
    if not per["commits"]:
        out.append('<p class="stat-note">%s</p>' % (_("No commits %s.") % e(span[:1].lower() + span[1:])))
        return "".join(out)
    out.append('<p class="stat-note">%s</p>'
               % (_("%s: %s by %s, %s and %s lines of code.")
                  % (e(span), count(per["commits"], "commit", "commits"), plural(per["authors"], "author", "authors"),
                     '<span class="code-plus">%s</span>' % nb("+" + thousands(per["added"])),
                     '<span class="code-moins">%s</span>' % nb("−" + thousands(per["deleted"])))))
    colors = dict((name, i + 1) for i, name in enumerate((code.get("ranking") or [])[:CODE_COLORS]))
    named = sorted([c for c in people if c["name"] in colors and c["added"] > 0], key=lambda c: colors[c["name"]])
    rest = [c for c in people if c["name"] not in colors and c["added"] > 0]
    parts = [(c["name"], c["added"], c["share"], colors[c["name"]]) for c in named]
    if rest:
        parts.append((_("Other") if len(rest) > 1 else rest[0]["name"], sum(c["added"] for c in rest),
                      sum(c["share"] or 0 for c in rest), 0))
    rows = []
    for c in people[:10]:
        detail = count(c["commits"], "commit", "commits")
        if c["share"] is not None:
            detail = _("%s · %s of the lines added") % (detail, share_text(c["share"]))
        href = "%s/contributeur?periode=%s&nom=%s%s" % (base, periode, urllib.parse.quote(c["name"]), contrib_query(contrib))  # i18n-ok : adresse
        rows.append('<li class="va"><span class="pastille-l" style="background:var(--l%d)"></span><div><div class="code-ligne">'
                    '<a class="nom" href="%s">%s</a><span class="val"><span class="code-plus">%s</span> <span class="code-moins">%s</span>'
                    '</span></div><p class="code-detail">%s</p></div>%s</li>'
                    % (colors.get(c["name"], 0), e(href), e(c["name"]), nb("+" + thousands(c["added"])),
                       nb("−" + thousands(c["deleted"])), glue(detail), VA))
    more = ('<p class="stat-note">%s</p>' % (_("And %s, in “Other”.") % plural(len(people) - 10, "other author", "other authors"))
            if len(people) > 10 else "")
    out.append('<div class="code-carte">%s<ol class="contrib-liste">%s</ol>%s</div>'
               % (code_bar(parts, label=_("Lines added"), unit=_("lines added")) if parts else "", "".join(rows), more))
    return "".join(out)


PAGE_COMMITS = 100
OUT = ic("sortie", "va-signe")  # i18n-ok : nom d'icône  # le signe d'une rangée qui mène hors d'Helie (GitHub)


def day_year(ts):
    """« vendredi 11 décembre 2026 »."""
    return i18n.date_text(ts, weekday=True, year=True)


def contributor_page(slug, data, contrib, periode, page_no=1, glob=None, now=None):
    """Les commits d'un contributeur sur sa plage, du plus récent au plus ancien, par jour et par pages de PAGE_COMMITS ;
    chacun mène à sa page chez l'hébergeur (GitHub…). data : codestats.author_commits."""
    now = now or time.time()
    name = data.get("name") or ""
    contrib = contrib or {"key": "debut"}
    back = "/p/%s/statistiques?periode=%s%s#contributeurs" % (slug, periode, contrib_query(contrib))  # i18n-ok : adresse
    out = [header(back, _("Statistics"), name)]
    state = data.get("state")
    if state == "none":
        out.append('<ul class="lignes haut">%s</ul>' % notice("autre", _("No git repository in this project's folder")))  # i18n-ok : "autre" est le genre de notice()
    elif state == "pending":
        out.append('<ul class="lignes haut">%s</ul>' % notice("run", _("Reading the commits"),
                                                                _("The page updates itself in a few seconds.")))
    elif state == "error":
        out.append('<ul class="lignes haut">%s</ul>' % notice("bad", _("The commits could not be read"), e(data.get("note") or "")))
    else:
        base = "/p/%s/statistiques/contributeur" % slug  # i18n-ok : adresse
        out.append('<div class="haut-contrib">%s</div>' % contrib_switch(base, periode, contrib, name))
        span = contrib_span(contrib, data.get("first_ts"))
        per, commits = data["period"], data["commits"]
        if data.get("rank") is None:
            out.append('<p class="stat-note">%s</p>' % (_("No commits by %s in this project's repositories.") % e(name)))
        elif not commits:
            out.append('<p class="stat-note">%s</p>' % (_("No commits %s.") % e(span[:1].lower() + span[1:])))
        else:
            color = data["rank"] + 1 if data["rank"] < CODE_COLORS else 0
            out.append('<p class="stat-note contrib-resume"><span class="pastille-l" style="background:var(--l%d)"></span>'
                       '<span>%s</span></p>'
                       % (color, _("%s: %s, %s and %s lines of code.")
                          % (e(span), count(per["commits"], "commit", "commits"),
                             '<span class="code-plus">%s</span>' % nb("+" + thousands(per["added"])),
                             '<span class="code-moins">%s</span>' % nb("−" + thousands(per["deleted"])))))
            pages = max(1, (len(commits) + PAGE_COMMITS - 1) // PAGE_COMMITS)
            page_no = min(max(1, page_no), pages)
            shown = commits[(page_no - 1) * PAGE_COMMITS:page_no * PAGE_COMMITS]
            several = len(set(c["repo"] for c in commits)) > 1
            day, rows = None, []

            def flush():
                if rows:
                    out.append('<h2 class="groupe-titre jour-commits">%s</h2><ol class="stat-top commit-liste">%s</ol>'
                               % (e(day), "".join(rows)))

            for c in shown:
                d = day_year(c["ts"])
                if d != day:
                    flush()
                    day, rows = d, []
                bits = ([c["repo"]] if several else []) + [clock(c["ts"])]
                lines = ('<span class="code-plus">%s</span> <span class="code-moins">%s</span>'
                         % (nb("+" + thousands(c["added"])), nb("−" + thousands(c["deleted"])))
                         if c["added"] or c["deleted"] else _("no lines of code"))
                detail = '%s · <span class="commit-sha">%s</span> · %s' % (glue(" · ".join(bits)), e(c["sha"][:7]), lines)
                title = e(c["subject"] or c["sha"][:7])
                if c.get("url"):
                    rows.append('<li class="va"><div><a class="commit-titre" href="%s" target="_blank" rel="noopener noreferrer">%s</a>'
                                '<p class="code-detail">%s</p></div>%s</li>' % (e(c["url"]), title, detail, OUT))
                else:
                    rows.append('<li><p class="commit-titre">%s</p><p class="code-detail">%s</p></li>' % (title, detail))
            flush()
            if pages > 1:
                def link(n, text):
                    return '<a class="lien-discret" href="%s">%s</a>' % (e("%s?periode=%s&nom=%s%s&page=%d" % (
                        base, periode, urllib.parse.quote(name), contrib_query(contrib), n)), text)
                first = (page_no - 1) * PAGE_COMMITS + 1
                out.append('<nav class="pages-commits" aria-label="%s">%s<span class="stat-note">%s</span>%s</nav>'
                           % (_("Commit pages"), link(page_no - 1, _("Newer commits")) if page_no > 1 else "<span></span>",
                              nb(_("%s–%s of %s") % (thousands(first), thousands(first + len(shown) - 1), thousands(len(commits)))),
                              link(page_no + 1, _("Older commits")) if page_no < pages else "<span></span>"))
            if not any(c.get("url") for c in commits):
                out.append('<p class="stat-note">%s</p>'
                           % _("These repositories have no known GitHub, GitLab or Bitbucket address: the commits lead nowhere."))
    pending = state == "pending"
    return page("%s · %s" % (name, slug), "\n".join(out), glob or None, refresh=3 if pending else 0, script=True, now=now)


def code_block(code, periode, slug="", contrib=None):
    """La section « Code » de la page des statistiques d'un projet ; '' si le projet n'a aucun dépôt git. contrib : la
    plage des contributeurs (front.contrib_range ; None : depuis le premier commit)."""
    if not code or code.get("state") == "none":
        return ""
    head = '<h2 class="groupe-titre">%s</h2>' % _("Code")
    if code["state"] == "pending":
        return ('<section class="groupe" id="code">%s<ul class="lignes">%s</ul></section>'
                % (head, notice("run", _("Counting the lines"), _("The page updates itself in a few seconds."))))
    if code["state"] == "error":
        return ('<section class="groupe" id="code">%s<ul class="lignes">%s</ul></section>'
                % (head, notice("bad", _("The code could not be counted"), e(code.get("note") or ""))))
    langs, repos = code["languages"], code["repos"]
    colors = code_palette(langs)
    parts = code_parts(langs, colors)
    lines = code["lines"]
    one = repos[0] if len(repos) == 1 and not repos[0]["error"] else None
    sub = [plural(len(repos), "repository", "repositories") if len(repos) > 1 else "",
           (_("%s · last commit %s") % (one["branch"], date_long(one["last_ts"]))) if one and one["last_ts"] else "",
           count(code["files"], "file", "files")]
    if lines and code.get("tests"):
        sub.append(_("including %s lines of tests (%s)") % (thousands(code["tests"]), share_text(code["tests"] / float(lines))))
    out = ['<div class="code-carte"><p class="code-total"><strong>%s</strong>%s</p><p class="code-sous">%s</p>'
           % (nb(thousands(lines)), i18n.form(lines, "line of code", "lines of code"), glue(" · ".join(s for s in sub if s)))]
    if lines:
        out.append(code_bar(parts))
        out.append('<ul class="langues-legende">%s</ul>' % "".join(
            '<li><span class="pastille-l" style="background:var(--l%d)"></span><span class="nom">%s</span><span class="part">%s</span></li>'
            % (color, e(name), nb(share_text(share))) for name, _lines, share, color in parts))
    other = code["other"]
    extra = []
    if other["doc"]:
        extra.append(_("%s lines of documentation") % thousands(other["doc"]))
    if other["data"]:
        extra.append(_("%s lines of data and settings") % thousands(other["data"]))
    if extra:
        out.append('<p class="stat-note">%s</p>' % (_("Not code: %s.") % glue(", ".join(extra))))
    if langs:
        out.append(chart_numbers(stats_table([_("Language"), _("Lines"), _("Files"), _("Share")],
                                             [[l["name"], thousands(l["lines"]), thousands(l["files"]), share_text(l["share"])] for l in langs])))
    out.append("</div>")

    if len(repos) > 1:
        rows = []
        for r in repos:
            if r["error"]:
                detail = "%s · %s" % (r["branch"], r["error"])
                rows.append('<li><div class="code-ligne"><span class="nom">%s</span><span class="val">–</span></div>'
                            '<p class="code-detail">%s</p></li>' % (e(r["name"]), e(detail)))
                continue
            bits = [r["branch"]]
            if r["last_ts"]:
                bits.append(_("last commit %s") % date_long(r["last_ts"]))
            if r["share"] is not None:
                bits.append(_("%s of the project") % share_text(r["share"]))
            rp = code_parts(r["languages"], colors)
            biggest = sorted(rp, key=lambda x: (x[3] == 0 and x[0] == _("Other"), -x[1]))[:3]  # « Other » en dernier
            langs_txt = ", ".join("%s %s" % (name, share_text(share)) for name, _l, share, _c in biggest)
            if r["lines"] and r.get("tests"):
                langs_txt += (" · " if langs_txt else "") + _("tests %s") % share_text(r["tests"] / float(r["lines"]))
            rows.append('<li><div class="code-ligne"><span class="nom">%s</span><span class="val">%s</span></div>'
                        '<p class="code-detail">%s</p>%s%s</li>'
                        % (e(r["name"]), nb(thousands(r["lines"])), glue(" · ".join(bits)),
                           code_bar(rp, fine=True) if r["lines"] else "",
                           '<p class="code-detail">%s</p>' % glue(langs_txt) if langs_txt else ""))
        out.append('<h3 class="groupe-titre">%s</h3><ol class="stat-top code-liste">%s</ol>' % (_("Lines per repository"), "".join(rows)))
    else:
        r = repos[0]
        if r["error"]:
            out.append('<p class="stat-note">%s</p>' % (_("%s: %s.") % (e(r["branch"]), e(r["error"]))))

    out.append(contrib_part(code, contrib or {"key": "debut"}, slug, periode))
    branches = sorted(set(r["branch"] for r in repos if r["branch"]))
    out.append('<p class="stat-note">%s</p>' % e(
        (_("Branch counted: %s, as this computer last fetched it.") if len(branches) == 1 else
         _("Branches counted: %s, as this computer last fetched them.")) % ", ".join(branches)))
    out.append('<p class="stat-note">%s</p>'
               % _("A line of code is a non-empty line of a code file, comments included, leaving out copied dependencies, "
                   "generated files and binaries. Contributors: lines added and removed per commit author, merges excluded; "
                   "children commit with this computer's git identity."))
    return '<section class="groupe" id="code">%s%s</section>' % (head, "".join(out))


# ---------------------------------------------------------------------------
# Marge de la semaine : verdict, seuil de lancement, graphique et lignes par compte (stats.consumption)
# ---------------------------------------------------------------------------
def fr(x, digits=1):
    """Nombre à la française : 8,6 ; entier sans décimale ; un tiret si on ne sait pas."""
    if x is None:
        return "–"
    if abs(x - round(x)) < 10 ** -digits / 2:
        return str(int(round(x)))
    return i18n.decimal(x, digits)


def hhmm(ts):
    return datetime.datetime.fromtimestamp(ts).strftime("%H:%M")


def when_long(ts):
    """« samedi 12 décembre vers 14:00 » (jamais relatif)."""
    return _("%s around %s") % (i18n.date_text(ts, weekday=True), hhmm(ts))


def when_rel(ts, now):
    """« aujourd'hui vers 13:20 », « demain vers 03:10 », sinon la date en toutes lettres."""
    gap = (datetime.datetime.fromtimestamp(ts).date() - datetime.datetime.fromtimestamp(now).date()).days
    if gap == 0:
        return _("today around %s") % hhmm(ts)
    if gap == 1:
        return _("tomorrow around %s") % hhmm(ts)
    return when_long(ts)


def table_stamp(ts):
    """« dim. 6 déc. 14:00 »."""
    return "%s %s" % (i18n.date_text(ts, weekday=True, short=True), hhmm(ts))


def account_ref(a):
    """« 2 (perso) » ou « 2 » : le numéro du compte, avec son nom s'il en a un."""
    label = str(a.get("label") or "").strip()
    return "%s%s" % (a.get("number"), " (%s)" % label if label else "")


def children_word(n):
    return plural0(n, "launched child", "launched children")


def thin_points(points, gap):
    """Au plus un point par `gap` secondes ; le premier et le dernier restent."""
    out = []
    for i, p in enumerate(points):
        if i == 0 or i == len(points) - 1 or p[0] - out[-1][0] >= gap:
            out.append(p)
    return out


def threshold_text(launch):
    how = (_("set by you") if launch.get("mode") == "fixe"  # i18n-ok : valeur de mode de l'API, identifiant
           else _("automatic, for %s") % children_word(launch.get("open") or 0))
    return "%s (%s)" % (i18n.percent(int(launch.get("threshold") or 0)), how)


def seg_hits_box(p, q, b, pad=0.0):
    """Le segment p-q touche-t-il la boîte b = (x0, y0, x1, y1), élargie de `pad` ? (Liang-Barsky)"""
    x0, y0, x1, y1 = b[0] - pad, b[1] - pad, b[2] + pad, b[3] + pad
    dx, dy = q[0] - p[0], q[1] - p[1]
    lo, hi = 0.0, 1.0
    for d, lim in ((-dx, p[0] - x0), (dx, x1 - p[0]), (-dy, p[1] - y0), (dy, y1 - p[1])):
        if d == 0:
            if lim < 0:
                return False
            continue
        t = lim / d
        if d < 0:
            lo = max(lo, t)
        else:
            hi = min(hi, t)
        if lo > hi:
            return False
    return True


def chart_marge(a, launch, now):
    """La semaine du compte actif : son pourcentage mesuré (trait plein), estimé (pointillé fin), la projection et le seuil."""
    series = [p for p in (a.get("series") or []) if len(p) >= 2]
    if len(series) < 2 or a.get("reset") is None or a.get("pct") is None:
        return ""
    t0, t1 = a["reset"] - 7 * 86400, a["reset"]
    top = launch.get("threshold") or 0
    pct_now = a["pct"]
    left, right, y0, base = 26.0, 318.0, 14.0, 130.0

    def x_of(t):
        return left + (right - left) * min(max((t - t0) / float(t1 - t0), 0.0), 1.0)

    def y_of(v):
        return base - (base - y0) * min(max(v, 0.0), 100.0) / 100.0

    account = account_ref(a)
    label = _("Weekly limit for account %s: %d%% used, threshold %d%% (%s), reset %s") % (
        account, round(pct_now), top, _("below the threshold") if pct_now < top else (_("at the threshold") if pct_now == top else _("threshold exceeded")),
        when_long(t1))
    proj = a.get("projection")
    if a.get("at_limit"):
        label += ". " + _("At the current pace, the threshold will be reached %s") % when_rel(a["at_limit"], now)
    out = ['<svg viewBox="0 0 320 160" role="img" aria-label="%s">' % e(label)]
    for v in (0, 50, 100):
        out.append('<line class="g-grille" x1="%.1f" x2="%.1f" y1="%.1f" y2="%.1f"/><text class="g-txt" x="%.1f" y="%.1f" text-anchor="end">%d</text>'
                   % (left, right, y_of(v), y_of(v), left - 6, y_of(v) + 4, v))
    # Les jours : une zone de survol et une graduation par jour ; le nom du jour s'il a la place.
    measured = [p for p in series if len(p) > 2 and p[2]]
    day = datetime.datetime.fromtimestamp(t0).date()
    last_day = datetime.datetime.fromtimestamp(t1).date()
    while day <= last_day:
        start = datetime.datetime.combine(day, datetime.time()).timestamp()
        end = datetime.datetime.combine(day + datetime.timedelta(days=1), datetime.time()).timestamp()
        day += datetime.timedelta(days=1)
        a0, a1 = max(t0, start), min(t1, end)
        if a1 <= a0:
            continue
        x0, x1 = x_of(a0), x_of(a1)
        if start > t0:
            out.append('<line class="g-grille" x1="%.1f" x2="%.1f" y1="%.1f" y2="%.1f"/>' % (x0, x0, base, base + 4))
        if x1 - x0 >= 26:
            out.append('<text class="g-txt" x="%.1f" y="%.1f" text-anchor="middle">%s</text>'
                       % ((x0 + x1) / 2.0, base + 18, e(i18n.day_name(datetime.datetime.fromtimestamp(start).weekday(), short=True))))
        mine = [p for p in measured if a0 <= p[0] < a1 or (a1 == t1 and p[0] == t1)]
        label_day = i18n.date_text(start, weekday=True, short=True)
        if a0 <= now < a1 or (a1 == t1 and now >= t1):
            # Le jour courant : le point du présent n'est pas un relevé, on le dit à côté du dernier relevé.
            seen = [p for p in mine if p is not series[-1]] or [p for p in mine if p is series[-1]]
            title = (_("%s: %d%% now (last reading %d%% at %s)") % (label_day, round(pct_now), round(seen[-1][1]), hhmm(seen[-1][0]))
                     if seen else _("%s: %d%% now (no reading yet today)") % (label_day, round(pct_now)))
        elif mine:
            title = _("%s: %d%% at %s") % (label_day, round(mine[-1][1]), hhmm(mine[-1][0]))
        elif a0 > now:
            title = _("%s: upcoming") % label_day
        else:
            title = _("%s: not measured") % label_day
        out.append('<g class="g-col" tabindex="0"><title>%s</title><rect class="g-zone" x="%.1f" y="%.1f" width="%.1f" height="%.1f"/></g>'
                   % (e(title), x0, y0 - 10, x1 - x0, base - y0 + 40))
    # Le seuil appliqué : un trait discret ; son étiquette est posée avec les autres, plus bas.
    ty = y_of(top)
    out.append('<line class="g-grille" stroke-dasharray="2 3" style="stroke:var(--texte-3)" x1="%.1f" x2="%.1f" y1="%.1f" y2="%.1f"/>'
               % (left, right, ty, ty))
    # Le tracé : plein entre deux relevés proches, pointillé fin ailleurs.
    pts = thin_points(series, 1800)
    runs = []
    for p, q in zip(pts, pts[1:]):
        solid = len(p) > 2 and len(q) > 2 and p[2] and q[2] and q[0] - p[0] <= 7200
        if runs and runs[-1][0] == solid:
            runs[-1][1].append(q)
        else:
            runs.append((solid, [p, q]))
    estimated = False
    for solid, run in runs:
        d = "".join("%s%.1f %.1f" % ("M" if i == 0 else "L", x_of(p[0]), y_of(p[1])) for i, p in enumerate(run))
        out.append('<path class="%s" d="%s"/>' % ("g-ligne" if solid else "g-estime", d))
        estimated = estimated or not solid
    px, py = x_of(series[-1][0]), y_of(series[-1][1])
    line_proj = []
    if proj and len(proj) >= 2:
        line_proj = [(x_of(p[0]), y_of(p[1])) for p in proj]
        out.append('<path class="g-ref" d="%s"/>' % "".join("%s%.1f %.1f" % ("M" if i == 0 else "L", x, y) for i, (x, y) in enumerate(line_proj)))
    out.append('<circle class="g-pt" cx="%.1f" cy="%.1f" r="4"/>' % (px, py))
    # Étiquettes directes : la première position libre parmi les candidates. Une boîte (6,4 px par caractère, 15 px de haut)
    # ne doit toucher ni une autre étiquette, ni le point, ni le trait du seuil, ni la ligne 100, ni la courbe, ni la projection.
    avoid = [(px - 8, py - 8, px + 8, py + 8), (left, y0 - 1, right, y0 + 1), (left, ty - 1, right, ty + 1),
             (left, base + 6, right, base + 22)]  # le point, la ligne 100, le seuil, les noms des jours
    strokes = [[(x_of(p[0]), y_of(p[1])) for p in run] for _s, run in runs] + ([line_proj] if line_proj else [])

    def place(text, cands, cls="g-fort", optional=False):
        w = 6.4 * len(text)

        def box(k):
            x0 = k[1] - w if k[0] == "end" else k[1]
            return (x0, k[2] - 11, x0 + w, k[2] + 4)

        def free(k):
            b = box(k)
            return (b[0] >= left - 2 and b[2] <= right + 2 and b[1] >= y0 - 8 and b[3] <= base + 12
                    and not any(b[0] < r[2] and b[2] > r[0] and b[1] < r[3] and b[3] > r[1] for r in avoid)
                    and not any(seg_hits_box(p, q, b, 1.5) for st in strokes for p, q in zip(st, st[1:])))
        k = next((k for k in cands if free(k)), None)
        if k is None:
            if optional:
                return ""
            k = next((k for k in cands if box(k)[0] >= left - 2 and box(k)[2] <= right + 2), cands[0])
        avoid.append(box(k))
        return '<text class="%s" x="%.1f" y="%.1f" text-anchor="%s">%s</text>' % (
            " ".join(["g-txt", "g-val", cls, "g-halo"]).replace("  ", " "), k[1], k[2], k[0], e(text))

    near = [("end", px - 6, py - 9), ("start", px + 8, py + 16), ("end", px - 9, py + 4), ("start", px + 9, py + 4),
            ("end", px - 6, py + 18), ("start", px + 8, py - 9)]
    near += [(a, px + sx * dx, py + dy) for dy in (-22, 30, -36, 44) for a, sx in (("end", -1), ("start", 1)) for dx in (6, 24, 48)]
    out.append(place(i18n.percent(round(pct_now)), near))
    out.append(place(_("threshold %s") % i18n.percent(top), [("end", right, ty - 5), ("end", right, ty + 14), ("start", left + 4, ty - 5),
                                           ("start", left + 4, ty + 14), ("end", right - 60, ty - 5), ("end", right - 60, ty + 14),
                                           ("start", (left + right) / 2.0 - 25, ty - 5), ("start", (left + right) / 2.0 - 25, ty + 14)],
                     cls=""))
    if line_proj:
        cands = []
        for f in (1.0, 0.85, 0.7, 0.55, 0.4, 0.25):
            qx, qy = px + (line_proj[-1][0] - px) * f, py + (line_proj[-1][1] - py) * f
            for dy in (-6, 16, -16, 26):
                cands += [("end", qx - 6, qy + dy), ("start", qx + 4, qy + dy), ("start", qx - 50, qy + dy)]
        out.append(place(_("at the current pace"), cands, optional=True))
    out.append("</svg>")
    # Le tableau : les relevés, au plus un toutes les 6 h, plus le dernier ; jamais deux lignes au même libellé.
    rows = []
    for p in thin_gap(measured, 6 * 3600):
        lab = table_stamp(p[0])
        row = [lab, i18n.percent(round(p[1]))]
        if rows and rows[-1][0] == lab:
            rows[-1] = row
        else:
            rows.append(row)
    note = '<p class="stat-note">%s</p>' % _("Thin dotted line: no reading over this stretch.") if estimated else ""
    return ('<figure class="graph"><figcaption>%s</figcaption>%s%s%s</figure>'
            % (_("Weekly limit: account %s, from %s to %s") % (e(account), e(date_long(t0)), e(date_long(t1))), "".join(out), note,
               chart_numbers(stats_table([_("Reading"), _("Used")], rows)) if rows else ""))


def thin_gap(points, gap):
    """Au plus un point par `gap` secondes, le dernier toujours gardé."""
    out = []
    for i, p in enumerate(points):
        if i == 0 or p[0] - out[-1][0] >= gap:
            out.append(p)
        elif i == len(points) - 1:
            out.append(p)
    return out


def marge_threshold(launch, can_act, token):
    """Le seuil d'arrêt des lancements : le formulaire pour qui peut agir, sinon la valeur appliquée en texte."""
    if not launch:
        return ""
    note = ""
    if launch.get("auto_switch") is True:
        note = '<p class="marge-texte">%s</p>' % glue(_(
            "Launch stop threshold: not applied while the automatic account switch is on. The coordinators launch up to "
            "the parallelism set for each project, and the switch moves to another account before the limit. The threshold "
            "below applies again if you turn the switch off."))
        if not isinstance(launch.get("threshold"), (int, float)) or isinstance(launch.get("threshold"), bool):
            return note
    cost = launch.get("cost")
    rule = _("Automatic: we keep enough to finish each launched child, plus the next one, with a %d%% margin: "
             "threshold = 100 − (launched children + 1) × %s%% × %s.") % (round(((launch.get("safety") or 1.5) - 1) * 100), fr(cost),
                                                                          fr(launch.get("safety") or 1.5))
    if launch.get("cost_default"):
        rule += " " + _("Cost per task: default value, for lack of a measurement.")
    if not can_act:
        return note + '<p class="marge-texte">%s</p><p class="stat-note">%s</p>' % (_("Launch stop threshold: %s.") % glue(threshold_text(launch)), glue(rule))
    fixed = launch.get("fixed") if isinstance(launch.get("fixed"), int) else launch.get("suggested")
    fixed = fixed if isinstance(fixed, int) and 50 <= fixed <= 100 else 90
    auto = launch.get("mode") != "fixe"  # i18n-ok : valeur de mode de l'API, identifiant
    return note + ('<form class="marge-form" method="post" action="/marge/seuil"><input type="hidden" name="token" value="%s">'
            '<fieldset><legend>%s</legend>'
            '<label class="coche"><input type="radio" name="mode" value="auto"%s><span>%s</span></label>'  # i18n-ok : valeurs de formulaire
            '<label class="coche"><input type="radio" name="mode" value="fixe"%s><span>%s'  # i18n-ok : valeur de formulaire
            '<input class="marge-nombre" type="number" name="valeur"%s step="1" inputmode="numeric" value="%d" '
            'aria-label="%s">%%</span></label></fieldset>'
            '<p class="stat-note">%s</p>'
            '<div class="rangee"><button class="bouton" type="submit">%s</button></div></form>'
            % (e(token), _("Launch stop threshold"), " checked" if auto else "",
               _("Automatic — suggested now: %s") % glue(_("%d%% for %s") % (launch.get("suggested") or 0, children_word(launch.get("open") or 0))),
               "" if auto else " checked", _("Fixed:"), "" if auto else ' min="50" max="100"', fixed,
               _("Fixed threshold, in percent"), glue(rule), _("Save")))


def marge_lines(a, launch, now):
    """Les phrases d'un compte (HTML déjà prêt)."""
    out = []
    pct_now, reset = a.get("pct"), a.get("reset")
    if reset is not None:
        out.append(_("Reset %s, in %s.") % (glue(when_long(reset)), glue(lapse(reset - now))))
    top = launch.get("threshold") if launch else None
    rate = a.get("rate")
    if a.get("active") and pct_now is not None:
        if rate is not None:
            if a.get("basis") == "recent" and a.get("recent_hours"):
                hours = int(round(a["recent_hours"]))
                week = a.get("rate_week")
                if hours <= 1:
                    text = (_("Pace: %s%% per hour over the last hour (weekly average: %s%%).") % (fr(rate), fr(week)) if week is not None
                            else _("Pace: %s%% per hour over the last hour.") % fr(rate))
                else:
                    text = (_("Pace: %s%% per hour over the last %d hours (weekly average: %s%%).") % (fr(rate), hours, fr(week)) if week is not None
                            else _("Pace: %s%% per hour over the last %d hours.") % (fr(rate), hours))
            else:
                text = _("Pace: %s%% per hour on average since the reset.") % fr(rate)
            out.append(glue(text))
        if pct_now >= 100:
            out.append(glue(_("Limit reached.")))
        elif top is not None and pct_now >= top:
            tail = (_("Hits 100%% %s.") % when_rel(a["at_full"], now)) if a.get("at_full") else (
                _("Stays under 100%% until the reset.") % () if rate is not None else "")
            out.append(glue((_("Threshold reached.") if pct_now == top else _("Threshold exceeded.")) + " " + tail).strip())
        elif top is not None and rate is not None:
            if a.get("at_limit"):
                if a.get("at_full"):
                    text = _("Reaches the %d%% threshold %s, then 100%% %s.") % (top, when_rel(a["at_limit"], now), when_rel(a["at_full"], now))
                else:
                    text = _("Reaches the %d%% threshold %s. Stays under 100%% until the reset.") % (top, when_rel(a["at_limit"], now))
            else:
                text = _("Stays under the threshold until the reset.")
            out.append(glue(text))
    if a.get("usable") and pct_now is not None and a.get("room_limit") is not None and top is not None:
        room = (fr(a["room_limit"]), top, fr(a.get("room_full")))
        n, opened = a.get("can_launch"), (launch or {}).get("open") or 0
        if n is not None and a.get("active"):
            already = (" " + (_("(%d already launched)") if opened == 1 else p_("plural", "(%d already launched)")) % opened) if opened else ""
            if n >= 1:
                text = _("Margin: %s%% before the %d%% threshold, %s%% before the limit; room to launch %s%s.") % (
                    room + (plural(n, "more child", "more children"), already))
            else:
                text = _("Margin: %s%% before the %d%% threshold, %s%% before the limit; no room to launch another child%s.") % (room + (already,))
        elif n is not None and not a.get("stale"):
            if n >= 1:
                text = _("Margin: %s%% before the %d%% threshold, %s%% before the limit; room to launch %s if you switch to it.") % (
                    room + (plural(n, "child", "children"),))
            else:
                text = _("Margin: %s%% before the %d%% threshold, %s%% before the limit; no room to launch a child if you switch to it.") % room
        else:
            text = _("Margin: %s%% before the %d%% threshold, %s%% before the limit.") % room
        out.append(glue(text))
    if a.get("reset_pending"):
        out.append(glue(_("Reset, new measurement awaited.")))
    if a.get("status") == "relogin_required":
        out.append('<span class="c-rouge">%s</span>' % _("Needs reconnecting"))
    elif a.get("disabled"):
        out.append(glue(_("Disabled in claude-swap")))
    if a.get("stale") and a.get("stale_age") is not None:
        out.append(e(_("Reading from %s ago")) % nb(since(a["stale_age"])))
    return out


def marge_account(a, launch, now):
    """Une ligne par compte : jauge, statut et phrases."""
    pct_now = a.get("pct")
    title = _("Account %s") % a.get("number") + (" · %s" % a["label"] if a.get("label") else "")
    if pct_now is None:
        mark, status, bar = ring(0, "c-discret"), _("No measurement for the week."), ""
    else:
        elapsed = a.get("elapsed")
        mark = ring(pct_now, level(pct_now, elapsed))
        status = (_("%s used, %s of the week elapsed") % (nb(i18n.percent(round(pct_now))), nb(i18n.percent(round(elapsed * 100))))
                  if elapsed is not None else _("%s used") % nb(i18n.percent(round(pct_now))))
        bar = gauge_bar(pct_now, elapsed)
    lines = marge_lines(a, launch, now)
    return ('<li class="ligne">%s<h3 class="ligne-titre">%s</h3><span class="ligne-age">%s</span>'
            '<div class="ligne-statut libre">%s</div><div class="ligne-suite">%s%s</div></li>'
            % (mark, e(title), _("active") if a.get("active") else "", status, bar,
               '<div class="marge-details">%s</div>' % "".join("<p>%s</p>" % l for l in lines) if lines else ""))


def marge_section(c, can_act, token, now, saved=""):
    """La section « Marge de la semaine » de /statistiques ; jamais d'exception. saved : « fixe » ou « auto » juste
    après l'enregistrement du seuil."""
    try:
        return _marge_section(c, can_act, token, now, saved)
    except Exception:
        return ('<section class="groupe" id="marge"><h2 class="groupe-titre">%s</h2>'
                '<p class="vide">%s</p></section>' % (_("Weekly margin"), _("The weekly margin could not be displayed.")))


def _marge_section(c, can_act, token, now, saved=""):
    head = '<section class="groupe" id="marge"><h2 class="groupe-titre">%s</h2>' % _("Weekly margin")
    accounts = (c or {}).get("accounts") or []
    if not c or not any(a.get("pct") is not None for a in accounts):
        switch = ((c or {}).get("launch") or {}).get("auto_switch") is True
        return head + ('<p class="vide">%s</p>%s</section>'
                       % (_("The weekly limit is not measured (claude-swap returns nothing).") if switch else
                          _("The weekly limit is not measured (claude-swap returns nothing). The 80%% rule applies in the meantime.") % (),
                          marge_threshold((c or {}).get("launch"), can_act, token)))
    now = c.get("now") or now
    launch = c.get("launch") or {}
    v = c.get("verdict") or {}
    done = ""
    fixed = launch.get("fixed")
    if saved == "fixe" and isinstance(fixed, int):  # i18n-ok : valeur du formulaire, identifiant
        done = _("Threshold saved: %d%% (fixed).") % fixed
    elif saved == "auto":  # i18n-ok : valeur du formulaire, identifiant
        done = _("Automatic threshold saved.")
    out = [head, '<ul class="lignes haut">%s</ul>' % notice("ok", glue(done)) if done else "",
           '<div class="marge-verdict">%s<div><p class="marge-titre">%s</p><p>%s</p></div></div>'
           % (ic(*STATS_VERDICT.get(v.get("kind"), STATS_VERDICT["none"])), e(v.get("title") or ""), glue(v.get("text") or "")),
           marge_threshold(launch, can_act, token)]
    active = next((a for a in accounts if a.get("active")), None)
    if active:
        out.append(chart_marge(active, launch, now))
    out.append('<ul class="panneau" style="margin-top:var(--e6)">%s</ul>' % "".join(marge_account(a, launch, now) for a in accounts))
    cost = c.get("cost") or {}
    if cost.get("text"):
        out.append('<p class="marge-texte">%s</p>' % glue(cost["text"]))
    first = c.get("since_first")
    out.append('<p class="stat-note">%s %s</p>'
               % (glue(_("Readings every 10 minutes since %s (the recent pace appears after 2 hours of readings).") % when_long(first))
                  if first else _("Readings every 10 minutes from now on."), _("This section does not depend on the chosen period.")))
    out.append("</section>")
    return "".join(out)


def marge_project(c):
    """Le petit bloc de l'onglet d'un projet : le verdict de la marge et le lien vers la section complète."""
    try:
        v = (c or {}).get("verdict")
        if not v or not any(a.get("pct") is not None for a in (c.get("accounts") or [])):
            return ""
        return ('<div class="marge-verdict">%s<div><p class="marge-titre">%s</p><p>%s</p>'
                '<p class="marge-bas"><a href="/statistiques#marge">%s</a></p></div></div>'
                % (ic(*STATS_VERDICT.get(v.get("kind"), STATS_VERDICT["none"])), e(v.get("title") or ""), glue(v.get("text") or ""),
                   _("See the weekly margin and adjust the threshold")))
    except Exception:
        return ""


STATS_FOOT = N_("Times are when tracking detected the events, to the minute. Deleted children count in merges, not in delays.")


def stats_project(slug, st, can_act, glob, periode, now=None, consumption=None, code=None, contrib=None):
    """L'onglet « Statistiques » d'un projet. st : résultat de stats.project_stats (ou cached) ; code : résultat de
    codestats.project_code (None : pas de section « Code ») ; contrib : la plage de ses contributeurs (front.contrib_range)."""
    now = now or time.time()
    periode = st.get("periode", periode)
    base = "/p/%s/statistiques" % slug
    out = [header("/", _("All projects"), slug, settings_button(slug) if can_act else ""), tabs(slug, "statistiques"),
           period_switch(base, periode, contrib_query(contrib)), verdict_block(st), tiles(st, periode), period_line(st),
           compare_block(st) if periode in STATS_DAY else "",
           chart_columns(st["per_day"], _("PRs merged per hour") if periode in STATS_DAY else _("PRs merged per day"), now), chart_delays(st["delays"]), quality_block(st["quality"]),
           repo_block(st.get("by_repo")), code_block(code, periode, slug, contrib)]
    if st.get("longest"):
        out.append('<section class="groupe"><h2 class="groupe-titre">%s</h2>%s<p class="stat-note">%s</p></section>'
                   % (_("Longest"), top_list(st["longest"], "longest", can_act, slug),
                      _("The five tasks merged in the period that took the longest, end to end.")))
    out.append(now_block(slug, st["current"], can_act))
    out.append('<section class="groupe"><h2 class="groupe-titre">%s</h2>%s%s%s</section>'
               % (_("Usage"), marge_project(consumption), stat_rows(usage_block(st, can_act)),
                  ('<h3 class="groupe-titre">%s</h3>%s' % (_("Heaviest"), top_list(st["greediest"], "greediest", can_act, slug)))
                  if st.get("greediest") else ""))
    out.append('<p class="stat-note">%s</p>' % e(_(STATS_FOOT)))  # i18n-ok : vient de N_()
    pending = bool(code and code.get("state") == "pending")  # le comptage finit en quelques secondes : on revient le chercher
    return page(_("Statistics · %s") % slug, "\n".join(out), glob or None, refresh=3 if pending else 120, script=True, now=now,
                layout="stats")


def stats_global(st, acc, can_act, glob, periode, now=None, details=None, consumption=None, token="", saved=""):
    """La page « Statistiques » de tous les projets. st : stats.global_stats ; acc : accounts() ;
    details : {slug: project_stats}, pour les chiffres que la ligne de chaque projet n'a pas ;
    consumption : stats.consumption, pour la section « Marge de la semaine » ; token : celui du formulaire du seuil ;
    saved : « fixe » ou « auto » après l'enregistrement du seuil (la page le dit)."""
    now = now or time.time()
    periode = st.get("periode", periode)
    details = details or {}
    out = [header("/", _("All projects"), _("Statistics")), period_switch("/statistiques", periode),
           verdict_block(st, st["verdict"]["items"]), tiles(st, periode), period_line(st),
           compare_block(st) if periode in STATS_DAY else "",
           chart_columns(st["per_day"], _("PRs merged per hour, all projects") if periode in STATS_DAY else _("PRs merged per day, all projects"), now)]
    day = periode in STATS_DAY
    per_label = (_("Yesterday, same hour") if periode == "jour" else _("Day before yesterday")) if day else _("Per day")  # i18n-ok : periode == "jour" est le paramètre d'adresse
    rows = sorted(st.get("projects") or [], key=lambda r: -r["merged"])
    top = max([r["merged"] for r in rows] + [1])
    arts, table = [], []
    for r in rows:
        d = details.get(r["slug"])
        kind = r["verdict"]["kind"]
        steps = dict((s["key"], s["summary"]) for s in d["delays"]["steps"]) if d else {}
        waiting = sum(g["count"] for g in d["current"]["groups"] if g["name"] == "En attente de toi") if d else None  # i18n-ok : groupe d'overview.json
        refus = pct(d["quality"]["merge_refused"]["share"]) if d else "–"
        tok = d["usage"]["tokens"]["median"] if d else None
        per_val = (str(r["previous"]) if r.get("previous") is not None else "–") if day else dec(r["avg_per_day"])
        grid = [(_("Merged"), str(r["merged"])), (per_label, per_val),
                (_("PR → merge"), lapse(r["pr_to_merge"]["median"])), (_("End to end"), lapse(steps["e2e"]["median"]) if d else "–"),
                (_("CI failure rate"), pct(r["ci_failed_share"])), (_("Refused"), refus),
                (group_label("En attente de toi"), str(waiting) if waiting is not None else "–"),  # i18n-ok : groupe d'overview.json
                (_("Tokens per PR"), short(int(tok)) if tok is not None else "–")]
        arts.append('<article class="stat-projet"><h3 class="stat-projet-nom"><a href="/p/%s/statistiques?periode=%s">%s%s</a>'
                    '<span class="stat-etat">%s%s</span></h3>'
                    '<span class="meter" role="img" aria-label="%s"><span class="meter-fill" style="width:%d%%"></span></span>'
                    '<dl class="stat-grille">%s</dl></article>'
                    % (e(r["slug"]), periode, e(r["slug"]), VA, ic(*STATS_VERDICT.get(kind, STATS_VERDICT["none"])), e(r["verdict"]["title"]),
                       e(_("%s: %s") % (r["slug"], prs(r["merged"]))), round(100.0 * r["merged"] / top),
                       "".join("<dt>%s</dt><dd>%s</dd>" % (e(k), nb(v)) for k, v in grid)))
        table.append([r["slug"], r["merged"], per_val, lapse(r["pr_to_merge"]["median"]),
                      lapse(steps["e2e"]["median"]) if d else "–", pct(r["ci_failed_share"]), refus,
                      waiting if waiting is not None else "–", short(int(tok)) if tok is not None else "–", r["remaining"]])
    if arts:
        out.append('<section class="groupe"><h2 class="groupe-titre">%s</h2><div class="stat-projets">%s</div>'
                   '<details class="g-chiffres"><summary>%s</summary>%s</details></section>'
                   % (_("By project"), "".join(arts), _("View as table"),
                      stats_table([_("Project"), _("Merged"), per_label, _("PR → merge"), p_("table", "End to end"), _("CI failure rate"),
                                   _("Refused"), _("Waiting"), _("Tokens per PR"), _("Remaining")], table)))
    out.append('<section class="groupe"><h2 class="groupe-titre">%s</h2>%s</section>' % (_("Delays"), chart_delays(st["delays"])))
    if st.get("longest"):
        out.append('<section class="groupe"><h2 class="groupe-titre">%s</h2>%s</section>' % (_("Longest"), top_list(st["longest"], "longest", can_act)))
    out.append(marge_section(consumption, can_act, token, now, saved))
    cur = st["current"]
    rows = ['<li class="ligne">%s<span class="ligne-titre">%s</span><span class="ligne-age">%d</span></li>'
            % (sign(KIND.get(g["name"], "idle")), e(group_label(g["name"])), g["count"]) for g in cur["groups"]]
    inner = '<ul class="panneau serre">%s</ul>' % "".join(rows) if rows else ""
    op = cur["open_prs"]
    if op["count"]:
        inner += ('<ul class="panneau"><li class="ligne">%s<span class="ligne-titre">%s</span><span class="ligne-age">%s</span>'
                  '<span class="ligne-statut">%s</span></li></ul>'
                  % (ic("pr", "c-calme"), plural(op["count"], "open PR", "open PRs"),
                     nb(since(op["oldest_seconds"])) if op["oldest_seconds"] is not None else "", _("oldest")))
    out.append('<section class="groupe"><h2 class="groupe-titre">%s</h2>%s</section>'
               % (_("Now"), inner or '<p class="vide">%s</p>' % _("Nothing open.")))
    out.append('<section class="groupe"><h2 class="groupe-titre">%s</h2>%s%s</section>'
               % (_("Usage"), stat_rows(usage_block(st, can_act, True)),
                  ('<h3 class="groupe-titre">%s</h3>%s' % (_("Heaviest"), top_list(st["greediest"], "greediest", can_act))) if st.get("greediest") else ""))
    out.append('<p class="stat-note">%s</p>' % e(_(STATS_FOOT)))  # i18n-ok : vient de N_()
    return page(_("Statistics"), "\n".join(out), glob or None, refresh=120, script=True, now=now, layout="stats")


def child_chips(c):
    """Pastilles d'un enfant : seulement ce qui se touche ou se compte (PR, CI, relecture)."""
    chips = []
    pr = c.get("pr") or {}
    if pr.get("url"):
        merged = pr.get("state") == "MERGED"
        number = e(str(pr.get("number") or ""))
        draft = bool(pr.get("draft")) and not merged
        cls = "" if draft else (" p-violet" if merged else " p-vert")
        text = "%s#%s%s" % (ic("pr"), number, " " + _("draft") if draft else "")
        url = str(pr["url"])
        if url.startswith("https://"):  # la PR s'ouvre sur GitHub, dans un autre onglet
            chips.append('<a class="pastille%s" href="%s" target="_blank" rel="noopener noreferrer" aria-label="%s">%s</a>'
                         % (cls, e(url), _("Open PR %s") % number, text))
        else:
            chips.append('<span class="pastille%s">%s</span>' % (cls, text))
        if pr.get("checks") == "échec":  # i18n-ok : valeur écrite par le suivi dans overview.json
            chips.append('<span class="pastille p-rouge">%s</span>' % _("CI failed"))
        elif pr.get("checks") == "en cours":  # i18n-ok : valeur écrite par le suivi dans overview.json
            chips.append('<span class="pastille">%s</span>' % _("CI pending"))
        if pr.get("review") == "CHANGES_REQUESTED":
            chips.append('<span class="pastille p-rouge">%s</span>' % _("requested changes"))
        elif pr.get("review") == "APPROVED" and not merged:
            chips.append('<span class="pastille p-violet">%s</span>' % _("approved"))
    for w in c.get("waitsOn") or []:  # les PR dont il attend la fusion avant de reprendre
        label, url = e(pr_label(w)), str(w.get("url") or "")
        if w.get("state") == "MERGED":
            text, cls = _("%s merged") % label, " p-violet"
        elif w.get("state") == "CLOSED":
            text, cls = _("%s closed") % label, " p-rouge"
        else:
            text, cls = _("waits for %s") % label, ""
        if url.startswith("https://"):
            chips.append('<a class="pastille%s" href="%s" target="_blank" rel="noopener noreferrer">%s</a>' % (cls, e(url), text))
        else:
            chips.append('<span class="pastille%s">%s</span>' % (cls, text))
    return chips


def pr_label(w):
    """« boutique-api#61 » pour https://github.com/<propriétaire>/boutique-api/pull/61."""
    bits = str(w.get("url") or "").rstrip("/").split("/")
    if len(bits) >= 4 and bits[-2] == "pull":
        return "%s#%s" % (bits[-3], bits[-1])
    return "#%s" % w["number"] if w.get("number") else str(w.get("url") or "")


def awaited(c):
    """Les PR qu'il attend encore, nommées : « boutique-api#61 et boutique#180 »."""
    names = [pr_label(w) for w in c.get("waitsOn") or [] if w.get("state") not in ("MERGED", "CLOSED")]
    return (" %s " % _("and")).join(", ".join(names).rsplit(", ", 1)) if names else ""


# Ce qui a été remis au coordinateur, dit en quelques mots (l'événement du suivi qui l'a porté).
RELAY_WHY = {"blocked": N_("it is waiting for an answer"), "failed": N_("it failed"), "merge_refused": N_("merge refused"),
             "ci_failed": N_("CI failed"), "changes_requested": N_("requested changes"),
             "waits_closed": N_("a PR it was waiting for was closed"), "waits_late": N_("it did not resume after the awaited merge")}


# La même chose en tête de phrase, sans sujet ambigu (RELAY_WHY se rapporte à l'enfant, pas au coordinateur).
RELAY_CAUSE = {"blocked": N_("It is waiting for an answer"), "failed": N_("It failed"), "merge_refused": N_("Merge refused"),
               "ci_failed": N_("CI failed"), "changes_requested": N_("Changes requested"),
               "waits_closed": N_("An awaited PR was closed"), "waits_late": N_("It did not resume after the awaited merge")}


def waiting_word(c):
    if c.get("group") == "Chez le coordinateur" and c.get("relayHeld"):  # i18n-ok : groupe d'overview.json
        return '<span class="c-calme">%s</span> ' % e(_("%s: the coordinator is handling it, nothing for you to do.")
                                                     % _(RELAY_CAUSE.get(c.get("relay"), N_("To check"))))  # i18n-ok : vient de N_()
    if c.get("group") == "Chez le coordinateur" and c.get("relayTold"):  # i18n-ok : groupe d'overview.json
        return '<span class="c-calme">%s</span> ' % e(_("You answered the coordinator: it is taking care of it."))
    if c.get("group") == "Chez le coordinateur":  # i18n-ok : groupe d'overview.json
        return '<span class="c-calme">%s</span> ' % e(_("Handed to the coordinator: %s.") % _(RELAY_WHY.get(c.get("relay"), N_("to check"))))  # i18n-ok : vient de N_()
    if c.get("relayBack") and c.get("relayWhy"):
        return '<span class="c-ambre">%s</span> ' % e(_("The coordinator is leaving it to you: %s") % c["relayWhy"])
    if c.get("relayBack") and c.get("relayFrom") == "rappel":  # i18n-ok : origine écrite par le suivi dans overview.json
        return '<span class="c-ambre">%s</span> ' % e(_("%s: left without follow-up with the coordinator, even after a reminder. See its thread.")
                                                     % _(RELAY_CAUSE.get(c.get("relay"), N_("To check"))))  # i18n-ok : vient de N_()
    if c.get("relayBack"):
        return '<span class="c-ambre">%s</span> ' % e(_("The coordinator is leaving it to you (%s): see its thread.")
                                                     % _(RELAY_WHY.get(c.get("relay"), N_("to check"))))  # i18n-ok : vient de N_()
    if c.get("group") == "Attend une autre PR":  # i18n-ok : groupe d'overview.json
        what = awaited(c)
        return ('<span class="c-calme">%s</span> ' % e(_("Waiting for %s to be merged.") % what if what else
                                                       _("The awaited PRs are merged: the coordinator resumes it.")))
    if c.get("group") == "En attente de toi" and c.get("waits") == "late":  # i18n-ok : groupe d'overview.json, valeur de waits
        return '<span class="c-ambre">%s</span> ' % _("The awaited PRs are merged, it has not resumed.")
    if c.get("group") == "En attente de toi" and c.get("waits") == "closed":  # i18n-ok : groupe d'overview.json, valeur de waits
        return '<span class="c-ambre">%s</span> ' % _("A PR it was waiting for was closed without merging.")
    if c.get("mergeError"):
        return '<span class="c-rouge">%s</span> %s. ' % (_("Merge refused:"), e(str(c["mergeError"]).rstrip(".")))
    if c.get("stalledFor"):
        return '<span class="c-ambre">%s</span> ' % (_("No progress for %s.") % nb(since(c["stalledFor"] * 60)))
    if not c.get("waitingFor"):
        return ""
    what = _("Waiting for a permission.") if "permission" in str(c["waitingFor"]) else _("Waiting for your answer.")
    return '<span class="c-ambre" title="%s">%s</span> ' % (e(str(c["waitingFor"])), what)


def child_line(slug, c, now, link=True):
    kind = KIND.get(c.get("group"), "idle")
    active = parse_time(c.get("activeAt")) or (c.get("startedAt") / 1000.0 if c.get("startedAt") else None)
    age = nb(since(now - active)) if active else ""
    title = e(c.get("title") or c.get("name") or "")
    arrow = ic("droite", "va-signe") if link else ""
    if kind == "done":  # résolu : une rangée, sans statut
        inner = '%s<span class="ligne-titre c-calme">%s</span><span class="ligne-age">%s</span>%s' % (sign(kind), title, age, arrow)
        cls = "ligne seule va" if link else "ligne"
    else:
        last = " ".join(str(c.get("last") or c.get("goal") or "").split())
        status = waiting_word(c) + e(last)
        chips = child_chips(c)
        if link:  # le titre ouvre le fil (toute la rangée y mène) ; les pastilles posées dessus gardent leur propre lien
            title = '<a class="ouvre" href="/p/%s/c/%s">%s</a>' % (e(slug), e(c.get("name") or ""), title)
        return ('<li class="ligne%s">%s<span class="ligne-titre fort">%s</span><span class="ligne-age">%s</span>%s%s%s</li>'
                % (" va" if link else "", sign(kind), title, age, arrow,
                   '<span class="ligne-statut">%s</span>' % status if status else "",
                   '<span class="ligne-suite pastilles">%s</span>' % "".join(chips) if chips else ""))
    if link:
        return '<li><a class="%s" href="/p/%s/c/%s">%s</a></li>' % (cls, e(slug), e(c.get("name") or ""), inner)
    return '<li class="%s">%s</li>' % (cls, inner)


def watch_button(slug, token, label):
    return ('<form method="post" action="/p/%s/suivi"><input type="hidden" name="token" value="%s">'
            '<button class="bouton plein" type="submit">%s</button></form>' % (e(slug), e(token), label))


def start_form(slug, token):
    """Démarrer le coordinateur, avec une première consigne si on veut."""
    return ('<li class="ligne">%s<h2 class="ligne-titre large">%s</h2>'
            '<p class="ligne-statut libre">%s</p>'
            '<form class="ligne-suite" method="post" action="/p/%s/coordinateur/demarrer"><input type="hidden" name="token" value="%s">'
            '<div class="pile"><label for="premiere">%s</label>'
            '<textarea class="texte-long" id="premiere" name="texte" rows="3" placeholder="%s"></textarea></div>'
            '<div class="rangee" style="margin-top:var(--e3)"><button class="bouton plein" type="submit">%s</button></div>'
            "</form></li>" % (sign("chat"), _("Start the coordinator"),
                              _("It runs in the background on the computer and uses tokens whenever it works. Project tracking starts with it."),
                              e(slug), e(token), _("First instruction (optional)"), _("Without an instruction, it takes stock."),
                              _("Start the coordinator")))


def post_button(action, label, token, fields=(), cls="bouton"):
    """Un bouton qui envoie une action au front."""
    hidden = "".join('<input type="hidden" name="%s" value="%s">' % (e(k), e(str(v))) for k, v in fields)
    return ('<form method="post" action="%s"><input type="hidden" name="token" value="%s">%s'
            '<button class="%s" type="submit">%s</button></form>' % (e(action), e(token), hidden, cls, label))


def held_names(held):
    """Les enfants en pause, nommés dans le bandeau « Projet en pause »."""
    if not held:
        return ""
    return " " + _("Paused: %s.") % ", ".join(e(c.get("name")) for c in held)


def notices(data, age, slug="", token="", can_act=False):
    out = []
    if data is None:
        if can_act:
            out.append(annonce("pause", _("Tracking has not run yet for this project"), "",
                              watch_button(slug, token, _("Start tracking"))))
        else:
            out.append(annonce("pause", _("Tracking has not run yet for this project"),
                              _("Run <code>coord/watch.sh start</code> in the project.")))
        return out
    if age > 180:
        title = _("Tracking has been stopped for %s") % nb(since(age))
        if can_act:
            out.append(annonce("pause", title, _("The status of the children is no longer up to date."), watch_button(slug, token, _("Restart tracking"))))
        else:
            out.append(annonce("pause", title, _("The status of the children is no longer up to date. Restart it with <code>coord/watch.sh start</code>.")))
    # Ce que tu viens de demander (data["acted"], posé par le front) : le suivi ne le verra qu'à son prochain passage.
    acted = data.get("acted") or {}
    kids = [c for c in data.get("children") or [] if isinstance(c, dict) and c.get("group") in ("Arrêté", "En pause")]  # i18n-ok : groupes d'overview.json
    # Un enfant en pause est « en relance » tant que sa demande (marque RESUMING) tient : elle tombe si son message de
    # reprise échoue, et il redevient à relancer.
    relaunching = [] if data.get("paused") else [
        c for c in kids if (c.get("group") == "Arrêté" and acted.get("what") == "relance"  # i18n-ok : groupe d'overview.json, valeur de acted
                            and c.get("name") in (acted.get("names") or ()))
        or (c.get("group") == "En pause" and c.get("resuming"))]  # i18n-ok : groupe d'overview.json
    stopped = [c for c in kids if c.get("group") == "Arrêté" and not c.get("finished") and c not in relaunching]  # i18n-ok : groupe d'overview.json
    held = [c for c in kids if c.get("group") == "En pause" and c not in relaunching]  # i18n-ok : groupe d'overview.json
    if data.get("paused"):
        if can_act:
            out.append(annonce("pause", _("Project paused"),
                              _("No child can be launched. Lifting the pause does not restart those that are stopped or paused: "
                                "you can do that afterwards.") + held_names(held),
                              post_button("/p/%s/pause" % slug, _("Lift the pause"), token, (("action", "reprendre"),), "bouton plein")))  # i18n-ok : valeur de formulaire
        else:
            out.append(annonce("pause", _("Project paused"), _("No child can be launched. Resume with <code>coord/resume.sh</code>.")
                              + held_names(held)))
    elif can_act and acted.get("what") == "reprise":  # i18n-ok : valeur de acted écrite par le front
        out.append(annonce("ok", _("Pause lifted"),
                          _("Paused or stopped children do not restart on their own: restart them below, or leave them as they are.")
                          if stopped or held else _("Children can be launched again.")))
    if acted.get("what") == "relance" and acted.get("failed") and can_act:  # i18n-ok : valeur de acted écrite par le front
        out.append(annonce("bad", _("Restart incomplete"), " ".join(e(str(w)) for w in acted["failed"])))
    if relaunching and can_act:
        names = ", ".join(e(c.get("name")) for c in relaunching)
        one = len(relaunching) == 1
        out.append(annonce("run", _("Restart in progress: %s") % names,
                          (_("It picks its task back up where it left off. This page will show it at work within a minute.") if one else
                           _("They pick their tasks back up where they left off. This page will show them at work within a minute."))))
    todo = held + stopped  # les enfants en pause d'abord
    if todo and can_act and not data.get("paused"):
        if len(todo) == 1:
            c = todo[0]
            what = "<strong>%s</strong>. " % e(c.get("title")) if c.get("title") and c.get("title") != c.get("name") else ""
            label = _("Restart %s") % c.get("name")
            if held:
                title = _("%s is paused") % e(c.get("name"))
                body = what + _("Interrupted by the project pause, it does not restart on its own. Once restarted, it picks its task "
                                "back up where it left off; otherwise it stays paused.")
            else:
                title = _("%s stopped before finishing") % e(c.get("name"))
                body = what + _("After a usage limit, a pause or a computer restart, a child does not restart on its own. Once restarted, "
                                "it picks its task back up where it left off; otherwise it stays stopped.")
        else:
            title = _("%d children to restart") % len(todo)
            label = _("Restart the %d children") % len(todo)
            names = lambda cs: ", ".join(e(c.get("name")) for c in cs)
            if held and stopped:
                body = (_("%s: %s by the project pause. %s: %s before finishing. "
                          "Once restarted, they pick their tasks back up where they left off; otherwise they stay as they are.")
                        % (names(held), _("interrupted") if len(held) == 1 else p_("plural", "interrupted"),
                           names(stopped), _("stopped") if len(stopped) == 1 else p_("plural", "stopped")))
            elif held:
                body = (_("%s. Interrupted by the project pause, they do not restart on their own. Once restarted, they pick "
                          "their tasks back up where they left off; otherwise they stay paused.") % names(held))
            else:
                body = (_("%s. After a usage limit, a pause or a computer restart, a child does not restart on its own. Once restarted, "
                          "they pick their tasks back up where they left off; otherwise they stay stopped.")
                        % names(stopped))
        out.append(annonce("pause", title, body, post_button("/p/%s/relancer" % slug, e(label), token)))
    if data.get("sessions_available") is False:
        out.append(annonce("", _("The state of the sessions could not be read"),
                          _("The <code>claude agents</code> command is not responding.")))
    return out


def model_name(key):
    return dict(MODELS).get(key, key)


def effort_name(key):
    return _(dict(EFFORTS)[key]) if key in dict(EFFORTS) else key  # i18n-ok : EFFORTS vient de N_()


def size_text(n):
    if n >= 1073741824:
        return _("%s GB") % i18n.decimal(n / 1073741824.0)
    if n >= 1048576:
        return _("%s MB") % i18n.decimal(n / 1048576.0)
    return _("%d KB") % max(1, round(n / 1024.0))


def settings_summary(s):
    """(coordinateur, enfants) en clair : « Opus, effort élevé »."""
    coord = _("%s, %s effort") % (model_name(s["coord_model"]), effort_name(s["coord_effort"]))
    child = (_("%s, %s effort, ultracode on") if s["ultracode"] else _("%s, %s effort, no ultracode")) % (
        model_name(s["child_model"]), effort_name(s["child_effort"]))
    return coord, child


def tokens_out(c):
    """Les jetons produits par un enfant, 0 si overview.json n'en dit rien de lisible."""
    t = c.get("tokens")
    try:
        return int((t if isinstance(t, dict) else {}).get("out") or 0)
    except (TypeError, ValueError, OverflowError):
        return 0


def tokens_sentence(children):
    spent = [(tokens_out(c), c) for c in children]
    spent = [x for x in spent if x[0] > 0]
    if not spent:
        return ""
    total = sum(n for n, __ in spent)
    top, who = max(spent, key=lambda x: x[0])
    kids = plural(len(spent), "child", "children")
    if len(spent) > 1:
        text = _("%s tokens produced by %s, including %s for “%s”") % (short(total), kids, short(top), who.get("title") or who.get("name") or "")
    else:
        text = _("%s tokens produced by %s") % (short(total), kids)
    return glue(text + ".")


# Les clés (etat, depot, nom…) sont des valeurs de formulaire et des paramètres d'adresse : des identifiants.
VIEW_GROUPS = [("etat", N_("By status")), ("depot", N_("By repository")), ("jour", N_("By launch date")), ("aucun", N_("No grouping"))]  # i18n-ok : clés
VIEW_SORTS = [("nom", N_("By name")), ("activite", N_("Latest activity first")), ("lancement", N_("Most recently launched first")),  # i18n-ok : clés
              ("etat", N_("What is waiting for you first")), ("jetons", N_("Heaviest token use first"))]  # i18n-ok : clés
VIEW_DEFAULT = {"groupe": "etat", "tri": "nom"}  # i18n-ok : paramètres d'adresse et valeurs
_VIEW_SUMMARY_GROUP = {"etat": N_("Grouped by status"), "depot": N_("Grouped by repository"), "jour": N_("Grouped by launch date"),  # i18n-ok : clés
                       "aucun": N_("No grouping")}  # i18n-ok : clé
_VIEW_SUMMARY_SORT = {"nom": N_("sorted by name"), "activite": N_("latest activity first"),  # i18n-ok : clés
                      "lancement": N_("most recently launched first"), "etat": N_("what is waiting for you first"),  # i18n-ok : clés
                      "jetons": N_("heaviest token use first")}  # i18n-ok : clé
# Le choix courant, en bref, sur le bouton : « par état · nom ».
_VIEW_SHORT_GROUP = {"etat": N_("by status"), "depot": N_("by repository"), "jour": N_("by date"), "aucun": N_("no groups")}  # i18n-ok : clés
_VIEW_SHORT_SORT = {"nom": N_("name"), "activite": N_("activity"), "lancement": N_("launch"), "etat": N_("waiting first"), "jetons": N_("tokens")}  # i18n-ok : clés
# Les groupes par date et le dépôt du projet servent aussi de clés (data-k, mémorisées par la page) : identifiants en français,
# affichés par view_title().
DAY_LABELS = ["Aujourd'hui", "Hier", "Cette semaine", "Ce mois-ci", "Plus ancien"]  # i18n-ok : identifiants de groupe (data-k)
NO_DAY = "Date inconnue"  # i18n-ok : identifiant de groupe (data-k)
NO_REPO = "Dépôt du projet"  # i18n-ok : identifiant de groupe (data-k)
VIEW_TITLES = {"Aujourd'hui": N_("Today"), "Hier": N_("Yesterday"), "Cette semaine": N_("This week"), "Ce mois-ci": N_("This month"),  # i18n-ok : clés
               "Plus ancien": N_("Older"), "Date inconnue": N_("Unknown date"), "Dépôt du projet": N_("Project repository")}  # i18n-ok : clés


def view_title(title):
    """Le titre d'un groupe par date ou par dépôt dans la langue d'Helie ; un nom de dépôt tel quel."""
    return _(VIEW_TITLES[title]) if title in VIEW_TITLES else title  # i18n-ok : vient de N_()


def clean_view(view):
    """Le choix de regroupement et de tri, ramené à des valeurs connues (défauts sinon)."""
    view = view if isinstance(view, dict) else {}
    group, sort = view.get("groupe"), view.get("tri")
    return {"groupe": group if group in dict(VIEW_GROUPS) else VIEW_DEFAULT["groupe"],
            "tri": sort if sort in dict(VIEW_SORTS) else VIEW_DEFAULT["tri"]}


def child_repo(c):
    """Dépôt d'un enfant : celui de sa PR, sinon le premier mot entre accents graves de repo, sinon le dépôt du projet."""
    m = re.match(r"^https?://[^/]+/[^/]+/([^/]+)/pull/", str((c.get("pr") or {}).get("url") or ""))
    if m:
        return m.group(1)
    m = re.match(r"^\s*`([^`]+)`", str(c.get("repo") or ""))
    return m.group(1) if m else NO_REPO


def child_day(c, now):
    started = c.get("startedAt")
    if not isinstance(started, (int, float)) or not started > 0:  # « not > » écarte aussi NaN
        return NO_DAY
    try:
        days = (datetime.date.fromtimestamp(now) - datetime.date.fromtimestamp(started / 1000.0)).days
    except (ValueError, OverflowError, OSError):  # une date aberrante dans overview.json ne casse pas la page
        return NO_DAY
    return DAY_LABELS[0 if days <= 0 else 1 if days == 1 else 2 if days < 7 else 3 if days < 30 else 4]


def sort_children(members, sort):
    def name(c):
        return str(c.get("name") or "").lower()

    def num(v):
        return v if isinstance(v, (int, float)) and v == v and abs(v) != float("inf") else 0

    states = [g for g, __ in GROUPS]
    if sort == "activite":
        def key(c):
            t = parse_time(c.get("activeAt"))
            return (t is None, -(t or 0), name(c))
    elif sort == "lancement":
        def key(c):
            return (-num(c.get("startedAt")), name(c))
    elif sort == "etat":
        def key(c):
            g = c.get("group")
            return (states.index(g) if g in states else len(states), name(c))
    elif sort == "jetons":
        def key(c):
            return (-tokens_out(c), name(c))  # comptés comme tokens_sentence
    else:
        def key(c):
            return (name(c),)
    return sorted(members, key=key)


def view_groups(children, view, now):
    """[(clé data-k, titre, ouvert, serré, enfants triés)] selon le regroupement choisi."""
    group, sort = view["groupe"], view["tri"]
    if group == "etat":
        sort = "nom" if sort == "etat" else sort
        return [(g, group_label(g), g not in CLOSED_BY_DEFAULT, kind == "done", sort_children([c for c in children if c.get("group") == g], sort))
                for g, kind in GROUPS if any(c.get("group") == g for c in children)]
    if group == "aucun":  # i18n-ok : valeur du paramètre d'adresse
        return [("tous", _("Children"), True, False, sort_children(children, sort))]  # i18n-ok : "tous" est la clé data-k
    if group == "depot":
        names = {}
        for c in children:
            names.setdefault(child_repo(c), []).append(c)
        order = sorted((n for n in names if n != NO_REPO), key=lambda n: (n.casefold(), n)) + ([NO_REPO] if NO_REPO in names else [])
        return [("depot:" + n, view_title(n), True, False, sort_children(names[n], sort)) for n in order]
    days = {}
    for c in children:
        days.setdefault(child_day(c, now), []).append(c)
    return [("jour:" + d, view_title(d), True, False, sort_children(days[d], sort)) for d in DAY_LABELS + [NO_DAY] if d in days]


def view_form(slug, view):
    effective = dict(view, tri="nom" if view["groupe"] == "etat" and view["tri"] == "etat" else view["tri"])
    # Un vrai bouton, au-dessus des enfants : en simple ligne grise, on le prenait pour un titre de groupe.
    return ('<details class="vue-enfants"><summary class="vue-bouton" title="%s, %s">%s<span>%s</span>'
            '<span class="vue-choix">%s · %s</span></summary>'
            '<form class="vue-enfants" method="get" action="/p/%s/">%s%s'
            '<noscript><button class="bouton" type="submit">%s</button></noscript></form></details>'
            % (_(_VIEW_SUMMARY_GROUP[effective["groupe"]]), _(_VIEW_SUMMARY_SORT[effective["tri"]]), ic("choix"), _("Sort and group"),  # i18n-ok : vient de N_()
               _(_VIEW_SHORT_GROUP[effective["groupe"]]), _(_VIEW_SHORT_SORT[effective["tri"]]),  # i18n-ok : vient de N_()
               e(slug), choice("groupe", _("Group"), VIEW_GROUPS, view["groupe"]), choice("tri", _("Sort"), VIEW_SORTS, view["tri"]),
               _("Apply")))


def project(slug, data, age, mode, coordinator, can_act, glob, now=None, standalone=False, token="", banner=None,
            settings=None, extra=None, view=None):
    """coordinator : {activity, last, activeAt} ou None ; data : contenu de overview.json (ou None).

    standalone : page écrite dans un fichier, ouverte sans le front ; elle n'a alors ni liens ni actions.
    """
    now = now or time.time()
    children = (data or {}).get("children") or []
    view = clean_view(view)
    if standalone:
        out = ['<div class="etat-du-moment"><h1>%s</h1></div>' % e(slug)]
        out.extend(notices(data, age))
        if not children:
            out.append('<p class="vide" style="margin-top:var(--e6)">%s</p>' % _("No children yet."))
    else:
        out = [header("/", _("All projects"), slug, settings_button(slug) if can_act and settings else ""), tabs(slug, "")]
        # Sur un grand écran, deux colonnes : le coordinateur et les enfants, puis les réglages et la pause (voir index).
        out.append('<div class="col col-a">')
        # Les annonces d'abord, chacune dans son panneau teinté ; puis le coordinateur, à qui l'on parle.
        if banner:
            out.append(annonce(banner[0], banner[1]))
        out.extend(notices(data, age, slug, token, can_act))
        if extra and extra.get("untrusted"):
            names = extra["untrusted"]
            shown = ", ".join("<code>%s</code>" % e(n) for n in names[:4]) + (" " + _("and %d others") % (len(names) - 4) if len(names) > 4 else "")
            out.append(annonce("", (_("%d repository is not approved in Claude Code") if len(names) == 1
                                    else _("%d repositories are not approved in Claude Code")) % len(names),
                               _("No session starts there until this is done: %s.") % shown,
                               '<a class="bouton" href="/confiance?dossier=%s">%s</a>' % (e(urllib.parse.quote(extra["root"])), _("Approve"))))
        if coordinator is None and can_act:
            out.append('<ul class="panneau coordinateur">%s</ul>' % start_form(slug, token))
        elif coordinator is not None:  # en lecture seule, le front ne dit rien de lui
            co_last = coordinator.get("last") or _("No messages yet")
            co_kind = {"busy": "run", "blocked": "wait"}.get(coordinator.get("activity"), "chat")
            co_age = nb(since(now - coordinator["activeAt"])) if coordinator.get("activeAt") else ""
            out.append('<ul class="panneau coordinateur"><li><a class="ligne va" href="/p/%s/coordinateur">%s'
                       '<span class="ligne-titre fort">%s</span><span class="ligne-age">%s</span>%s'
                       '<span class="ligne-statut">%s</span></a></li></ul>'
                       % (e(slug), sign(co_kind), _("Coordinator"), co_age, ic("droite", "va-signe"), e(" ".join(str(co_last).split()))))
        if data is not None and not children:
            out.append('<p class="vide" style="margin-top:var(--e6)">%s</p>' % _("No children yet. Give the coordinator a task: it launches one."))

    if standalone:  # la page écrite dans un fichier garde l'ordre par état et par nom
        view = dict(VIEW_DEFAULT)
    # Les enfants : un titre de section, le bouton de tri, puis un panneau par groupe, sous son sous-titre repliable.
    kids = []
    if not standalone and len(children) >= 2:
        kids.append(view_form(slug, view))
    for key, title, opened, tight, members in view_groups(children, view, now):
        kids.append('<details class="groupe enfants" data-k="%s"%s><summary class="groupe-titre">%s <span class="nombre">· %d</span>%s</summary>'
                    '<ul class="panneau%s">%s</ul></details>'
                    % (e(key), " open" if opened or standalone else "", e(title), len(members),
                       ic("chevron", "chevron"), " serre" if tight else "",
                       "".join(child_line(slug, c, now, link=not standalone) for c in members)))
    if kids:
        out.append('<section class="bloc" id="enfants"><h2 class="bloc-titre">%s</h2>%s</section>' % (_("Children"), "".join(kids)))

    if standalone:
        return page(slug, "\n".join(out), None, refresh=30, now=now)

    out.append('</div><div class="col col-b">')
    rows = []
    if mode:
        change = '<a href="/p/%s/mode">%s</a>' % (e(slug), _("Change")) if can_act else ""
        rows.append('<dt>%s</dt><dd class="lien-a-cote"><span class="insecable%s">%s</span>%s</dd>'
                    % (_("Permissions"), " c-rouge" if mode == "bypassPermissions" else "", _("Mode: %s") % e(mode_label(mode)), change))
    if settings:
        coord, child = settings_summary(settings)
        rows.append("<dt>%s</dt><dd>%s</dd><dt>%s</dt><dd>%s</dd><dt>%s</dt><dd>%s</dd>"
                    "<dt>%s</dt><dd>%s</dd>"
                    % (_("Coordinator"), e(coord), _("Children"), e(child), _("In parallel"),
                       _("%s at most") % plural(settings["max_children"], "child", "children"), _("PR merging"),
                       _("by tracking, as soon as CI is green, as %s") % e(_(dict(MERGE_METHODS).get(settings.get("merge_method"), "squash")).split(" (")[0])  # i18n-ok : MERGE_METHODS vient de N_()
                       if settings.get("auto_merge") else _("by you")))
    spent = tokens_sentence(children)
    if rows:
        link = ('<a class="lien-discret" href="/p/%s/reglages">%s</a>' % (e(slug), _("Edit"))) if can_act and settings else ""
        out.append('<section class="bloc" id="reglages"><div class="bloc-tete"><h2 class="bloc-titre">%s</h2>%s</div>'
                   '<div class="panneau panneau-texte"><dl class="faits">%s</dl></div>%s</section>'
                   % (_("Project settings"), link, "".join(rows), '<p class="bloc-pied">%s</p>' % spent if spent else ""))
    elif spent:
        out.append('<p class="bloc-pied">%s</p>' % spent)
    if can_act and token and data is not None and not data.get("paused"):
        # La pause, en rangée d'action au bas de la page : ce qu'elle fait est dit dessous, avant de toucher.
        label = ('%s<span class="ligne-titre">%s</span><span class="ligne-statut libre">%s</span>'
                 % (ic("pause", "c-calme"), _("Pause the project"),
                    _("Pausing stops the running children and blocks new launches until you lift it.")))
        out.append('<ul class="panneau pause-projet"><li>%s</li></ul>'
                   % post_button("/p/%s/pause" % slug, label, token, (("action", "pause"),), "ligne"))
    out.append("</div>")
    return page(slug, "\n".join(out), glob, refresh=30, script=True, now=now, layout="projet")  # i18n-ok : classe CSS


# ---------------------------------------------------------------------------
# Fils de discussion
# ---------------------------------------------------------------------------
CHILD_NAME = re.compile(r"^[A-Za-z0-9._-]+$")


ATTACH_HEAD = "Pièces jointes, à lire avec l'outil Read :"  # i18n-ok : écrit dans les messages envoyés et relu par front.py (identifiant)
ATTACH_BLOCK = re.compile(r"\n*" + re.escape(ATTACH_HEAD) + r"\n((?:- [^\n]+(?:\n|$))+)\s*$")
ATTACH_IMAGES = (".jpg", ".jpeg", ".png", ".gif", ".webp")


def mine(text, slug):
    """Un message que tu as écrit : son texte, puis ses pièces jointes en vignettes (une image) ou en étiquettes."""
    text = str(text or "")
    found = ATTACH_BLOCK.search(text)
    if not found:
        return e(text)
    chips = []
    for line in found.group(1).splitlines():
        path = line[2:].strip()
        where = re.search(r"/inbox/([^/]+/[^/]+)$", path)
        name = re.sub(r"^\d{8}-\d{6}-(?:\d+-)?", "", path.rsplit("/", 1)[-1])
        href = "/p/%s/joint?f=%s" % (e(slug), e(urllib.parse.quote(where.group(1)))) if where and slug else ""
        if href and name.lower().endswith(ATTACH_IMAGES):
            chips.append('<a class="joint-lu image" href="%s" target="_blank" rel="noopener"><img src="%s" alt="%s" loading="lazy"></a>'
                         % (href, href, e(name)))
        elif href:
            chips.append('<a class="joint-lu" href="%s" target="_blank" rel="noopener">%s<span>%s</span></a>' % (href, ic("doc"), e(name)))
        else:
            chips.append('<span class="joint-lu">%s<span>%s</span></span>' % (ic("doc"), e(name)))
    body = e(text[:found.start()].rstrip())
    return '%s<span class="joints-lus">%s</span>' % (body + ("\n" if body else ""), "".join(chips))


def stamp(ts, now=None):
    """L'heure d'un message : « 9 h 21 » aujourd'hui, « hier, 9 h 21 », « 30 nov., 9 h 21 », avec l'année si elle diffère."""
    d, today = datetime.datetime.fromtimestamp(ts), datetime.datetime.fromtimestamp(now or time.time()).date()
    gap = (today - d.date()).days
    if gap == 0:
        return clock(ts)
    if gap == 1:
        return _("yesterday, %s") % clock(ts)
    return _("%s, %s") % (i18n.date_text(ts, short=True, year=d.year != today.year), clock(ts))


def under(ts, text, now=None):
    """Sous une bulle : son heure, et le bouton qui copie son texte (le Markdown d'origine pour une réponse : listes,
    code et tableaux se recollent tels quels)."""
    when = ('<time datetime="%s">%s</time>' % (datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%dT%H:%M"), nb(stamp(ts, now)))
            if ts else "")
    text = str(text or "").strip()
    # Le dessin seul : deux feuilles, qui deviennent une coche une fois le texte copié.
    copy = ('<button type="button" class="copier" data-texte="%s" aria-label="%s" title="%s">%s%s</button>'
            % (e(text), _("Copy the message"), _("Copy"), ic("copier", "ic-copier"), ic("coche", "ic-fait")) if text else "")
    return '<div class="heure sous">%s%s</div>' % (when, copy) if when or copy else ""


def hour(ts, now=None):
    """La balise de l'heure d'un message, ou rien si la conversation ne la donne pas."""
    if not ts:
        return ""
    return '<time class="heure" datetime="%s">%s</time>' % (
        datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%dT%H:%M"), nb(stamp(ts, now)))


def span_words(first, last, now=None):
    """Quand des passages répétés ont eu lieu : « de 9 h 02 à 13 h 47 », « hier, de 14 h à 15 h »,
    ou, s'ils enjambent la nuit, « depuis hier 22 h, dernier à 9 h 02 »."""
    today = datetime.datetime.fromtimestamp(now or time.time()).date()

    def day(ts):
        d = datetime.datetime.fromtimestamp(ts)
        gap = (today - d.date()).days
        if gap in (0, 1):
            return ("", _("yesterday"))[gap]
        return _("on %s") % i18n.date_text(ts, short=True, year=d.year != today.year)

    a, b = day(first), day(last)
    if datetime.datetime.fromtimestamp(first).date() == datetime.datetime.fromtimestamp(last).date():
        if a:
            return _("%s, from %s to %s") % (a, clock(first), clock(last))
        return _("from %s to %s") % (clock(first), clock(last))
    last_at = _("%s at %s") % (b, clock(last)) if b else _("at %s") % clock(last)
    return _("since %s %s, last %s") % (a, clock(first), last_at)


GESTURES = {"annuler": N_("Cancel"), "reessayer": N_("Try again"), "interrompre": N_("Interrupt")}  # i18n-ok : les clés sont les data-geste que lit le script du fil


def gesture(name, mid=""):
    """Un geste sur un message qui part : le script du fil l'envoie au front (/p/<projet>/geste)."""
    return '<button type="button" class="geste" data-geste="%s" data-id="%s">%s</button>' % (name, e(mid), _(GESTURES[name]))  # i18n-ok : vient de N_()


def thread_html(items, slug=""):
    """items : [{role: me|ai|out|peer|act|sys|sending|calm, text, who, tools, at}]. Chaque message porte son heure ;
    un élément « calm » réunit des passages répétés (voir fold_quiet) sur une ligne, à dérouler."""
    out, now = [], time.time()
    for it in items:
        role, at = it.get("role"), it.get("at") or 0
        if role == "me":
            if it.get("receipt"):  # arrivé, et la session y travaille sans avoir encore répondu
                when = (nb(stamp(at, now)) + " · ") if at else ""
                out.append('<div class="tour moi-tour"><p class="moi">%s</p><span class="heure">%s%s%s%s</span></div>'
                           % (mine(it.get("text"), slug), when, ic("cours", "tourne"), _("Received, it's on it"), gesture("interrompre")))
            else:
                said = ATTACH_BLOCK.sub("", str(it.get("text") or ""))  # le texte seul, sans la liste des pièces jointes
                out.append('<div class="tour moi-tour"><p class="moi">%s</p>%s</div>' % (mine(it.get("text"), slug), under(at, said, now)))
        elif role == "calm":
            passes = it.get("passes") or []
            rows = "".join("<li>%s<span>%s</span></li>" % (hour(p.get("at"), now), e(", ".join(p.get("tools") or []) or _("no action")))
                           for p in passes)  # dans le sens du fil : le plus ancien en haut, le plus récent en bas
            when = span_words(at, it.get("last") or at, now) if at else ""
            out.append('<details class="calme" data-cle="c-%d"><summary><span class="calme-texte">%s</span>'
                       '<span class="calme-compte">%s</span>%s<span class="calme-quand">%s</span></summary><ul>%s</ul></details>'
                       % (int(at), e(it.get("text") or ""), nb(plural(len(passes), "pass", "passes")), ic("chevron", "chevron"), nb(when), rows))
        elif role == "sending":
            # En route, de ton envoi à son arrivée dans la conversation : il tient sa place au bas du fil, dit où il en
            # est, et reste annulable tant que la session ne l'a pas reçu (voir la file des messages dans front.py).
            st, mid = it.get("state"), str(it.get("id") or "")
            if st == "queued" and it.get("busy"):
                look, note, acts = " en-attente", ic("horloge") + _("Waiting: it will go out as soon as it finishes its turn"), ("annuler",)
            elif st in ("queued", "delivering"):
                look, note, acts = " en-route", ic("cours", "tourne") + _("Sending…"), ("annuler",)
            elif st == "sending":
                look, note, acts = " en-route", ic("cours", "tourne") + _("Handing over to the session…"), ()
            elif st == "failed":
                look, note, acts = " rate", _("Not sent: %s") % e(str(it.get("why") or _("unknown reason"))).rstrip("."), ("reessayer", "annuler")
            else:  # sent
                look, note, acts = "", (nb(stamp(at, now)) + " · " if at else "") + _("Delivered, it's reading it"), ("interrompre",)
            out.append('<div class="tour moi-tour" data-envoi="%s"><p class="moi%s">%s</p><span class="heure">%s%s</span></div>'
                       % (e(mid), look, mine(it.get("text"), slug), note, "".join(gesture(g, mid) for g in acts)))
        elif role == "ai":
            out.append('<div class="tour ia-tour"><div class="bulle prose">%s</div>%s</div>'
                       % (markdown(it.get("text") or ""), under(at, it.get("text"), now)))
        elif role == "out":
            # Ce qu'une commande « / » a affiché, comme dans le terminal de Claude Code (sans ses couleurs).
            out.append('<div class="tour ia-tour"><pre class="terminal sortie">%s</pre>%s</div>'
                       % (e(it.get("text") or ""), under(at, it.get("text"), now)))
        elif role == "peer":
            who = str(it.get("who") or "")
            if who and slug and CHILD_NAME.match(who) and not who.startswith("coordinator"):
                name = '<a href="/p/%s/c/%s">%s</a>' % (e(slug), e(who), e(who))
            else:
                name = e(who or _("some other session"))
            out.append('<div class="tour ia-tour recu"><p class="recu-de">%s<span>%s</span></p><div class="bulle prose">%s</div>%s</div>'
                       % (ic("enfants"), _("Received from %s") % name, markdown(it.get("text") or ""), under(at, it.get("text"), now)))
        elif role == "act":
            tools = it.get("tools") or []
            out.append('<details class="activite"%s><summary>%s %s</summary><ul>%s</ul></details>'
                       % (' data-cle="a-%d"' % int(at) if at else "", plural(len(tools), "action", "actions"), ic("chevron", "chevron"),
                          "".join("<li>%s</li>" % e(t) for t in tools)))
        elif role == "sys":
            out.append('<p class="sys">%s%s</p>' % (hour(at, now), e(it.get("text") or "")))
    if not out:
        out.append('<p class="vide">%s</p>' % _("No messages yet."))
    return "".join(out)


def ask_summary(a):
    """(ce qui est demandé, détail à relire, note) pour une demande d'autorisation."""
    tool, data = str(a.get("tool") or ""), a.get("input") if isinstance(a.get("input"), dict) else {}
    if tool == "Bash":
        return _("run a command"), str(data.get("command") or ""), str(data.get("description") or "")
    if tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        return _("edit a file"), str(data.get("file_path") or data.get("notebook_path") or ""), ""
    if tool == "Read":
        return _("read a file"), str(data.get("file_path") or ""), ""
    if tool == "WebFetch":
        return _("open a web page"), str(data.get("url") or ""), str(data.get("prompt") or "")
    if tool == "WebSearch":
        return _("search the web"), str(data.get("query") or ""), ""
    return _("use the %s tool") % tool, json.dumps(data, ensure_ascii=False, indent=1)[:1500], ""


def ask_block(slug, who, asks, token):
    """Les demandes d'autorisation d'une session : ce qu'elle veut faire, et tes deux réponses."""
    if not asks:
        return ""
    rows = []
    for a in asks:
        what, detail, note = ask_summary(a)
        where = ""
        rows.append('<li class="ligne">%s<h2 class="ligne-titre large">%s</h2>'
                    '<p class="ligne-statut libre">%s%s %s</p>'
                    '<form class="ligne-suite" method="post" action="/p/%s/autorisation">'
                    '<input type="hidden" name="token" value="%s"><input type="hidden" name="qui" value="%s">'
                    '<input type="hidden" name="session" value="%s"><input type="hidden" name="demande" value="%s">'
                    '<pre class="terminal">%s</pre>'
                    '<div class="pile"><label for="m-%s">%s</label>'
                    '<input class="saisie" id="m-%s" type="text" name="message" maxlength="1000" autocomplete="off"></div>'
                    '<div class="rangee" style="margin-top:var(--e3)">'
                    '<button class="bouton plein" type="submit" name="reponse" value="autoriser">%s</button>'
                    '<button class="bouton" type="submit" name="reponse" value="refuser">%s</button></div></form></li>'
                    % (ic("attend", "c-ambre"), _("Permission requested: %s") % e(what), (e(note) + ".") if note else "", where,  # i18n-ok : nom d'icône
                       _("Your approval only applies to this request, and a deny rule of the project overrides it."),
                       e(slug), e(token), e(who),
                       e(str(a.get("session_id") or "")), e(str(a.get("id") or "")), e(detail[:4000]),
                       e(str(a.get("id") or "")), _("If you refuse: what to do instead (optional)"), e(str(a.get("id") or "")),
                       _("Allow this time"), _("Refuse")))
    return '<ul class="lignes formulaire" data-ids="%s">%s</ul>' % (e(".".join(str(a.get("id")) for a in asks)), "".join(rows))


def session_controls(slug, who, running, resumable, token):
    """Arrêter une session qui tourne, relancer une session dont le processus s'est arrêté."""
    if not token:
        return ""
    fields, out = (("qui", who),), ""
    if running:
        out = post_button("/p/%s/session" % slug, _("Stop this session"), token, fields + (("action", "arreter"),), "lien-discret")
    elif resumable:
        out = post_button("/p/%s/session" % slug, _("Resume this session"), token, fields + (("action", "relancer"),), "lien-discret")
    if who != "coordinateur":  # i18n-ok : identifiant du coordinateur ; la suppression passe par une page qui dit ce qui est supprimé
        out += '<a class="lien-discret" href="/p/%s/c/%s/supprimer">%s</a>' % (e(slug), e(who), _("Delete this child"))
    return out


def status_line(activity, text, kind=None):
    kind = kind or {"busy": "run", "blocked": "wait", "stopped": "sleep", "idle": "done", "none": "idle"}.get(activity, "idle")
    return "%s<span>%s</span>" % (sign(kind), e(text))


def duration(seconds):
    """Une durée : « 42 s », « 3 min 05 s », « 1 h 07 min » (comme le compteur de la page, qui la fait avancer)."""
    sec = int(max(0, seconds))
    if sec < 60:
        return "%d s" % sec
    if sec < 3600:
        return "%d min %02d s" % (sec // 60, sec % 60)
    return "%d h %02d min" % (sec // 3600, sec // 60 % 60)


def work_block(work):
    """L'indicateur de travail d'une session, au-dessus du champ de saisie, comme la ligne animée de Claude Code : ce
    qu'elle fait (elle réfléchit, un outil tourne, elle attend ses tâches de fond), depuis quand (la page fait avancer
    le compteur), et la phrase où Claude Code résume où elle en est. Vide quand elle ne travaille pas."""
    if not work:
        return ""
    lead = ic("etoile", "etoile") if work.get("kind") != "attend" else ic("horloge", "horloge")  # i18n-ok : valeur de work["kind"]
    clock = ('<span class="travail-depuis">· <span data-depuis="%d"></span></span>' % int(work["since"])) if work.get("since") else ""
    detail = '<p class="travail-detail">%s</p>' % e(work["detail"]) if work.get("detail") else ""
    # Le signe et le texte sont séparés : quand seul le texte change, la page ne remplace que lui, l'étoile continue.
    return ('<div class="travail %s" role="status"><span class="travail-signe">%s</span><div class="travail-texte">'
            '<p class="travail-ligne"><span class="travail-verbe">%s</span>%s</p>%s</div></div>'
            % (e(work.get("kind") or ""), lead, e(work.get("verb") or ""), clock, detail))


AGENT_SIGNS = {"cours": ("cours", "c-calme tourne"), "fait": ("resolu", "c-discret"), "echec": ("attend", "c-rouge"),  # i18n-ok : nom d'icône
               "arrete": ("carre", "c-discret")}
AGENT_KINDS = {"commande": N_("Background commands"), "surveillance": N_("Watches")}  # i18n-ok : clés = types d'agent de overview.json


def agents_block(agents):
    """La vue des agents d'une session, comme celle de Claude Code : ce qu'elle a lancé (les agents de ses workflows,
    ses commandes de fond, ses surveillances), rangé par groupe (la phase du workflow), avec l'état, le modèle et
    l'effort de chacun. Replié : une ligne, combien tournent et combien sont finis. Vide si elle n'a rien lancé."""
    if not agents:
        return ""
    run = sum(1 for a in agents if a["state"] == "cours")
    done = sum(1 for a in agents if a["state"] == "fait")
    fail = sum(1 for a in agents if a["state"] == "echec")
    halt = sum(1 for a in agents if a["state"] == "arrete")
    counts = [x for x in (_("%d in progress") % run if run else "", plural(done, "agent finished", "agents finished") if done else "",
                          _("%d failed") % fail if fail else "", plural(halt, "agent stopped", "agents stopped") if halt else "") if x]
    groups, order = {}, []
    for a in agents:
        g = a.get("group") or (_(AGENT_KINDS[a.get("kind")]) if a.get("kind") in AGENT_KINDS else _("Agents"))  # i18n-ok : vient de N_()
        if g not in groups:
            groups[g] = []
            order.append(g)
        groups[g].append(a)
    rows = []
    for g in order:
        rows.append('<li class="agents-groupe">%s</li>' % e(g))
        for a in groups[g]:
            bits = [x for x in (a.get("model"), _("effort %s") % effort_name(a["effort"]) if a.get("effort") else "",
                                plural(a["tools"], "tool", "tools") if a.get("tools") else "") if x]
            if a["state"] == "cours" and a.get("start"):
                bits.append('<span data-depuis="%d"></span>' % int(a["start"]))
            elif a.get("end") and a.get("start"):
                bits.append(nb(duration(a["end"] - a["start"])))
            meta = " · ".join(b if b.startswith("<span") or "&nbsp;" in b else e(b) for b in bits)
            last = ('<span class="agent-outil">%s</span>' % e(a["last"])) if a["state"] == "cours" and a.get("last") else ""
            rows.append('<li class="agent %s">%s<span><span class="agent-nom">%s</span>%s%s</span></li>'
                        % (a["state"], ic(*AGENT_SIGNS.get(a["state"], AGENT_SIGNS["cours"])), e(a.get("label") or ""),
                           ('<span class="agent-meta">%s</span>' % meta) if meta else "", last))
    head = ic("etoile", "etoile") if run else ic("resolu", "c-discret")
    return ('<details class="plan agents" data-k="agents"><summary aria-label="%s">%s'
            '<span class="plan-titre">%s</span><span class="plan-compte">%s</span>%s</summary>'
            '<ul class="plan-liste agents-liste">%s</ul></details>'
            % (_("Agents: %s") % e(", ".join(counts)), head, _("Agents"), nb(" · ".join(counts)), ic("chevron", "chevron"), "".join(rows)))


PLAN_SIGNS = {"fait": ("resolu", "c-discret"), "cours": ("cours", "c-calme tourne"), "pause": ("pause", "c-discret"),
              "attente": ("veille", "c-discret")}  # i18n-ok : nom d'icône
PLAN_WORDS = {"fait": N_("done"), "cours": N_("in progress"), "pause": N_("paused"), "attente": N_("upcoming")}  # i18n-ok : clés = états des étapes


def plan_block(plan):
    """Le plan d'une session, collé en bas de son fil tant qu'il n'est pas fini. Replié : un anneau d'avancement,
    « faites/total » et l'étape du moment. Ouvert : toutes les étapes. Vide quand il n'y a pas de plan."""
    if not plan or not plan.get("steps"):
        return ""
    steps = plan["steps"]
    done = sum(1 for st in steps if st["state"] == "fait")
    now = next((st for st in steps if st["state"] in ("cours", "pause")), None) or next(st for st in steps if st["state"] != "fait")
    rows = "".join('<li class="%s">%s<span>%s<span class="lecteur"> (%s)</span></span></li>'
                   % (st["state"], ic(*PLAN_SIGNS.get(st["state"], PLAN_SIGNS["attente"])), e(st["text"]), _(PLAN_WORDS[st["state"]]) if st["state"] in PLAN_WORDS else "")  # i18n-ok : vient de N_()
                   for st in steps)
    return ('<details class="plan" data-k="plan"><summary aria-label="%s">%s'
            '<span class="plan-compte" aria-hidden="true">%d/%d</span><span class="plan-titre" aria-hidden="true">%s</span>%s</summary>'
            '<ol class="plan-liste">%s</ol></details>'
            % (_("Plan: %d of %d. %s: %s") % (done, len(steps), _("Paused") if now["state"] == "pause" else _("In progress"), e(now["text"])),
               ring(done * 100.0 / len(steps), "anneau"), done, len(steps), e(now["text"]), ic("chevron", "chevron"), rows))


def chat(slug, who, title, subtitle, items, rev, activity, status_text, composer, token, glob, tab=None,
         chips=None, pending="", older=False, now=None, starter=False, asks=None, running=False, resumable=False, why=None,
         plan=None, work=None, agents=None, status_kind=None, sheet="", files="", links=None):
    """composer : None si on ne peut pas écrire, sinon le texte d'invite ; activity : busy, idle, blocked, stopped, none."""
    right = settings_button(slug) if tab is not None else (
        '<a class="rond" href="%s" aria-label="%s">%s</a>' % (e(files), _("Files of %s") % e(who), ic("dossier")) if files else "")
    out = [header("/p/%s/" % slug, _("Back to project %s") % slug, slug if tab is not None else title, right)]
    if tab is not None:
        out.append(tabs(slug, tab))
    if subtitle:
        out.append('<p class="intro">%s</p>' % inline(subtitle, links))
    if sheet:
        out.append('<div class="rangee"><a class="lien-discret" href="%s">%s</a></div>' % (e(sheet), _("Read the task sheet")))
    if chips:
        out.append('<div class="pastilles" style="margin-top:var(--e3)">%s</div>' % "".join(chips))
    out.append('<p class="fil-etat" id="state">%s</p>' % status_line(activity, status_text, status_kind))
    out.append('<div class="actions" id="controls">%s</div>' % session_controls(slug, who, running, resumable, token))
    if starter:
        out.append('<ul class="panneau coordinateur">%s</ul>' % start_form(slug, token))
    if older:
        out.append('<p class="sys" style="margin-top:var(--e4)"><a href="?tout=1">%s</a></p>' % _("Also show older messages"))
    src = "/p/%s/fil?qui=%s" % (e(slug), e(who))
    out.append('<div class="fil" id="thread" data-rev="%s" data-src="%s">%s</div>' % (e(rev), src, thread_html(items, slug)))
    out.append('<div id="raison">%s</div>' % reason_block(slug, who, why, resumable, token))
    out.append('<div id="asks">%s</div>' % ask_block(slug, who, asks or [], token))
    # Le bas du fil reste collé à l'écran : le plan de la session tant qu'il n'est pas fini, puis de quoi lui écrire.
    form = ""
    if composer:
        mic = ('<button class="touche" type="button" id="micro" aria-label="%s" aria-pressed="false" hidden>%s%s%s</button>'
               % (_("Dictate"), ic("micro", "ic-micro"), ic("carre", "ic-arret"), ic("cours", "ic-attente tourne"))) if glob.get("dictation") else ""
        strip = ('<div class="dictee" id="dictee" aria-hidden="true" hidden><span class="dictee-point"></span>'
                 '<canvas class="dictee-onde"></canvas><span class="dictee-temps">0:00</span></div>') if mic else ""
        form = ('<form id="say" method="post" action="/p/%s/dire" enctype="multipart/form-data">'
                '<input type="hidden" name="token" value="%s"><input type="hidden" name="qui" value="%s">'
                '<ul class="commandes" id="commandes" role="listbox" aria-label="%s" hidden></ul>'
                '<div class="joints" id="joints" hidden></div>'
                '<p class="commande-aide" id="commande-aide" aria-live="polite" hidden></p>'
                '%s<div class="saisir">'
                '<button class="touche" type="button" id="joindre" aria-label="%s">%s</button>'
                '<input type="file" id="fichiers" name="fichiers" multiple hidden>'
                '<textarea name="texte" rows="1" placeholder="%s" aria-label="%s" autocomplete="off"'
                ' aria-autocomplete="list" aria-controls="commandes"></textarea>'
                '%s<button class="envoi" type="submit" aria-label="%s">%s%s</button></div></form>'
                '<p class="envoye" id="sent" aria-live="polite"></p>'
                % (e(slug), e(token), e(who), _("Commands"), strip, _("Attach files or images"), ic("joindre"), e(composer), e(composer), mic,
                   _("Send"), ic("envoi", "ic-envoi"), ic("cours", "ic-attente tourne")))
    out.append('<div class="reponse"><div id="travail">%s</div><div id="agents">%s</div><div id="plan">%s</div>%s</div>'
               % (work_block(work), agents_block(agents or []), plan_block(plan), form))
    return page(title, "\n".join(out), glob, script=True, now=now, talk=True)


# ---------------------------------------------------------------------------
# Réglages d'un projet : modèle, effort, ultracode
# ---------------------------------------------------------------------------
def choice(name, label, options, value, translate=True):
    """Un menu. translate : les libellés viennent de N_() ; False pour des noms propres (propriétaire GitHub, licence)
    ou des libellés déjà traduits."""
    opts = "".join('<option value="%s"%s>%s</option>' % (e(str(k)), " selected" if str(k) == str(value) else "",
                                                          e(_(v) if translate and isinstance(v, str) else str(v)))  # i18n-ok : libellés venus de N_()
                   for k, v in options)
    return ('<div class="champ"><label for="f-%s">%s</label><select id="f-%s" name="%s">%s</select>%s</div>'
            % (name, label, name, name, opts, ic("choix")))


def settings_fields(s, default_prompt, level="h2"):
    """Les trois blocs de réglages, communs à la page Réglages et à l'ajout d'un projet."""
    return ('<li class="ligne">%s<%s class="ligne-titre large">%s</%s><div class="ligne-suite champs">%s%s</div></li>'
            '<li class="ligne">%s<%s class="ligne-titre large">%s</%s><div class="ligne-suite champs">%s%s%s</div></li>'
            '<li class="ligne bascule lie">%s<%s class="ligne-titre"><label for="f-ultracode">%s</label></%s>'
            '<span class="ligne-age"><input class="interrupteur" id="f-ultracode" name="ultracode" value="on" type="checkbox" role="switch"%s></span>'
            '<p class="ligne-statut libre">%s</p>'
            '<div class="ligne-suite depend"><div class="pile"><label for="f-consigne">%s</label>'
            '<textarea class="texte-long" id="f-consigne" name="consigne" rows="8" maxlength="4000">%s</textarea></div>'
            '<button class="lien-discret" type="button" data-defaut-pour="f-consigne" data-defaut="%s">%s</button>'
            "</div></li>"
            '<li class="ligne bascule">%s<%s class="ligne-titre"><label for="f-fusion">%s</label></%s>'
            '<span class="ligne-age"><input class="interrupteur" id="f-fusion" name="fusion" value="on" type="checkbox" role="switch"%s></span>'
            '<p class="ligne-statut libre">%s</p>'
            '<div class="ligne-suite depend">%s<p class="ligne-statut libre" style="margin-top:var(--e2)">%s</p></div></li>'
            % (ic("coord", "c-calme"), level, _("Coordinator"), level,
               choice("coord_modele", _("Model"), MODELS, s["coord_model"]),
               choice("coord_effort", _("Effort"), EFFORTS, s["coord_effort"]),
               ic("enfants", "c-calme"), level, _("Children"), level,
               choice("enfant_modele", _("Model"), MODELS, s["child_model"]),
               choice("enfant_effort", _("Effort"), EFFORTS, s["child_effort"]),
               choice("enfants", _("At most in parallel"), [(n, n) for n in range(1, 9)], s["max_children"]),
               ic("ultra", "c-calme"), level, _("Ultracode for the children"), level, " checked" if s["ultracode"] else "",
               _("Each child organizes its own work into workflows of several agents. It is safer on hard tasks, and it uses "
                 "noticeably more tokens."),
               _("Instruction for its workflows (optional)"),
               e(s.get("prompt") or ""), e(default_prompt), _("Restore the default text"),
               ic("fusion", "c-calme"), level, _("Merge PRs without me"), level, " checked" if s.get("auto_merge") else "",
               _("When a child has finished and the CI of its PR is green, the dashboard merges it itself, without tokens. "
                 "Nothing is merged if changes are requested or if the PR has a conflict. Without CI, the PR is merged as soon "
                 "as the child has finished."),
               choice("methode", _("Merge method"), MERGE_METHODS, s.get("merge_method") or "squash"),
               _("The method is a project rule: if the repository refuses it, the dashboard tells you and does not merge any "
                 "other way.")))


CONNECTOR_STATE = {  # i18n-ok : les clés sont les états que donne le front
    "auth": N_("to reconnect on claude.ai"), "ko": N_("unreachable right now"),
    "chrome": N_("To enable once in Claude Code, on the computer: /chrome"),
    "node": N_("It needs the node program, which is not found on this computer.")}


def connectors_block(slug, token, view):
    """Les connecteurs que les sessions du projet gardent : un interrupteur par connecteur du compte ou du Mac."""
    if view is None:
        return ""
    rows, kept = view.get("rows"), view.get("kept")
    head = ('<h2 class="bloc-titre" id="connecteurs" style="margin-top:var(--e8)">%s</h2>'
            '<p class="intro" style="margin-top:0">%s</p>'
            % (_("Connectors"),
               _("The ones you turn on are available to the coordinator and the children of this project. Each one adds its "
                 "tools to the context reread on every call: keep only those the project uses. The list gathers the connectors "
                 "of your account, Claude in Chrome and the Claude app extensions installed on this computer. The change applies "
                 "to sessions launched or woken afterwards; the coordinator picks it up at its next message.")))
    reread = post_button("/p/%s/reglages" % slug, _("Reload the list"), token, (("action", "connecteurs-relire"),), "lien-discret")
    if rows is None:
        return head + ('<p class="vide" style="margin-top:var(--e4)">%s</p><div class="actions" style="padding-left:0">%s</div>'
                       % (_("The list is being read from Claude Code. Reload the page in a few seconds."), reread))
    if not rows:
        return head + ('<p class="vide" style="margin-top:var(--e4)">%s</p>'
                       '<div class="actions" style="padding-left:0">%s</div>'
                       % (_("No connectors on this account or on this computer."), reread))
    lines = []
    for n, r in enumerate(rows):
        # Sans liste, les sessions reçoivent tout ce que Claude Code charge de lui-même : pas les extensions de l'app
        # Claude, qui ne sont branchées que si tu les actives ici.
        on = r.get("local") != "extension" if kept is None else r["key"] in kept
        # ce qui ne va pas, sinon ce que c'est
        note = (_(CONNECTOR_STATE[r.get("status")]) if r.get("status") in CONNECTOR_STATE else "") or r.get("hint", "")  # i18n-ok : vient de N_()
        if r.get("status") == "auth" and not r.get("account"):  # une extension ou un serveur du Mac se reconnecte dans Claude Code
            note = _("to reconnect in Claude Code, on the computer (/mcp)")
        lines.append('<li class="ligne bascule">%s<h3 class="ligne-titre"><label for="c-%d">%s</label></h3>'
                     '<span class="ligne-age"><input class="interrupteur" id="c-%d" name="garder" value="%s" type="checkbox" role="switch"%s></span>'
                     '%s</li>'
                     % (ic("depot" if r.get("account") else "dossier", "c-calme"), n, e(r["label"]), n, e(r["key"]), " checked" if on else "",
                        '<p class="ligne-statut libre%s">%s</p>' % (" c-ambre" if r.get("status") in ("auth", "chrome", "node") else "", e(note)) if note else ""))
    first = ('<p class="pied" style="padding-left:0;margin-top:var(--e3)">%s</p>'
             % _("This project has no list yet: its sessions get everything. Save to set one.") if kept is None else "")
    return head + first + (
        '<form method="post" action="/p/%s/reglages"><input type="hidden" name="token" value="%s">'
        '<input type="hidden" name="action" value="connecteurs"><ul class="panneau connecteurs">%s</ul>'
        '<button class="bouton plein bouton-principal" type="submit">%s</button></form>'
        '<div class="actions" style="padding-left:0">%s</div>'
        % (e(slug), e(token), "".join(lines), _("Save connectors"), reread))


def settings(slug, s, mode, token, glob, saved=False, coordinator=None, default_prompt="", repos=None, connectors=None):
    """s : réglages du projet ; coordinator : {exists, busy, stale, launch} ou None ; connectors : {rows, kept, age}."""
    out = [header("/p/%s/" % slug, _("Back to project %s") % slug, _("Settings")),
           '<p class="intro">%s</p>' % (_("Project %s. These settings apply to sessions launched afterwards; those already running "
                                          "keep theirs.") % e(slug))]
    top = []
    if saved:
        top.append(notice("ok", {"connecteurs": _("Connectors saved"), "relu": _("Connector list reloaded")}.get(saved, _("Settings saved")),  # i18n-ok : clés = valeurs de saved
                          _("They apply to sessions launched or woken from now on.") if saved == "connecteurs" else ""))  # i18n-ok : valeur de saved
    if not s.get("supported", True):
        top.append(notice("", _("This project needs an update"),
                          _("It was installed with an older version, which does not read the coordinator's model or "
                            "ultracode. Run <code>install-coordinator.sh</code> again in its folder.")))
    if coordinator and coordinator.get("exists") and coordinator.get("stale") and s.get("supported", True):
        launch = coordinator.get("launch") or []
        had = (_("It was launched with %s, effort %s.") % (model_name(launch[0]), effort_name(launch[1]))
               if len(launch) >= 2 else _("It was launched before these settings."))
        if coordinator.get("busy"):
            action = '<p class="ligne-statut libre">%s</p>' % _("It is working: restart it when it has finished its turn.")
        else:
            action = ('<form method="post" action="/p/%s/coordinateur/relancer"><input type="hidden" name="token" value="%s">'
                      '<button class="bouton" type="submit">%s</button></form>' % (e(slug), e(token), _("Restart the coordinator")))
        top.append(notice("", _("The running coordinator keeps its old settings"),
                          e(had) + " " + _("Restarting it gives it those of the project: it picks up the same conversation in a "
                                           "copy of its session, which it rereads in full."), action))
    if top:
        out.append('<ul class="lignes haut">%s</ul>' % "".join(top))
    label = mode_label(mode) if mode else ""
    perms = ('<li class="ligne">%s<h2 class="ligne-titre">%s</h2><span class="ligne-age">'
             '<a class="lien-discret" href="/p/%s/mode">%s</a></span><p class="ligne-statut libre%s">%s</p></li>'
             % (ic("garde", "c-calme"), _("Permissions"), e(slug), _("Change mode"), " c-rouge" if mode == "bypassPermissions" else "",
                _("Mode: %s") % e(label)) if mode else "")  # i18n-ok : identifiant du mode
    if repos and repos.get("repos"):
        # Les dépôts sur lesquels le coordinateur et les enfants travaillent.
        itself = (_("%s (the folder itself)") % "").strip()  # le dossier lui-même est nommé par front.py avec ce texte
        names = [r["name"] for r in repos["repos"] if itself not in r["name"]]
        waiting = sum(1 for r in repos["repos"] if not r["trusted"])
        text = ", ".join(e(n) for n in names[:12])
        if len(names) > 12:
            text = _("%s and %d others") % (text, len(names) - 12)
        if waiting:
            text += _('. <span class="c-ambre">%s</span> in Claude Code: <a href="%s">approve</a>') % (
                plural(waiting, "folder is not approved", "folders are not approved"),
                "/confiance?dossier=" + e(urllib.parse.quote(repos["path"])))
        add = ('<span class="ligne-age"><a class="lien-discret" href="/projets/depots?dossier=%s">%s</a></span>'
               % (e(urllib.parse.quote(repos["path"])), _("Add from GitHub")) if repos["kind"] == "multi" else "")
        perms += ('<li class="ligne">%s<h2 class="ligne-titre">%s</h2>%s<p class="ligne-statut libre">%s</p></li>'
                  % (ic("depot", "c-calme"), plural(len(names), "repository", "repositories"), add, text))
    out.append('<form method="post" action="/p/%s/reglages"><input type="hidden" name="token" value="%s">'
               '<ul class="lignes formulaire">%s%s</ul>'
               '<button class="bouton plein bouton-principal" type="submit">%s</button></form>'
               % (e(slug), e(token), settings_fields(s, default_prompt), perms, _("Save settings")))
    out.append(connectors_block(slug, token, connectors))
    out.append('<ul class="panneau action-seule"><li><a class="ligne va" href="/p/%s/supprimer">%s'
               '<span class="ligne-titre c-rouge">%s</span>%s</a></li></ul>'
               % (e(slug), ic("corbeille", "c-rouge"), _("Remove this project from tracking"), ic("droite", "va-signe")))
    return page(_("Settings, %s") % slug, "\n".join(out), glob, script=True)


# ---------------------------------------------------------------------------
# Changement de mode
# ---------------------------------------------------------------------------
ROOT_NO_BYPASS = N_("The front runs as root, and Claude Code refuses the no-guardrails mode for root. Use an ordinary "
                    "account to turn it on.")


def mode(slug, current, token, glob, result=None):
    out = [header("/p/%s/" % slug, _("Back to project %s") % slug, _("Permission mode")),
           '<p class="intro">%s</p>'
           % _("Claude Code does not change the mode of a session that is already running. The new mode applies to the next "
               "children and to those that are blocked or stopped, resumed right away in a copy of their session, except those "
               "you stopped yourself or that are waiting for another PR. "
               "The coordinator picks it up when you restart it, from the project settings.")]
    if result is not None:
        ok, lines = result
        out.append('<ul class="lignes haut">%s</ul>'
                   % notice("ok" if ok else "bad", _("Mode changed") if ok else _("The mode did not change"), bullet_list(lines[-10:])))
    verbs = {"auto": N_("Switch to automatic mode"), "acceptEdits": N_("Switch to mode with requests"),  # i18n-ok : clés = modes
             "bypassPermissions": N_("Switch to no-guardrails mode")}
    rows = []
    for key in ("auto", "acceptEdits", "bypassPermissions"):  # i18n-ok : identifiants des modes
        label, desc = mode_label(key), mode_desc(key)
        active = key == current
        danger = key == "bypassPermissions"  # i18n-ok : identifiant du mode
        text = e(desc)
        if danger:
            text += bullet_list([
                _("Every command runs without asking, with your rights on this computer and your GitHub login."),
                _("Nothing protects you from a malicious instruction read in a file, a PR or a web page."),
                _("Anthropic reserves this mode for isolated machines."),
                _("The project's prohibitions (push to main, force push, PR merge, account change) are still applied to "
                  "recognized commands, but an agent without guardrails can get around them.")])
        form = ""
        if danger and os.geteuid() == 0:
            form = '<p class="ligne-statut libre">%s</p>' % _(ROOT_NO_BYPASS)  # i18n-ok : ROOT_NO_BYPASS vient de N_()
        elif not active:
            form = ('<form class="ligne-suite" method="post" action="/p/%s/mode"><input type="hidden" name="token" value="%s">'
                    '<input type="hidden" name="mode" value="%s">' % (e(slug), e(token), e(key)))
            if danger:
                form += ('<label class="coche"><input type="checkbox" name="confirm" value="oui" required>'
                         "<span>%s</span></label>"
                         % _("I understand what this mode removes, and I turn it on for the whole project."))
            form += ('<label class="coche"><input type="checkbox" name="working" value="oui">'
                     "<span>%s</span></label>"
                     '<div class="rangee" style="margin-top:var(--e2)"><button class="bouton%s" type="submit">%s</button></div></form>'
                     % (_("Also resume the children that are working. Their copy starts its plan over, which uses tokens."),
                        " danger" if danger else "", _(verbs[key])))  # i18n-ok : vient de N_()
        rows.append('<li class="ligne">%s<h2 class="ligne-titre">%s</h2><span class="ligne-age">%s</span>'
                    '<div class="ligne-statut libre">%s</div>%s</li>'
                    % (ic("garde", "c-rouge" if danger else ("c-vert" if active else "c-calme")), _("Mode: %s") % e(label),
                       _("current") if active else "", text, form))
    out.append('<ul class="lignes formulaire">%s</ul>' % "".join(rows))
    return page(_("Permission mode"), "\n".join(out), glob)


# ---------------------------------------------------------------------------
# Comptes : changer, ajouter
# ---------------------------------------------------------------------------
def confirm_switch(account, project_names, token, glob, warn=""):
    names = ", ".join(project_names) or _("no project")
    steps = bullet_list([
        _("claude-swap switches Claude Code to this account."),
        _("Running sessions are not interrupted: children and coordinator move to this account on their own at their next "
          "call to the model, within thirty seconds at most."),
        _("The children that the usage limit had stopped mid-task are resumed. They carry on in the same session.")]
        + ([warn] if warn else []))
    body = (header("/", _("All projects"), _("Change account")) +
            '<ul class="lignes formulaire"><li class="ligne">%s<h2 class="ligne-titre large">%s</h2>'
            '<div class="ligne-statut libre">%s%s</div>'
            '<form class="ligne-suite" method="post" action="/switch"><input type="hidden" name="token" value="%s">'
            '<input type="hidden" name="account" value="%d">'
            '<div class="rangee"><button class="bouton plein" type="submit">%s</button>'
            '<a class="bouton" href="/">%s</a></div></form></li></ul>'
            % (ring(account.get("weekPct") or 0, "c-calme"), _("Switch to account %s?") % e(str(account.get("label") or "")),
               _("Here is what happens for each project (%s).") % e(names), steps,
               e(token), int(account["number"]), _("Switch to this account"), _("Cancel")))
    return page(_("Change account"), body, glob)


def add_account(token, glob):
    body = (header("/", _("All projects"), _("Add an account")) +
            '<ul class="lignes formulaire">'
            '<li class="ligne">%s<h2 class="ligne-titre large">%s</h2>'
            '<p class="ligne-statut libre">%s</p>'
            '<form class="ligne-suite" method="post" action="/accounts/add-current"><input type="hidden" name="token" value="%s">'
            '<button class="bouton plein" type="submit">%s</button></form></li>'
            '<li class="ligne">%s<h2 class="ligne-titre large">%s</h2>'
            '<p class="ligne-statut libre">%s</p>'
            '<form class="ligne-suite" method="post" action="/accounts/login/start"><input type="hidden" name="token" value="%s">'
            '<div class="pile"><label for="alias">%s</label>'
            '<input class="saisie" id="alias" type="text" name="alias" maxlength="30" pattern="[A-Za-z0-9._-]*" autocomplete="off" '
            'autocapitalize="off" placeholder="%s"></div>'
            '<div class="rangee" style="margin-top:var(--e3)"><button class="bouton plein" type="submit">%s</button></div>'
            "</form></li></ul>"
            % (ic("resolu", "c-calme"), _("The account signed in on this computer"),
               _("Save the account Claude Code is signed in with right now. To do once, for your first account."),
               e(token), _("Save this account"),
               ic("plus", "c-calme"), _("Another account"),
               _("Open a sign-in for another account. The active account is not touched. You sign in yourself on the Claude "
                 "page, then paste here the code it shows."),
               e(token), _("Short name to recognize it (optional)"), _("personal, work"), _("Sign in another account")))
    return page(_("Add an account"), body, glob)


def login(state, url, text, token, glob, who="", number=None):
    """state : none, starting, waiting_code, finishing, done, failed, cancelled ; who : le compte à reconnecter, s'il y en a un."""
    head = header("/", _("All projects"), _("Sign in again to an account") if who else _("Sign in another account"))
    if state == "none":
        return page(_("Sign-in"), head + '<p class="intro">%s</p>'
                    '<div class="rangee" style="margin-top:var(--e5)"><a class="bouton plein" href="/accounts/add">%s</a></div>'
                    % (_("No sign-in in progress."), _("Add an account")), glob)
    if state in ("starting", "finishing"):
        label = _("Preparing the sign-in link…") if state == "starting" else _("Checking the code…")
        return page(_("Sign-in"), head + '<p class="fil-etat">%s<span>%s</span></p>' % (sign("run"), label), glob, refresh=2)
    if state == "waiting_code":
        body = (head + '<ul class="lignes formulaire">'
                '<li class="ligne"><span class="etape">1</span><h2 class="ligne-titre large">%s</h2>'
                '<p class="ligne-statut libre">%s</p>'
                '<div class="ligne-suite"><a class="bouton plein" href="%s" target="_blank" rel="noopener noreferrer">%s</a></div></li>'
                '<li class="ligne"><span class="etape">2</span><h2 class="ligne-titre large">%s</h2>'
                '<form class="ligne-suite" method="post" action="/accounts/login/code"><input type="hidden" name="token" value="%s">'
                '<input class="saisie" type="text" name="code" required autocomplete="off" autocapitalize="off" autocorrect="off" '
                'spellcheck="false" placeholder="%s" aria-label="%s">'
                '<div class="rangee" style="margin-top:var(--e3)"><button class="bouton plein" type="submit">%s</button></div>'
                "</form></li></ul>"
                '<form method="post" action="/accounts/login/cancel" style="margin-top:var(--e6)"><input type="hidden" name="token" value="%s">'
                '<button class="lien-discret" type="submit">%s</button></form>'
                % (_("Sign in with account %s") % e(who) if who else _("Sign in with the account to add"),
                   _("Open the link in a window where this account can sign in. A window already signed in to claude.ai with "
                     "another account would use that one without asking: when in doubt, copy the link into a private "
                     "browsing window. If another account signs in, nothing is changed.") if who
                   else _("Open the link in a private browsing window. A window already signed in to claude.ai would use "
                          "its own account without asking. If the link opens in a normal window, copy it and paste it "
                          "in a private window."),
                   e(url), _("Open the sign-in page"), _("Paste the code shown at the end"), e(token),
                   _("Sign-in code"), _("Sign-in code"), _("Confirm the code"), e(token), _("Cancel the sign-in")))
        return page(_("Sign-in"), body, glob)
    kind = {"done": "ok", "failed": "bad"}.get(state, "")
    shown = text or {"cancelled": _("Sign-in cancelled. Nothing was changed.")}.get(state, state)
    if state == "done":
        buttons = '<a class="bouton plein" href="/">%s</a>' % _("Back to accounts")
    elif number:  # reconnexion manquée ou annulée : on la relance pour le même compte
        buttons = relogin_form({"number": number}, token) + '<a class="bouton" href="/">%s</a>' % _("Back to accounts")
    else:
        buttons = ('<a class="bouton plein" href="/">%s</a><a class="bouton" href="/accounts/add">%s</a>'
                   % (_("Back to accounts"), _("Start over")))
    return page(_("Sign-in"), head + '<ul class="lignes haut">%s</ul>'
                % notice(kind, e(shown), "", '<div class="rangee">%s</div>' % buttons), glob)


# ---------------------------------------------------------------------------
# Ajouter un projet
# ---------------------------------------------------------------------------
def crumbs(view):
    """Le chemin du dossier courant, chaque segment cliquable."""
    names = [n for n in view["short"].split("/") if n]
    parts = view["path"].split("/")
    base = len(parts) - (len(names) - 1)
    out = []
    for i, name in enumerate(names):
        target = "/".join(parts[:base + i]) or "/"
        last = i == len(names) - 1
        out.append('<a href="/projets/nouveau?dossier=%s"%s>%s</a>'  # i18n-ok : adresse
                   % (e(urllib.parse.quote(target)), ' aria-current="page"' if last else "", e(name)))
    return '<nav class="chemin" aria-label="%s">%s</nav>' % (_("Current folder"), '<span aria-hidden="true">/</span>'.join(out))


VA = ic("droite", "va-signe")  # le chevron d'une rangée qui mène ailleurs


def new_project(view, token, glob, result=None, settings=None, default_prompt=""):
    """view : {path, short, parent, entries, kind, repos, name, taken, recents}. Choisir un dossier, puis l'installer."""
    out = [header("/", _("All projects"), _("Add a project")),
           '<p class="intro">%s</p>' % _("A project is a git repository, or a folder that holds several repositories. Pick it on this "
                                         "computer, in your home folder. A folder without a repository can become one.")]
    if result is not None:
        ok, lines = result
        action = ""
        if ok and view.get("installed"):
            action = '<a class="bouton plein" href="/p/%s/">%s</a>' % (e(view["installed"]), _("Open the project"))
        out.append('<ul class="lignes haut">%s</ul>'
                   % notice("ok" if ok else "bad", _("Project installed") if ok else _("The installation failed"),
                            bullet_list(lines[-12:]), action))
    out.append('<section class="groupe">%s' % crumbs(view))

    if view["kind"] and settings:
        count = view.get("count", 0)
        if view["kind"] == "single":
            what = _("This folder is a git repository.")
            follow = _("Once installed here, the project will follow this repository.")
        else:
            what = _("This folder contains %s.") % plural(count, "git repository", "git repositories")
            follow = (_("Once installed here, the project will follow this repository.") if count == 1
                      else _("Once installed here, the project will follow these %d repositories.") % count)
        notes = [follow]
        if view.get("taken"):
            notes.append(_("This folder is already a project: installing it again updates it."))
        missing = [r for r in view["repos"] if not r["trusted"]]
        if missing:
            notes.append(_('%s in Claude Code, which refuses to start a session there. <a href="/confiance?dossier=%s">Approve them</a>')
                         % (plural(len(missing), "repository is not approved yet", "repositories are not approved yet"),
                            e(urllib.parse.quote(view["path"]))))
        if view["kind"] == "single" and token and view.get("github") in ("none", "unpushed"):
            publish = "/projets/depot-neuf?dossier=%s" % e(urllib.parse.quote(view["path"]))  # i18n-ok : adresse
            if view["github"] == "none":
                notes.append(_('This repository is not on GitHub yet: <a href="%s">publish it</a>. '
                               "The children need it to open their PRs.") % publish)
            else:
                notes.append(_('Its branch has not been pushed to GitHub yet: <a href="%s">push it</a>.') % publish)
        coord, child = settings_summary(settings)
        out.append('<form method="post" action="/projets/nouveau"><input type="hidden" name="token" value="%s">'
                   '<input type="hidden" name="dossier" value="%s"><ul class="lignes formulaire" style="margin-top:var(--e4)">'
                   '<li class="ligne">%s<h2 class="ligne-titre large">%s</h2><p class="ligne-statut libre">%s</p>'
                   '<div class="ligne-suite">'
                   '<div class="pile"><label for="nom">%s</label>'
                   '<input class="saisie" id="nom" type="text" name="nom" value="%s" maxlength="40" pattern="[A-Za-z0-9._-]+" required '
                   'autocomplete="off" autocapitalize="none" spellcheck="false"></div>'
                   '<div class="pile"><label for="tests">%s</label>'
                   '<input class="saisie" id="tests" type="text" name="tests" placeholder="npm test, npm run lint" autocomplete="off" '
                   'autocapitalize="none" spellcheck="false"></div></div></li>'
                   '<li><details class="avance"><summary class="ligne">%s<span class="ligne-titre">%s</span>'
                   '<span class="ligne-age">%s</span><span class="ligne-statut libre">%s</span></summary>'
                   '<ul class="lignes formulaire">%s</ul></details></li></ul>'
                   '<button class="bouton plein bouton-principal" type="submit">%s</button>'
                   '<p class="pied" style="padding-left:0">%s</p></form>'
                   % (e(token), e(view["path"]), ic("resolu", "c-vert"), what, " ".join(notes), _("Project name"), e(view["name"]),
                      _("Test commands the children can run (optional)"),
                      ic("reglages", "c-calme"), _("Advanced settings"), ic("chevron", "chevron"),
                      _("Coordinator: %s. Children: %s.") % (e(coord), e(child)),
                      settings_fields(settings, default_prompt, "h3"), _("Install the project here"),
                      _("Installing writes a <code>coord/</code> folder in the project and installs the agents in your Claude Code "
                        "home folder. Nothing is committed, no session is started.")))

    if view["kind"] != "single" and token:
        # Dans un dossier qui n'est pas lui-même un dépôt : on peut y créer un sous-dossier, et y cloner des dépôts.
        there = urllib.parse.quote(view["path"])
        actions = []
        if view.get("can_repo"):  # ni dépôt ni dépôts dedans : il peut en devenir un
            actions.append(entry("/projets/depot-neuf?dossier=%s" % e(there), ic("depot", "c-calme"), _("Create a git repository here"), go=True))  # i18n-ok : adresse
        if view["path"].count("/") > 2:  # pas à la racine du dossier personnel : il faut un dossier pour le projet
            actions.append(entry("/projets/depots?dossier=%s" % e(there), ic("depot", "c-calme"),  # i18n-ok : adresse
                                 _("Add repositories from GitHub"), calm=False, go=True))
        actions.append('<li><details class="avance"><summary class="ligne seule va">%s<span class="ligne-titre">%s</span>'
                       '%s</summary>'
                       '<form method="post" action="/projets/dossier" style="padding:var(--e2) 0 var(--e3) var(--retrait)">'
                       '<input type="hidden" name="token" value="%s"><input type="hidden" name="dossier" value="%s">'
                       '<input class="saisie" type="text" name="nom" maxlength="80" required autocomplete="off" autocapitalize="none" '
                       'spellcheck="false" aria-label="%s" placeholder="%s">'
                       '<div class="rangee" style="margin-top:var(--e3)"><button class="bouton" type="submit">%s</button></div>'
                       "</form></details></li>" % (ic("plus", "c-calme"), _("New folder"), ic("chevron", "va-signe"), e(token),
                                                   e(view["path"]), _("Folder name"), _("Folder name"), _("Create and open")))
        out.append('<ul class="panneau serre" style="margin-top:var(--e3)">%s</ul>' % "".join(actions))

    rows = []
    for item in view["entries"]:
        href = "/projets/nouveau?dossier=%s" % e(item["link"])  # i18n-ok : adresse
        if item["repo"]:
            rows.append('<li><a class="ligne seule va" href="%s">%s<span class="ligne-titre">%s</span>'
                        '<span class="ligne-age">%s</span>%s</a></li>' % (href, ic("depot", "c-vert"), e(item["name"]), _("git repository"), VA))
        elif item["repos"]:
            rows.append('<li><a class="ligne seule va" href="%s">%s<span class="ligne-titre">%s</span>'
                        '<span class="ligne-age">%s</span>%s</a></li>' % (href, ic("dossier", "c-calme"), e(item["name"]), _("contains repositories"), VA))
        else:
            rows.append('<li><a class="ligne seule va" href="%s">%s<span class="ligne-titre c-calme">%s</span>%s</a></li>'
                        % (href, ic("dossier", "c-discret"), e(item["name"]), VA))
    if rows:
        if view["kind"]:
            out.append('<h2 class="titre-liste">%s</h2>' % _("Subfolders"))
        out.append('<ul class="panneau serre">%s</ul>' % "".join(rows))
    elif view.get("protected"):
        out.append('<p class="vide">%s</p>' % _("Nothing to show here. macOS protects this folder: if it holds your repositories, allow "
                                                "access on the Mac when it asks, or keep your projects elsewhere."))
    elif not view["kind"]:
        out.append('<p class="vide">%s</p>' % _("This folder has no subfolder."))
    out.append("</section>")
    if view.get("recents"):
        out.append('<section class="bloc"><h2 class="bloc-titre">%s</h2><ul class="panneau serre">%s</ul></section>'
                   % (_("Folders already opened in Claude Code"),
                      "".join('<li><a class="ligne seule va" href="/projets/nouveau?dossier=%s">%s<span class="ligne-titre">%s</span>%s</a></li>'  # i18n-ok : adresse
                              % (e(r["link"]), ic("dossier", "c-calme"), e(r["short"]), VA) for r in view["recents"])))
    return page(_("Add a project"), "\n".join(out), glob, script=True)


def instructions(slug, text, token, glob, saved=False):
    out = [header("/p/%s/contexte" % slug, _("Back to the project context"), _("Instructions")),
           '<p class="intro">%s</p>' % (_("The permanent rules of the project %s. The coordinator and each child read them when they "
                                          "start: a change applies to the sessions launched afterwards.") % e(slug))]
    if saved:
        out.append('<ul class="lignes haut">%s</ul>' % notice("ok", _("Instructions saved")))
    out.append('<form method="post" action="/p/%s/consignes" style="margin-top:var(--e5)"><input type="hidden" name="token" value="%s">'
               '<textarea class="texte-long" name="texte" rows="18" maxlength="60000" aria-label="%s" '
               'spellcheck="false" style="min-height:320px">%s</textarea>'
               '<button class="bouton plein bouton-principal" type="submit">%s</button></form>'
               % (e(slug), e(token), _("Project instructions"), e(text), _("Save the instructions")))
    return page(_("Instructions, %s") % slug, "\n".join(out), glob)




def short_when(ts, now):
    """« 10 h » pour ce qui date de moins d'un jour, « 16 nov. » ensuite."""
    if now - ts < 86400:
        return nb(since(now - ts))
    d = datetime.datetime.fromtimestamp(ts)
    return nb(i18n.date_text(d, short=True))


def kilo(n):
    if n >= 1048576:
        return size_text(n)
    if n < 1024:
        return plural(n, "byte", "bytes")
    size = i18n.decimal(n / 1024.0)
    return "%s %s" % (size[:-2] if size.endswith((",0", ".0")) else size, _("KB"))


def file_href(slug, zone, rel):
    return "/p/%s/fichier?z=%s&amp;f=%s" % (e(slug), e(zone), e(urllib.parse.quote(rel)))  # i18n-ok : adresse


def entry(href, icon, name, right="", calm=False, go=True):
    """Une rangée-lien ; go : elle porte le chevron des rangées qui mènent ailleurs."""
    return ('<li><a class="ligne seule%s" href="%s">%s<span class="ligne-titre%s">%s</span><span class="ligne-age">%s</span>%s</a></li>'
            % (" va" if go else "", href, icon, " c-calme" if calm else "", e(name), right, ic("droite", "va-signe") if go else ""))


def section(key, title, count, rows, before="", after=""):
    """Un groupe de fichiers : sous-titre repliable (mémorisé par data-k), annonce éventuelle, panneau, note sous le panneau."""
    return ('<details class="groupe liste" data-k="ctx-%s" open><summary class="groupe-titre">%s <span class="nombre">· %s</span>%s</summary>'
            '%s<ul class="panneau serre">%s</ul>%s</details>'
            % (key, title, i18n.thousands(count), ic("chevron", "chevron"), before, "".join(rows), '<p class="bloc-pied">%s</p>' % after if after else ""))


def section_actions(items):
    """Les actions d'une section : des boutons en tête, sous le titre, distincts des fichiers listés dessous.
    items : [(adresse, icône, libellé, pastille HTML ou "")]."""
    items = [it for it in items if it]
    if not items:
        return ""
    return '<div class="rangee actions-groupe">%s</div>' % "".join(
        '<a class="bouton action" href="%s">%s<span>%s</span>%s</a>' % (href, ic(icon), e(label), mark)
        for href, icon, label, mark in items)


def tree_rows(slug, zone, nodes, now):
    """Les lignes d'un arbre de fichiers : un dossier se déplie sur place, un fichier s'ouvre."""
    rows = []
    for n in nodes:
        when = short_when(n["mtime"], now)
        if not n["dir"]:
            rows.append(entry(file_href(slug, zone, n["rel"]), ic("doc", "c-calme"), n["name"], when))
        elif n.get("children") is None:  # trop d'éléments pour tout dessiner ici : le dossier a sa page
            rows.append(entry(file_href(slug, zone, n["rel"]), ic("dossier", "c-calme"), n["name"], when))
        else:
            inside = tree_rows(slug, zone, n["children"], now)
            inside.append(entry(file_href(slug, zone, n["rel"]), ic("dossier", "c-discret"),
                                _("Open this folder") if n["children"] else _("Empty folder: open it to add files"), calm=True))
            rows.append('<li><details class="branche" data-k="arbre-%s"><summary class="ligne seule va">%s<span class="ligne-titre">%s</span>'
                        '<span class="ligne-age">%s</span>%s</summary><ul class="imbrique">%s</ul></details></li>'
                        % (e(n["rel"]), ic("dossier", "c-calme"), e(n["name"]), when, ic("chevron", "va-signe"), "".join(inside)))
    return rows


def memory_request(slug, zone, rel, token, ask, whole=False):
    """Modifier la mémoire en le demandant, comme dans un projet Claude Code. ask : send, start, terminal ou vide."""
    if not ask or not token:
        return ""
    if ask == "terminal":
        return ('<p class="vide" style="margin-top:var(--e6)">%s</p>'
                % _("The coordinator runs in a terminal on the computer: ask it for the change there."))
    label = (_("Tell the coordinator what to change or delete in the memory") if whole
             else _("Or tell the coordinator what to change or delete in it"))
    hint = (_("The coordinator is not started: it will be started to handle your request, and it uses tokens as soon as it works.")
            if ask == "start" else _("It takes care of it on its next turn and answers you in its thread."))
    button = _("Start the coordinator with this request") if ask == "start" else _("Ask it")
    return ('<div class="panneau panneau-texte demande-memoire"><form method="post" action="/p/%s/fichier"><input type="hidden" name="token" value="%s">'
            '<input type="hidden" name="z" value="%s"><input type="hidden" name="f" value="%s">'
            '<input type="hidden" name="action" value="demander">'
            '<div class="pile"><label for="demande">%s</label>'
            '<textarea class="texte-long" id="demande" name="texte" rows="2" maxlength="1000" required style="min-height:72px" '
            'placeholder="%s"></textarea></div>'
            '<p class="pied" style="padding-left:0;margin-top:var(--e2)">%s</p>'
            '<div class="rangee" style="margin-top:var(--e3)"><button class="bouton" type="submit">%s</button>'
            '<a class="lien-discret" href="/p/%s/coordinateur">%s</a></div></form></div>'
            % (e(slug), e(token), e(zone), e(rel), label, _("Delete the old staging address"), hint, button, e(slug),
               _("See its thread")))


def memory_mark(f, now):
    """À droite d'un fichier de mémoire : ce qui cloche dans sa forme, sinon la date de sa dernière écriture."""
    if f.get("forme"):
        return '<span class="c-ambre">%s</span>' % _("format to review")
    return short_when(f["mtime"], now)


MEMORY_TYPES = {"project": N_("project"), "feedback": N_("feedback"), "reference": N_("reference"), "user": N_("person")}  # i18n-ok : clés = types des fichiers de mémoire


def form_fix(slug, rel, token, ask, asked, many=0):
    """De quoi faire remettre en forme par le coordinateur un fichier de mémoire (ou tous, si rel est vide) :
    (phrase, bouton). ask : send, start, terminal ou vide ; asked : secondes depuis une demande déjà faite."""
    if asked is not None:
        when = _("just now") if asked < 60 else _("%s ago") % nb(since(asked))
        return (_("Asked of the coordinator %s: it takes care of it in its turn, and the note disappears once everything is in order.") % when,
                '<a class="lien-discret" href="/p/%s/coordinateur">%s</a>' % (e(slug), _("See its thread")))
    if ask == "terminal":
        return (_("The coordinator runs in a terminal on the computer: ask it there to reformat them.") if many > 1
                else _("The coordinator runs in a terminal on the computer: ask it there to reformat it.")), ""
    if not token or ask not in ("send", "start"):
        return "", ""
    hint = (_("The coordinator is not started: it will be started for this, and it uses tokens as soon as it works.")
            if ask == "start" else _("The coordinator takes care of it on its next turn, without changing the meaning or losing anything."))
    label = _("Start and reformat") if ask == "start" else _("Have it reformatted")
    return hint, post_button("/p/%s/fichier" % slug, label, token, (("z", "memoire"), ("f", rel), ("action", "forme")))  # i18n-ok : valeurs de formulaire


def memory_form(form, ask, slug="", rel="", token=""):
    """Sur la page d'un fichier de mémoire : son sujet et son type, puis ce qui s'écarte de la forme convenue."""
    if not form:
        return ""
    out = []
    if form.get("description"):
        kind = MEMORY_TYPES.get(form.get("type") or "")
        out.append('<p class="pied" style="padding-left:0;margin-top:var(--e2)">%s%s</p>'
                   % (_("Type: %s.") % _(kind) + " " if kind else "", e(form["description"])))  # i18n-ok : kind vient de N_()
    wrong, notes = form.get("forme") or [], form.get("notes") or []
    if wrong:
        how, button = form_fix(slug, rel, token, ask, form.get("asked"))
        out.append('<ul class="lignes haut">%s</ul>' % notice(
            "", _("Format to review"), "%s %s" % (" ".join(e(t[:1].upper() + t[1:]) + "." for t in wrong), e(how)), button))
    if notes:
        out.append('<p class="pied" style="padding-left:0;margin-top:var(--e2)">%s</p>' % (_("Good to know: %s.") % e(_("; ").join(notes))))
    return "".join(out)


def memory_links(slug, html_text, known):
    """Dans un fichier de mémoire, les renvois s'ouvrent : [Titre](fichier.md) de l'index et [[nom]] entre fichiers."""
    if not known:
        return html_text

    def link(target, label):
        return '<a href="%s">%s</a>' % (file_href(slug, "memoire", target), label)
    html_text = re.sub(r"\[([^\]\[<>]+)\]\(([A-Za-z0-9._-]+\.md)\)",
                       lambda m: link(m.group(2), m.group(1)) if m.group(2) in known else m.group(0), html_text)
    return re.sub(r"\[\[([A-Za-z0-9._-]+)\]\]",
                  lambda m: link(m.group(1) + ".md", m.group(1)) if m.group(1) + ".md" in known else m.group(0), html_text)


def left_out(n):
    """Sous une liste de fichiers : combien sont absents parce que leur nom n'est pas de l'UTF-8 ; rien sinon."""
    if not n:
        return ""
    return i18n.form(n, "%d file left out: its name is not UTF-8.", "%d files left out: their names are not UTF-8.") % n


def context(slug, info, token, glob, note="", now=None):
    """L'onglet Contexte : ce que le coordinateur et les enfants savent du projet, hors du code."""
    now = now or time.time()
    out = [header("/", _("All projects"), slug, settings_button(slug)), tabs(slug, "contexte")]
    if note:
        out.append('<ul class="lignes haut">%s</ul>' % notice("ok", e(note)))
    out.append(rag_banner(slug, info.get("rag")))

    lost = info.get("skipped") or {}
    count = info.get("instructions", 0)
    out.append(section("instructions", _("Instructions"), 1 if count else 0, [
        entry("/p/%s/consignes" % e(slug), ic("note", "c-calme"), _("Project instructions"),
              plural(count, "line", "lines") if count else _("none for now"))]))

    memory = info.get("memory") or []
    limit = info.get("index_limit") or 0
    rows = [entry(file_href(slug, "memoire", f["name"]), ic("memoire", "c-calme"), f["name"],
                  '<span class="c-ambre">%s</span>' % _("almost full") if limit and f["name"] == "MEMORY.md" and f["size"] >= limit * 0.9
                  else memory_mark(f, now)) for f in memory]
    shown = rows[:5]
    if len(rows) > 5:
        shown.append('<li><details class="suite"><summary class="ligne seule">%s<span class="ligne-titre c-discret">%s</span>'
                     '</summary><ul class="imbrique">%s</ul></details></li>'
                     % (ic("chevron", "c-discret"), _("Show %d more") % (len(rows) - 5), "".join(rows[5:])))
    wrong = [f for f in memory if f.get("forme")]
    fix = ""
    if wrong:
        how, button = form_fix(slug, "", token, info.get("ask") or "", info.get("asked"), len(wrong))
        fix = annonce("", plural(len(wrong), "file to reformat", "files to reformat"), e(how), button)
    cons = info.get("consolidate")
    mark = ""
    if cons:
        mark = ('<span class="pastille">%s</span>' % _("asked") if cons.get("asked") is not None else
                '<span class="pastille ambre">%s</span>' % _("advised") if cons.get("advised") else "")
    actions = section_actions([
        (file_href(slug, "memoire", ""), "coord", _("Ask for a change"), ""),
        ("/p/%s/memoire" % e(slug), "plus", _("Import"), ""),  # i18n-ok : adresse
        ("/p/%s/consolider" % e(slug), "fusion", _("Consolidate"), mark) if cons else None])  # i18n-ok : adresse
    if not shown:
        shown.append('<li class="vide">%s</li>' % _("No memory file yet."))
    out.append(section("memoire", _("Memory"), len(memory), shown, actions + fix,
                       _("The coordinator and the children all write here: one file per subject, and a “tache-…” file per child task. "
                         "The MEMORY.md index is given to every session as soon as it starts. The other files are recalled to it when "
                         "they relate to the message received, and can be found through search.")
                       + (" " + left_out(lost["memory"]) if lost.get("memory") else "")))

    rows = []
    for link in info.get("linked") or []:
        state = (_("Read in place on this computer: %s") if link["exists"] else _("Not found on this computer: %s")) % e(link["short"])
        rows.append('<li><a class="ligne va" href="%s">%s<span class="ligne-titre">%s</span>%s'
                    '<span class="ligne-statut libre coupe">%s</span></a></li>'
                    % (file_href(slug, link["zone"], ""), ic("dossier", "c-calme" if link["exists"] else "c-rouge"), e(link["name"]),
                       ic("droite", "va-signe"), state))
    rows += tree_rows(slug, "fichiers", info.get("tree") or [], now)
    total = len(info.get("linked") or []) + len(info.get("tree") or [])
    if not rows:
        rows.append('<li class="vide">%s</li>' % _("Files, notes or folders you add for the children appear here."))
    out.append(section("fichiers", _("Files"), total, rows,
                       section_actions([("/p/%s/connaissances" % e(slug), "plus", _("Add files"), "")]),  # i18n-ok : adresse
                       after=left_out(lost.get("files"))))

    outputs = info.get("outputs") or []
    n_outputs = info.get("outputs_total", len(outputs))
    rows = []
    for f in outputs[:60]:
        by = '<span class="ligne-statut">%s</span>' % (_("Written by %s") % e(f["by"])) if f.get("by") else ""
        rows.append('<li><a class="ligne%s va" href="%s">%s<span class="ligne-titre">%s</span><span class="ligne-age">%s</span>%s%s</a></li>'
                    % ("" if by else " seule", file_href(slug, "artefacts", f["rel"]),
                       ic("doc", "c-calme"), e(f["name"]), short_when(f["mtime"], now), ic("droite", "va-signe"), by))
    if n_outputs > min(len(outputs), 60):
        rows.append(entry(file_href(slug, "artefacts", ""), ic("dossier", "c-discret"),  # i18n-ok : valeur d'adresse
                          _("See all %s artifacts") % i18n.thousands(n_outputs), size_text(info.get("outputs_size") or 0), calm=True))
    actions = ""
    if not rows:
        rows.append('<li class="vide">%s</li>' % _("The notes, analyses and reports the children write outside the code will appear here."))
    else:
        actions = section_actions([("/p/%s/tri" % e(slug), "trier", _("Sort the artifacts"), "")])  # i18n-ok : adresse
    out.append(section("artefacts", _("Artifacts"), n_outputs, rows, actions,
                       after=" ".join(x for x in (
                           _("The 60 most recent; all the others, folder by folder, under “See all”.") if n_outputs > 60 else "",
                           left_out(lost.get("outputs"))) if x)))
    if info.get("rag"):
        out.append(rag_section(slug, info["rag"], token, now))
    n_total = info.get("total", 0)
    total_text = glue("%s %s" % (i18n.thousands(n_total), i18n.form(n_total, "file or folder", "files and folders")))
    out.append('<p class="bloc-pied">%s</p>'
               % ((_("%s in the files and artifacts, with no limit on their number. Search covers them on the computer, without "
                     "tokens, except logs and raw data.")
                   if info.get("complete", True) else
                   _("More than %s in the files and artifacts, with no limit on their number. Search covers them on the computer, "
                     "without tokens, except logs and raw data."))
                  % total_text))
    return page(_("Context, %s") % slug, "\n".join(out), glob, script=True, now=now)


RAG_ACTIONS = {"ollama": N_("Open Ollama"), "modele": N_("Install the model"), "maj": N_("Update now"),  # i18n-ok : clés = valeurs d'action
               "reconstruire": N_("Rebuild the base"), "verifier": N_("Check")}  # i18n-ok : clés = valeurs d'action


def rag_button(slug, action, token, plain=False, fields=()):
    return post_button("/p/%s/recherche" % slug, _(RAG_ACTIONS[action]), token, (("action", action),) + tuple(fields),  # i18n-ok : RAG_ACTIONS vient de N_()
                       cls="bouton plein" if plain else "bouton")


def rag_banner(slug, rag):
    """En tête de l'onglet Contexte, quand la recherche ne marche pas entièrement : une ligne qui mène à son panneau."""
    st = (rag or {}).get("state") or {}
    if st.get("kind") not in ("bad", "watch"):
        return ""
    return annonce("bad" if st["kind"] == "bad" else "", e(st["title"]), "",
                   '<a class="lien-discret" href="#recherche">%s</a>' % _("See the search"))


def rag_section(slug, rag, token, now):
    """Le panneau « Recherche » de l'onglet Contexte : si elle marche, par mots-clés et par le sens, et de quoi la relancer."""
    h, progress, st = rag.get("health") or {}, rag.get("progress") or {}, rag.get("state") or {}
    kind = {"ok": "ok", "bad": "bad", "run": "run"}.get(st.get("kind"), "")
    buttons = "".join(rag_button(slug, a, token, i == 0) for i, a in enumerate(st.get("actions") or [])) if token else ""
    text = e(st.get("text") or "")
    if st.get("last_error"):
        text += " " + e(_("The last update stopped on an error: %s.") % st["last_error"])
    out = [annonce(kind, e(st.get("title") or ""), text, '<div class="rangee">%s</div>' % buttons if buttons else "")]
    if st.get("command"):  # à copier : d'un toucher, toute la commande est sélectionnée
        out.append('<pre class="terminal" style="user-select:all;-webkit-user-select:all">%s</pre>' % e(st["command"]))
    facts = []
    if h and not h.get("error"):
        if h.get("keywords") is not None:
            facts.append("<dt>%s</dt><dd>%s</dd>" % (_("By keywords"), _("works") if h["keywords"] else
                                                     '<span class="c-rouge">%s</span>' % _("does not work")))
        if h.get("semantic_off"):
            meaning = _("turned off for this project")
        elif h.get("semantic"):
            meaning = _("works, model %s") % e(h.get("model") or "")
            if isinstance(h.get("embed_ms"), int):
                meaning += '<span class="fait-plus">%s</span>' % (_("a vector in %s ms") % i18n.thousands(h["embed_ms"]))
        else:
            meaning = '<span class="c-ambre">%s</span>' % e(h.get("semantic_why") or _("unavailable"))
        facts.append("<dt>%s</dt><dd>%s</dd>" % (_("By meaning"), meaning))
        want, have = h.get("wanted") or 0, h.get("vectors") or 0
        if want and not h.get("semantic_off"):
            facts.append("<dt>%s</dt><dd>%s<span class=\"fait-plus\">%s</span></dd>"
                         % (_("Vectors"), nb(i18n.percent(min(100, int(100 * have / want)))),
                            _("%s of %s passages") % (i18n.thousands(have), i18n.thousands(want))))
        n_files = h.get("files") or 0
        base = "%s %s" % (i18n.thousands(n_files), i18n.form(n_files, "file", "files"))
        extra = []
        if h.get("words_only"):
            extra.append(_("%s by keywords only") % i18n.thousands(h["words_only"]))
        if h.get("db_bytes"):
            extra.append(size_text(h["db_bytes"]))
        facts.append("<dt>%s</dt><dd>%s%s</dd>" % (_("In the base"), glue(base),
                                                   '<span class="fait-plus">%s</span>' % e(", ".join(extra)) if extra else ""))
    if progress.get("running"):
        phase = _("computing the vectors") if progress.get("phase") == "vectors" else _("reading the files")
        facts.append("<dt>%s</dt><dd>%s<span class=\"fait-plus\">%s</span></dd>"
                     % (_("Update"), _("in progress"), e(phase)))
    elif isinstance(progress.get("ended"), (int, float)):
        facts.append("<dt>%s</dt><dd>%s</dd>" % (_("Last update"), short_when(progress["ended"], now)))
    if isinstance((h or {}).get("checked"), (int, float)):
        facts.append("<dt>%s</dt><dd>%s</dd>" % (_("Checked"), short_when(h["checked"], now)))
    if facts:
        out.append('<div class="panneau panneau-texte"><dl class="faits">%s</dl></div>' % "".join(facts))
    rows = []
    unit = rag.get("unit")  # Ollama service du système : le front ne le rouvre pas
    if token and not unit:
        auto = rag.get("auto")
        rows.append('<li class="ligne bascule">%s<h3 class="ligne-titre"><label for="rag-auto">%s</label></h3>'
                    '<span class="ligne-age"><form method="post" action="/p/%s/recherche"><input type="hidden" name="token" value="%s">'
                    '<input type="hidden" name="action" value="auto"><input type="hidden" name="valeur" value="%s">'
                    '<input class="interrupteur" id="rag-auto" type="checkbox" role="switch"%s onchange="this.form.submit()"></form></span>'
                    '<p class="ligne-statut libre">%s</p></li>'
                    % (ic("cours", "c-calme"), _("Open Ollama again when it stops"), e(slug), e(token), "off" if auto else "on",
                       " checked" if auto else "",
                       _("Checked every minute, for all projects. Search by meaning needs it; keyword search does not.")))
    steps = [
        _("Ollama does not respond: in a terminal: sudo systemctl enable --now ollama.") if unit else
        _("Ollama does not respond: Open Ollama, or in a terminal: open -a Ollama.") if sys.platform == "darwin" else
        _("Ollama does not respond: Open Ollama, or in a terminal: ollama serve."),
        _("The model is missing: Install the model, or in a terminal: ollama pull bge-m3."),
        _("Vectors are missing or the results seem old: Update now, or in the project folder: coord/kb.sh index."),
        _("Errors, or the base seems damaged: Rebuild the base. The old one goes to the project trash; keyword search comes "
          "back within minutes, search by meaning once the vectors are computed."),
        _("To check by hand, in the project folder: coord/kb.sh status, then coord/kb.sh search \"a question\"."),
    ]
    tools = ""
    if token:
        tools = '<div class="rangee">%s</div>' % "".join(
            rag_button(slug, a, token) for a in ("verifier", "maj", "reconstruire") if a not in (st.get("actions") or []))
    rows.append('<li><details class="suite"><summary class="ligne seule">%s<span class="ligne-titre c-discret">%s</span></summary>'
                '<div class="panneau-texte">%s%s</div></details></li>'
                % (ic("chevron", "c-discret"), _("If search has a problem"), bullet_list(steps), tools))
    return ('<details class="groupe liste" id="recherche" data-k="ctx-recherche" open><summary class="groupe-titre">%s%s</summary>'
            '%s<ul class="panneau serre">%s</ul><p class="bloc-pied">%s</p></details>'
            % (_("Search in the base"), ic("chevron", "chevron"), "".join(out), "".join(rows),
               _("The coordinator and the children search the memory, the files and the artifacts by keywords and by meaning, "
                 "on the computer and without tokens. The front keeps the base up to date every ten minutes.")))


def files_text(n):
    """« 2 741 fichiers », avec les milliers séparés."""
    return "%s %s" % (i18n.thousands(n), i18n.form(n, "file", "files"))


def sort_page(slug, scan, token, glob, note=""):
    """Le tri des artefacts : ce qui encombre sans rien apprendre, à cocher pour la corbeille du projet."""
    out = [header("/p/%s/contexte" % slug, _("Back to the project context"), _("Sort the artifacts")),
           '<p class="intro">%s</p>'
           % _("Besides their reports, the children leave in the artifacts logs, raw measurements, temporary folders and exact "
               "copies. What you tick goes to the project trash, on the computer: nothing is deleted, you can put it back from the "
               "folder, and search no longer sees it.")]
    if note:
        out.append('<ul class="lignes haut">%s</ul>' % notice("ok", e(note)))
    groups = scan.get("groups") or []
    if not groups:
        out.append('<ul class="lignes haut">%s</ul>' % notice("ok", _("Nothing to sort"),
                                                             _("No log, raw data, temporary folder or copy in the artifacts.")))
    else:
        kinds = (("temp", _("Temporary folders and caches")), ("cache", _("Temporary folders and caches")),
                 ("raw", _("Logs and raw data")), ("bulk", _("Logs and raw data")), ("dup", _("Exact copies")))
        blocks = []  # [(titre, lignes)] : les genres qui partagent un titre partagent un panneau
        for kind, title in kinds:
            rows = []
            for n, g in enumerate(x for x in groups if x["kind"] == kind):
                label = {"temp": g["label"] + "/",
                         "cache": i18n.form(len(g["paths"]), "%d cache folder (__pycache__, node_modules…)",
                                            "%d cache folders (__pycache__, node_modules…)") % len(g["paths"]),
                         "raw": _("Logs, profiles and data over 64 KB"),
                         "bulk": i18n.form(g.get("dirs") or 1, "%d folder holding at least 200 data files (states, measurements)",
                                           "%d folders holding at least 200 data files each (states, measurements)") % (g.get("dirs") or 1),
                         "dup": _("copies of files that stay in the artifacts")}[kind]
                what = "%s · %s" % (files_text(g["count"]), size_text(g["size"]))
                if kind in ("raw", "bulk"):
                    shown = ["%s %s" % (top or _("root"), size_text(size)) for top, size in g.get("where", [])[:8]]
                    more = "<br>" + e(_("Mostly in: %s") % ", ".join(shown) + (" …" if len(g.get("where", [])) > 8 else ""))
                elif kind == "dup":
                    more = "<br>" + e(", ".join(os.path.basename(p) for p in g["paths"][:12]) + (" …" if len(g["paths"]) > 12 else ""))
                else:
                    more = ""
                key = "g-%s-%d" % (kind, n)
                rows.append('<li class="ligne bascule">%s<h3 class="ligne-titre"><label for="%s">%s</label></h3>'
                            '<span class="ligne-age"><input class="interrupteur" id="%s" name="g" value="%s" type="checkbox" role="switch" checked></span>'
                            '<p class="ligne-statut libre">%s%s</p></li>'
                            % (ic("dossier" if kind in ("temp", "cache", "bulk") else "doc", "c-calme"), key, e(label), key, e(g["id"]),
                               e(what), more))
            if rows and blocks and blocks[-1][0] == title:
                blocks[-1][1].extend(rows)
            elif rows:
                blocks.append((title, rows))
        out.append('<form method="post" action="/p/%s/tri"><input type="hidden" name="token" value="%s">%s'
                   '<button class="bouton plein bouton-principal" type="submit">%s</button></form>'
                   % (e(slug), e(token), "".join('<section class="groupe"><h2 class="groupe-titre">%s</h2><ul class="panneau connecteurs">%s'
                                                 '</ul></section>' % (title, "".join(rows)) for title, rows in blocks),
                      _("Move the selection to the trash")))
        out.append('<p class="bloc-pied">%s</p>' % (_("In all: %s, %s.") % (files_text(scan["count"]), size_text(scan["size"]))))
    if not scan.get("complete", True):
        out.append('<p class="bloc-pied">%s</p>' % _("The examination stopped after 25 seconds: what it did not reach will be "
                                                     "proposed next time."))
    if scan.get("busy"):
        out.append('<p class="bloc-pied">%s</p>' % (_("Left aside, the folders of the children still in progress: %s.")
                                                    % e(", ".join(scan["busy"]))))
    return page(_("Sort the artifacts, %s") % slug, "\n".join(out), glob)


def consolidate_page(slug, info, ask, token, glob):
    """La consolidation de la mémoire : ce que le coordinateur fera, puis le bouton pour la lui demander."""
    out = [header("/p/%s/contexte" % slug, _("Back to the project context"), _("Consolidate the memory")),
           '<p class="intro">%s</p>'
           % _("Every child task leaves a memory file. Once the tasks are finished, the coordinator can group these files by "
               "theme, keep what the next tasks still need, and bring the MEMORY.md index back under its limit.")]
    facts = ["<dt>%s</dt><dd>%s</dd>" % (_("Memory files"), i18n.thousands(info["files"])),
             "<dt>%s</dt><dd>%s</dd>" % (_("Finished tasks"), i18n.thousands(info["tasks_done"])),
             "<dt>%s</dt><dd>%s<span class=\"fait-plus\">%s</span></dd>"
             % (_("MEMORY.md index"), nb(i18n.percent(info["index_pct"])), _("of its limit"))]
    if info.get("tasks_busy"):
        facts.append("<dt>%s</dt><dd>%s</dd>" % (_("Left alone"), e(", ".join(info["tasks_busy"]))))
    out.append('<div class="panneau panneau-texte"><dl class="faits">%s</dl></div>' % "".join(facts))
    steps = [_("the memories of finished tasks are grouped by theme into a few files: decisions and their reasons, conventions, "
               "pitfalls and their solution, references (PRs, files, commands);"),
             _("the step-by-step story, already in git and in the PRs, is dropped;"),
             _("the memories of the tasks in progress, your rules (feedback) and the references stay as they are;"),
             _("each merged file goes to the project trash, on the computer: nothing is deleted;"),
             _("the MEMORY.md index is rewritten under its limit.")]
    out.append('<div class="panneau panneau-texte">%s</div>' % bullet_list(steps))
    asked = info.get("asked")
    if asked is not None:
        when = _("just now") if asked < 60 else _("%s ago") % nb(since(asked))
        action = notice("run", _("Asked of the coordinator %s") % when, _("It works on it in its thread, in several turns if needed."),
                        '<a class="lien-discret" href="/p/%s/coordinateur">%s</a>' % (e(slug), _("See its thread")))
    elif ask == "terminal":
        action = notice("", _("The coordinator runs in a terminal on the computer"), _("Ask it there to consolidate the memory."))
    elif token and ask in ("send", "start"):
        hint = (_("The coordinator is not started: it will be started for this.") if ask == "start" else
                _("The coordinator takes care of it on its next turn."))
        action = notice("", _("This uses tokens"), e(hint + " " + _("The bigger the memory, the more it reads.")),
                        post_button("/p/%s/consolider" % slug, _("Start and consolidate") if ask == "start" else _("Ask for the consolidation"),
                                    token, cls="bouton plein"))
    else:
        action = ""
    if action:
        out.append('<ul class="lignes haut">%s</ul>' % action)
    return page(_("Consolidate the memory, %s") % slug, "\n".join(out), glob)


def folder(slug, zone, rel, label, dirs, files, glob, now=None, token="", note="", ask=""):
    """Le contenu d'un dossier du contexte, et pour les fichiers du projet de quoi y ajouter."""
    now = now or time.time()
    parts = [x for x in rel.split("/") if x]
    up = file_href(slug, zone, "/".join(parts[:-1])) if parts else "/p/%s/contexte" % e(slug)
    crumbs_html = ['<a href="/p/%s/contexte">%s</a>' % (e(slug), _("Context")),
                   '<a href="%s"%s>%s</a>' % (file_href(slug, zone, ""), "" if parts else ' aria-current="page"', e(label))]
    for i, part in enumerate(parts):
        crumbs_html.append('<a href="%s"%s>%s</a>' % (file_href(slug, zone, "/".join(parts[:i + 1])),
                                                      ' aria-current="page"' if i == len(parts) - 1 else "", e(part)))
    out = [header(up.replace("&amp;", "&"), _("Back"), parts[-1] if parts else label),
           '<nav class="chemin" aria-label="%s" style="margin-top:var(--e3)">%s</nav>'
           % (_("Current folder"), '<span aria-hidden="true">/</span>'.join(crumbs_html))]
    rows = [entry(file_href(slug, zone, "/".join(parts + [d["name"]])), ic("dossier", "c-calme"), d["name"], short_when(d["mtime"], now))
            for d in dirs]
    rows += [entry(file_href(slug, zone, "/".join(parts + [f["name"]])), ic("memoire" if zone == "memoire" else "doc", "c-calme"),
                   f["name"], memory_mark(f, now)) for f in files]
    if note:
        out.append('<ul class="lignes haut">%s</ul>' % notice("ok", e(note)))
    if rows:
        out.append('<ul class="panneau serre" style="margin-top:var(--e3)">%s</ul>' % "".join(rows))
    else:
        out.append('<p class="vide" style="margin-top:var(--e5)">%s</p>' % _("This folder is empty."))
    if zone == "memoire":
        out.append(memory_request(slug, zone, "/".join(parts), token, ask, whole=True))
    if zone == "fichiers" and token:
        here = "/".join(parts)
        common = '<input type="hidden" name="token" value="%s"><input type="hidden" name="dans" value="%s">' % (e(token), e(here))
        out.append('<ul class="lignes formulaire">'
                   '<li class="ligne">%s<h2 class="ligne-titre large">%s</h2>'
                   '<form class="ligne-suite" method="post" action="/p/%s/connaissances" enctype="multipart/form-data" style="margin-top:var(--e2)">%s'
                   '<input type="file" name="fichiers" multiple required aria-label="%s">'
                   '<div class="rangee" style="margin-top:var(--e3)"><button class="bouton" type="submit">%s</button></div></form></li>'
                   '<li class="ligne">%s<h2 class="ligne-titre large">%s</h2>'
                   '<form class="ligne-suite" method="post" action="/p/%s/connaissances" style="margin-top:var(--e2)">%s'
                   '<input type="hidden" name="action" value="dossier">'
                   '<input class="saisie" type="text" name="nom" maxlength="80" required autocomplete="off" aria-label="%s" placeholder="%s">'
                   '<div class="rangee" style="margin-top:var(--e3)"><button class="bouton" type="submit">%s</button></div></form></li></ul>'
                   % (ic("doc", "c-calme"), _("Add files here"), e(slug), common, _("Files to add"), _("Upload"),
                      ic("dossier", "c-calme"), _("New folder"), e(slug), common, _("Folder name"), _("Folder name"), _("Create")))
    if zone in ("fichiers", "artefacts") and parts and token:
        label = ('%s<span class="ligne-titre c-rouge">%s</span><span class="ligne-statut libre">%s</span>'
                 % (ic("corbeille", "c-rouge"), _("Remove this folder"), _("It goes to the project trash, on the computer.")))
        out.append('<ul class="panneau action-seule"><li>%s</li></ul>'
                   % post_button("/p/%s/fichier" % slug, label, token, (("z", zone), ("f", "/".join(parts)), ("action", "retirer")), "ligne"))  # i18n-ok : adresse
    return page(parts[-1] if parts else label, "\n".join(out), glob, now=now)


def file_view(slug, zone, rel, label, meta, text, token, glob, limit=0, can_edit=False, can_remove=False, ask="",
              note="", now=None, form=None, section=None, warn=""):
    """Un fichier du contexte : son texte mis en forme, sa taille, et ce qu'on peut en faire."""
    now = now or time.time()
    parts = [x for x in rel.split("/") if x]
    name = parts[-1] if parts else label
    up = file_href(slug, zone, "/".join(parts[:-1])) if len(parts) > 1 else "/p/%s/contexte" % e(slug)
    out = [header(up.replace("&amp;", "&"), _("Back"), name)]
    size = meta["size"]
    measure = _("Updated %s ago") % nb(since(now - meta["mtime"])) if now - meta["mtime"] >= 60 else _("Updated just now")
    if limit:
        pct = min(100, round(size * 100.0 / limit))
        measure += ('</span><span class="jauge%s" style="--u:%d;--t:100" role="img" aria-label="%s">'
                    '<span class="jauge-piste"><span class="jauge-fait"></span></span></span><span>%s'
                    % (" chaud" if pct >= 90 else "", pct, _("%d%% of the recommended size") % pct,  # i18n-ok : classe CSS
                       _("%s of %s") % (nb(kilo(size)), nb(kilo(limit)))))
    else:
        measure += ", %s" % nb(kilo(size))
    if meta.get("dims"):
        measure += ", %s" % nb(_("%s × %s px") % tuple(i18n.thousands(n).replace(" ", " ") for n in meta["dims"]))
    album = meta.get("album")
    if album:
        measure += ", %s" % nb(_("image %d of %d") % (album["pos"], album["count"]))
    # une image : taille, dimensions et place dans le dossier font une ligne trop longue pour un téléphone, qui se coupe
    # entre les mots (nb() garde chaque nombre avec son unité)
    out.append('<p class="mesure"><span%s>%s</span></p>' % (' class="libre"' if meta.get("image") else "", measure))
    if section:  # une partie du fichier seulement : ni modification, ni retrait, ni formulaire de mémoire
        can_edit = can_remove = False
        form, ask, limit = None, "", 0
        out.append('<p class="pied" style="padding-left:0;font-size:15px;line-height:22px">%s</p>'
                   '<div class="rangee"><a class="lien-discret" href="%s">%s</a></div>'
                   % (_("Section “%s”, line %d") % (e(section["title"]), section["line"]), file_href(slug, zone, rel),
                      _("See the whole file")))
    top = []
    if note:
        top.append(notice("ok", e(note)))
    if warn:
        top.append(notice("", e(warn)))
    extra = memory_form(form, ask, slug, rel, token)
    if limit and size >= limit * 0.9:
        top.append(notice("", _("This file is almost full") if size < limit else _("This file exceeds the recommended size"),
                          _("This is the memory index: the coordinator rereads all of it at every start. Beyond %s, move the "
                            "rarely useful notes, like logs and finished work, to another memory file.")
                          % nb(kilo(limit))))
    if top:
        out.append('<ul class="lignes haut">%s</ul>' % "".join(top))
    out.append(extra)
    raw = "/p/%s/fichier/brut?z=%s&amp;f=%s" % (e(slug), e(zone), e(urllib.parse.quote(rel)))  # i18n-ok : adresse
    if text is None and not section:  # image, PDF, archive : partager ou télécharger, avant l'aperçu (souvent très haut)
        kind = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp",
                ".svg": "image/svg+xml", ".pdf": "application/pdf"}.get(("." + name.rsplit(".", 1)[-1].lower() if "." in name else ""), "application/octet-stream")
        steps = ""
        if album:  # l'image précédente et la suivante du dossier (aussi en glissant sur l'image, ou avec les flèches)
            for way, target, label, icon in (("prec", album["prev"], _("Previous image"), "retour"),  # i18n-ok : valeurs data-*
                                             ("suiv", album["next"], _("Next image"), "droite")):  # i18n-ok : valeurs data-*
                steps += ('<a class="rond" href="%s" aria-label="%s" data-album-va="%s">%s</a>'
                          % (file_href(slug, zone, target), label, way, ic(icon)) if target else
                          '<span class="rond eteint" aria-hidden="true">%s</span>' % ic(icon))
        out.append('<div class="rangee" style="margin-top:var(--e4)">%s'
                   '<button class="bouton" type="button" data-partager="%s" data-nom="%s" data-type="%s" data-taille="%d" hidden>'
                   '%s</button><a class="bouton" href="%s&amp;telecharger=1" download="%s">%s</a></div>'  # i18n-ok : attributs data-* et adresse
                   '<p class="pied" style="padding-left:0" id="partage-dit" aria-live="polite"></p>'
                   % (steps, raw, e(name), kind, size, p_("file", "Share"), raw, e(name), _("Download")))
    if meta.get("image"):
        dims = meta.get("dims")
        img = '<img src="%s" alt="%s" loading="lazy" decoding="async"%s>' % (
            raw, e(name), ' width="%d" height="%d"' % dims if dims else "")
        vector = " vectoriel" if name.lower().endswith(".svg") else ""  # i18n-ok : classe CSS ; un SVG sans taille (viewBox seul) prend la largeur
        data = ""
        if album:
            data = ' data-album="%d/%d"' % (album["pos"], album["count"])
            for way, target in (("prec", album["prev"]), ("suiv", album["next"])):
                if target:
                    data += (' data-%s="%s" data-%s-brut="/p/%s/fichier/brut?z=%s&amp;f=%s"'  # i18n-ok : adresse et attributs data-*
                             % (way, file_href(slug, zone, target), way, e(slug), e(zone), e(urllib.parse.quote(target))))
        out.append('<figure class="image-fichier%s lecture"%s><a href="%s" target="_blank" rel="noopener">%s</a></figure>'
                   % (vector, data, raw, img))
    elif text is None:
        out.append('<p class="vide lecture">%s</p>' % _("No preview for this type of file. If it contains text (PDF, Word), the search "
                                                         "still reads it."))
    elif name.lower().endswith((".md", ".markdown")):
        shown = text
        if form and form.get("type"):  # l'en-tête d'un fichier de mémoire est déjà dit au-dessus
            shown = re.sub(r"\A\ufeff?---\n.*?\n---[ \t]*\n?", "", text, count=1, flags=re.S)
        toc = None if section else []
        body = memory_links(slug, markdown(shown, None, toc), (form or {}).get("known"))
        heads = [t for t in (toc or []) if t[0] <= 3]
        if len(heads) >= 8:
            out.append('<details class="sommaire"><summary>%s %s</summary><ul>%s</ul></details>'
                       % (_("Contents · %d headings") % len(heads), ic("chevron", "chevron"),
                          "".join('<li class="n%d"><a href="#%s">%s</a></li>' % (lv, ident, e(txt)) for lv, txt, ident in heads)))
        out.append('<div class="prose lecture">%s</div>' % (body or '<p class="vide">%s</p>' % _("Empty file.")))
    else:
        out.append('<pre class="terminal lecture">%s</pre>' % e(text))
    if section:
        cut = section.get("cut")
    else:
        cut = text is not None and size > len(text.encode("utf-8")) + 16
    if cut:
        out.append('<p class="pied" style="padding-left:0">%s</p>' % _("Only the beginning: the file is longer."))
    buttons = ""
    if can_edit:
        buttons += '<a class="bouton" href="/p/%s/fichier/modifier?z=%s&amp;f=%s">%s</a>' % (e(slug), e(zone), e(urllib.parse.quote(rel)), _("Edit"))
    if can_remove:
        buttons += post_button("/p/%s/fichier" % slug, _("Remove"), token, (("z", zone), ("f", rel), ("action", "retirer")))  # i18n-ok : valeur de formulaire
    if buttons:
        out.append('<div class="rangee" style="margin-top:var(--e6)">%s</div>' % buttons)
    out.append(memory_request(slug, zone, rel, token, ask))
    return page(name, "\n".join(out), glob, now=now)


def task_sheet(slug, who, title, meta, text, links, known, glob, now=None, cut=False):
    """La fiche de travail d'un enfant (children/<nom>/TASK.md), en lecture seule. text : None si le fichier n'existe pas."""
    now = now or time.time()
    out = [header("/p/%s/c/%s" % (slug, who), _("Back to the thread of %s") % who, _("Task sheet"))]
    if text is None:
        out.append('<p class="vide lecture">%s</p>'
                   % (_("This child has no task sheet: the coordinator writes it in children/%s/TASK.md when it starts it.") % e(who)))
        return page(_("Task sheet"), "\n".join(out), glob, now=now)
    out.append('<p class="intro">%s%s</p>' % ("<b>%s</b><br>" % e(title) if title else "", _("Task sheet of %s.") % e(who)))
    age = now - meta["mtime"]
    out.append('<p class="mesure"><span>%s, %s</span></p>'
               % (_("Updated %s ago") % nb(since(age)) if age >= 60 else _("Updated just now"), nb(kilo(meta["size"]))))
    out.append('<div class="prose lecture">%s</div>'
               % (memory_links(slug, markdown(text, links), known) or '<p class="vide">%s</p>' % _("Empty file.")))
    if cut:
        out.append('<p class="pied" style="padding-left:0">%s</p>' % _("Only the beginning: the file is longer."))
    return page(_("Task sheet"), "\n".join(out), glob, now=now)


def child_files(slug, who, title, own, cited, glob, now=None):
    """Les fichiers d'un enfant. own : sa fiche, la mémoire de sa tâche, ses artéfacts ; cited : ce que sa fiche cite
    ({zone, rel, section, dir, mtime, label}), dans l'ordre de la fiche."""
    now = now or time.time()
    out = [header("/p/%s/c/%s" % (slug, who), _("Back to the thread of %s") % who, _("Files"))]
    out.append('<p class="intro">%s%s</p>' % ("<b>%s</b><br>" % e(title) if title else "", _("The files of %s.") % e(who)))
    rows = []
    for o in own:
        when = short_when(o["mtime"], now)
        if o["kind"] == "fiche":
            rows.append(entry("/p/%s/c/%s/fiche" % (e(slug), e(who)), ic("note", "c-calme"), _("Task sheet"), when))
        elif o["kind"] == "memoire":
            rows.append(entry(file_href(slug, o["zone"], o["rel"]), ic("memoire", "c-calme"), _("Memory of its task"), when))
        else:
            rows.append(entry(file_href(slug, o["zone"], o["rel"]), ic("dossier", "c-calme"), _("Its artifacts"),
                              plural(o.get("count", 0), "item", "items")))
    if rows:
        out.append(section("enf-tache", _("Its task"), len(rows), rows))
    docs = [c for c in cited if c["zone"] != "memoire"]
    mems = [c for c in cited if c["zone"] == "memoire"]
    if docs:
        doc_rows = []
        for c in docs:
            name = c["rel"] or c["label"]
            href = file_href(slug, c["zone"], c["rel"])
            if c["section"]:
                name += _(", section %s") % c["section"]
                href += "&amp;s=" + e(urllib.parse.quote(c["section"], safe=""))
            doc_rows.append(entry(href, ic("dossier" if c["dir"] else "doc", "c-calme"), name, short_when(c["mtime"], now)))
        out.append(section("enf-docs", _("Documents cited by its task sheet"), len(doc_rows), doc_rows))
    if mems:
        mem_rows = [entry(file_href(slug, "memoire", c["rel"]) + (("&amp;s=" + e(urllib.parse.quote(c["section"], safe="")))
                                                                     if c["section"] else ""),
                          ic("memoire", "c-calme"), c["rel"][:-3] + ((_(", section %s") % c["section"]) if c["section"] else ""),
                          short_when(c["mtime"], now)) for c in mems]
        out.append(section("enf-memoires", _("Memories cited by its task sheet"), len(mem_rows), mem_rows))
    if not rows and not docs and not mems:
        out.append('<p class="vide lecture">%s</p>' % _("Nothing yet: no task sheet, no task memory, no artifacts."))
    return page(_("Files of %s") % who, "\n".join(out), glob, now=now)


def file_edit(slug, zone, rel, text, token, glob):
    name = rel.split("/")[-1]
    back = "/p/%s/fichier?z=%s&f=%s" % (slug, zone, urllib.parse.quote(rel))  # i18n-ok : adresse
    body = (header(back, _("Back"), name) +
            '<form method="post" action="/p/%s/fichier" style="margin-top:var(--e5)"><input type="hidden" name="token" value="%s">'
            '<input type="hidden" name="z" value="%s"><input type="hidden" name="f" value="%s">'
            '<input type="hidden" name="action" value="enregistrer">'
            '<textarea class="texte-long" name="texte" rows="20" aria-label="%s" spellcheck="false" '
            'style="min-height:360px">%s</textarea>'
            '<button class="bouton plein bouton-principal" type="submit">%s</button></form>'
            % (e(slug), e(token), e(zone), e(rel), _("File content"), e(text), _("Save")))
    return page(name, body, glob)


def memory_import(slug, token, glob, report=None):
    """Importer des fichiers de mémoire, par exemple ceux d'un autre projet Claude Code."""
    out = [header("/p/%s/contexte" % slug, _("Back to the project context"), _("Import memory")),
           '<p class="intro">%s</p>'
           % (_("Add to the project %s memory files that come from elsewhere, for example those of a Claude Code project you want to "
                "continue here. The MEMORY.md index gets one line for each file it does not cite yet: the coordinator will read "
                "them when needed, at its next start.") % e(slug))]
    if report is not None:
        out.append('<ul class="lignes haut">%s</ul>'
                   % notice("ok", _("Import finished"), bullet_list(report[-40:]),
                            '<a class="bouton plein" href="/p/%s/contexte">%s</a>' % (e(slug), _("See the context"))))
    replace = ('<label class="coche"><input type="checkbox" name="remplacer" value="on"><span>%s</span></label>'
               % _("Replace files with the same name, MEMORY.md included. The old ones go to the project trash, on the computer."))
    out.append('<ul class="lignes formulaire">'
               '<li class="ligne">%s<h2 class="ligne-titre large">%s</h2>'
               '<p class="ligne-statut libre">%s</p>'
               '<form class="ligne-suite" method="post" action="/p/%s/memoire" enctype="multipart/form-data">'
               '<input type="hidden" name="token" value="%s">'
               '<input type="file" name="fichiers" multiple required accept=".md,.txt,text/markdown,text/plain" aria-label="%s">'
               '%s<div class="rangee"><button class="bouton plein" type="submit">%s</button></div></form></li>'
               '<li class="ligne">%s<h2 class="ligne-titre large">%s</h2>'
               '<p class="ligne-statut libre">%s</p>'
               '<form class="ligne-suite" method="post" action="/p/%s/memoire"><input type="hidden" name="token" value="%s">'
               '<div class="pile"><label for="chemin">%s</label>'
               '<input class="saisie" id="chemin" type="text" name="chemin" required placeholder="~/Git/Claude outputs/memoire" '  # i18n-ok : exemple de chemin
               'autocomplete="off" autocapitalize="none" spellcheck="false"></div>'
               '%s<div class="rangee"><button class="bouton" type="submit">%s</button></div></form></li></ul>'
               % (ic("memoire", "c-calme"), _("From this device"),
                  _("Some .md or .txt files, as many as you like, 30 MB at most at a time."), e(slug), e(token),
                  _("Memory files"), replace, _("Import these files"),
                  ic("dossier", "c-calme"), _("From a folder on this computer"),
                  _("All the .md and .txt files in the folder are imported, without its subfolders."), e(slug), e(token),
                  _("Folder path"), replace, _("Import this folder")))
    return page(_("Import memory, %s") % slug, "\n".join(out), glob)


def add_context(slug, linked, token, glob):
    """Ajouter au contexte : des documents, une note, ou un dossier de ce Mac lu sur place."""
    out = [header("/p/%s/contexte" % slug, _("Back to the project context"), _("Add context")),
           '<p class="intro">%s</p>'
           % (_("What you add here, the children of the project %s query when needed, by keywords and by meaning. Everything is "
                "indexed on the computer, without tokens, and with no limit on the number of items.") % e(slug))]
    rows = ['<li class="ligne">%s<h2 class="ligne-titre large">%s</h2>'
            '<p class="ligne-statut libre">%s</p>'
            '<form class="ligne-suite" method="post" action="/p/%s/connaissances" enctype="multipart/form-data">'
            '<input type="hidden" name="token" value="%s"><input type="file" name="fichiers" multiple required aria-label="%s">'
            '<div class="rangee" style="margin-top:var(--e3)"><button class="bouton plein" type="submit">%s</button></div></form></li>'
            % (ic("doc", "c-calme"), _("Upload documents"), _("Text, Markdown, PDF, Word, HTML. 30 MB at most at a time."),
               e(slug), e(token), _("Documents to upload"), _("Upload")),
            '<li class="ligne">%s<h2 class="ligne-titre large">%s</h2>'
            '<p class="ligne-statut libre">%s</p>'
            '<form class="ligne-suite" method="post" action="/p/%s/connaissances" enctype="multipart/form-data">'
            '<input type="hidden" name="token" value="%s"><input type="file" name="fichiers" webkitdirectory multiple required aria-label="%s">'
            '<div class="rangee" style="margin-top:var(--e3)"><button class="bouton" type="submit">%s</button></div></form></li>'
            % (ic("dossier", "c-calme"), _("Import a folder"),
               _("With its subfolders. From a computer: phones cannot pick a folder."),
               e(slug), e(token), _("Folder to import"), _("Import")),
            '<li class="ligne">%s<h2 class="ligne-titre large">%s</h2>'
            '<form class="ligne-suite" method="post" action="/p/%s/connaissances" style="margin-top:var(--e2)">'
            '<input type="hidden" name="token" value="%s"><input type="hidden" name="action" value="dossier">'
            '<input class="saisie" type="text" name="nom" maxlength="80" required autocomplete="off" aria-label="%s" placeholder="%s">'
            '<div class="rangee" style="margin-top:var(--e3)"><button class="bouton" type="submit">%s</button></div></form></li>'
            % (ic("dossier", "c-calme"), _("New folder"), e(slug), e(token), _("Folder name"), _("Folder name"), _("Create")),
            '<li class="ligne">%s<h2 class="ligne-titre large">%s</h2>'
            '<form class="ligne-suite" method="post" action="/p/%s/connaissances" style="margin-top:0">'
            '<input type="hidden" name="token" value="%s"><input type="hidden" name="action" value="note">'
            '<div class="pile"><label for="n-titre">%s</label>'
            '<input class="saisie" id="n-titre" type="text" name="titre" maxlength="80" autocomplete="off"></div>'
            '<div class="pile"><label for="n-texte">%s</label>'
            '<textarea class="texte-long" id="n-texte" name="texte" rows="6" maxlength="60000" required></textarea></div>'
            '<div class="rangee" style="margin-top:var(--e3)"><button class="bouton" type="submit">%s</button></div></form></li>'
            % (ic("note", "c-calme"), _("Write a note"), e(slug), e(token), _("Title"), _("Text"), _("Add the note")),
            '<li class="ligne">%s<h2 class="ligne-titre large">%s</h2>'
            '<p class="ligne-statut libre">%s</p>'
            '<form class="ligne-suite" method="post" action="/p/%s/connaissances"><input type="hidden" name="token" value="%s">'
            '<input type="hidden" name="action" value="lier">'
            '<div class="pile"><label for="l-chemin">%s</label>'
            '<input class="saisie" id="l-chemin" type="text" name="chemin" required placeholder="~/Git/documentation" '
            'autocomplete="off" autocapitalize="none" spellcheck="false"></div>'
            '<div class="rangee" style="margin-top:var(--e3)"><button class="bouton" type="submit">%s</button></div></form></li>'
            % (ic("dossier", "c-calme"), _("Link a folder on this computer"),
               _("It is read in place: nothing is copied, and its changes are followed."), e(slug), e(token),
               _("Folder path"), _("Link this folder"))]
    out.append('<ul class="lignes formulaire">%s</ul>' % "".join(rows))
    if linked:
        out.append('<section class="bloc" id="lies"><h2 class="bloc-titre">%s</h2><ul class="panneau">%s</ul></section>'
                   % (_("Linked folders"),
                      "".join('<li class="ligne">%s<span class="ligne-titre">%s</span><span class="ligne-age">%s</span></li>'
                              % (ic("dossier", "c-calme"), e(x["short"]),
                                 post_button("/p/%s/connaissances" % slug, _("Unlink"), token,
                                             (("action", "delier"), ("chemin", x["path"])), "lien-discret")) for x in linked)))  # i18n-ok : valeurs de formulaire
    return page(_("Add context, %s") % slug, "\n".join(out), glob)


def trust(view, flow, token, glob, slug=None, banner=None):
    """view : le dossier du projet et ses dépôts ; flow : {folder, state, message, text} ou None."""
    back = "/p/%s/" % slug if slug else "/projets/nouveau?dossier=%s" % urllib.parse.quote(view["path"])  # i18n-ok : adresse
    out = [header(back, _("Back"), _("Approve repositories")),
           '<p class="intro">%s</p>'
           % _("Claude Code only starts a session in a folder after asking you whether you trust it. The front shows you its dialog "
               "as it appears on the computer. You answer, and Claude Code records your answer.")]
    if flow and flow["state"] in ("done", "declined", "failed") and flow.get("message"):
        kind = {"done": "ok", "failed": "bad"}.get(flow["state"], "")
        out.append('<ul class="lignes haut">%s</ul>' % notice(kind, e(flow["message"])))
    common = '<input type="hidden" name="token" value="%s"><input type="hidden" name="retour" value="%s">' % (e(token), e(view["path"]))
    rows, refresh = [], 0
    for r in view["repos"]:
        active = flow is not None and flow["folder"] == r["path"]
        if r["trusted"]:
            how = _("approved along with its parent folder") if r.get("via") == "parent" else p_("repo", "approved")
            rows.append('<li class="ligne">%s<span class="ligne-titre">%s</span><span class="ligne-age">%s</span></li>'
                        % (ic("resolu", "c-vert"), e(r["name"]), how))
        elif active and flow["state"] == "starting":
            refresh = 2
            rows.append('<li class="ligne">%s<span class="ligne-titre large">%s</span>'
                        '<p class="ligne-statut libre">%s</p></li>'
                        % (sign("run"), e(r["name"]), _("Opening Claude Code in this folder…")))
        elif active and flow["state"] in ("asking", "accepting"):
            rows.append('<li class="ligne">%s<h2 class="ligne-titre large">%s</h2>'
                        '<p class="ligne-statut libre">%s</p>'
                        '<div class="ligne-suite"><pre class="terminal">%s</pre><div class="rangee">'
                        '<form method="post" action="/confiance/accepter">%s<input type="hidden" name="dossier" value="%s">'
                        '<button class="bouton plein" type="submit">%s</button></form>'
                        '<form method="post" action="/confiance/annuler">%s<button class="bouton" type="submit">%s</button></form>'
                        "</div></div></li>"
                        % (ic("attend", "c-ambre"), e(r["name"]), _("Here is what Claude Code shows for this folder."),  # i18n-ok : nom d'icône
                           e(flow.get("text") or ""), common, e(r["path"]), _("Trust this folder"), common, _("Decline")))
        else:
            rows.append('<li class="ligne coude coude-action">%s<span class="ligne-titre large">%s</span>'
                        '<p class="ligne-statut libre">%s</p>'
                        '<form class="ligne-suite" method="post" action="/confiance/demarrer">%s'
                        '<input type="hidden" name="dossier" value="%s">'
                        '<button class="bouton" type="submit">%s</button></form></li>'
                        % (ic("attend", "c-ambre"), e(r["name"]), _("Not approved yet: no session starts there."), common,  # i18n-ok : nom d'icône
                           e(r["path"]), _("See what Claude Code asks")))
    if not rows:
        out.append('<p class="vide" style="margin-top:var(--e5)">%s</p>'
                   % _("This folder is neither a git repository nor a folder that contains any."))
    out.append('<ul class="lignes formulaire">%s</ul>' % "".join(rows))
    return page(_("Approve repositories"), "\n".join(out), glob, refresh=refresh)


def github_repos(view, repos, found, total, error, query, have, job, token, glob, slug=None):
    """Choisir des dépôts GitHub à cloner dans le dossier d'un projet. job : le clonage en cours ou fini, s'il y en a un."""
    here = urllib.parse.quote(view["path"])
    back = "/p/%s/reglages" % slug if slug else "/projets/nouveau?dossier=%s" % here  # i18n-ok : adresse
    out = [header(back, _("Back"), _("GitHub repositories")),
           '<p class="intro">%s</p>'
           % (_("Your repositories and those of your organizations, read by the <code>gh</code> command on this computer. The ones you "
                "tick are cloned into <code>%s</code>: the coordinator and the children then work in them.") % e(view["short"]))]
    refresh = 0
    if job:
        if job["state"] == "running":
            refresh = 3
            done = len(job["lines"])
            out.append('<ul class="lignes haut">%s</ul>'
                       % notice("", _("Cloning in progress: %d of %d") % (done, len(job["names"])),
                                bullet_list(job["lines"][-12:]) or _("The first repository is coming.")))
        else:
            failed = any("échec" in ln or ": failed." in ln for ln in job["lines"])  # i18n-ok : lignes de front.clone_repos, fr ou en
            nxt = ('<a class="bouton plein" href="%s">%s</a>'
                   % (back if slug else "/projets/nouveau?dossier=%s" % here,  # i18n-ok : adresse
                      _("Back to the project") if slug else _("Continue")))
            out.append('<ul class="lignes haut">%s</ul>'
                       % notice("bad" if failed else "ok", _("Cloning finished"), bullet_list(job["lines"][-30:])
                                + '<p style="margin-top:var(--e2)">%s</p>'
                                % (_('A cloned repository still has to be approved in Claude Code: '
                                     '<a href="/confiance?dossier=%s">approve these repositories</a>.') % here), nxt))
    if error:
        out.append('<ul class="lignes haut">%s</ul>' % notice("bad", _("The repository list could not be read"), e(error)))
    out.append('<form method="get" action="/projets/depots" style="margin-top:var(--e5)"><input type="hidden" name="dossier" value="%s">'
               '<div class="pile"><label for="q">%s</label>'
               '<input class="saisie" id="q" type="search" name="q" value="%s" placeholder="%s" '
               'autocomplete="off" autocapitalize="none" spellcheck="false"></div>'
               '<div class="rangee" style="margin-top:var(--e3)"><button class="bouton" type="submit">%s</button>'
               '<a class="lien-discret" href="/projets/depots?dossier=%s&amp;rafraichir=1">%s</a></div></form>'
               % (e(view["path"]), _("Search among %s") % plural(total, "repository", "repositories"), e(query),
                  _("organization or repository name"), _("Search"), here, _("Reload the list from GitHub")))
    if repos and not (job and job["state"] == "running"):
        rows = []
        for r in repos:
            short_name = r["name"].split("/", 1)[1]
            there = short_name in have
            notes = [_("private") if r["private"] else _("public")]
            if r["archived"]:
                notes.append(_("archived"))
            if there:
                notes.append(_("already in this folder"))
            about = (_(": %s") % e(r["about"][:120])) if r["about"] else ""
            rows.append('<li><label class="coche" style="grid-template-columns:22px minmax(0,1fr)">'
                        '<input type="checkbox" name="depot" value="%s"%s>'
                        '<span><span class="coche-nom">%s</span><br>%s%s</span></label></li>'
                        % (e(r["name"]), " disabled" if there else "", e(r["name"]), ", ".join(notes), about))
        more = ('<p class="pied" style="padding-left:0">%s</p>' % (_("%d more match: narrow your search.") % (found - len(repos)))
                if found > len(repos) else "")
        out.append('<form method="post" action="/projets/depots" style="margin-top:var(--e5)"><input type="hidden" name="token" value="%s">'
                   '<input type="hidden" name="dossier" value="%s"><ul class="panneau serre">%s</ul>%s'
                   '<button class="bouton plein bouton-principal" type="submit">%s</button></form>'
                   % (e(token), e(view["path"]), "".join(rows), more, _("Clone the ticked repositories")))
    elif not error and not (job and job["state"] == "running"):
        out.append('<p class="vide" style="margin-top:var(--e5)">%s</p>' % _("No repository matches."))
    return page(_("GitHub repositories"), "\n".join(out), glob, refresh=refresh)


def name_list(items, limit=8, sizes=False):
    """Des chemins en <code>, à la suite dans la phrase, huit au plus. sizes : items {path, bytes}, taille après le nom."""
    shown = ", ".join("<code>%s</code>%s" % (e(x["path"]), nb(" (%s)" % size_text(x["bytes"]))) if sizes else
                      "<code>%s</code>" % e(x) for x in items[:limit])
    more = " " + _("and %s") % plural(len(items) - limit, "other", "others") if len(items) > limit else ""
    return shown + more


def check_row(name, label, on):
    """Une case à cocher au gabarit des autres formulaires."""
    return ('<label class="coche"><input type="checkbox" name="%s" value="on"%s><span>%s</span></label>'
            % (name, " checked" if on else "", label))


def new_repo(view, job, token, glob):
    """Créer un dépôt git dans un dossier, et le dépôt GitHub qui va avec. job : le travail en cours ou fini, s'il y en a un."""
    link = view["link"]
    mode = view["mode"]
    back = "/projets/nouveau?dossier=%s" % e(link)
    title = {"init": _("New repository"), "publish": _("Publish on GitHub"), "push": _("Push to GitHub")}.get(mode, _("Repository"))
    short_path = "<code>%s</code>" % e(view["short"])
    branch = "<b>%s</b>" % e(view.get("branch") or "")
    out = [header("/projets/nouveau?dossier=%s" % link, _("Back"), title)]  # i18n-ok : adresse
    if mode == "init":
        out.append('<p class="intro">%s</p>' % (_("The folder %s becomes a git repository, and a GitHub repository if needed.") % short_path))
    elif mode == "publish":
        out.append('<p class="intro">%s</p>'
                   % (_("The repository %s has no remote repository yet: it will be created on GitHub and its branch %s "
                        "will be pushed there.") % (short_path, branch)))
    elif mode == "push":
        out.append('<p class="intro">%s</p>'
                   % (_("The repository %s is linked to <code>origin</code> but its branch %s has never been pushed there.")
                      % (short_path, branch)))
    refresh = 0
    running = bool(job) and job["state"] == "running"
    if job:
        lines = job.get("lines") or []
        if running:
            refresh = 2
            out.append('<ul class="lignes haut">%s</ul>'
                       % notice("", _("Creation in progress"), bullet_list(lines[-12:]) or _("Starting.")))
        elif job["state"] == "done":
            site = ('<p style="margin-top:var(--e2)"><a href="%s" target="_blank" rel="noopener">%s</a></p>'
                    % (e(job["url"]), _("Open the repository on GitHub")) if job.get("url") else "")
            out.append('<ul class="lignes haut">%s</ul>'
                       % notice("ok", _("Repository ready"), bullet_list(lines[-12:]) + site,
                                '<a class="bouton plein" href="%s">%s</a>' % (back, _("Install the project here"))))
        else:
            out.append('<ul class="lignes haut">%s</ul>' % notice("bad", _("The creation failed"), bullet_list(lines[-12:])))
    if running:
        return page(_("New repository"), "\n".join(out), glob, refresh=refresh)

    if not mode:
        why = view.get("why") or ""
        if not job:  # après un travail fini, le « déjà relié » ne dit rien de plus que le résultat
            out.append('<ul class="lignes haut">%s</ul>' % notice("bad" if why else "ok", e(why or _("Nothing to do here."))))
        return page(_("New repository"), "\n".join(out), glob, refresh=refresh)

    if mode == "push":
        out.append('<form method="post" action="/projets/depot-neuf" style="margin-top:var(--e5)">'
                   '<input type="hidden" name="token" value="%s"><input type="hidden" name="dossier" value="%s">'
                   '<button class="bouton plein bouton-principal" type="submit">%s</button></form>'
                   % (e(token), e(view["path"]), _("Push the branch %s") % branch))
        return page(_("New repository"), "\n".join(out), glob, refresh=refresh)

    scan = view.get("scan")
    gh = view.get("gh") or {}
    commits = bool(view.get("commits"))
    first = mode == "init" or not commits  # un premier commit est à faire
    no_git = not view.get("git", True)
    identity_bad = no_git or (first and not view.get("identity"))
    gh_error = gh.get("error") or ""
    body = []
    if no_git:
        body.append('<ul class="lignes haut">%s</ul>' % notice("bad", _("git is not installed on this computer.")))
    elif identity_bad:
        body.append('<ul class="lignes haut">%s</ul>'
                    % notice("bad", _("Git does not know your name and address yet"),
                             _('On the computer: <code>git config --global user.name "Your name"</code> then '
                               "<code>git config --global user.email you@address</code>.")))
    if gh_error:
        body.append('<ul class="lignes haut">%s</ul>'
                    % notice("bad", _("GitHub is not reachable"), e(gh_error)
                             + ' <a href="/projets/depot-neuf?dossier=%s&amp;rafraichir=1">%s</a>' % (e(link), _("Reload"))))  # i18n-ok : adresse

    # 1. Ce que contient le dossier
    rows = []
    if scan:
        if mode == "publish" and commits:
            rows.append(_("The repository already has commits: nothing is added, only the branch is pushed."))
        else:
            partial = (" " + _("(partial count)")) if scan.get("partial") else ""
            if not scan.get("files"):
                rows.append(_("The folder is empty: a README will make the first commit."))
            else:
                held = scan.get("secrets") or scan.get("generated") or scan.get("huge")
                counted = (plural(scan["files"], "file", "files"), size_text(scan.get("bytes", 0)))
                if scan.get("generated"):
                    text = _("%s, %s, excluding generated folders: the first commit will take them, except those kept out of the "
                             "repository.")
                elif held:
                    text = _("%s, %s: the first commit will take them, except those kept out of the repository.")
                else:
                    text = _("%s, %s: they will make up the first commit.")
                rows.append(text % counted + partial)
    blocks = ""
    if rows:
        blocks += "".join('<p class="ligne-statut libre">%s</p>' % glue(r) for r in rows)
    if scan and first:
        secrets = scan.get("secrets") or []
        generated = scan.get("generated") or []
        big = scan.get("big") or []
        huge = scan.get("huge") or []
        if secrets:
            blocks += ('<p class="ligne-statut libre" style="color:var(--ambre)">%s</p>'
                       % (_("These files look like secrets: %s.") % name_list(secrets)))
        if generated:
            blocks += '<p class="ligne-statut libre">%s</p>' % (_("Generated folders: %s.") % name_list(generated))
        if secrets or generated:
            blocks += check_row("exclure", _("Keep them out of the repository (added to .gitignore)"), True)  # i18n-ok : nom de champ
        if huge:
            blocks += ('<p class="ligne-statut libre">%s</p>'
                       % (_("GitHub refuses files over 100 MB, they stay out of the repository: %s.") % name_list(huge, sizes=True)))
        if big:
            blocks += ('<p class="ligne-statut libre">%s</p>'
                       % (_("Large files, which GitHub accepts with a warning: %s.") % name_list(big, sizes=True)))
    if blocks:
        body.append('<ul class="lignes formulaire" style="margin-top:var(--e4)"><li class="ligne">%s'
                    '<h2 class="ligne-titre large">%s</h2><div class="ligne-suite">%s</div></li></ul>'
                    % (ic("dossier", "c-calme"), _("What the folder contains"), blocks))

    # 2 à 4. Nom, branche, GitHub
    fields = ['<div class="pile"><label for="nom">%s</label>'
              '<input class="saisie" id="nom" type="text" name="nom" value="%s" maxlength="100" pattern="[A-Za-z0-9._-]+" required '
              'autocomplete="off" autocapitalize="none" spellcheck="false"></div>' % (_("Repository name"), e(view["name"]))]
    if mode == "init":
        fields.append('<div class="pile"><label for="branche">%s</label>'
                      '<input class="saisie" id="branche" type="text" name="branche" value="%s" maxlength="60" required '
                      'autocomplete="off" autocapitalize="none" spellcheck="false"></div>'
                      % (_("Main branch"), e(view.get("branch") or "main")))
    if mode == "publish":
        fields.append('<input type="hidden" name="github" value="on">')
    else:
        fields.append(check_row("github", _("Also create the repository on GitHub"), not gh_error)
                      .replace("<input ", "<input%s " % (" disabled" if gh_error else ""), 1))
    body.append('<ul class="lignes formulaire" style="margin-top:var(--e4)"><li class="ligne">%s'
                '<h2 class="ligne-titre large">%s</h2><div class="ligne-suite">%s</div></li></ul>'
                % (ic("depot", "c-calme"), _("The repository"), "".join(fields)))

    # 5. Bloc GitHub
    if not gh_error:
        owners = [(gh.get("login", ""), _("%s (your account)") % gh.get("login", ""))] + [(o, o) for o in gh.get("orgs") or []]
        vis = "".join('<label class="coche"><input type="radio" name="visibilite" value="%s"%s><span>%s</span></label>'
                      % (v, " checked" if v == "prive" else "", t)  # i18n-ok : valeur de formulaire
                      for v, t in (("prive", _("Private: you and the people you invite")),  # i18n-ok : valeurs de formulaire
                                   ("public", _("Public: visible to everyone on the internet")),
                                   ("interne", _("Internal: the members of your company (GitHub Enterprise organizations only)"))))  # i18n-ok : valeur de formulaire
        gh_rows = ['<div class="champs">%s</div>' % choice("proprietaire", _("Owner"), owners, gh.get("login", ""), translate=False),  # i18n-ok : nom de champ
                   '<div class="pile"><span style="font-size:15px;line-height:20px;color:var(--texte-3)">%s</span>%s</div>'
                   % (_("Visibility"), vis),
                   check_row("public_ok", _("I confirm: if I pick Public, the code will be visible to everyone."), False),
                   '<div class="pile"><label for="description">%s</label>'
                   '<input class="saisie" id="description" type="text" name="description" maxlength="350" autocomplete="off"></div>'
                   % _("Description (optional)")]
        if first:
            ignores = [("", _("None"))] + [(n, n) for n in gh.get("gitignore") or []]
            licenses = [("", p_("license", "None"))] + [(x["key"], x["name"]) for x in gh.get("licenses") or []]
            if scan and scan.get("gitignore"):
                gh_rows.append('<p class="ligne-statut libre">%s</p>' % _("The folder's .gitignore is kept."))
            else:
                gh_rows.append('<div class="champs">%s</div>'
                               % choice("gitignore", _(".gitignore template"), ignores, (scan or {}).get("suggest", ""), translate=False))
            if not (scan and scan.get("license")):
                gh_rows.append('<div class="champs">%s</div>' % choice("licence", _("License"), licenses, "", translate=False))  # i18n-ok : nom de champ
            if not (scan and scan.get("readme")):
                gh_rows.append(check_row("readme", _("Add a README"), True))
        body.append('<ul class="lignes formulaire" style="margin-top:var(--e4)"><li class="ligne">%s'
                    '<h2 class="ligne-titre large">%s</h2><div class="ligne-suite">%s</div></li>'
                    '<li><details class="avance"><summary class="ligne">%s<span class="ligne-titre">%s</span>'
                    '<span class="ligne-age">%s</span></summary><div style="padding:0 0 var(--e3) var(--retrait)">%s</div></details></li></ul>'
                    % (ic("fusion", "c-calme"), _("On GitHub"), "".join(gh_rows), ic("reglages", "c-calme"), _("GitHub settings"),
                       ic("chevron", "chevron"),
                       check_row("issues", "Issues", True) + check_row("wiki", "Wiki", True)
                       + check_row("suppr_branche", _("Delete a PR's branch once merged"), True)
                       + check_row("fusion_auto", _("Allow auto-merge for PRs (on a private repository, a paid GitHub account is "
                                                    "required)"), False)))
    elif first:
        # GitHub injoignable : on peut quand même créer le dépôt local
        ignore_rows = []
        if not (scan and scan.get("readme")):
            ignore_rows.append(check_row("readme", _("Add a README"), True))
        if ignore_rows:
            body.append('<ul class="lignes formulaire" style="margin-top:var(--e4)"><li class="ligne">%s'
                        '<h2 class="ligne-titre large">%s</h2><div class="ligne-suite">%s</div></li></ul>'
                        % (ic("depot", "c-calme"), _("First commit"), "".join(ignore_rows)))

    label = _("Create the repository") if mode == "init" else _("Publish on GitHub")
    disabled = " disabled" if identity_bad or (mode == "publish" and gh_error) else ""
    out.append('<form method="post" action="/projets/depot-neuf"><input type="hidden" name="token" value="%s">'
               '<input type="hidden" name="dossier" value="%s">%s'
               '<button class="bouton plein bouton-principal" type="submit"%s>%s</button>'
               '<p class="pied" style="padding-left:0">%s</p></form>'
               % (e(token), e(view["path"]), "".join(body), disabled, label,
                  _("The first commit is made with your git name. Nothing is sent anywhere other than GitHub.")))
    return page(_("New repository"), "\n".join(out), glob, refresh=refresh)


def moment(ts, now):
    """« aujourd'hui à 8 h », « demain à 9 h 30 », « lundi 7 décembre à 9 h »."""
    d, today = datetime.datetime.fromtimestamp(ts), datetime.datetime.fromtimestamp(now).date()
    gap = (d.date() - today).days
    day = {0: _("today"), 1: _("tomorrow"), -1: _("yesterday")}.get(gap) or i18n.date_text(d, weekday=True)
    return _("%s at %s") % (day, clock(ts))


def schedule(slug, tasks, token, glob, note="", paused=False, now=None):
    """L'onglet Programmé : les consignes envoyées au coordinateur à heure fixe."""
    now = now or time.time()
    out = [header("/", _("All projects"), slug, settings_button(slug)), tabs(slug, "programme")]
    top = []
    if note:
        top.append(notice("ok", e(note)))
    if paused and tasks:
        top.append(notice("pause", _("Project paused"), _("Scheduled tasks are skipped while the pause lasts.")))
    if top:
        out.append('<ul class="lignes haut">%s</ul>' % "".join(top))
    rows = []
    for t in tasks:
        active = t.get("active", True)
        bits = [i18n.upper_first(t["when"]) + "."]
        if active and t.get("next"):
            bits.append(_("Next: %s.") % moment(t["next"], now))
        elif not active:
            bits.append(_("Suspended."))
        if t.get("last"):
            bits.append(_("Last: %s, %s.") % (moment(t["last"], now), t.get("last_result") or _("sent")))
        buttons = "".join(post_button("/p/%s/programme" % slug, label, token, (("action", action), ("id", t["id"])), "lien-discret")
                          for action, label in (("lancer", _("Run")),  # i18n-ok : valeurs de formulaire
                                                ("suspendre", _("Suspend")) if active else ("reprendre", _("Resume")),  # i18n-ok : valeurs de formulaire
                                                ("supprimer", _("Delete"))))  # i18n-ok : valeur de formulaire
        rows.append('<li class="ligne">%s<p class="ligne-titre large%s">%s</p><p class="ligne-statut libre">%s</p>'
                    '<div class="ligne-suite actions" style="padding-left:0;margin-top:0">%s</div></li>'
                    % (ic("horloge", "c-calme" if active else "c-discret"), "" if active else " c-discret",
                       e(t["text"][:300]), glue(" ".join(bits)), buttons))
    if rows:
        out.append('<section class="bloc" id="taches"><h2 class="bloc-titre">%s</h2><ul class="panneau">%s</ul></section>'
                   % (_("Scheduled tasks"), "".join(rows)))
    else:
        out.append('<p class="vide" style="margin-top:var(--e6)">%s</p>'
                   % _("No scheduled tasks. Ask the coordinator, in its thread, to schedule your recurring tasks, like a morning "
                       "summary or a weekly report, or create them here."))
    days = "".join('<option value="%d">%s</option>' % (i, i18n.day_name(i)) for i in range(7))
    hours = "".join('<option value="%d"%s>%d</option>' % (n, " selected" if n == 6 else "", n) for n in (1, 2, 3, 4, 6, 8, 12, 24))
    out.append('<section class="bloc" id="nouvelle"><h2 class="bloc-titre">%s</h2><div class="panneau panneau-texte">'
               '<form class="planif" data-freq="jour" method="post" action="/p/%s/programme">'  # i18n-ok : attribut data-*
               '<input type="hidden" name="token" value="%s"><input type="hidden" name="action" value="ajouter">'
               '<div class="pile"><label for="p-texte">%s</label>'
               '<textarea class="texte-long" id="p-texte" name="texte" rows="3" maxlength="2000" required '
               'placeholder="%s"></textarea></div>'
               '<div class="champs" style="margin-top:var(--e3)">'
               '<div class="champ"><label for="p-freq">%s</label><select id="p-freq" name="frequence">'
               '<option value="jour">%s</option><option value="semaine">%s</option>'  # i18n-ok : valeurs de formulaire
               '<option value="heures">%s</option></select>%s</div>'  # i18n-ok : valeur de formulaire
               '<div class="champ f-jour"><label for="p-jour">%s</label><select id="p-jour" name="jour">%s</select>%s</div>'
               '<div class="champ f-heure"><label for="p-heure">%s</label>'
               '<input class="saisie" id="p-heure" type="time" name="heure" value="08:00" style="width:auto;height:44px"></div>'
               '<div class="champ f-intervalle"><label for="p-int">%s</label>'
               '<select id="p-int" name="intervalle">%s</select>%s</div></div>'
               '<p class="pied" style="padding-left:0">%s</p>'
               '<button class="bouton plein bouton-principal" type="submit" style="margin-top:var(--e4)">%s</button></form></div></section>'
               % (_("New task"), e(slug), e(token), _("The instruction sent to the coordinator"),
                  _("Give me the morning update: what is waiting for me, what moved forward overnight."), _("Frequency"),
                  _("every day"), _("every week"), _("every N hours"), ic("choix"), _("Day"), days, ic("choix"), _("Time"),
                  _("Interval, in hours"), hours, ic("choix"),
                  _("Each send wakes the coordinator, which uses tokens. Waiting for the time uses none."), _("Schedule")))
    return page(_("Scheduled, %s") % slug, "\n".join(out), glob, script=True, now=now)


def custom_view(slug, info, token, glob, note="", ask="send", wish="", sandbox="", now=None):
    """L'onglet Vue personnalisée : une page écrite par le coordinateur, tenue à jour par lui et par les enfants."""
    now = now or time.time()
    out = [header("/", _("All projects"), slug, settings_button(slug)), tabs(slug, "vue")]
    if note:
        out.append('<ul class="lignes haut">%s</ul>' % notice("ok", e(note)))
    if ask == "terminal":
        request = ('<p class="vide" style="margin-top:var(--e4)">%s</p>'
                   % _("The coordinator runs in a terminal on the computer: ask it for the view there."))
    else:
        button = _("Redo the view") if info else _("Create the view")
        hint = (" " + _("The coordinator is not started: it will be started to take care of it.") if ask == "start" else "")
        request = ('<form method="post" action="/p/%s/vue" style="margin-top:var(--e3)"><input type="hidden" name="token" value="%s">'
                   '<div class="pile"><label for="v-texte">%s</label>'
                   '<textarea class="texte-long" id="v-texte" name="texte" rows="3" maxlength="2000">%s</textarea></div>'
                   '<p class="pied" style="padding-left:0;margin-top:var(--e2)">%s%s</p>'
                   '<div class="rangee" style="margin-top:var(--e3)"><button class="bouton%s" type="submit">%s</button></div></form>'
                   % (e(slug), e(token), _("What the view should show"), e(wish),
                      _("The coordinator writes the page, then it and the children keep it up to date: each update uses tokens."),
                      hint, "" if info else " plein", button))  # i18n-ok : classe CSS
    if info is None:
        out.append('<p class="intro">%s</p>' % _("A page specific to this project, for example its detailed progress. You describe it, "
                                                 "the coordinator writes it, and it shows up here.") + request)
        return page(_("Custom view, %s") % slug, "\n".join(out), glob, script=True, now=now)
    fresh = (p_("view", "Updated %s ago") % nb(since(now - info["mtime"])) if now - info["mtime"] >= 60
             else p_("view", "Updated just now"))
    update = ("" if ask == "terminal" else
              post_button("/p/%s/vue" % slug, _("Ask for an update"), token, (("action", "actualiser"),), "lien-discret"))  # i18n-ok : valeur de formulaire
    out.append('<div class="rangee" style="margin-top:var(--e3);justify-content:space-between">'
               '<span class="vide">%s</span>%s</div>' % (fresh, update))
    out.append('<iframe class="vue" src="/p/%s/vue/page" sandbox="%s" referrerpolicy="no-referrer" '
               'title="%s"></iframe>' % (e(slug), e(sandbox), _("Custom view of the project %s") % e(slug)))
    out.append('<p style="margin-top:var(--e3)"><a class="lien-discret" href="/p/%s/vue/page" target="_blank" rel="noopener">'
               '%s</a></p>' % (e(slug), _("Open full page")))
    out.append('<details class="avance" style="margin-top:var(--e4)"><summary class="ligne seule">%s<span class="ligne-titre c-calme">'
               '%s</span><span class="ligne-age">%s</span></summary>%s</details>'
               % (ic("reglages", "c-discret"), _("Change what the view shows"), ic("chevron", "chevron"), request))
    return page(_("Custom view, %s") % slug, "\n".join(out), glob, script=True, now=now, layout="large")


def confirm(title, question, text, action, fields, button, token, glob, back="/", extra_html="", raw=False):
    """Une page qui dit ce qui va se passer avant une suppression, et demande de confirmer."""
    hidden = "".join('<input type="hidden" name="%s" value="%s">' % (e(k), e(str(v))) for k, v in fields)
    body = (header(back, _("Back"), title) +
            '<ul class="lignes formulaire"><li class="ligne">%s<h2 class="ligne-titre large">%s</h2>'
            '<div class="ligne-statut libre">%s</div>'
            '<form class="ligne-suite" method="post" action="%s"><input type="hidden" name="token" value="%s">%s%s'
            '<div class="rangee"><button class="bouton plein danger" type="submit">%s</button>'
            '<a class="bouton" href="%s">%s</a></div></form></li></ul>'
            % (ic("attend", "c-ambre"), e(question), text if raw else e(text), e(action), e(token), hidden, extra_html,  # i18n-ok : nom d'icône
               e(button), e(back), _("Cancel")))
    return page(title, body, glob)


def rename_account(account, token, glob):
    """Donner un nom court à un compte, le changer, ou l'enlever en laissant le champ vide."""
    number = int(account["number"])
    body = (header("/", _("Back"), _("Rename an account")) +
            '<ul class="lignes formulaire"><li class="ligne">%s<h2 class="ligne-titre large">%s</h2>'
            '<p class="ligne-statut libre">%s</p>'
            '<form class="ligne-suite" method="post" action="/accounts/rename"><input type="hidden" name="token" value="%s">'
            '<input type="hidden" name="n" value="%d">'
            '<div class="pile"><label for="alias">%s</label>'
            '<input class="saisie" id="alias" type="text" name="alias" value="%s" maxlength="30" pattern="[A-Za-z0-9._-]*" '
            'autocomplete="off" autocapitalize="off" autocorrect="off" placeholder="%s"></div>'
            '<div class="rangee" style="margin-top:var(--e3)"><button class="bouton plein" type="submit">%s</button>'
            '<a class="bouton" href="/">%s</a></div></form></li></ul>'
            % (ic("resolu", "c-calme"), e(str(account.get("label") or _("Account %d") % number)),
               _("The name is used to recognize the account, here and in claude-swap. Letters, digits, dot, hyphen and underscore, "
                 "no spaces. Leave the field empty to go back to the masked address."),
               e(token), number, _("Short name"), e(str(account.get("alias") or "")), _("personal, work"), _("Rename"), _("Cancel")))
    return page(_("Rename an account"), body, glob)


def mask_handle(to):
    """Un numéro ou une adresse, assez masqué pour s'afficher : +33 •• •• 78, ab***@exemple.fr."""
    to = str(to or "").strip()
    if "@" in to:
        name, __, domain = to.partition("@")
        return "%s***@%s" % (name[:2], domain)
    digits = re.sub(r"[^0-9+]", "", to)
    return "%s •• •• %s" % (digits[:3], digits[-2:]) if len(digits) > 6 else to


def push_suite(devices, message_on, token):
    """Les appareils abonnés et ce qu'on peut en faire. Rendu à part : après « Activer » ou « Désactiver sur cet
    appareil », le front le renvoie et la page le remplace sur place, sans qu'il faille la quitter."""
    out = ""
    if devices:
        out += ('<p class="vide" style="margin-top:var(--e4)">%s</p>'
                % (_("%s: %s.") % (plural(len(devices), "subscribed device", "subscribed devices"), e(", ".join(devices)))))
    if devices or message_on:
        out += ('<div class="rangee" style="margin-top:var(--e4)">%s%s</div>'
                % (post_button("/notifications", _("Send a test"), token, (("action", "essai"),), "bouton"),  # i18n-ok : valeur de formulaire
                   post_button("/notifications", _("Forget all devices"), token, (("action", "oublier"),), "lien-discret")  # i18n-ok : valeur de formulaire
                   if devices else ""))
    return out


def reason_block(slug, who, why, resumable, token):
    """Ce qui t'attend chez un enfant, dit en bas de sa conversation, là où la page s'ouvre et où une notification mène."""
    if not why:
        return ""
    action = ""
    if why.get("pr"):
        action = ('<a class="bouton" href="%s" target="_blank" rel="noopener">%s</a>'
                  % (e(why["pr"]["url"]),
                     _("Open PR%s") % (" %s" % e(str(why["pr"]["number"])) if why["pr"].get("number") else "")))
    elif why.get("link"):
        action = '<a class="bouton" href="%s">%s</a>' % (e(why["link"]["url"]), e(why["link"]["label"]))
    if why.get("relaunch") and (resumable or why.get("by_message")) and token:
        action += post_button("/p/%s/session" % slug, _("Resume this session"), token, (("qui", who), ("action", "relancer")), "bouton")  # i18n-ok : valeurs de formulaire
    return '<ul class="lignes haut">%s</ul>' % notice(why.get("kind") or "", e(why["text"]), "", action)


def notifications(cfg, token, glob, note="", error="", push=None, imessage=True):
    """Le réglage des notifications : celles du site, sur chaque appareil qui s'y abonne, et l'iMessage en second
    (imessage : faux hors Mac, où il n'est pas proposé)."""
    to, on = str(cfg.get("to") or ""), bool(cfg.get("on") and cfg.get("to"))
    push = push or {}
    devices = push.get("devices") or []
    out = [header("/", _("All projects"), _("Notifications"))]
    top = []
    if note:
        top.append(notice("ok", e(note)))
    if error:
        top.append(notice("bad", _("The sending failed."), e(error)))
    if top:
        out.append('<ul class="lignes haut">%s</ul>' % "".join(top))
    out.append('<p class="intro">%s</p>'
               % _("When something is waiting for you (a permission, a question, a PR to review, a stopped child, an account to "
                   "reconnect), you get a notification, once per thing. Tapping it opens the page concerned. No token is used."))
    out.append('<section class="bloc" id="push" data-key="%s" data-token="%s"><h2 class="bloc-titre">%s</h2>'
               '<div class="panneau panneau-texte"><p class="vide" id="push-etat">%s</p>'
               '<ol class="marche" id="push-aide" hidden><li>%s</li><li>%s</li><li>%s</li></ol>'
               '<button class="bouton plein bouton-principal" id="push-on" type="button" hidden style="margin-top:var(--e4)">'
               '%s</button>'
               '<button class="lien-discret" id="push-off" type="button" hidden style="margin-top:var(--e4)">%s</button>'
               % (e(push.get("key") or ""), e(token), _("Website notification"), _("Checking this device…"),
                  _("Open this site in Safari."), _("Tap Share, then “Add to Home Screen”."),
                  _("Open “Helie” from its icon, come back to this page and tap “Turn on for this device”."),
                  _("Turn on for this device"), _("Turn off for this device")))
    out.append('<div id="push-suite">%s</div></div>' % push_suite(devices, on, token))
    out.append('<p class="bloc-pied">%s</p></section>'
               % _("On an iPhone, you need iOS 16.4 or later and the site on the home screen. The text is sent encrypted to the "
                   "browser's notification service (Apple's for an iPhone), which cannot read it."))
    if imessage:
        out.append('<section class="bloc" id="imessage"><h2 class="bloc-titre">%s</h2>'
                   '<details class="avance panneau"%s><summary class="ligne va">%s<span class="ligne-titre">'
                   '%s</span>%s</summary>'
                   % (_("Another way"), " open" if on else "", ic("envoi", "c-calme"), _("An iMessage sent by this Mac"),
                      ic("chevron", "va-signe")))
        out.append('<p class="vide" style="margin-top:var(--e3)">%s</p>'
                   % _("The message goes from the Messages app on this Mac to the number or address you give here: your own."))
        state = (_("On, sending to %s.") % e(mask_handle(to))) if on else (_("Off.") if to else _("Not set up yet."))
        out.append('<p class="vide" style="margin-top:var(--e3)">%s</p>' % state)
        out.append('<form method="post" action="/notifications" style="margin-top:var(--e5)"><input type="hidden" name="token" value="%s">'
                   '<div class="pile"><label for="n-to">%s</label>'
                   '<input class="saisie" id="n-to" name="destinataire" value="%s" autocomplete="off" autocapitalize="off" '
                   'spellcheck="false" placeholder="+33 6 12 34 56 78"></div>'
                   '<button class="bouton plein bouton-principal" type="submit" name="action" value="enregistrer" '
                   'style="margin-top:var(--e4)">%s</button></form>'
                   % (e(token), _("Your number (with the country code) or your iMessage address"), e(to),
                      _("Save") if on else _("Turn on")))
        if on:
            out.append('<div class="rangee" style="margin-top:var(--e4)">%s</div>'
                       % post_button("/notifications", _("Turn off iMessage"), token, (("action", "desactiver"),), "lien-discret"))  # i18n-ok : valeur de formulaire
        out.append('<p class="pied" style="padding-left:0;margin-top:var(--e4)">%s</p></details></section>'
                   % _("The first time, macOS asks on the Mac's screen to allow control of Messages: you have to accept it there, "
                       "once. Messages must be signed in to iMessage on this Mac."))
    return page(_("Notifications"), "\n".join(out), glob, script=True)


# ---------------------------------------------------------------------------
# Bascule automatique de compte (claude-swap auto)
# ---------------------------------------------------------------------------
AUTO_TRIGGERS = {"proactive": N_("threshold reached"), "at-limit": N_("limit reached"),  # i18n-ok : les clés sont les déclencheurs de claude-swap
                 "failover": N_("active account usage unreadable"), "consume-first": N_("quota that expires sooner"),
                 "priority": N_("priority account available"), "active-stale": N_("active account reading stuck")}
AUTO_NO_MARGIN = N_("no other account has enough margin")
AUTO_STALE = N_("the active account's usage is not up to date")
AUTO_REASONS = {"below-threshold": N_("below the threshold"),  # i18n-ok : les clés sont les raisons de claude-swap
                "cooldown": N_("a switch just happened, delay between two switches"),
                "no-candidates": AUTO_NO_MARGIN, "no-viable-target": AUTO_NO_MARGIN, "no-qualifying-candidate": AUTO_NO_MARGIN,
                "no-verified-target": AUTO_NO_MARGIN, "active-idle": N_("the active account is not in use right now"),
                "active-usage-unknown": AUTO_STALE, "active-usage-stale": AUTO_STALE, "stale-usage": AUTO_STALE,
                "active-usage-refreshed": AUTO_STALE, "no-active-account": N_("no active account"),
                "unmanaged-active-account": N_("the active account is not in claude-swap"),
                "active-api-key": N_("the active account is an API key"), "already-active": N_("already on the right account"),
                "already-consuming-priority": N_("already on the right account"), "already-consuming-soonest": N_("already on the right account"),
                "no-comparison": N_("not enough information to compare"), "reset-unknown": N_("not enough information to compare")}
AUTO_STRATEGIES = (
    ("best", N_("Largest margin"),  # i18n-ok : les clés sont les stratégies de claude-swap
     N_("Switches at the threshold, to the account with the most quota left. This is the default strategy.")),
    ("weekly-first", N_("Week ending soonest"),
     N_("Switches at the threshold, to the account whose week resets soonest.")),
    ("consume-first", N_("Use what expires first"),
     N_("Switches at the threshold, and earlier as soon as an account whose week resets sooner has margin: its quota is not lost.")),
    ("priority-consume-first", N_("By priority"),
     N_("Uses the highest-priority account that has margin, then the one whose week ends soonest.")))


def auto_dict(value):
    return value if isinstance(value, dict) else {}


def auto_list(value):
    return value if isinstance(value, list) else []


def auto_num(value):
    """Le nombre, s'il en est un et qu'il est fini ; sinon None (valeur inconnue)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return value


def auto_ts(value):
    """Un instant en secondes (les millisecondes sont reconnues), ou None."""
    value = auto_num(value) if not isinstance(value, str) else value
    if value is None:
        return None
    if isinstance(value, (int, float)):
        value = value / 1000.0 if value > 1e11 else float(value)
        return value if 0 < value < 4e9 else None
    got = parse_time(value)
    return got if got is not None and 0 < got < 4e9 else None


def auto_text(text, limit=300):
    """Texte venu de claude-swap : sur une ligne, tronqué, échappé."""
    return e(" ".join(str(text if text is not None else "").split())[:limit])


def auto_detail(text):
    """Le détail de claude-swap, en anglais le plus souvent : entre parenthèses, après la phrase."""
    text = auto_text(text)
    return " " + _("(claude-swap: %s)") % text if text else ""


def auto_figure(value):
    """Un nombre sans perte, point décimal : 97.75 (valeur d'un champ)."""
    value = auto_num(value)
    return "" if value is None else "%.10g" % value


def auto_pct(value):
    value = auto_num(value)
    if value is None:
        return "?"
    figure = "%.10g" % value
    return i18n.percent(figure if i18n.is_en() else figure.replace(".", ","))


def auto_line(auto):
    """La ligne de l'accueil : où en est la bascule automatique."""
    state, cls = "", ""
    try:
        auto = auto_dict(auto)
        if not auto.get("on"):
            state = p_("auto switch", "disabled")
        elif auto.get("down") or not auto.get("running"):
            state, cls = p_("auto switch", "stopped"), " c-ambre"
        else:
            thr = auto_num(auto.get("threshold"))
            state = p_("auto switch", "enabled") + (" · %s" % auto_pct(thr) if thr is not None else "")
    except Exception:
        state, cls = "", ""
    return ('<li><a class="ligne va" href="/comptes/auto">%s<span class="ligne-titre">%s</span>'
            '<span class="ligne-age%s">%s</span>%s</a></li>'
            % (ic("reglages", "c-calme"), _("Automatic switch"), cls, glue(state), ic("droite", "va-signe")))


def auto_windows(values):
    """« 5 h 12 % · semaine 97 % · Fable 40 % » à partir de {"5h": 12, "7d": 97, "Fable": 40}."""
    names = {"5h": "5 h", "7d": _("week")}
    values = auto_dict(values)
    keys = [k for k in ("5h", "7d") if k in values] + sorted(str(k) for k in values if k not in names)
    return " · ".join("%s %s" % (e(names.get(k, str(k))[:30]), auto_pct(values[k])) for k in keys if auto_num(values[k]) is not None)


def auto_when(ts, now):
    t = auto_ts(ts)
    if t is None:
        return ""
    return clock(t) if datetime.datetime.fromtimestamp(t).date() == datetime.datetime.fromtimestamp(now).date() else day_time(t)


def auto_label(number, labels):
    if auto_num(number) is None and not isinstance(number, str):
        return "?"
    return e(str(labels.get(str(number)) or _("account no. %s") % number)[:60])


def auto_number_of(value):
    number = auto_dict(value).get("number")
    return number if auto_num(number) is not None or isinstance(number, str) else None


def auto_event(item, labels):
    """(phrase en HTML, icône) d'une ligne de l'historique."""
    item = auto_dict(item)
    kind = item.get("event")
    if kind == "switch":
        trigger = item.get("trigger")
        why = ((_(AUTO_TRIGGERS[trigger]) if trigger in AUTO_TRIGGERS else auto_text(trigger, 60))  # i18n-ok : vient de N_()
               if isinstance(trigger, str) and trigger else "")
        line = _("Switched from account %s to account %s%s") % (auto_label(auto_number_of(item.get("from")), labels),
                                                                auto_label(auto_number_of(item.get("to")), labels), " (%s)" % why if why else "")
        if item.get("dryRun"):
            line = _("Dry run, nothing changed: %s") % (line[0].lower() + line[1:])
        warns = [auto_text(w) for w in auto_list(item.get("warnings")) if w]
        return line + (" — " + _("; ").join(warns) if warns else ""), "fusion"
    if kind == "all-exhausted":
        end = auto_ts(item.get("earliestResetAt"))
        if end:
            return _("All accounts have reached their limit; first reset %s") % glue(day_time(end)), "attend"  # i18n-ok : nom d'icône
        return _("All accounts have reached their limit"), "attend"  # i18n-ok : nom d'icône
    if kind == "account-quarantined":
        return _("Account %s set aside: sign-in to redo%s") % (auto_text(item.get("number"), 10), auto_detail(item.get("reason"))), "attend"  # i18n-ok : nom d'icône
    if kind == "account-unquarantined":
        return _("Account %s is usable again") % auto_text(item.get("number"), 10), "resolu"
    if kind == "error":
        detail = auto_detail(item.get("message"))
        return (_("Error%s") % detail if detail else _("claude-swap error")), "attend"  # i18n-ok : nom d'icône
    if kind == "config-warning":
        detail = auto_detail(item.get("message"))
        return (_("Setting warning%s") % detail if detail else _("Setting to review")), "attend"  # i18n-ok : nom d'icône
    if kind == "helie-start":
        return p_("auto switch", "Started"), "cours"
    if kind == "helie-stop":
        return p_("auto switch", "Stopped"), "arrete"
    if kind == "helie-reload":
        return _("Settings applied"), "cours"
    if kind == "helie-exit":
        last = [x for x in auto_list(item.get("stderr")) if x]
        if item.get("missing"):  # message d'Helie (introuvable, ou présent mais impossible à lancer), déjà nettoyé
            return (auto_text(last[-1], 300) if last else _("claude-swap cannot be found on this computer")), "attend"  # i18n-ok : nom d'icône
        code = auto_num(item.get("code"))
        head = _("claude-swap stopped (code %d)") % code if code is not None else _("claude-swap stopped")
        return (_("%s; last line%s") % (head, auto_detail(last[-1])) if last else head), "attend"  # i18n-ok : nom d'icône
    return auto_text(kind, 60) if isinstance(kind, str) else _("Unknown event"), "attend"  # i18n-ok : nom d'icône


def glue_html(text):
    """Colle les unités à leur nombre dans un texte déjà échappé."""
    return re.sub(r"(\d) (%|h|min)(?!\w)", r"\1&nbsp;\2", text)


def auto_state(info, labels, now):
    """Le bloc d'état : liste d'éléments HTML, selon que la bascule est activée, en marche ou arrêtée."""
    st = auto_dict(info.get("status"))
    on, running = bool(info.get("on")), bool(info.get("running"))
    if not on:
        text = _("claude-swap does not change account by itself. You can do it by hand from the home page.")
        if info.get("activeOver"):
            text += " " + _("The active account has already passed its threshold: if another account has margin, claude-swap "
                            "could switch account as soon as its first reading after the activation.")
        return ['<li class="ligne" data-genre="neutre">%s<div class="ligne-titre large">%s</div><div class="ligne-statut libre">%s</div></li>'
                % (ic("garde", "c-calme"), _("Disabled"), glue(text))]
    if not running or st.get("state") == "waiting":
        reason = ""
        err = auto_dict(st.get("lastError"))
        text = err.get("text", err.get("message"))
        err_at, started = auto_ts(err.get("ts")), auto_ts(st.get("started"))
        if text and (started is None or err_at is None or err_at >= started):  # pas celle d'un lancement précédent
            if err.get("source") == "helie":  # un message d'Helie n'est pas un message de claude-swap
                reason = _("Last error: %s.") % auto_text(text).rstrip(".")
            else:
                reason = _("Last error%s.") % auto_detail(text).rstrip(".")
        else:
            exits = [h for h in auto_list(info.get("history")) if auto_dict(h).get("event") == "helie-exit"]
            if exits:
                reason = auto_event(exits[0], labels)[0] + "."
        retry = auto_ts(st.get("retryAt")) if running else None
        text = " ".join(x for x in (reason, _("Next attempt at %s.") % clock(retry) if retry else
                                    _("Helie restarts it within the minute.") if not running else "") if x)
        return [notice("pause", _("Enabled, but stopped") if not running else _("Enabled, waiting to be restarted"), glue_html(text))]
    poll = auto_dict(st.get("lastPoll"))
    lines = []
    if poll:
        at = auto_ts(poll.get("ts"))
        age = ""
        if at:
            age = " (%s)" % (_("just now") if now - at < 60 else _("%s ago") % e(since(now - at)))
        active = auto_number_of(poll.get("active"))
        windows = auto_dict(poll.get("windowsPct")).get(str(active)) if active is not None else None
        figures = auto_windows(windows)
        bits = [_("Last reading%s: active account %s%s.") % (age, auto_label(active, labels) if active is not None else _("unknown"),
                                                             " (%s)" % figures if figures else "")]
        thr, weekly = auto_num(poll.get("threshold")), auto_num(poll.get("weeklyThreshold"))
        if thr is not None:
            if weekly is not None:
                bits.append(_("Switches at %s, at %s for the week.") % (auto_pct(thr), auto_pct(weekly)))
            else:
                bits.append(_("Switches at %s.") % auto_pct(thr))
        lines.append(" ".join(bits))
    else:
        lines.append(_("No reading yet."))
    decision = auto_dict(st.get("lastDecision"))
    if decision.get("reason"):
        reason = decision["reason"]
        said = _(AUTO_REASONS[reason]) if isinstance(reason, str) and reason in AUTO_REASONS else None  # i18n-ok : vient de N_()
        lines.append(_("Last decision: no switch, %s%s.") % (said or auto_text(reason, 80), auto_detail(decision.get("detail"))))
    return [notice("ok", _("Enabled and running"), "<br>".join(glue_html(x) for x in lines))]


def auto_form(info, token):
    settings = auto_dict(info.get("settings"))

    def value(key, default=""):
        got = auto_dict(settings.get(key)).get("value")
        return default if got is None else got

    weekly = auto_dict(settings.get("autoswitch.weeklyThreshold")).get("isSet")
    current = value("autoswitch.strategy", "best")
    strategies = "".join(
        '<label class="coche"><input type="radio" name="strategie" value="%s"%s><span><strong>%s</strong><br>%s</span></label>'
        % (k, " checked" if k == current else "", e(_(name)), glue(_(text))) for k, name, text in AUTO_STRATEGIES)  # i18n-ok : vient de N_()
    model = value("autoswitch.model", "")
    model = model if isinstance(model, str) else ""
    choices = [("", _("None")), ("Fable", "Fable"), ("all", _("All models"))]
    if model and model not in ("Fable", "all"):
        choices.append((model, model))
    models = "".join('<label class="coche"><input type="radio" name="modele" value="%s"%s><span>%s</span></label>'
                     % (e(k), " checked" if k == model else "", e(name)) for k, name in choices)
    parts = ['<form class="ligne-suite" method="post" action="/comptes/auto"><input type="hidden" name="token" value="%s">'
             '<input type="hidden" name="action" value="reglages">' % e(token),
             '<div class="pile"><label for="a-seuil">%s</label>'
             '<input class="saisie" id="a-seuil" name="seuil" inputmode="decimal" autocomplete="off" value="%s">'
             '<p class="pied" style="padding-left:0">%s</p></div>'
             % (_("Switch threshold (%), 40 to 99.9"), e(auto_figure(value("autoswitch.threshold", 90))),
                _("Applies to all windows (5 hours, week, models), except the week ones when a week threshold is set.")),
             '<div class="pile"><label for="a-semaine">%s</label>'
             '<input class="saisie" id="a-semaine" name="semaine" inputmode="decimal" autocomplete="off" value="%s">'
             '<p class="pied" style="padding-left:0">%s</p></div>'
             % (_("Week threshold (%), 50 to 99.9"), e(auto_figure(value("autoswitch.weeklyThreshold")) if weekly else ""),
                _("Optional. Applies to the week and to the per-model week limits. Empty: the switch threshold.")),
             '<div class="pile"><span class="sous-titre">%s</span>%s</div>' % (_("Strategy"), strategies),
             '<div class="pile"><span class="sous-titre">%s</span>%s</div>'
             % (_("Also switch at a model's week threshold"), models)]
    policies = info.get("policies")
    if not isinstance(policies, dict):
        parts.append('<p class="vide">%s</p>' % _("The per-account settings (threshold, priority) could not be read."))
    else:
        parts.append('<div class="pile"><span class="sous-titre">%s</span>'
                     '<p class="pied" style="padding-left:0">%s</p>'
                     '<p class="pied" style="padding-left:0">%s</p></div>'
                     % (_("Per-account settings"),
                        _("Own threshold. Replaces the switch threshold for this account (empty: the global threshold). If a "
                          "week threshold is set, it is the one that applies to the week windows."),
                        _("Priority, from 0 to 1000. Higher first, with the By priority strategy.")))
        for row in auto_list(info.get("accounts")):
            row = auto_dict(row)
            num = str(row.get("number"))
            pol = auto_dict(policies.get(num))
            priority = auto_num(pol.get("priority"))
            parts.append(
                '<div class="pile"><span class="sous-titre fort">%s</span><div class="deux-champs">'
                '<div class="pile"><label for="a-s%s">%s</label>'
                '<input class="saisie" id="a-s%s" name="seuil-%s" inputmode="decimal" autocomplete="off" value="%s"></div>'
                '<div class="pile"><label for="a-p%s">%s</label>'
                '<input class="saisie" id="a-p%s" name="priorite-%s" inputmode="numeric" autocomplete="off" value="%s"></div></div></div>'
                % (e(str(row.get("label") or _("account no. %s") % num)), e(num), _("Own threshold (%)"), e(num), e(num),
                   e(auto_figure(pol.get("threshold"))), e(num), _("Priority"), e(num), e(num), e(str(int(priority or 0)))))
    parts.append('<div class="rangee" style="margin-top:var(--e4)"><button class="bouton plein bouton-principal" type="submit">'
                 '%s</button></div></form>' % _("Save"))
    return "".join(parts)


def autoswitch(info, token, glob, can_act=False, note="", error="", now=None, error_title=None, error_kind="bad"):
    """La page de la bascule automatique. info : on, running, status, history, settings, policies, accounts, activeOver, other."""
    now = now or time.time()
    info = auto_dict(info)
    labels = {str(auto_dict(a).get("number")): auto_dict(a).get("label") for a in auto_list(info.get("accounts"))}
    out = [header("/", _("All projects"), _("Automatic switch"))]
    top = []
    if note:
        top.append(notice("ok", e(note)))
    if error:
        top.append(notice(error_kind, e(error_title or _("The settings were not saved.")), e(error)))
    if top:
        out.append('<ul class="lignes haut">%s</ul>' % "".join(top))
    out.append('<p class="intro">%s</p>'
               % _("claude-swap watches the active account's usage and moves to another account before the limit, chosen "
                   "according to the strategy below. Running sessions follow on their own, and stopped children are resumed, "
                   "as with a manual change."))
    items = []
    if auto_num(info.get("other")) is not None:
        items.append(notice("pause", _("Another cswap auto is running on this computer (pid %d): two automatic switches would get in "
                                       "each other's way.") % info["other"]))
    try:
        items += auto_state(info, labels, now)
    except Exception:
        items.append(notice("pause", _("The state of the automatic switch could not be read.")))
    out.append('<ul class="lignes haut">%s</ul>' % "".join(items))
    if can_act:
        button = (post_button("/comptes/auto", _("Disable"), token, (("action", "off"),), "bouton") if info.get("on") else
                  post_button("/comptes/auto", _("Enable"), token, (("action", "on"),), "bouton plein bouton-principal"))
        out.append('<div class="rangee" style="margin-top:var(--e4)">%s</div>' % button)
        form = ""
        if info.get("settings") is not None:
            try:
                form = '<div class="panneau panneau-texte">%s</div>' % auto_form(info, token)
            except Exception:
                form = ""
        out.append('<section class="bloc" id="reglages"><h2 class="bloc-titre">%s</h2>%s</section>'
                   % (_("Switch settings"), form or '<p class="vide">%s</p>' % _("The claude-swap settings could not be read.")))
    rows = []
    for item in auto_list(info.get("history")):
        try:
            text, icon = auto_event(item, labels)
            rows.append('<li class="ligne">%s<span class="ligne-titre libre">%s</span><span class="ligne-age">%s</span></li>'
                        % (ic(icon, "c-calme"), text, nb(auto_when(auto_dict(item).get("ts"), now))))
        except Exception:
            continue
    out.append('<section class="bloc" id="historique"><h2 class="bloc-titre">%s</h2>%s</section>'
               % (_("History"), '<ul class="panneau">%s</ul>' % "".join(rows) if rows else '<p class="vide">%s</p>' % _("Nothing yet.")))
    return page(_("Automatic switch"), "\n".join(out), glob)


def message(title, text, glob=None, back="/", back_label=None):
    return page(title, header(back, back_label or _("All projects"), title) + '<p class="intro">%s</p>' % e(text), glob)
