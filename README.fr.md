<div align="center">

<img src="docs/logo.png" width="96" height="96" alt="Logo d'Helie">

# Helie

**Des sessions Claude Code en parallèle, une pull request chacune, une seule page pour tout suivre.**

[![tests](https://github.com/Drilmo/Helie/actions/workflows/tests.yml/badge.svg)](https://github.com/Drilmo/Helie/actions/workflows/tests.yml)
[![version](https://img.shields.io/github/v/release/Drilmo/Helie)](https://github.com/Drilmo/Helie/releases)
[![licence : AGPL-3.0](https://img.shields.io/badge/license-AGPL--3.0-blue)](LICENSE)
![macOS et Linux (bêta)](https://img.shields.io/badge/platform-macOS%20%7C%20Linux%20(beta)-lightgrey)
![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue)

[Démarrage rapide](#démarrage-rapide) · [Fonctionnement](#fonctionnement) · [FAQ](#faq) · [Contribuer](CONTRIBUTING.md) · [English](README.md)

<img src="docs/demo-fr.gif" width="100%" alt="Helie sur l'ordinateur : l'ouverture, l'accueil, un projet, le fil d'un enfant et les statistiques">

</div>

## Pourquoi

Claude Code excelle quand il mène une tâche dans un terminal. Dès qu'on en lance plusieurs, on jongle entre les terminaux,
les branches et les demandes d'autorisation, et on ne sait plus quelle session nous attend.

Helie donne à chaque projet une session **coordinateur** qui découpe le travail et lance des sessions **enfants**
en arrière-plan. Chaque enfant travaille dans son propre worktree, sur sa propre branche, et ouvre sa pull request.
Un **superviseur**, qui ne consomme aucun token, les fait avancer et, si tu l'y autorises, fusionne leurs pull
requests. Une **page web locale** montre tout et permet de répondre aux sessions depuis ton ordinateur, ou depuis ton
téléphone grâce à Tailscale.

## Démarrage rapide

Depuis la racine de ton projet (un dépôt git, ou un dossier dont les sous-dossiers sont des dépôts) :

```sh
uv tool install helie      # ou : pipx install helie
helie init
```

Avant la première tâche :

1. projet à un dépôt : committe `.claude/agents` et `.claude/workflows`, car les enfants travaillent dans des
   worktrees, qui ne voient que ce qui est committé ;
2. ouvre `claude` une fois dans chaque dépôt et accepte l'invite de confiance, sinon les enfants ne démarrent pas.

Puis lance le coordinateur et ouvre le front :

```sh
coord/start-coordinator.sh        # le coordinateur, et le superviseur avec lui
helie front open                  # le front ; depuis ton téléphone, par Tailscale : coord/front.sh url
```

Il faut macOS ou Linux (en [bêta](#linux-bêta)), un [Claude Code](https://docs.claude.com/en/docs/claude-code) récent connecté à ton compte, git, la
[GitHub CLI](https://cli.github.com/) et Python 3.9 ou plus récent (celui de macOS suffit). Voir
[Prérequis](#prérequis).

### Une première tâche

Ouvre le fil du coordinateur dans le front et dis ce que tu veux, avec tes mots :

> Ajoute le paiement en trois fois au panier, pour les paniers entre 150 € et 2 000 €. Corrige aussi le calcul des
> frais de livraison pour les commandes de moins d'1 kg.

Le coordinateur écrit une tâche par besoin et lance deux enfants. Chacun explore le code, planifie, modifie, teste,
fait relire son travail, puis ouvre une pull request. Quand un enfant a besoin d'une autorisation ou d'une réponse,
le front affiche sa demande en haut de l'accueil et, si tu as activé les notifications, prévient ton téléphone. Tu
ouvres la page de l'enfant, tu réponds, et il continue. Tu fusionnes les pull requests toi-même, ou tu laisses le
superviseur les fusionner : voir [Fusion des pull requests](#fusion-des-pull-requests).

## Fonctions

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/fr/phone-dark.png">
  <img src="docs/screenshots/fr/phone-light.png" alt="Helie sur un téléphone : l'accueil, un projet et le fil d'un enfant">
</picture>

- **Un coordinateur par projet.** Il tient le plan, découpe le travail, lance les enfants, leur parle et relit leurs
  résultats. Un projet peut tenir dans un seul dépôt ou réunir plusieurs dépôts.
- **Des enfants en arrière-plan.** Chacun mène une tâche de bout en bout dans son propre worktree, et ouvre une PR.
- **Un superviseur sans token.** Il relance les sessions après une limite d'usage, prévient quand quelqu'un
  t'attend, fusionne les PR terminées si tu l'y autorises, et nettoie derrière les tâches terminées.
- **Le front.** Ce qui t'attend, tes projets, le fil de chaque session. Répondre et accorder les autorisations,
  régler le modèle, l'effort et le parallélisme. Notifications sur le téléphone, tâches planifiées, et dictée
  transcrite sur le Mac (macOS seulement).
- **Des statistiques.** Tokens, CI, délais de fusion, lignes de code, langages, contributeurs, et la consommation
  de tes comptes Claude, avec bascule automatique quand l'un approche sa limite.
- **Une mémoire de projet et une base de connaissances locale.** Communes au coordinateur et aux enfants. La
  recherche combine les mots-clés (SQLite FTS5) et le sens (vecteurs calculés en local par Ollama).
- **En français ou en anglais.** Le front, l'installeur et les scripts parlent les deux langues, et les sessions
  t'écrivent dans la tienne.

<details>
<summary>Statistiques d'un projet</summary>

<img src="docs/screenshots/fr/desktop-stats.png" alt="Les statistiques d'un projet : rythme, délais de fusion, qualité, dépôts">
</details>

*Les captures montrent des projets et des données inventés.*

## Fonctionnement

```mermaid
flowchart TB
    toi(["Toi, sur l'ordinateur ou le téléphone"]) <--> front["Front<br>page web locale"]
    front <--> coord["Coordinateur<br>session Claude Code"]
    coord -->|lance| enfants
    subgraph enfants ["Enfants, chacun dans son worktree et sa branche"]
        direction LR
        c1["Enfant 1"] -->|ouvre| pr1["Pull request"]
        c2["Enfant 2"] -->|ouvre| pr2["Pull request"]
    end
    enfants -->|"fusionnées par toi, ou par le superviseur"| main["Branche principale"]
    sup["Superviseur<br>sans token"] -.->|prévient| coord
    sup -.->|relance, fusionne, nettoie| enfants
```

Tout tourne sur ton ordinateur. Les sessions sont des sessions Claude Code ordinaires (`claude --bg`), lancées avec les
agents et le workflow que l'installeur écrit. La coordination (plan, tâches, mémoire, connaissances, journal) vit
dans `~/.claude-coord/<projet>/`. Le front est un petit serveur Python sans dépendance, qui écoute sur `127.0.0.1`
et n'est publié que sur ton réseau Tailscale.

### Fusion des pull requests

Le coordinateur et les enfants ne fusionnent jamais : `gh pr merge` leur est interdit. Une pull request est fusionnée
par toi, ou par le superviseur si tu actives `AUTO_MERGE` (désactivé par défaut), à l'installation ou avec
« Fusionner les PR sans moi » dans les Réglages de la page du projet, sur le front.

Le superviseur fusionne la pull request d'un enfant quand :

- l'enfant a fini : il ne travaille plus, il n'est pas en pause, et il n'attend ni toi ni une autre pull request ;
- la CI de la pull request est verte. Dans un dépôt sans CI sur ses pull requests, rien ne revérifie le travail : la
  pull request est fusionnée dès que l'enfant a fini, et au moins trois minutes après son ouverture ;
- aucune relecture ne demande de changement, et la pull request n'est pas en conflit avec la branche principale ;
- sa branche est celle du worktree de l'enfant.

Une pull request en brouillon est d'abord marquée prête. La fusion suit `MERGE_METHOD` (`squash` par défaut) : si le
dépôt refuse cette méthode, le superviseur ne fusionne pas autrement. Une fusion refusée s'affiche sur le front et
part au coordinateur, qui envoie à l'enfant ce qu'il doit corriger, par exemple fusionner la branche principale dans
la sienne après un conflit. Le superviseur réessaie dix minutes plus tard, cinq fois au plus. Une fois la pull
request fusionnée, il supprime la session et le dossier de travail de l'enfant (`AUTO_CLEAN`, activé par défaut) ;
Claude Code refuse de lui-même s'il reste du travail non committé ou non poussé.

## Prérequis

- **macOS**, où Helie est conçu et testé, ou **Linux**, en bêta : voir [Linux](#linux-bêta).
- **[Claude Code](https://docs.claude.com/en/docs/claude-code)**, récent (sessions en arrière-plan `claude --bg`),
  connecté à ton compte.
- **git**, et **Python 3.9 ou plus récent** : celui de macOS suffit.
- **[uv](https://docs.astral.sh/uv/)** ou **[pipx](https://pipx.pypa.io/)**, pour installer la commande `helie`
  (`brew install uv`).
- **[GitHub CLI](https://cli.github.com/)** (`gh`), connecté : pour suivre les PR, leur CI, et les fusionner.

Facultatifs :

| Outil | Pour |
|---|---|
| [Tailscale](https://tailscale.com/) | ouvrir le front depuis tes autres appareils, sur ton réseau privé |
| [Ollama](https://ollama.com/) avec `bge-m3` | la recherche par le sens dans la base de connaissances |
| [claude-swap](https://pypi.org/project/claude-swap/) (`uv tool install claude-swap`) | plusieurs comptes Claude, et la bascule entre eux |
| [MacParakeet](https://github.com/moona3k/macparakeet) (`macparakeet-cli`) et `ffmpeg` | la dictée, transcrite sur le Mac |

### Linux (bêta)

La prise en charge de Linux est récente : attends-toi à des défauts, et signale-les.

- Installe git, Python 3.9 ou plus récent et curl avec le gestionnaire de paquets de ta distribution.
- Installe Claude Code avec son [installeur officiel](https://docs.claude.com/en/docs/claude-code/setup), puis ouvre
  `claude` une fois et connecte-toi.
- Installe `gh` depuis <https://cli.github.com>, pas depuis Ubuntu ou Debian : leurs paquets sont trop anciens ou
  cassés.
- Installe Helie avec `uv tool install helie` ou `pipx install helie`, jamais avec `pip` sur un Ubuntu ou un Debian
  récent, qui le refuse. Si `helie` ou `claude` est ensuite introuvable, lance `pipx ensurepath` (avec pipx) ou
  `uv tool update-shell` (avec uv), puis ouvre un nouveau terminal.
- Sur une machine partagée par plusieurs comptes, chacun a besoin de son port pour le front : lance `helie front stop`,
  règle `FRONT_PORT` dans `~/.claude-coord/_front/config.env`, puis lance `helie refresh` (il interdit ce port à tes
  sessions) et `helie front start`.
- Absents sous Linux : la dictée et les notifications iMessage.
- Le redémarrage automatique passe par `systemd --user` (systemd 240 ou plus) : le front et le superviseur de chaque
  projet reviennent après une panne et à ta prochaine connexion. Sans lui (conteneur, WSL sans systemd, OpenRC), ils
  partent en simples processus : relance `coord/start-coordinator.sh` après un redémarrage de l'ordinateur.
- Les services gardent le `PATH`, le proxy, les certificats et la langue du terminal qui a lancé `start` en dernier
  (`coord/watch.sh start`, `coord/front.sh start`), et l'agent SSH du bureau. Relance-le après les avoir changés, puis
  `coord/front.sh restart`. Les sessions lancées par le front n'ont pas l'agent SSH d'une connexion SSH : préfère des
  dépôts en HTTPS (`gh auth setup-git`).
- Quand tu te déconnectes, systemd arrête tout ce que ton compte fait tourner. Sur un serveur joint par SSH, garde-le
  avec `loginctl enable-linger "$USER"` (avec `sudo` en cas de refus) ; Helie le signale mais ne l'active jamais à ta
  place.
- Veille : le superviseur demande à `systemd-inhibit` de bloquer l'inactivité et la veille. Une machine sans bureau,
  ou sans polkit, peut refuser l'une ou les deux : vérifie avec `systemd-inhibit --list`.
- Sur une machine jointe par SSH, le front n'écoute que sur cette machine : ouvre un tunnel depuis ton ordinateur
  avec `ssh -L 8765:127.0.0.1:8765 utilisateur@machine`, puis ouvre <http://127.0.0.1:8765> (`helie front open`
  affiche la commande).
- Pour publier le front sur Tailscale, autorise ton compte une fois : `sudo tailscale set --operator=$USER`.
- Sous WSL, garde une fenêtre WSL ouverte : Microsoft indique que les services ne maintiennent pas WSL en vie.

## Installation

Helie est un paquet Python sans dépendance. Installe-le une fois avec uv ou pipx, puis mets-le en place dans chaque
projet depuis son dossier :

```sh
uv tool install helie                     # ou : pipx install helie

cd ~/Code/mon-projet                      # la racine d'un dépôt git…
helie init                                # agents et workflow dans .claude/ du dépôt (à committer)

cd ~/Code/mon-produit                     # …ou un dossier dont les sous-dossiers sont des dépôts
helie init                                # projet multi-dépôts : agents dans ~/.claude
```

`helie init --user` garde les agents et le workflow dans ton dossier Claude personnel. Relancer `helie init` met le
projet à jour : les programmes sont remplacés, les fichiers que tu remplis toi-même ne sont jamais touchés, et quand
tes réglages, tes agents ou ton workflow diffèrent de la nouvelle version, elle est posée à côté (`.new`), pour que
tu compares. Une fois le front lancé, tu peux aussi y ajouter tes projets.

À la fin, il affiche les étapes suivantes. Les principales :

1. committer `.claude/agents` et `.claude/workflows` (projet à un dépôt), car les enfants ne voient que ce qui est
   committé ;
2. remplir `~/.claude-coord/<projet>/project/INSTRUCTIONS.md`, les règles permanentes du projet ;
3. relire `coord/child-settings.json`, la liste de ce que les enfants font sans te demander ;
4. ouvrir `claude` une fois dans chaque dépôt et accepter l'invite de confiance ;
5. lancer le coordinateur : `coord/start-coordinator.sh`.

Ouvre ensuite le front : <http://127.0.0.1:8765> sur cet ordinateur, ou l'adresse que donne `coord/front.sh url`.

### Version et mises à jour

| Commande | Effet |
|---|---|
| `helie version` | la version installée ; avec `--check`, aussi la dernière parue sur pypi.org |
| `helie upgrade` | installe la dernière version avec l'outil qui a installé Helie (uv, pipx, Homebrew ou pip), puis la réinstalle dans chaque projet que connaît le front, et recharge le front |
| `helie refresh` | réinstalle la version actuelle dans chaque projet que connaît le front |
| `helie front start\|stop\|status\|open` | pilote le front |

Le front affiche la version en bas de son accueil. Une fois par jour, il demande à pypi.org la dernière version
(rien d'autre n'est envoyé ni lu), et quand une plus récente est parue, il propose un bouton **Mettre à jour** qui
lance `helie upgrade`. Pour couper cette vérification, ajoute `FRONT_UPDATE_CHECK='off'` à
`~/.claude-coord/_front/config.env`, puis lance `helie front restart`. Une mise à jour attend les messages en route vers
une session, chaque projet garde ses réglages, et quand tu avais modifié un fichier que la nouvelle version change
aussi, elle est posée à côté (`.new`), comme avec `helie init`.

Pour travailler sur Helie lui-même, clone-le et lance son installeur depuis le dossier de ton projet :
`bash ~/Helie/install-coordinator.sh`. Cette copie se met à jour avec `git pull`, puis en relançant son installeur ;
le front ne propose pas de mise à jour pour elle.

### Réglages principaux

Ils se passent en variables d'environnement à l'installation. La plupart se changent ensuite depuis le front,
dans les Réglages de la page du projet. La liste complète est en tête de `install-coordinator.sh`.

| Variable | Défaut | Effet |
|---|---|---|
| `PROFILE` | `eco` | `eco`, `max` (ultracode, effort xhigh, très gourmand) ou `test` (le moins cher) |
| `PERMISSION_MODE` | `auto` | `auto`, ou `acceptEdits` pour que toute commande hors liste te soit demandée |
| `ALLOW_CMDS` | | commandes de test et de lint permises sans demande, par exemple `"npm test,npm run lint"` |
| `MAX_CHILDREN` | `2` (`3` avec `max`, `1` avec `test`) | nombre d'enfants en parallèle |
| `COORD_MODEL`, `CHILD_MODEL` | `opus` | modèle du coordinateur et des enfants |
| `AUTO_MERGE` | `off` | `on` : le superviseur fusionne une PR terminée dont la CI est verte, ou qui n'a pas de CI ([détails](#fusion-des-pull-requests)) |
| `MERGE_METHOD` | `squash` | `squash`, `merge` ou `rebase` |
| `FRONT` | `on` | le front commun à tous tes projets |
| `AUTOSTART` | `on` | macOS, et Linux avec systemd : le superviseur et le front repartent seuls à l'ouverture de ta session |
| `HELIE_LANG` | la langue déjà choisie, sinon celle du système | `fr` ou `en` ; le réglage « Langue » du front prend ensuite le relais |

### Ce que l'installation écrit sur ta machine

| Où | Quoi |
|---|---|
| `<projet>/coord/` | les commandes du projet (`start-coordinator.sh`, `front.sh`, `watch.sh`…) |
| `<projet>/.claude/` ou `~/.claude/` | les agents et le workflow des sessions |
| `~/.claude-coord/<projet>/` | la coordination : plan, enfants, mémoire, connaissances, journal. Une par projet : un second dossier du même nom devient `<projet>-2` |
| `~/.claude-coord/_bin/` | les programmes communs : front, recherche, statistiques…, et une copie de l'installeur avec ses fichiers, que le front lance pour ajouter un projet |
| `~/.claude-coord/_front/` | les données du front (ou le dossier `HELIE_DATA`) |
| `~/Library/LaunchAgents/com.claude-coord.*.plist` | macOS : le démarrage automatique du front et du superviseur, écrit à leur premier lancement |
| `~/.config/systemd/user/helie-front.service`, `helie-watch-<projet>.service` | Linux : la même chose, en unités utilisateur systemd ; chacune a un dossier `….service.d/` avec les variables retenues de ton terminal (lisible par toi seul), et un lien dans `default.target.wants/` |

Le front n'ajoute à Tailscale que sa propre publication (`tailscale serve`, port 8443), et la retire à l'arrêt.
`coord/front.sh stop` arrête le front, et `coord/watch.sh stop` le superviseur du projet (chaque projet a le sien) ;
sur macOS et Linux, tous deux retirent leur inscription au démarrage.

### Désinstaller

1. Dans chaque projet, arrête le superviseur (`coord/watch.sh stop`), puis une fois le front (`coord/front.sh stop`) :
   cela retire les inscriptions au démarrage et la publication Tailscale.
2. Retire la commande : `uv tool uninstall helie` (ou `pipx uninstall helie`).
3. Supprime ce que tu ne veux plus : `<projet>/coord/`, les agents et le workflow de `.claude/`, et `~/.claude-coord/`
   (il contient tes plans, ta mémoire et tes connaissances).

Pour retirer un seul projet, supprime-le depuis sa page dans le front : cela arrête aussi son superviseur, qui sinon
continue de chercher le dossier du projet.

## Sécurité

Le front écoute sur `127.0.0.1` et n'est publié que sur ton réseau Tailscale, jamais sur Internet. Toi seul,
le propriétaire, peux agir : les autres membres du réseau ne font que lire. Sous Linux, les autres comptes de
l'ordinateur sont refusés ; sous macOS pas encore, donc ne lance pas le front sur un Mac où plusieurs sessions sont
ouvertes. Chaque formulaire porte un jeton propre à l'installation. Détails, et comment signaler une faille : [SECURITY.md](SECURITY.md) (en anglais).

Les sessions de Claude Code modifient du code et lancent des commandes. Relis `coord/child-settings.json`, la
liste de ce que les enfants font sans te demander, avant de lancer un projet.

## FAQ

**Est-ce que ça marche sous Linux ou Windows ?**
Linux est pris en charge en bêta : voir [Linux](#linux-bêta) pour ce qui diffère. Windows ne l'est pas ; sous WSL,
Helie fonctionne comme sous Linux, tant qu'une fenêtre WSL reste ouverte.

**Est-ce que ça consomme plus de tokens que Claude Code seul ?**
Le superviseur et le front n'appellent aucun modèle. Le coordinateur et chaque enfant sont des sessions Claude Code
ordinaires et consomment autant que n'importe quelle session, le coordinateur compris quand il est réveillé pour
traiter un événement. `PROFILE` et `MAX_CHILDREN` règlent ce qui tourne en même temps, et le front montre ce que
consomme chaque projet.

**Où va mon code ?**
Helie n'a pas de serveur. Ton code va là où l'envoient Claude Code, ton git et ton `gh` : chez Anthropic, comme
avec toute session Claude Code, et sur ton GitHub. Les enfants poussent leurs branches et ouvrent leurs pull
requests, le superviseur lit les pull requests et leur CI, et les fusionne si `AUTO_MERGE=on`, et le front publie
ou clone un dépôt quand tu le lui demandes. Le front, la mémoire et la base de connaissances restent sur ton ordinateur.
Les notifications passent par le service de push de ton navigateur, sous forme d'un bloc chiffré, ou, sur macOS, par iMessage
si tu l'actives ; elles portent un titre et une ligne courte, par exemple la commande qui attend ton autorisation.

**Puis-je utiliser plusieurs comptes Claude ?**
Oui, avec [claude-swap](https://pypi.org/project/claude-swap/), un outil à part. Le front montre la consommation de chaque compte et
peut basculer tout seul quand l'un approche sa limite.

**Pourquoi « Helie » ?**
Du grec *hēlios*, le soleil : le coordinateur est au centre et les enfants tournent autour de lui, comme sur
l'icône.

## Contribuer

Les signalements de bugs, les idées et les pull requests sont les bienvenus. [CONTRIBUTING.md](CONTRIBUTING.md) (en
anglais) explique comment le code est organisé et ce qu'il faut vérifier avant une pull request. Les issues
marquées [good first issue](https://github.com/Drilmo/Helie/labels/good%20first%20issue) sont un bon point de
départ. Le français est bienvenu dans les issues.

### Contributeurs

<a href="https://github.com/Drilmo/Helie/graphs/contributors">
  <img alt="Les contributeurs d'Helie" src="https://contrib.rocks/image?repo=Drilmo/Helie&max=100&columns=12">
</a>

## Historique des étoiles

<a href="https://www.star-history.com/#Drilmo/Helie&Date">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=Drilmo/Helie&type=Date&theme=dark">
    <img alt="Les étoiles GitHub d'Helie au fil du temps" src="https://api.star-history.com/svg?repos=Drilmo/Helie&type=Date" width="600">
  </picture>
</a>

## Licence

Copyright (C) 2026 Drilmo.

Helie est un logiciel libre, publié sous la [GNU Affero General Public License, version 3](LICENSE) (AGPL-3.0). Tu
peux l'utiliser, l'étudier, le modifier et le partager. Si tu distribues une version modifiée, ou si tu la fais
utiliser à d'autres par le réseau, tu dois en publier le code source sous la même licence.

Helie est un projet indépendant, sans lien avec Anthropic ni avec les auteurs de claude-swap, qui ne l'approuvent ni
ne le soutiennent. Claude et Claude Code sont des marques d'Anthropic.
