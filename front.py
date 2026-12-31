#!/usr/bin/env python3
"""Front de suivi : la vue d'ensemble de chaque projet, et le changement de compte.

N'écoute que sur 127.0.0.1. L'accès depuis tes autres appareils passe par
« tailscale serve », qui publie ce port sur ton réseau Tailscale uniquement.
Ne sert que les vues d'ensemble : ni les connaissances, ni la mémoire, ni le code.
Il montre aussi le fil du coordinateur et de chaque enfant, et permet de leur écrire.
Les actions possibles : changer de compte Claude, en ajouter un, changer le mode d'autorisation
d'un projet, régler son modèle, son effort et ultracode, écrire à une session, l'arrêter ou la relancer, répondre
à ses demandes d'autorisation, approuver un dossier dans Claude Code, tenir les instructions et les connaissances
d'un projet, ajouter un projet, démarrer son coordinateur et son suivi. Elles sont réservées, comme la lecture des
fils, à ce Mac et à ton propre utilisateur Tailscale. Ce programme ne lit ni n'écrit
aucun identifiant : la connexion est faite par Claude Code lui-même, lancé par claude-swap ;
le front affiche seulement son lien et lui transmet le code que tu colles.
Usage : front.py [port]
"""
import base64
import calendar
import codecs
import datetime
import email.parser
import email.utils
import email.policy
import errno
import fcntl
import fnmatch
import glob
import gzip
import hashlib
import heapq
import html
import json
import os
import pty
import re
import secrets
import select
import shlex
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import time
import traceback
import urllib.parse
import urllib.request
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import i18n  # noqa: E402,F401
from i18n import _, N_, p_  # noqa: E402,F401  (le code s'écrit en anglais : voir docs/i18n.md)

BIN = os.path.dirname(os.path.abspath(__file__))
FRONT = os.environ.get("HELIE_DATA") or os.environ.get("ORBITE_DATA") or os.path.expanduser("~/.claude-coord/_front")
REGISTRY = os.path.join(FRONT, "projects.tsv")
ACCOUNTS = os.path.join(BIN, "accounts.py")
IDENTITY = os.path.join(FRONT, "identity.json")  # écrit par front.sh : ton utilisateur et ton nom Tailscale
SWITCH_STATUS = os.path.join(FRONT, "switch-status.json")
USAGE_HISTORY = os.path.join(FRONT, "usage-history.jsonl")  # relevé de la limite de la semaine de chaque compte
USAGE_EVERY = 600       # secondes entre deux relevés
USAGE_BEAT = 3600       # un relevé sans changement est quand même ajouté toutes les heures
USAGE_KEEP = 35 * 86400  # l'historique plus vieux est élagué
MARGE = os.path.join(FRONT, "marge.json")      # le seuil d'arrêt des lancements choisi dans le front
LAUNCH = os.path.join(FRONT, "launch.json")    # ce que les coordinateurs lisent : combien d'enfants lancer encore
LAUNCH_EVERY = 600      # secondes : launch.json est réécrit au moins aussi souvent
LAUNCH_FRESH = 900      # secondes : au-delà, launch.json est jugé périmé
ACTIONS = os.environ.get("FRONT_ACTIONS", "on") == "on"
TOKEN = secrets.token_urlsafe(24)  # jeton des formulaires ; au démarrage, main() reprend celui de form-token.txt
FORM_TOKEN = os.path.join(FRONT, "form-token.txt")
_ACC = {"t": 0.0, "data": None}
_ACC_LOCK = threading.Lock()
_LOGIN = {"flow": None}  # la connexion d'un nouveau compte en cours, s'il y en a une
_LOGIN_LOCK = threading.Lock()
_AUTO_NOTE = {"t": 0.0, "note": "", "error": "", "title": "", "kind": "bad"}  # ce que le dernier envoi de la page de la bascule automatique a donné
_NOTICE = {"t": 0.0, "cls": "", "text": ""}  # dernier résultat d'un ajout de compte
AUTH_URL = re.compile(r"https://claude\.(?:ai|com)/oauth/authorize\?[^\s\x1b\x07\"'<>]+")
ALIAS = re.compile(r"^[A-Za-z0-9._-]{1,30}$")
CODE = re.compile(r"^[\x21-\x7e]{8,700}$")

sys.path.insert(0, BIN)
import accounts as acc  # noqa: E402  (même dossier : recherche de cswap et liste des comptes)
import autoswitch as auto  # noqa: E402  (même dossier : la bascule automatique de compte)
import ui  # noqa: E402  (même dossier : toute la mise en page)
import planning  # noqa: E402  (même dossier : les tâches planifiées)
import customview  # noqa: E402
import memfile  # noqa: E402  (même dossier : la forme des fichiers de mémoire)  (même dossier : la vue personnalisée d'un projet)
import webpush  # noqa: E402  (même dossier : les notifications du site)
import stats  # noqa: E402  (même dossier : le calcul des statistiques)
import naming  # noqa: E402  (même dossier : un nom et un dossier de coordination par projet)
import codestats  # noqa: E402  (même dossier : les lignes, langages et contributeurs des dépôts)
SLUG = re.compile(r"^[A-Za-z0-9._-]+$")
STALE = 180  # secondes sans mise à jour avant de signaler le superviseur comme arrêté


def projects():
    """Projets enregistrés dont le dossier de coordination existe encore : [(nom, dossier)]."""
    out, seen = [], set()
    try:
        with open(REGISTRY, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        lines = []
    for line in lines:
        parts = line.split("\t")
        if len(parts) < 2 or not SLUG.match(parts[0]) or parts[0] in seen:
            continue
        if os.path.isdir(parts[1]):
            seen.add(parts[0])
            out.append((parts[0], parts[1]))
    return out


def project_roots():
    """Dossier de chaque projet enregistré : {nom: dossier du projet}."""
    out = {}
    try:
        with open(REGISTRY, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        lines = []
    for line in lines:
        p = line.split("\t")
        if len(p) >= 3 and SLUG.match(p[0]) and p[0] not in out and os.path.isfile(os.path.join(p[2], "coord", "set-mode.sh")):
            out[p[0]] = p[2]
    return out


def project_mode(root):
    try:
        with open(os.path.join(root, "coord", "config.env"), encoding="utf-8") as f:
            for line in f:
                if line.startswith("CHILD_PERMISSION_MODE="):
                    return line.split("=", 1)[1].strip().strip("'")
    except OSError:
        pass
    return ""


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def switch_state():
    """(état de la dernière bascule de compte : running, done, failed ou '', heure de son dernier changement)."""
    st = read_json(SWITCH_STATUS)
    try:
        return (str(st.get("state") or "") if isinstance(st, dict) else ""), os.stat(SWITCH_STATUS).st_mtime
    except OSError:
        return "", 0.0


def accounts(force=False):
    """Liste des comptes, demandée à accounts.py (qui interroge claude-swap). Gardée 45 secondes."""
    with _ACC_LOCK:
        if not force and _ACC["data"] is not None:
            state, changed = switch_state()
            automatic = bool((read_json(SWITCH_STATUS) or {}).get("auto"))  # claude-swap a déjà fini : il n'est pas occupé
            if state == "running" and time.time() - changed < 330 and not automatic:
                return _ACC["data"]  # une bascule est en cours : cswap est occupé, on ne le fait pas attendre
            if not (time.time() - _ACC["t"] < 45 and not (state and changed > _ACC["t"])):
                # La liste a vieilli, ou une bascule a fini depuis : elle est relue à part. La page reçoit celle qu'on
                # a déjà, au lieu d'attendre claude-swap, qui met parfois quinze secondes à relever les limites.
                _ACC_WANT.set()
            return _ACC["data"]
    try:
        r = subprocess.run([sys.executable, ACCOUNTS, "list"], capture_output=True, timeout=75)
        data = json.loads(r.stdout.decode("utf-8", "replace") or "{}")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        data = {"tool": True, "accounts": [], "error": _("the account list is not answering")}
    with _ACC_LOCK:
        keep_active(data, _ACC["data"], _ACC["t"])
        _ACC["data"], _ACC["t"] = data, time.time()
    return data


def keep_active(data, before, before_t=0.0):
    """Quand accounts.py n'a pas pu savoir quel compte est actif (trousseau lent), le compte reconnu juste avant le
    reste, s'il est toujours dans la liste. Pas après une bascule faite depuis : l'ancien compte serait faux."""
    rows = (data or {}).get("accounts") or []
    if not data.get("unsure") or any(a.get("active") for a in rows):
        return
    state, changed = switch_state()
    if state and changed > before_t:
        return
    was = (before or {}).get("active")
    row = next((a for a in rows if was is not None and a.get("number") == was), None)
    if row is not None:
        row["active"] = True
        data["active"] = was


_ACC_WANT = threading.Event()


def accounts_worker():
    """Relit la liste des comptes quand une page l'a trouvée vieillie, une lecture à la fois."""
    while True:
        _ACC_WANT.wait()
        _ACC_WANT.clear()
        try:
            accounts(force=True)
        except Exception:  # la liste connue reste servie ; la prochaine demande réessaiera
            pass
        time.sleep(2)


def accounts_at():
    """(liste des comptes, instant où elle a été lue) : même chemin que accounts() non forcé ; le relevé suivant
    aura la liste neuve si celle-ci a vieilli."""
    data = accounts()
    with _ACC_LOCK:
        if _ACC["data"] is not None:
            data = _ACC["data"]
        return data, min(_ACC["t"], time.time())


# ---------------------------------------------------------------------------
# La marge de la semaine : relevé des comptes, seuil de lancement, launch.json
# ---------------------------------------------------------------------------
_USAGE_LOCK = threading.Lock()
_LAUNCH_LOCK = threading.Lock()  # launch.json et marge.json : une écriture à la fois (le fil de relevé et la page)


def _tmp(path):
    """Un nom de fichier temporaire propre à ce processus et à ce fil : deux écritures ne se marchent pas dessus."""
    return "%s.%d.%d.tmp" % (path, os.getpid(), threading.get_ident())


def _number(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) != float("inf") else None


def usage_samples(data, t):
    """Un échantillon par compte dont la limite de la semaine est lisible (pas périmée) à l'instant t."""
    out = []
    for a in (data or {}).get("accounts") or []:
        if not isinstance(a, dict) or a.get("stale") or a.get("number") is None:
            continue
        pct, reset = _number(a.get("weekPct")), stats._epoch(a.get("weekResetsAt"))
        if pct is None or reset is None:
            continue
        out.append({"t": int(t), "n": a["number"], "pct": pct, "reset": reset, "active": bool(a.get("active"))})
    return out


def usage_due(last, sample):
    """Vrai s'il faut ajouter cet échantillon : premier du compte, valeur changée, ou battement d'une heure."""
    if last is None:
        return True
    if any(last.get(k) != sample.get(k) for k in ("pct", "reset", "active")):
        return True
    return sample["t"] - last["t"] >= USAGE_BEAT


def _usage_rows(now):
    """Lignes lisibles du relevé : [(échantillon, ligne brute)] et le nombre de lignes illisibles ou incomplètes."""
    rows, bad = [], 0
    try:
        with open(USAGE_HISTORY, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return rows, bad
    for ln in lines:
        if not ln.strip():
            continue
        try:
            d = json.loads(ln)
            t, pct, reset = _number(d.get("t")), _number(d.get("pct")), _number(d.get("reset"))
            if t is None or pct is None or reset is None or d.get("n") is None:
                raise ValueError
            rows.append(({"t": t, "n": d["n"], "pct": pct, "reset": reset, "active": bool(d.get("active"))}, ln))
        except (ValueError, AttributeError, TypeError):
            bad += 1
    return rows, bad


def usage_history(now=None):
    """Le relevé des USAGE_KEEP derniers jours, trié par instant ; [] sans fichier."""
    now = now or time.time()
    rows, _bad = _usage_rows(now)
    return sorted((r for r, _ln in rows if r["t"] >= now - USAGE_KEEP), key=lambda r: r["t"])


def usage_record(now=None):
    """Ajoute au relevé les échantillons dus. Renvoie leur nombre. Rien pendant une bascule récente."""
    now = now or time.time()
    state, changed = switch_state()
    if state == "running" and time.time() - changed < 330:
        return 0
    data, t = accounts_at()
    with _USAGE_LOCK:
        rows, bad = _usage_rows(now)
        last = {}
        for r, _ln in sorted(rows, key=lambda x: x[0]["t"]):
            last[str(r["n"])] = r
        new = [x for x in usage_samples(data, min(t, now)) if usage_due(last.get(str(x["n"])), x)]
        rewrite = bad > 0 or (bool(rows) and rows[0][0]["t"] < now - USAGE_KEEP)
        if not new and not rewrite:
            return 0
        add = [json.dumps(x, ensure_ascii=False) for x in new]
        try:
            os.makedirs(FRONT, exist_ok=True)
            if rewrite:
                keep = [ln for r, ln in rows if r["t"] >= now - USAGE_KEEP]
                tmp = _tmp(USAGE_HISTORY)
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write("".join(ln + "\n" for ln in keep + add))
                os.replace(tmp, USAGE_HISTORY)
            else:
                with open(USAGE_HISTORY, "a", encoding="utf-8") as f:
                    f.write("".join(ln + "\n" for ln in add))
        except OSError:
            return 0
        return len(new)


def _fixed_of(v):
    """Un seuil fixe valide (entier de 50 à 100) ou None."""
    if isinstance(v, bool):
        return None
    if isinstance(v, str):
        v = int(v.strip()) if re.match(r"^\s*\d{1,3}\s*$", v) else None
    return v if isinstance(v, int) and 50 <= v <= 100 else None


def launch_setting():
    """Le seuil d'arrêt des lancements : {"mode": "auto"} par défaut, sinon {"mode", "fixed", "updated"}."""
    d = read_json(MARGE)
    if not isinstance(d, dict) or d.get("mode") not in ("auto", "fixe"):  # i18n-ok : identifiant (mode rangé dans marge.json)  # i18n-ok : identifiant (mode rangé dans marge.json)  # i18n-ok : identifiant (mode rangé dans marge.json)
        return {"mode": "auto"}
    fixed = _fixed_of(d.get("fixed"))
    if d["mode"] == "fixe" and fixed is None:  # i18n-ok : identifiant (mode rangé dans marge.json)  # i18n-ok : identifiant (mode rangé dans marge.json)  # i18n-ok : identifiant (mode rangé dans marge.json)
        return {"mode": "auto"}
    out = {"mode": d["mode"]}
    if fixed is not None:
        out["fixed"] = fixed
    if _number(d.get("updated")) is not None:
        out["updated"] = d["updated"]
    return out


def save_launch_setting(mode, fixed=None):
    """Enregistre le seuil. Renvoie (ok, message). En mode « auto », la valeur fixe déjà choisie est gardée."""
    if mode not in ("auto", "fixe"):  # i18n-ok : identifiant (mode rangé dans marge.json)
        return False, _("Choose automatic or fixed mode.")
    value = _fixed_of(fixed)
    if mode == "fixe" and value is None:  # i18n-ok : identifiant (mode rangé dans marge.json)
        return False, _("Give a whole-number threshold between 50 and 100.")
    if value is None:
        value = launch_setting().get("fixed")
    d = {"mode": mode, "updated": time.time()}
    if value is not None:
        d["fixed"] = value
    try:
        with _LAUNCH_LOCK:
            os.makedirs(FRONT, exist_ok=True)
            tmp = _tmp(MARGE)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(d, f)
            os.replace(tmp, MARGE)
    except OSError as exc:
        return False, _("The setting could not be saved: %s") % exc
    return True, _("Threshold saved.")


def last_switch():
    """(compte, instant) de la dernière bascule terminée faite par le front, ou None."""
    d = read_json(SWITCH_STATUS)
    if not isinstance(d, dict) or d.get("state") != "done":
        return None
    target, at = d.get("target"), stats._epoch(d.get("started"))
    return (target, at) if target is not None and at is not None else None


def consumption_of(accounts_data, items):
    """La marge de la semaine (stats.consumption) à partir des comptes et des statistiques de chaque projet
    (ou de couples (slug, statistiques)). None si le calcul échoue : l'appelant ne doit jamais tomber."""
    try:
        sts = [it[1] if isinstance(it, (tuple, list)) else it for it in items]
        merged = [t for st in sts for t in st["raw"]["merged_ts"]]
        c = stats.consumption((accounts_data or {}).get("accounts") or [], usage_history(), merged,
                              stats.launched_count(sts), time.time(), last_switch(), launch_setting())
        if c and switch_effective((accounts_data or {}).get("accounts")):
            with_auto_switch(c)
        return c
    except Exception:
        return None


def switch_effective(rows):
    """La bascule automatique de compte peut-elle prendre le relais : activée, et au moins deux comptes utilisables
    (ni désactivés ni à reconnecter). Faux si on ne sait pas le lire."""
    try:
        if not auto.enabled():
            return False
    except Exception:
        return False
    usable = [a for a in rows or [] if isinstance(a, dict) and not a.get("disabled") and a.get("status") != "relogin_required"]
    return len(usable) >= 2


def auto_switch_launch_text():
    return _("The automatic account switch is on: launch as many children as the parallelism set for the project allows, "
             "without looking at the usage.")


def with_auto_switch(c):
    """Avec la bascule automatique, le coordinateur lance sans tenir compte de l'usage : ni seuil ni règle des 80 %,
    la bascule change de compte avant la limite. launch le dit (auto_switch, que les coordinateurs lisent dans
    launch.json), et le verdict ne parle plus d'arrêter les lancements. Le calcul de la marge reste pour l'affichage,
    et reprend effet si la bascule est coupée."""
    launch = c.get("launch") if isinstance(c, dict) else None
    if not isinstance(launch, dict):
        return c
    launch["auto_switch"] = True
    launch["text"] = auto_switch_launch_text()
    v = c.get("verdict") if isinstance(c.get("verdict"), dict) else {}
    if launch.get("can_launch") == 0 and launch.get("switch_to") is None and v.get("kind") in ("watch", "bad"):
        c["verdict"] = dict(v, kind="watch", title=_("Accounts nearly used up"),
                            text=_("The automatic account switch is on, but no account has room for one more child before "
                                   "its threshold: the children launched now may stop at the limit, and pick their task "
                                   "back up at the reset."))
    else:
        c["verdict"] = dict(v, kind="ok", title=_("Launches without a usage limit"),
                            text=_("The automatic account switch is on: the coordinators launch up to the parallelism set "
                                   "for each project, and the switch moves to another account before the limit."))
    return c


def consumption_now():
    """consumption_of sur la situation du moment : les comptes et les statistiques à 7 jours de chaque projet."""
    try:
        items = []
        for slug, coord in projects():
            data, _age = overview_of(coord)
            data, _live = with_asks(slug, data)
            data = with_live(slug, coord, data)
            items.append((slug, stats_of(coord, data, "7")))
        return consumption_of(accounts(), items)
    except Exception:
        return None


def launch_read(now=None):
    """Le contenu de launch.json s'il est lisible et récent, sinon None."""
    d = read_json(LAUNCH)
    at = _number(d.get("at")) if isinstance(d, dict) else None
    return d if at is not None and 0 <= (now or time.time()) - at < LAUNCH_FRESH else None


def launch_record():
    """Écrit launch.json (ce que lisent les coordinateurs) s'il a changé hors « at », ou toutes les LAUNCH_EVERY s."""
    state, changed = switch_state()
    if state == "running" and time.time() - changed < 330:
        return False
    with _LAUNCH_LOCK:
        c = consumption_now()
        if c:
            launch = json.loads(json.dumps(c["launch"]))
        else:
            # Pas de calcul de marge, mais la bascule prend le relais : les coordinateurs doivent quand même le savoir,
            # sinon ils appliqueraient la règle des 80 %.
            try:
                rows = (accounts() or {}).get("accounts")
            except Exception:
                rows = None
            if not switch_effective(rows):
                return False
            launch = {"auto_switch": True, "can_launch": None, "text": auto_switch_launch_text(), "at": time.time()}
        old = read_json(LAUNCH)
        if isinstance(old, dict) and _number(old.get("at")) is not None and 0 <= time.time() - old["at"] < LAUNCH_EVERY \
                and dict((k, v) for k, v in old.items() if k != "at") == dict((k, v) for k, v in launch.items() if k != "at"):
            return False
        try:
            os.makedirs(FRONT, exist_ok=True)
            tmp = _tmp(LAUNCH)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(launch, f, ensure_ascii=False)
            os.replace(tmp, LAUNCH)
        except OSError:
            return False
        return True


def usage_worker():
    """Relève la limite de la semaine de chaque compte et tient launch.json à jour. Ne s'arrête jamais."""
    time.sleep(60)
    last = 0.0
    while True:
        try:
            launch_record()
        except Exception:
            pass
        if time.time() - last >= USAGE_EVERY:
            last = time.time()
            try:
                usage_record()
            except Exception:
                pass
        time.sleep(60)


def autoswitch_worker():
    """Quand la bascule automatique est activée, relance son processus de fond s'il ne tourne plus, ou s'il date d'avant
    le dernier déploiement (autoswitch.py ou accounts.py ont changé depuis son démarrage)."""
    time.sleep(10)
    while True:
        try:
            if auto.enabled():
                if auto.running() is None:
                    auto.start()
                elif abs(float(auto.status().get("code") or 0) - auto.code_stamp()) > 0.001:
                    auto.stop()
                    end = time.time() + 90
                    while auto.running() is not None and time.time() < end:
                        time.sleep(0.5)
                    auto.start()
        except Exception:
            pass
        time.sleep(30)


_AUTO_CONF = {"t": 0.0, "settings": None, "policies": None}


def auto_conf(fresh=False):
    """(réglages de claude-swap, réglages par compte), gardés 30 secondes : chaque lecture lance cswap."""
    with _ACC_LOCK:
        if not fresh and time.time() - _AUTO_CONF["t"] < 30:
            return _AUTO_CONF["settings"], _AUTO_CONF["policies"]
    settings, policies = auto.settings(), auto.policies()
    with _ACC_LOCK:
        _AUTO_CONF.update(t=time.time(), settings=settings, policies=policies)
    return settings, policies


def auto_threshold_line(account, settings, policies):
    """(ligne de la fenêtre de 5 heures, ligne des fenêtres de la semaine), comme claude-swap (lines.window_line) :
    le seuil du compte, sinon le seuil global, pour les 5 heures ; le seuil de la semaine s'il est fixé, sinon le seuil
    du compte, pour la semaine."""
    own = ((policies or {}).get(str(account.get("number"))) or {}).get("threshold")
    glob = (((settings or {}).get("autoswitch.threshold") or {}).get("value"))
    effective = float(own) if isinstance(own, (int, float)) else float(glob) if isinstance(glob, (int, float)) else 90.0
    weekly = (settings or {}).get("autoswitch.weeklyThreshold") or {}
    week = float(weekly["value"]) if weekly.get("isSet") and isinstance(weekly.get("value"), (int, float)) else effective
    return effective, week


def auto_over(account, settings, policies):
    """Le compte a-t-il déjà atteint la ligne de l'une de ses fenêtres connues ?"""
    five, week = auto_threshold_line(account, settings, policies)
    return bool((isinstance(account.get("fivePct"), (int, float)) and account["fivePct"] >= five)
                or (isinstance(account.get("weekPct"), (int, float)) and account["weekPct"] >= week))


def autoswitch_info(full=False):
    """Ce que montrent l'accueil (full faux : rien qui appelle cswap) et la page de la bascule automatique."""
    st = auto.status()
    poll = st.get("lastPoll") if isinstance(st.get("lastPoll"), dict) else {}
    on, alive = auto.enabled(), auto.running() is not None
    info = {"on": on, "running": alive, "down": bool(on and (not alive or st.get("state") == "waiting")), "status": st,
            "threshold": poll.get("threshold")}
    if full:
        rows = accounts().get("accounts") or []
        settings, policies = auto_conf()
        info.update(history=auto.history(30), settings=settings, policies=policies, accounts=rows,
                    other=auto_other_process(st))
        active = next((a for a in rows if a.get("active")), None)
        info["activeOver"] = bool(active and settings is not None and auto_over(active, settings, policies))
        if info["threshold"] is None:
            info["threshold"] = ((settings or {}).get("autoswitch.threshold") or {}).get("value")
    return info


def auto_other_process(st, listing=None):
    """Le pid d'un autre `cswap auto` qui tourne sur ce Mac (ni celui de `run`, ni `run` lui-même), ou None. Rendu de la
    page seulement. listing : la sortie de `ps -axo pid=,ppid=,command=` (donnée par les tests ; sinon lue ici)."""
    if listing is None:
        rc, listing, err = acc.run([shutil.which("ps") or "/bin/ps", "-ww", "-axo", "pid=,ppid=,command="], timeout=10)
        if rc != 0:
            return None
    run_pid = st.get("pid")
    for line in listing.splitlines():
        parts = line.split(None, 2)
        if len(parts) < 3 or not parts[0].isdigit() or not parts[1].isdigit():
            continue
        pid, ppid, words = int(parts[0]), int(parts[1]), parts[2].split()
        if pid == os.getpid() or str(pid) in (str(st.get("cswapPid")), str(run_pid)) or str(ppid) == str(run_pid):
            continue
        if os.path.basename(words[0]) in ("grep", "pgrep", "ps", "egrep"):
            continue
        for i, word in enumerate(words[:-1]):
            if os.path.basename(word) in ("cswap", "claude-swap") and words[i + 1] == "auto":
                return pid
    return None


def switch_warning(target):
    """Une ligne pour la confirmation d'un changement à la main : le compte choisi a déjà passé son seuil, la bascule
    automatique en repartirait. Vide s'il n'y a rien à dire."""
    try:
        if not auto.enabled():
            return ""
        settings, policies = auto_conf()
        if settings is not None and auto_over(target, settings, policies):
            return _("This account is already past the automatic switch threshold: it will switch away from it at the next reading, "
                     "if another account has room.")
    except Exception:
        pass
    return ""


def forget_accounts():
    with _ACC_LOCK:
        _ACC["t"] = 0.0


def notice(cls, text):
    _NOTICE.update({"t": time.time(), "cls": cls, "text": text})


def scrub(text, secret=""):
    """Texte montrable : sans codes de terminal, sans le code collé, sans adresse entière."""
    text = re.sub(r"\x1b\][^\x07\x1b]*(\x07|\x1b\\\\)", "", text)
    text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", text)
    if secret:
        text = text.replace(secret, "…")
    text = AUTH_URL.sub(_("(login link)"), text)
    return re.sub(r"([A-Za-z0-9._%+-]{2})[A-Za-z0-9._%+-]*@", r"\1***@", text)


class LoginFlow:
    """Une connexion « cswap login » en cours, dans un terminal virtuel tenu par le front.

    claude-swap lance la connexion officielle de Claude Code dans un dossier à part : le compte
    actif n'est pas touché. Claude Code affiche un lien et attend le code que la page donne.
    """

    def __init__(self, cswap, alias, target=None, label=""):
        self.cswap = cswap
        self.alias = alias
        self.target = target  # numéro d'un compte déjà enregistré à reconnecter ; None pour un nouveau compte
        self.label = label
        self.buf = b""
        self.url = ""
        self.code = ""
        self.state = "starting"  # starting, waiting_code, finishing, done, failed, cancelled
        self.message = ""
        self.started = time.time()
        self.before = {a["number"] for a in (acc.accounts().get("accounts") or [])}
        env = dict(os.environ)
        env["TERM"] = "dumb"
        env["PATH"] = env.get("PATH", "") + os.pathsep + os.path.expanduser("~/.local/bin")
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            try:
                os.execve(cswap, [cswap, "login"] + ([str(target)] if target else []), env)
            finally:
                os._exit(127)
        threading.Thread(target=self._pump, daemon=True).start()

    def text(self):
        return scrub(self.buf.decode("utf-8", "replace"), self.code)

    def _pump(self):
        while True:
            try:
                ready, __, __ = select.select([self.fd], [], [], 1.0)
            except (OSError, ValueError):
                break
            if ready:
                try:
                    chunk = os.read(self.fd, 4096)
                except OSError:
                    chunk = b""
                if not chunk:
                    break
                self.buf = (self.buf + chunk)[-65536:]
                if not self.url:
                    raw = self.buf.decode("utf-8", "replace")
                    m = AUTH_URL.search(raw)
                    if m and "Paste code" in raw:  # l'invite est là : le lien est entier
                        self.url = m.group(0)
                        self.state = "waiting_code"
            if self.state in ("starting", "waiting_code") and time.time() - self.started > 900:
                self.cancel()
        try:
            __, status = os.waitpid(self.pid, 0)
            code = os.waitstatus_to_exitcode(status)
        except (OSError, ChildProcessError, ValueError):
            code = 1
        try:
            os.close(self.fd)
        except OSError:
            pass
        self._finish(code)

    def _finish(self, code):
        forget_accounts()
        if self.state == "cancelled":
            return
        if code == 0 and self.target:
            # « cswap login N » : la connexion enregistrée du compte N est remplacée. Si c'est le compte
            # actif, claude-swap récrit aussi la connexion que Claude Code utilise.
            out = self.text()
            self.message = _("Login of account %d (%s) renewed.") % (self.target, self.label)
            if "now uses the new login" in out:
                self.message += _(" Claude Code is using the new login.")
            elif "Updated credentials" not in out:
                self.message = _("Login finished for account %d (%s).") % (self.target, self.label)
            self.state = "done"
            notice("ok", self.message)
        elif code == 0:
            after = acc.accounts().get("accounts") or []
            new = [a for a in after if a["number"] not in self.before]
            if new:
                number = new[0]["number"]
                if self.alias:
                    acc.run([self.cswap, "alias", str(number), self.alias], timeout=30)
                self.message = _("Account %d added%s. The active account has not changed.") % (
                    number, (_(" under the name ") + self.alias) if self.alias else "")
            else:
                self.message = _("Login successful. This account was already registered: its login is renewed.")
            self.state = "done"
            notice("ok", self.message)
        else:
            lines = [ln.strip() for ln in self.text().splitlines() if ln.strip()]
            keep = [ln for ln in lines if ln.startswith("Couldn't") or ln.startswith("Error")]
            detail = " ".join(keep[-2:]) if keep else (lines[-1] if lines else _("no detail"))
            if "You signed in as" in self.text():
                # Le navigateur a connecté un autre compte que celui attendu : claude-swap ne stocke rien.
                self.message = _("You signed in with a different account than %s. Nothing was changed. Try again by opening "
                                 "the link in a private browsing window.") % (self.label or _("the expected one"))
            else:
                self.message = _("The login did not complete, nothing was changed. Message from Claude Code: ") + detail[:400]
            self.state = "failed"
        forget_accounts()

    def submit(self, code):
        self.code = code
        self.state = "finishing"
        os.write(self.fd, code.encode("ascii") + b"\r")

    def cancel(self):
        if self.state in ("done", "failed", "cancelled"):
            return
        self.state = "cancelled"
        try:
            os.write(self.fd, b"\x03")
        except OSError:
            pass

        def reap():
            time.sleep(3)
            try:
                os.kill(self.pid, signal.SIGTERM)
            except OSError:
                pass
        threading.Thread(target=reap, daemon=True).start()

    def wait(self, states, seconds):
        end = time.time() + seconds
        while time.time() < end and self.state not in states:
            time.sleep(0.2)
        return self.state


# ---------------------------------------------------------------------------
# Sessions et fils de discussion
# ---------------------------------------------------------------------------
_SESS = {"t": 0.0, "data": []}
_SESS_LOCK = threading.Lock()
_THREADS = {}  # chemin de conversation -> ThreadReader (sa lecture, tenue à jour)
_THREADS_LOCK = threading.Lock()
_SEND_LOCK = threading.Lock()
CLAUDE_HOME = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")


def tool_env():
    env = dict(os.environ)
    env["PATH"] = env.get("PATH", "") + os.pathsep + os.path.expanduser("~/.local/bin")
    return env


def claude(args, cwd=None, timeout=60):
    try:
        r = subprocess.run(["claude"] + args, capture_output=True, timeout=timeout, cwd=cwd, env=tool_env())
        return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        return 124, _("timed out")
    except OSError as exc:
        return 127, str(exc)


SHOWN_AGE = 15  # secondes : l'âge d'une liste des sessions encore assez fraîche pour ce que toutes les pages montrent


def sessions(force=False, wait=True):
    """Toutes les sessions Claude Code de ce Mac (gardées 3 secondes).

    Une page n'attend jamais la commande qui les liste, ni même le démarrage d'un fil d'exécution : passé
    3 secondes, elle reçoit la liste déjà connue et demande une relecture au fil qui s'en occupe en permanence
    (sessions_worker). Quand les sessions travaillent, cette commande met parfois dix secondes, et sur une
    machine chargée démarrer un fil en pleine requête en a déjà fait attendre une cinq. Seules attendent la
    commande : les actions (force), la toute première lecture, et une liste de plus d'une minute. wait=False : jamais,
    pour ce que toutes les pages montrent et relisent toutes les cinq secondes : elles se contentent d'une liste de 15
    secondes, et gardent la dernière bonne quand la commande échoue (rien ne doit alors sembler réglé, ni revenir)."""
    with _SESS_LOCK:
        age = time.time() - _SESS["t"]
        if not force and (_SESS["t"] and age < 60 or not wait):
            if age >= (3 if wait else SHOWN_AGE) and not _SESS.get("reading"):
                _SESS_WANT.set()  # une lecture déjà en route suffit : la redemander en lançait une seconde pour rien
            if not wait and _SESS.get("lost") and time.time() - _SESS["lost"] < 600:
                return _SESS.get("good") or []
            return _SESS["data"]
    return read_sessions()


_SESS_WANT = threading.Event()
SESSIONS_KEPT = os.path.join(FRONT, "sessions.json")


def sessions_recall():
    """Au démarrage du front : la dernière liste connue est reprise si elle a moins de dix minutes, puis relue
    aussitôt par le fil qui s'en occupe."""
    try:
        if time.time() - os.stat(SESSIONS_KEPT).st_mtime < 600:
            kept = read_json(SESSIONS_KEPT)
            if isinstance(kept, list):
                with _SESS_LOCK:
                    _SESS["data"], _SESS["good"], _SESS["t"] = kept, kept, time.time() - SHOWN_AGE
    except OSError:
        pass
    _SESS_WANT.set()


def sessions_worker():
    """Relit la liste des sessions quand une page l'a demandé, une lecture à la fois."""
    while True:
        _SESS_WANT.wait()
        _SESS_WANT.clear()
        try:
            read_sessions()
        except Exception:  # la liste connue reste servie ; la prochaine demande réessaiera
            pass
        time.sleep(1)


def read_sessions():
    began = time.time()
    with _SESS_LOCK:
        _SESS["reading"] = True
    try:
        rc, out = claude(["agents", "--json", "--all"], timeout=30)
        if time.time() - began > 3:  # trace dans le journal du front : c'est la seule commande qu'une page peut attendre
            print(_("slow session list: %.1f s (claude agents)") % (time.time() - began), file=sys.stderr, flush=True)
        start = out.find("[")
        try:
            data = json.loads(out[start:]) if start >= 0 else []
        except ValueError:
            data = []
        with _SESS_LOCK:
            _SESS["data"], _SESS["t"] = data, time.time()
            # lost : depuis quand la commande échoue (machine chargée, délai dépassé), 0 si elle répond. La liste est alors
            # vide, et doit le rester : sur une liste périmée, on arrêterait une session au travail pour lui écrire.
            _SESS["lost"] = (_SESS.get("lost") or _SESS["t"]) if rc and not data else 0
            good = not _SESS["lost"]
            if good:  # from : l'instant où cette liste a été demandée ; un échec ne la rajeunit pas
                _SESS["good"], _SESS["from"] = data, began
        try:  # gardée sur le disque : après un redémarrage du front, la première page n'attend pas la commande
            tmp = SESSIONS_KEPT + ".tmp"
            if good:
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(data, f)
                os.replace(tmp, SESSIONS_KEPT)
        except OSError:
            pass
        return data
    finally:
        with _SESS_LOCK:
            _SESS["reading"] = False


def find_session(root, name, force=False, wait=True):
    """La session la plus récente de ce nom dans ce projet, ou None."""
    real = os.path.realpath(root)
    best = None
    for s in sessions(force, wait):
        if not isinstance(s, dict) or s.get("name") != name:
            continue
        cwd = os.path.realpath(s.get("cwd") or "")
        if not (cwd == real or cwd.startswith(real + os.sep)):
            continue
        if best is None or (s.get("startedAt") or 0) > (best.get("startedAt") or 0):
            best = s
    return best


def activity_of(s):
    """none, terminal, blocked, busy, idle (ouverte, au repos) ou asleep (processus arrêté)."""
    if s is None:
        return "none"
    if s.get("kind") != "background":
        return "terminal"
    if s.get("state") == "blocked":
        return "blocked"
    if s.get("status") == "busy" and not waits_on_command(s):
        return "busy"
    return "idle" if s.get("pid") else "asleep"


def session_file(s):
    """Ce que le processus de cette session dit de lui-même en ce moment (~/.claude/sessions/<pid>.json), ou {}."""
    pid = (s or {}).get("pid")
    data = read_json(os.path.join(CLAUDE_HOME, "sessions", "%d.json" % pid)) if isinstance(pid, int) else None
    return data if isinstance(data, dict) and data.get("sessionId") and data["sessionId"] == s.get("sessionId") else {}


def waits_on_command(s):
    """Vrai si le tour de cette session est fini et qu'il ne lui reste que des commandes lancées en fond (une boucle qui
    attend une CI, par exemple). « claude agents » la dit « busy » tant qu'elles tournent, son propre fichier « shell ».

    On peut alors lui écrire : ces commandes survivent à l'arrêt de la session, qui les retrouve en reprenant et apprend
    leur fin. Un agent ou une surveillance lancés en fond seraient coupés, eux : on attend qu'ils aient fini. Un fichier
    absent ou en cours d'écriture ne dit rien : elle est tenue pour occupée, le passage suivant relira."""
    if not s or s.get("status") != "busy" or session_file(s).get("status") != "shell":
        return False
    flight = job_state(s).get("inFlight")
    kinds = flight.get("kinds") if isinstance(flight, dict) else None
    return isinstance(kinds, list) and all(k == "local_bash" for k in kinds)


def conversation_path(session_id):
    if not session_id:
        return None
    known = _CONV.get(session_id)
    if known and os.path.exists(known):
        return known  # chercher dans tous les dossiers de projets prend des secondes quand le Mac est chargé
    files = glob.glob(os.path.join(CLAUDE_HOME, "projects", "*", session_id + ".jsonl"))
    if files:
        if len(_CONV) > 400:
            _CONV.clear()
        _CONV[session_id] = files[0]
    return files[0] if files else None


_CONV = {}  # identifiant de session -> fichier de sa conversation


def tool_label(block):
    i = block.get("input") or {}
    name = block.get("name") or _("tool")
    if name == "SendMessage":
        return _("Message to %s: %s") % (i.get("to") or "?", " ".join(str(i.get("message") or "").split())[:160])
    arg = i.get("command") or i.get("file_path") or i.get("pattern") or i.get("name") or i.get("cron") or i.get("skill") or ""
    return ("%s %s" % (name, " ".join(str(arg).split())[-110:])).strip()


# Une commande « / » tapée s'écrit dans la conversation en balises (<command-name>/compact</command-name>, ses
# arguments dans <command-args>) ; ce qu'elle affiche, dans <local-command-stdout>, avec les couleurs du terminal.
COMMAND_SAID = re.compile(r"<command-name>\s*/?([^<\s]+)\s*</command-name>")
COMMAND_ARGS = re.compile(r"<command-args>(.*?)</command-args>", re.S)
COMMAND_OUT = re.compile(r"<local-command-(stdout|stderr)>(.*?)</local-command-\1>", re.S)
ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
COMMAND_OUT_MAX = 6000  # au-delà, la sortie d'une commande est coupée : le fil n'est pas un terminal
COMPACTED = N_("Conversation summarized by Claude Code to make room.")


def classify(text):
    """Un message entrant : (rôle, expéditeur, texte) ou None s'il n'est pas à montrer. Rôle out : ce qu'une
    commande « / » a affiché."""
    text = text.strip()
    if not text:
        return None
    if text.startswith("Another Claude session sent a message"):
        who = re.search(r'from-name="([^"]*)"', text)
        body = re.search(r"<cross-session-message[^>]*>(.*?)(?:</cross-session-message>|$)", text, flags=re.S)
        return "peer", (who.group(1) if who else _("another session")), (body.group(1).strip() if body else text)
    if "<task-notification>" in text:
        summary = re.search(r"<summary>(.*?)</summary>", text, flags=re.S)
        return "sys", "", _("Background task: ") + " ".join((summary.group(1) if summary else _("finished")).split())[:160]
    if text.startswith("[Cross-session idle notice]"):
        who = re.search(r'"([^"]+)"', text)
        return "sys", "", _("%s has finished its turn.") % (who.group(1) if who else _("A session"))
    if text.startswith("[Cross-session delivery notice]") or text.startswith("<system-reminder>") or text.startswith("Caveat:"):
        return None
    if text.startswith("<command-name>") or text.startswith("<command-message>"):
        # Une commande « / » que tu as tapée : montrée comme tu l'as écrite, « /nom arguments ».
        name = COMMAND_SAID.search(text)
        if not name:
            return None
        args = COMMAND_ARGS.search(text)
        return "me", "", ("/%s %s" % (name.group(1), args.group(1).strip() if args else "")).strip()
    if text.startswith("<local-command"):
        # Ce qu'une commande a affiché, sans les couleurs du terminal ; rien si elle n'a rien affiché.
        found = COMMAND_OUT.search(text)
        body = ANSI.sub("", found.group(2)).strip() if found else ""
        if body == "(no content)":  # ce que Claude Code écrit pour une commande qui n'affiche rien
            body = ""
        if len(body) > COMMAND_OUT_MAX:
            body = body[:COMMAND_OUT_MAX].rstrip() + "\n…"
        return ("out", "", body) if body else None
    if text.startswith(("Ton nom de session est ", "Your session name is ")):  # i18n-ok : début du message de lancement, en français et en anglais
        return "sys", "", _("Started by the coordinator for its task.")
    if text.startswith(EVENT_MARK):
        words = []
        for line in text.splitlines():
            if line.strip().startswith("{"):
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                ev = str(d.get("event") or "")
                if ev != "push":
                    words.append(("%s, %s" % (d["child"], EVENT_WORDS.get(ev, ev))) if d.get("child") else EVENT_WORDS.get(ev, ev))
        return "sys", "", (_("Update: ") + _("; ").join(words))[:220] if words else _("Update: events handed over.")
    return "me", "", text


class TailReader:
    """La lecture d'un fichier de lignes JSON que Claude Code allonge (une conversation), tenue à jour au fil de l'eau :
    on ne lit que ce qui s'y est ajouté depuis le passage précédent. Relire tout le fichier (quinze mégaoctets pour un
    coordinateur) à chaque passage d'une page qui se met à jour chaque seconde prenait des secondes sur un Mac chargé,
    jusqu'à plusieurs minutes quand les pages s'empilaient. Les classes filles disent quoi retenir de chaque ligne."""

    HEAD = 512  # premiers octets retenus : s'ils changent, le fichier a été réécrit, et on le relit depuis le début
    TAIL = 200
    # Une conversation peut dépasser le gigaoctet (des captures d'écran y sont gardées) : elle se lit ligne à ligne, jamais
    # d'un bloc, et ce qui est lu est acquis au fur et à mesure.

    def __init__(self):
        self.lock = threading.Lock()  # une lecture à la fois ; deux pages sur le même fil se partagent son résultat
        self.sig = None
        self.reset()

    def reset(self):
        self.ino, self.head, self.offset = None, b"", 0
        self.tail = b""  # la fin de la dernière ligne lue : changée, des lignes ont été retirées puis d'autres écrites

    def line(self, o):
        pass

    def finish(self):
        pass

    def refresh(self, path):
        """Lit ce qui s'est ajouté au fichier depuis la dernière fois ; renvoie la signature de ce qui a été lu. Le fichier
        n'est mesuré qu'une fois son tour venu : mesuré avant d'attendre, il paraissait plus court que ce qu'une autre page
        venait d'en lire, donc réécrit, et chaque page en attente le relisait en entier."""
        with self.lock:
            try:
                st = os.stat(path)
                if self.sig != "%d-%d" % (st.st_mtime_ns, st.st_size):
                    self.sig = self.update(path)
            except OSError:
                pass  # fichier déplacé entre-temps : on garde la lecture précédente, le passage suivant réessaiera
            return self.sig or "0"

    def update(self, path):
        with open(path, "rb") as fh:
            st = os.fstat(fh.fileno())
            if self.offset and not self.follows(fh, st):
                self.reset()
            if not self.offset:
                fh.seek(0)
                self.ino, self.head = st.st_ino, fh.read(self.HEAD)
            fh.seek(self.offset)
            for raw in fh:
                if not raw.endswith(b"\n"):
                    break  # une dernière ligne pas encore finie sera lue au passage suivant
                self.offset += len(raw)
                self.tail = raw[-self.TAIL:]
                if not raw.strip():
                    continue
                try:
                    o = json.loads(raw.decode("utf-8", "replace"))
                except ValueError:
                    continue
                if isinstance(o, dict):
                    try:
                        self.line(o)
                    except Exception:  # une ligne d'une forme inattendue : la sauter vaut mieux que perdre toute la page
                        traceback.print_exc()
        self.finish()
        return "%d-%d" % (st.st_mtime_ns, st.st_size)

    def follows(self, fh, st):
        """Vrai si le fichier continue celui qui a été lu : le même, pas plus court, même début, même dernière ligne lue."""
        if st.st_ino != self.ino or st.st_size < self.offset or fh.read(len(self.head)) != self.head:
            return False
        fh.seek(self.offset - len(self.tail))
        return fh.read(len(self.tail)) == self.tail


def reader_of(cache, path, make, most):
    """La lecture gardée pour ce fichier, ou une neuve. Au-delà de most, la moins récemment demandée est oubliée : les
    oublier toutes faisait relire en entier les plus longues, qui servent à chaque page. À appeler sous le verrou de cache."""
    reader = cache.pop(path, None) or make()
    cache[path] = reader  # remise en dernier : la première du dictionnaire est la plus ancienne
    for old in [p for p, r in cache.items() if r is not reader and not r.lock.locked()][:max(0, len(cache) - most)]:
        del cache[old]  # une lecture en cours, la première d'une longue conversation, n'est jamais oubliée
    return reader


INTERRUPTED = "[Request interrupted by user"  # la ligne que Claude Code écrit quand on coupe un tour


class ThreadReader(TailReader):
    """La conversation d'une session : les éléments de son fil, ses tâches, et ce qu'elle fait en ce moment."""

    def __init__(self):
        self.view = []
        super().__init__()

    def reset(self):
        super().reset()
        self.items, self.tools, self.began = [], [], 0  # began : l'heure de la première action du groupe en cours
        self.tasks, self.creating = {}, {}  # les tâches que la session s'est données : identifiant -> {text, state}
        self.asked = []  # l'heure de chaque message que tu lui as écrit
        self.ends = []  # l'heure de la fin de chacun de ses tours
        self.taken = 0  # l'heure du dernier message qui l'a mise au travail (une commande « / » de Claude Code n'en est pas un)
        # Ce qu'elle fait : les outils lancés dont le résultat n'est pas encore revenu (identifiant -> libellé), et
        # l'heure du dernier message reçu, qui ouvre son tour ; ended : l'heure où son tour s'est terminé (elle a
        # répondu, et n'a plus rien en route dans la conversation), 0 tant qu'il dure.
        self.running, self.turn_at, self.ended = {}, 0, 0

    def finish(self):
        # Les actions du groupe en cours sont montrées sans le fermer : la suite du fichier peut encore y ajouter.
        self.view = self.items + ([{"role": "act", "tools": list(self.tools), "at": self.began}] if self.tools else [])

    def flush_tools(self):
        if self.tools:
            self.items.append({"role": "act", "tools": list(self.tools), "at": self.began})
            del self.tools[:]

    def task_tool(self, block):
        """TaskCreate, TaskUpdate (Claude Code récent) ou TodoWrite (plus ancien) : tient la liste des tâches à jour."""
        tasks = self.tasks
        name, i = block.get("name"), block.get("input") or {}
        if name == "TaskCreate":
            if tasks and all(t["state"] == "fait" for t in tasks.values()):
                tasks.clear()  # tout était fini : une nouvelle création ouvre un nouveau plan
            self.creating[block.get("id")] = " ".join(str(i.get("subject") or i.get("description") or "").split())[:200]
        elif name == "TaskUpdate":
            key, status = str(i.get("taskId") or ""), i.get("status")
            if status == "deleted":
                tasks.pop(key, None)
            elif key in tasks:
                tasks[key]["state"] = TASK_STATES.get(status, tasks[key]["state"])
                if i.get("subject"):
                    tasks[key]["text"] = " ".join(str(i["subject"]).split())[:200]
        elif name == "TodoWrite" and isinstance(i.get("todos"), list):
            tasks.clear()
            for n, t in enumerate(i["todos"]):
                if isinstance(t, dict) and t.get("content"):
                    tasks[str(n)] = {"text": " ".join(str(t["content"]).split())[:200],
                                     "state": TASK_STATES.get(t.get("status"), "attente")}  # i18n-ok : identifiant (état rendu à la page)  # i18n-ok : identifiant (état rendu à la page)

    def line(self, o):
        if o.get("isSidechain") or o.get("isMeta"):
            return
        m = o.get("message") or {}
        content = m.get("content") if isinstance(m, dict) else None
        kind = o.get("type")
        if kind in ("user", "api-request") or (kind == "assistant" and m.get("stop_reason") != "end_turn"):
            self.ended = 0
        elif (kind == "assistant" or (kind == "system" and o.get("subtype") == "turn_duration")) and not self.ended:
            self.ended = stamp_seconds(o.get("timestamp")) or time.time()
            self.ends.append(self.ended)
        if kind == "assistant" and isinstance(content, list):
            for block in content:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "text" and (block.get("text") or "").strip():
                    self.flush_tools()
                    self.items.append({"role": "ai", "text": block["text"].strip(), "at": stamp_seconds(o.get("timestamp"))})
                elif block.get("type") == "tool_use":
                    if not self.tools:
                        self.began = stamp_seconds(o.get("timestamp"))
                    self.tools.append(tool_label(block))
                    self.task_tool(block)
                    if block.get("id"):
                        self.running[block["id"]] = self.tools[-1]
        elif o.get("type") == "user":
            tasks, creating = self.tasks, self.creating
            if isinstance(content, list):  # un outil a rendu son résultat : il ne tourne plus
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_result":
                        self.running.pop(block.get("tool_use_id"), None)
            if creating and isinstance(content, list):  # le résultat d'une création donne l'identifiant de la tâche
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_result" and block.get("tool_use_id") in creating:
                        made = ((o.get("toolUseResult") or {}).get("task") or {}) if isinstance(o.get("toolUseResult"), dict) else {}
                        found = re.search(r"#(\d+)", json.dumps(block.get("content"), ensure_ascii=False))
                        key = str(made.get("id") or (found.group(1) if found else len(tasks) + 1))
                        tasks[key] = {"text": creating.pop(block["tool_use_id"]) or str(made.get("subject") or _("Task %s") % key),
                                      "state": "attente"}  # i18n-ok : identifiant (état rendu à la page)
            if isinstance(content, str):
                texts = [content]
            elif isinstance(content, list):
                texts = [b.get("text") or "" for b in content if isinstance(b, dict) and b.get("type") == "text"]
            else:
                texts = []
            if o.get("isCompactSummary"):  # le résumé que Claude Code écrit en compactant : une ligne, pas ton message
                self.said(o, None)
            else:
                for text in texts:
                    self.said(o, text)
        elif kind == "system" and o.get("subtype") == "local_command" and isinstance(o.get("content"), str):
            self.said(o, o["content"])  # une commande « / » lancée en arrière-plan, ou ce qu'elle a affiché

    def said(self, o, text):
        """Range dans le fil un message entrant qui est à montrer ; text None : le résumé d'une compaction."""
        got = ("sys", "", _(COMPACTED)) if text is None else classify(text) # i18n-ok : COMPACTED vient de N_()
        if got:
            self.flush_tools()
            self.items.append({"role": got[0], "who": got[1], "text": got[2], "at": stamp_seconds(o.get("timestamp"))})
            local = (text or "").lstrip().startswith(("<command-name>", INTERRUPTED))
            if (text or "").lstrip().startswith(INTERRUPTED):  # tu as coupé son tour : il est fini
                self.ends.append(stamp_seconds(o.get("timestamp")) or time.time())
            if got[0] == "me" and not local:
                # une commande de Claude Code (/context, /compact…) n'est pas une consigne ; un skill tapé en est une
                self.asked.append(stamp_seconds(o.get("timestamp")))
            if text is not None and got[0] != "out" and not local:
                self.taken = stamp_seconds(o.get("timestamp")) or self.taken
            self.turn_at, self.running = stamp_seconds(o.get("timestamp")) or self.turn_at, {}


def thread_reader(path):
    """(lecture à jour de la conversation, signature du fichier) ; (None, "0") si elle n'existe pas."""
    if not path or not os.path.exists(path):
        return None, "0"
    with _THREADS_LOCK:
        reader = reader_of(_THREADS, path, ThreadReader, 40)
    return reader, reader.refresh(path)


def thread_items(path):
    """Les éléments d'un fil, lus dans la conversation enregistrée : (éléments, signature du fichier)."""
    reader, sig = thread_reader(path)
    return (reader.view, sig) if reader else ([], "0")


# ---------------------------------------------------------------------------
# Ce que fait une session en ce moment, et les agents qu'elle a lancés
# ---------------------------------------------------------------------------
# Claude Code tient pour chaque session en arrière-plan un état (~/.claude/jobs/<id>/state.json) : ce qu'elle fait,
# en une phrase (detail), son rythme (tempo : active, ou idle quand elle attend), ses tâches en cours (inFlight), et
# tout ce qu'elle a lancé (fan) : les agents de ses workflows (libellé « catégorie:nom », groupe = phase), ses
# commandes de fond et ses surveillances, avec leur départ et leur fin. C'est ce que montre sa vue des agents. Le
# modèle et l'effort de chaque agent sont dans sa propre conversation, à côté de celle de la session.
JOB_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")  # un nom de dossier sûr
FAN_KINDS = {"workflow": "agent", "agent": "agent", "subagent": "agent", "shell": "commande", "monitor": "surveillance"}  # i18n-ok : identifiants (genres lus par la page)
AGENTS_SHOWN = 40  # au-delà, les plus anciens déjà finis ne sont plus montrés


def job_state(s):
    """L'état que Claude Code tient pour cette session en arrière-plan, ou {}."""
    jid = str((s or {}).get("id") or "")
    if not JOB_ID.match(jid):
        return {}
    data = read_json(os.path.join(CLAUDE_HOME, "jobs", jid, "state.json"))
    if not isinstance(data, dict) or (data.get("sessionId") and data.get("sessionId") != (s or {}).get("sessionId")):
        return {}
    return data


class AgentReader(TailReader):
    """La conversation d'un agent lancé par une session : son modèle, son effort, ses outils."""

    def reset(self):
        super().reset()
        self.model, self.effort, self.tools, self.last_tool = "", "", 0, ""

    def line(self, o):
        if o.get("type") != "assistant":
            return
        m = o.get("message") if isinstance(o.get("message"), dict) else {}
        self.model = str(o.get("requestedModel") or m.get("model") or self.model)
        self.effort = str(o.get("effort") or o.get("perTurnEffort") or self.effort)
        for block in m.get("content") or []:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                self.tools += 1
                self.last_tool = tool_label(block)


_AGENT_READERS = {}  # chemin de la conversation d'un agent -> AgentReader
_AGENT_PATHS = {}  # (dossier de la session, identifiant d'agent) -> chemin de sa conversation
_AGENT_LOCK = threading.Lock()


def agent_reader(base, agent_id):
    """La lecture à jour de la conversation d'un agent (dans base/subagents/), ou None si elle n'existe pas."""
    if not JOB_ID.match(agent_id or ""):
        return None
    key = (base, agent_id)
    with _AGENT_LOCK:
        path = _AGENT_PATHS.get(key)
    if path is None:  # celle d'un workflow, ou celle d'un agent lancé seul ; retenue une fois trouvée
        found = (glob.glob(os.path.join(base, "subagents", "workflows", "*", "agent-%s.jsonl" % agent_id))
                 or glob.glob(os.path.join(base, "subagents", "agent-%s.jsonl" % agent_id)))
        if not found:
            return None  # l'agent vient de démarrer : sa conversation arrive
        path = found[0]
        with _AGENT_LOCK:
            if len(_AGENT_PATHS) > 2000:
                _AGENT_PATHS.clear()
            _AGENT_PATHS[key] = path
    if not os.path.exists(path):
        return None
    with _AGENT_LOCK:
        reader = reader_of(_AGENT_READERS, path, AgentReader, 300)
    reader.refresh(path)
    return reader


def model_label(model):
    """« claude-opus-5-5 » -> « Opus 5.5 » ; « sonnet » -> « Sonnet »."""
    m = re.match(r"^claude-([a-z]+)-(\d+)-(\d+)", str(model or ""))
    if m:
        return "%s %s.%s" % (m.group(1).capitalize(), m.group(2), m.group(3))
    return str(model or "").capitalize()


def workflow_phase_label(title):
    """Le titre d'une phase du workflow ship-task dans la langue d'Helie. Un titre inconnu (autre workflow, ancien
    nom français déjà sur le disque) reste tel quel."""
    return {"Exploration": p_("workflow phase", "Exploration"), "Plan": p_("workflow phase", "Plan"),
            "Edits": p_("workflow phase", "Edits"), "Checks": p_("workflow phase", "Checks"),
            "Review": p_("workflow phase", "Review")}.get(title, title)


def agent_label(label):
    """Le libellé d'un agent de ship-task (« explore », « edit 1.2 », « exact 1.2.1 », « tests 1 », « review 1 »)
    dans la langue d'Helie, son numéro gardé. Un autre libellé (ancien nom français) reste tel quel."""
    m = re.match(r"(explore|plan|edit|exact|tests|review)( [\d.]+)?$", label)
    if not m:
        return label
    word = {"explore": p_("agent label", "explore"), "plan": p_("agent label", "plan"), "edit": p_("agent label", "edit"),
            "exact": p_("agent label", "exact"), "tests": p_("agent label", "tests"),
            "review": p_("agent label", "review")}[m.group(1)]
    return word + (m.group(2) or "")


def agents_view(conv, job):
    """Ce que la session a lancé (fan), pour sa vue des agents : [{id, kind, label, group, state, start, end, model,
    effort, tools, last}], ce qui tourne d'abord. state : cours, fait, echec, ou arrete (la session a fini sans que
    Claude Code ait noté la fin). Les tâches de son plan (kind todo) n'y sont pas : le plan les montre déjà."""
    fan = [f for f in job.get("fan") or [] if isinstance(f, dict) and f.get("id") and f.get("kind") != "todo"]
    if not fan:
        return []
    over = job.get("state") not in ("working", "blocked")
    base = conv[:-len(".jsonl")] if conv and conv.endswith(".jsonl") else ""
    rows = []
    for f in fan:
        kind = str(f.get("kind") or "")
        start = (f.get("startedAt") or 0) / 1000.0
        end = (f.get("doneAt") or 0) / 1000.0
        state = "echec" if f.get("failed") else "fait" if end else "arrete" if over else "cours"
        rows.append({"id": str(f["id"]), "kind": FAN_KINDS.get(kind, kind or "tâche"), "label": agent_label(str(f.get("label") or kind)),  # i18n-ok : identifiant (genre « tâche » lu par la page)
                     "group": workflow_phase_label(str(f.get("group") or "")), "state": state,
                     "start": start, "end": end, "model": "", "effort": "", "tools": 0, "last": ""})
    rows.sort(key=lambda r: (r["state"] != "cours", -(r["end"] or r["start"])))
    rows = rows[:AGENTS_SHOWN]
    for r in rows:
        if r["kind"] == "agent" and base:
            reader = agent_reader(base, r["id"])
            if reader:
                with reader.lock:
                    r.update(model=model_label(reader.model), effort=reader.effort, tools=reader.tools, last=reader.last_tool)
    return rows


def live_sig(work, agents):
    """Une empreinte courte de l'indicateur et des agents : la page se redessine quand elle change."""
    raw = json.dumps([work, [(a["id"], a["state"], a["tools"], a["model"], a["effort"]) for a in agents]], sort_keys=True)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8] + "-"


def work_view(act, reader, job):
    """Ce que la session fait en ce moment, pour l'indicateur sous le fil (comme la ligne animée de Claude Code) :
    {kind: pense | outil | attend, verb, since, detail}, ou None si elle ne travaille pas."""
    if act != "busy":
        return None
    flight = job.get("inFlight") if isinstance(job.get("inFlight"), dict) else {}
    waiting = int(flight.get("tasks") or 0) if str(flight.get("tasks") or "0").isdigit() else 0
    running = []
    if reader:
        with reader.lock:
            running = list(reader.running.values())
    ended = reader.ended if reader else 0
    since = (reader.turn_at if reader else 0) or 0
    if running:
        kind, verb = "outil", running[-1]  # i18n-ok : identifiant (genre lu par la page)
    elif ended or (job.get("tempo") == "idle" and waiting):
        # son tour est fini : elle attend ce qu'elle a lancé en fond (un workflow, une commande), ou la suite
        kind, since = "attend", ended or since  # i18n-ok : identifiant (genre lu par la page)
        verb = (_("Waiting for its background task") if waiting == 1 else _("Waiting for its %d background tasks") % waiting if waiting
                else _("Waiting"))
    else:
        kind, verb = "pense", _("Thinking…")  # i18n-ok : identifiant (genre lu par la page)
    detail = " ".join(str(job.get("detail") or "").split())[:240]
    return {"kind": kind, "verb": verb, "since": since, "detail": detail}


QUIET_MAX = 60  # au-delà, une réponse n'est plus une formule : elle se lit


def fold_quiet(items):
    """Replie les passages qui se répètent. Un coordinateur qui vérifie son projet tous les quarts d'heure répond
    vingt fois « Rien de nouveau. », chaque fois précédé de la même action : au lieu de quarante lignes, le fil
    montre un seul élément {role: calm, text, at, last, passes: [{at, tools}]}, que la page laisse dérouler.
    Un passage est une réponse d'une ligne, avec les actions qui la précèdent ; il en faut au moins deux de suite,
    à la même réponse, sans rien d'autre entre eux."""
    out, i, n = [], 0, len(items)

    def passage(k):
        acts = []
        while k < n and items[k].get("role") == "act":
            acts.append(items[k])
            k += 1
        if k < n and items[k].get("role") == "ai":
            raw = (items[k].get("text") or "").strip()
            if raw and len(raw) <= QUIET_MAX and "\n" not in raw:
                return acts, items[k], k + 1, " ".join(raw.lower().split()).rstrip(" .!…")
        return None

    while i < n:
        first = passage(i)
        if first:
            run, k = [first], first[2]
            while True:
                more = passage(k)
                if not more or more[3] != first[3]:
                    break
                run.append(more)
                k = more[2]
            if len(run) >= 2:
                out.append({"role": "calm", "text": first[1]["text"].strip(), "at": first[1].get("at") or 0,
                            "last": run[-1][1].get("at") or 0,
                            "passes": [{"at": r[1].get("at") or 0, "tools": [t for a in r[0] for t in a.get("tools") or []]}
                                       for r in run]})
                i = k
                continue
        out.append(items[i])
        i += 1
    return out


_STAMP = re.compile(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)")


def stamp_seconds(text):
    """« 2026-12-01T01:03:55.123Z » -> secondes ; 0 si ce n'est pas une date. Lue sans strptime : appelée pour
    chaque ligne d'une conversation, elle en faisait l'essentiel du temps de lecture."""
    m = _STAMP.match(str(text or ""))
    if not m:
        return 0
    y, mo, d, h, mi, s = (int(x) for x in m.groups())
    try:  # l'heure est donnée en temps universel : timegm la lit ainsi, été comme hiver
        if not (1 <= mo <= 12 and 1 <= d <= calendar.monthrange(y, mo)[1] and h <= 23 and mi <= 59 and s <= 61):
            return 0
        return float(calendar.timegm((y, mo, d, h, mi, s, 0, 0, 0)))
    except (ValueError, OverflowError):
        return 0


TASK_STATES = {"pending": "attente", "in_progress": "cours", "completed": "fait"}  # i18n-ok : identifiant (état rendu à la page)


def workflow_plan(path):
    """Le plan du dernier workflow lancé par une session : ses phases, dans l'ordre, avec leur état (fait, cours,
    attente). Lu dans le dossier de la session, que Claude Code tient à jour pendant l'exécution : le journal dit
    quelle phase a commencé, le fichier final dit qu'elle est finie. None si la session n'a lancé aucun workflow."""
    base = path[:-len(".jsonl")]
    journals = glob.glob(os.path.join(base, "subagents", "workflows", "*", "journal.jsonl"))
    if not journals:
        return None
    try:
        journal = max(journals, key=os.path.getmtime)
    except OSError:
        return None
    run = os.path.basename(os.path.dirname(journal))
    final = read_json(os.path.join(base, "workflows", run + ".json"))
    final = final if isinstance(final, dict) else None
    titles = [str(ph["title"]) for ph in (final or {}).get("phases") or [] if isinstance(ph, dict) and ph.get("title")]
    name = str((final or {}).get("workflowName") or "")
    if not titles:  # en cours d'exécution : les phases sont annoncées en tête du script
        for script in glob.glob(os.path.join(base, "workflows", "scripts", "*-%s.js" % run)):
            block = re.search(r"phases\s*:\s*\[(.*?)\]", read_text(script, 20000), flags=re.S)
            titles = [m[1] for m in re.findall(r"title\s*:\s*(['\"`])(.*?)\1", block.group(1))] if block else []
            name = name or os.path.basename(script)[:-len("-%s.js" % run)]
    order, open_agents = [], {}
    try:
        with open(journal, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if o.get("type") == "started" and o.get("phase"):
                    order.append(str(o["phase"]))
                    open_agents[o.get("agentId")] = str(o["phase"])
                elif o.get("type") == "result":
                    open_agents.pop(o.get("agentId"), None)
    except OSError:
        return None
    for ph in order:  # une phase lancée sans avoir été annoncée
        if ph not in titles:
            titles.append(ph)
    if not titles:
        return None
    if final is not None and final.get("status") == "completed":
        states = ["fait"] * len(titles)
    else:
        at = titles.index(order[-1]) if order else 0
        states = ["fait"] * at + ["cours"] + ["attente"] * (len(titles) - at - 1)  # i18n-ok : identifiant (état rendu à la page)
        if final is not None and not open_agents and at == len(titles) - 1:
            states[at] = "fait"
    return {"title": name, "steps": [{"text": workflow_phase_label(t), "state": st} for t, st in zip(titles, states)]}


# Clés : les groupes rangés dans overview.json (identifiants) ; états : identifiants lus par la page ; mots : affichés.
CHILD_STEP = {"Résolu": ("fait", ""), "En cours": ("cours", ""), "En cours de fusion": ("cours", N_("merge in progress")),  # i18n-ok : identifiants
              "En attente de toi": ("pause", N_("waiting for you")), "Prêt pour relecture": ("pause", N_("waiting for your review")),  # i18n-ok : identifiants
              "Attend une autre PR": ("pause", N_("waiting for another PR")),  # i18n-ok : identifiant
              "Chez le coordinateur": ("cours", N_("with the coordinator")),  # i18n-ok : identifiant
              "En pause": ("pause", N_("paused")), "Arrêté": ("pause", N_("stopped")), "Inactif": ("pause", N_("inactive")),  # i18n-ok : identifiants
              "Pas encore lancé": ("attente", "")}  # i18n-ok : identifiant


def children_plan(coord, asked):
    """Le plan du coordinateur quand il ne s'en est pas donné : les tâches d'enfants qu'il mène, une étape par
    tâche, dans l'ordre de leur lancement. Y entrent celles lancées depuis ta dernière consigne d'avant la plus
    ancienne tâche encore ouverte. Rien quand tout est résolu, ou quand le suivi du projet ne tourne plus (ses
    états seraient faux)."""
    data, age = overview_of(coord)
    if not data or age > 300:
        return None
    kids = [c for c in data.get("children") or [] if isinstance(c, dict) and c.get("name")]
    started = lambda c: (c.get("startedAt") or 0) / 1000.0
    waiting = [c for c in kids if c.get("group") != "Résolu"]  # i18n-ok : identifiant (groupe d'overview.json)
    if not waiting:
        return None
    first = min([started(c) for c in waiting if started(c)] or [time.time()])
    since = max([t for t in asked if t <= first] or [first - 1])
    wave = sorted([c for c in kids if not started(c) or started(c) >= since], key=lambda c: started(c) or 1e12)
    steps = []
    for c in wave:
        state, word = CHILD_STEP.get(c.get("group"), ("attente", ""))  # i18n-ok : identifiant (état rendu à la page)
        word = _(word) if word else ""  # i18n-ok : le mot vient de N_() (CHILD_STEP)
        if state == "cours" and not word and c.get("sessionId"):  # la phase de son workflow, lue en direct
            flow = workflow_plan(conversation_path(c["sessionId"]) or "")
            word = next((st["text"] for st in (flow or {}).get("steps") or [] if st["state"] == "cours"), "")
        steps.append({"text": "%s%s" % (c.get("title") or c["name"], " · " + word if word else ""), "state": state})
    return {"title": "", "steps": steps} if steps else None


STATED = {"a-faire": "attente", "en-cours": "cours", "fait": "fait"}  # i18n-ok : identifiants (états rangés par le hook du plan)


def stated_plan(coord, session_id, path):
    """Le plan que la session a donné avec l'outil « plan » : son hook l'a rangé dans <COORD_DIR>/plans/.
    L'étape en cours reçoit ce qu'elle attend (sa note) ou, à défaut, la phase du workflow qui tourne."""
    if not coord or not SESSION_ID.match(str(session_id or "")):
        return None
    data = read_json(os.path.join(coord, "plans", "%s.json" % session_id))
    rows = data.get("steps") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return None
    flow = workflow_plan(path) if path else None
    phase = next((st["text"] for st in (flow or {}).get("steps") or [] if st["state"] == "cours"), "")
    steps = []
    for row in rows:
        if not isinstance(row, dict) or row.get("etat") not in STATED or not row.get("texte"):
            continue
        word = str(row.get("note") or "") or (phase if row["etat"] == "en-cours" else "")
        steps.append({"text": "%s%s" % (row["texte"], " · " + word if word else ""), "state": STATED[row["etat"]]})
    return {"title": "", "steps": steps} if steps else None


def session_plan(path, act, coord=None, relayed=False, session_id=None, lead=True):
    """Le plan à garder sous un fil tant qu'il n'est pas fini : celui que la session a donné avec l'outil « plan »,
    sinon les tâches qu'elle s'est données avec les outils de Claude Code, sinon les phases de son workflow ;
    pour le coordinateur (lead), à défaut, les tâches d'enfants qu'il mène.
    None quand il n'y en a pas ou que tout est fait. Hors travail, l'étape en cours d'une session est marquée
    en pause, sauf si d'autres travaillent pour elle (relayed : un enfant du coordinateur est à l'œuvre)."""
    if not path or act in ("gone", "none"):
        return None
    reader, _sig = thread_reader(path)
    tasks, asked = [], []
    if reader:
        with reader.lock:
            tasks, asked = [dict(t) for t in reader.tasks.values()], [t for t in reader.asked if t]
    for plan in (stated_plan(coord, session_id, path), {"title": "", "steps": [dict(t) for t in tasks]} if tasks else None,
                 workflow_plan(path)):
        if plan and any(st["state"] != "fait" for st in plan["steps"]):
            if act != "busy" and not relayed:
                for st in plan["steps"]:
                    if st["state"] == "cours":
                        st["state"] = "pause"
            return plan
    return children_plan(coord, asked) if coord and lead else None


def last_words(path):
    """La dernière chose dite dans un fil, et quand."""
    items, _sig = thread_items(path)
    said = next((it["text"] for it in reversed(items) if it["role"] == "ai"), "")
    try:
        when = os.stat(path).st_mtime
    except (OSError, TypeError):
        when = None
    return " ".join(said.split())[:200], when


def project_config(root):
    out = {}
    try:
        with open(os.path.join(root, "coord", "config.env"), encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if "=" in line and not line.startswith("#"):
                    k, v = line.split("=", 1)
                    out[k] = v.strip().strip("'")
    except OSError:
        pass
    return out


# ---------------------------------------------------------------------------
# Réglages d'un projet : modèle, effort, ultracode
# ---------------------------------------------------------------------------
MODELS = ("fable", "opus", "sonnet", "haiku")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
MERGE_METHODS = ("squash", "merge", "rebase")  # comment le suivi fusionne une PR : la méthode est une règle du projet
PROMPT_MAX = 4000
# Consigne proposée par défaut aux enfants en mode ultracode, pour leurs workflows.
WORKFLOW_PROMPT = N_("Note: for your workflows, optimize tokens. Use opus xhigh when you need to check things and think "
                     "with a lot of intelligence, sonnet xhigh to apply very precise changes given by opus, and haiku "
                     "xhigh for quick exploration or ultra-precise tasks given by sonnet.")  # texte envoyé aux sessions : à traduire à l'usage, _(WORKFLOW_PROMPT)


def prompt_path(coord):
    return os.path.join(coord, "project", "WORKFLOW_PROMPT.md")


def default_settings():
    return {"coord_model": "opus", "coord_effort": "high", "child_model": "opus", "child_effort": "high",
            "ultracode": False, "max_children": 2, "prompt": _(WORKFLOW_PROMPT), "supported": True, "auto_merge": False}  # i18n-ok : WORKFLOW_PROMPT vient de N_()


def project_settings(root, coord):
    """Réglages actuels d'un projet : coord/config.env et la consigne de workflows."""
    cfg = project_config(root)
    s = default_settings()
    for key, name, allowed in (("coord_model", "COORD_MODEL", MODELS), ("child_model", "CHILD_MODEL", MODELS),
                               ("coord_effort", "COORD_EFFORT", EFFORTS), ("child_effort", "CHILD_EFFORT", EFFORTS)):
        if cfg.get(name) in allowed:
            s[key] = cfg[name]
    # Ancienne écriture : l'effort « ultracode » voulait dire effort très élevé, ultracode activé.
    if cfg.get("CHILD_EFFORT") == "ultracode":
        s["child_effort"] = "xhigh"
    s["ultracode"] = cfg.get("CHILD_ULTRACODE") == "on" or (cfg.get("CHILD_EFFORT") == "ultracode"
                                                             and "CHILD_ULTRACODE" not in cfg)
    try:
        s["max_children"] = min(8, max(1, int(cfg.get("MAX_CHILDREN") or 2)))
    except ValueError:
        pass
    try:
        with open(prompt_path(coord), encoding="utf-8") as f:
            s["prompt"] = f.read(PROMPT_MAX * 4).strip()[:PROMPT_MAX]
    except OSError:
        pass
    # Un projet installé avant ces réglages n'en tient pas compte tant qu'il n'est pas mis à jour.
    s["supported"] = os.path.isfile(os.path.join(root, "coord", "child-opts.sh"))
    s["auto_merge"] = cfg.get("AUTO_MERGE") == "on"
    s["merge_method"] = cfg.get("MERGE_METHOD") if cfg.get("MERGE_METHOD") in MERGE_METHODS else "squash"
    return s


def settings_from_form(form):
    """Réglages envoyés par un formulaire, une fois vérifiés : (réglages, erreur)."""
    def one(name):
        return (form.get(name) or [""])[0]
    s = {"coord_model": one("coord_modele"), "coord_effort": one("coord_effort"),
         "child_model": one("enfant_modele"), "child_effort": one("enfant_effort"),
         "ultracode": one("ultracode") == "on", "auto_merge": one("fusion") == "on",
         "merge_method": one("methode") or "squash"}
    if s["coord_model"] not in MODELS or s["child_model"] not in MODELS:
        return None, _("Unknown model.")
    if s["merge_method"] not in MERGE_METHODS:
        return None, _("Unknown merge method.")
    if s["coord_effort"] not in EFFORTS or s["child_effort"] not in EFFORTS:
        return None, _("Unknown effort level.")
    try:
        s["max_children"] = int(one("enfants"))
    except ValueError:
        return None, _("The number of children in parallel must be a number.")
    if not 1 <= s["max_children"] <= 8:
        return None, _("The number of children in parallel goes from 1 to 8.")
    text = one("consigne").replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(text) > PROMPT_MAX:
        return None, _("The workflow instruction is too long: %d characters at most.") % PROMPT_MAX
    s["prompt"] = text
    return s, ""


def save_settings(root, coord, s):
    """Écrit les réglages : les lignes concernées de coord/config.env, sans toucher aux autres, et la consigne."""
    want = {"COORD_MODEL": s["coord_model"], "COORD_EFFORT": s["coord_effort"],
            "CHILD_MODEL": s["child_model"], "CHILD_EFFORT": s["child_effort"],
            "CHILD_ULTRACODE": "on" if s["ultracode"] else "off", "MAX_CHILDREN": str(s["max_children"]),
            "AUTO_MERGE": "on" if s.get("auto_merge") else "off",
            "MERGE_METHOD": s.get("merge_method") if s.get("merge_method") in MERGE_METHODS else "squash"}
    path = os.path.join(root, "coord", "config.env")
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()
    out, seen = [], set()
    for line in lines:
        key = line.split("=", 1)[0]
        if key in want:
            if key not in seen:
                out.append("%s='%s'" % (key, want[key]))
                seen.add(key)
        else:
            out.append(line)
    out += ["%s='%s'" % (key, value) for key, value in want.items() if key not in seen]
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    os.replace(tmp, path)
    # La consigne est gardée même quand ultracode est coupé : le texte n'est pas perdu.
    os.makedirs(os.path.dirname(prompt_path(coord)), exist_ok=True)
    tmp = prompt_path(coord) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(s["prompt"] + ("\n" if s["prompt"] else ""))
    os.replace(tmp, prompt_path(coord))


def coordinator_state(root, coord):
    """Le coordinateur en cours a-t-il les réglages du projet ? {exists, busy, stale, launch}.

    Une session garde le modèle, l'effort et le mode de son lancement. start-coordinator.sh les note ;
    s'ils diffèrent des réglages du projet (ou s'ils sont inconnus), le front propose de le relancer.
    """
    s = coordinator_session(root)
    act = activity_of(s)
    if act in ("none", "terminal"):
        return {"exists": False, "busy": False, "stale": False, "launch": None}
    cfg = project_config(root)
    want = [cfg.get("COORD_MODEL") or "opus", cfg.get("COORD_EFFORT") or "high", cfg.get("COORD_PERMISSION_MODE") or ""]
    try:
        with open(os.path.join(coord, "COORDINATOR_LAUNCH"), encoding="utf-8") as f:
            launch = f.read().split()[:3]
    except OSError:
        launch = None
    # Relancé, il part dans une copie : la commande qu'il attend n'y serait plus, on le laisse la finir.
    return {"exists": True, "busy": act == "busy" or waits_on_command(s), "launch": launch,
            "stale": launch is None or len(launch) < 3 or launch != want}


def signed_out(out):
    """L'avertissement de start-coordinator.sh (session lancée, mais Claude Code sans compte), à ajouter au message."""
    said = _("Claude Code does not seem to be signed in: open claude in a terminal and sign in.")
    return " " + said if said in out else ""


def relaunch_coordinator(root):
    rc, out = run_script(["bash", os.path.join(root, "coord", "start-coordinator.sh"), "--relaunch"], root, timeout=180)
    sessions(force=True)
    if rc != 0:
        return False, _("The restart did not complete: ") + " ".join(scrub(out).split())[-300:]
    return True, _("Coordinator restarted with the project settings.") + signed_out(out)


def coordinator_session(root, force=False, wait=True):
    name = project_config(root).get("COORD_NAME") or "coordinator"
    return find_session(root, name, force, wait) or find_session(root, "coordinator", force, wait)


def wants_permission(s):
    """Une session « blocked » attend une autorisation, dans une fenêtre de Claude Code ; sinon elle a fini son tour sur
    une question, et c'est ta réponse qu'elle attend. Endormie, elle n'a plus de fenêtre ouverte."""
    if s.get("waitingFor"):
        return "permission" in str(s["waitingFor"])
    return bool(s.get("pid") and s.get("status") != "idle")


def asked_before_command(s):
    """Vrai si une commande « / » (/context, /compact…) a remis au travail, sans qu'aucun tour ne tourne, une session qui
    attendait ta réponse : elle l'attend toujours. Le suivi fait de même pour les enfants (state_before_command)."""
    if s.get("state") != "working" or s.get("status") == "busy" or not JOB_ID.match(str(s.get("id") or "")):
        return False
    reader = thread_reader(conversation_path(s.get("sessionId")))[0]
    if not reader or (reader.turn_at or 0) <= (reader.taken or 0):
        return False
    try:
        with open(os.path.join(CLAUDE_HOME, "jobs", s["id"], "timeline.jsonl"), "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 65536))
            tail = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return False
    for line in reversed(tail):
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if isinstance(o, dict) and o.get("state"):
            return o["state"] == "blocked"
    return False


def coordinator_waits(root, live, coord, data, wait=True):
    """(ce que le coordinateur attend de toi : "permission", "answer", "failed" s'il s'est arrêté sur une erreur et qu'il
    faut le relancer, ou "" s'il n'attend rien ; vrai si le front a déjà reçu sa demande). live : les demandes reçues
    (asks_of), par session ; data : la vue d'ensemble du projet.
    Projet en pause : seule une demande encore ouverte compte, tu as voulu le reste."""
    s = coordinator_session(root, wait=wait)
    if s is None:
        return "", False
    if s.get("sessionId") in live:
        return "permission", True
    if broke_down(s, coord):
        return "failed", False
    if os.path.exists(os.path.join(coord, "PAUSED")) or not (activity_of(s) == "blocked" or asked_before_command(s)):
        return "", False
    if wants_permission(s):
        return "permission", False
    if replied(coord, s):
        return "", False  # ta réponse part, ou vient d'arriver : il s'y met
    return "" if told_by_child(coord, s, data) else "answer", False


def stopped_on_error(s):
    """Vrai si cette session s'est arrêtée sur une erreur, qu'elle soit restée ouverte ou non. Claude Code relance de
    lui-même une session qui meurt ; « failed » veut dire qu'il a renoncé."""
    return (s or {}).get("state") == "failed" and activity_of(s) in ("idle", "asleep")


def broke_down(s, coord):
    """Vrai si le coordinateur s'est arrêté sur une erreur et qu'aucun message en route ne va le relancer.
    Projet en pause : faux, sa reprise attend que tu lèves la pause."""
    return (stopped_on_error(s) and not os.path.exists(os.path.join(coord, "PAUSED"))
            and not on_its_way(coord, "coordinateur"))


def reply_on_way(coord, who):
    """Comme on_its_way, pour une réponse : une commande « / » (/context, /compact…) n'en est pas une, ni une tâche
    planifiée. Le message qui remet un enfant au travail, lui, compte : tu viens de le demander."""
    now = time.time()
    return any(not command_word(r["text"]) and (not r.get("auto") or (who != "coordinateur" and is_wake(r["text"])))
               and (r["state"] in ("queued", "delivering", "sending") or (r["state"] == "sent" and now - (r.get("sent_at") or 0) < BOX_NEXT))
               for r in outbox(coord).get(who) or [])


def on_its_way(coord, who):
    """Vrai si un message attend dans la file de cette session, part, ou vient de partir : elle va s'y mettre."""
    return box_inflight(coord, who) or any(r["state"] == "queued" for r in outbox(coord).get(who) or [])


# Rouvrir une session arrêtée ou en échec (claude respawn) ne la remet pas au travail, et efface l'échec : il lui faut un
# message. TASK_TEXT est le même mot pour mot que dans coord/resume-child.sh.
TASK_TEXT = N_("Your session had stopped before the end: pick your task back up where you left off. If a workflow was interrupted, resume it the way your instructions say for an interruption: the steps already done are not redone. If your task was already finished, do nothing.")
BROKE_TEXT = N_("Your session stopped on an error. Check where the project stands, then pick your work back up where you left off.")


def resume_coordinator(root, coord):
    """Le bouton « Relancer cette session » du coordinateur : arrêté sur une erreur, il reçoit un message qui le remet au
    travail ; sinon sa session est seulement rouverte. Renvoie (réussi, explication)."""
    s = coordinator_session(root, force=True)
    if s is None and _SESS.get("lost"):  # sans savoir où elle en est, la rouvrir effacerait peut-être son échec
        return False, _("The list of sessions could not be read just now: try again in a moment.")
    if not stopped_on_error(s):
        return start_coordinator(root, "")
    if os.path.exists(os.path.join(coord, "PAUSED")):
        return False, _("The project is paused: lift the pause before resuming the coordinator.")
    if not broke_down(s, coord):
        return True, ""  # un message est déjà en route : un second appui n'en ajoute pas un autre
    return say(root, coord, "coordinateur", _(BROKE_TEXT))  # i18n-ok : BROKE_TEXT vient de N_()


def is_wake(text):
    """Ce texte est-il un message du front qui remet au travail une session arrêtée ? Projet en pause : il attend."""
    return is_resume(text) or text in (TASK_TEXT, BROKE_TEXT, _(TASK_TEXT), _(BROKE_TEXT))  # i18n-ok : textes venus de N_()


def replied(coord, s):
    """Vrai si une réponse part vers le coordinateur, ou vient de lui arriver, alors que la liste des sessions le dit encore
    en attente. s : sa session."""
    return reply_on_way(coord, "coordinateur") or took_up(s.get("sessionId"), (_SESS.get("from") or time.time()) - SEEN_LAG)


def told_by_child(coord, s, data):
    """Vrai si un enfant porte déjà la question du coordinateur : il te l'a laissé (fichier TOI) pendant le tour qu'il vient
    de finir, et cet enfant compte dans ce qui t'attend. Il n'y a alors qu'une réponse à donner."""
    left = [c.get("name") for c in (data or {}).get("children") or []
            if c.get("relayBack") and c.get("relayFrom") != "rappel" and c.get("group") == "En attente de toi"]  # i18n-ok : identifiants
    reader = thread_reader(conversation_path(s.get("sessionId")))[0] if left else None
    if not reader or not reader.taken:
        return False
    for name in left:
        try:
            if os.stat(os.path.join(coord, "children", name, "TOI")).st_mtime >= reader.taken:
                return True
        except (OSError, TypeError):
            pass
    return False


class Texts(dict):
    """Un tableau de textes marqués N_() : chaque lecture rend le texte dans la langue d'Helie."""

    def __getitem__(self, key):
        return _(dict.__getitem__(self, key))  # i18n-ok : les valeurs viennent de N_()

    def get(self, key, default=None):
        return self[key] if key in self else default


STATUS_TEXT = Texts({
    "gone": N_("Session deleted after its PR was merged: its thread stays readable, but you can no longer write to it."),
    "none": N_("No session for now."),
    "terminal": N_("Its session is running in a terminal on the computer: answer it there."),
    "blocked": N_("It is waiting for a permission. Writing to it resumes its session and drops that request."),
    "busy": N_("It is working. Your message will go out as soon as it has finished its turn."),
    "idle": N_("Available."),
    "asleep": N_("Asleep. Your message wakes it up."),
})


def outbox_path(coord):
    return os.path.join(coord, "outbox.json")


# ---------------------------------------------------------------------------
# Messages en route : la file de chaque destinataire, de ton envoi à son arrivée dans sa conversation
# ---------------------------------------------------------------------------
# Un message part de la page en un instant : il entre dans la file de son destinataire (coord/outbox.json), et le fil
# de remise (outbox_worker) le remet à la session, dans l'ordre. Ses états, que le fil montre sous le message :
#   queued      attend son tour : la session travaille, ou la remise va commencer. Annulable.
#   delivering  on endort la session pour le lui remettre. Encore annulable.
#   sending     la session reprend avec lui : plus rien ne le retient.
#   sent        remis, montré tel quel jusqu'à ce que sa conversation le montre. On peut interrompre la session.
#   failed      pas parti, avec la raison : à réessayer, ou à reprendre dans le champ de saisie.
BOX_STATES = ("queued", "delivering", "sending", "sent", "failed")
BOX_KEEP = 600  # un message remis que la conversation ne montre toujours pas cesse d'être affiché après dix minutes
BOX_NEXT = 60  # le suivant attend que le précédent soit arrivé, une minute au plus (une commande « / » tapée sous un
#                autre nom que le sien n'est pas reconnue à son arrivée)
RESUME_GAP = 20  # une session qui vient de reprendre peut se dire encore au repos : on ne l'endort pas aussitôt
SEND_ID = re.compile(r"^[0-9a-f]{8,32}$")
_BOX_LOCK = threading.RLock()
_BOX_WAKE = threading.Event()
_BOX_DONE = {}  # identifiant d'un message remis -> heure : un envoi que la page répète n'est pas doublé
_RESUMED = {}  # identifiant de session -> heure de sa dernière reprise avec un message
_STOPPED = {}  # (projet, destinataire) -> heure où tu as interrompu sa session


def outbox(coord):
    """La file de chaque destinataire : {destinataire: [{id, text, typed, files, at, state, why, sent_at}]}.
    text : ce que la session reçoit ; typed : ce que tu as tapé, rendu au champ si tu annules. Une file de l'ancienne
    forme (une liste de textes) est reprise telle quelle : chaque texte attend son tour."""
    data = read_json(outbox_path(coord))
    out = {}
    for who, rows in (data.items() if isinstance(data, dict) else ()):
        keep = []
        for row in (rows if isinstance(rows, list) else ()):
            if isinstance(row, str) and row:
                row = {"id": hashlib.sha1(("%s\n%s" % (who, row)).encode("utf-8")).hexdigest()[:12],
                       "text": row, "typed": row, "at": 0, "state": "queued"}
            if isinstance(row, dict) and row.get("id") and row.get("text") and row.get("state") in BOX_STATES:
                keep.append(row)
        if keep:
            out[who] = keep
    return out


def outbox_save(coord, data):
    tmp = outbox_path(coord) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({who: rows for who, rows in data.items() if rows}, f, ensure_ascii=False)
    os.replace(tmp, outbox_path(coord))


def box_edit(coord, who, change):
    """Applique change(file du destinataire) sous verrou, l'enregistre, et renvoie ce que change a renvoyé."""
    with _BOX_LOCK:
        box = outbox(coord)
        rows = box.get(who) or []
        out = change(rows)
        box[who] = rows
        outbox_save(coord, box)
        return out


def box_drop(coord, who, ids):
    """Retire ces messages de la file ; renvoie ceux qui y étaient."""
    def change(rows):
        gone = [r for r in rows if r["id"] in ids]
        rows[:] = [r for r in rows if r["id"] not in ids]
        return gone
    return box_edit(coord, who, change)


def sent_path(coord):
    return os.path.join(coord, "outbox.sent.json")


def sent_log(coord, who):
    """Les derniers messages partis du front vers ce destinataire : [{text, at (l'heure où il a été écrit), auto, alone}]."""
    data = read_json(sent_path(coord))
    rows = data.get(who) if isinstance(data, dict) else None
    return [r for r in rows if isinstance(r, dict) and r.get("text")] if isinstance(rows, list) else []


def sent_note(coord, who, text, auto, alone=None):
    """Retient un message qui part. auto : le front l'écrit lui-même (une tâche planifiée, une consigne) ; ce n'est pas
    une réponse de toi, alors que la conversation le montre comme un message de toi. alone : voir only_waiting."""
    text = flat(text)
    with _BOX_LOCK:
        data = read_json(sent_path(coord))
        data = data if isinstance(data, dict) else {}
        row = {"text": text[:200], "size": len(text), "at": time.time(), "auto": bool(auto), "alone": alone}
        data[who] = (sent_log(coord, who) + [row])[-SENT_KEEP:]
        try:
            with open(sent_path(coord) + ".tmp", "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(sent_path(coord) + ".tmp", sent_path(coord))
        except OSError:
            pass  # sans cette trace, un message compte comme écrit par toi au moment où il arrive


def sent_parts(sent, text, at):
    """De quels messages partis du front (sent_log) est fait ce texte, arrivé à l'instant at : [(message, son texte)]. Ils
    partent parfois à plusieurs, bout à bout, chacun une seule fois. None s'il ne se découpe pas ainsi : tapé ailleurs."""
    rows = sorted((r for r in reversed(sent) if (r.get("at") or 0) <= at + 5), key=lambda r: -(r.get("size") or len(r["text"])))
    seen, todo = set(), [(0, None)]  # chaque départ possible n'est essayé qu'une fois : les plus longs, puis les plus récents
    while todo:
        pos, chain = todo.pop()
        if pos in seen:
            continue
        seen.add(pos)
        nexts, used, link = [], set(), chain
        while link:
            used.add(id(link[0]))
            link = link[2]
        for r in rows:
            if id(r) in used:
                continue
            end = pos + (r.get("size") or len(r["text"]))
            if not text.startswith(r["text"], pos) or end > len(text) or text[end:end + 1] not in ("", " "):
                continue
            link = (r, text[pos:end], chain)
            if end == len(text):
                out = []
                while link:
                    out.insert(0, link[:2])
                    link = link[2]
                return out
            nexts.append((end + 1, link))
        todo.extend(reversed(nexts))
    return None


SENT_KEEP = 40  # messages retenus par destinataire


def box_add(coord, who, text, typed=None, files=(), send_id="", auto=False):
    """Met un message dans la file de son destinataire et réveille la remise. Renvoie son identifiant : celui que la
    page a choisi, pour qu'un envoi répété après une coupure du réseau ne parte pas deux fois. auto : voir sent_note."""
    send_id = send_id if SEND_ID.match(send_id or "") else secrets.token_hex(6)
    alone = only_waiting(coord) if who == "coordinateur" and not auto and not command_word(text) else None

    def change(rows):
        if send_id in _BOX_DONE or any(r["id"] == send_id for r in rows):
            return  # déjà pris
        rows.append({"id": send_id, "text": text, "typed": text if typed is None else typed, "files": list(files),
                     "at": time.time(), "state": "queued", "auto": bool(auto), "alone": alone})
        sent_note(coord, who, text, auto, alone)
    box_edit(coord, who, change)
    _BOX_WAKE.set()
    return send_id


def flat(text):
    return " ".join(str(text or "").split())


def box_arrived(row, items):
    """Vrai si la conversation montre ce message remis, seul ou réuni avec ceux qui sont partis avec lui. Une commande
    tapée par un alias (/reset) s'y écrit sous son nom (/clear) : les deux formes comptent."""
    wants, since = {flat(row["text"])}, (row.get("sent_at") or row.get("at") or 0) - 60
    word = command_word(row["text"])
    if word and command_canon(word) != word:
        wants.add(flat("/" + command_canon(word) + row["text"].strip()[1 + len(word):]))
    return any(it.get("role") == "me" and (it.get("at") or 0) >= since and any(w in flat(it.get("text")) for w in wants)
               for it in items)


def box_settle(coord, who, items):
    """La file d'un destinataire, sans les messages remis qui sont arrivés dans sa conversation (items) ou qui ont
    été remis il y a trop longtemps : ceux-là la quittent."""
    rows = outbox(coord).get(who) or []
    now = time.time()
    done = {r["id"] for r in rows if r["state"] == "sent"
            and (now - (r.get("sent_at") or 0) > BOX_KEEP or box_arrived(r, items))}
    if done:
        box_drop(coord, who, done)
    return [r for r in rows if r["id"] not in done]


def box_inflight(coord, who):
    """Vrai si un message part vers ce destinataire en ce moment, ou vient de partir : la session va s'y mettre."""
    now = time.time()
    return any(r["state"] in ("delivering", "sending") or (r["state"] == "sent" and now - (r.get("sent_at") or 0) < BOX_NEXT)
               for r in outbox(coord).get(who) or [])


def box_recover():
    """Au démarrage du front : un message pour lequel on endormait la session reprend sa place dans la file ; un
    message dont la reprise était lancée est tenu pour remis (sa conversation dira s'il est arrivé). Une file de
    l'ancienne forme est réécrite dans la nouvelle, pour que chaque message garde son identifiant."""
    for _slug, coord in projects():
        try:
            with _BOX_LOCK:
                raw, box = read_json(outbox_path(coord)), outbox(coord)
                for rows in box.values():
                    for r in rows:
                        if r["state"] == "delivering":
                            r["state"] = "queued"
                        elif r["state"] == "sending":
                            r.update(state="sent", sent_at=time.time())
                if box != (raw if isinstance(raw, dict) else {}):
                    outbox_save(coord, box)
        except OSError:
            pass


def deliver(root, s, text, stuck=False):
    """Remet un message à une session en arrière-plan. Renvoie (réussi, explication) ; réussi vaut None quand ce n'est
    pas le moment (elle vient de reprendre avec un autre message) : on repassera.

    Claude Code ne sait remettre un message qu'à une session dont le processus est arrêté :
    il la réveille alors avec ses réglages. Envoyé à une session encore ouverte, le message
    partirait dans une copie. On endort donc d'abord la session, ce qui est sans effet sur
    son travail puisqu'on ne le fait que lorsqu'elle est au repos. Elle a pu s'y remettre depuis que la liste
    a été lue (un enfant lui écrit, sa commande de fond finit) : on le regarde une dernière fois, juste avant. Un tour
    qui commencerait pendant l'arrêt même serait repris avec ce message. stuck : elle est figée au milieu d'un tour,
    et c'est ce message qui la relance.
    text peut être une fonction, appelée juste avant la reprise : elle donne le message, ou "" s'il a été annulé
    pendant qu'on endormait la session, qui reste alors endormie.
    """
    with _SEND_LOCK:
        if time.time() - _RESUMED.get(s.get("sessionId"), 0) < RESUME_GAP:
            return None, _("It has just resumed with another message.")
        if s.get("state") != "blocked" and not stuck and session_file(s).get("status") == "busy":
            return None, STATUS_TEXT["busy"]
        if s.get("pid"):
            claude(["stop", s["id"]], cwd=root, timeout=30)
            for turn in range(54):  # huit secondes au plus
                time.sleep(0.15)
                try:
                    os.kill(int(s["pid"]), 0)
                except (OSError, ValueError, TypeError):
                    break  # son processus est fini
                # Il peut aussi rester ouvert sans plus porter la session : la liste le dit. La relire prend jusqu'à
                # quinze secondes sur un Mac chargé : deux fois en tout, et non plus une fois par seconde.
                if turn in (20, 53):
                    now = next((x for x in sessions(force=True) if x.get("id") == s["id"]), None)
                    if now is None or not now.get("pid"):
                        break
        if callable(text):
            text = text()
            if not text:
                return True, _("Cancelled before delivery.")
        rc, out = claude(["--resume", s["sessionId"], "--bg", text], cwd=root, timeout=90)
        _SESS_WANT.set()  # la liste des sessions se relit à part : la page n'attend pas
        if rc != 0:
            return False, _("The message was not sent: ") + " ".join(scrub(out).split())[:200]
        _RESUMED[s["sessionId"]] = time.time()
        if "started a copy" in out:
            return False, _("The message went to a copy of the session, not to the session itself.")
        return True, _("Message sent.")


COMMAND_HEAD = re.compile(r"^/([A-Za-z0-9][\w:.-]*)(?=\s|$)")  # « /compact … » ; pas « /Users/… », un chemin


def command_word(text):
    """Le nom de la commande « / » par laquelle commence ce texte, en minuscules ; "" s'il n'en commence pas par une."""
    found = COMMAND_HEAD.match(str(text or ""))
    return found.group(1).lower() if found else ""


def command_canon(word):
    """Le nom sous lequel Claude Code écrit une commande tapée par un de ses alias, d'après les listes déjà lues."""
    with _CMDS_LOCK:
        lists = [entry[1] for entry in _CMDS.values() if entry[1]]
    for cmds in lists:
        for c in cmds:
            if word in (a.lower() for a in c["aliases"]):
                return c["name"].lower()
    return word


def deliver_batch(coord, root, who, s):
    """Remet d'un coup les messages qui attendent ce destinataire, comme Claude Code réunit ceux qu'on tape pendant
    qu'il travaille. Une commande « / » part seule : Claude Code ne la reconnaît qu'en tête du texte, et ce qui la
    suivrait deviendrait ses arguments. Les messages d'avant elle partent donc ensemble, elle ensuite, puis ceux
    d'après. Chacun reste annulable jusqu'à la reprise de la session."""
    held = os.path.exists(os.path.join(coord, "PAUSED"))

    def take(rows):
        ids = []
        for r in rows:
            if r["state"] != "queued":
                continue
            if held and is_wake(r["text"]):  # relancé, puis le projet a été remis en pause avant la remise
                r.update(state="failed", why=_("The project is paused again: resume it when the pause is lifted."))
                continue
            if command_word(r["text"]) in COMMANDS_REFUSED:
                r.update(state="failed", why=COMMANDS_REFUSED[command_word(r["text"])])
                continue
            if ids and command_word(r["text"]):
                break  # une commande attend que ceux d'avant soient partis
            r.update(state="delivering", why="")
            ids.append(r["id"])
            if command_word(r["text"]):
                break  # et part seule
        return ids
    ids = box_edit(coord, who, take)
    if not ids:
        return
    taken = []

    def final_text():  # juste avant la reprise : ce qui n'a pas été annulé entre-temps part, et ne s'annule plus
        def change(rows):
            for r in rows:
                if r["id"] in ids and r["state"] == "delivering":
                    r["state"] = "sending"
                    taken.append(r["id"])
            return "\n\n".join(r["text"] for r in rows if r["id"] in taken)
        return box_edit(coord, who, change)

    began = time.time()
    try:
        ok, why = deliver(root, s, final_text, stuck=stalled_child(coord, who))
    except Exception as exc:  # la remise n'a pas pu se faire : le message le dit, rien n'est perdu
        ok, why = False, _("Delivery failed: %s") % exc
    now = time.time()

    def settle(rows):
        for r in rows:
            if r["id"] not in ids or r["state"] not in ("delivering", "sending"):
                continue
            if ok and r["id"] in taken:
                r.update(state="sent", sent_at=now)
                _BOX_DONE[r["id"]] = now
            elif ok is None or (ok and r["state"] == "delivering"):
                r["state"] = "queued"  # pas le moment : il reprend sa place, le passage suivant réessaiera
            else:
                r.update(state="failed", why=why)
    box_edit(coord, who, settle)
    if ok and taken and who != "coordinateur":
        clear_stopped(coord, who, began)
    for key, at in list(_BOX_DONE.items()):
        if now - at > 3600:
            _BOX_DONE.pop(key, None)


def deliver_pending():
    """Un passage de la remise : chaque destinataire qui a des messages en attente et peut les recevoir les reçoit."""
    roots, todo = project_roots(), []
    for slug, coord in projects():
        if slug in roots:
            todo += [(coord, roots[slug], who) for who, rows in outbox(coord).items()
                     if any(r["state"] == "queued" for r in rows)]
    fresh = 0
    for coord, root, who in todo:
        def find(force=False):
            return coordinator_session(root, force) if who == "coordinateur" else find_session(root, who, force)
        rows = box_settle(coord, who, thread_items(conversation_path((find() or {}).get("sessionId")))[0])
        now = time.time()
        if any(r["state"] in ("delivering", "sending") or (r["state"] == "sent" and now - (r.get("sent_at") or 0) < BOX_NEXT)
               for r in rows):
            continue  # le message précédent vient de partir : la session va s'y mettre, celui-ci attend derrière
        if time.time() - fresh > 3:  # une liste fraîche décide qui travaille encore : on n'endort pas une session au travail
            sessions(force=True)
            fresh = time.time()
        s = find()
        act = activity_of(s)
        if act == "none" and now - (_SESS.get("lost") or 0) < 600:
            continue  # liste illisible pour l'instant : la session n'a pas disparu, le message attend le passage suivant
        if (act in ("busy", "blocked") or (s or {}).get("state") == "done"
                or waits_on_command(s) and s.get("state") != "failed"):
            drop_wake(coord, who)  # reparti ou fini entre-temps : le remettre au travail lui ferait refaire, ou perdre, un tour
        if being_revived(s):
            continue
        if act in ("none", "terminal"):
            why = _("There is no session left to write to.") if act == "none" else STATUS_TEXT["terminal"]
            box_edit(coord, who, lambda rs: [r.update(state="failed", why=why) for r in rs if r["state"] == "queued"])
            continue
        if act == "busy" and not stalled_child(coord, who):  # figé, il n'a pas de tour à finir : le message le relance
            continue
        deliver_batch(coord, root, who, s)


def drop_wake(coord, who, resume=False):
    """Retire de la file les messages qui devaient remettre au travail une session arrêtée ou en échec. Celui d'un enfant
    en pause (il lève sa pause, et attend la fin de son tour) ne part qu'avec resume : tu viens d'arrêter cet enfant."""
    def useless(r):
        return r["state"] == "queued" and is_wake(r["text"]) and (resume or not is_resume(r["text"]))
    if any(useless(r) for r in outbox(coord).get(who) or []):
        box_edit(coord, who, lambda rows: rows.__setitem__(slice(None), [r for r in rows if not useless(r)]))


_REVIVED = {}  # conversation -> (depuis quand, vue la dernière fois quand) « working » sans processus


def being_revived(s):
    """Vrai si Claude Code est sans doute en train de relancer cette session, morte en plein travail (une dizaine de
    secondes) : un message en ferait naître une seconde. Après trente secondes, elle ne reviendra pas d'elle-même."""
    sid = (s or {}).get("sessionId")
    if not sid or s.get("state") != "working" or s.get("pid"):
        _REVIVED.pop(sid, None)
        return False
    now = time.time()
    since, seen = _REVIVED.get(sid) or (now, now)
    if now - seen > 60:  # une mort d'avant : tant qu'un message attend, on repasse ici toutes les cinq secondes
        since = now
    _REVIVED[sid] = (since, now)
    return now - since < 30


def outbox_worker():
    """Remet les messages en attente : aussitôt après chaque envoi, puis toutes les cinq secondes."""
    told = ""
    while True:
        _BOX_WAKE.wait(5)
        _BOX_WAKE.clear()
        try:
            deliver_pending()
        except Exception as exc:  # la boucle ne doit jamais s'arrêter ; une erreur qui revient n'est notée qu'une fois
            if str(exc) != told:
                told = str(exc)
                print(_("message delivery: %s") % "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)[-3:]).strip(),
                      file=sys.stderr, flush=True)


def stalled_child(coord, who):
    """Vrai si le suivi a signalé cet enfant comme figé : « en cours », mais plus rien ne sort ni ne tourne chez lui."""
    data = read_json(os.path.join(coord, "overview.json")) or {}
    return who != "coordinateur" and any(c.get("name") == who and c.get("stalledFor") for c in data.get("children") or [])


def post_message(root, coord, who, text, typed=None, files=(), send_id="", auto=False):
    """Écrit à une session du projet, le coordinateur ou un enfant par son nom : le message entre dans sa file, la
    remise se fait à part (outbox_worker). Renvoie (réussi, explication, identifiant du message)."""
    def find(force):
        return coordinator_session(root, force) if who == "coordinateur" else find_session(root, who, force)
    if command_word(text) in COMMANDS_REFUSED:
        return False, COMMANDS_REFUSED[command_word(text)], ""
    s = find(False)
    if activity_of(s) in ("none", "terminal"):
        s = find(True)  # la liste gardée peut dater d'avant le démarrage de la session : on la relit
    act = activity_of(s)
    if act == "none":
        return False, _("There is no session to write to."), ""
    if act == "terminal":
        return False, STATUS_TEXT["terminal"], ""
    sid = box_add(coord, who, text, typed, files, send_id, auto)
    if act == "busy" and not stalled_child(coord, who):
        return True, _("It is working: your message will go out as soon as it has finished its turn."), sid
    return True, _("Message on its way."), sid


def say(root, coord, who, text):
    """Comme post_message, pour les envois du front lui-même (consignes, tâches planifiées) : (réussi, explication)."""
    ok, why, _sid = post_message(root, coord, who, text, auto=True)
    return ok, why


# ---------------------------------------------------------------------------
# Les commandes « / » qu'une session connaît
# ---------------------------------------------------------------------------
# Le champ de saisie propose les commandes de la session à qui tu écris : celles de Claude Code, les tiennes
# (~/.claude/skills et commands), celles de son dossier (.claude/ du projet ou du worktree de l'enfant) et celles des
# plugins. Claude Code donne lui-même cette liste, sans appeler le modèle, quand on le lance en mode SDK et qu'on lui
# demande « initialize » : noms, alias et aide sur les arguments, tels qu'il les connaît dans ce dossier. On le lance
# dans le dossier de la session, sans hook, sans serveur MCP (leurs commandes manquent donc) et sans garder de
# conversation. La réponse vient en une ou deux secondes et se garde cinq minutes ; plus vieille, elle sert encore
# pendant qu'une lecture à part la renouvelle.
COMMANDS_FRESH = 300
# Celles qui n'ont pas de sens pour une session en arrière-plan : l'allure du terminal, un vidage mémoire, un usage
# réservé aux sessions lancées par le serveur d'Anthropic. Les retirées et les renommées le disent dans leur
# description, celles dont le nom commence par « _ » sont internes.
# Celles que le front refuse d'envoyer, avec la raison donnée à la page (essayé sur une session en arrière-plan :
# /rename la renomme ; après /clear, le message suivant la relance dans une autre session, l'ancienne restant sous le
# même nom ; /cd attend une réponse dans le terminal). Elles ne sont pas proposées non plus.
class Refused(dict):
    """Les commandes refusées : nom -> raison (marquée N_()) ; chaque lecture rend la phrase entière, traduite."""

    def __getitem__(self, name):
        return _('"/%s" %s') % (name, _(dict.__getitem__(self, name)))  # i18n-ok : la raison vient de N_()


COMMANDS_REFUSED = Refused()
for _names, _why in (
        (("rename", "name"), N_("would rename the session: Helie finds it by its name, it would lose it.")),
        (("clear", "reset", "new"), N_("would restart the session in a new conversation, which Helie would follow badly: "
                                       "the next message would resume it in another session. To make room for it, "
                                       "use /compact.")),
        (("cd",), N_("waits for an answer in the terminal: the session would stay blocked.")),
        (("resume", "continue", "branch", "fork"), N_("would switch the session to another conversation: Helie, which follows its "
                                                      "conversation, would lose it.")),
        (("login", "logout"), N_("would touch this computer's Claude account, for every session: do it in a terminal."))):
    COMMANDS_REFUSED.update({_n: _why for _n in _names})
del _names, _why
COMMANDS_HIDDEN = {"color", "focus", "heapdump", "workflow-launch-exec"} | set(COMMANDS_REFUSED)
# Le groupe (1er terme) est un identifiant : le menu des commandes (ui.py, GROUPS) range par lui et le montre traduit.
COMMAND_SOURCES = {"(project)": ("Projet", N_("project")), "(user)": ("Tes commandes", N_("personal")),  # i18n-ok : groupes = identifiants
                   "(claude.ai sync)": ("Tes commandes", "claude.ai"), "(dynamic workflow)": ("Tes commandes", "workflow")}  # i18n-ok : idem
COMMAND_NAME = re.compile(r"^[\w:.-]{1,80}$")
_CMDS = {}  # dossier -> (heure de la lecture, liste ou None, explication si elle manque)
_CMDS_RUN = {}  # dossier -> verrou : une lecture à la fois par dossier
_CMDS_LOCK = threading.Lock()


def command_entry(c):
    """Une commande telle que la page la montre : {name, aliases, hint, text, group, tag} ; None pour une commande à
    ne pas proposer. group : sa rubrique dans la liste ; tag : d'où elle vient, en un mot (perso, projet, un plugin)."""
    if not isinstance(c, dict):
        return None
    name = str(c.get("name") or "").strip()
    desc = " ".join(str(c.get("description") or "").split())
    if (not COMMAND_NAME.match(name) or name.startswith("_") or name.lower() in COMMANDS_HIDDEN
            or desc.startswith(("(removed)", "Renamed to"))):
        return None
    end = " ".join(str(c.get("descriptionEnding") or "").split())
    if end and desc.endswith(end):
        desc = desc[:-len(end)].rstrip()  # « … (user) » : la source se dit à part
    plugin = re.match(r"^\(([\w.-]+)\) ", desc)  # « (stripe) … » : la description d'une commande de plugin
    if c.get("builtin"):
        group, tag = "Claude Code", ""
    elif end in COMMAND_SOURCES:
        group, tag = COMMAND_SOURCES[end][0], _(COMMAND_SOURCES[end][1])  # i18n-ok : groupe = identifiant, l'étiquette vient de N_()
    elif plugin and ":" in name:
        group, tag = "Plugins", plugin.group(1)
    else:
        group, tag = "Autres", ""  # i18n-ok : identifiant (groupe du menu des commandes)
    if plugin:
        desc = desc[plugin.end():]
    aliases = [a for a in (c.get("aliases") or []) if isinstance(a, str) and COMMAND_NAME.match(a)
               and a.lower() not in COMMANDS_HIDDEN][:6]
    return {"name": name, "aliases": aliases, "hint": " ".join(str(c.get("argumentHint") or "").split())[:160],
            "text": (" ".join(str(c.get("menuDescription") or "").split()) or desc)[:300], "group": group, "tag": tag}


def read_commands(folder):
    """Demande à Claude Code les commandes qu'il connaît dans ce dossier : (liste, "") ou (None, explication)."""
    ask = json.dumps({"type": "control_request", "request_id": "commandes", "request": {"subtype": "initialize"}}) + "\n"
    args = ["claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
            "--no-session-persistence", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
            "--settings", '{"disableAllHooks":true}']
    try:
        r = subprocess.run(args, input=ask.encode("utf-8"), capture_output=True, timeout=45, cwd=folder, env=tool_env())
    except subprocess.TimeoutExpired:
        return None, _("Claude Code did not give the list of commands in time.")
    except OSError as exc:
        return None, _("Claude Code could not be started: %s") % exc
    for raw in r.stdout.split(b"\n"):  # pas splitlines : une description peut contenir un U+2028, que JSON n'échappe pas
        line = raw.decode("utf-8", "replace")
        try:
            o = json.loads(line[max(line.find("{"), 0):])
        except ValueError:
            continue
        answer = o.get("response") if isinstance(o, dict) and o.get("type") == "control_response" else None
        if not isinstance(answer, dict):
            continue
        got = (answer.get("response") or {}).get("commands") if answer.get("subtype") == "success" else None
        if isinstance(got, list):
            return [c for c in (command_entry(x) for x in got) if c], ""
        break
    said = " ".join(scrub((r.stdout + r.stderr).decode("utf-8", "replace")).split())[:200]
    return None, _("Claude Code did not give the list of commands: %s") % said if said else _("Claude Code did not give the list of commands.")


def commands_refresh(folder):
    """Relit la liste de ce dossier et la garde. Une relecture ratée garde l'ancienne liste une minute de plus ;
    sans liste, on réessaie au bout de trente secondes."""
    cmds, why = read_commands(folder)
    now = time.time()
    with _CMDS_LOCK:
        old = _CMDS.get(folder)
        if cmds is None and old and old[1] is not None:
            cmds, why, at = old[1], "", now - COMMANDS_FRESH + 60
        else:
            at = now if cmds is not None else now - COMMANDS_FRESH + 30
        if len(_CMDS) > 50 and folder not in _CMDS:
            _CMDS.clear()
        _CMDS[folder] = (at, cmds, why)
    return cmds, why


def session_commands(folder):
    """Les commandes connues dans ce dossier : (liste, "") ou (None, explication)."""
    with _CMDS_LOCK:
        known = _CMDS.get(folder)
        lock = _CMDS_RUN.setdefault(folder, threading.Lock())
    if known and time.time() - known[0] < COMMANDS_FRESH:
        return known[1], known[2]
    if known and known[1] is not None:  # un peu vieille : elle sert encore, une lecture à part la renouvelle
        if lock.acquire(blocking=False):
            def renew():
                try:
                    commands_refresh(folder)
                finally:
                    lock.release()
            threading.Thread(target=renew, daemon=True).start()
        return known[1], ""
    with lock:  # pas encore de liste : on attend la lecture, faite une seule fois pour toutes les pages qui la demandent
        with _CMDS_LOCK:
            known = _CMDS.get(folder)
        if known and time.time() - known[0] < COMMANDS_FRESH:
            return known[1], known[2]
        return commands_refresh(folder)


def warm_commands(root, who):
    """Lit la liste à l'ouverture d'un fil, à part : elle est prête quand tu tapes « / ». La première lecture d'un
    dossier prend une à deux secondes, davantage quand le Mac est chargé."""
    def run():
        try:
            folder = session_folder(root, who)
            if folder:
                session_commands(folder)
        except Exception:  # une lecture préparée qui échoue sera refaite à la demande de la page
            pass
    threading.Thread(target=run, daemon=True).start()


def session_folder(root, who):
    """Le dossier où travaille la session de ce destinataire (le worktree d'un enfant), à défaut la racine du projet ;
    None s'il n'a pas de session : on ne lance pas Claude Code là où rien ne tourne."""
    s = coordinator_session(root) if who == "coordinateur" else find_session(root, who)
    if s is None:
        return None
    cwd = str(s.get("cwd") or "")
    return os.path.realpath(cwd) if cwd and os.path.isdir(cwd) else root


def without_attachments(text):
    """Ton texte, sans la liste des pièces jointes que le front lui ajoute."""
    text = str(text or "")
    return "" if text.startswith(ATTACH_HEAD) else text.split("\n\n" + ATTACH_HEAD, 1)[0]


def cancel_message(slug, root, coord, who, send_id, gesture):
    """Tes gestes sur un message qui part. Renvoie (réussi, explication, texte à remettre dans le champ de saisie).
    annuler      un message pas encore remis quitte la file ; déjà remis, on interrompt la session.
    reessayer    un message qui n'est pas parti reprend sa place dans la file.
    interrompre  la session qui a reçu ton message s'arrête, comme avec Échap dans Claude Code : le message reste dans
                 son historique, son texte revient pour que tu le corriges ou que tu lui dises quoi faire à la place."""
    if gesture == "reessayer":
        held = os.path.exists(os.path.join(coord, "PAUSED"))
        alone = only_waiting(coord) if who == "coordinateur" else None  # il repart maintenant : qui t'attend a pu changer

        def retry(rows):
            for r in rows:
                if r["id"] == send_id and r["state"] == "failed":
                    if held and is_wake(r["text"]):
                        return "held"
                    r.update(state="queued", why="", at=time.time(), alone=alone)
                    sent_note(coord, who, r["text"], r.get("auto"), alone)
                    return r
            return None
        got = box_edit(coord, who, retry)
        if got == "held":
            return False, _("The project is paused: lift the pause before resuming it."), ""
        if not got:
            return False, _("This message is no longer waiting."), ""
        if is_resume(got.get("text")) and SLUG.match(who):
            try:  # sa relance est de nouveau demandée
                with open(os.path.join(coord, "children", who, "RESUMING"), "w", encoding="utf-8") as f:
                    f.write("front\n")
            except OSError:
                pass
        _BOX_WAKE.set()
        return True, "", ""
    if gesture == "annuler":
        def take(rows):
            for r in rows:
                if r["id"] == send_id:
                    if r["state"] in ("queued", "delivering", "failed"):
                        rows.remove(r)
                        return r
                    return r["state"]
            return None
        got = box_edit(coord, who, take)
        if isinstance(got, dict) and is_resume(got.get("text")) and SLUG.match(who):
            try:  # la relance de cet enfant en pause n'est plus demandée : le front la propose de nouveau
                os.remove(os.path.join(coord, "children", who, "RESUMING"))
            except OSError:
                pass
        if isinstance(got, dict):
            note = _(" Its attachments need to be added again.") if got.get("files") else ""
            return True, _("Message cancelled: it was not sent.") + note, got.get("typed") or ""
        if got == "sending":
            return False, _("It is receiving it right now: wait two seconds, then interrupt it."), ""
        if got != "sent":
            return False, _("This message is no longer on its way."), ""
        gesture = "interrompre"  # déjà remis : trop tard pour le retenir, on interrompt la session
    if gesture != "interrompre":
        return False, _("Unknown gesture."), ""
    rows = outbox(coord).get(who) or []
    if any(r["state"] == "sending" for r in rows):
        return False, _("It is receiving a message right now: wait two seconds, then interrupt it."), ""
    ok, why = stop_by_hand(root, coord, who)
    if not ok:
        return False, why, ""
    _STOPPED[(slug, who)] = time.time()
    sent = [r for r in rows if r["state"] == "sent"]
    if sent:
        box_drop(coord, who, {r["id"] for r in sent})
        text = "\n\n".join(r.get("typed") or without_attachments(r["text"]) for r in sent)
    else:
        s = coordinator_session(root) if who == "coordinateur" else find_session(root, who)
        items, _sig = thread_items(conversation_path((s or {}).get("sessionId")))
        last = next((it for it in reversed(items) if it.get("role") in ("me", "ai", "calm", "peer", "out")), None)
        text = without_attachments(last.get("text")) if last and last.get("role") == "me" else ""
    return (True, _("Session interrupted. Your message stays in its history: fix it and send it again, "
                    "or tell it what to do instead."), text)


# ---------------------------------------------------------------------------
# Demandes d'autorisation, passées par le hook de chaque session (coord/ask-permission.py)
# ---------------------------------------------------------------------------
ASKS = os.path.join(FRONT, "asks")
ASK_ID = re.compile(r"^[0-9a-f]{8,32}$")
SESSION_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")


def asks_of(slug):
    """Demandes qui attendent ta réponse dans un projet : {identifiant de session: [demande, …]}."""
    out = {}
    for path in glob.glob(os.path.join(ASKS, slug, "*.json")):
        try:
            if time.time() - os.stat(path).st_mtime > 60:
                continue  # le hook ne donne plus signe de vie : plus personne n'attend cette réponse
        except OSError:
            continue
        d = read_json(path)
        if (isinstance(d, dict) and SESSION_ID.match(str(d.get("session_id") or ""))
                and ASK_ID.match(str(d.get("id") or ""))):
            out.setdefault(d["session_id"], []).append(d)
    for rows in out.values():
        rows.sort(key=lambda d: d.get("asked_at") or 0)
    return out


def answer_ask(slug, session_id, ask_id, behavior, message=""):
    """Dépose ta réponse là où le hook l'attend. Renvoie False si la demande n'attend plus."""
    folder = os.path.join(ASKS, slug)
    request = os.path.join(folder, "%s.%s.json" % (session_id, ask_id))
    if not os.path.isfile(request):
        return False
    answer = os.path.join(folder, "%s.%s.answer" % (session_id, ask_id))
    tmp = answer + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"id": ask_id, "behavior": behavior, "message": message[:1000], "t": time.time()}, f, ensure_ascii=False)
    os.replace(tmp, answer)
    for __ in range(20):  # le hook lit la réponse en moins de deux secondes, puis retire la demande
        if not os.path.exists(request):
            break
        time.sleep(0.2)
    return True


SEEN_LAG = 10  # secondes : l'état d'une session peut dater d'autant quand la liste qui le donne est enfin écrite


def sessions_since(at):
    """Les sessions, par identifiant, si leur liste a été demandée après l'instant at, où le suivi a lu la sienne ; {}
    sinon : une liste plus ancienne n'a rien à lui apprendre, et en l'absence de liste on ne corrige rien."""
    rows = sessions(wait=False)
    if not at or (_SESS.get("from") or 0) <= at:
        return {}
    return {s["sessionId"]: s for s in rows if isinstance(s, dict) and s.get("sessionId")}


def took_up(sid, since):
    """Vrai si la conversation de cette session montre un message arrivé après l'instant since, et le tour qu'il a ouvert
    encore en cours : elle s'y est mise. La liste des sessions, elle, met plusieurs secondes à le dire."""
    path = conversation_path(sid)
    try:
        if os.stat(path).st_mtime <= since:
            return False  # rien n'y est arrivé depuis : inutile de la lire
    except (OSError, TypeError):
        return False
    reader = thread_reader(path)[0]
    return bool(reader and (reader.taken or 0) > since and not (reader.ends and reader.ends[-1] > reader.taken))


def group_for(c):
    """Le groupe d'un enfant d'après son état : la règle du suivi, group_of dans coord/overview.py (test_waiting vérifie
    qu'elles disent la même chose)."""
    pr, state, waits, ask = c.get("pr") or {}, c.get("state"), c.get("waits"), c.get("ask")
    if c.get("resolved") or c.get("cleaned") or pr.get("state") in ("MERGED", "CLOSED"):
        return "Résolu"  # i18n-ok : identifiant (groupe d'overview.json)
    if c.get("paused") and state not in ("working", "blocked", "failed") and not ask:
        return "En pause"
    if c.get("yours"):
        state, waits = "stopped", None
    if waits in ("pending", "merged") and state not in ("working", "failed") and not ask:
        return "Attend une autre PR"  # i18n-ok : identifiant (groupe d'overview.json)
    if (waits in ("closed", "late") and state != "working") or state in ("blocked", "failed") or ask:
        return "En attente de toi"  # i18n-ok : identifiant (groupe d'overview.json)
    if state == "working":
        return "En cours"
    if pr.get("state") == "OPEN":
        if c.get("mergeError"):
            return "En attente de toi"  # i18n-ok : identifiant (groupe d'overview.json)
        merging = pr.get("review") == "APPROVED" or (c.get("autoMerge") and pr.get("checks") != "échec"  # i18n-ok : identifiant (état des vérifications d'overview.json)
                                                     and pr.get("review") != "CHANGES_REQUESTED")
        return "En cours de fusion" if merging else "Prêt pour relecture"  # i18n-ok : identifiants (groupes d'overview.json)
    return "Arrêté" if state == "stopped" else "Pas encore lancé" if state is None else "Inactif"  # i18n-ok : identifiants (groupes d'overview.json)


def answered_child(c, s, on_way, paused, by_hand, pausing):
    """Un enfant que le suivi dit en attente, tel qu'il est maintenant. s : sa session, lue après le suivi, ou None ;
    on_way : une réponse part vers lui, ou vient de lui arriver ; paused, by_hand : ses marques PAUSED et STOPPED ;
    pausing : la pause du projet est en train de l'arrêter."""
    done = bool(c.get("ask"))  # sa demande d'autorisation n'est plus là : tu y as répondu
    if done:
        c = dict(c, ask=None, waitingFor=None if c.get("waitingFor") == "permission" else c.get("waitingFor"))
    state, now = c.get("state"), (s or {}).get("state")
    said = s.get("waitingFor") if now == "blocked" else c.get("waitingFor") if state == "blocked" else None
    window = "permission" in str(said or "")  # une fenêtre d'autorisation : un message n'y répond pas
    if pausing:
        return dict(c, group="En pause", paused=True, waitingFor=None)
    if ((now == "working" and s.get("status") == "busy") or (on_way and not window)
            or (done and state == "working" and now not in ("blocked", "failed"))):
        return dict(c, group="En cours", state="working", waitingFor=None)
    if state not in ("blocked", "failed") or now not in ("done", "stopped"):
        return c
    if now == "stopped" and not paused and not by_hand:
        return c  # ni la pause ni toi (un changement de mode, une panne) : le suivi dira ce qu'il devient
    c = dict(c, state=now, status=s.get("status"), waitingFor=None, paused=paused, yours=by_hand and now == "stopped" and not paused)
    return dict(c, group=group_for(c))


def with_answers(slug, data, live):
    """La vue d'ensemble, sans les attentes auxquelles tu as déjà répondu. Le suivi ne repasse que chaque minute : sans
    cela, un enfant à qui tu viens d'écrire restait compté dans ce qui t'attend, sur toutes les pages sauf la sienne."""
    coord = dict(projects()).get(slug)
    if not coord or not isinstance(data, dict) or not isinstance(data.get("children"), list):
        return data

    def mtime(*parts):
        try:
            return os.path.getmtime(os.path.join(coord, *parts))
        except OSError:
            return 0
    written = mtime("overview.json")
    # updated : le début de la passe, qui lit les sessions d'abord et n'écrit la vue qu'à la fin. Il est à l'heure locale,
    # sans décalage : borné par la date du fichier, l'heure d'hiver ne le recule pas d'une heure.
    passed = max(event_epoch({"t": data.get("updated")}), written - 600) if data.get("updated") else written
    held, seen, kids, root = mtime("PAUSED"), None, [], project_roots().get(slug)
    # Une passe qui n'a pas pu lire les sessions répète ce que disait la dernière qui l'a pu : c'est l'heure de celle-là
    # qui compte. Écrite par un suivi plus ancien, elle ne la donne pas : seule une liste plus récente qu'elle la corrige.
    blind, read = data.get("sessions_available") is False, written
    last = data.get("sessions_at") if blind else None
    if isinstance(last, (int, float)) and 0 < last < written:
        read, passed = last, min(passed, last)
    hard = bool(held) and not read_text(os.path.join(coord, "PAUSED")).startswith("soft")
    for c in data["children"]:
        name = str(c.get("name") or "") if isinstance(c, dict) else ""
        waits = name and c.get("group") in ("En attente de toi", "Prêt pour relecture")  # i18n-ok : identifiants (groupes d'overview.json)
        if waits and blind and not c.get("sessionId") and root:
            c = dict(c, sessionId=(find_session(root, name, wait=False) or {}).get("sessionId"))
        if waits and c.get("sessionId") not in live:
            sid = c.get("sessionId")
            seen = sessions_since(read) if seen is None else seen
            s, paused = seen.get(sid), mtime("children", name, "PAUSED")
            # Dit bloqué par une liste plus récente que le message : c'est une nouvelle question, pas celle d'avant.
            since = max(passed, _SESS.get("from") or 0) if s and s.get("state") == "blocked" else passed
            on_way = not held and (reply_on_way(coord, name) or bool(sid) and took_up(sid, since - SEEN_LAG))
            c = answered_child(c, s, on_way, bool(paused), bool(mtime("children", name, "STOPPED")), hard and paused > written)
        kids.append(c)
    return dict(data, children=kids)


def with_asks(slug, data, wait=True):
    """La vue d'ensemble d'un projet, corrigée des demandes arrivées depuis la dernière passe du suivi, de tes réponses,
    et de ce que le coordinateur a pris en charge. wait : d'abord relire la liste des sessions si elle a plus d'une minute.
    Tout part ensuite de la même liste, pour que deux endroits de la page ne se contredisent pas."""
    root = project_roots().get(slug) if wait else None
    if root:
        coordinator_session(root)
    live = asks_of(slug)
    data = with_relay(slug, with_answers(slug, data, live))
    if not live or not isinstance(data, dict):
        return data, live
    data = dict(data)
    kids = []
    for c in data.get("children") or []:
        if c.get("sessionId") in live and c.get("group") != "Résolu":  # i18n-ok : identifiant (groupe d'overview.json)
            c = dict(c, group="En attente de toi", ask=len(live[c["sessionId"]]),  # i18n-ok : identifiant (groupe d'overview.json)
                     waitingFor=c.get("waitingFor") or "permission")
        kids.append(c)
    data["children"] = kids
    return data, live


ACTED_KEEP = 150  # secondes : le suivi repasse chaque minute ; au-delà, c'est sa vue qui fait foi
_ACTED = {}       # projet -> (instant, action, noms) : ce que tu viens de demander sur sa page


def stopped_children(coord, data):
    """Les enfants que « Relancer les enfants arrêtés » relance : arrêtés avant d'avoir fini (sans marque DONE)."""
    return [c["name"] for c in (data or {}).get("children") or []
            if isinstance(c, dict) and c.get("group") == "Arrêté" and c.get("name")  # i18n-ok : identifiant (groupe d'overview.json)
            and not os.path.exists(os.path.join(coord, "children", c["name"], "DONE"))]


# Le message qui relance un enfant mis en pause : le même mot pour mot que dans coord/resume-child.sh et les consignes.
RESUME_TEXT = N_("The pause is lifted: pick your task back up where you left off.")  # envoyé : _(RESUME_TEXT)
RESUME_TEXT_FR = "La pause est levée : reprends ta tâche là où tu l'as laissée."  # i18n-ok : identifiant (message déjà rangé dans une file ou une conversation)
RESUME_WAIT = 900  # comme dans coord/overview.py : une relance demandée sans effet depuis 15 min peut être redemandée


def is_resume(text):
    """Ce texte est-il le message de reprise ? (dans l'une ou l'autre langue : une file ou une conversation garde celle de son envoi)"""
    return text in (RESUME_TEXT, RESUME_TEXT_FR, _(RESUME_TEXT))  # i18n-ok : RESUME_TEXT vient de N_()


def resume_asked(coord, name):
    """Vrai si la relance de cet enfant en pause est demandée (marque RESUMING) depuis moins de RESUME_WAIT, et que son
    message de reprise n'a pas échoué dans la file : sinon on peut la redemander."""
    try:
        if time.time() - os.path.getmtime(os.path.join(coord, "children", name, "RESUMING")) >= RESUME_WAIT:
            return False
    except OSError:
        return False
    sent = [r for r in outbox(coord).get(name) or [] if is_resume(r.get("text"))]
    return not (sent and sent[-1].get("state") == "failed")


def child_mode(coord, name, default):
    """Le mode d'autorisation dans lequel tourne la session de cet enfant (children/<nom>/MODE), default s'il n'est pas noté."""
    try:
        with open(os.path.join(coord, "children", name, "MODE"), encoding="utf-8") as f:
            return f.read().strip() or default
    except OSError:
        return default


def paused_children(root, coord, data):
    """Les enfants mis en pause par une pause du projet et pas encore relancés : leur marque children/<nom>/PAUSED fait
    foi (comme DONE pour les arrêtés), la vue d'ensemble ne sert qu'à les nommer. Ceux qui finissent encore le tour
    commencé avant la pause en sont aussi : leur message de reprise attend la fin de ce tour dans la file, comme tout
    message à une session au travail. Sauf si le mode du projet a changé : la copie qui les relancera dans le nouveau
    mode ne peut partir qu'après ce tour, ils seront relancés une fois « en pause »."""
    want = project_mode(root) or "auto"
    out = []
    for c in (data or {}).get("children") or []:
        if not (isinstance(c, dict) and c.get("name") and SLUG.match(str(c["name"]))):
            continue
        name = c["name"]
        if not os.path.exists(os.path.join(coord, "children", name, "PAUSED")) or resume_asked(coord, name):
            continue
        busy = c.get("group") == "En cours" and c.get("state") == "working" and c.get("status") == "busy"  # i18n-ok : identifiant (groupe d'overview.json)
        if c.get("group") == "En pause" or (busy and child_mode(coord, name, want) == want):  # i18n-ok : identifiant (groupe d'overview.json)
            out.append(name)
    return out


def resume_paused(root, coord, name):
    """Relance un enfant en pause : note la demande (marque RESUMING, pour l'affichage), puis lui écrit le message de
    reprise. La marque « en pause » reste : le suivi la retire quand il voit ce message dans sa conversation. Retirée
    tout de suite, un passage du suivi tombé avant la reprise le tiendrait pour fini, et sa PR pourrait être fusionnée.
    Si le mode du projet a changé depuis son lancement, un message le ferait reprendre dans l'ancien : une copie de sa
    session repart dans le nouveau, avec le message de reprise (coord/relaunch-child.sh --paused).
    Si rien ne part, la demande est retirée : il reste en pause, rien n'est perdu. Renvoie (réussi, explication)."""
    asked = os.path.join(coord, "children", name, "RESUMING")
    if not os.path.exists(os.path.join(coord, "children", name, "PAUSED")):
        return False, _("%s is not paused.") % name
    if resume_asked(coord, name):
        return False, _("%s: its resume is already requested, it will resume as soon as the resume message reaches it.") % name
    try:
        with open(asked, "w", encoding="utf-8") as f:
            f.write("front\n")
    except OSError as err:
        return False, _("%s: %s") % (name, err)
    ok, why = write_or_copy(root, coord, name, _(RESUME_TEXT), "--paused")  # i18n-ok : RESUME_TEXT vient de N_()
    if not ok:
        try:
            os.remove(asked)
        except OSError:
            pass
        return False, _("%s: %s") % (name, why)
    return True, ""


def write_or_copy(root, coord, name, text, *copy_args):
    """Remet un enfant au travail par ce message. Si le mode du projet a changé depuis son lancement, un message le ferait
    reprendre dans l'ancien : une copie de sa session repart dans le nouveau, avec un message à elle
    (coord/relaunch-child.sh). Renvoie (réussi, explication)."""
    want = project_mode(root) or "auto"
    if child_mode(coord, name, want) == want:
        return say(root, coord, name, text)
    with _COPY_LOCK:
        if (coord, name) in _COPYING:
            return True, ""  # un autre appui la lance déjà : une seconde copie travaillerait dans le même dossier
        _COPYING.add((coord, name))
    try:
        rc, out = run_script(["bash", os.path.join(root, "coord", "relaunch-child.sh"), name, *copy_args], root, timeout=120)
        sessions(force=True)
    finally:
        with _COPY_LOCK:
            _COPYING.discard((coord, name))
    return rc == 0, " ".join(scrub(out).split())[-200:] or _("the restart in the new mode failed.")


_COPYING, _COPY_LOCK = set(), threading.Lock()


def resume_child(root, coord, name, force=True):
    """Relance un enfant qui n'est pas en pause. Arrêté ou en échec avant d'avoir fini, il reçoit un message qui le remet
    au travail ; sinon (il avait fini, ou son processus s'est endormi), coord/resume-child.sh rouvre seulement sa session.
    Renvoie (réussi, explication)."""
    s = find_session(root, name, force=force)
    if s is None and _SESS.get("lost"):
        return False, _("The list of sessions could not be read just now: try again in a moment.")
    unfinished = (s or {}).get("state") == "stopped" and not os.path.exists(os.path.join(coord, "children", name, "DONE"))
    if not (stopped_on_error(s) or unfinished and activity_of(s) in ("idle", "asleep")):
        launch(["bash", os.path.join(root, "coord", "resume-child.sh"), name], root)
        time.sleep(3)
        sessions(force=True)
        return True, ""
    if on_its_way(coord, name):
        return True, ""  # un second appui n'écrit pas deux fois
    return write_or_copy(root, coord, name, _(TASK_TEXT))  # i18n-ok : TASK_TEXT vient de N_()


def relaunch_children(slug, root, coord, data):
    """« Relancer les enfants » : les arrêtés et les enfants en pause reçoivent chacun le message qui les remet au travail.
    Renvoie (noms relancés, raisons des échecs)."""
    at, what, names, *_rest = _ACTED.get(slug) or (0, "", ())
    done = list(names) if what == "relance" and time.time() - at < ACTED_KEEP else []  # déjà demandés, d'une autre page
    failures = []
    paused = [n for n in paused_children(root, coord, data) if n not in done]
    stopped = [n for n in stopped_children(coord, data) if n not in done]
    _ACTED[slug] = (time.time(), "relance", done + paused + stopped, [])  # dit tout de suite : une copie prend des secondes
    held = lambda: os.path.exists(os.path.join(coord, "PAUSED"))  # la pause peut tomber pendant la boucle
    for name in paused:
        if held():
            break
        ok, why = resume_paused(root, coord, name)
        if ok:
            done.append(name)
        else:
            failures.append(why)
    if stopped:
        sessions(force=True)  # une lecture pour tous
    for name in stopped:
        if held():
            break
        if (find_session(root, name) or {}).get("state") in ("working", "blocked", "done"):
            done.append(name)  # reparti entre-temps : la vue d'ensemble a jusqu'à une minute de retard
            continue
        ok, why = resume_child(root, coord, name, force=False)
        if ok:
            done.append(name)
        else:
            failures.append(_("%s: %s") % (name, why))
    _ACTED[slug] = (time.time(), "relance", done, failures)
    return done, failures


def with_live(slug, coord, data):
    """La vue d'ensemble corrigée de ce que le suivi, qui ne repasse que chaque minute, n'a pas encore vu : la pause
    (son fichier fait foi), les enfants qui avaient fini avant d'être arrêtés, et ce que tu viens de demander. Sans
    cela, la page revue juste après « Lever la pause » montrait encore la pause et son bouton, comme si rien n'était
    parti."""
    if not isinstance(data, dict):
        return data
    data = dict(data, paused=os.path.exists(os.path.join(coord, "PAUSED")))
    if any(isinstance(c, dict) and c.get("group") == "Arrêté" for c in data.get("children") or []):  # i18n-ok : identifiant (groupe d'overview.json)
        relaunchable = set(stopped_children(coord, data))
        data["children"] = [dict(c, finished=c.get("name") not in relaunchable)
                            if isinstance(c, dict) and c.get("group") == "Arrêté" else c  # i18n-ok : identifiant (groupe d'overview.json)
                            for c in data.get("children") or []]
    # Les enfants en pause dont la relance est demandée : leur marque RESUMING fait foi, sans attendre le suivi.
    data["children"] = [dict(c, resuming=resume_asked(coord, c["name"]))
                        if isinstance(c, dict) and c.get("group") == "En pause" and SLUG.match(str(c.get("name") or "")) else c  # i18n-ok : identifiant (groupe d'overview.json)
                        for c in data.get("children") or []]
    at, what, names, *rest = _ACTED.get(slug) or (0, "", ())
    if time.time() - at < ACTED_KEEP:
        data["acted"] = {"what": what, "names": list(names), "failed": list(rest[0]) if rest else []}
    return data


# ---------------------------------------------------------------------------
# Arrêter, relancer, mettre en pause
# ---------------------------------------------------------------------------
def launch(cmd, cwd):
    """Lance une commande qui dure, sans attendre sa fin."""
    subprocess.Popen(cmd, cwd=cwd, env=tool_env(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


def stop_session(root, who):
    s = coordinator_session(root, force=True) if who == "coordinateur" else find_session(root, who, force=True)
    if s is None or s.get("kind") != "background" or not s.get("pid"):
        return False, _("This session is not running.")
    rc, out = claude(["stop", s["id"]], cwd=root, timeout=40)
    sessions(force=True)
    if rc != 0:
        return False, _("The stop did not complete: ") + " ".join(scrub(out).split())[:200]
    return True, _("Session stopped.")


def stop_by_hand(root, coord, who):
    """Comme stop_session, quand c'est toi qui arrêtes un enfant : sa marque STOPPED le dit au suivi (donc au coordinateur)
    et à coord/resume-child.sh --all, pour que rien ne le relance à ta place. Elle tombe dès qu'il repart."""
    if who == "coordinateur":
        return stop_session(root, who)
    mark = os.path.join(coord, "children", who, "STOPPED")
    had = os.path.exists(mark)
    try:  # avant l'arrêt : un passage du suivi peut tomber juste après
        open(mark, "w").close()
        os.utime(mark)
    except OSError:
        pass
    ok, why = stop_session(root, who)
    if not ok and not had and (find_session(root, who) or {}).get("pid"):
        clear_stopped(coord, who)  # l'arrêt a raté, il travaille encore
        return ok, why
    # Arrêté, ou déjà arrêté (une page en retard, un second appui) : dans les deux cas, tu ne veux pas qu'il reparte.
    drop_wake(coord, who, resume=True)
    try:  # en pause, sa reprise n'est plus demandée : le front la propose de nouveau
        os.remove(os.path.join(coord, "children", who, "RESUMING"))
    except OSError:
        pass
    return ok, why


def clear_stopped(coord, name, before=None):
    """Retire la marque « arrêté par toi », sauf si elle a été posée après before : tu viens de l'arrêter de nouveau."""
    mark = os.path.join(coord, "children", name, "STOPPED")
    try:
        if before is None or os.path.getmtime(mark) <= before:
            os.remove(mark)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Instructions et connaissances d'un projet
# ---------------------------------------------------------------------------
TEXT_MAX = 60000
UPLOAD_MAX = 30 * 1024 * 1024


def instructions_path(coord):
    return os.path.join(coord, "project", "INSTRUCTIONS.md")


def read_text(path, limit=TEXT_MAX):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(limit + 1)[:limit]
    except OSError:
        return ""


def write_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text.rstrip("\n") + "\n")
    os.replace(tmp, path)


def safe_name(raw):
    """Un nom de fichier sans chemin ni caractère piégé ; chaîne vide s'il n'en reste rien."""
    name = str(raw).encode("utf-8", "surrogateescape").decode("utf-8", "replace")
    name = os.path.basename(name.replace("\\", "/")).strip()
    name = re.sub(r"[\x00-\x1f\x7f/:*?\"<>|]", "-", name).lstrip(".").strip()
    return name[:120]


def add_knowledge(coord, filename, data, into=""):
    """Range un document dans les fichiers du projet, sans écraser un fichier du même nom. Renvoie son nom.

    into : sous-dossier où le ranger. Un dossier envoyé en entier arrive avec ses chemins (« docs/api/a.md ») :
    ses sous-dossiers sont recréés, chaque nom étant nettoyé.
    """
    raw = str(filename).encode("utf-8", "surrogateescape").decode("utf-8", "replace").replace("\\", "/")
    parts = [safe_name(x) for x in raw.split("/")]
    parts = [x for x in parts if x and x not in (".", "..")]
    if not parts:
        return ""
    name = parts[-1]
    base = os.path.join(coord, "knowledge", *([x for x in into.split("/") if x] + parts[:-1]))
    os.makedirs(base, exist_ok=True)
    stem, ext = os.path.splitext(name)
    final, n = name, 1
    while os.path.exists(os.path.join(base, final)):
        n += 1
        final = "%s-%d%s" % (stem, n, ext)
    tmp = os.path.join(base, "." + final + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, os.path.join(base, final))
    return final


def parse_multipart(ctype, body):
    """Champs et fichiers d'un formulaire d'envoi : ({nom: [valeurs]}, [(nom de fichier, contenu)])."""
    head = b"Content-Type: " + ctype.encode("latin-1", "replace") + b"\r\nMIME-Version: 1.0\r\n\r\n"
    msg = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(head + body)
    form, files = {}, []
    if not msg.is_multipart():
        return form, files
    for part in msg.iter_parts():
        name = part.get_param("name", header="content-disposition")
        filename = part.get_filename()
        data = part.get_payload(decode=True) or b""
        if filename:
            files.append((filename, data))
        elif name:
            form.setdefault(str(name), []).append(data.decode("utf-8", "replace"))
    return form, files


# ---------------------------------------------------------------------------
# Contexte d'un projet : instructions, mémoire, fichiers, artéfacts
# ---------------------------------------------------------------------------
MEMORY_HIDDEN = {"INSTRUCTIONS.md", "WORKFLOW_PROMPT.md"}  # rangés avec la mémoire, mais ce n'en est pas
MEMORY_INDEX_LIMIT = 16 * 1024  # au-delà, l'index de la mémoire coûte cher à relire à chaque démarrage
VIEW_MAX = 400000
CONTEXT_SKIP = {"node_modules", "__pycache__", ".git"}


def linked_sources(coord):
    """Dossiers et fichiers de ce Mac que la recherche lit sur place (kb/sources.txt), dans l'ordre du fichier."""
    out = []
    try:
        with open(os.path.join(coord, "kb", "sources.txt"), encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    out.append(os.path.abspath(os.path.expanduser(line)))
    except OSError:
        pass
    return out


def set_linked_sources(coord, paths):
    lines = [_("# Folders and files on this computer read in place by the search, one per line.")] + paths
    write_text(os.path.join(coord, "kb", "sources.txt"), "\n".join(lines))


def context_roots(coord):
    """Les endroits que le front laisse parcourir : {zone: (nom, dossier)}."""
    roots = {"memoire": (_("Memory"), os.path.join(coord, "project")),  # i18n-ok : zone = identifiant (adresses, formulaires)
             "fichiers": (_("Files"), os.path.join(coord, "knowledge")),  # i18n-ok : identifiant
             "artefacts": (_("Artifacts"), os.path.join(coord, "outputs"))}  # i18n-ok : identifiant
    for i, path in enumerate(linked_sources(coord)):
        roots["lie-%d" % i] = (os.path.basename(path.rstrip(os.sep)) or path, path)
    return roots


def hidden_here(zone, name):
    return name.startswith(".") or name in CONTEXT_SKIP or (
        zone == "memoire" and (name in MEMORY_HIDDEN or name.endswith((".new", ".tmp"))))


def resolve(coord, zone, rel):
    """Le chemin réel d'un élément d'une zone, ou None s'il en sort ou s'il est caché."""
    entry = context_roots(coord).get(zone)
    if not entry:
        return None
    base = os.path.realpath(entry[1])
    full = os.path.realpath(os.path.join(base, rel)) if rel else base
    if full != base and not full.startswith(base + os.sep):
        return None
    inside = os.path.relpath(full, base)
    if inside != "." and any(hidden_here(zone, part) for part in inside.split(os.sep)):
        return None
    return full if os.path.exists(full) else None


def list_dir(path, zone="", skipped=None):
    """Contenu d'un dossier : (dossiers, fichiers), par nom. skipped : reçoit les noms laissés de côté (pas de l'UTF-8)."""
    dirs, files = [], []
    try:
        with os.scandir(path) as it:
            for entry in it:
                if hidden_here(zone, entry.name):
                    continue
                if not memfile.utf8_name(entry.name):
                    if skipped is not None:
                        skipped.append(entry.name)
                    continue
                try:
                    st = entry.stat()
                    if entry.is_dir():
                        dirs.append({"name": entry.name, "mtime": st.st_mtime})
                    elif entry.is_file():
                        files.append({"name": entry.name, "size": st.st_size, "mtime": st.st_mtime})
                except OSError:
                    continue
    except OSError:
        pass
    dirs.sort(key=lambda d: d["name"].lower())
    files.sort(key=lambda f: f["name"].lower())
    return dirs, files


def tree(path, zone, rel="", budget=None, skipped=None):
    """Un dossier et ce qu'il contient, pour l'afficher en arbre : [{name, rel, mtime, dir, children}].

    Au-delà de 600 éléments la page deviendrait lourde : les dossiers suivants gardent children à None
    et s'ouvrent sur leur propre page. Aucune limite de nombre pour autant, seulement d'affichage.
    """
    budget = budget if budget is not None else [600]
    dirs, files = list_dir(path, zone, skipped)
    out = []
    for d in dirs:
        sub = (rel + "/" if rel else "") + d["name"]
        budget[0] -= 1
        kids = tree(os.path.join(path, d["name"]), zone, sub, budget, skipped) if budget[0] > 0 else None
        out.append({"name": d["name"], "rel": sub, "mtime": d["mtime"], "dir": True, "children": kids})
    for f in files:
        budget[0] -= 1
        out.append({"name": f["name"], "rel": (rel + "/" if rel else "") + f["name"], "mtime": f["mtime"],
                    "size": f["size"], "dir": False})
    return out


OUTPUTS_RECENT = 60     # les artefacts les plus récents montrés dans l'onglet Contexte ; les autres, par « Voir les … »
OUTPUTS_SECONDS = 5.0   # au-delà, le compte s'arrête et la page dit « plus de »


def outputs_info(base, keep=OUTPUTS_RECENT, seconds=OUTPUTS_SECONDS):
    """Les artefacts : {recent (les plus récents, du plus récent au plus ancien), files, dirs, size, complete}.
    Tous les fichiers sont comptés, quel que soit leur nombre ; seule la liste montrée est bornée."""
    recent, files, dirs, size, end = [], 0, 0, 0, time.time() + seconds
    skipped = 0  # noms qui ne sont pas de l'UTF-8
    for dirpath, dirnames, filenames in os.walk(base):
        skipped += sum(1 for n in dirnames + filenames if not n.startswith(".") and not memfile.utf8_name(n))
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and memfile.utf8_name(d)]
        dirs += len(dirnames)
        for fn in filenames:
            if fn.startswith(".") or not memfile.utf8_name(fn):
                continue
            full = os.path.join(dirpath, fn)
            try:
                st = os.stat(full)
            except OSError:
                continue
            files += 1
            size += st.st_size
            item = (st.st_mtime, full)
            if len(recent) < keep:
                heapq.heappush(recent, item)
            elif item > recent[0]:
                heapq.heapreplace(recent, item)
        if time.time() > end:
            break
    else:
        end = None
    out = []
    for mtime, full in sorted(recent, reverse=True):
        rel = os.path.relpath(full, base)
        try:
            fsize = os.stat(full).st_size
        except OSError:
            continue
        out.append({"rel": rel, "name": os.path.basename(full), "by": rel.split(os.sep)[0] if os.sep in rel else "",
                    "size": fsize, "mtime": mtime})
    return {"recent": out, "files": files, "dirs": dirs, "size": size, "complete": end is None, "skipped": skipped}


def count_entries(paths, seconds=2.0):
    """Nombre de fichiers et de dossiers sous ces chemins ; (nombre, complet ?)."""
    total, end = 0, time.time() + seconds
    for base in paths:
        for _dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in CONTEXT_SKIP]
            total += len(dirnames) + sum(1 for fn in filenames if not fn.startswith("."))
            if time.time() > end:
                return total, False
    return total, True


FORM_ASKED = {}       # (projet, fichier ou « * ») -> instant de la demande de remise en forme faite au coordinateur
FORM_WAIT = 15 * 60   # le temps de le laisser faire avant de reproposer le bouton


def form_asked(slug, name="*"):
    """Depuis combien de secondes une remise en forme a été demandée pour ce fichier (ou pour toute la mémoire) ;
    None s'il n'y en a pas en cours."""
    ago = time.time() - max(FORM_ASKED.get((slug, name), 0), FORM_ASKED.get((slug, "*"), 0))
    return ago if ago < FORM_WAIT else None


def coordinator_ask(root):
    """Comment le front peut joindre le coordinateur : send (il tourne), start (à démarrer), terminal (pas joignable d'ici)."""
    act = activity_of(coordinator_session(root)) if root else "none"
    return "terminal" if act == "terminal" else ("start" if act == "none" else "send")


def form_request(coord, todo):
    """La consigne envoyée au coordinateur pour remettre en forme des fichiers de mémoire. todo : {fichier: [écarts]}."""
    which = _("this file") if len(todo) == 1 else _("these %d files") % len(todo)
    lines = "\n".join(_("- %s: %s") % (name, _("; ").join(todo[name])) for name in sorted(todo))
    return (_("Reformat %s of the project memory (folder %s), without changing its meaning or losing information:\n%s\n"
              "%s\n"
              "Keep each file's name. For a file with no header, give it the type that fits and a description, writing "
              "the header directly into the file, without the modified line: the date is set by itself when the file is "
              "written, no need to read the memory tool. "
              "Invent neither my words nor a date: if a feedback note does not have my exact words, look for them in the "
              "memory and in our thread; if you cannot find them, leave that file alone and ask me for them in your thread. "
              "Every write is checked. Finish with coord/memory.sh check, then confirm in one line what you changed.")
            % (which, os.path.join(coord, "project"), lines, memfile.FORM))


def memory_forms(coord, files):
    """Ajoute à chaque fichier de mémoire son type, son sujet et ce qui s'écarte de la forme convenue."""
    try:
        memfile.fill_dates(coord)  # un fichier posé sans date reçoit celle de son écriture
        forms = memfile.overview(coord)
    except OSError:
        forms = {}
    for f in files:
        f.update(forms.get(f["name"]) or {})
    return files


def context_info(coord):
    """Tout ce que montre l'onglet Contexte."""
    lost_memory, lost_files = [], []
    _dirs, memory = list_dir(os.path.join(coord, "project"), "memoire", lost_memory)
    memory.sort(key=lambda f: (f["name"] != "MEMORY.md", f["name"].lower()))
    memory_forms(coord, memory)
    nodes = tree(os.path.join(coord, "knowledge"), "fichiers", skipped=lost_files)
    base = os.path.join(coord, "outputs")
    arts = outputs_info(base)
    linked = []
    for i, path in enumerate(linked_sources(coord)):
        linked.append({"zone": "lie-%d" % i, "name": os.path.basename(path.rstrip(os.sep)) or path, "short": short_path(path),
                       "exists": os.path.exists(path), "dir": os.path.isdir(path)})
    total, complete = count_entries([os.path.join(coord, "knowledge")])
    lines = [ln for ln in read_text(instructions_path(coord)).splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    return {"memory": memory, "tree": nodes, "outputs": arts["recent"], "outputs_total": arts["files"],
            "outputs_size": arts["size"], "linked": linked, "index_limit": MEMORY_INDEX_LIMIT,
            "total": total + arts["files"] + arts["dirs"], "complete": complete and arts["complete"], "instructions": len(lines),
            "skipped": {"memory": len(lost_memory), "files": len(lost_files), "outputs": arts["skipped"]}}


def looks_like_text(path):
    try:
        with open(path, "rb") as f:
            head = f.read(4096)
    except OSError:
        return False
    if b"\x00" in head:
        return False
    try:
        head.decode("utf-8")
        return True
    except UnicodeDecodeError as exc:
        return exc.start > len(head) - 4  # coupé au milieu d'un caractère : c'est quand même du texte


def to_trash(coord, full):
    trash = os.path.join(coord, "corbeille")  # i18n-ok : identifiant (nom de dossier rangé sur le disque)
    os.makedirs(trash, exist_ok=True)
    os.replace(full, os.path.join(trash, time.strftime("%Y%m%d-%H%M%S-") + os.path.basename(full)))


def import_memory(coord, items, replace):
    """Range des fichiers de mémoire dans le projet. items : [(nom, contenu)]. Renvoie les lignes du compte rendu.

    Un fichier du même nom n'est remplacé que si tu l'as demandé (l'ancien part à la corbeille du projet) ;
    sinon le nouveau prend un nom voisin. L'index MEMORY.md reçoit une ligne par fichier qu'il ne cite pas
    encore, pour que le coordinateur sache qu'ils existent.
    """
    base = os.path.join(coord, "project")
    os.makedirs(base, exist_ok=True)
    report, added, index_replaced = [], [], False
    for raw, data in items:
        name = safe_name(raw)
        ext = os.path.splitext(name)[1].lower()
        if not name or ext not in (".md", ".txt"):
            report.append(_("%s: ignored, only .md and .txt files count as memory.") % (safe_name(raw) or _("unnamed file")))
            continue
        if name in MEMORY_HIDDEN:
            report.append(_("%s: ignored, this file is set elsewhere (Instructions, Settings).") % name)
            continue
        if b"\x00" in data[:4096]:
            report.append(_("%s: ignored, it is not text.") % name)
            continue
        target = os.path.join(base, name)
        if os.path.exists(target):
            blank = name == "MEMORY.md" and not [ln for ln in read_text(target).splitlines()
                                                 if ln.strip() and not ln.lstrip().startswith("#")]
            if blank:  # l'index d'origine, encore vide : rien à perdre
                os.remove(target)
                report.append(_("MEMORY.md: the project index was still empty, it is replaced."))
                index_replaced = True
            elif replace:
                to_trash(coord, target)
                report.append(_("%s: replaced, the old one is in the project trash.") % name)
                index_replaced = index_replaced or name == "MEMORY.md"
            else:
                stem, n = os.path.splitext(name)[0], 1
                while os.path.exists(target):
                    n += 1
                    name = "%s-%d%s" % (stem, n, ext)
                    target = os.path.join(base, name)
                report.append(_("%s: added under this name, a file of the same name already existed.") % name)
        else:
            report.append(_("%s: added.") % name)
        tmp = os.path.join(base, "." + name + ".tmp")
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, target)
        added.append(name)
    index = os.path.join(base, "MEMORY.md")
    if added and not index_replaced:
        filed = [n for n in added if n != "MEMORY.md" and memfile.index_line(coord, n)]  # en règle : rangés sous leur rubrique
        if filed:
            report.append(i18n.form(len(filed), "MEMORY.md: %d file filed in the index, under its heading.",
                                    "MEMORY.md: %d files filed in the index, under their heading.") % len(filed))
        known = read_text(index, VIEW_MAX)
        missing = [n for n in added if n != "MEMORY.md" and n not in known]
        if missing:
            block = _("\n\n## Imported on %s\n\n%s\n") % (time.strftime(_("%m/%d/%Y")),
                                                       "\n".join(_("- `%s`: imported memory file, to read when needed.") % n for n in missing))
            write_text(index, known.rstrip("\n") + block)
            report.append(i18n.form(len(missing), "MEMORY.md: %d file added to the index.",
                                    "MEMORY.md: %d files added to the index.") % len(missing))
    return report


def context_page(slug, coord, note=""):
    info = context_info(coord)
    root = project_roots().get(slug)
    if any(f.get("forme") for f in info["memory"]):  # de quoi proposer la remise en forme par le coordinateur
        info["ask"], info["asked"] = coordinator_ask(root), form_asked(slug)
    if root:
        try:
            info["rag"] = rag_info(root, coord)
        except Exception:
            info["rag"] = None
    try:
        info["consolidate"] = dict(consolidate_info(coord), asked=consolidate_asked(slug))
    except OSError:
        info["consolidate"] = None
    return ui.context(slug, info, TOKEN, global_info(), note)


# ---------------------------------------------------------------------------
# Recherche dans la base (RAG) : son état, sa mise à jour, Ollama
# ---------------------------------------------------------------------------
# kb cherche par mots-clés (SQLite, toujours là) et par le sens (des vecteurs calculés en local par Ollama). Le front
# tient la base de chaque projet à jour, vecteurs compris, rouvre Ollama s'il ne répond plus (si tu le permets), et dit
# dans l'onglet Contexte si la recherche marche, avec de quoi la relancer.
KB_EVERY = 600         # secondes : la base de chaque projet est remise à jour au moins aussi souvent, vecteurs compris
KB_RETRY = 180         # une mise à jour qui a laissé des vecteurs à calculer est relancée après ce délai
KB_HEALTH_TTL = 300    # l'état lu par « kb health » vaut ce temps-là (il essaie les deux recherches pour de vrai)
OLLAMA_RETRY = 600     # Ollama est rouvert au plus une fois par ce délai
OLLAMA_APP = "/Applications/Ollama.app"
RAG_SETTINGS = os.path.join(FRONT, "rag.json")
OLLAMA_ENABLE = "sudo systemctl enable --now ollama"  # à taper par toi : le front n'a pas ce droit
_KB = {}               # dossier de coordination -> {"t": instant de la lecture, "health": état}
_KB_RUN = {}           # dossier de coordination -> instant du dernier lancement d'une mise à jour
_OLLAMA = {"started": 0.0, "pull": None}
_KB_LOCK = threading.Lock()


def rag_settings():
    d = read_json(RAG_SETTINGS)
    return {"auto_ollama": not (isinstance(d, dict) and d.get("auto_ollama") is False)}


def save_rag_settings(**changes):
    d = rag_settings()
    d.update(changes)
    write_text(RAG_SETTINGS, json.dumps(d))


def ollama_bin():
    """Le programme ollama : dans le PATH, à ses places habituelles ou dans l'application ; None s'il n'y est pas."""
    extra = os.pathsep.join(["/usr/local/bin", "/opt/homebrew/bin", os.path.join(OLLAMA_APP, "Contents", "Resources")])
    return shutil.which("ollama", path=tool_env().get("PATH", "") + os.pathsep + extra)


def ollama_installed():
    return os.path.isdir(OLLAMA_APP) or bool(ollama_bin())


def ollama_unit():
    """Sous Linux, l'installateur d'Ollama crée un service système, avec son utilisateur et ses modèles : un
    « ollama serve » lancé ici n'aurait pas les modèles et prendrait le port du service. Vrai si ce service existe."""
    if not sys.platform.startswith("linux"):
        return False
    try:
        return subprocess.run(["systemctl", "cat", "ollama.service"], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def ollama_start():
    """Ouvre Ollama sans fenêtre : l'application si elle est là, sinon « ollama serve ». Vrai si c'est lancé. Rien
    quand Ollama est un service du système."""
    if ollama_unit():
        return False
    _OLLAMA["started"] = time.time()
    try:
        if os.path.isdir(OLLAMA_APP):
            return subprocess.run(["open", "-g", "-a", OLLAMA_APP], timeout=20, capture_output=True).returncode == 0
        b = ollama_bin()
        if b:
            launch([b, "serve"], HOME)
            return True
    except (OSError, subprocess.SubprocessError):
        pass
    return False


def ollama_pull(model):
    """Télécharge le modèle de la recherche par le sens, en arrière-plan. Vrai si c'est lancé."""
    b = ollama_bin()
    if not b or not model or ollama_pulling():
        return False
    try:
        proc = subprocess.Popen([b, "pull", model], cwd=HOME, env=tool_env(), stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return False
    _OLLAMA["pull"] = (model, proc)
    threading.Thread(target=proc.wait, daemon=True).start()
    return True


def ollama_pulling():
    """Le modèle en cours de téléchargement, ou ''."""
    p = _OLLAMA.get("pull")
    return p[0] if p and p[1].poll() is None else ""


def kb_health(root, coord, fresh=False):
    """L'état de la base du projet (« kb health »), relu au plus toutes les KB_HEALTH_TTL secondes sauf si fresh ;
    {"error": …} si elle ne répond pas."""
    with _KB_LOCK:
        got = _KB.get(coord)
    if got and not fresh and not got.get("stale") and time.time() - got["t"] < KB_HEALTH_TTL:
        return got["health"]
    rc, out = run_script(["bash", os.path.join(root, "coord", "kb.sh"), "health"], root, timeout=60)
    h = None
    if rc == 0:
        for line in reversed(out.strip().splitlines()):
            if line.startswith("{"):
                try:
                    h = json.loads(line)
                except ValueError:
                    pass
                break
    if not isinstance(h, dict):
        h = {"error": " ".join(scrub(out).split())[-300:] or _("no answer")}
    with _KB_LOCK:
        _KB[coord] = {"t": time.time(), "health": h}
    return h


def kb_cached(coord):
    """Le dernier état connu de la base, sans rien lancer (pour les pages) ; None s'il n'y en a pas encore."""
    with _KB_LOCK:
        got = _KB.get(coord)
    return dict(got["health"], checked=got["t"]) if got else None


def kb_progress(coord):
    """Où en est la mise à jour de la base, lu dans kb/state.json : {running, phase, done, todo, started, ended, error}."""
    st = read_json(os.path.join(coord, "kb", "state.json"))
    st = st if isinstance(st, dict) else {}
    pid = st.get("pid")
    alive = False
    if isinstance(pid, int) and not st.get("ended"):
        try:
            os.kill(pid, 0)
            alive = True
        except OSError:
            alive = False
    return dict(st, running=alive)


def kb_update(root, coord):
    """Lance la mise à jour de la base (index et vecteurs) en arrière-plan, en priorité basse. kb n'en laisse tourner
    qu'une à la fois : une seconde demande s'arrête aussitôt."""
    _KB_RUN[coord] = time.time()
    launch(["nice", "-n", "10", "bash", os.path.join(root, "coord", "kb.sh"), "index"], root)


def kb_rebuild(root, coord):
    """Range la base à la corbeille du projet et la reconstruit. (réussi, raison)."""
    if kb_progress(coord)["running"]:
        return False, _("An update of the base is running: wait for it to finish, then rebuild.")
    moved = False
    for suffix in ("", "-wal", "-shm"):
        path = os.path.join(coord, "kb", "index.sqlite" + suffix)
        if os.path.exists(path):
            to_trash(coord, path)
            moved = True
    with _KB_LOCK:
        _KB.pop(coord, None)
    kb_update(root, coord)
    return True, (_("The old base is in the project trash. The new one is being built: keyword search comes back as soon as "
                    "the files are read, search by meaning once the vectors are computed.") if moved else
                  _("There was no base yet: it is being built."))


def kb_tend(root, coord, now=None):
    """Un passage du suivi de la base d'un projet. Renvoie ce qui a été fait : error, ollama, running, update ou idle."""
    now = now or time.time()
    h = kb_health(root, coord)
    if h.get("error"):
        return "error"
    if (not h.get("semantic_off") and not h.get("ollama") and rag_settings()["auto_ollama"] and ollama_installed()
            and now - _OLLAMA["started"] >= OLLAMA_RETRY and not ollama_unit()):
        ollama_start()
        with _KB_LOCK:
            _KB.pop(coord, None)  # à relire au prochain passage, Ollama ouvert
        return "ollama"
    if kb_progress(coord)["running"]:
        return "running"
    last = _KB_RUN.get(coord, 0)
    behind = h.get("semantic") and (h.get("vectors") or 0) < (h.get("wanted") or 0)
    if now - last >= KB_EVERY or (behind and now - last >= KB_RETRY):
        kb_update(root, coord)
        with _KB_LOCK:
            if coord in _KB:
                _KB[coord]["stale"] = True  # relue au prochain passage ; t reste l'heure de la dernière lecture
        return "update"
    return "idle"


def kb_worker():
    """Tient à jour la base de chaque projet (index et vecteurs) et rouvre Ollama s'il ne répond plus. Ne s'arrête jamais."""
    time.sleep(90)
    while True:
        try:
            roots, found = project_roots(), projects()
        except Exception:
            roots, found = {}, []
        for slug, coord in found:
            root = roots.get(slug)
            try:  # un projet en erreur ne prive pas les suivants de leur passage
                if root and os.path.isfile(os.path.join(root, "coord", "kb.sh")):
                    kb_tend(root, coord)
            except Exception:
                pass
        time.sleep(60)


def rag_state(h, progress=None, installed=True, pulling="", auto=True, unit=False):
    """Ce que la page dit de la recherche : {kind, title, text, actions, pct}. kind : ok, watch, bad, run ou none ;
    actions : ollama, modele, maj, reconstruire. unit : Ollama est un service du système, command dit comment le lancer."""
    progress = progress or {}
    if not h:
        return {"kind": "none", "title": _("Search state not read yet"), "actions": ["verifier"], "pct": None,
                "text": _("The front reads it within a few minutes, or right now with Check.")}
    if h.get("error"):
        return {"kind": "bad", "title": _("The knowledge base does not answer"), "actions": ["reconstruire"], "pct": None,
                "text": _("Error: %s. If it persists, rebuild the base.") % h["error"]}
    if h.get("keywords") is False:
        return {"kind": "bad", "title": _("Search does not work"), "actions": ["reconstruire"], "pct": None,
                "text": _("Keyword search failed (%s): the base is probably damaged. Rebuild it.") % (h.get("keywords_error") or "?")}
    want, have = h.get("wanted") or 0, h.get("vectors") or 0
    pct = min(100, int(100 * have / want)) if want else 100
    if not h.get("passages"):
        return {"kind": "none", "title": _("The base is empty"), "actions": ["maj"], "pct": None,
                "text": _("Nothing to search yet: the memory, files and artifacts enter it as soon as there are some.")}
    running = progress.get("running")
    if h.get("semantic_off"):
        return {"kind": "watch", "title": _("Search by keywords only"), "actions": [], "pct": None,
                "text": _("Search by meaning is turned off for this project (kb/embed-model file).")}
    if not h.get("ollama"):
        if unit:
            return {"kind": "watch", "title": _("Search by keywords only: Ollama is stopped"), "actions": [], "pct": pct,
                    "text": _("Ollama is a service of this system: start it in a terminal with the command below."),
                    "command": OLLAMA_ENABLE}
        if not installed:
            text = _("Ollama is not installed: install it from ollama.com, then the model with: ollama pull bge-m3.")
        elif auto:
            text = _("Ollama is not responding: the front opens it again by itself within ten minutes. You can open it now.")
        else:
            text = _("Ollama is not responding: open it to search by meaning as well.")
        return {"kind": "watch", "title": _("Search by keywords only: Ollama is not responding"),
                "actions": ["ollama"] if installed else [], "pct": pct, "text": text}
    if not h.get("semantic"):
        if pulling:
            return {"kind": "run", "title": _("Installing the model %s") % pulling, "actions": [], "pct": pct,
                    "text": _("Search by meaning starts once it is downloaded (about 1 GB).")}
        missing = "ollama pull" in (h.get("semantic_why") or "")
        return {"kind": "watch", "title": _("Search by keywords only"), "actions": ["modele"] if missing else ["maj"],
                "pct": pct, "text": h.get("semantic_why") or ""}
    if have < want:
        if running:
            done, todo = progress.get("done") or 0, progress.get("todo") or 0
            if todo:
                text = (_("%s of %s new passages computed. Search by meaning already uses the ones that are done.")
                        % (i18n.thousands(done), i18n.thousands(todo)))
            elif progress.get("phase") == "vectors":
                text = (_("%s passages left to compute. Search by meaning already uses the ones that are done.")
                        % i18n.thousands(want - have))
            else:
                text = _("The files are being read.")
            return {"kind": "run", "title": _("Computing the vectors: %s") % i18n.percent(pct), "actions": [], "pct": pct, "text": text}
        return {"kind": "watch", "title": _("Search by meaning covers %s of the base") % i18n.percent(pct), "actions": ["maj"],
                "pct": pct, "text": _("The rest is computed at the next update, within a few minutes, or right now.")}
    return {"kind": "ok", "title": _("Search works fully"), "actions": [], "pct": 100,
            "text": _("By keywords and by meaning, on %s passages.") % i18n.thousands(h.get("passages") or 0)}


def rag_info(root, coord):
    """Tout ce que l'onglet Contexte montre de la recherche."""
    h = kb_cached(coord)
    if h is None:  # la première fois (le suivi ne passe qu'une minute et demie après le démarrage du front)
        kb_health(root, coord)
        h = kb_cached(coord)
    progress = kb_progress(coord)
    unit = ollama_unit()
    state = rag_state(h, progress, ollama_installed(), ollama_pulling(), rag_settings()["auto_ollama"], unit)
    if progress.get("error") and not progress.get("running") and state["kind"] != "bad":
        state["last_error"] = progress["error"]
    return {"health": h, "progress": progress, "state": state, "auto": rag_settings()["auto_ollama"],
            "installed": ollama_installed(), "unit": unit}


# ---------------------------------------------------------------------------
# Tri des artefacts : ce qui encombre sans rien apprendre, à la corbeille du projet
# ---------------------------------------------------------------------------
TRI_TEMP = re.compile(r"^(?:tmp|temp|scratch|cache|[\w.-]+[-_]tmp|tmp[-_][\w.-]+)$", re.I)
TRI_CACHE = {"__pycache__", "node_modules", "venv", "coverage"}
TRI_RAW = ("*.log", "*.heapsnapshot", "*.heapprofile", "*.cpuprofile", "*.pyc", "*.map", "*.tsbuildinfo", "*.trace")
TRI_DATA_EXT = (".json", ".jsonl", ".ndjson", ".csv", ".tsv", ".xml", ".state")
TRI_DATA_MAX = 64 * 1024     # des données plus grosses sont des mesures brutes (kb les laisse aussi hors de la base)
TRI_FRESH = 600              # un fichier écrit il y a moins de 10 minutes sert peut-être encore : laissé de côté
TRI_SECONDS = 25             # au-delà, l'examen s'arrête et la page le dit
TRI_HASH_MAX = 64 * 1024 * 1024
TRI_BULK = 200               # un dossier d'au moins autant de fichiers de données : des états ou des mesures en masse


def busy_children(coord):
    """Les enfants pas encore résolus : leurs dossiers d'artefacts et leur mémoire de tâche ne sont pas touchés."""
    data = read_json(os.path.join(coord, "overview.json")) or {}
    return sorted({c["name"] for c in data.get("children") or [] if isinstance(c, dict) and c.get("name")
                   and c.get("group") != "Résolu"})  # i18n-ok : identifiant (groupe d'overview.json)


def _folder_size(path, end):
    """(fichiers, octets, date du fichier le plus récent) d'un dossier."""
    count = size = 0
    newest = 0.0
    for dirpath, __, filenames in os.walk(path):
        for fn in filenames:
            try:
                st = os.lstat(os.path.join(dirpath, fn))
            except OSError:
                continue
            size += st.st_size
            count += 1
            newest = max(newest, st.st_mtime)
        if time.time() > end:
            break
    return count, size, newest


def _digest(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def tri_scan(coord, busy=(), now=None, seconds=TRI_SECONDS):
    """Ce que le tri propose de ranger dans les artefacts : {groups, count, size, complete, busy}.
    groups : [{id, kind (temp, cache, raw, bulk, dup), label, count, size, paths, where}] ; temp : un dossier temporaire
    entier ; cache : tous les caches (__pycache__, node_modules…) ; raw : les journaux et données brutes (where : les dossiers
    d'artefacts qui en ont le plus, avec leur taille) ; bulk : les fichiers de données des dossiers qui en ont au moins
    TRI_BULK (where : par dossier d'artefacts ; les autres fichiers de ces dossiers restent) ; dup : les copies exactes d'un
    fichier (la plus ancienne reste). Les dossiers des enfants en cours et les fichiers écrits ces dix dernières minutes ne sont pas proposés."""
    base = os.path.join(coord, "outputs")
    now, end = now or time.time(), time.time() + seconds
    busy = set(busy)
    temp, caches, raw, bulk, by_size, kept, complete = [], [], {}, {}, {}, set(), True
    for dirpath, dirnames, filenames in os.walk(base):
        rel_dir = os.path.relpath(dirpath, base)
        rel_dir = "" if rel_dir == "." else rel_dir
        top = rel_dir.split(os.sep)[0] if rel_dir else ""
        keep = []
        for d in sorted(dirnames):
            if d.startswith(".") or not memfile.utf8_name(d) or os.path.islink(os.path.join(dirpath, d)):
                continue
            if not rel_dir and d in busy:
                kept.add(d)
            elif d in TRI_CACHE or TRI_TEMP.match(d):
                count, size, newest = _folder_size(os.path.join(dirpath, d), end)
                if count and now - newest >= TRI_FRESH:  # un fichier écrit il y a peu : le dossier sert encore
                    rel = os.path.join(rel_dir, d)
                    if d in TRI_CACHE:
                        caches.append((rel, count, size))
                    else:
                        temp.append({"id": "t:" + rel, "kind": "temp", "label": rel, "count": count, "size": size, "paths": [rel]})
            else:
                keep.append(d)
        dirnames[:] = keep
        in_bulk = sum(1 for fn in filenames if os.path.splitext(fn)[1].lower() in TRI_DATA_EXT) >= TRI_BULK
        for fn in filenames:
            full = os.path.join(dirpath, fn)
            if fn.startswith(".") or not memfile.utf8_name(fn) or os.path.islink(full):
                continue
            try:
                st = os.stat(full)
            except OSError:
                continue
            if now - st.st_mtime < TRI_FRESH:
                continue
            rel = os.path.join(rel_dir, fn)
            ext = os.path.splitext(fn)[1].lower()
            if any(fnmatch.fnmatch(fn, p) for p in TRI_RAW) or (ext in TRI_DATA_EXT and st.st_size > TRI_DATA_MAX):
                raw.setdefault(top, []).append((rel, st.st_size))
            elif in_bulk and ext in TRI_DATA_EXT:
                bulk.setdefault(top, []).append((rel, st.st_size))
            elif st.st_size > 0:
                by_size.setdefault(st.st_size, []).append((st.st_mtime, rel, full))
        if time.time() > end:
            complete = False
            break
    dup_paths, dup_size = [], 0
    for size, files in sorted(by_size.items(), key=lambda kv: -kv[0]):
        if len(files) < 2 or size > TRI_HASH_MAX:
            continue
        if time.time() > end:
            complete = False
            break
        same = {}
        for mtime, rel, full in sorted(files):
            try:
                same.setdefault(_digest(full), []).append(rel)
            except OSError:
                continue
        for rels in same.values():
            dup_paths += rels[1:]  # la plus ancienne reste
            dup_size += size * (len(rels) - 1)
    groups = sorted(temp, key=lambda g: -g["size"])
    if caches:
        groups.append({"id": "cache", "kind": "cache", "label": "", "count": sum(c for __, c, __ in caches),
                       "size": sum(s for __, __, s in caches), "paths": [r for r, __, __ in caches], "where": []})
    if raw:
        where = sorted(((top, sum(s for __, s in files)) for top, files in raw.items()), key=lambda t: -t[1])
        groups.append({"id": "raw", "kind": "raw", "label": "", "count": sum(len(f) for f in raw.values()),
                       "size": sum(s for __, s in where), "paths": [r for files in raw.values() for r, __ in files], "where": where})
    if bulk:
        where = sorted(((top, sum(s for __, s in files)) for top, files in bulk.items()), key=lambda t: -t[1])
        groups.append({"id": "bulk", "kind": "bulk", "label": "", "count": sum(len(f) for f in bulk.values()),
                       "size": sum(s for __, s in where), "paths": [r for files in bulk.values() for r, __ in files],
                       "where": where, "dirs": len({os.path.dirname(r) for files in bulk.values() for r, __ in files})})
    if dup_paths:
        groups.append({"id": "dup", "kind": "dup", "label": "", "count": len(dup_paths), "size": dup_size, "paths": dup_paths})
    return {"groups": groups, "count": sum(g["count"] for g in groups), "size": sum(g["size"] for g in groups),
            "complete": complete, "busy": sorted(kept)}


def tri_apply(coord, ids, busy=(), now=None):
    """Range à la corbeille du projet ce que le tri propose, pour les groupes choisis (examinés à nouveau : un fichier
    changé entre-temps n'est plus proposé). Rien n'est effacé. Renvoie (fichiers, octets, dossier de la corbeille)."""
    scan = tri_scan(coord, busy, now)
    base = os.path.realpath(os.path.join(coord, "outputs"))
    trash = os.path.join(coord, "corbeille", time.strftime("%Y%m%d-%H%M%S-") + "tri")  # i18n-ok : identifiants (dossiers rangés sur le disque)
    count = size = 0
    for g in scan["groups"]:
        if g["id"] not in ids:
            continue
        for rel in g["paths"]:
            full = os.path.join(base, rel)
            real = os.path.realpath(full)
            if not real.startswith(base + os.sep) or not os.path.exists(full):
                continue
            target = os.path.join(trash, rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            os.replace(full, target)
        count += g["count"]
        size += g["size"]
    return count, size, trash if count else ""


# ---------------------------------------------------------------------------
# Consolidation de la mémoire : demandée au coordinateur
# ---------------------------------------------------------------------------
CONSOLIDATE_TASKS = 20      # conseillée à partir de ce nombre de mémoires de tâches finies, ou d'un index au-delà de sa limite
                            # (ce que la consolidation règle ; les fichiers par thème qu'elle laisse ne comptent pas)
CONSOLIDATE_ASKED = {}      # projet -> instant de la demande faite au coordinateur
CONSOLIDATE_WAIT = 60 * 60  # le temps de le laisser faire avant de reproposer le bouton


def consolidate_asked(slug):
    """Depuis combien de secondes la consolidation a été demandée, ou None s'il n'y en a pas en cours."""
    ago = time.time() - CONSOLIDATE_ASKED.get(slug, 0)
    return ago if ago < CONSOLIDATE_WAIT else None


def consolidate_info(coord):
    """Ce que la consolidation aurait devant elle : {files, tasks_done, tasks_busy, index_size, index_pct, advised}."""
    names = [n for n in memfile.names(coord) if n != memfile.INDEX]
    busy = {os.path.basename(memfile.task_path(coord, c)) for c in busy_children(coord)}
    tasks = [n for n in names if n.startswith("tache-")]  # i18n-ok : préfixe des mémoires de tâche (identifiant)
    try:
        index_size = os.path.getsize(os.path.join(coord, "project", memfile.INDEX))
    except OSError:
        index_size = 0
    pct = int(100 * index_size / MEMORY_INDEX_LIMIT) if MEMORY_INDEX_LIMIT else 0
    done = [n for n in tasks if n not in busy]
    return {"files": len(names), "tasks_done": len(done), "tasks_busy": sorted(n for n in tasks if n in busy),
            "index_size": index_size, "index_pct": pct, "advised": len(done) >= CONSOLIDATE_TASKS or pct >= 100}


def consolidate_request(coord, info):
    """La consigne envoyée au coordinateur pour consolider la mémoire du projet."""
    busy = ", ".join(info["tasks_busy"]) if info["tasks_busy"] else _("none")
    return (_("Consolidate the project memory (folder %s): %d files, of which %d memories of finished tasks (tache-….md), and "
              "the MEMORY.md index is at %s of its limit.\n"
              "- Group the memories of finished tasks by theme into a few files of type project, one per theme, written with "
              "coord/memory.sh new. Keep what the next tasks still need: decisions and their reasons, conventions, pitfalls met "
              "and how they were solved, references (PRs, files, commands). Drop the step-by-step story, already in git and in "
              "the PRs.\n"
              "- Leave alone the memories of the tasks still in progress (%s), the feedback files (my exact words stay as they "
              "are) and the reference files.\n"
              "- Each file you have merged goes to the project trash with coord/memory.sh archive <name>: it removes its index "
              "line too. Never delete a file yourself.\n"
              "- Then rewrite MEMORY.md so that it cites every remaining file under its heading and stays under %d characters.\n"
              "Work in several turns if needed. Finish with coord/memory.sh check, then confirm in one line how many files you "
              "merged into how many.")
            % (os.path.join(coord, "project"), info["files"], info["tasks_done"], i18n.percent(info["index_pct"]), busy,
               MEMORY_INDEX_LIMIT))


IMAGE_TYPES = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg")


def album_of(coord, zone, rel):
    """Les images du dossier d'une image, dans l'ordre de la liste du dossier : {pos, count, prev, next} (chemins dans la
    zone, vides aux deux bouts), ou None s'il n'y en a pas d'autre."""
    parts = [x for x in rel.split("/") if x]
    if not parts:
        return None
    parent = "/".join(parts[:-1])
    folder = resolve(coord, zone, parent)
    if not folder or not os.path.isdir(folder):
        return None

    def inside(name):
        return parent + "/" + name if parent else name
    __, files = list_dir(folder, zone)
    # seulement ce que la visionneuse ouvrira (un lien symbolique qui sort de la zone est dans la liste du dossier)
    names = [f["name"] for f in files if f["name"].lower().endswith(IMAGE_TYPES) and resolve(coord, zone, inside(f["name"]))]
    if parts[-1] not in names or len(names) < 2:
        return None
    k = names.index(parts[-1])
    return {"pos": k + 1, "count": len(names), "prev": inside(names[k - 1]) if k > 0 else "",
            "next": inside(names[k + 1]) if k + 1 < len(names) else ""}


def image_size(path):
    """(largeur, hauteur) d'un PNG, GIF, JPEG ou WebP lue dans son en-tête, ou None."""
    try:
        with open(path, "rb") as f:
            head = f.read(32)
            if len(head) >= 24 and head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
                w, h = struct.unpack(">II", head[16:24])
            elif len(head) >= 10 and head[:6] in (b"GIF87a", b"GIF89a"):
                w, h = struct.unpack("<HH", head[6:10])
            elif head[:4] == b"RIFF" and head[8:12] == b"WEBP":
                kind = head[12:16]
                if kind == b"VP8 " and len(head) >= 30 and head[23:26] == b"\x9d\x01\x2a":
                    w, h = struct.unpack("<HH", head[26:30])
                    w, h = w & 0x3FFF, h & 0x3FFF
                elif kind == b"VP8L" and len(head) >= 25 and head[20:21] == b"\x2f":
                    bits = struct.unpack("<I", head[21:25])[0]
                    w, h = (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
                elif kind == b"VP8X" and len(head) >= 30:
                    w = int.from_bytes(head[24:27], "little") + 1
                    h = int.from_bytes(head[27:30], "little") + 1
                else:
                    return None
            elif head[:2] == b"\xff\xd8":
                f.seek(2)
                w = h = 0
                for __ in range(200):
                    marker = f.read(2)
                    fill = 0  # octets de remplissage 0xFF : bornés, un fichier piégé ne doit pas se lire octet par octet
                    while len(marker) == 2 and marker[0] == 0xFF and marker[1] == 0xFF and fill < 64:
                        marker = b"\xff" + f.read(1)
                        fill += 1
                    if fill >= 64:
                        return None
                    if len(marker) < 2 or marker[0] != 0xFF:
                        return None
                    code = marker[1]
                    if code in (0xD8, 0x01) or 0xD0 <= code <= 0xD7:
                        continue
                    size = f.read(2)
                    if len(size) < 2:
                        return None
                    length = struct.unpack(">H", size)[0]
                    if 0xC0 <= code <= 0xCF and code not in (0xC4, 0xC8, 0xCC):
                        data = f.read(5)
                        if len(data) < 5:
                            return None
                        h, w = struct.unpack(">HH", data[1:5])
                        break
                    f.seek(length - 2, 1)
            else:
                return None
    except (OSError, struct.error):
        return None
    return (w, h) if 0 < w <= 100000 and 0 < h <= 100000 else None


def file_page(slug, root, coord, zone, rel, note="", wanted=""):
    full = resolve(coord, zone, rel)
    if full is None:
        return None
    label = context_roots(coord)[zone][0]
    # La mémoire se modifie aussi en le demandant : au coordinateur s'il tourne, sinon en le démarrant avec la demande.
    ask = ""
    if zone == "memoire":
        act = activity_of(coordinator_session(root))
        ask = "terminal" if act == "terminal" else ("start" if act == "none" else "send")
    if os.path.isdir(full):
        dirs, files = list_dir(full, zone)
        if zone == "memoire" and not rel.strip("/"):
            memory_forms(coord, files)
        return ui.folder(slug, zone, rel, label, dirs, files, global_info(), token=TOKEN, note=note, ask=ask)
    st = os.stat(full)
    markdown_file = full.lower().endswith((".md", ".markdown"))
    section = None
    if wanted and not section_key(wanted):
        wanted = ""  # « s=%20 » : comme s'il n'y en avait pas
    if wanted and markdown_file and looks_like_text(full):
        found = find_section(read_text(full, SECTION_READ_MAX), wanted)
        if found:
            part = found[2]
            section = {"title": found[0], "line": found[1], "cut": len(part) > READ_MAX}
            return ui.file_view(slug, zone, rel, label, {"size": st.st_size, "mtime": st.st_mtime}, part[:READ_MAX], TOKEN,
                                global_info(), section=section)
        warn = _("The section “%s” is not in this file: here is the whole file.") % wanted
    else:
        warn = ""
    image = full.lower().endswith(IMAGE_TYPES)
    text = read_text(full, READ_MAX) if not image and looks_like_text(full) else None
    meta = {"size": st.st_size, "mtime": st.st_mtime}
    if image:
        meta["dims"] = image_size(full) if not full.lower().endswith(".svg") else None
        meta["image"] = True
        meta["album"] = album_of(coord, zone, rel)
    return ui.file_view(slug, zone, rel, label, meta, text, TOKEN, global_info(),
                        limit=MEMORY_INDEX_LIMIT if zone == "memoire" and rel == "MEMORY.md" else 0,
                        # au-delà de VIEW_MAX, la page de modification n'en chargerait que le début : la fin serait perdue
                        can_edit=zone == "memoire" and text is not None and st.st_size <= VIEW_MAX, can_remove=not zone.startswith("lie-"),
                        ask=ask, warn=warn,
                        note=note, form=dict(memory_forms(coord, [{"name": rel}])[0], known=memfile.names(coord),
                                             asked=form_asked(slug, rel))
                        if zone == "memoire" and "/" not in rel.strip("/") else None)


SECTION_READ_MAX = 8 * 1024 * 1024  # 8 M caractères (read_text compte en caractères) : de quoi trouver une section dans un gros fichier
READ_MAX = 2000000  # caractères lus pour l'afficher (visionneuse, section, fiche) ; VIEW_MAX reste celui de l'édition


def child_dir(coord, name):
    """Le dossier children/<nom> d'un enfant, ou None : nom sûr, et dossier directement sous children/."""
    if not SLUG.match(name or "") or name.startswith((".", "_")):
        return None
    base = os.path.realpath(os.path.join(coord, "children"))
    full = os.path.realpath(os.path.join(base, name))
    return full if os.path.isdir(full) and os.path.dirname(full) == base else None


def task_file(coord, name):
    """Le chemin de la fiche de travail d'un enfant (children/<nom>/TASK.md) si elle existe, sinon None."""
    folder = child_dir(coord, name)
    path = os.path.join(folder, "TASK.md") if folder else ""
    if not path or os.path.islink(path) or not os.path.isfile(path) or os.path.realpath(path) != os.path.join(folder, "TASK.md"):
        return None  # un lien symbolique pourrait mener hors du dossier de l'enfant
    return path


def cited_target(coord, code, roots, known):
    """(zone, chemin dans la zone) de ce que cite un passage `code`, si la visionneuse peut l'ouvrir ; sinon None.

    Un chemin (absolu, ou relatif au dossier de coordination sous outputs/, knowledge/, project/) qui tombe dans une zone du
    contexte, ou un nom nu de fichier de mémoire. Tout le reste (fichiers du dépôt, chemins hors des zones) : None."""
    raw = code.strip()
    if raw.startswith(("/", "~/")) or raw.startswith(("outputs/", "knowledge/", "project/")):
        try:
            full = os.path.realpath(os.path.expanduser(raw) if raw[0] in "/~" else os.path.join(coord, raw))
            for zone, (__, folder) in roots.items():
                base = os.path.realpath(folder)
                if full == base or full.startswith(base + os.sep):
                    rel = "" if full == base else os.path.relpath(full, base)
                    if resolve(coord, zone, rel) is not None:
                        return zone, rel
        except (OSError, ValueError):
            return None
    elif re.match(r"^[A-Za-z0-9._-]+$", raw) and not raw.endswith(".md") and raw + ".md" in known:
        return "memoire", raw + ".md"
    return None


def cited_links(slug, coord, text):
    """{passage `code` : adresse} pour ce qu'un texte cite et que la visionneuse peut ouvrir (zones du contexte, mémoire)."""
    links, seen = {}, set()
    roots = context_roots(coord)
    known = set(memfile.names(coord))
    for m in re.finditer(r"`([^`\n]+)`", text or ""):
        code = m.group(1)
        if code in seen:
            continue
        seen.add(code)
        if len(seen) > 200:
            break
        target = cited_target(coord, code, roots, known)
        if target:
            links[code] = "/p/%s/fichier?z=%s&f=%s" % (slug, target[0], urllib.parse.quote(target[1]))  # i18n-ok : identifiant (route)
    return links


def cited_files(coord, text):
    """Ce qu'un texte cite et que la visionneuse peut ouvrir, dans l'ordre, sans doublon :
    [{zone, rel, section, dir, mtime}] ; section : la section citée juste après (« , section « X » »), sinon ""."""
    out, seen, checked = [], set(), {}
    roots = context_roots(coord)
    known = set(memfile.names(coord))
    for m in re.finditer(r"`([^`\n]+)`", text or ""):
        code = m.group(1)
        if code not in checked:
            if len(checked) >= 200:
                break
            checked[code] = cited_target(coord, code, roots, known)
        target = checked[code]
        if not target:
            continue
        tail = ui.SECTION_CITED.match(text, m.end())
        section = " ".join(tail.group(1).split()) if tail else ""
        key = (target[0], target[1], section.casefold())
        if key in seen:
            continue
        seen.add(key)
        full = resolve(coord, target[0], target[1])
        if not full:
            continue
        try:
            mtime = os.stat(full).st_mtime
        except OSError:
            continue
        out.append({"zone": target[0], "rel": target[1], "section": section, "dir": os.path.isdir(full), "mtime": mtime})
    return out


def child_files_page(slug, coord, who):
    """Les fichiers d'un enfant : sa fiche, la mémoire de sa tâche, ses artéfacts, et ce que sa fiche cite. None si ce
    n'est pas un enfant du projet."""
    if not child_dir(coord, who):
        return None
    own, cited = [], []
    path = task_file(coord, who)
    text = read_text(path, READ_MAX) if path else ""
    if path:
        own.append({"kind": "fiche", "mtime": os.stat(path).st_mtime})
    memory = os.path.basename(memfile.task_path(coord, who))
    full = resolve(coord, "memoire", memory)
    if full and os.path.isfile(full):
        own.append({"kind": "memoire", "zone": "memoire", "rel": memory, "mtime": os.stat(full).st_mtime})
    outputs = resolve(coord, "artefacts", who)
    if outputs and os.path.isdir(outputs):
        dirs, files = list_dir(outputs, "artefacts")
        own.append({"kind": "artefacts", "zone": "artefacts", "rel": who, "mtime": os.stat(outputs).st_mtime,
                    "count": len(dirs) + len(files)})
    mine = set((o.get("zone"), o.get("rel")) for o in own)
    for c in cited_files(coord, text):
        if (c["zone"], c["rel"]) in mine and not c["section"]:
            continue  # déjà dans « Sa tâche »
        c["label"] = context_roots(coord)[c["zone"]][0]
        cited.append(c)
    return ui.child_files(slug, who, memfile.task_title(coord, who) if path else "", own, cited, global_info())


def section_key(raw):
    """Un titre ou une demande, comparables : sans # de tête, sans marques Markdown (*, _ en bordure de mot, accents graves)."""
    t = re.sub(r"^[#\s]+", "", raw or "").replace("`", "")
    t = re.sub(r"\*+", "", t)
    t = re.sub(r"(?<![A-Za-z0-9])_+|_+(?![A-Za-z0-9])", "", t)
    return " ".join(t.split()).casefold()


def find_section(text, wanted):
    """(titre complet, ligne, texte de la section) du premier titre Markdown qui correspond à wanted, ou None."""
    want = section_key(wanted)
    if not want:
        return None
    lines = text.replace("\r", "").split("\n")
    # Mêmes blocs de code et mêmes titres que ui.markdown : ce que le rendu et son sommaire montrent se retrouve ici.
    heads, fence = [], False
    for n, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("```"):
            fence = not fence
            continue
        if fence:
            continue
        m = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if m:
            title = m.group(2).strip()
            bare = title.rstrip("#")  # « ## Titre ## » : les # de fin, sans expression régulière (linéaire)
            if bare != title and (not bare or bare[-1].isspace()):
                title = bare.rstrip()
            heads.append((n, len(m.group(1)), title))
    for k, (n, level, title) in enumerate(heads):
        norm = section_key(title)
        if norm == want or (norm.startswith(want) and not norm[len(want)].isalnum()):
            end = next((h[0] for h in heads[k + 1:] if h[1] <= level), len(lines))
            return title, n + 1, "\n".join(lines[n:end])
    return None


# ---------------------------------------------------------------------------
# Dépôts GitHub : ceux de ton compte et de tes organisations, à cloner dans un dossier
# ---------------------------------------------------------------------------
REPO_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$")
_REPOS = {"t": 0.0, "rows": None, "error": ""}
_CLONES = {}  # dossier -> {state: running|done, lines, names}


def gh(args, timeout=120, env=None, cwd=None):
    full = tool_env()
    full.update(env or {})
    try:
        r = subprocess.run(["gh"] + args, capture_output=True, timeout=timeout, env=full, cwd=cwd)
        return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        return 124, "", _("timed out")
    except OSError as exc:
        return 127, "", str(exc)


def gh_missing():
    if sys.platform == "darwin":
        return _("The gh command is not installed on this Mac (brew install gh).")
    return _("The gh command is not installed on this computer: https://cli.github.com")


def git_installed():
    return bool(shutil.which("git", path=tool_env().get("PATH")))


def github_repos(force=False):
    """(dépôts, erreur) : tout ce que ton compte GitHub peut atteindre, lu par gh et gardé cinq minutes.

    Le front n'a pas d'accès à GitHub à lui : il passe par la commande gh de ce Mac, avec ta connexion.
    """
    if not force and _REPOS["rows"] is not None and time.time() - _REPOS["t"] < 300:
        return _REPOS["rows"], _REPOS["error"]
    rc, out, err = gh(["api", "--paginate",
                       "user/repos?per_page=100&sort=pushed&affiliation=owner,collaborator,organization_member",
                       "--jq", ".[] | {n: .full_name, p: .private, d: .description, u: .pushed_at, a: .archived}"], timeout=90)
    rows, error = [], ""
    if rc == 127:
        error = gh_missing()
    elif rc != 0:
        error = (_("gh is not signed in to GitHub: run “gh auth login” on the computer.") if "auth login" in err
                 else _("GitHub is not answering: ") + " ".join(scrub(err).split())[-200:])
    else:
        for line in out.splitlines():
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if isinstance(d, dict) and REPO_NAME.match(str(d.get("n") or "")):
                rows.append({"name": d["n"], "private": bool(d.get("p")), "about": str(d.get("d") or ""),
                             "pushed": str(d.get("u") or ""), "archived": bool(d.get("a"))})
    _REPOS.update({"t": time.time(), "rows": rows, "error": error})
    return rows, error


def clone_repos(folder, names):
    """Clone des dépôts dans un dossier, l'un après l'autre, sans retenir la page."""
    job = {"state": "running", "lines": [], "names": list(names)}
    _CLONES[folder] = job

    def work():
        for name in names:
            target = os.path.join(folder, name.split("/", 1)[1])
            if os.path.exists(target):
                job["lines"].append(_("%s: a folder with this name already exists, nothing done.") % name)
                continue
            rc, out, err = gh(["repo", "clone", name, target], timeout=1800)
            if rc == 0:
                job["lines"].append(_("%s: cloned.") % name)
            else:
                job["lines"].append(_("%s: failed. %s") % (name, " ".join(scrub(err or out).split())[-200:]))
        job["state"] = "done"
        _VIEWS.clear()
    threading.Thread(target=work, daemon=True).start()


def repos_page(folder, query=""):
    view = folder_view(folder)
    rows, error = github_repos()
    have = {entry["name"] for entry in view["entries"]}
    words = [w for w in query.lower().split() if w]
    found = [r for r in rows if all(w in r["name"].lower() or w in r["about"].lower() for w in words)]
    known = {root: slug for slug, root in project_roots().items()}
    return ui.github_repos(view, found[:80], len(found), len(rows), error, query, have, _CLONES.get(folder), TOKEN,
                           global_info(), known.get(folder))


# ---------------------------------------------------------------------------
# Créer un dépôt git (et GitHub) dans un dossier : initialiser, publier, envoyer la branche
# ---------------------------------------------------------------------------
NEW_REPO_NAME = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
GH_OWNER = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9_-]{0,38})$")  # le tiret bas : comptes gérés par une entreprise
GH_TEMPLATE = re.compile(r"^[A-Za-z0-9_.+-]{1,60}$")
GH_LICENSE = re.compile(r"^[a-z0-9._-]{1,60}$")
_NEWREPO = {}  # dossier -> travail {state: running|done|failed, lines: [], url: "", mode: init|publish|push}
_NEWREPO_LOCK = threading.Lock()
_GH_INFO = {"t": 0.0, "data": None}
HUGE = 100 * 1024 * 1024  # GitHub refuse les fichiers de plus de 100 Mo
BIG = 50 * 1024 * 1024    # au-delà, GitHub prévient
SCAN_MAX = 20000          # entrées regardées au plus
SECRET_NAMES = {".npmrc", ".pypirc", ".netrc"}
SECRET_GLOBS = ("*.pem", "*.key", "*.p12", "*.pfx", "*.keystore", "*.jks", "credentials*.json", "service-account*.json",
                "secrets.*")
SECRET_KEYS = ("id_rsa", "id_dsa", "id_ecdsa", "id_ed25519")
ENV_SAMPLES = {".env.example", ".env.sample", ".env.template", ".env.dist"}
GENERATED_DIRS = {"node_modules", ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache", ".next", ".nuxt",
                  ".turbo", ".gradle", "DerivedData"}
GITIGNORE_SUGGEST = (("package.json", "Node"), ("pyproject.toml", "Python"), ("requirements.txt", "Python"),
                     ("setup.py", "Python"), ("go.mod", "Go"), ("Cargo.toml", "Rust"), ("Gemfile", "Ruby"),
                     ("pom.xml", "Maven"), ("build.gradle", "Gradle"), ("build.gradle.kts", "Gradle"),
                     ("composer.json", "Composer"), ("Package.swift", "Swift"), ("pubspec.yaml", "Dart"))


def git(args, cwd, timeout=60, env=None):
    """Une commande git, sans jamais attendre un mot de passe : (code, sortie, erreurs)."""
    full = tool_env()
    full["GIT_TERMINAL_PROMPT"] = "0"
    full.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")
    full.update(env or {})
    try:
        r = subprocess.run(["git"] + args, cwd=cwd, capture_output=True, timeout=timeout, env=full)
        return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        return 124, "", _("timed out")
    except OSError as exc:
        return 127, "", str(exc)


def origin_url(path):
    """L'adresse du dépôt distant « origin », sans identifiants, ou "" s'il n'y en a pas."""
    rc, out, __ = git(["remote", "get-url", "origin"], path, timeout=10)
    return re.sub(r"//[^/@\s]+@", "//", out.strip()) if rc == 0 else ""


def has_commits(path):
    return git(["rev-parse", "--verify", "-q", "HEAD"], path, timeout=10)[0] == 0


def current_branch(path):
    rc, out, __ = git(["symbolic-ref", "--short", "-q", "HEAD"], path, timeout=10)
    return out.strip() if rc == 0 else ""


def git_identity(path):
    """(nom, adresse) que git utiliserait pour un commit ici. Jamais montrés en entier sur la page."""
    cwd = path if path and os.path.isdir(os.path.join(path, ".git")) else HOME
    name = git(["config", "user.name"], cwd, timeout=10)[1].strip()
    mail = git(["config", "user.email"], cwd, timeout=10)[1].strip()
    return name, mail


def valid_branch(name):
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,59}$", name or ""):
        return False
    if ".." in name or "//" in name or "@{" in name or name.endswith(("/", ".", ".lock")):
        return False
    return git(["check-ref-format", "--branch", name], HOME, timeout=10)[0] == 0


def repo_place(path):
    """(mode, pourquoi) : ce qu'on peut faire ici. Mode « init » (pas de dépôt), « publish » (dépôt sans « origin »),
    « push » (branche jamais envoyée) ou "" (rien à faire, avec la raison)."""
    if not path or path == HOME or not path.startswith(HOME + os.sep):
        return "", _("This folder is not in your home folder.")
    if path in PROTECTED:
        return "", _("macOS protects this folder: pick one inside it.")
    dot = os.path.join(path, ".git")
    if os.path.isfile(dot):
        return "", _("This folder is a worktree or a submodule.")
    if holds_repos(path, time.time() + 1.5):
        return "", _("This folder already contains git repositories: a repository cannot be created around them.")
    rc, out, __ = git(["rev-parse", "--show-toplevel"], path, timeout=10)
    if rc == 0 and out.strip() and os.path.realpath(out.strip()) != path:
        return "", _("This folder is inside the repository %s: a repository cannot be created inside another.") % short_path(
            os.path.realpath(out.strip()))
    if not os.path.isdir(dot):
        return "init", ""
    url = origin_url(path)
    if not url:
        return "publish", ""
    if not has_commits(path):
        return "", _("This repository is linked to %s but has no commit yet: make one, then come back to push it.") % url
    if git(["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"], path, timeout=10)[0] != 0:
        return "push", ""
    return "", _("This repository is already linked to %s and its branch is pushed there.") % url


def _secret_name(name):
    low = name.lower()
    if low == ".env" or (low.startswith(".env.") and low not in ENV_SAMPLES):
        return True
    if low in SECRET_NAMES or any(fnmatch.fnmatchcase(low, g) for g in SECRET_GLOBS):
        return True
    return any(low.startswith(k) for k in SECRET_KEYS) and not low.endswith(".pub")


def scan_folder(path, templates=None):
    """Ce que contient un dossier avant son premier commit (1,5 s et 20000 entrées au plus).

    `templates` : les modèles .gitignore connus ; s'il est donné, `suggest` n'en propose qu'un qui y figure."""
    deadline = time.time() + 1.5
    res = {"files": 0, "bytes": 0, "partial": False, "secrets": [], "generated": [], "big": [], "huge": [],
           "readme": False, "license": False, "gitignore": False, "suggest": ""}
    seen = 0
    for root, dirs, files in os.walk(path, followlinks=False):
        rel_root = os.path.relpath(root, path)
        rel_root = "" if rel_root == "." else rel_root.replace(os.sep, "/")
        keep = []
        for d in sorted(dirs):
            if d == ".git" or not memfile.utf8_name(d):
                continue
            if d in GENERATED_DIRS:
                res["generated"].append((rel_root + "/" + d) if rel_root else d)
                continue
            keep.append(d)
        dirs[:] = keep
        for f in sorted(files):
            seen += 1
            if seen > SCAN_MAX or time.time() > deadline:
                res["partial"] = True
                break
            if f == ".DS_Store" or not memfile.utf8_name(f):
                continue
            rel = (rel_root + "/" + f) if rel_root else f
            try:
                size = os.lstat(os.path.join(root, f)).st_size
            except OSError:
                size = 0
            res["files"] += 1
            res["bytes"] += size
            if _secret_name(f):
                res["secrets"].append(rel)
            if size >= HUGE:
                res["huge"].append({"path": rel, "bytes": size})
            elif size >= BIG:
                res["big"].append({"path": rel, "bytes": size})
            if not rel_root:
                up = f.upper()
                if up.startswith("README"):
                    res["readme"] = True
                elif up.startswith(("LICENSE", "LICENCE", "COPYING")):
                    res["license"] = True
                elif f == ".gitignore":
                    res["gitignore"] = True
        if res["partial"]:
            break
        seen += len(dirs)
    try:
        names = set(os.listdir(path))
    except OSError:
        names = set()
    for fname, model in GITIGNORE_SUGGEST:
        if fname in names:
            res["suggest"] = model
            break
    if not res["suggest"] and any(n.endswith(".xcodeproj") for n in names):
        res["suggest"] = "Swift"
    if templates is not None and res["suggest"] not in templates:
        res["suggest"] = ""
    return res


def github_info(force=False):
    """Ton compte GitHub, tes organisations, les modèles .gitignore et les licences (gardés dix minutes), lus par gh."""
    if not force and _GH_INFO["data"] is not None and time.time() - _GH_INFO["t"] < 600:
        return _GH_INFO["data"]
    info = {"login": "", "orgs": [], "gitignore": [], "licenses": [], "error": ""}
    rc, out, err = gh(["api", "user", "--jq", ".login"], timeout=30)
    if rc == 127:
        info["error"] = gh_missing()
    elif rc != 0:
        info["error"] = (_("gh is not signed in to GitHub: run “gh auth login” on the computer.") if "auth login" in err
                         else _("GitHub is not answering: ") + " ".join(scrub(err).split())[-200:])
    elif not GH_OWNER.match(out.strip()):
        info["error"] = _("GitHub is not answering: unexpected account identifier.")
    else:
        info["login"] = out.strip()
        rc, out, __ = gh(["api", "--paginate", "user/orgs", "--jq", ".[].login"], timeout=30)
        if rc == 0:
            info["orgs"] = [o for o in out.split() if GH_OWNER.match(o)]
        rc, out, __ = gh(["api", "gitignore/templates"], timeout=30)
        if rc == 0:
            try:
                data = json.loads(out)
            except ValueError:
                data = []
            info["gitignore"] = [n for n in data if isinstance(n, str) and GH_TEMPLATE.match(n)] if isinstance(data, list) else []
        rc, out, __ = gh(["api", "licenses", "--jq", ".[] | {key, name}"], timeout=30)
        if rc == 0:
            for line in out.splitlines():
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if isinstance(d, dict) and GH_LICENSE.match(str(d.get("key") or "")):
                    info["licenses"].append({"key": d["key"], "name": str(d.get("name") or d["key"])})
    # une erreur n'est gardée qu'une demi-minute : on peut corriger la connexion et réessayer
    _GH_INFO.update({"t": time.time() - (570 if info["error"] else 0), "data": info})
    return info


def new_repo_view(folder):
    """Ce que montre la page « Nouveau dépôt » pour un dossier."""
    mode, why = repo_place(folder)
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", os.path.basename(folder)).strip("-.")[:100].strip("-.") or _("project")
    name = re.sub(r"\.git$", "", name, flags=re.I).strip("-.") or _("project")
    ident = git_identity(folder)
    if mode in ("init", "publish"):
        info = github_info()
        scan = scan_folder(folder, info["gitignore"] if info["gitignore"] else None)
    else:
        info = {"login": "", "orgs": [], "gitignore": [], "licenses": [], "error": ""}
        scan = None
    return {"path": folder, "short": short_path(folder), "link": urllib.parse.quote(folder), "mode": mode, "why": why,
            "name": name, "branch": current_branch(folder) or "main", "commits": has_commits(folder),
            "identity": bool(ident[0] and ident[1]), "git": git_installed(), "scan": scan, "gh": info, "origin": origin_url(folder)}


def start_new_repo(folder, mode, choice):
    """Fait le travail (git, puis GitHub) dans un fil, sans retenir la page. False si un travail est déjà en cours."""
    job = {"state": "running", "lines": [], "url": "", "mode": mode}
    with _NEWREPO_LOCK:
        old = _NEWREPO.get(folder)
        if old and old["state"] == "running":
            return False
        _NEWREPO[folder] = job

    def clean(text):
        return " ".join(scrub(text).replace(HOME, "~").split())[-300:]

    def say(text):
        job["lines"].append(text)

    def fail(text):
        say(text)
        job["state"] = "failed"
        return False

    def step():
        name, branch = choice["name"], choice["branch"]
        owner = choice["owner"]
        full = "%s/%s" % (owner, name)
        github = choice["github"] and mode in ("init", "publish")
        if github:
            rc, __, __ = gh(["repo", "view", full, "--json", "name"], timeout=60)
            if rc == 0:
                return fail(_("A repository %s already exists on GitHub: pick another name.") % full)
        if mode == "init":
            rc, out, err = git(["init", "-b", branch], folder)
            if rc != 0:
                return fail(_("git init failed: ") + clean(err or out))
            say(_("Git repository created, branch %s.") % branch)
        if mode in ("init", "publish") and not has_commits(folder):
            scan = scan_folder(folder)
            gi_path = os.path.join(folder, ".gitignore")
            gi_ours = not os.path.lexists(gi_path)  # un .gitignore écrit ici ne suffit pas à faire un premier commit
            if choice["gitignore"] and not os.path.exists(gi_path):
                rc, out, err = gh(["api", "gitignore/templates/" + choice["gitignore"], "--jq", ".source"], timeout=60)
                if rc != 0:
                    return fail(_("The .gitignore template could not be read: ") + clean(err or out))
                write_text(gi_path, out if out.endswith("\n") else out + "\n")
                say(_(".gitignore: template %s.") % choice["gitignore"])
            elif choice["gitignore"]:
                say(_("Existing .gitignore kept."))
            # la liste exacte de git (et non le relevé, partiel) : ce qui serait ajouté, avec les fichiers déjà indexés
            rc, out, err = git(["ls-files", "-o", "-c", "--exclude-standard", "-z"], folder, timeout=600)
            if rc != 0:
                return fail(_("The folder contents could not be read: ") + clean(err or out))
            rels = [r for r in dict.fromkeys(out.split("\0")) if r]
            gen = set(d + "/" for d in scan["generated"]) if choice["exclude"] else set()
            if choice["exclude"]:
                for rel in rels:
                    parts = rel.split("/")
                    for k, part in enumerate(parts[:-1]):
                        if part in GENERATED_DIRS:
                            gen.add("/".join(parts[:k + 1]) + "/")
                            break
            items, nested = [], []
            for rel in rels:
                if any(rel.startswith(g) for g in gen):
                    continue
                if rel.endswith("/"):
                    if os.path.exists(os.path.join(folder, rel, ".git")):
                        nested.append(rel.rstrip("/"))
                    continue
                try:
                    size = os.lstat(os.path.join(folder, rel)).st_size
                except OSError:
                    size = 0
                if size >= HUGE or (choice["exclude"] and _secret_name(os.path.basename(rel))):
                    items.append(rel)
            if nested:
                return fail(_("These folders are git repositories themselves: %s. Move them elsewhere, or add them to the "
                              ".gitignore, then try again.") % ", ".join(nested[:5]))
            out_items = list(dict.fromkeys(items + sorted(gen)))
            odd = [p for p in out_items if re.search(r"[\x00-\x1f\x7f]", p)]
            if odd:  # un .gitignore ne sait pas les désigner : on s'arrête plutôt que de les committer
                return fail(_("Some files to keep out of the repository have a name the .gitignore cannot write (%s). "
                              "Rename them or move them elsewhere, then try again.") % ", ".join(repr(p)[1:-1] for p in odd[:3]))
            old = read_text(gi_path, 10 * 1024 * 1024) if os.path.exists(gi_path) else ""
            present = set(old.splitlines())
            lines = ["/" + re.sub(r"([\\*?\[ ])", r"\\\1", p) for p in out_items]
            lines = [l for l in lines if l not in present]
            if not present & {".DS_Store", "**/.DS_Store", "/.DS_Store"}:
                lines.append(".DS_Store")
            if lines:
                old = old + "\n" if old and not old.endswith("\n") else old
                write_text(gi_path, old + _("\n# Kept out of the repository by Helie\n") + "\n".join(lines) + "\n")
            if out_items:
                n = len(out_items)
                say(i18n.form(n, "%d item kept out of the repository (.gitignore).", "%d items kept out of the repository (.gitignore).", zero_one=True) % n)
                # les fichiers déjà indexés y resteraient malgré le .gitignore
                paths = [p.rstrip("/") for p in out_items]
                for k in range(0, len(paths), 500):
                    rc, out, err = git(["--literal-pathspecs", "rm", "-r", "-q", "--cached", "--ignore-unmatch", "--"]
                                       + paths[k:k + 500], folder, timeout=120)
                    if rc != 0:
                        return fail(_("The files to keep out of the repository could not be removed from the index: ")
                                    + clean(err or out))
            left = [p for p in git(["ls-files", "-o", "-c", "--exclude-standard"], folder, timeout=600)[1].splitlines()
                    if not p.endswith(".DS_Store") and not (gi_ours and p == ".gitignore")]
            root = os.listdir(folder)
            has_readme = any(n.upper().startswith("README") for n in root)
            has_license = any(n.upper().startswith(("LICENSE", "LICENCE", "COPYING")) for n in root)
            readme_path = os.path.join(folder, "README.md")
            if (choice["readme"] or not left) and not has_readme and not os.path.lexists(readme_path):
                desc = choice["description"]
                write_text(readme_path, "# %s\n\n%s\n" % (name, desc) if desc else "# %s\n" % name)
                say(_("README.md created."))
            license_path = os.path.join(folder, "LICENSE")
            if choice["license"] and not has_license and not os.path.lexists(license_path):
                rc, out, err = gh(["api", "licenses/" + choice["license"], "--jq", ".body"], timeout=60)
                if rc != 0:
                    return fail(_("The license could not be read: ") + clean(err or out))
                body = out.replace("[year]", time.strftime("%Y")).replace("[fullname]", git_identity(folder)[0])
                write_text(license_path, body)
                say(_("LICENSE: %s.") % choice["license"])
            rc, out, err = git(["add", "-A"], folder, timeout=1800)
            if rc == 0:
                rc, out, err = git(["commit", "-q", "-m", _("First commit")], folder, timeout=1800)
            if rc == 124:  # notre git tué laisse son verrou : sans ça, plus aucun essai ne passerait
                lock = os.path.join(folder, ".git", "index.lock")
                try:
                    if os.path.exists(lock):
                        os.remove(lock)
                except OSError:
                    pass
            if rc != 0:
                return fail(_("The first commit failed: ") + clean(err or out))
            count = len(git(["ls-files"], folder)[1].splitlines())
            say(i18n.form(count, "First commit: %d file.", "First commit: %d files.", zero_one=True) % count)
        if github:
            kind = {"private": "--private", "public": "--public", "internal": "--internal"}[choice["visibility"]]
            args = ["repo", "create", full, kind, "--source=.", "--remote=origin", "--push"]  # lancé dans le dossier
            if choice["description"]:
                args.append("--description=" + choice["description"])
            if not choice["issues"]:
                args.append("--disable-issues")
            if not choice["wiki"]:
                args.append("--disable-wiki")
            rc, out, err = gh(args, timeout=1800, cwd=folder, env={"GIT_TERMINAL_PROMPT": "0",
                                                                   "GIT_SSH_COMMAND": "ssh -o BatchMode=yes",
                                                                   "GH_PROMPT_DISABLED": "1"})
            if rc != 0:
                if origin_url(folder):
                    return fail(_("The GitHub repository is created, but pushing the branch failed: %s Try again from this page.")
                                % clean(err or out))
                return fail(_("GitHub refused the creation: %s The local repository is ready; you can try the publication again.")
                            % clean(err or out))
            word = {"private": _("private"), "public": _("public"), "internal": _("internal")}[choice["visibility"]]
            say(_("GitHub repository created: %s (%s).") % (full, word))
            say(_("Branch %s pushed.") % current_branch(folder))
            job["url"] = "https://github.com/" + full
            edits = (["--delete-branch-on-merge"] if choice["delete_branch"] else []) + \
                    (["--enable-auto-merge"] if choice["auto_merge"] else [])
            if edits:
                rc, out, err = gh(["repo", "edit", full] + edits, timeout=120)
                if rc != 0:
                    say(_("Setting not applied: ") + clean(err or out))
        if mode == "push":
            ghpath = shutil.which("gh", path=tool_env()["PATH"]) or "gh"
            helper = "credential.helper=!%s auth git-credential" % shlex.quote(ghpath)
            rc, out, err = git(["-c", "credential.helper=", "-c", helper, "push", "-u", "origin",
                      "refs/heads/%s:refs/heads/%s" % (branch, branch)], folder, timeout=1800)
            if rc != 0:
                return fail(_("Pushing the branch failed: ") + clean(err or out))
            url = origin_url(folder)
            say(_("Branch %s pushed to %s.") % (branch, url))
            m = re.match(r"^https://github\.com/([A-Za-z0-9._-]+/[A-Za-z0-9._-]+?)(?:\.git)?/?$", url)
            if m:
                job["url"] = "https://github.com/" + m.group(1)
        job["state"] = "done"
        say(_("Ready: now install the project here."))
        return True

    def work():
        try:
            step()
        except Exception as exc:  # noqa: BLE001
            say(_("Unexpected error: ") + clean(str(exc)))
            job["state"] = "failed"
        finally:
            if job["state"] == "running":
                job["state"] = "failed"
            _VIEWS.pop(folder, None)
            _VIEWS.pop(os.path.dirname(folder), None)
            _REPOS["t"] = 0.0
    threading.Thread(target=work, daemon=True).start()
    return True


def new_repo_page(folder):
    job = _NEWREPO.get(folder)
    if job and job["state"] == "running":  # pas de relevé ni d'appel GitHub pour un formulaire qu'on n'affiche pas
        view = {"path": folder, "short": short_path(folder), "link": urllib.parse.quote(folder), "mode": job["mode"],
                "why": "", "name": "", "branch": current_branch(folder) or "main", "commits": False, "identity": True,
                "scan": None, "gh": {"login": "", "orgs": [], "gitignore": [], "licenses": [], "error": ""},
                "origin": ""}
    else:
        view = new_repo_view(folder)
    return ui.new_repo(view, job, TOKEN, global_info())


# ---------------------------------------------------------------------------
# Tâches planifiées et vue personnalisée
# ---------------------------------------------------------------------------
VIEW_FILE_MAX = 2 * 1024 * 1024
VIEW_WISH = N_("A detailed progress report of the project: what is waiting for me, what is done, what is in progress "
               "and what is left to do.")
# La vue est écrite par des sessions : elle s'affiche isolée du front, même si on l'ouvre directement. Ses scripts
# tournent (ceux écrits dans la page), mais sans origine : pas d'accès au front, pas de mémoire. Et sans réseau :
# rien ne se charge ni ne s'envoie ailleurs, aucun formulaire ne part. Ses liens s'ouvrent dans un nouvel onglet.
# Le front, qui l'encadre, n'accepte dans ce cadre que ses propres pages (FRAME_POLICY) : un script ne peut pas
# y faire apparaître un autre site. Les données du projet lui sont fournies dans la page (view_data).
VIEW_SANDBOX = "allow-scripts allow-popups allow-popups-to-escape-sandbox"
VIEW_POLICY = ("sandbox %s; default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; "
               "font-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'self'" % VIEW_SANDBOX)
FRAME_POLICY = {"Content-Security-Policy": "frame-src 'self'"}
view_path = customview.page_path


QUEUED_WORDS = ("partira", "will go out")  # i18n-ok : identifiant (mots des messages « il travaille : … partira dès qu'il aura fini »)


def went_to_queue(why):
    """Vrai si ce compte rendu d'envoi dit que le message attend la fin du tour de la session (dans l'une ou l'autre langue)."""
    return any(w in str(why) for w in QUEUED_WORDS)


def start_with(root, coord, text):
    """Démarre le coordinateur avec une consigne écrite par le front : ce n'est pas une réponse de toi (sent_note)."""
    sent_note(coord, "coordinateur", text, True)
    return start_coordinator(root, text)


def to_coordinator(root, coord, text):
    """Envoie une consigne au coordinateur, en le démarrant s'il ne tourne pas. Renvoie (réussi, ce qui s'est passé)."""
    act = activity_of(coordinator_session(root, force=True))
    if act == "terminal":
        return False, STATUS_TEXT["terminal"]
    if act == "none":
        ok, why = start_with(root, coord, text)
        return ok, _("Coordinator started with this instruction.") if ok else why
    ok, why = say(root, coord, "coordinateur", text)  # i18n-ok : identifiant (destinataire)
    if ok and went_to_queue(why):
        return True, _("It is working: the instruction will go out as soon as it has finished its turn.")
    return ok, _("Instruction passed to the coordinator.") if ok else why


def run_task(root, coord, task):
    """Envoie au coordinateur la consigne d'une tâche planifiée. Renvoie ce qui s'est passé, en quelques mots."""
    if os.path.exists(os.path.join(coord, "PAUSED")):
        return "sautée : le projet est en pause"  # i18n-ok : identifiant (last_result rangé dans le planning, lu par le front)
    ok, why = to_coordinator(root, coord, _("Scheduled task (%s): %s") % (planning.describe(task), task["text"]))
    if not ok:
        return "pas envoyée : " + why[:160]  # i18n-ok : identifiant (last_result ; le superviseur lit son début)
    if why == _("Coordinator started with this instruction."):
        return "coordinateur démarré avec la consigne"  # i18n-ok : identifiant (last_result)
    return "mise en attente, le coordinateur travaillait" if went_to_queue(why) else "envoyée"  # i18n-ok : identifiants (last_result)


def schedule_worker():
    """Déclenche les tâches planifiées de chaque projet à leur heure. Attendre ne coûte aucun token."""
    while True:
        time.sleep(30)
        try:
            roots = project_roots()
            for slug, coord in projects():
                root = roots.get(slug)
                if not root:
                    continue
                now = time.time()
                for task in planning.load(coord):
                    state = planning.due(task, now)
                    if not state:
                        continue
                    result = (run_task(root, coord, task) if state == "run"
                              else "sautée : le front ne tournait pas à l'heure prévue")  # i18n-ok : identifiant (last_result)
                    if task.get("every") == "once":
                        # Un rappel unique : parti, il s'efface. Pas parti, il réessaie cinq minutes plus tard, une demi-journée au plus.
                        if result.startswith("pas envoyée") and now - (task.get("at") or now) < planning.LATE:  # i18n-ok : identifiant (last_result)
                            planning.update(coord, task["id"], last_result=result, next=now + 300)
                        else:
                            planning.remove(coord, task["id"])
                        continue
                    planning.update(coord, task["id"], last=now, last_result=result,
                                    next=planning.next_run(dict(task, last=now), now))
        except Exception:  # la boucle ne doit jamais s'arrêter
            pass


# ---------------------------------------------------------------------------
# Événements du projet, remis au coordinateur dès qu'il y en a
# ---------------------------------------------------------------------------
# Le superviseur les note dans <COORD_DIR>/events.log, sans consommer de tokens. Avant, le coordinateur se réveillait
# tous les quarts d'heure pour les lire, et relisait chaque fois toute sa conversation avant de répondre « Rien de
# nouveau ». Maintenant c'est le front qui le réveille, et seulement quand un événement lui demande d'agir.
EVENT_MARK = "[suivi]"  # i18n-ok : identifiant (marque du message au coordinateur, citée par ses consignes)
EVENT_QUIET = {"cleaned", "mode_changed", "account_switched", "push", "waiting", "paused"}  # à savoir, rien à faire : ils partent avec les suivants
EVENT_PR = {"ci_failed", "changes_requested", "new_comments"}          # sans suite quand PR_WATCH n'est pas « on »
EVENT_WORDS = Texts({"merged": N_("PR merged"), "cleaned": N_("session tidied away"), "blocked": N_("blocked"), "failed": N_("failed"),
                     "stopped": N_("stopped"), "done": N_("turn finished"), "ci_failed": N_("CI failed"),
                     "changes_requested": N_("changes requested"), "new_comments": N_("new comments"),
                     "merge_refused": N_("merge refused"), "clean_refused": N_("tidying refused"),
                     "mode_changed": N_("permission mode changed"), "account_switched": N_("account changed"),
                     "stalled": N_("no longer moving"), "waiting": N_("waiting for another PR"),
                     "waits_merged": N_("awaited PRs merged"), "waits_late": N_("not resumed after the merge"),
                     "waits_closed": N_("awaited PR closed"), "paused": N_("paused"), "resume_due": N_("to resume"),
                     "resume_incomplete": N_("children left to resume"),
                     "rappel": N_("reminder to the coordinator")})  # clés : événements d'events.log (identifiants)
EVENT_SETTLE = 20    # secondes laissées au dernier événement pour que ceux du même passage arrivent avec lui
EVENT_GAP = 120      # au plus une remise toutes les deux minutes par projet
EVENT_MAX = 40       # lignes dans un message
_EVENT_SENT = {}     # projet -> instant de la dernière remise


def config_line(root, key):
    """La valeur d'un réglage de coord/config.env, sans ses guillemets ; '' s'il n'y est pas."""
    try:
        with open(os.path.join(root, "coord", "config.env"), encoding="utf-8") as f:
            for line in f:
                if line.startswith(key + "="):
                    return line.split("=", 1)[1].strip().strip("'\"")
    except OSError:
        pass
    return ""


def unread_events(coord):
    """(lignes du journal pas encore lues, nombre total de lignes). Le repère est celui de coord/events.sh."""
    try:
        with open(os.path.join(coord, "events.log"), encoding="utf-8", errors="replace") as f:
            lines = [ln for ln in f.read().split("\n")]
    except OSError:
        return [], 0
    if lines and lines[-1] == "":
        lines.pop()
    try:
        with open(os.path.join(coord, "events.offset"), encoding="utf-8") as f:
            seen = int(re.sub(r"\D", "", f.read()) or 0)
    except (OSError, ValueError):
        seen = 0
    if seen > len(lines):
        seen = 0
    return lines[seen:], len(lines)


def event_epoch(row):
    try:
        return time.mktime(time.strptime(str(row.get("t"))[:19], "%Y-%m-%dT%H:%M:%S"))
    except (ValueError, TypeError, OverflowError):
        return 0.0


def about_permission(detail):
    """Le détail d'un événement du journal parle-t-il d'une autorisation à donner ? (le superviseur l'écrit dans sa langue)"""
    low = str(detail or "").lower()
    return "autorisation" in low or "permission to give" in low  # i18n-ok : la ligne du superviseur, en français ou en anglais


def events_urgent(rows, root, s, now):
    """Vrai si l'un de ces événements demande au coordinateur d'agir, et que le dernier a eu le temps de se poser."""
    watch = config_line(root, "PR_WATCH") == "on"
    asked = {r.get("child") for r in rows if r.get("event") == "blocked" and about_permission(r.get("detail"))}
    path = conversation_path((s or {}).get("sessionId"))
    try:
        spoke = os.stat(path).st_mtime if path else 0.0
    except OSError:
        spoke = 0.0
    urgent, newest = False, 0.0
    for r in rows:
        ev, at = str(r.get("event") or ""), event_epoch(r)
        newest = max(newest, at)
        if ev in EVENT_QUIET or (ev in EVENT_PR and not watch):
            continue
        if ev == "blocked" and r.get("child") in asked:
            continue  # une autorisation à donner : c'est toi qui réponds, et le front t'a déjà prévenu
        if ev == "done" and (spoke >= at or now - at < 180):
            continue  # l'enfant rend compte lui-même : on ne réveille que s'il ne l'a pas fait au bout de trois minutes
        urgent = True
    return urgent and now - newest >= EVENT_SETTLE


def _whole_or_decimal(x):
    """Un nombre à la façon de la langue : entier sans décimale, sinon une décimale ; « - » s'il n'y en a pas."""
    if x is None:
        return "-"
    if abs(x - round(x)) < 0.05:
        return str(int(round(x)))
    return i18n.decimal(x)


def event_message(coord, lines):
    text = (_("%s Project events, handed over by the tracking front (this message does not come from me):\n%s\n"
              "Handle them as your “Automatic follow-up” instruction says. If there is nothing to do or to tell me, reply "
              "only “Seen.”, without running any tool.") % (EVENT_MARK, "\n".join(lines[-EVENT_MAX:])))
    text += (_(" If one of them comes back to me, create %s/<name>/TOI with, in one line, what you expect from me: "
               "that is what notifies me. Otherwise, the front assumes you are taking care of it.")
             % os.path.join(coord, "children"))
    try:
        launch = launch_read()
    except Exception:
        launch = None
    if launch and launch.get("auto_switch") is True:
        text += (_(" Launches: the automatic account switch is on: launch as many children as the parallelism set for "
                   "the project allows, without looking at the usage. This rule replaces the threshold and the %s one "
                   "in your instruction.") % i18n.percent(80))
    elif launch and isinstance(launch.get("can_launch"), int) and not isinstance(launch.get("can_launch"), bool):
        n = launch["can_launch"]
        how = _("set by me") if launch.get("mode") == "fixe" else _("automatic")  # i18n-ok : identifiant (mode de launch.json)
        if n >= 1:
            text += (_(" Launches: you may launch at most %s (threshold %s, %s, account at %s).")
                     % (stats._plural(n, "new child", "new children"), i18n.percent(launch.get("threshold")), how,
                        i18n.percent(_whole_or_decimal(launch.get("pct")))))
        else:
            # La raison : le texte de launch.json sans sa consigne (« Ne lance plus d'enfant sur … : »), dite avec ma voix.
            why = str(launch.get("text") or "").strip().rstrip(".").strip()
            why = why.replace("fixé par toi", "fixé par moi").replace("set by you", "set by me")  # i18n-ok : le texte de launch.json, dans l'une ou l'autre langue
            cut = re.search(r"(?: : |: )", why)
            why = why[cut.end():] if cut else why
            text += _(" Launches: do not launch any more for now and tell me: %s.") % (why[:1].lower() + why[1:])
        if n >= 1:  # can_launch date de `at` (jusqu'à trois minutes) : les enfants lancés depuis ne sont pas comptés
            try:
                when = time.strftime("%H:%M", time.localtime(float(launch.get("at"))))
            except (TypeError, ValueError, OverflowError, OSError):
                when = ""
            if when:
                text += _(" This number counts the children launched up to %s: subtract those you have launched since.") % when
        text += _(" This rule replaces the %s one in your instruction.") % i18n.percent(80)
    if any('"rappel"' in ln for ln in lines[-EVENT_MAX:]):
        # Dit ici en entier : un coordinateur lancé avant les rappels n'a pas la puce « rappel » dans sa consigne.
        text += (_(" A “rappel” (reminder) is an event left without follow-up since your reply, and the only one that will come: "
                   "resume the child if it is time; if it is waiting for another PR to be merged, write that other PR's URL "
                   "(never its own) in %s/<name>/WAIT, and you will be told when it is merged "
                   "(waits_merged); if it is up to me to act, create its TOI file. If you do none of this, "
                   "the front will pass it on to me.") % os.path.join(coord, "children"))
    if not os.path.exists(os.path.join(coord, "events.push-noted")):
        # Un coordinateur lancé avant ce fonctionnement a peut-être encore sa vérification toutes les quinze minutes.
        text += _(" Events now reach you this way, as soon as there are any: if you scheduled a periodic check of "
                  "coord/events.sh, delete it (CronList then CronDelete) and do not schedule it again.")
    return text


def events_pass(slug, root, coord, now=None):
    """Un passage sur un projet : remet les événements non lus s'il le faut. Renvoie ce qui s'est passé, en un mot."""
    now = now or time.time()
    if os.path.exists(os.path.join(coord, "PAUSED")):
        return "pause"  # i18n-ok : identifiant (mot de retour, lu par les tests)
    lines, total = unread_events(coord)
    if not lines:
        return "rien"  # i18n-ok : identifiant
    if now - _EVENT_SENT.get(slug, 0) < EVENT_GAP:
        return "trop tôt"  # i18n-ok : identifiant
    rows = []
    for ln in lines:
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        if isinstance(d, dict):
            rows.append(d)
    if not events_urgent(rows, root, coordinator_session(root), now):
        return "rien d'urgent"  # i18n-ok : identifiant
    s = coordinator_session(root, force=True)
    if activity_of(s) not in ("idle", "asleep"):
        return "coordinateur occupé ou absent"  # i18n-ok : identifiant ; on repassera : les événements restent non lus
    if box_inflight(coord, "coordinateur"):
        return "un message lui part"  # i18n-ok : identifiant ; il va s'y mettre : les événements attendront son tour suivant
    ok, _why = deliver(root, s, event_message(coord, lines))
    if not ok:
        return "pas remis"  # i18n-ok : identifiant
    _EVENT_SENT[slug] = time.time()
    relay_note(coord, total - len(lines), total, _EVENT_SENT[slug])
    try:
        with open(os.path.join(coord, "events.offset"), "w", encoding="utf-8") as f:
            f.write("%d\n" % total)
        open(os.path.join(coord, "events.push-noted"), "a").close()
    except OSError:
        pass
    return "remis"  # i18n-ok : identifiant


def events_worker():
    """Remet au coordinateur de chaque projet les événements qui demandent d'agir. Attendre ne coûte aucun token."""
    while True:
        time.sleep(20)
        try:
            roots = project_roots()
            for slug, coord in projects():
                if roots.get(slug):
                    for step in (events_pass, relay_turns, relay_remind):  # un projet qui plante ne bloque pas les autres
                        try:
                            if step is relay_turns:
                                step(roots[slug], coord)
                            else:
                                step(slug, roots[slug], coord)
                        except Exception:
                            pass
        except Exception:  # la boucle ne doit jamais s'arrêter
            pass


# ---------------------------------------------------------------------------
# Ce qui est parti chez le coordinateur
# ---------------------------------------------------------------------------
# Un enfant bloqué sur une question, en échec, dont la fusion est refusée ou dont la CI échoue : le superviseur le note
# dans le journal, et le front remet l'événement au coordinateur, qui répond à l'enfant, le relance ou choisit d'attendre
# (une CI qui tourne, une autre PR à fusionner d'abord). Tant que c'est en route ou qu'il s'en occupe, ce n'est pas à toi :
# l'enfant est « Chez le coordinateur », hors de ce qui t'attend.
# Il ne te le passe que de façon explicite : il écrit <COORD_DIR>/children/<nom>/TOI, une ligne qui dit ce qu'il attend
# de toi. Ce marqueur compte s'il est postérieur à l'événement et si l'enfant n'a pas travaillé depuis (relayBack, relayWhy) ;
# le front ne le supprime jamais. Sans marqueur, « l'enfant n'est pas reparti » ne veut pas dire « c'est pour toi » : le
# coordinateur a pu choisir d'attendre. L'enfant reste « Chez le coordinateur » (relayHeld), sans notification.
# Garde-fou contre l'oubli : si l'enfant n'est toujours pas reparti RELAY_GRACE après la fin du tour du coordinateur,
# puis RELAY_REMIND de plus, le passage périodique (relay_remind) lui écrit UN rappel dans le journal (événement
# « rappel »), qui part par le chemin normal. Si ce rappel reste lui aussi sans suite, l'enfant revient « En attente de
# toi » (relayBack) et la notification mène au fil du coordinateur. Il n'y a jamais de second rappel pour le même événement.
# Un enfant qui a travaillé depuis l'événement a été relancé : le coordinateur a fait suivre. Ce que le suivi en montre
# encore (un conflit déjà résolu, par exemple) peut dater de sa dernière lecture de la PR : on attend RELAY_GRACE et
# RELAY_LAG après la dernière activité de l'enfant avant de compter le délai du rappel. Cela vaut aussi pour un événement
# remis avant ce fonctionnement, ou lu par le coordinateur lui-même, dont la remise n'a pas laissé de trace.
# Un marqueur n'est périmé que si le journal montre que l'enfant a travaillé depuis (done, blocked, failed...), pas à cause
# d'un activeAt retouché. Quand le superviseur réémet le même événement à moins d'une demi-heure d'intervalle sans que l'enfant
# travaille, la série compte pour un seul : le délai du rappel part de sa première ligne, pas de la dernière.
# Une demande d'autorisation reste à toi seul : le coordinateur ne peut pas y répondre.
# relay_states décide de tout, sans rien écrire ; with_relay l'affiche, relay_remind (passage périodique) émet les rappels.
RELAY_GRACE = 180  # secondes : le temps que l'enfant à qui le coordinateur a écrit soit vu reparti par le suivi
RELAY_REMIND = 1800  # secondes entre le moment où il te serait revenu et le rappel au coordinateur
RELAY_LAG = 300    # secondes en plus quand l'enfant a travaillé depuis : le suivi relit chaque PR toutes les 5 minutes
RELAY_KEEP = 80    # remises gardées dans events.relay.json
_EVENT_ROWS = {}   # dossier du projet -> (signature du journal, ses lignes lues)


def relay_path(coord):
    return os.path.join(coord, "events.relay.json")


def relay_save(coord, rows):
    tmp = relay_path(coord) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rows[-RELAY_KEEP:], f)
    os.replace(tmp, relay_path(coord))


def relay_note(coord, seen, total, at):
    """Après une remise : les lignes du journal parties (de seen à total), et l'heure."""
    rows = read_json(relay_path(coord))
    rows = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
    rows.append({"from": seen, "upto": total, "at": at, "ended": 0})
    try:
        relay_save(coord, rows)
    except OSError:
        pass


def relay_turns(root, coord):
    """Note, pour chaque remise de moins d'un jour, l'heure où s'est fini le tour du coordinateur qui l'a traitée."""
    rows = read_json(relay_path(coord))
    if not isinstance(rows, list):
        return
    now = time.time()
    todo = [r for r in rows if isinstance(r, dict) and not r.get("ended") and now - (r.get("at") or 0) < 86400]
    if not todo:
        return
    reader, _sig = thread_reader(conversation_path((coordinator_session(root) or {}).get("sessionId")))
    end = reader.ended if reader else 0
    changed = False
    for r in todo:
        if end and end > (r.get("at") or 0):
            r["ended"], changed = end, True
    if changed:
        try:
            relay_save(coord, rows)
        except OSError:
            pass


def event_rows(coord):
    """(les lignes du journal des événements, lues en dictionnaires, une place par ligne ; le nombre déjà remis)."""
    path = os.path.join(coord, "events.log")
    try:
        st = os.stat(path)
    except OSError:
        return [], 0
    key = (st.st_mtime_ns, st.st_size)
    hit = _EVENT_ROWS.get(coord)
    if hit and hit[0] == key:
        rows = hit[1]
    else:
        lines, _total = unread_events_all(path)
        rows = []
        for ln in lines:
            try:
                d = json.loads(ln)
            except ValueError:
                d = None
            rows.append(d if isinstance(d, dict) else None)
        if len(_EVENT_ROWS) > 20:
            _EVENT_ROWS.clear()
        _EVENT_ROWS[coord] = (key, rows)
    _unread, total = unread_events(coord)
    return rows, total - len(_unread)


def unread_events_all(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = f.read().split("\n")
    except OSError:
        return [], 0
    if lines and lines[-1] == "":
        lines.pop()
    return lines, len(lines)


def relay_event(c, watch):
    """L'événement qui a porté au coordinateur ce qui arrête cet enfant ; None si c'est à toi seul d'agir."""
    if not isinstance(c, dict) or c.get("ask") or not c.get("name") or not isinstance(c.get("name"), str):
        return None
    group, pr = c.get("group"), c.get("pr")
    if not isinstance(pr, dict):
        pr = {}
    if group == "En attente de toi":  # i18n-ok : identifiant (groupe d'overview.json)
        if c.get("waits") == "closed":
            return "waits_closed"
        if c.get("waits") == "late":
            return "waits_late"
        if c.get("mergeError"):
            return "merge_refused"
        if c.get("state") == "failed":
            return "failed"
        if c.get("state") == "blocked" and "permission" not in str(c.get("waitingFor") or ""):
            return "blocked"
    if group == "Prêt pour relecture" and watch:  # PR_WATCH : le coordinateur envoie la correction à l'enfant ; i18n-ok : identifiant (groupe d'overview.json)
        if pr.get("checks") == "échec":  # i18n-ok : identifiant (état des vérifications d'overview.json)
            return "ci_failed"
        if pr.get("review") == "CHANGES_REQUESTED":
            return "changes_requested"
    return None


# Les lignes du journal qui prouvent que l'enfant a travaillé (ou s'est de nouveau arrêté) : activeAt, lui, est le mtime
# du fichier de sa conversation, souvent retouché sans que l'enfant fasse quoi que ce soit.
RELAY_WORK = ("done", "blocked", "failed", "stopped", "waits_merged")
RELAY_ACTS = ("done", "blocked", "failed", "stopped")  # l'enfant a retravaillé : le suivi l'a vu repartir puis s'arrêter


def relay_toi(coord, name, ev_at, rows):
    """Ce que le coordinateur attend de toi pour cet enfant (son fichier TOI), ou None s'il n'y a pas de marqueur valable :
    postérieur à l'événement remis, et sans ligne de travail de l'enfant dans le journal après lui. Un marqueur périmé est
    ignoré, jamais supprimé."""
    if not SLUG.match(str(name or "")) or str(name).strip(".") == "":
        return None
    path = os.path.join(coord, "children", name, "TOI")
    try:
        mtime = os.stat(path).st_mtime
    except OSError:
        return None
    if mtime < ev_at or any(isinstance(r, dict) and r.get("child") == name and r.get("event") in RELAY_WORK
                            and event_epoch(r) > mtime for r in rows):
        return None
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read(4000)
    except OSError:
        return ""
    line = next((ln for ln in text.split("\n") if ln.strip()), "")
    return " ".join(line.split())[:200]


def relay_states(rows, seen, batches, children, now, coord):
    """Où en est chaque enfant dont un événement a été remis au coordinateur (fonction pure : elle n'écrit rien).
    children : [(enfant de la vue d'ensemble, événement de relay_event)]. Renvoie, par nom, un dictionnaire :
      state  en_route (pas encore remis) | chez_lui (il s'en occupe) | attend (il a choisi d'attendre, sans rappel dû)
             | rappel_du (un rappel est dû) | toi (il te le laisse : fichier TOI) | rendu (resté sans suite après un rappel)
      ev, at (ligne du journal), why (texte pour toi), remind (ligne du rappel ou None), libre (instant où il t'aurait été rendu).
    Un enfant remis sans trace dont rien n'a bougé n'y figure pas : il reste comme il est."""
    out = {}
    for c, ev in children:
        name = c.get("name") if isinstance(c, dict) else None
        at = next((i for i in range(len(rows) - 1, -1, -1) if rows[i] and rows[i].get("child") == name
                   and rows[i].get("event") == ev and not about_permission(rows[i].get("detail"))), None)
        if at is None:
            continue
        ep = event_epoch(rows[at])
        # Sa dernière activité depuis l'événement, lue dans le journal et non dans activeAt : Claude Code retouche le fichier de
        # sa conversation sans qu'il travaille (mise en veille), ce qui repousserait sans fin le rappel.
        acted = max([event_epoch(r) for r in rows[at + 1:] if r and r.get("child") == name and r.get("event") in RELAY_ACTS]
                    or [0])
        first = at  # début de la série : le superviseur réémet le même événement à chaque bascule de la PR
        while True:
            p = next((i for i in range(first - 1, -1, -1) if rows[i] and rows[i].get("child") == name
                      and rows[i].get("event") == ev and not about_permission(rows[i].get("detail"))), None)
            if p is None or event_epoch(rows[first]) - event_epoch(rows[p]) > RELAY_GRACE + RELAY_REMIND + 300 \
                    or any(rows[k] and rows[k].get("child") == name and rows[k].get("event") in RELAY_WORK + ("rappel",)
                           for k in range(p + 1, first)):
                break
            first = p
        st = {"state": "", "ev": ev, "at": at, "why": "", "remind": None, "libre": None}
        if at >= seen:
            st["state"] = "en_route"  # en route vers lui
            out[name] = st
            continue
        toi = relay_toi(coord, name, ep, rows[at + 1:])
        if toi is not None:
            st.update(state="toi", why=toi)  # il te le laisse, explicitement
            out[name] = st
            continue
        batch = next((b for b in batches if b.get("from", 0) <= at < b.get("upto", 0)), None)
        depart = None
        if acted > ep:  # l'enfant a travaillé depuis : il a été relancé
            if batch is not None and not batch.get("ended"):
                st["state"] = "chez_lui"  # le coordinateur n'a pas fini son tour
                out[name] = st
                continue
            libre = max(acted, (batch or {}).get("ended") or 0) + RELAY_GRACE + RELAY_LAG
        elif batch:  # le coordinateur s'en occupe, ou vient de finir son tour
            if not batch.get("ended"):
                st["state"] = "chez_lui"
                out[name] = st
                continue
            libre = batch["ended"] + RELAY_GRACE
            bf = next((b for b in batches if b.get("from", 0) <= first < b.get("upto", 0)), None) if first != at else None
            if bf and bf.get("ended") and acted <= event_epoch(rows[first]):
                depart = min(libre, bf["ended"] + RELAY_GRACE)  # une réémission ne remet pas le délai du rappel à zéro
        else:
            continue  # remis sans trace et l'enfant n'a pas bougé : rien ne dit qu'il s'en est occupé
        st["libre"] = libre
        out[name] = st
        if now <= libre:
            st["state"] = "chez_lui"
            continue
        # Son tour est fini et l'enfant n'est pas reparti : le coordinateur a-t-il choisi d'attendre ? Un seul rappel.
        r = next((i for i in range(len(rows) - 1, first, -1) if rows[i] and rows[i].get("event") == "rappel"
                  and rows[i].get("child") == name and str(rows[i].get("detail") or "").startswith((ev + " ", ev + ":"))), None)
        if r is None:
            st["state"] = "rappel_du" if now >= (libre if depart is None else depart) + RELAY_REMIND else "attend"  # i18n-ok : identifiant (état)
            continue
        st["remind"] = r
        rt = event_epoch(rows[r])
        rbatch = None if r >= seen else next((b for b in batches if b.get("from", 0) <= r < b.get("upto", 0)), None)
        if r >= seen or (rbatch is not None and (not rbatch.get("ended") or now - rbatch["ended"] <= RELAY_GRACE)):
            st["state"] = "attend"  # le rappel n'est pas encore traité ; i18n-ok : identifiant (état)
            continue
        if r < seen and rbatch is None and now - rt <= RELAY_GRACE + RELAY_LAG:
            st["state"] = "attend"  # lu sans remise du front (le coordinateur a lancé events.sh) : il est en train de le traiter ; i18n-ok : identifiant (état)
            continue
        if acted > rt and now - max(acted, (rbatch or {}).get("ended") or 0) <= RELAY_GRACE + RELAY_LAG:
            st["state"] = "attend"  # relancé après le rappel : on laisse au suivi le temps de le voir ; i18n-ok : identifiant (état)
            continue
        st.update(state="rendu", why=_("left without follow-up after a reminder to the coordinator"))
    return out


def relay_inputs(coord, root, data, wait=True):
    """(rows, seen, batches, [(enfant, événement)]) pour relay_states ; None s'il n'y a personne à qui remettre."""
    if (not isinstance(data, dict) or not isinstance(data.get("children"), list) or not data["children"]
            or os.path.exists(os.path.join(coord, "PAUSED"))):
        return None  # en pause, le front ne remet rien au coordinateur
    watch = config_line(root, "PR_WATCH") == "on"
    todo = [(c, ev) for c in data["children"] for ev in [relay_event(c, watch)] if ev]
    if not todo or activity_of(coordinator_session(root, wait=wait)) in ("none", "terminal"):
        return None  # personne à qui le remettre : c'est à toi
    rows, seen = event_rows(coord)
    batches = read_json(relay_path(coord))
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
    batches = [b for b in batches if isinstance(b, dict) and num(b.get("from", 0)) and num(b.get("upto", 0))
               and num(b.get("at", 0)) and num(b.get("ended") or 0)] if isinstance(batches, list) else []
    return rows, seen, batches, todo


TOLD_MAX = 900  # secondes : au-delà, ce que tu as répondu au coordinateur est de nouveau à toi, même s'il travaille encore
# Le début de ce que coord/start-coordinator.sh écrit lui-même au coordinateur, dans les deux langues (test_waiting le vérifie).
SERVICE_TEXTS = ("Your session has been relaunched in a copy", "Ta session a été relancée dans une copie",  # i18n-ok : débuts de messages reconnus
                 "Your session stopped on an error", "Ta session s'est arrêtée sur une erreur",  # i18n-ok : débuts de messages reconnus
                 "Start: read the project configuration", "Démarre : lis la configuration")  # i18n-ok : débuts de messages reconnus


def told_coordinator(coord, root, since):
    """Ce que tu as écrit au coordinateur après l'instant since, et dont il s'occupe : [(quand, texte, le seul enfant qui
    t'attendait alors ou "", depuis quand tu lui réponds)]. Un message y est tant qu'il part, tant que le tour qu'il a ouvert dure (TOLD_MAX au plus),
    et RELAY_GRACE après, le temps qu'un enfant relancé soit vu au travail. Une commande « / », un message automatique du
    front ou de ses scripts n'en sont pas ; un message écrit avant since et remis après non plus. Tapé dans un terminal, il
    compte, sans qu'on sache qui t'attendait."""
    def alone(r):
        who = r.get("alone")
        return (who[0], who[1]) if (isinstance(who, list) and len(who) == 2 and isinstance(who[0], str)
                                    and isinstance(who[1], (int, float))) else ("", 0)
    now, out = time.time(), []
    for r in outbox(coord).get("coordinateur") or []:
        if ((r.get("at") or 0) >= since and not r.get("auto") and not command_word(r["text"])
                and (r["state"] in ("queued", "delivering", "sending")
                     or (r["state"] == "sent" and now - (r.get("sent_at") or 0) < BOX_NEXT))):
            out.append((r["at"], own_words(r["text"])) + alone(r))
    s = coordinator_session(root, wait=False)
    reader = thread_reader(conversation_path((s or {}).get("sessionId")))[0]
    if not reader:
        return out
    sent, asked, busy = sent_log(coord, "coordinateur"), set(reader.asked), activity_of(s) == "busy"
    mine = [(it.get("at") or 0, flat(it.get("text"))) for it in list(reader.items) if it.get("role") == "me"]
    # Déjà arrivé plus haut dans le fil, un envoi du front n'est pas ce message-ci : tu as retapé « oui » ailleurs.
    cut, first = {}, min([r.get("at") or 0 for r in sent] or [now]) - 5
    for at, text in mine:
        if at >= first:
            cut[at, text] = sent_parts(sent, text, at)
            gone = {id(r) for r, _part in cut[at, text] or []}
            sent = [r for r in sent if id(r) not in gone]
    auto = [r for r in sent_log(coord, "coordinateur") if r.get("auto")]
    for at, text in reversed(mine):
        if at and at < since:
            break
        if at not in asked or command_word(text) or is_wake(text) or text.startswith(SERVICE_TEXTS + (INTERRUPTED,)):
            continue
        end = next((t for t in reader.ends if t > at), 0)  # la fin du tour que ce message a ouvert
        if now - end > RELAY_GRACE if end else now - at > (TOLD_MAX if busy else RELAY_GRACE):
            continue
        parts = cut.get((at, text))
        if parts is None and sent_parts(auto, text, at):
            continue  # une tâche planifiée que ce fil montre deux fois : elle n'est toujours pas de toi
        out += ([(at, own_words(text), "", 0)] if parts is None else
                [(r["at"], own_words(part)) + alone(r) for r, part in parts if not r.get("auto") and (r.get("at") or 0) >= since])
    return out


def own_words(text):
    """Un message ramené sur une ligne, sans la liste des pièces jointes que le front lui ajoute."""
    return flat(text).split(ATTACH_HEAD, 1)[0].strip()


def cited(text, children):
    """(les enfants que ce message désigne, ceux dont il parle peut-être). Désigné : leur nom ou leur titre y est en entier ;
    un seul mot courant (« front », « Tarif »), ou le titre d'un enfant résolu, ne compte que mis en avant : « pour front »,
    « front : oui », « "front" ». Un titre contenu dans un autre, au même endroit, ne compte pas. Peut-être : ce mot glissé
    dans une phrase, un morceau de nom (« t12 », « login » pour t12-login), le numéro d'une PR, un titre que deux enfants
    partagent ; chaque mention y est le groupe des enfants qu'elle peut viser."""
    low, words, bits = text.casefold(), {}, {}
    stem = lambda w: w.rstrip("sx") if len(w) > 4 else w
    said, over = {stem(w) for w in re.findall(r"\w+", low)}, set()
    numbers = set(re.findall(r"(?:#|(?<!\w)pr (?:n ?° ?)?|/pull/)(\d+)", low))
    for c in children:
        name, title = flat(c["name"]).casefold(), flat(c.get("title")).casefold()
        parts, pr = re.split(r"[\W_]+", name), c["pr"] if isinstance(c.get("pr"), dict) else {}
        if c.get("group") == "Résolu":  # i18n-ok : identifiant (groupe d'overview.json)
            over.add(c["name"])
            parts = [p for p in parts[:1] if not p.isdigit() and not p.isalpha()]  # d'un vieil enfant, seul son numéro : « t12 »
        for word in {name, title} - {""}:
            if word in low:
                words.setdefault(word, {})[c["name"]] = not word.isalpha() and (word == name or c["name"] not in over)
        for bit in said.intersection(stem(p) for p in parts if len(p) > (3 if p.isalpha() else 2 if p.isdigit() else 1)):
            bits.setdefault(bit, set()).add(c["name"])
        number = re.search(r"/(\d+)/?$", str(pr.get("url") or ""))
        if number and number.group(1) in (said | numbers if pr.get("state") == "OPEN" and c["name"] not in over else numbers):
            bits.setdefault("#" + number.group(1), set()).add(c["name"])
    named, end = set(), 0
    found = re.finditer(r"(?<![\w-])(?=(%s)(?![\w-]))" % "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True)), low) if words else ()
    for m in found:
        word, who = m.group(1), words[m.group(1)]
        if m.end(1) <= end:
            continue  # contenu dans un titre plus long, déjà vu
        end = m.end(1)
        shown = (any(who.values()) or re.match(r"\s*[:=»\"”`]", low[end:end + 3])
                 or re.search(r"(?:(?<!\w)(?:pour|for)\s+|[«\"“`]\s*)$", low[max(0, m.start() - 8):m.start()]))  # i18n-ok : lit les deux langues
        if shown and len(who) == 1:
            named.update(who)
        elif shown or set(who) - over:
            bits.setdefault(word, set()).update(who)
    return named, list(bits.values())


def told_children(coord, root, left, children):
    """Parmi les enfants que le coordinateur t'a laissés, ceux dont tu viens de lui parler : {nom: depuis quand}. left :
    [(enfant, depuis quand il t'est laissé)] ; children : tous ceux du projet. Chaque message vaut pour ceux qu'il désigne ; s'il ne parle d'aucun enfant, pour le seul
    qui t'attendait quand tu l'as envoyé (only_waiting). Dans le doute, ils restent : chacun partira une fois relancé."""
    said = told_coordinator(coord, root, min(since for _c, since in left)) if left else []
    told, known = {}, [c for c in children if isinstance(c, dict) and isinstance(c.get("name"), str) and c["name"]]
    for at, text, alone, first in said:
        still = {c["name"] for c, since in left if since <= at}
        named, maybe = cited(text, known) if still else ((), ())
        for name in still.intersection(named or ([alone] if all(alone in who for who in maybe) else [])):
            began = at if named else first
            told[name] = min(told.get(name, began), began)
    return told


def left_at(coord, name, st, rows):
    """Quand cet enfant t'est revenu : l'heure du fichier TOI du coordinateur, ou celle du rappel resté sans suite."""
    if st["state"] == "rendu":
        return event_epoch(rows[st["remind"]])
    try:
        return os.stat(os.path.join(coord, "children", name, "TOI")).st_mtime
    except OSError:
        return time.time()


def with_relay(slug, data):
    """La vue d'ensemble, où un enfant dont le coordinateur s'occupe passe « Chez le coordinateur ». Elle part de la liste
    des sessions déjà connue (voir with_asks)."""
    if not isinstance(data, dict) or not isinstance(data.get("children"), list) or not data["children"]:
        return data
    coord, root = dict(projects()).get(slug), project_roots().get(slug)
    if not coord or not root:
        return data
    inputs = relay_inputs(coord, root, data, wait=False)
    if not inputs:
        return data
    rows, seen, batches, todo = inputs
    states = relay_states(rows, seen, batches, todo, time.time(), coord)
    told = told_children(coord, root, [(c, left_at(coord, c["name"], states[c["name"]], rows)) for c, _ev in todo
                                       if (states.get(c["name"]) or {}).get("state") in ("toi", "rendu")], data["children"])
    kids = []
    for c in data["children"]:
        st = states.get(c.get("name")) if isinstance(c, dict) else None
        if st and st["state"] in ("en_route", "chez_lui"):
            c = dict(c, group="Chez le coordinateur", relay=st["ev"])  # i18n-ok : identifiant (groupe d'overview.json)
        elif st and st["state"] in ("attend", "rappel_du"):  # i18n-ok : identifiant (état)
            c = dict(c, group="Chez le coordinateur", relay=st["ev"], relayHeld=True)  # il a choisi d'attendre ; i18n-ok : identifiant (groupe d'overview.json)
        elif st and st["state"] in ("toi", "rendu") and c["name"] in told:
            c = dict(c, group="Chez le coordinateur", relay=st["ev"],  # tu lui as répondu ; i18n-ok : identifiant (groupe d'overview.json)
                     relayTold=(st["state"] == "toi" and st["why"]) or True, relayToldAt=told[c["name"]])
        elif st and st["state"] in ("toi", "rendu"):
            c = dict(c, group="En attente de toi", relay=st["ev"], relayBack=True)  # il te le laisse ; i18n-ok : identifiant (groupe d'overview.json)
            if st["state"] == "rendu":
                c["relayFrom"] = "rappel"  # resté sans suite même après un rappel : il ne te le laisse pas, c'est le front
            elif st["why"]:
                c["relayWhy"] = st["why"]
        kids.append(c)
    return dict(data, children=kids)


def relay_remind(slug, root, coord, now=None):
    """Passage périodique : écrit dans le journal UN rappel pour chaque enfant que le coordinateur n'a pas relancé alors
    que l'événement est toujours là. Renvoie les noms rappelés. Jamais appelée pendant le rendu d'une page."""
    now = now or time.time()
    data = read_json(os.path.join(coord, "overview.json"))
    inputs = relay_inputs(coord, root, data)
    if not inputs:
        return []
    rows, seen, batches, todo = inputs
    sent = []
    for name, st in relay_states(rows, seen, batches, todo, now, coord).items():
        if st["state"] != "rappel_du":
            continue
        if relay_write(coord, name, st["ev"], st["at"], rows[st["at"]], now):
            sent.append(name)
    return sent


def relay_write(coord, name, ev, at, row, now):
    """Ajoute la ligne « rappel » au journal, sauf si elle y est déjà (relue sur le disque, pas dans le cache)."""
    path = os.path.join(coord, "events.log")
    fresh, _n = unread_events_all(path)
    for ln in fresh[at + 1:]:
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        if (isinstance(d, dict) and d.get("event") == "rappel" and d.get("child") == name
                and str(d.get("detail") or "").startswith((ev + " ", ev + ":"))):
            return False
    if at >= len(fresh):
        return False
    line = json.dumps({"t": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now)), "child": name, "event": "rappel",
                       "detail": _("%s: %s (reported at %s, the cause has still been there since your reply)")
                                 % (ev, " ".join(str(row.get("detail") or "").split())[:160],
                                    time.strftime("%H:%M", time.localtime(event_epoch(row))))}, ensure_ascii=False) + "\n"
    try:
        with open(path, "ab+") as f:
            f.seek(0, os.SEEK_END)
            lonely = False
            if f.tell():
                f.seek(-1, os.SEEK_END)
                lonely = f.read(1) != b"\n"  # le journal ne finit pas par un saut de ligne : ne pas coller la ligne
            f.write((("\n" if lonely else "") + line).encode("utf-8"))  # une seule écriture, en ajout
    except OSError:
        return False
    _EVENT_ROWS.pop(coord, None)
    return True


def schedule_page(slug, coord, note=""):
    tasks = [dict(t, when=planning.describe(t)) for t in planning.load(coord)]
    return ui.schedule(slug, tasks, TOKEN, global_info(), note, paused=os.path.exists(os.path.join(coord, "PAUSED")))


def view_page(slug, root, coord, note=""):
    try:
        st = os.stat(view_path(coord))
        info = {"mtime": st.st_mtime, "size": st.st_size}
    except OSError:
        info = None
    act = activity_of(coordinator_session(root))
    ask = "terminal" if act == "terminal" else ("start" if act == "none" else "send")
    return ui.custom_view(slug, info, TOKEN, global_info(), note, ask, _(VIEW_WISH), VIEW_SANDBOX)  # i18n-ok : VIEW_WISH vient de N_()


# ---------------------------------------------------------------------------
# Suppressions : un enfant, un projet, un compte
# ---------------------------------------------------------------------------
TRASH = os.path.join(os.path.dirname(FRONT), "_corbeille")  # i18n-ok : identifiant (nom de dossier rangé sur le disque)


def child_names(coord):
    base = os.path.join(coord, "children")
    try:
        return sorted(n for n in os.listdir(base) if SLUG.match(n) and not n.startswith("_") and os.path.isdir(os.path.join(base, n)))
    except OSError:
        return []


CLEAN_BUSY = 75  # PASS_BUSY d'overview.py : un autre passage du superviseur tourne encore


def delete_child(root, coord, name):
    """Supprime la session et le dossier de travail d'un enfant, puis range son dossier à la corbeille du projet.
    Claude Code refuse de lui-même s'il reste du travail non committé ou non poussé : rien n'est forcé."""
    s = find_session(root, name, force=True)
    if s is not None:
        if activity_of(s) == "busy" or waits_on_command(s):
            return False, _("It is working: stop its session first.")
        rc, out = run_script(["bash", os.path.join(root, "coord", "clean-children.sh"), name], root, timeout=200)
        sessions(force=True)
        if find_session(root, name, force=True) is not None:
            if rc == CLEAN_BUSY:  # Claude Code n'a pas été appelé : ne pas l'accuser d'un refus
                return False, _("Another pass of the supervisor is still running: nothing was deleted, try again in a minute.")
            return False, (_("Claude Code refused to delete its session, usually because there is uncommitted or unpushed "
                            "work left. ") + " ".join(scrub(out).split())[-200:])
    folder = os.path.join(coord, "children", name)
    try:
        if os.path.isdir(folder):
            to_trash(coord, folder)
        task = next((t for t in customview.load(coord) if t["name"] == name), None)
        if task is not None and task.get("state") != "fait":  # i18n-ok : identifiant (état de la vue) ; une tâche abandonnée ne reste pas « en cours » dans la vue
            customview.remove_task(coord, name, "toi")  # i18n-ok : identifiant (auteur de la suppression)
    except (OSError, ValueError) as exc:
        return False, _("The session is deleted, but its folder could not be put away: %s") % exc
    return True, _("Its session and its working folder are deleted. Its tracking folder is in the project trash, on the computer.")


def registry_line(slug):
    """(dossier de coordination, dossier du projet) tels qu'ils sont inscrits, même si l'un des deux a disparu."""
    try:
        with open(REGISTRY, encoding="utf-8") as f:
            for line in f.read().splitlines():
                p = line.split("\t")
                if p and p[0] == slug:
                    return (p[1] if len(p) > 1 else ""), (p[2] if len(p) > 2 else "")
    except OSError:
        pass
    return None


def delete_project(slug, with_folder):
    """Retire un projet du suivi : ses sessions et son superviseur sont arrêtés, il sort de la liste. Le dossier
    du projet n'est jamais touché ; son dossier de coordination ne part à la corbeille que si tu le demandes."""
    found = registry_line(slug)
    if found is None:
        return False, _("This project is not registered.")
    coord, root = found
    script = os.path.join(root, "coord", "watch.sh") if root else ""
    if script and os.path.isfile(script):
        for who in ["coordinateur"] + (child_names(coord) if coord else []):  # i18n-ok : identifiant (destinataire)
            stop_session(root, who)
        run_script(["bash", script, "stop"], root, timeout=90)
    elif script and sys.platform.startswith("linux"):
        # Dossier disparu : plus de watch.sh pour retirer son unité systemd, service.sh le fait.
        run_script(["bash", "-c", '. "$1" && svc_ok && svc_others "$2" ""', "helie", os.path.join(BIN, "service.sh"),
                    script], HOME, timeout=90)
    try:
        with open(REGISTRY, encoding="utf-8") as f:
            lines = f.read().splitlines()
        tmp = REGISTRY + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("".join(l + "\n" for l in lines if l.split("\t")[0] != slug))
        os.replace(tmp, REGISTRY)
    except OSError as exc:
        return False, _("The project list could not be rewritten: %s") % exc
    where = ""
    looks_right = coord and all(os.path.isdir(os.path.join(coord, d)) for d in ("project", "children"))
    if with_folder and looks_right and os.path.realpath(coord) not in (os.path.realpath(HOME), os.path.realpath(root or "/")):
        try:
            os.makedirs(TRASH, exist_ok=True)
            dest = os.path.join(TRASH, "%s-%s" % (slug, time.strftime("%Y%m%d-%H%M%S")))
            shutil.move(coord, dest)
            where = _(" Its coordination folder is in the tracking trash, on the computer: %s.") % short_path(dest)
        except OSError as exc:
            where = _(" Its coordination folder could not be moved (%s): it stayed in place.") % exc
    elif coord:
        where = _(" Its coordination folder stayed in place: %s.") % short_path(coord)
    sessions(force=True)
    return True, _("The project %s is removed from tracking.%s The project folder itself was not touched.") % (slug, where)


def rename_account(number, name):
    """Donne un nom court à un compte dans claude-swap, ou l'enlève si le nom est vide."""
    rows = accounts(force=True).get("accounts") or []
    target = next((a for a in rows if str(a.get("number")) == str(number)), None)
    if target is None:
        return False, _("This account does not exist.")
    # Un nom qui commence par un tiret serait lu par claude-swap comme une option : refusé, comme un nombre seul.
    if name and (not ALIAS.match(name) or name.isdigit() or name.startswith("-")):
        return False, _("This name does not work: letters, digits, dot, hyphen and underscore, no space, "
                       "not a number alone, and no hyphen first.")
    if name and any(a is not target and str(a.get("alias") or "").lower() == name.lower() for a in rows):
        return False, _("Another account already has this name.")
    if name == str(target.get("alias") or ""):
        return True, ""
    cswap = acc.find_cswap()
    if not cswap:
        return False, _("claude-swap is not installed on this computer.")
    rc, out, err = acc.run([cswap, "alias", str(int(target["number"]))] + ([name] if name else ["--unset"]), timeout=30)
    forget_accounts()
    if rc != 0:
        return False, _("claude-swap did not rename the account: ") + " ".join(scrub(out + " " + err).split())[-240:]
    return True, ""


def remove_account(number):
    """Retire un compte de claude-swap. Le compte actif ne se retire pas : il faut d'abord passer sur un autre."""
    rows = accounts(force=True).get("accounts") or []
    target = next((a for a in rows if str(a.get("number")) == str(number)), None)
    if target is None:
        return False, _("This account does not exist.")
    if target.get("active"):
        return False, _("This is the active account: switch to another account first.")
    cswap = acc.find_cswap()
    if not cswap:
        return False, _("claude-swap is not installed on this computer.")
    try:  # claude-swap demande une confirmation : la tienne a été donnée sur la page précédente
        r = subprocess.run([cswap, "remove", str(int(target["number"]))], input=b"y\n", capture_output=True, timeout=60,
                           env=tool_env())
        out = (r.stdout + r.stderr).decode("utf-8", "replace")
    except (OSError, subprocess.TimeoutExpired) as exc:
        out = str(exc)
    forget_accounts()
    if any(str(a.get("number")) == str(number) for a in accounts(force=True).get("accounts") or []):
        return False, _("claude-swap did not remove the account: ") + " ".join(scrub(out).split())[-240:]
    return True, _("The account %s is removed.") % (target.get("label") or number)


# ---------------------------------------------------------------------------
# Notifications : un message quand quelque chose t'attend
# ---------------------------------------------------------------------------
NOTIFY = os.path.join(FRONT, "notify.json")
NOTIFIED = os.path.join(FRONT, "notified.json")
HANDLE = re.compile(r"^(\+?[0-9][0-9 .-]{5,20}[0-9]|[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,80}\.[A-Za-z]{2,24})$")
# Le destinataire et le texte sont passés en arguments, jamais écrits dans le script.
MESSAGE_SCRIPT = ["osascript", "-e", "on run argv", "-e", 'tell application "Messages"',
                  "-e", "set acct to 1st account whose service type = iMessage",
                  "-e", "send (item 2 of argv) to participant (item 1 of argv) of acct",
                  "-e", "end tell", "-e", "end run"]
IMESSAGE = sys.platform == "darwin"  # l'app Messages n'existe que sur Mac
_NOTIFY_FAIL = {"t": 0.0}
_NOTIFY_NOTE = {"t": 0.0, "note": "", "error": ""}  # ce que la dernière action de la page des notifications a donné


def notify_config():
    """Le réglage de l'iMessage. Hors Mac, un destinataire enregistré ne fait rien."""
    cfg = read_json(NOTIFY) if IMESSAGE else None
    return cfg if isinstance(cfg, dict) else {}


def save_notify(cfg):
    tmp = NOTIFY + ".tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False)
    os.replace(tmp, NOTIFY)


def send_message(to, text):
    """Envoie un iMessage depuis l'app Messages de ce Mac. Renvoie (réussi, ce qui a manqué)."""
    to = to.strip() if "@" in to else re.sub(r"[ .-]", "", to)
    try:
        r = subprocess.run(MESSAGE_SCRIPT + [to, text], capture_output=True, timeout=60)
    except subprocess.TimeoutExpired:
        return False, _("Messages did not answer. macOS is probably waiting for your approval on the Mac screen: “allow to "
                         "control Messages”. Accept it there, once, then try again.")
    except OSError as exc:
        return False, _("The sending could not be started: %s") % exc
    if r.returncode != 0:
        err = " ".join(r.stderr.decode("utf-8", "replace").split())
        if "-1743" in err or "not authorized" in err.lower() or "autoris" in err.lower():  # i18n-ok : identifiant (message d'erreur de macOS en français)
            return False, (_("macOS does not yet allow this Mac to control Messages. On the Mac: System Settings, Privacy "
                             "& Security, Automation, then allow Messages for the front (python). Detail: ") + err[-160:])
        return False, _("Messages refused the sending. Check that iMessage is signed in on this Mac and that the recipient is right. Detail: ") + err[-200:]
    return True, ""


def public_url():
    """L'adresse du front sur ton réseau Tailscale, pour qu'une notification y mène d'un toucher."""
    dns = str((read_json(IDENTITY) or {}).get("dns") or "")
    if not dns:
        return ""
    port, on = "8443", "on"
    try:
        with open(os.path.join(FRONT, "config.env"), encoding="utf-8") as f:
            for line in f:
                m = re.match(r"^(FRONT_TS_PORT|FRONT_TAILSCALE)='([^']*)'", line)
                if m and m.group(1) == "FRONT_TS_PORT":
                    port = m.group(2) or port
                elif m:
                    on = m.group(2)
    except OSError:
        pass
    return "" if on != "on" else "https://%s%s" % (dns, "" if port == "443" else ":" + port)


def asking_child(coord, sid):
    """Le nom de l'enfant dont la session sid demande une autorisation alors que le suivi ne l'a pas encore vue ; "" si ce
    n'est pas un enfant, None si la liste des sessions ne la montre pas encore."""
    s = next((s for s in sessions(wait=False) if isinstance(s, dict) and s.get("sessionId") == sid), None)
    if s is None:
        return None
    name = str(s.get("name") or "")
    return name if child_dir(coord, name) else ""


def attention(slug, coord, root, data, wait=True):
    """Ce qui attend ta réponse dans un projet : ses enfants, son coordinateur, et les sessions que le suivi n'a pas encore
    vues. L'accueil, la colonne de gauche, la barre du haut et les notifications partent tous d'ici : ils ne peuvent
    pas se contredire. data : sa vue d'ensemble, telle que le suivi l'a écrite ; wait : voir with_asks."""
    data, live = with_asks(slug, data, wait)
    kids = [c for c in (data or {}).get("children") or [] if isinstance(c, dict)]
    waits, asked = coordinator_waits(root, live, coord, data, wait=False) if root else ("", False)
    lead = (coordinator_session(root, wait=False) or {}).get("sessionId") if asked else None
    known = {c.get("sessionId") for c in kids}
    others = [(sid, asking_child(coord, sid)) for sid in live if sid not in known and sid != lead] if root else []
    names = [str(c.get("name") or "") for c in kids if c.get("group") == "En attente de toi"]  # i18n-ok : identifiant (groupe d'overview.json)
    counts = {}
    for c in kids:
        counts[c.get("group")] = counts.get(c.get("group"), 0) + 1
    return {"data": data, "live": live, "coordinator": waits, "asked": asked, "lead": lead, "others": others, "counts": counts,
            "waiting": len(names) + len(others) + (1 if waits else 0),
            "who": sorted(names) + [waits] + sorted(sid for sid, _name in others)}


def only_waiting(coord):
    """[le seul enfant dont ce projet attend une réponse de toi en ce moment, depuis quand tu lui réponds] ; None s'il y en a
    plusieurs, ou aucun. Noté avec ce que tu écris au coordinateur : un message qui ne parle d'aucun enfant vaut pour lui.
    Une autorisation ne compte pas, elle se donne dans sa fenêtre ; une question du coordinateur, si. Plus rien ne
    t'attend : la suite de l'échange (« et en version 17 ») vaut pour le seul à qui tu viens de répondre, TOLD_MAX au plus."""
    try:
        slug = next(s for s, c in projects() if c == coord)
        seen = attention(slug, coord, project_roots().get(slug), read_json(os.path.join(coord, "overview.json")) or {}, wait=False)
        now, kids = time.time(), seen["data"].get("children") or []
        names = [c["name"] for c in kids if c.get("group") == "En attente de toi"  # i18n-ok : identifiant (groupe d'overview.json)
                 and not c.get("ask") and "permission" not in str(c.get("waitingFor") or "")]
        if names:
            return [names[0], now] if len(names) == 1 and seen["coordinator"] != "answer" else None
        told = [[c["name"], c["relayToldAt"]] for c in kids if c.get("relayToldAt")]
        return told[0] if len(told) == 1 and now - told[0][1] < TOLD_MAX else None
    except Exception:  # dans le doute, personne : ton message part quoi qu'il arrive
        return None


def waiting_items(held=False):
    """Ce qui t'attend, tous projets confondus. Chaque chose a sa clé, un titre qui dit la raison, une phrase qui dit
    de quoi il s'agit, et la page exacte où la traiter : une notification y mène directement. held : avec ce à quoi tu
    viens de répondre au coordinateur (« held »), pour ne pas te le signaler une seconde fois s'il te le laisse encore."""
    out, roots = [], project_roots()

    def left_key(slug, name, why):  # une autre question du coordinateur sur le même enfant est une autre chose à te dire
        return "%s/%s/relais/%08x" % (slug, name, zlib.crc32(why.encode("utf-8")) if isinstance(why, str) else 0)

    def add(key, title, body, url):
        out.append({"key": key, "title": title, "body": body, "url": url})

    def wanted(asks):  # « lancer une commande : npm test »
        if not asks:
            return ""
        what, detail, _note = ui.ask_summary(asks[0])
        detail = " ".join(detail.split())
        return what + (_(": ") + detail[:90] if detail and len(detail) < 400 else "")

    for slug, coord in projects():
        seen = attention(slug, coord, roots.get(slug), read_json(os.path.join(coord, "overview.json")) or {})
        data, live = seen["data"], seen["live"]
        for c in (data or {}).get("children") or []:
            sid = c.get("sessionId")
            name, group, pr = c.get("name") or "?", c.get("group"), c.get("pr") or {}
            title, page = _("“%s”") % (c.get("title") or name), "/p/%s/c/%s" % (slug, name)
            if group == "En cours" and c.get("stalledFor"):  # i18n-ok : identifiant (groupe d'overview.json)
                add("%s/%s/fige" % (slug, name), _("%s: a child is no longer making progress") % slug,
                    _("%s has produced nothing for %s") % (title, ui.since(c["stalledFor"] * 60)), page)
            if held and c.get("relayTold"):
                out.append({"key": left_key(slug, name, c["relayTold"]), "held": True})
            if c.get("relayBack") and not c.get("ask"):
                add(left_key(slug, name, c.get("relayWhy")), _("%s: the coordinator needs you") % slug,
                    _("about %s: %s") % (title, c["relayWhy"]) if c.get("relayWhy") else
                    _("about %s (%s): left without follow-up after a reminder") % (title, _(ui.RELAY_WHY.get(c.get("relay"), N_("to check"))))  # i18n-ok : libellé de ui, traduit à l'usage
                    if c.get("relayFrom") == "rappel" else  # i18n-ok : identifiant (relayFrom)
                    _("about %s (%s)") % (title, _(ui.RELAY_WHY.get(c.get("relay"), N_("to check")))), "/p/%s/coordinateur" % slug)  # i18n-ok : libellé de ui
            elif group == "En attente de toi" and c.get("ask"):  # i18n-ok : identifiant (groupe d'overview.json)
                what = wanted(live.get(sid))
                add("%s/%s/autorisation" % (slug, name), _("%s: permission to give") % slug,
                    _("%s asks to %s") % (title, what) if what else _("%s is waiting for your permission") % title, page + "#asks")
            elif group == "En attente de toi" and c.get("mergeError"):  # i18n-ok : identifiant (groupe d'overview.json)
                add("%s/%s/fusion" % (slug, name), _("%s: merge refused") % slug,
                    _("%s: %s") % (title, str(c["mergeError"])[:140]), page + "#raison")
            elif group == "En attente de toi" and c.get("state") == "failed":  # i18n-ok : identifiant (groupe d'overview.json)
                add("%s/%s/echec" % (slug, name), _("%s: a child failed") % slug, title, page + "#raison")
            elif group == "En attente de toi" and c.get("waits") == "closed":  # i18n-ok : identifiant (groupe d'overview.json)
                add("%s/%s/attente-fermee" % (slug, name), _("%s: an awaited PR was closed") % slug,
                    _("%s was waiting for a PR closed without merging") % title, page + "#raison")
            elif group == "En attente de toi" and c.get("waits") == "late":  # i18n-ok : identifiant (groupe d'overview.json)
                add("%s/%s/attente-finie" % (slug, name), _("%s: a child to resume") % slug,
                    _("%s has not resumed after the merge of the PRs it was waiting for") % title, page + "#raison")
            elif group == "En attente de toi":  # i18n-ok : identifiant (groupe d'overview.json)
                add("%s/%s/attend" % (slug, name), _("%s: an answer is waiting") % slug, _("%s is waiting for your answer") % title,  # i18n-ok : identifiant (clé de notification)
                    page + "#raison")
            elif group == "Prêt pour relecture":  # i18n-ok : identifiant (groupe d'overview.json)
                add("%s/%s/relecture" % (slug, name), _("%s: PR to review") % slug,
                    title + (_(", PR %s") % pr["number"] if pr.get("number") else ""), page + "#raison")
            elif group == "En pause":  # i18n-ok : identifiant (groupe d'overview.json)
                # Tu as demandé la pause : rien à te signaler tant qu'elle dure. Levée depuis un quart d'heure sans qu'il
                # ait été relancé, il t'attend (coord/resume.sh met sa marque à l'heure de la levée).
                try:
                    idle = time.time() - os.path.getmtime(os.path.join(coord, "children", name, "PAUSED"))
                except OSError:
                    idle = 0
                if (idle > RESUME_WAIT and not os.path.exists(os.path.join(coord, "PAUSED")) and SLUG.match(name)
                        and not resume_asked(coord, name)):
                    add("%s/%s/pause" % (slug, name), _("%s: a child is still paused") % slug,
                        _("%s has been waiting to be resumed since the pause was lifted") % title, page + "#raison")
            elif group == "Arrêté":  # i18n-ok : identifiant (groupe d'overview.json)
                add("%s/%s/arret" % (slug, name), _("%s: a child has stopped") % slug,
                    _("%s stopped before finishing") % title, page + "#raison")
        if slug in roots:
            waits, asked = seen["coordinator"], seen["asked"]
            pending = [live[seen["lead"]]] if asked else []
            for sid, name in seen["others"]:
                if name is None and time.time() - (live[sid][0].get("asked_at") or 0) < 60:
                    _SESS_WANT.set()
                    continue  # elle vient de naître : au prochain passage, la liste relue dira qui demande
                if not name:
                    pending.append(live[sid])
                    continue
                what = wanted(live[sid])  # un enfant que le suivi verra à son prochain passage : la même clé qu'alors
                add("%s/%s/autorisation" % (slug, name), _("%s: permission to give") % slug,
                    _("%s asks to %s") % (_("“%s”") % name, what) if what else _("%s is waiting for your permission") % (_("“%s”") % name),
                    "/p/%s/c/%s#asks" % (slug, name))
            if waits == "failed":
                add("%s/coordinateur/echec" % slug, _("%s: the coordinator stopped") % slug,  # i18n-ok : identifiant (clé de notification)
                    _("It stopped on an error: resume it from its thread."), "/p/%s/coordinateur#raison" % slug)
            elif waits and not asked:  # une autorisation demandée ailleurs que par le front, ou une question à la fin de son tour
                add("%s/coordinateur/%s" % (slug, "permission" if waits == "permission" else "attend"),  # i18n-ok : identifiant (clé de notification)
                    _("%s: permission to give") % slug if waits == "permission" else _("%s: an answer is waiting") % slug,
                    _("The coordinator is waiting for your permission") if waits == "permission"
                    else _("The coordinator is waiting for your answer"), "/p/%s/coordinateur" % slug)
            if pending:
                what = wanted(pending[0])
                add("%s/coordinateur/autorisation" % slug, _("%s: permission to give") % slug,
                    _("The coordinator asks to %s") % what if what else _("The coordinator is waiting for your permission"),
                    "/p/%s/coordinateur#asks" % slug)
    try:
        if auto.enabled():
            st, alive = auto.status(), auto.running() is not None
            since_t = max(ui.parse_time(st.get("updated")) or 0, ui.parse_time((read_json(auto.CONFIG) or {}).get("changed")) or 0)
            down_t = ui.parse_time(st.get("downSince"))
            # Arrêtée : plus aucun `run` depuis trois minutes, ou une série de plantages qui dure depuis trois minutes
            # (downSince ne se remet à zéro qu'au premier relevé qui suit une relance : une seule notification).
            if (not alive and since_t and time.time() - since_t >= 180) or (down_t and time.time() - down_t >= 180):
                err = st.get("lastError")
                last = (err.get("text") or err.get("message")) if isinstance(err, dict) else None
                if not last:
                    exits = [h for h in auto.history(30) if h.get("event") == "helie-exit"]
                    last = (_("claude-swap stopped (code %s)") % exits[0].get("code")) if exits and exits[0].get("code") is not None \
                        else _("claude-swap cannot be found on this computer") if exits and exits[0].get("missing") else _("claude-swap is no longer answering")
                add("autoswitch-down", _("Automatic switch stopped"), " ".join(str(last).split())[:200], "/comptes/auto")
    except Exception:
        pass
    active = next((a for a in accounts().get("accounts") or [] if a.get("active")), None)
    if active and active.get("status") == "relogin_required":
        add("compte/%s/reconnexion" % active.get("number"), _("%s: account to reconnect") % ui.NAME,  # i18n-ok : identifiant (clé de notification)
            _("The active account %s must be reconnected") % (active.get("label") or ""), "/#comptes")
    return out


def child_reason(child, has_asks, slug=""):
    """Ce qui t'attend chez un enfant, dit sur sa page à l'endroit où une notification t'amène. None s'il n'y a
    rien, ou si c'est une autorisation (la demande elle-même est alors affichée)."""
    if not child or has_asks:
        return None
    group, pr = child.get("group"), child.get("pr") or {}
    again = {"relaunch": True, "by_message": True} if child.get("state") == "failed" else {}
    link = {"url": pr["url"], "number": pr.get("number")} if str(pr.get("url") or "").startswith("https://") else None
    if group == "Prêt pour relecture":  # i18n-ok : identifiant (groupe d'overview.json)
        return {"text": _("Its PR is waiting for your review."), "pr": link}
    if group == "En pause" and child.get("held"):  # i18n-ok : identifiant (groupe d'overview.json)
        return {"text": _("Stopped by the project pause. It can be resumed once the pause is lifted.")}
    if group == "En pause" and child.get("resuming"):  # i18n-ok : identifiant (groupe d'overview.json)
        return {"text": _("Resume requested: it will pick its task back up as soon as the resume message reaches it.")}
    if group == "En pause":  # relancé par un message : le bouton vaut aussi quand sa session est encore ouverte  # i18n-ok : identifiant (groupe d'overview.json)
        return {"text": _("Stopped by the project pause. Resume it so it picks its task back up."), "relaunch": True,
                "by_message": True}
    if group == "Arrêté":  # i18n-ok : identifiant (groupe d'overview.json)
        return {"text": _("It stopped before it was done. Resume its session so it carries on."), "relaunch": True}
    if child.get("relayBack") and child.get("relayWhy"):  # il te laisse cet enfant et dit ce qu'il attend de toi
        return {"text": _("The coordinator is leaving it to you (%s): %s") % (_(ui.RELAY_WHY.get(child.get("relay"), N_("to check"))),  # i18n-ok : libellé de ui, traduit à l'usage (N_ dans ui)
                                                                    child["relayWhy"]),
                "link": {"url": "/p/%s/coordinateur" % slug, "label": _("Open the coordinator thread")} if slug else None, **again}
    if child.get("relayBack") and child.get("relayFrom") == "rappel":
        return {"text": _("%s: no follow-up from the coordinator, even after a reminder. Its thread says where it stands.")
                        % _(ui.RELAY_CAUSE.get(child.get("relay"), N_("To check"))),  # i18n-ok : libellé de ui, traduit à l'usage (N_ dans ui)
                "link": {"url": "/p/%s/coordinateur" % slug, "label": _("Open the coordinator thread")} if slug else None, **again}
    if group == "En attente de toi" and child.get("mergeError"):  # i18n-ok : identifiant (groupe d'overview.json)
        return {"text": _("Merging its PR was refused: %s") % str(child["mergeError"])[:300], "pr": link}
    if group == "En attente de toi" and child.get("state") == "failed":  # i18n-ok : identifiant (groupe d'overview.json)
        return {"text": _("It failed. Its last message says why: write to it, or resume its session."), **again}
    if group == "Chez le coordinateur" and child.get("relayTold"):  # i18n-ok : identifiant (groupe d'overview.json)
        return {"text": _("You answered the coordinator: it is taking care of it."), "kind": "relay"}
    if group == "Chez le coordinateur" and child.get("relayHeld"):  # i18n-ok : identifiant (groupe d'overview.json)
        return {"text": _("%s: handed to the coordinator. It chose to wait; if it needs you, it will tell you.")
                        % _(ui.RELAY_CAUSE.get(child.get("relay"), N_("To check"))), "kind": "relay"}  # i18n-ok : libellé de ui, traduit à l'usage (N_ dans ui)
    if group == "Chez le coordinateur":  # i18n-ok : identifiant (groupe d'overview.json)
        return {"text": _("Handed to the coordinator (%s). It answers the child or resumes it; if it needs you, it will tell you.") % _(ui.RELAY_WHY.get(child.get("relay"), N_("to check"))), "kind": "relay"}  # i18n-ok : libellé de ui, traduit à l'usage (N_ dans ui)
    if child.get("relayBack"):
        return {"text": _("The coordinator did not sort it out alone (%s): its thread says what it expects from you.")
                        % _(ui.RELAY_WHY.get(child.get("relay"), N_("to check"))),  # i18n-ok : libellé de ui, traduit à l'usage (N_ dans ui)
                "link": {"url": "/p/%s/coordinateur" % slug, "label": _("Open the coordinator thread")} if slug else None, **again}
    if group == "Attend une autre PR":  # i18n-ok : identifiant (groupe d'overview.json)
        what = ui.awaited(child)
        first = next((w for w in child.get("waitsOn") or [] if w.get("state") not in ("MERGED", "CLOSED")
                      and str(w.get("url") or "").startswith("https://")), None)
        return {"text": (_("It is waiting for %s to be merged before it carries on; the coordinator will resume it afterwards. Nothing for you to do.") % what) if what else
                        _("The PRs it was waiting for are merged: the coordinator is resuming it."),
                "pr": {"url": first["url"], "number": ui.pr_label(first)} if first else None, "kind": "after"}
    if group == "En attente de toi" and child.get("waits") == "closed":  # i18n-ok : identifiant (groupe d'overview.json)
        return {"text": _("A PR it was waiting for was closed without being merged: tell it how to go on.")}
    if group == "En attente de toi" and child.get("waits") == "late":  # i18n-ok : identifiant (groupe d'overview.json)
        return {"text": _("The PRs it was waiting for are merged, but nobody resumed it: write to it to pick its task back up.")}
    if group == "En attente de toi":  # i18n-ok : identifiant (groupe d'overview.json)
        return {"text": _("It is waiting for your answer: write to it below.")}
    return None


# Notifications du site : chaque appareil qui s'y abonne (le site sur l'écran d'accueil d'un iPhone, un navigateur)
# reçoit le texte, chiffré pour lui seul (webpush.py). L'abonnement, donné par le navigateur, est gardé ici.
PUSH_SUBS = os.path.join(FRONT, "push.json")
VAPID = os.path.join(FRONT, "vapid.json")
# L'adresse de contact que le protocole impose de joindre à chaque envoi : volontairement neutre, rien de toi.
PUSH_SUBJECT = "mailto:suivi@example.com"
_PUSH_LOCK = threading.Lock()


def push_subs():
    data = read_json(PUSH_SUBS)
    return [s for s in data if isinstance(s, dict) and webpush.valid_subscription(s)] if isinstance(data, list) else []


def save_push_subs(subs):
    tmp = PUSH_SUBS + ".tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        json.dump(subs, f)
    os.replace(tmp, PUSH_SUBS)


def device_label(agent):
    agent = agent or ""
    for mark, label in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Macintosh", "Mac"), ("Windows", "Windows")):
        if mark in agent:
            return label
    return _("device")


def change_push_sub(action, sub, agent=""):
    """Ajoute ou retire l'abonnement d'un appareil. Renvoie (réussi, phrase)."""
    if not isinstance(sub, dict) or not webpush.valid_subscription(sub):
        return False, _("This subscription is not recognized: it does not come from a known notification service.")
    with _PUSH_LOCK:
        subs = [s for s in push_subs() if s["endpoint"] != sub["endpoint"]]
        if action == "ajouter":  # i18n-ok : valeur d'action envoyée par la page
            subs.append({"endpoint": sub["endpoint"], "keys": {"p256dh": sub["keys"]["p256dh"], "auth": sub["keys"]["auth"]},
                         "label": device_label(agent), "added": int(time.time())})
            subs = subs[-10:]
        save_push_subs(subs)
    return True, _("Device subscribed.") if action == "ajouter" else _("Device removed.")  # i18n-ok : "ajouter" est la valeur envoyée par la page


def send_push(title, body, url, tag="helie"):
    """Envoie une notification à chaque appareil abonné. Renvoie (appareils servis, erreurs). Deux notifications de
    même étiquette se remplacent ; d'étiquettes différentes, elles restent côte à côte."""
    subs = push_subs()
    if not subs:
        return 0, []
    private, public = webpush.keys(VAPID)
    done, errors, gone = 0, [], []
    for sub in subs:
        message = {"title": title, "body": body, "url": url, "tag": tag}
        code, why = webpush.send(sub, message, private, public, PUSH_SUBJECT)
        if code == 0 or code >= 500:  # le service de notifications a eu un raté passager : un second essai, pas plus
            time.sleep(1.5)
            code, why = webpush.send(sub, message, private, public, PUSH_SUBJECT)
        if code in (200, 201, 202, 204):
            done += 1
        elif code in (404, 410):
            gone.append(sub["endpoint"])  # l'appareil s'est désabonné : on l'oublie
        else:
            host = urllib.parse.urlsplit(sub["endpoint"]).hostname or "?"
            errors.append(_("%s (%s): %s") % (sub.get("label") or _("device"), host,
                                            _("no answer, %s") % why if not code else _("refused %d %s") % (code, " ".join(why.split())[:140])))
    if gone:
        with _PUSH_LOCK:
            save_push_subs([s for s in push_subs() if s["endpoint"] not in gone])
        errors += [_("a device is no longer subscribed: it was forgotten")] * len(gone)
    return done, errors


def notify_state():
    """Pour l'accueil : y a-t-il un moyen de te prévenir, et est-il actif ?"""
    cfg, subs = notify_config(), push_subs()
    message = bool(cfg.get("on") and cfg.get("to"))
    return {"to": bool(subs or cfg.get("to")), "on": bool(subs or message)}


def push_info():
    try:
        key = webpush.b64(webpush.keys(VAPID)[1])
    except OSError:
        key = ""
    return {"key": key, "devices": [s.get("label") or _("device") for s in push_subs()]}


def notify_all(title, body, where, tag="helie"):
    """Prévient par tous les moyens actifs. Renvoie (au moins un a marché, erreurs)."""
    cfg, ok, errors = notify_config(), False, []
    done, errs = send_push(title, body, where, tag)
    ok, errors = ok or done > 0, errors + errs
    if cfg.get("on") and cfg.get("to"):
        base = public_url()
        sent, why = send_message(cfg["to"], "%s\n%s%s" % (title, body, "\n" + base + where if base else ""))
        ok = ok or sent
        if not sent:
            errors.append(why)
    return ok, errors


def notify_worker():
    """Une notification par chose qui t'attend, vers sa page exacte, et une seule fois tant qu'elle attend."""
    while True:
        time.sleep(30)
        try:
            if not notify_state()["on"]:
                continue
            items = waiting_items(held=True)
            if time.time() - (_SESS.get("lost") or 0) < 600:
                continue  # sessions illisibles pour l'instant : ce qui attend semblerait parti, puis revenu, et serait redit
            seen = set(read_json(NOTIFIED) or [])
            # Jusqu'à la 0.3.1, la clé « relais » ne portait pas la question : déjà dite sous cette forme, elle le reste.
            seen |= {i["key"] for i in items if "/relais/" in i["key"] and i["key"].rsplit("/", 1)[0] in seen}
            fresh = [i for i in items if i["key"] not in seen and not i.get("held")]
            sent = set()
            # Après un échec, on attend avant de réessayer : dix minutes si un iMessage est en jeu (macOS redemanderait
            # son accord à chaque fois), une minute et demie sinon.
            cfg = notify_config()
            pause = 600 if cfg.get("on") and cfg.get("to") else 90
            if fresh and time.time() - _NOTIFY_FAIL["t"] >= pause:
                for item in fresh[:6]:
                    ok, _errors = notify_all(item["title"], item["body"], item["url"], item["key"])
                    if not ok:
                        _NOTIFY_FAIL["t"] = time.time()
                        break
                    sent.add(item["key"])
                rest = fresh[6:]
                if rest and len(sent) == 6:  # au-delà de six d'un coup, une seule de plus, vers l'accueil qui les liste
                    ok, _errors = notify_all(ui.NAME, i18n.form(len(rest), "%d other thing is waiting for you", "%d other things are waiting for you") % len(rest), "/", "reste")
                    if ok:
                        sent.update(i["key"] for i in rest)
            keep = sorted(({i["key"] for i in items} & seen) | sent)  # ce qui n'attend plus est oublié : s'il revient, il sera signalé
            if keep != sorted(seen):
                with open(NOTIFIED + ".tmp", "w", encoding="utf-8") as f:
                    json.dump(keep, f)
                os.replace(NOTIFIED + ".tmp", NOTIFIED)
        except Exception:  # la boucle ne doit jamais s'arrêter
            pass


def view_data(slug, coord):
    """Les données du projet fournies aux scripts de sa vue personnalisée (window.SUIVI)."""
    data = with_answers(slug, read_json(os.path.join(coord, "overview.json")) or {}, asks_of(slug))
    kids = []
    for c in data.get("children") or []:
        pr = c.get("pr") or {}
        kids.append({"name": c.get("name"), "title": c.get("title"), "group": c.get("group"), "state": c.get("state"),
                     "tokens": c.get("tokens"),
                     "pr": {"number": pr.get("number"), "url": pr.get("url"), "state": pr.get("state"),
                            "checks": pr.get("checks"), "review": pr.get("review")} if pr.get("url") else None})
    return {"project": slug, "generated": int(time.time()), "tasks": customview.load(coord), "children": kids}


# ---------------------------------------------------------------------------
# Confiance d'un dossier : le dialogue de Claude Code, relayé
# ---------------------------------------------------------------------------
class Screen:
    """Ce qu'un programme a dessiné dans un terminal, assez fidèlement pour relire un dialogue."""

    PIECE = re.compile(r"\x1b\[([0-9;?<>=]*)([A-Za-z@`~])|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[()][0-9A-Za-z]|\x1b[=>78cDEHM]"
                       r"|[\x00-\x1f]|[^\x00-\x1f]+", re.S)
    # Une séquence coupée entre deux lectures attend la suite au lieu d'être prise pour du texte.
    CUT = re.compile(r"\x1b(?:\[[0-9;?<>=]*|\][^\x07\x1b]*|[()])?$")

    def __init__(self):
        self.rows, self.r, self.c, self.rest = [[]], 0, 0, ""

    def _row(self):
        while len(self.rows) <= self.r:
            self.rows.append([])
        return self.rows[self.r]

    def feed(self, text):
        text = self.rest + text
        cut = self.CUT.search(text)
        self.rest = text[cut.start():] if cut else ""
        if cut:
            text = text[:cut.start()]
        for m in self.PIECE.finditer(text):
            piece = m.group(0)
            if m.group(2):
                digits = re.sub(r"[^0-9;]", "", m.group(1) or "")
                n = int(digits.split(";")[0] or 0)
                kind = m.group(2)
                if kind == "G":
                    self.c = max(0, (n or 1) - 1)
                elif kind == "C":
                    self.c += n or 1
                elif kind == "D":
                    self.c = max(0, self.c - (n or 1))
                elif kind == "A":
                    self.r = max(0, self.r - (n or 1))
                elif kind == "B":
                    self.r += n or 1
                elif kind == "K":
                    row = self._row()
                    if n == 2:
                        del row[:]
                    elif n == 1:
                        row[:self.c] = [" "] * min(self.c, len(row))
                    else:
                        del row[self.c:]
                elif kind == "J":
                    if n in (2, 3):
                        self.rows, self.r, self.c = [[]], 0, 0
                    else:
                        del self._row()[self.c:]
                        del self.rows[self.r + 1:]
            elif piece == "\r":
                self.c = 0
            elif piece == "\n":
                self.r += 1
                self._row()
            elif piece == "\x08":
                self.c = max(0, self.c - 1)
            elif not piece.startswith("\x1b") and piece >= " ":
                row = self._row()
                for ch in piece:
                    while len(row) < self.c:
                        row.append(" ")
                    if self.c < len(row):
                        row[self.c] = ch
                    else:
                        row.append(ch)
                    self.c += 1

    def lines(self):
        return ["".join(row).rstrip() for row in self.rows]


class TrustFlow:
    """Le dialogue de confiance de Claude Code pour un dossier, tenu dans un terminal virtuel.

    Claude Code ne lance pas de session en arrière-plan dans un dossier que tu n'as pas approuvé. Le front
    ouvre « claude » dans ce dossier, te montre le dialogue tel qu'il s'affiche, et ne répond « oui » que
    lorsque tu le demandes : c'est Claude Code qui enregistre ton accord, pas le front. La sélection par
    défaut du dialogue est « non » ; avant de valider, le front vérifie que « oui » est bien sélectionné.
    """

    YES, NO = "Yes, I trust this folder", "No, exit"
    WELCOME = ("Welcome to Claude Code", "Let's get started", "Let’s get started")  # les écrans du tout premier lancement
    NEVER_OPENED = N_("Claude Code has never been opened on this computer. Open claude once in a terminal, choose the theme "
                      "and sign in, then come back here.")

    def __init__(self, folder):
        self.folder = folder
        self.state = "starting"  # starting, asking, accepting, done, declined, failed
        self.message = ""
        self.screen = Screen()
        self.started = time.time()
        # Lu avant le lancement : claude écrit ce fichier dès qu'il s'ouvre. Absent ou illisible, on ne conclut rien.
        config = claude_config()
        self.new_user = isinstance(config, dict) and not config.get("hasCompletedOnboarding")
        self.onboarded = isinstance(config, dict) and not self.new_user
        self._lock = threading.Lock()
        env = tool_env()
        env["TERM"] = "xterm-256color"
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            try:
                os.chdir(folder)
                os.execvpe("claude", ["claude"], env)
            finally:
                os._exit(127)
        try:
            fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", 60, 100, 0, 0))
        except OSError:
            pass
        threading.Thread(target=self._pump, daemon=True).start()

    def lines(self):
        with self._lock:
            return self.screen.lines()

    def asking(self):
        text = "\n".join(self.lines())
        return self.YES in text and self.NO in text

    def welcome(self):
        """Claude Code en est-il à son accueil du premier lancement (thème, connexion) ?"""
        text = "\n".join(self.lines())
        return any(w in text for w in self.WELCOME)

    def opened(self):
        """Claude Code est-il ouvert sur son écran habituel (sa bannière et sa ligne de saisie), sans dialogue ?"""
        lines = self.lines()
        text = "\n".join(lines).lower()
        if self.asking() or self.welcome() or "trust" in text or "to confirm" in text or "esc to cancel" in text:
            return False
        if any(re.match(r"\s*(?:❯\s*)?\d+\.\s", ln) for ln in lines):  # des choix numérotés : c'est une question
            return False
        return any("Claude Code v" in ln for ln in lines) and any(ln.lstrip().startswith("❯") for ln in lines)

    def yes_selected(self):
        return any("❯" in ln and self.YES in ln for ln in self.lines())

    def text(self):
        """Le dialogue tel que Claude Code l'affiche, sans ses choix ni son cadre."""
        keep = []
        for ln in self.lines():
            flat = ln.strip()
            if self.YES in flat or self.NO in flat or flat.startswith("Enter to confirm"):
                continue
            if flat and set(flat) <= set("─━-=│╭╮╰╯ "):
                continue
            keep.append(scrub(ln.rstrip()))
        while keep and not keep[0].strip():
            keep.pop(0)
        while keep and not keep[-1].strip():
            keep.pop()
        return "\n".join(keep)[:6000]

    def _pump(self):
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        while True:
            try:
                ready, __, __ = select.select([self.fd], [], [], 0.5)
            except (OSError, ValueError):
                break
            if ready:
                try:
                    chunk = os.read(self.fd, 65536)
                except OSError:
                    chunk = b""
                if not chunk:
                    break
                with self._lock:
                    self.screen.feed(decoder.decode(chunk))
            if self.state == "starting":
                if self.asking():
                    self.state = "asking"
                elif self.welcome() and not self.onboarded:  # l'extension d'un éditeur a aussi son « Welcome to »
                    self.state, self.message = "failed", _(self.NEVER_OPENED)  # i18n-ok : NEVER_OPENED vient de N_()
                    self._kill()
                elif self.opened():
                    # Ouvert sans question : Claude Code tient déjà ce dossier pour approuvé. On laisse trois secondes
                    # à un dialogue tardif, puis on referme sans avoir rien envoyé (aucun token).
                    self._open_since = getattr(self, "_open_since", None) or time.time()
                    if time.time() - self._open_since > 3:
                        why = trust_source(self.folder)
                        if not why and self.new_user:
                            self.state, self.message = "failed", _(self.NEVER_OPENED)  # i18n-ok : NEVER_OPENED vient de N_()
                        else:
                            if not why:
                                note_opened(self.folder)
                            self.state = "done"
                            self.message = (_("Claude Code asks nothing for this folder: it already considers it approved, along with its parent folder. Nothing to confirm here.")
                                            if why == "parent" else _("Claude Code asks nothing for this folder: it already considers it approved. Nothing to confirm here."))
                        self._kill()
                elif time.time() - self.started > 25:
                    # Pas de dialogue : le dossier est déjà approuvé, ou Claude Code affiche autre chose.
                    if is_trusted(self.folder):
                        self.state, self.message = "done", _("This folder was already approved.")
                    else:
                        self.state = "failed"
                        self.message = (_(self.NEVER_OPENED) if self.new_user else  # i18n-ok : NEVER_OPENED vient de N_()
                                        _("Claude Code did not show the expected dialog. Nothing was confirmed: open claude once in this folder, on the computer."))
                    self._kill()
            elif self.state == "asking" and time.time() - self.started > 900:
                self.cancel()
        try:
            os.waitpid(self.pid, 0)
        except (OSError, ChildProcessError):
            pass
        try:
            os.close(self.fd)
        except OSError:
            pass
        if self.state in ("starting", "asking", "accepting"):
            if is_trusted(self.folder):
                self.state = "done"
            else:
                self.state, self.message = "failed", _("Claude Code stopped before the end. Nothing was confirmed.")

    def _kill(self):
        def reap():
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.kill(self.pid, sig)
                except OSError:
                    return
                time.sleep(2)
        threading.Thread(target=reap, daemon=True).start()

    def accept(self):
        """Répond « oui » au dialogue, à ta demande. Renvoie quand Claude Code a enregistré l'accord, ou a échoué."""
        if self.state != "asking":
            return
        self.state = "accepting"
        try:
            for __ in range(6):  # la première touche peut arriver avant que le dialogue n'écoute
                if self.yes_selected():
                    break
                os.write(self.fd, b"\x1b[B")
                time.sleep(0.8)
            if not self.yes_selected():
                self.state = "failed"
                self.message = _("Claude Code's dialog did not react as expected. Nothing was confirmed: open claude once in this folder, on the computer.")
                return
            os.write(self.fd, b"\r")
        except OSError:
            self.state, self.message = "failed", _("The dialog closed before the confirmation. Nothing was confirmed.")
            return
        finally:
            if self.state == "failed":
                self._kill()
        for __ in range(40):
            if is_trusted(self.folder):
                break
            time.sleep(0.5)
        if is_trusted(self.folder):
            self.state, self.message = "done", _("Folder approved in Claude Code.")
        else:
            self.state = "failed"
            self.message = _("Claude Code did not record the approval. Open claude once in this folder, on the computer.")
        self._kill()

    def cancel(self):
        if self.state in ("done", "declined", "failed"):
            return
        self.state, self.message = "declined", _("Dialog closed. Nothing was confirmed.")
        try:
            os.write(self.fd, b"\x1b")
        except OSError:
            pass
        self._kill()

    def wait(self, states, seconds):
        end = time.time() + seconds
        while time.time() < end and self.state not in states:
            time.sleep(0.2)
        return self.state


_TRUST = {"flow": None}
_TRUST_LOCK = threading.Lock()


# ---------------------------------------------------------------------------
# Ajouter un projet, démarrer son coordinateur
# ---------------------------------------------------------------------------
HOME = os.path.realpath(os.path.expanduser("~"))
INSTALLER = os.path.join(BIN, "install-coordinator.sh")
PROJECT_NAME = re.compile(r"^[A-Za-z0-9._-]{1,40}$")
BAD_PATH = set("'\"\\$`\n\r\t")
SKIP_DIRS = {"Library", "node_modules", "Applications", "Movies", "Music", "Pictures", "Public"}


def short_path(path):
    return "~" + path[len(HOME):] if path == HOME or path.startswith(HOME + os.sep) else path


def safe_dir(raw):
    """Un dossier existant de ton dossier personnel, ou None. Rien n'est proposé ni accepté en dehors."""
    path = os.path.realpath(os.path.expanduser(raw or HOME))
    if not os.path.isdir(path) or any(c in BAD_PATH for c in path):
        return None
    if not (path == HOME or path.startswith(HOME + os.sep)):
        return None
    return path


def is_repo(path):
    return os.path.exists(os.path.join(path, ".git"))


def sub_dirs(path):
    """Sous-dossiers visibles d'un dossier, par ordre alphabétique."""
    out = []
    try:
        with os.scandir(path) as it:
            for entry in it:
                if entry.name.startswith(".") or entry.name in SKIP_DIRS or not memfile.utf8_name(entry.name):
                    continue
                try:
                    if entry.is_dir(follow_symlinks=False):
                        out.append(entry.name)
                except OSError:
                    continue
    except OSError:
        return []
    return sorted(out, key=str.lower)[:400]


def holds_repos(path, deadline):
    """Ce dossier contient-il des dépôts git ? Un coup d'œil seulement : 80 entrées au plus, et jamais après l'échéance."""
    if time.time() > deadline:
        return False
    try:
        with os.scandir(path) as it:
            for n, entry in enumerate(it):
                if n >= 80:
                    break
                if entry.name.startswith("."):
                    continue
                try:
                    if entry.is_dir(follow_symlinks=False) and os.path.exists(os.path.join(entry.path, ".git")):
                        return True
                except OSError:
                    continue
    except OSError:
        return False
    return False


# macOS protège ces dossiers : on n'y regarde jamais sans que tu y entres toi-même. Ailleurs, ce sont des dossiers comme
# les autres.
PROTECTED = {os.path.join(HOME, n) for n in ("Desktop", "Documents", "Downloads")} if sys.platform == "darwin" else set()


def claude_config():
    """Le fichier de configuration de Claude Code (lecture seule) ; None s'il est absent ou illisible."""
    cfg = os.environ.get("CLAUDE_CONFIG_DIR")
    return read_json(os.path.join(cfg, ".claude.json") if cfg else os.path.join(os.path.expanduser("~"), ".claude.json"))


def trusted_folders():
    """Dossiers déjà approuvés dans Claude Code (lecture seule)."""
    data = claude_config() or {}
    return {k for k, v in (data.get("projects") or {}).items() if isinstance(v, dict) and v.get("hasTrustDialogAccepted")}


OPENED = os.path.join(FRONT, "trust-opened.json")


def opened_unasked():
    """Dossiers où Claude Code s'est ouvert sans poser la question, vus par le front : {dossier: date}."""
    data = read_json(OPENED)
    return data if isinstance(data, dict) else {}


def note_opened(folder):
    data = opened_unasked()
    data[os.path.realpath(folder)] = time.strftime("%Y-%m-%d %H:%M")
    try:
        write_text(OPENED, json.dumps(data, ensure_ascii=False, indent=1))
    except OSError:
        pass


def forget_opened(folder):
    """Claude Code a refusé ce dossier : ce que le front avait retenu ne vaut plus."""
    data = opened_unasked()
    if data.pop(os.path.realpath(folder), None) is not None:
        try:
            write_text(OPENED, json.dumps(data, ensure_ascii=False, indent=1))
        except OSError:
            pass


def trust_source(folder, known=None):
    """Pourquoi Claude Code tient ce dossier pour approuvé : "own" (son propre accord), "parent" (celui d'un dossier
    parent), "opened" (il s'y est ouvert sans rien demander), ou "" s'il ne l'est pas.

    Hors de tout dépôt git, l'accord donné à un dossier parent vaut pour ses sous-dossiers : Claude Code n'y pose pas
    la question et y démarre ses sessions, en arrière-plan aussi (vérifié le 2 décembre 2026, version 2.1.334). Un
    dépôt git, lui, doit avoir reçu son propre accord : celui d'un dossier au-dessus ne lui suffit pas."""
    known = trusted_folders() if known is None else known
    real = os.path.realpath(folder)
    if folder in known or real in known:
        return "own"
    path = real
    while True:
        if path not in PROTECTED and os.path.exists(os.path.join(path, ".git")):
            break  # dans un dépôt : l'accord d'un dossier au-dessus ne compte pas
        parent = os.path.dirname(path)
        if parent == path:
            break
        if parent in known:
            return "parent"
        path = parent
    return "opened" if real in opened_unasked() else ""


def is_trusted(folder):
    return bool(trust_source(folder))


_VIEWS = {}


SAFE_BACK = re.compile(r"/(?![/\\])[A-Za-z0-9/._~%?&=#+-]*")


def folder_view(path):
    """Ce que montre la page « Ajouter un projet » pour un dossier (gardé 15 secondes, dans la langue du moment : le
    nom « (le dossier lui-même) » est comparé ensuite au texte traduit)."""
    key = (path, i18n.lang())
    cached = _VIEWS.get(key)
    if cached and time.time() - cached[0] < 15:
        return dict(cached[1])
    deadline = time.time() + 1.5
    trust = trusted_folders()
    entries, repos_here = [], []
    for n in sub_dirs(path):
        full = os.path.join(path, n)
        repo = is_repo(full)
        inner = (not repo) and full not in PROTECTED and holds_repos(full, deadline)
        entries.append({"name": n, "link": urllib.parse.quote(full), "repo": repo, "repos": bool(inner)})
        if repo:
            repos_here.append({"name": n, "path": full, "trusted": bool(trust_source(full, trust)), "via": trust_source(full, trust)})
    kind = ""
    if path != HOME:
        kind = "single" if is_repo(path) else ("multi" if repos_here else "")
    if kind == "single":
        repos = [{"name": os.path.basename(path), "path": path, "trusted": bool(trust_source(path, trust)), "via": trust_source(path, trust)}]
    elif kind == "multi":
        repos = [{"name": _("%s (the folder itself)") % os.path.basename(path), "path": path, "trusted": bool(trust_source(path, trust)),
                  "via": trust_source(path, trust)}] + repos_here
    else:
        repos = []
    known = {root: slug for slug, root in project_roots().items()}
    default = known.get(path) or free_project_name(path)
    recents = []
    for folder in list(reversed(sorted(trust)))[:40]:
        if len(recents) >= 8 or time.time() > deadline + 0.8:
            break
        if folder == path or folder == HOME or not safe_dir(folder):
            continue
        if is_repo(folder) or holds_repos(folder, deadline + 0.8):
            recents.append({"link": urllib.parse.quote(folder), "short": short_path(folder)})
    view = {"path": path, "short": short_path(path),
            "parent": urllib.parse.quote(os.path.dirname(path)) if path != HOME else None,
            "entries": entries, "kind": kind, "repos": repos, "count": len(repos_here), "name": default,
            "taken": path in known,
            "recents": recents, "protected": path in PROTECTED,
            "can_repo": kind == "" and repo_place(path)[0] == "init", "github": ""}
    if kind == "single":
        mode = repo_place(path)[0]
        view["github"] = {"publish": "none", "push": "unpushed"}.get(mode, "ok" if not mode and origin_url(path) else "")
    if len(_VIEWS) > 60:
        _VIEWS.clear()
    _VIEWS[key] = (time.time(), view)
    return dict(view)


def run_script(cmd, cwd, extra_env=None, timeout=300):
    env = tool_env()
    env.update(extra_env or {})
    try:
        r = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, timeout=timeout)
        return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        return 124, _("timed out")
    except OSError as exc:
        return 127, str(exc)


def is_root():
    """Claude Code refuse le mode sans garde-fous au compte root."""
    return os.geteuid() == 0


COORD_BASE = os.path.expanduser("~/.claude-coord")  # là où l'installeur range la coordination de chaque projet


def free_project_name(path):
    """Le nom à proposer pour un nouveau projet : celui de son dossier, suivi de -2, -3… s'il est déjà pris."""
    name = (re.sub(r"[^A-Za-z0-9._-]+", "-", os.path.basename(path)).strip("-") or _("project"))[:36]
    return naming.free_name(name, path, COORD_BASE, naming.known(FRONT, COORD_BASE))


def install_project(path, name, tests, settings):
    """Installe (ou met à jour) un projet dans ce dossier. Renvoie (réussi, lignes à montrer)."""
    if not os.path.isfile(INSTALLER):
        return False, [_("The installation script was not found on this computer: run install-coordinator.sh once by hand.")]
    env = {"KB_BIN": os.path.join(BIN, "kb"), "HELIE_DATA": FRONT,
           "COORD_MODEL": settings["coord_model"], "COORD_EFFORT": settings["coord_effort"],
           "CHILD_MODEL": settings["child_model"], "CHILD_EFFORT": settings["child_effort"],
           "ULTRACODE": "on" if settings["ultracode"] else "off", "MAX_CHILDREN": str(settings["max_children"]),
           "AUTO_MERGE": "on" if settings.get("auto_merge") else "off",
           "MERGE_METHOD": settings.get("merge_method") if settings.get("merge_method") in MERGE_METHODS else "squash"}
    # L'installeur garde le mode d'un projet déjà installé (et reprend PERMISSION_MODE de l'environnement) : sous root,
    # ses sessions « sans garde-fous » ne démarreraient pas.
    if is_root() and "bypassPermissions" in (os.environ.get("PERMISSION_MODE"), project_mode(path)):
        return False, [_(ui.ROOT_NO_BYPASS),  # i18n-ok : ROOT_NO_BYPASS vient de N_()
                       _("Set CHILD_PERMISSION_MODE and COORD_PERMISSION_MODE to auto in coord/config.env, then install again.")]
    # Déjà installé, il garde son nom, que l'installeur relit ; sauf s'il se sert de la coordination d'un autre (une copie).
    before, others = naming.config(path).get("COORD_DIR"), naming.known(FRONT, COORD_BASE)
    if not before or naming.sharing(path, before, others):
        other = naming.holder(name, path, COORD_BASE, others)
        if other:
            return False, [_("The name %s already belongs to another project (%s). Pick another one.") % (name, short_path(other[2]))]
        env["PROJECT_NAME"] = name
    if tests:
        env["ALLOW_CMDS"] = tests
    rc, out = run_script(["bash", INSTALLER, "--user"], path, env)
    if rc == 0:
        # Un projet déjà installé garde son fichier de réglages : on y écrit donc ceux du formulaire,
        # ainsi que la consigne de workflows.
        coord = project_config(path).get("COORD_DIR")
        if coord and os.path.isdir(coord):
            try:
                save_settings(path, coord, settings)
            except OSError:
                pass
    keep = []
    for line in scrub(out).splitlines():
        line = line.strip()
        if not line:
            continue
        if (line.startswith(("Installation terminée", "Attention", "front :", "Dossier de coordination", "existe déjà",  # i18n-ok : sortie de l'installeur, lue en français
                              "Installation complete", "Warning", "front:", "Coordination folder", "already exists"))  # i18n-ok : et en anglais
                or rc != 0 and not line.startswith(("créé", "inchangé", "conservé", "mis à jour",  # i18n-ok : sortie de l'installeur
                                                    "created", "unchanged", "kept", "updated"))):
            keep.append(line.replace(HOME, "~"))
    return rc == 0, keep or [_("No details.")]


def start_coordinator(root, first):
    if command_word(first) in COMMANDS_REFUSED:
        return False, COMMANDS_REFUSED[command_word(first)]
    cmd = ["bash", os.path.join(root, "coord", "start-coordinator.sh")] + ([first] if first else [])
    rc, out = run_script(cmd, root, timeout=180)
    sessions(force=True)
    text = " ".join(scrub(out).split())
    if "not trusted" in out:
        forget_opened(root)
        _VIEWS.clear()
        return False, _("Claude Code refuses to start in this folder: it has not approved it. Approve it from the project page (\"Approve\"), then try again.")
    if rc != 0:
        return False, _("Start-up failed: %s") % text[-300:]
    time.sleep(2)  # une session qui échoue le fait dans les premières secondes : on le dit au lieu de l'annoncer démarrée
    if (coordinator_session(root, force=True) or {}).get("state") == "failed":
        return False, _("The coordinator did not start: its session stopped right away on an error. On the computer, \"claude agents\" shows it as failed; delete it with \"claude rm\" then try again.")
    return True, _("Coordinator started.") + signed_out(out)


def global_info(seen=None):
    """Ce que montre le bandeau présent sur toutes les pages. seen : ce qui attend dans chaque projet (attention), quand la
    page vient de le lire : elle et son bandeau disent alors la même chose."""
    acc = accounts()
    rows = acc.get("accounts") or []
    waiting = 0
    roots = project_roots()
    rows_p = []  # la colonne de gauche d'un grand écran : chaque projet, ses groupes d'enfants et ce qui y attend
    for slug, coord in projects():
        here = (seen or {}).get(slug) or attention(slug, coord, roots.get(slug),
                                                   read_json(os.path.join(coord, "overview.json")) or {}, wait=False)
        waiting += here["waiting"]
        rows_p.append({k: here[k] for k in ("counts", "waiting", "coordinator", "who")} | {"slug": slug})
    active = next((a for a in rows if a.get("active")), None)
    if active and active.get("status") == "relogin_required":
        waiting += 1  # un compte actif à reconnecter t'attend autant qu'un enfant
    # Sans compte actif reconnu, le bandeau dit pourquoi : aucun compte, un compte hors de claude-swap, ou on ne sait pas.
    return {"account": active, "accounts": len(rows), "unmanaged": bool(acc.get("unmanaged")), "waiting": waiting,
            "dictation": bool(dictation_tool()), "projects": rows_p}


# ---------------------------------------------------------------------------
# Connecteurs d'un projet : ceux que ses sessions gardent
# ---------------------------------------------------------------------------
# Claude Code donne à chaque session tous les connecteurs du compte (Gmail, Drive…) et les serveurs MCP du Mac.
# Chacun ajoute ses outils au contexte relu à chaque appel. Les réglages des sessions du projet portent donc une
# liste d'autorisés (allowedMcpServers) : l'outil de plan, toujours, et ce que tu coches ici. Un connecteur ajouté
# plus tard à ton compte n'entre dans aucun projet tant que tu ne l'as pas coché.
CONNECTORS_KEPT = os.path.join(FRONT, "connectors.json")
PLAN_SERVER = "helie"
PLAN_SERVERS = (PLAN_SERVER, "orbite")  # « orbite » : l'ancien nom d'Helie, celui des projets pas encore réinstallés
_CONN = {"t": 0.0, "rows": None}
_CONN_WANT = threading.Event()
_CONN_LOCK = threading.Lock()


def parse_connectors(out):
    """La sortie de « claude mcp list » : [{name, label, key, status}]. key est ce qui les désigne dans la liste
    d'autorisés : « u:<adresse> » pour un serveur distant, « n:<nom> » pour un programme local."""
    rows = []
    for line in out.splitlines():
        m = re.match(r"^(.+?): (.+?) - (\S)\s*(.*)$", line.strip())
        if not m or m.group(1) in PLAN_SERVERS:
            continue
        name, target, mark = m.group(1).strip(), m.group(2).strip(), m.group(3)
        url = re.match(r"^(https?://[^/\s]+)", target)
        label = name[len("claude.ai "):] if name.startswith("claude.ai ") else name
        if name.startswith("plugin:"):  # « plugin:stripe:stripe » : le serveur d'une extension de Claude Code
            label = _("%s (extension)") % name.split(":")[-1]
        rows.append({"name": name, "label": label, "account": name.startswith("claude.ai "),
                     "key": ("u:%s/*" % url.group(1)) if url else ("n:" + name),
                     "status": "ok" if mark in "✔✓" else ("auth" if mark == "!" else "ko")})
    return rows


def read_connectors(root=None):
    """Relit la liste auprès de Claude Code (quelques secondes, sans tokens) et la garde sur le disque."""
    rc, out = claude(["mcp", "list"], cwd=root, timeout=90)
    rows = parse_connectors(out)
    if rc != 0 and not rows:
        return None
    with _CONN_LOCK:
        _CONN["t"], _CONN["rows"] = time.time(), rows
    try:
        write_text(CONNECTORS_KEPT, json.dumps({"at": time.time(), "rows": rows}, ensure_ascii=False))
    except OSError:
        pass
    return rows


def connectors_known():
    """(liste connue ou None, âge en secondes). Une liste de plus de dix minutes est relue à côté, sans faire attendre."""
    with _CONN_LOCK:
        if _CONN["rows"] is None:
            kept = read_json(CONNECTORS_KEPT)
            if isinstance(kept, dict) and isinstance(kept.get("rows"), list):
                _CONN["t"], _CONN["rows"] = float(kept.get("at") or 0), kept["rows"]
        rows, age = _CONN["rows"], time.time() - _CONN["t"]
    if rows is None or age > 600:
        _CONN_WANT.set()
    return rows, age


def connectors_worker():
    while True:
        _CONN_WANT.wait()
        _CONN_WANT.clear()
        try:
            read_connectors()
        except Exception:
            pass
        time.sleep(30)


EXTENSIONS = os.path.join(HOME, "Library", "Application Support", "Claude", "Claude Extensions")
CHROME_SERVER = "claude-in-chrome"
CHROME_HOST = os.path.join(HOME, "Library", "Application Support", "Google", "Chrome", "NativeMessagingHosts",
                           "com.anthropic.claude_code_browser_extension.json")
_NODE = {"t": 0.0, "path": ""}
# Ce que font les extensions les plus courantes, dit dans la langue d'Helie ; les autres gardent la phrase de leur auteur.
EXTENSION_HINTS = {
    "ant.dir.gh.k6l3.osascript": N_("Runs AppleScript on this Mac: it can drive your apps."),
    "ant.dir.ant.anthropic.imessage": N_("Reads and sends messages with the Messages app."),
    "ant.dir.ant.anthropic.notes": N_("Reads and writes in the Notes app."),
}


def node_path():
    """Le programme node de ce Mac (les extensions de l'app Claude sont écrites pour lui), ou ''. Gardé dix minutes."""
    if _NODE["path"] and time.time() - _NODE["t"] < 600 and os.path.exists(_NODE["path"]):
        return _NODE["path"]
    found = shutil.which("node", path=tool_env().get("PATH")) or ""
    if not found:
        spots = ["/opt/homebrew/bin/node", "/usr/local/bin/node"]
        spots += sorted(glob.glob(os.path.join(HOME, ".nvm", "versions", "node", "*", "bin", "node")),
                        key=lambda p: [int(n) for n in re.findall(r"\d+", p.split(os.sep)[-3])], reverse=True)
        found = next((p for p in spots if os.access(p, os.X_OK)), "")
    _NODE.update({"t": time.time(), "path": found})
    return found


def local_connectors():
    """Ce que « claude mcp list » ne montre pas, et que les sessions d'un projet peuvent pourtant recevoir :
    Claude in Chrome (une intégration de Claude Code, gardée ou non par la liste d'autorisés), et les extensions de
    l'app de bureau Claude (des programmes locaux, que le front inscrit dans coord/mcp.json quand tu les actives)."""
    rows = []
    config = read_json(os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or HOME, ".claude.json")) or {}
    if config.get("cachedChromeExtensionInstalled") or os.path.exists(CHROME_HOST):
        rows.append({"name": CHROME_SERVER, "label": "Claude in Chrome", "account": False, "key": "n:" + CHROME_SERVER,
                     "status": "ok" if config.get("claudeInChromeDefaultEnabled") else "chrome", "local": "chrome",
                     "hint": _("Drives your Chrome on this computer, with the sites you are signed in to.")})
    try:
        folders = sorted(os.listdir(EXTENSIONS))
    except OSError:
        folders = []
    for ident in folders:
        here = os.path.join(EXTENSIONS, ident)
        manifest = read_json(os.path.join(here, "manifest.json"))
        if not isinstance(manifest, dict):
            continue
        server = manifest.get("server") or {}
        launch = server.get("mcp_config") or {}
        state = read_json(os.path.join(os.path.dirname(EXTENSIONS), "Claude Extensions Settings", ident + ".json"))
        if server.get("type") != "node" or manifest.get("user_config") or (isinstance(state, dict) and state.get("isEnabled") is False):
            continue  # un autre langage, des réglages à saisir dans l'app, ou une extension que tu y as coupée
        fill = lambda text: str(text).replace("${__dirname}", here).replace("${HOME}", HOME)
        args = [fill(a) for a in launch.get("args") or []]
        env = {k: fill(v) for k, v in (launch.get("env") or {}).items()}
        if launch.get("command") != "node" or not args or any("${" in a for a in args + list(env.values())):
            continue
        label = " ".join(str(manifest.get("display_name") or manifest.get("name") or ident).split())
        slug = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")
        if not slug or slug in PLAN_SERVERS + (CHROME_SERVER,):
            continue
        node = node_path()
        entry = {"command": node, "args": args}
        if env:
            entry["env"] = env
        rows.append({"name": slug, "label": label, "account": False, "key": "n:" + slug, "status": "ok" if node else "node",
                     "local": "extension", "server": entry if node else None,
                     "hint": _(EXTENSION_HINTS[ident]) if ident in EXTENSION_HINTS else " ".join(str(manifest.get("description") or "").split())[:140]})  # i18n-ok : EXTENSION_HINTS vient de N_()
    return rows


def plan_server(root):
    """Le nom de l'outil de plan dans coord/mcp.json du projet : « orbite » tant que le projet n'a pas été réinstallé
    depuis qu'Orbite s'appelle Helie, sinon « helie »."""
    config = read_json(os.path.join(root, "coord", "mcp.json"))
    servers = config.get("mcpServers") if isinstance(config, dict) else None
    if isinstance(servers, dict) and "orbite" in servers and PLAN_SERVER not in servers:
        return "orbite"
    return PLAN_SERVER


def session_settings(root):
    return [os.path.join(root, "coord", name) for name in ("child-settings.json", "coordinator-settings.json")]


def connectors_kept(root):
    """Ce que les sessions du projet gardent : (clés autorisées, ou None si le projet n'a pas encore de liste)."""
    data = read_json(session_settings(root)[0])
    allowed = data.get("allowedMcpServers") if isinstance(data, dict) else None
    if not isinstance(allowed, list):
        return None
    keys = set()
    for entry in allowed:
        if isinstance(entry, dict) and entry.get("serverUrl"):
            keys.add("u:" + str(entry["serverUrl"]))
        elif isinstance(entry, dict) and entry.get("serverName") and entry["serverName"] not in PLAN_SERVERS:
            keys.add("n:" + str(entry["serverName"]))
    return keys


def save_connectors(root, keys, rows):
    """Écrit le choix dans les réglages du coordinateur et des enfants. Vaut pour les sessions lancées ou réveillées
    ensuite. Seules les clés de la liste connue sont acceptées."""
    known = {r["key"]: r for r in rows or []}
    chosen = [k for k in sorted(set(keys)) if k in known]
    # Une extension de l'app Claude est un programme local : activée, elle est inscrite dans coord/mcp.json, que les
    # sessions du projet relisent à leur lancement et à leur réveil ; coupée, elle en est retirée.
    programs = {r["name"]: r for r in rows or [] if r.get("local") == "extension"}
    if programs:
        path = os.path.join(root, "coord", "mcp.json")
        config = read_json(path)
        if not isinstance(config, dict) or not isinstance(config.get("mcpServers"), dict):
            config = {"mcpServers": {}}
        before = json.dumps(config, sort_keys=True)
        for name, r in programs.items():
            if r["key"] in chosen and r.get("server"):
                config["mcpServers"][name] = r["server"]
            else:
                config["mcpServers"].pop(name, None)
        chosen = [k for k in chosen if not (known[k].get("local") == "extension" and not known[k].get("server"))]
        if json.dumps(config, sort_keys=True) != before:
            write_text(path, json.dumps(config, ensure_ascii=False))
    allowed = [{"serverName": plan_server(root)}] + [
        {"serverUrl": k[2:]} if k.startswith("u:") else {"serverName": k[2:]} for k in chosen]
    account = any(known[k].get("account") for k in chosen)
    for path in session_settings(root):
        data = read_json(path)
        if not isinstance(data, dict):
            raise OSError(_("unreadable settings: %s") % path)
        data["allowedMcpServers"] = allowed
        data["disableClaudeAiConnectors"] = not account  # aucun connecteur du compte gardé : Claude Code ne va même pas les chercher
        write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return chosen


def connectors_all():
    """La liste lue auprès de Claude Code, complétée de ce que le Mac offre en plus. None tant qu'elle n'est pas lue."""
    rows, age = connectors_known()
    if rows is None:
        return None, age
    seen = {r["key"] for r in rows}
    return rows + [r for r in local_connectors() if r["key"] not in seen], age


def connectors_view(root):
    rows, age = connectors_all()
    return {"rows": rows, "age": age, "kept": connectors_kept(root)}


# ---------------------------------------------------------------------------
# Pièces jointes d'un message, et dictée
# ---------------------------------------------------------------------------
ATTACH_MAX = 10       # pièces par message
IMAGE_SIDE = 1568     # plus grand côté gardé pour une photo : au-delà, Claude la réduit de toute façon avant de la lire
ATTACH_HEAD = ui.ATTACH_HEAD
SIPS = "/usr/bin/sips"  # l'outil d'images de macOS


def keep_attachments(coord, who, files):
    """Range les pièces jointes d'un message dans <COORD_DIR>/inbox/<destinataire>/, que les sessions du projet ont
    le droit de lire. Renvoie ([chemins], [ce qui a été refusé])."""
    folder = os.path.join(coord, "inbox", who)
    stamp, kept, refused = time.strftime("%Y%m%d-%H%M%S"), [], []
    for raw, data in files:
        if not data:
            continue
        name = safe_name(raw) or _("attachment")
        if len(kept) >= ATTACH_MAX:
            refused.append(_("%s: %d attachments at most per message.") % (name, ATTACH_MAX))
            continue
        os.makedirs(folder, exist_ok=True)
        target, n = os.path.join(folder, "%s-%s" % (stamp, name)), 1
        while os.path.exists(target):
            n += 1
            target = os.path.join(folder, "%s-%d-%s" % (stamp, n, name))
        with open(target, "wb") as f:
            f.write(data)
        ready = tidy_image(target)
        if not ready:
            os.remove(target)
            refused.append(_("%s: this HEIC photo could not be converted on this computer: send it as a JPEG or PNG.") % name)
            continue
        kept.append(ready)
    try:  # les pièces de plus d'un mois partent : la session les a lues depuis longtemps
        for name in os.listdir(folder):
            old = os.path.join(folder, name)
            if os.path.isfile(old) and time.time() - os.stat(old).st_mtime > 30 * 86400:
                os.remove(old)
    except OSError:
        pass
    return kept, refused


def tidy_image(path):
    """Une photo est ramenée à une taille que Claude lit sans la réduire lui-même, et une photo HEIC d'iPhone
    devient un JPEG (l'outil de lecture ne connaît pas le HEIC). Renvoie le chemin à donner à la session, ou '' pour
    un HEIC que rien ne sait convertir ici."""
    ext = os.path.splitext(path)[1].lower()
    sips = SIPS
    if ext not in (".jpg", ".jpeg", ".png", ".heic", ".heif"):
        return path
    if not os.access(sips, os.X_OK):
        return tidy_without_sips(path, ext in (".heic", ".heif"))
    try:
        if ext in (".heic", ".heif"):
            out = os.path.splitext(path)[0] + ".jpg"
            r = subprocess.run([sips, "-s", "format", "jpeg", "-Z", str(IMAGE_SIDE), path, "--out", out],
                               capture_output=True, timeout=60)
            if r.returncode == 0 and os.path.isfile(out):
                os.remove(path)
                return out
        else:
            subprocess.run([sips, "-Z", str(IMAGE_SIDE), path], capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        pass
    return path


def tidy_without_sips(path, heic):
    """Le même travail sans sips, avec heif-convert ou ImageMagick s'ils sont là. Sans outil, un JPEG ou un PNG passe
    tel quel, un HEIC est refusé ('')."""
    search = tool_env()["PATH"]
    magick = shutil.which("magick", path=search) or shutil.which("convert", path=search)
    shrink = ["-auto-orient", "-resize", "%dx%d>" % (IMAGE_SIDE, IMAGE_SIDE)]

    def run(cmd, out):
        try:
            return subprocess.run(cmd, capture_output=True, timeout=60).returncode == 0 and os.path.isfile(out)
        except (OSError, subprocess.TimeoutExpired):
            return False

    if not heic:
        if magick:
            run([magick, path] + shrink + [path], path)
        return path
    out = os.path.splitext(path)[0] + ".jpg"
    heif = shutil.which("heif-convert", path=search) or shutil.which("heif-dec", path=search)
    if heif and run([heif, path, out], out):
        if magick:
            run([magick, out] + shrink + [out], out)
    elif not (magick and run([magick, path + "[0]"] + shrink + [out], out)):
        return ""
    os.remove(path)
    return out


def with_attachments(text, paths):
    """Le message tel que la session le reçoit : ton texte, puis les pièces à lire."""
    if not paths:
        return text
    return ((text + "\n\n") if text else "") + ATTACH_HEAD + "\n" + "\n".join("- " + p for p in paths)


_DICT = {"t": 0.0, "path": ""}
_DICT_LOCK = threading.Lock()
DICT_MAX = 25 * 1024 * 1024


def dictation_tool():
    """L'outil de dictée de ce Mac (macparakeet-cli), ou '' s'il n'est pas installé. Cherché une fois par minute."""
    if time.time() - _DICT["t"] > 60:
        found = shutil.which("macparakeet-cli", path=tool_env()["PATH"]) or next(
            (c for c in ("/opt/homebrew/bin/macparakeet-cli", "/usr/local/bin/macparakeet-cli") if os.access(c, os.X_OK)), "")
        _DICT["t"], _DICT["path"] = time.time(), found or ""
    return _DICT["path"]


def transcribe(data, name):
    """Ce qui est dit dans un enregistrement, transcrit sur ce Mac par macparakeet-cli : rien ne sort de la machine,
    rien n'est gardé (ni l'enregistrement, ni une ligne dans l'historique de MacParakeet). Renvoie (réussi, texte ou
    explication)."""
    tool = dictation_tool()
    if not tool:
        return False, _("The dictation tool (macparakeet-cli) was not found on this Mac.")
    ext = os.path.splitext(safe_name(name) or "")[1].lower()
    if ext not in (".m4a", ".mp4", ".webm", ".ogg", ".wav", ".aac", ".caf", ".mp3"):
        ext = ".m4a"
    folder = tempfile.mkdtemp(prefix="dictee-")
    env = dict(tool_env(), MACPARAKEET_TELEMETRY="0")

    def heard(path):
        r = subprocess.run([tool, "transcribe", path, "--format", "json", "--no-history", "--speaker-detection", "off"],
                           capture_output=True, timeout=180, env=env)
        out = r.stdout.decode("utf-8", "replace")
        try:
            d = json.loads(out[out.index("{"):out.rindex("}") + 1])
        except ValueError:
            return r.returncode, ""
        return r.returncode, " ".join(str(d.get("cleanTranscript") or d.get("rawTranscript") or d.get("text") or "").split())

    try:
        src = os.path.join(folder, "dictee" + ext)
        with open(src, "wb") as f:
            f.write(data)
        with _DICT_LOCK:  # une transcription à la fois : le modèle de voix est lourd à charger
            rc, text = heard(src)
            if rc != 0 or not text:
                ffmpeg = shutil.which("ffmpeg", path=tool_env()["PATH"]) or next(
                    (c for c in ("/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg") if os.access(c, os.X_OK)), "")
                wav = os.path.join(folder, "dictee.wav")
                if ffmpeg and subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", src, "-ac", "1", "-ar", "16000", wav],
                                             capture_output=True, timeout=120).returncode == 0:
                    rc, text = heard(wav)
        if rc != 0:
            return False, _("The transcription failed. Check MacParakeet on the Mac (macparakeet-cli health).")
        if not text:
            return False, _("I heard nothing in this recording.")
        return True, text
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, _("The transcription failed: %s") % exc
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def chat_view(slug, root, coord, who, show_all=False):
    """Tout ce qu'il faut pour afficher un fil : (titre, sous-titre, éléments, rev, activité, statut, étiquettes, attente)."""
    if who == "coordinateur":
        s = coordinator_session(root)
        title, subtitle, chips = _("Coordinator"), "", []
    else:
        s = find_session(root, who)
        data = with_asks(slug, read_json(os.path.join(coord, "overview.json")) or {})[0] or {}
        child = next((c for c in (data.get("children") or []) if c.get("name") == who), {})
        if child.get("group") == "En pause":  # sa relance demandée et la pause du projet, lues sans attendre le suivi  # i18n-ok : identifiant (groupe d'overview.json)
            child = dict(child, resuming=resume_asked(coord, who), held=os.path.exists(os.path.join(coord, "PAUSED")))
        title = child.get("title") or who
        subtitle = child.get("goal") or ""
        chips = ui.child_chips(child) if child else []
    act = activity_of(s)
    session_id = (s or {}).get("sessionId")
    asks = asks_of(slug).get(session_id, []) if session_id else []
    if who != "coordinateur":
        why = child_reason(child, bool(asks), slug)
        if why and why.get("relaunch") and child.get("group") != "En pause":  # i18n-ok : identifiant (groupe d'overview.json)
            if on_its_way(coord, who) or (s and s.get("state") not in ("stopped", "failed")):
                # Déjà reparti, ou sur le point de l'être : le suivi le verra à son prochain passage.
                why = dict(why, relaunch=False) if why.get("link") else None
            elif os.path.exists(os.path.join(coord, "PAUSED")):
                why = dict(why, relaunch=False)  # refusé tant que le projet est en pause
    else:
        why = {"text": _("Resume it so it picks its work back up, or write to it. Its last message may say what stopped it."),
               "relaunch": True, "by_message": True} if not asks and broke_down(s, coord) else None
    if s is None and who != "coordinateur":
        # Un enfant dont la session a été supprimée garde sa conversation sur le disque.
        final = read_json(os.path.join(coord, "children", who, "FINAL.json")) or {}
        if final.get("sessionId") and conversation_path(final["sessionId"]):
            session_id, act = final["sessionId"], "gone"
    reader, sig = thread_reader(conversation_path(session_id))
    items = reader.view if reader else []
    job = job_state(s) if act not in ("gone", "none", "terminal") else {}
    resting = waits_on_command(s)  # son tour est fini, une commande de fond tourne : on peut lui écrire, elle n'a pas fini
    work = work_view("busy" if resting else act, reader, job)
    agents = agents_view(conversation_path(session_id), job)
    # Tes messages en route vers cette session, de l'envoi à leur arrivée dans sa conversation : chacun garde sa place
    # au bas du fil et dit où il en est. busy : elle travaille, il attend la fin de son tour.
    busy = act == "busy" and not stalled_child(coord, who)
    en_route = [{"role": "sending", "id": r["id"], "text": r["text"], "at": r.get("sent_at") or r.get("at") or 0,
                 "state": r["state"], "why": r.get("why") or "", "busy": busy} for r in box_settle(coord, who, items)]
    # Pour le coordinateur : un enfant du projet est-il au travail ? Son étape en cours n'est alors pas en pause.
    real = os.path.realpath(root)
    relayed = who == "coordinateur" and any(
        isinstance(x, dict) and x.get("status") == "busy" and x.get("sessionId") != session_id
        and (os.path.realpath(x.get("cwd") or "") + os.sep).startswith(real + os.sep) for x in sessions())
    plan = session_plan(conversation_path(session_id), "busy" if resting else act, coord, relayed, session_id, who == "coordinateur")
    items = fold_quiet(items)  # avant de couper : un groupe replié compte pour un seul élément
    older = len(items) > 80 and not show_all
    if older:
        items = items[-80:]
    # Ton dernier message est arrivé et la session y travaille, sans avoir encore répondu : on le dit sous lui, avec de
    # quoi l'interrompre. Si tu l'as interrompue, le fil le dit aussi, jusqu'à ton message suivant.
    talk = next((k for k in range(len(items) - 1, -1, -1) if items[k].get("role") in ("me", "ai", "calm", "peer", "out")), None)
    last_me = talk is not None and items[talk].get("role") == "me"
    receipt = bool(last_me and act == "busy" and not en_route)
    if receipt:
        items[talk] = dict(items[talk], receipt=True)
    stopped = _STOPPED.get((slug, who), 0)
    halted = bool(last_me and act != "busy" and stopped and time.time() - stopped < 900
                  and (items[talk].get("at") or 0) <= stopped + 5)
    if halted:
        items.append({"role": "sys", "text": _("Stopped at your request."), "at": stopped})
    waiting = sum(1 for r in en_route if r["state"] == "queued" and busy)
    items = items + en_route
    pending = (_("1 message waiting to be sent.") if waiting == 1 else _("%d messages waiting to be sent.") % waiting) if waiting else ""
    status, status_kind = (_("It is waiting for your permission, below.") if asks else STATUS_TEXT[act]), None  # STATUS_TEXT traduit à la lecture
    if resting and act == "idle" and not asks:
        status = _("Its turn is over: it is waiting for a command it left running. Your message reaches it right away.")
    if act == "blocked" and not asks and not wants_permission(s or {}):
        status = _("It is waiting for your answer.")  # il a fini son tour sur une question : ce n'est pas une demande d'autorisation
    if (not asks and who != "coordinateur" and act in ("blocked", "idle", "asleep")
            and child.get("group") == "Attend une autre PR"):  # c'est la fusion d'une autre PR qu'il attend, pas toi  # i18n-ok : identifiant (groupe d'overview.json)
        status, status_kind = _("It is waiting for another PR to be merged before it carries on. Your message resumes it right away."), "after"
    if (not asks and who != "coordinateur" and act in ("blocked", "idle", "asleep")
            and child.get("group") == "Chez le coordinateur"):  # le coordinateur s'en occupe  # i18n-ok : identifiant (groupe d'overview.json)
        status, status_kind = _("Handed to the coordinator, who is handling it. Your message resumes it right away."), "relay"
    if stopped_on_error(s) and not asks and status_kind is None:  # confié au coordinateur, il n'est pas à relancer par toi
        status, status_kind = _("Its session stopped on an error. A message tries to resume it."), "stop"  # i18n-ok : genre de signe
    return {"title": title, "subtitle": subtitle, "items": items,
            "rev": time.strftime("%j-") + "".join("%s%s%d" % (x["id"], x["state"], busy) for x in en_route)
                   + ("r" if receipt else "") + ("h" if halted else "") + live_sig(work, agents) + "%s-%s-%d-%s-%d-%s" % (sig, act, waiting, ".".join(a["id"] for a in asks),
                                          len((why or {}).get("text", "")) + 1000 * bool((why or {}).get("pr")) + 2000 * bool((why or {}).get("relaunch")),
                                          "%s%d" % ("".join(st["state"][0] for st in plan["steps"]), sum(len(st["text"]) for st in plan["steps"])) if plan else ""),
            "plan": plan, "work": work, "agents": agents,
            "activity": "blocked" if asks else {"asleep": "stopped", "terminal": "idle", "gone": "idle"}.get(act, act),
            "status": status, "statusKind": status_kind, "chips": chips, "pending": pending, "older": older, "asks": asks,
            "running": bool(s and s.get("kind") == "background" and s.get("pid")),
            "resumable": bool(s and s.get("kind") == "background" and not s.get("pid")
                              and not (who != "coordinateur" and child.get("group") == "En pause" and child.get("resuming"))),  # i18n-ok : identifiant (groupe d'overview.json)
            "can_write": act not in ("none", "terminal", "gone"), "absent": act == "none", "why": why}


def switch_banner():
    """La dernière bascule de compte, dite en une ligne ou deux : (genre, titre, détail), ou None s'il n'y a plus rien
    à en dire. En cours : tant qu'elle avance. Réussie : trois minutes. Échouée : un quart d'heure."""
    e = html.escape
    st = read_json(SWITCH_STATUS)
    state, changed = switch_state()
    if not state:
        return None
    age = time.time() - changed
    label = e(str(st.get("label") or st.get("target") or ""))
    automatic = bool(st.get("auto"))
    if state == "running":
        if automatic:
            return ("run", _("Automatic switch to account %s in progress…") % label, "") if age < 330 else None
        return ("run", _("Switch to account %s in progress…") % label, "") if age < 330 else None
    if state == "done":
        if age > 180:
            return None
        done = st.get("relaunched") if isinstance(st.get("relaunched"), dict) else {}
        total = sum(int(n) for n in done.values())
        if total:
            where = ", ".join("%s (%d)" % (e(name), int(n)) for name, n in done.items()) if len(done) > 1 else e(next(iter(done)))
            detail = _("%s, in %s.") % (_("1 stopped child was resumed") if total == 1 else _("%d stopped children were resumed") % total, where)
        else:
            detail = _("The running sessions carry on without a break.")
        paused = [e(str(n)) for n in st.get("paused") or []]
        if paused:
            detail += " " + _("Nothing is resumed in %s, paused.") % ", ".join(paused)
        if automatic:
            return "ok", _("Account switched automatically: %s") % label, detail
        return "ok", _("You are now on account %s.") % label, detail
    if state == "failed":
        if age > 900:
            return None
        detail = " ".join(x for x in (str(st.get("message") or ""), (_("Reason given: %s.") % str(st["reason"]).rstrip(".")) if st.get("reason") else "") if x)
        return "bad", _("Switching to account %s failed.") % label, e(detail)
    return None


def banners():
    """Annonces à montrer en tête d'accueil : [(genre, titre, détail)]. La dernière bascule de compte, le dernier ajout."""
    out = []
    switch = switch_banner()
    if switch:
        out.append(switch)
    # Une annonce plus ancienne que la dernière bascule parle d'un état qui n'est plus le bon : elle se tait.
    if _NOTICE["text"] and time.time() - _NOTICE["t"] < 300 and _NOTICE["t"] >= switch_state()[1]:
        out.append((_NOTICE["cls"], html.escape(_NOTICE["text"]), ""))
    return out


def overview_of(coord):
    """(contenu de overview.json ou None, secondes depuis sa mise à jour)."""
    path = os.path.join(coord, "overview.json")
    data = read_json(path)
    try:
        age = time.time() - os.stat(path).st_mtime
    except OSError:
        age = 0
    return (data if isinstance(data, dict) else None), age


def last_activity(root, data):
    """L'heure de la dernière activité d'un projet : le dernier mouvement de ses enfants (activeAt, que le suivi relève
    dans leurs conversations) ou de son coordinateur (sa conversation). 0 si rien n'est connu. C'est la date de la
    liste des projets ; la fraîcheur de overview.json n'en est pas une : le suivi le réécrit chaque minute, même
    quand rien ne bouge."""
    times = [c["activeAt"] for c in (data or {}).get("children") or []
             if isinstance(c, dict) and isinstance(c.get("activeAt"), (int, float))]
    s = coordinator_session(root) if root else None
    try:
        times.append(os.stat(conversation_path((s or {}).get("sessionId"))).st_mtime)
    except (OSError, TypeError):
        pass
    return max(times) if times else 0


VIEWPORT_LOG = os.path.join(FRONT, "viewport.log")
VIEWPORT_KEYS = ("why", "after", "ih", "iw", "vh", "vw", "vt", "sc", "sh", "sw", "sy", "dh", "solo")


def note_viewport(raw):
    """Note ce qu'une page a mesuré quand la zone visible d'un téléphone était décalée ou rétrécie sans clavier (voir
    le script des pages) : des dimensions d'écran, rien d'autre. Les 300 dernières lignes sont gardées."""
    try:
        d = json.loads(raw[:4000])
    except ValueError:
        return
    if not isinstance(d, dict):
        return

    def clean(x):
        if isinstance(x, bool) or isinstance(x, (int, float)):
            return x
        return re.sub(r"[^a-z-]", "", str(x))[:20]
    row = {k: clean(d[k]) for k in VIEWPORT_KEYS if k in d}
    if isinstance(d.get("before"), dict):
        row["avant"] = {k: clean(d["before"][k]) for k in VIEWPORT_KEYS[2:] if k in d["before"]}
    line = "%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), json.dumps(row, sort_keys=True))
    try:
        try:
            with open(VIEWPORT_LOG, encoding="utf-8") as f:
                kept = f.readlines()[-299:]
        except OSError:
            kept = []
        with open(VIEWPORT_LOG, "w", encoding="utf-8") as f:
            f.writelines(kept + [line])
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Version d'Helie et mise à jour
# ---------------------------------------------------------------------------
# La commande helie (installée par uv, pipx, Homebrew ou pip) écrit install.json : sa version, comment elle a été
# installée, et comment la relancer. Une fois par jour, le front lit sur pypi.org la dernière version publiée (rien
# d'autre n'est envoyé ni lu ; FRONT_UPDATE_CHECK=off dans config.env l'arrête). Le bouton « Mettre à jour » lance
# « helie upgrade » à part : le paquet, puis chaque projet, puis le front, qui redémarre avec sa nouvelle version.
UPDATE_CHECK = os.environ.get("FRONT_UPDATE_CHECK", "on") != "off"
UPDATE_EVERY = 86400  # secondes entre deux lectures de la dernière version
PYPI_JSON = os.environ.get("HELIE_PYPI_JSON") or "https://pypi.org/pypi/helie/json"
PACKAGED = ("uv", "pipx", "brew", "pip")
UPGRADE_MAX = 1800  # secondes : une mise à jour plus longue est tenue pour terminée
_UPGRADE = {}  # la mise à jour lancée par ce front : {"proc": Popen, "started": heure}
TOOL_VARS = ("UV_TOOL_DIR", "UV_TOOL_BIN_DIR", "PIPX_HOME", "PIPX_BIN_DIR")  # où uv et pipx rangent Helie (install.json)
_DEV = {}  # dossier des programmes -> (heure, commit) : le mode développeur, relu au plus toutes les minutes


def version_key(text):
    """« 0.10.2 » -> (0, 10, 2, 1) ; une préversion (« 0.3.0rc1 ») passe avant sa version, une version corrective
    (« 0.3.0.post1 », « 0.3.0.1 ») après. None si illisible."""
    m = re.match(r"^\s*v?(\d+)\.(\d+)(?:\.(\d+))?(\S*)\s*$", text or "")
    if not m:
        return None
    rest = m.group(4)
    kind = 1 if not rest else 2 if re.match(r"^[.-]?(post|\d)", rest) else 0
    return int(m.group(1)), int(m.group(2)), int(m.group(3) or 0), kind


def helie_version():
    try:
        with open(os.path.join(BIN, "VERSION"), encoding="utf-8") as f:
            return f.read().strip() or None
    except OSError:
        return None


def dev_commit():
    """Le dossier des programmes est un clone git (le mode développeur) : son commit court ; sinon None."""
    real = os.path.realpath(BIN)
    if not os.path.exists(os.path.join(real, ".git")):
        return None
    at, commit = _DEV.get(real, (0, None))
    if time.time() - at > 60:
        try:
            r = subprocess.run(["git", "-C", real, "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=5)
            commit = r.stdout.strip() or "?"
        except (OSError, subprocess.SubprocessError):
            commit = "?"
        _DEV[real] = (time.time(), commit)
    return commit


def helie_install():
    data = read_json(os.path.join(FRONT, "install.json"))
    return data if isinstance(data, dict) else {}


def upgrade_running():
    """Vrai pendant une mise à jour ; au-delà de UPGRADE_MAX, elle est tenue pour terminée (un outil bloqué ne garde
    pas le bouton caché pour toujours)."""
    proc = _UPGRADE.get("proc")
    if proc is not None and proc.poll() is None:
        return time.time() - _UPGRADE.get("started", 0) <= UPGRADE_MAX
    st = read_json(os.path.join(FRONT, "upgrade.json")) or {}
    pid = st.get("pid") if isinstance(st, dict) else None
    if not isinstance(pid, int) or (proc is not None and proc.pid == pid) or time.time() - (st.get("started") or 0) > UPGRADE_MAX:
        return False
    try:  # lancée par le front d'avant le redémarrage : elle ne lui appartient plus, on regarde si elle vit encore
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def upgrade_failed():
    """Le journal de la dernière mise à jour si elle a échoué (« helie-exit N » en dernière ligne, N différent de 0),
    et si Helie n'a pas été réinstallé depuis (helie init, refresh ou upgrade, lancés dans un terminal)."""
    log = os.path.join(FRONT, "upgrade.log")
    try:
        with open(log, encoding="utf-8", errors="replace") as f:
            last = (f.read().strip().splitlines() or [""])[-1]
        if (helie_install().get("at") or 0) > int(os.path.getmtime(log)):
            return None
    except (OSError, TypeError):
        return None
    m = re.match(r"^helie-exit (\d+)$", last)
    return short_path(log) if m and m.group(1) != "0" else None


def helie_info():
    """Ce que montre le bloc Version de l'accueil."""
    inst, commit = helie_install(), dev_commit()
    info = {"version": helie_version() or inst.get("version"), "commit": commit}
    if commit:
        info["channel"] = "git"
    elif inst.get("channel") in PACKAGED and inst.get("command"):
        info["channel"] = inst["channel"]
        st = read_json(os.path.join(FRONT, "update.json")) or {}
        latest = st.get("latest") if isinstance(st, dict) else None
        if latest and version_key(latest) and version_key(info["version"]) and version_key(latest) > version_key(info["version"]):
            info["latest"] = latest
        # « à jour » seulement si la dernière lecture de pypi.org a réussi
        info["checked"] = bool(isinstance(st, dict) and st.get("checked") and (st.get("failed") or 0) < st["checked"])
        info["running"] = upgrade_running()
        info["failed"] = upgrade_failed()
    else:
        info["channel"] = "clone"
    return info


def check_update():
    """La dernière version publiée sur pypi.org, relue au plus une fois par jour, pour un Helie installé par un
    gestionnaire de paquets ; gardée dans update.json. Renvoie vrai si elle a été relue."""
    if not UPDATE_CHECK or dev_commit() or helie_install().get("channel") not in PACKAGED:
        return False
    path = os.path.join(FRONT, "update.json")
    st = read_json(path)
    st = st if isinstance(st, dict) else {}
    if time.time() - (st.get("checked") or 0) <= UPDATE_EVERY:
        return False
    if time.time() - (st.get("failed") or 0) < 3000:
        return False  # pypi.org n'a pas répondu il y a peu : on réessaie dans une heure
    try:
        with urllib.request.urlopen(PYPI_JSON, timeout=10) as r:
            latest = json.loads(r.read().decode("utf-8")).get("info", {}).get("version")
    except (OSError, ValueError, AttributeError):
        latest = None
    if version_key(latest):
        st = {"checked": int(time.time()), "latest": latest}
    else:  # rien de lu : on le note, sans prétendre que Helie est à jour
        st["failed"] = int(time.time())
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(st, f)
    os.replace(path + ".tmp", path)
    return True


def update_checker():
    while True:
        try:
            check_update()
        except Exception:
            pass
        time.sleep(3600)


def start_upgrade():
    """Lance « helie upgrade » à part, son journal dans upgrade.log. Renvoie (lancée, raison si non)."""
    inst = helie_install()
    if dev_commit() or inst.get("channel") not in PACKAGED or not isinstance(inst.get("command"), list):
        return False, _("This Helie was not installed by a package manager: update it from its folder.")
    if upgrade_running():
        return False, _("An update is already running.")
    for _slug, coord in projects():
        if any(r["state"] in ("delivering", "sending") for rows in outbox(coord).values() for r in rows):
            return False, _("A message is on its way to a session: try again in a moment.")
    log = os.path.join(FRONT, "upgrade.log")
    env = tool_env()
    saved = inst.get("env") if isinstance(inst.get("env"), dict) else {}
    env.update({k: v for k, v in saved.items() if k in TOOL_VARS and isinstance(v, str) and v})
    try:
        with open(log, "w", encoding="utf-8") as out:
            # La dernière ligne du journal dit comment elle s'est terminée : le front qui la lira après son redémarrage
            # n'est plus celui qui l'a lancée.
            proc = subprocess.Popen(["/bin/sh", "-c", '"$@"; echo "helie-exit $?"', "sh"] + [str(x) for x in inst["command"]] + ["upgrade"],
                                    cwd=HOME, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                    start_new_session=True)
    except OSError as exc:
        return False, _("The update could not start: %s") % exc
    _UPGRADE.update({"proc": proc, "started": time.time()})
    threading.Thread(target=proc.wait, daemon=True).start()
    try:
        with open(os.path.join(FRONT, "upgrade.json"), "w", encoding="utf-8") as f:
            json.dump({"pid": proc.pid, "started": int(time.time())}, f)
    except OSError:
        pass
    return True, ""


def index_page(can_act=False, query=""):
    roots = project_roots()
    rows, seen = [], {}
    for slug, coord in projects():
        data, age = overview_of(coord)
        seen[slug] = attention(slug, coord, roots.get(slug), data)
        data = with_live(slug, coord, seen[slug]["data"])
        active = last_activity(roots.get(slug), data)
        rows.append({"slug": slug, "data": data, "age": age, "quiet": (time.time() - active) if active else None,
                     "coordinator": seen[slug]["coordinator"], "others": [name for _sid, name in seen[slug]["others"]],
                     "mode": project_mode(roots[slug]) if slug in roots else ""})
    # Le projet qui a bougé le plus récemment d'abord ; ceux dont on ne connaît aucune activité à la fin, par nom.
    rows.sort(key=lambda r: (r["quiet"] is None, r["quiet"] or 0, r["slug"].lower()))
    return ui.index(accounts(), rows, can_act, banners(), global_info(seen), token=TOKEN if can_act else "",
                    notify=notify_state() if can_act else None, query=query, stats_line=stats_summary(rows),
                    launch=launch_summary(rows), auto=autoswitch_info(), helie=helie_info())


def stats_period(path):
    """La période demandée dans l'adresse (?periode=jour|hier|7|30|tout) ; toute autre valeur vaut 7."""
    asked = (urllib.parse.parse_qs(urllib.parse.urlsplit(path).query).get("periode") or [""])[0]
    return asked if asked in ("jour", "hier", "7", "30", "tout") else "7"


def stats_of(coord, data, periode):
    """Les statistiques d'un projet, par le cache de stats : un calcul par minute au plus."""
    return stats.cached(coord, data, time.time(), periode)


def stats_summary(rows):
    """La phrase de la ligne « Statistiques » de l'accueil ; vide si le calcul échoue (l'accueil ne doit jamais tomber)."""
    try:
        coords = dict(projects())
        items = [(r["slug"], stats_of(coords[r["slug"]], r["data"], "7")) for r in rows if r["slug"] in coords]
        return stats.summary_line(stats.global_stats(items, time.time(), "7")) if items else ""
    except Exception:
        return ""


def launch_summary(rows):
    """Le dict launch de l'accueil : launch.json s'il est récent, sinon un calcul sur les statistiques en cache (celles
    des lignes déjà lues). None si rien ; l'accueil ne doit jamais tomber."""
    try:
        launch = launch_read()
        if launch:
            return launch
        coords = dict(projects())
        items = [(r["slug"], stats_of(coords[r["slug"]], r["data"], "7")) for r in rows if r["slug"] in coords]
        c = consumption_of(accounts(), items) if items else None
        return c["launch"] if c else None
    except Exception:
        return None


CONTRIB_SPANS = ("7", "30", "90", "365", "debut")


def contrib_range(path, today=None):
    """La plage des contributeurs demandée dans l'adresse, indépendante de la période de la page : ?contrib=7|30|90|365
    (jours, aujourd'hui compris) ou debut (le défaut), ou ?du=AAAA-MM-JJ&au=AAAA-MM-JJ (l'un des deux peut manquer ;
    à l'envers, on les remet dans l'ordre). -> {key, start, end (epoch, end exclu ; None : pas de borne), du, au}."""
    asked = urllib.parse.parse_qs(urllib.parse.urlsplit(path).query)
    today = today or datetime.date.today()

    def day(name):
        try:
            d = datetime.date.fromisoformat((asked.get(name) or [""])[0].strip()[:10])
        except ValueError:
            return None
        return d if 1971 <= d.year <= 2100 else None

    def midnight(d):
        return time.mktime(d.timetuple())

    du, au = day("du"), day("au")  # i18n-ok : paramètre d'URL (?du=)
    if du or au:
        if du and au and du > au:
            du, au = au, du
        return {"key": "dates", "start": midnight(du) if du else None,
                "end": midnight(au + datetime.timedelta(days=1)) if au else None,
                "du": du.isoformat() if du else "", "au": au.isoformat() if au else ""}  # i18n-ok : paramètre d'URL (?du=)
    key = (asked.get("contrib") or [""])[0]
    if key not in CONTRIB_SPANS or key == "debut":
        return {"key": "debut", "start": None, "end": None, "du": "", "au": ""}  # i18n-ok : paramètre d'URL (?du=)
    return {"key": key, "start": midnight(today - datetime.timedelta(days=int(key) - 1)),
            "end": midnight(today + datetime.timedelta(days=1)), "du": "", "au": ""}  # i18n-ok : paramètre d'URL (?du=)


def code_of(slug, rng):
    """Les lignes, langages et contributeurs des dépôts du projet, contributeurs sur la plage rng (contrib_range) ;
    jamais d'exception (la page des statistiques ne doit pas tomber pour ça)."""
    try:
        root = project_roots().get(slug)
        if not root:
            return None
        return codestats.project_code(root, rng.get("start"), rng.get("end"), cache_dir=os.path.join(FRONT, "code"), wait=2.0)
    except Exception as err:
        return {"state": "error", "note": _("the count failed: %s") % err, "updating": False}


def stats_contributor_page(slug, name, rng, periode="7", page_no=1):
    """Les commits d'un contributeur du projet (codestats.author_commits) ; jamais d'exception."""
    try:
        root = project_roots().get(slug)
        data = (codestats.author_commits(root, name, rng.get("start"), rng.get("end"), cache_dir=os.path.join(FRONT, "code"), wait=2.0)
                if root else {"state": "none"})
    except Exception as err:
        data = {"state": "error", "note": _("reading failed: %s") % err}
    data = dict(data, name=name)
    return ui.contributor_page(slug, data, rng, periode, page_no, global_info())


def stats_project_page(slug, coord, can_act=False, periode="7", rng=None):
    data, _age = overview_of(coord)
    data, _live = with_asks(slug, data)
    data = with_live(slug, coord, data)
    st = stats_of(coord, data, periode)
    rng = rng or contrib_range("")
    return ui.stats_project(slug, st, can_act, global_info(), periode, consumption=consumption_now(), code=code_of(slug, rng),
                            contrib=rng)


def stats_global_page(can_act=False, periode="7", saved=""):
    items, details = [], {}
    for slug, coord in projects():
        data, _age = overview_of(coord)
        data, _live = with_asks(slug, data)
        data = with_live(slug, coord, data)
        details[slug] = stats_of(coord, data, periode)
        items.append((slug, details[slug]))
    acc = accounts()
    return ui.stats_global(stats.global_stats(items, time.time(), periode), acc, can_act, global_info(), periode,
                           details=details, consumption=consumption_of(acc, items), token=TOKEN if can_act else "", saved=saved)


def view_cookie(header, slug):
    """Le regroupement et le tri retenus pour ce projet sur cet appareil (défauts si absent ou illisible)."""
    mine = legacy = ""
    try:
        for part in str(header or "").split(";"):
            name, __, value = part.strip().partition("=")
            if name == "helie-vue-" + slug:
                mine = value.strip()
                break
            if name == "orbite-vue-" + slug:  # posé sous l'ancien nom d'Helie : vaut tant que le nouveau n'est pas là
                legacy = value.strip()
    except Exception:
        mine = legacy = ""
    mine = mine or legacy
    group, __, sort = mine.partition(".")
    return ui.clean_view({"groupe": group, "tri": sort})


def project_page(slug, coord, can_act=False, view=None):
    data, age = overview_of(coord)
    data, live = with_asks(slug, data)
    data = with_live(slug, coord, data)
    root = project_roots().get(slug)
    coordinator = None
    if root and can_act:  # le fil du coordinateur n'est montré qu'à toi
        s = coordinator_session(root)
        if s is not None:
            said, when = last_words(conversation_path(s.get("sessionId")))
            waits = s.get("sessionId") in live
            broke = not waits and broke_down(s, coord)
            act = "blocked" if asked_before_command(s) else activity_of(s)
            coordinator = {"last": _("It is waiting for your permission.") if waits else
                           _("It stopped on an error: resume it from its thread.") if broke else said, "activeAt": when,
                           "activity": "blocked" if waits or broke else
                           "busy" if act == "blocked" and not wants_permission(s) and replied(coord, s) else act}
    settings = project_settings(root, coord) if root else None
    extra = None
    if root and can_act:
        folder = folder_view(root)  # pas « view » : c'est le choix d'affichage des enfants, passé à ui.project
        extra = {"untrusted": [r["name"] for r in folder["repos"] if not r["trusted"]], "root": root}
    return ui.project(slug, data, age, project_mode(root) if root else "", coordinator, can_act, global_info(),
                      token=TOKEN, settings=settings, extra=extra, view=view)


def trust_page(folder, banner=None):
    view = folder_view(folder)
    flow = _TRUST["flow"]
    paths = {r["path"] for r in view["repos"]}
    info = None
    if flow is not None and flow.folder in paths:
        info = {"folder": flow.folder, "state": flow.state, "message": flow.message,
                "text": flow.text() if flow.state in ("asking", "accepting") else ""}
    known = {root: slug for slug, root in project_roots().items()}
    return ui.trust(view, info, TOKEN, global_info(), known.get(folder), banner)


def chat_page(slug, root, coord, who, show_all=False):
    v = chat_view(slug, root, coord, who, show_all)
    if v["can_write"]:
        warm_commands(root, who)
    prompt = (_("Write to the coordinator") if who == "coordinateur" else _("Write to %s") % who) if v["can_write"] else None
    sheet = "/p/%s/c/%s/fiche" % (slug, who) if who != "coordinateur" and task_file(coord, who) else ""
    files = "/p/%s/c/%s/fichiers" % (slug, who) if who != "coordinateur" and child_dir(coord, who) else ""
    return ui.chat(slug, who, v["title"], v["subtitle"], v["items"], v["rev"], v["activity"], v["status"], prompt, TOKEN,
                   global_info(), tab=("coordinateur" if who == "coordinateur" else None), chips=v["chips"],
                   pending=v["pending"], older=v["older"], starter=(who == "coordinateur" and v["absent"]),
                   asks=v["asks"], running=v["running"], resumable=v["resumable"], why=v["why"], plan=v["plan"],
                   status_kind=v["statusKind"],
                   work=v["work"], agents=v["agents"], sheet=sheet, files=files,
                   links=cited_links(slug, coord, v["subtitle"]) if v["subtitle"] else None)


def sheet_page(slug, coord, who):
    """La fiche de travail d'un enfant, ou None si ce n'est pas un enfant du projet."""
    if not child_dir(coord, who):
        return None
    path = task_file(coord, who)
    if not path:
        return ui.task_sheet(slug, who, "", None, None, None, None, global_info())
    st = os.stat(path)
    text = raw = read_text(path, READ_MAX)
    cut = st.st_size > len(raw.encode("utf-8")) + 16
    title = memfile.task_title(coord, who)
    lines = text.split("\n")
    if title and re.match(r"^#\s*(?:(?:Tâche|Task)\s*:)?\s*\S", lines[0]):  # i18n-ok : le titre de la fiche, lu en français et en anglais
        text = "\n".join(lines[1:]).lstrip("\n")  # le titre est dit en intro
    return ui.task_sheet(slug, who, title, {"size": st.st_size, "mtime": st.st_mtime}, text,
                         cited_links(slug, coord, text), memfile.names(coord), global_info(), cut=cut)


def login_page(flow):
    if flow is None:
        return ui.login("none", "", "", TOKEN, global_info())
    return ui.login(flow.state, flow.url, flow.message, TOKEN, global_info(), who=flow.label if flow.target else "",
                    number=flow.target)


def proc_address(address, mapped=False):
    """(adresse IPv4, port) comme /proc/net/tcp l'écrit ; mapped : comme tcp6 écrit ::ffff:a.b.c.d."""
    raw = socket.inet_aton(address[0])
    if mapped:
        raw = bytes(10) + b"\xff\xff" + raw
    words = "".join("%08X" % int.from_bytes(raw[i:i + 4], sys.byteorder) for i in range(0, len(raw), 4))
    return "%s:%04X" % (words, address[1])


def peer_ok(client, server, proc="/proc"):
    """Linux : le bout client de cette connexion locale est-il à notre compte, ou à root (tailscaled, relais de
    WSL) ? client et server sont des (adresse IPv4, port). Dans le doute, non : une table qui refuse de se lire ne
    vaut pas accord. Vrai quand le système n'a aucune de ces tables."""
    allowed = (os.geteuid(), 0)  # front lancé par root : root seul
    absent, doubt = True, False  # aucune table n'existe ; une table existe et ne se lit pas
    for attempt in range(3):
        if attempt:
            time.sleep(0.002)  # la table se lit par morceaux : une ligne peut manquer à une lecture
        for name, mapped in (("tcp", False), ("tcp6", True)):
            try:
                with open(os.path.join(proc, "net", name)) as f:
                    rows = f.read().splitlines()
            except FileNotFoundError:
                continue  # tcp6 : pas d'IPv6 sur cette machine
            except OSError:
                absent, doubt = False, True
                continue
            absent = False
            ends = [proc_address(client, mapped), proc_address(server, mapped)]
            for row in rows:
                cells = row.split()
                if len(cells) > 9 and cells[1:3] == ends:
                    # inode 0 : socket déjà fermée par son programme, montrée au nom de root quel qu'en soit l'auteur
                    return cells[9] != "0" and int(cells[7]) in allowed
    if absent or doubt:
        return absent
    try:  # WSL en réseau « mirrored » : un client venu de Windows n'a pas de ligne
        with open(os.path.join(proc, "sys", "kernel", "osrelease")) as f:
            return "microsoft" in f.read().lower()
    except OSError:
        return False


class Handler(BaseHTTPRequestHandler):
    server_version = "CoordFront/1"

    def log_message(self, fmt, *args):
        return

    def handle(self):
        """Ordinateur partagé : un autre compte est refusé avant qu'on lise quoi que ce soit de sa demande."""
        if sys.platform.startswith("linux"):
            try:
                ok = peer_ok(self.connection.getpeername(), self.connection.getsockname())
                self.connection.getpeername()  # coupée pendant le contrôle : sous WSL, l'absence de ligne la ferait passer
            except OSError:
                return None
            if not ok:
                return self.turn_away()
        return super().handle()

    def turn_away(self):
        """403 sans X-Coord-Front ni rien de la page. X-Coord-Other dit au « front.sh start » d'un autre compte que le
        port est pris par un front, et non par un programme quelconque."""
        data = (_("Access refused: this dashboard belongs to another user account on this computer.") + "\n").encode()
        try:
            self.connection.sendall(b"HTTP/1.0 403 Forbidden\r\nX-Coord-Other: 1\r\nContent-Type: text/plain; charset=utf-8\r\n"
                                    b"Content-Length: %d\r\nConnection: close\r\n\r\n%s" % (len(data), data))
            # La demande est jetée sans être lue comme telle : fermer avec des octets en attente couperait la
            # connexion avant que le client ait la réponse.
            self.connection.shutdown(socket.SHUT_WR)
            self.connection.settimeout(0.5)
            end = time.monotonic() + 1
            while time.monotonic() < end and self.connection.recv(65536):
                pass
        except OSError:
            pass

    # --- qui demande ? -------------------------------------------------------
    def identity(self):
        """(passé par Tailscale ?, utilisateur Tailscale annoncé). Tailscale pose ces en-têtes lui-même."""
        proxied = any(self.headers.get(h) for h in ("X-Forwarded-For", "X-Forwarded-Host", "X-Forwarded-Proto"))
        return proxied, (self.headers.get("Tailscale-User-Login") or "").strip()

    def host_ok(self):
        """Refuse les requêtes adressées à un autre nom que ce Mac ou son nom Tailscale."""
        ident = read_json(IDENTITY) or {}
        names = {"127.0.0.1", "localhost"}
        if ident.get("dns"):
            names.add(str(ident["dns"]).lower())
        host = (self.headers.get("Host") or "").lower().rsplit(":", 1)[0]
        origin = self.headers.get("Origin")
        if origin and origin != "null":
            ohost = (urllib.parse.urlsplit(origin).hostname or "").lower()
            if ohost not in names:
                return False
        return host in names

    def may_act(self):
        if not ACTIONS:
            return False
        proxied, login = self.identity()
        if not proxied:
            return True  # demande faite depuis ce Mac lui-même
        owner = str((read_json(IDENTITY) or {}).get("owner") or "")
        return bool(owner) and login.lower() == owner.lower()

    def packed(self, data):
        """Compresse le corps quand le navigateur l'accepte, et annonce sa taille. À appeler entre send_response
        et end_headers ; renvoie les octets à écrire. Sur un téléphone, c'est le réseau qui fait attendre."""
        if len(data) > 1024 and "gzip" in (self.headers.get("Accept-Encoding") or "").lower():
            data = gzip.compress(data, 5)
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(data)))
        return data

    INLINE_KINDS = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif",
                    ".webp": "image/webp", ".pdf": "application/pdf"}

    def reply_file(self, full, download=False, kinds=None, cache="private, max-age=3600", dated=False):
        """Envoie un fichier par morceaux. Ce qui est dans kinds s'affiche sur place, le reste se télécharge ;
        rien de ce que tu as envoyé n'est jamais interprété comme une page."""
        kinds = self.INLINE_KINDS if kinds is None else kinds
        ext = os.path.splitext(full)[1].lower()
        ctype = kinds.get(ext, "application/octet-stream")
        try:
            f = open(full, "rb")
        except OSError:
            return self.missing()
        with f:
            st = os.fstat(f.fileno())
            if dated and self.headers.get("If-Modified-Since"):  # déjà dans le cache du navigateur et inchangé : 304
                try:
                    seen = email.utils.parsedate_to_datetime(self.headers.get("If-Modified-Since")).timestamp()
                except (TypeError, ValueError, IndexError, OverflowError):
                    seen = None
                if seen is not None and int(st.st_mtime) <= int(seen):
                    self.send_response(304)
                    self.send_header("Cache-Control", cache)
                    self.send_header("Last-Modified", email.utils.formatdate(st.st_mtime, usegmt=True))
                    self.end_headers()
                    return None
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(st.st_size))
            self.send_header("Content-Disposition", "%s; filename*=UTF-8''%s" % (
                "inline" if ext in kinds and not download else "attachment", urllib.parse.quote(os.path.basename(full))))
            self.send_header("Cache-Control", cache)
            if dated:
                self.send_header("Last-Modified", email.utils.formatdate(st.st_mtime, usegmt=True))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "sandbox; default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'")
            self.end_headers()
            if self.command != "HEAD":
                left = st.st_size
                while left > 0:
                    chunk = f.read(min(65536, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)

    def reply_attachment(self, coord, rel):
        """Une pièce jointe à un message, relue depuis le fil."""
        base = os.path.realpath(os.path.join(coord, "inbox"))
        full = os.path.realpath(os.path.join(base, rel))
        if not full.startswith(base + os.sep) or not os.path.isfile(full):
            return self.missing()
        return self.reply_file(full)

    def reply_static(self, path):
        """Ce qui rend le site installable sur l'écran d'accueil : sa fiche, son icône, son programme de notifications."""
        if path.endswith(".png"):
            ctype, data, cache = "image/png", base64.b64decode(ui.ICON_PNG), "public, max-age=86400"
        elif path == "/sw.js":
            ctype, data, cache = "text/javascript; charset=utf-8", ui.WORKER.encode("utf-8"), "no-cache"
        else:
            ctype, data, cache = "application/manifest+json; charset=utf-8", ui.manifest().encode("utf-8"), "no-cache"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        data = self.packed(data) if ctype != "image/png" else data
        if ctype == "image/png":
            self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def reply_asset(self, ctype, text, current):
        """Le style commun. Son adresse change avec son contenu : le navigateur peut le garder."""
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        data = self.packed(text.encode("utf-8"))
        self.send_header("Cache-Control", "public, max-age=31536000, immutable" if current else "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def reply(self, code, body, ctype="text/html; charset=utf-8", extra=None):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        data = self.packed(data)
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Coord-Front", "1")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def reply_view(self, slug, coord):
        """La vue personnalisée d'un projet, servie isolée (voir VIEW_POLICY), avec les données du projet."""
        try:
            with open(view_path(coord), "rb") as f:
                data = f.read(VIEW_FILE_MAX + 1)
        except OSError:
            data = None
        if data is None or len(data) > VIEW_FILE_MAX:
            data = ("<!doctype html><meta charset=\"utf-8\"><p style=\"font:15px sans-serif;color:#888\">%s</p>"
                    % (_("This view is too heavy to be displayed.") if data else _("No view yet."))).encode("utf-8")
        else:
            # Les données arrivent avant les scripts de la page. « < » est écrit autrement : aucune valeur ne peut
            # refermer la balise.
            blob = json.dumps(view_data(slug, coord), ensure_ascii=False).replace("<", "\\u003c")
            blob = blob.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
            tag = ("<script>window.SUIVI=%s;</script>" % blob).encode("utf-8")
            head = re.search(rb"<head[^>]*>", data[:4000], re.I)
            cut = head.end() if head else 0
            if not head:
                doctype = re.match(rb"\s*<!doctype[^>]*>", data[:200], re.I)
                cut = doctype.end() if doctype else 0
            data = data[:cut] + tag + data[cut:]
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        data = self.packed(data)
        self.send_header("Content-Security-Policy", VIEW_POLICY)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def redirect(self, where, extra=None):
        self.send_response(303)
        self.send_header("Location", where)
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def post_new_repo(self, form):
        """Lance la création d'un dépôt (git, puis GitHub) dans un dossier, ou la publication de celui qui existe."""
        def field(key):
            return (form.get(key) or [""])[0]

        def on(key):
            return field(key) == "on"
        folder = safe_dir(field("dossier"))
        if not folder or folder == HOME:
            return self.refuse(_("First pick a folder for the project, inside your home folder."))
        back = "/projets/depot-neuf?dossier=" + urllib.parse.quote(folder)
        job = _NEWREPO.get(folder)
        if job and job["state"] == "running":
            return self.redirect(back)
        mode, why = repo_place(folder)
        if not mode:
            return self.refuse(why)
        choice = {"name": "", "branch": "", "github": False, "owner": "", "visibility": "private", "description": "",
                  "gitignore": "", "license": "", "readme": False, "exclude": False, "issues": False, "wiki": False,
                  "delete_branch": False, "auto_merge": False}
        if mode == "push":
            choice["branch"] = current_branch(folder)
            if not choice["branch"]:
                return self.refuse(_("No current branch."))
            if not valid_branch(choice["branch"]):
                return self.refuse(_("The current branch name cannot be pushed from here."))
        else:
            name = field("nom").strip()
            if not NEW_REPO_NAME.match(name) or name in (".", "..") or name.endswith(".git"):
                return self.refuse(_("The repository name is not valid: letters, digits, dot, hyphen and underscore, 100 characters at most."))
            choice["name"] = name
            if mode == "init":
                branch = field("branche").strip() or "main"
                if not valid_branch(branch):
                    return self.refuse(_("The branch name is not valid."))
            else:
                branch = current_branch(folder)
                if not branch:
                    return self.refuse(_("No current branch."))
                if not valid_branch(branch):
                    return self.refuse(_("The current branch name cannot be pushed from here."))
            choice["branch"] = branch
            if mode == "init" or not has_commits(folder):
                ident = git_identity(folder)
                if not (ident[0] and ident[1]):
                    if not git_installed():
                        return self.refuse(_("git is not installed on this computer."))
                    return self.refuse(_("Git does not know your name and email address on this computer yet. On the computer: git config --global user.name \"Your name\" then git config --global user.email you@address."))
            choice["github"] = on("github")
            if mode == "publish" and not choice["github"]:
                return self.refuse(_("Tick \"Also create the repository on GitHub\" to publish it."))
            desc = " ".join(re.sub(r"[\x00-\x1f\x7f]+", " ", field("description")).split())[:350]
            choice["description"] = desc
            info = github_info()
            if choice["github"]:
                if info["error"]:
                    return self.refuse(info["error"])
                owner = field("proprietaire")
                if owner not in [info["login"]] + info["orgs"]:
                    return self.refuse(_("Pick an owner: your account or one of your organizations."))
                choice["owner"] = owner
                vis = {"prive": "private", "public": "public", "interne": "internal"}.get(field("visibilite"))
                if not vis:
                    return self.refuse(_("Pick the repository visibility."))
                if vis == "internal" and owner == info["login"]:
                    return self.refuse(_("An internal repository only exists inside an organization."))
                if vis == "public" and not on("public_ok"):
                    return self.refuse(_("Confirm that the repository will be public: visible to everyone on the internet."))
                choice["visibility"] = vis
            if not info["error"]:
                if field("gitignore") in info["gitignore"]:
                    choice["gitignore"] = field("gitignore")
                if field("licence") in [lic["key"] for lic in info["licenses"]]:
                    choice["license"] = field("licence")
            for key, src in (("readme", "readme"), ("exclude", "exclure"), ("issues", "issues"), ("wiki", "wiki"),
                             ("delete_branch", "suppr_branche"), ("auto_merge", "fusion_auto")):
                choice[key] = on(src)
        start_new_repo(folder, mode, choice)
        time.sleep(0.5)
        return self.redirect(back)

    def refuse(self, why, back="/", back_label=None):
        # La page qui envoie par elle-même (message, dictée, geste) lit du JSON : un refus en page HTML lui ferait dire
        # « le front ne répond pas » au lieu de la vraie raison.
        if "application/json" in (self.headers.get("Accept") or ""):
            return self.reply(403, json.dumps({"ok": False, "message": why}, ensure_ascii=False), "application/json; charset=utf-8")
        return self.reply(403, ui.message(_("Action refused"), why, global_info(), back, back_label or _("All projects")))

    def missing(self):
        return self.reply(404, ui.message(_("Page not found"), _("This address does not match any page of the dashboard."),
                                          global_info()))

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        mode_route = re.match(r"^/p/([A-Za-z0-9._-]+)/mode$", path)
        say_route = re.match(r"^/p/([A-Za-z0-9._-]+)/dire$", path)
        start_route = re.match(r"^/p/([A-Za-z0-9._-]+)/coordinateur/demarrer$", path)
        watch_route = re.match(r"^/p/([A-Za-z0-9._-]+)/suivi$", path)
        settings_route = re.match(r"^/p/([A-Za-z0-9._-]+)/reglages$", path)
        again_route = re.match(r"^/p/([A-Za-z0-9._-]+)/coordinateur/relancer$", path)
        act_route = re.match(r"^/p/([A-Za-z0-9._-]+)/(pause|relancer|session|autorisation|consignes|connaissances|memoire|fichier"  # i18n-ok : route et valeurs d'URL
                             r"|programme|vue|geste|recherche|tri|consolider)$", path)
        trust_route = re.match(r"^/confiance/(demarrer|accepter|annuler)$", path)
        if not (mode_route or say_route or start_route or watch_route or settings_route or again_route
                or act_route or trust_route) and path not in ("/projets/nouveau", "/projets/dossier", "/projets/depots", "/projets/depot-neuf") and path not in ("/switch", "/accounts/add-current", "/accounts/login/start",
                                           "/accounts/login/code", "/accounts/login/cancel", "/accounts/remove", "/accounts/rename",
                                           "/notifications", "/notifications/abonnement", "/dicter", "/diag", "/marge/seuil", "/comptes/auto",
                                           "/langue", "/helie/mise-a-jour") and not re.match(r"^/p/[A-Za-z0-9._-]+/supprimer$", path):
            return self.missing()
        if not self.may_act():
            return self.refuse(_("This action is reserved for this computer and your Tailscale user."))
        if not self.host_ok():
            return self.refuse(_("Unexpected origin address."))
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            length = 0
        ctype = self.headers.get("Content-Type") or ""
        upload = bool((say_route or path == "/dicter" or (act_route and act_route.group(2) in ("connaissances", "memoire")))
                      and ctype.startswith("multipart/form-data"))
        if length <= 0 or length > (UPLOAD_MAX if upload else 400000):
            return self.refuse(_("Upload too large: 30 MB at most at a time.") if upload else _("Invalid request."))
        body, files = self.rfile.read(length), []
        if upload:
            form, files = parse_multipart(ctype, body)
        else:
            form = urllib.parse.parse_qs(body.decode("utf-8", "replace"))
        if not secrets.compare_digest((form.get("token") or [""])[0], TOKEN):
            if "application/json" in (self.headers.get("Accept") or ""):
                return self.refuse(_("This page has expired: reload it, then send again. Your text is kept; the attachments need to be added again."))
            return self.refuse(_("The page has expired: go back to the home page and start again."))
        if path == "/marge/seuil":
            mode = (form.get("mode") or [""])[0]
            ok, why = save_launch_setting(mode, (form.get("valeur") or [""])[0])
            if not ok:
                return self.refuse(why, "/statistiques#marge", _("Back to the week's margin"))
            try:
                launch_record()
            except Exception:
                pass
            return self.redirect("/statistiques?seuil=%s#marge" % ("fixe" if mode == "fixe" else "auto"))
        if path == "/diag":
            note_viewport((form.get("d") or [""])[0])
            return self.reply(200, "ok", "text/plain; charset=utf-8")

        gone = re.match(r"^/p/([A-Za-z0-9._-]+)/supprimer$", path)
        if gone:
            ok, why = delete_project(gone.group(1), (form.get("dossier") or [""])[0] == "on")
            if not ok:
                return self.refuse(why)
            return self.reply(200, ui.message(_("Project removed"), why, global_info()))

        if path == "/accounts/remove":
            ok, why = remove_account((form.get("n") or [""])[0])
            if not ok:
                return self.refuse(why)
            return self.reply(200, ui.message(_("Account removed"), why, global_info()))

        if path == "/accounts/rename":
            ok, why = rename_account((form.get("n") or [""])[0], (form.get("alias") or [""])[0].strip())
            if not ok:
                return self.refuse(why)
            return self.redirect("/#comptes")

        if path == "/notifications/abonnement":
            try:
                sub = json.loads((form.get("abonnement") or [""])[0])
            except ValueError:
                sub = None
            action = (form.get("action") or [""])[0]
            known = None
            if action == "verifier":  # l'appareil demande s'il est encore sur la liste : rien n'est modifié
                known = isinstance(sub, dict) and any(s["endpoint"] == sub.get("endpoint") for s in push_subs())
                ok, why = True, ""
            elif action in ("ajouter", "retirer"):
                ok, why = change_push_sub(action, sub, self.headers.get("User-Agent"))
            else:
                ok, why = False, _("Invalid request.")
            cfg = notify_config()
            suite = ui.push_suite(push_info()["devices"], bool(cfg.get("on") and cfg.get("to")), TOKEN)
            answer = {"ok": ok, "message": why, "html": suite}
            if known is not None:
                answer["known"] = known
            return self.reply(200 if ok else 400, json.dumps(answer, ensure_ascii=False), "application/json; charset=utf-8")

        if path == "/comptes/auto":
            action = (form.get("action") or [""])[0]
            note = error = title = ""
            kind = "bad"
            if action == "on":
                auto.set_enabled(True)
                if auto.start() is None:
                    title = _("Automatic switching did not start.")
                    error = _("It stays on: Helie tries again every 30 seconds. The details are in autoswitch.log.")
                else:
                    note = _("Automatic switching turned on.")
            elif action == "off":
                auto.set_enabled(False)
                auto.stop()
                note = _("Automatic switching turned off.")
            elif action == "reglages":
                accs = accounts().get("accounts") or []
                values = {"threshold": (form.get("seuil") or [""])[0], "weeklyThreshold": (form.get("semaine") or [""])[0],
                          "strategy": (form.get("strategie") or [""])[0], "model": (form.get("modele") or [""])[0],
                          "thresholds": {str(a["number"]): (form.get("seuil-%s" % a["number"]) or [""])[0] for a in accs
                                         if "seuil-%s" % a["number"] in form},
                          "priorities": {str(a["number"]): (form.get("priorite-%s" % a["number"]) or [""])[0] for a in accs
                                         if "priorite-%s" % a["number"] in form}}
                current, pols = auto_conf(fresh=True)
                if current is None:
                    title, error = _("The settings were not saved."), _("The claude-swap settings could not be read.")
                else:
                    ok, messages = auto.save(values, current, pols)
                    _AUTO_CONF["t"] = 0.0  # relus au prochain affichage
                    note, error = (" ".join(messages), "") if ok else ("", " ".join(messages))
                    partial = not ok and messages[0].startswith(("Enregistré :", "Saved:"))  # i18n-ok : message de autoswitch.py, lu en français et en anglais
                    kind = "pause" if partial else "bad"
                    title = (_("Settings partly saved.") if partial else _("The settings were not saved.")) if not ok else ""
            else:
                return self.refuse(_("Invalid request."))
            _AUTO_NOTE.update({"t": time.time(), "note": note, "error": error, "title": title, "kind": kind})
            return self.redirect("/comptes/auto")

        if path == "/helie/mise-a-jour":
            ok, why = start_upgrade()
            if not ok:
                return self.refuse(why)
            return self.redirect("/#helie")
        if path == "/langue":
            # La langue d'Helie : écrite dans le fichier « lang », que relisent le front, le suivi et les scripts. On revient
            # à la page d'où l'on vient (une adresse de ce site seulement).
            code, back = (form.get("langue") or [""])[0], (form.get("retour") or ["/"])[0]
            if code not in i18n.LANGS:
                return self.refuse(_("Invalid request."))
            try:
                i18n.set_lang(code)
            except OSError as exc:
                return self.refuse(_("The language could not be saved: %s") % exc)
            # Une adresse de ce site seulement, en caractères sûrs : ni « // », ni « /\ », ni tabulation ou saut de ligne
            # (un navigateur les retire et lirait « //ailleurs »), ni rien qui casserait l'en-tête Location.
            if not SAFE_BACK.fullmatch(back):
                back = "/"
            return self.redirect(back)

        if path == "/notifications":
            action, cfg = (form.get("action") or [""])[0], notify_config()
            note = error = ""
            if action in ("enregistrer", "desactiver") and not IMESSAGE:  # i18n-ok : valeurs de formulaire
                return self.refuse(_("iMessage only works on a Mac."))
            if action == "enregistrer":
                to = (form.get("destinataire") or [""])[0].strip()
                if not HANDLE.match(to):
                    error = _("Give a phone number (with the country code, for example +44 7700 900123) or an iMessage address.")
                else:
                    cfg = {"to": to, "on": True}
                    save_notify(cfg)
                    _NOTIFY_FAIL["t"] = 0.0
                    note = _("iMessage turned on. Send a test to check that it reaches your phone.")
            elif action == "desactiver":
                cfg = dict(cfg, on=False)
                save_notify(cfg)
                note = _("iMessage turned off.")
            elif action == "oublier":
                with _PUSH_LOCK:
                    save_push_subs([])
                note = _("All devices are forgotten: they will no longer get notifications from the site.")
            elif action == "essai" and notify_state()["on"]:
                ok, errors = notify_all(_("%s: test") % ui.NAME, _("Notifications arrive here just fine. Tap it: it opens the notifications page."), "/notifications", "essai")
                note, error = (_("Test sent: look at your phone.") if ok else ""), _("; ").join(errors)
                _NOTIFY_FAIL["t"] = 0.0 if ok else time.time()
            else:
                return self.refuse(_("Invalid request."))
            _NOTIFY_NOTE.update({"t": time.time(), "note": note, "error": error})
            return self.redirect("/notifications")

        if path == "/projets/dossier":
            # Créer un sous-dossier pendant le choix du dossier d'un projet.
            parent = safe_dir((form.get("dossier") or [""])[0])
            name = safe_name((form.get("nom") or [""])[0].replace("/", "-")).lstrip(".- ")
            if not parent:
                return self.refuse(_("This folder does not exist, or is not inside your home folder."))
            if is_repo(parent):
                return self.refuse(_("This folder is a git repository: a project cannot be created inside a repository."))
            if not name:
                return self.refuse(_("Give the folder a name."))
            target = os.path.join(parent, name)
            try:
                os.makedirs(target, exist_ok=True)
            except OSError as exc:
                return self.refuse(_("The folder could not be created: %s") % exc)
            _VIEWS.pop(parent, None)
            return self.redirect("/projets/nouveau?dossier=" + urllib.parse.quote(target))

        if path == "/projets/depots":
            folder = safe_dir((form.get("dossier") or [""])[0])
            if not folder or folder == HOME:
                return self.refuse(_("First pick a folder for the project, inside your home folder."))
            if is_repo(folder):
                return self.refuse(_("This folder is a git repository: you cannot clone a repository inside another one."))
            job = _CLONES.get(folder)
            if job and job["state"] == "running":
                return self.redirect("/projets/depots?dossier=" + urllib.parse.quote(folder))
            allowed = {r["name"] for r in github_repos()[0]}
            names = [n for n in (form.get("depot") or []) if REPO_NAME.match(n) and n in allowed][:30]
            if not names:
                return self.refuse(_("Tick at least one repository from the list."))
            clone_repos(folder, names)
            time.sleep(1)
            return self.redirect("/projets/depots?dossier=" + urllib.parse.quote(folder))

        if path == "/projets/depot-neuf":
            return self.post_new_repo(form)

        if path == "/projets/nouveau":
            folder = safe_dir((form.get("dossier") or [""])[0])
            name = (form.get("nom") or [""])[0].strip()
            tests = " ".join((form.get("tests") or [""])[0].split())
            settings, why = settings_from_form(form)
            if settings is None:
                return self.refuse(why)
            if not folder:
                return self.refuse(_("This folder does not exist, or is not inside your home folder."))
            view = folder_view(folder)
            if not view["kind"]:
                return self.refuse(_("This folder is neither a git repository nor a folder that holds repositories."))
            if not PROJECT_NAME.match(name):
                return self.refuse(_("Invalid project name: letters, digits, dot, hyphen and underscore, 40 characters at most."))
            ok, lines = install_project(folder, name, tests, settings)
            _VIEWS.pop(folder, None)
            view = folder_view(folder)
            view["installed"] = {root: slug for slug, root in project_roots().items()}.get(folder) if ok else None
            return self.reply(200, ui.new_project(view, TOKEN, global_info(), (ok, lines), settings=settings,
                                                  default_prompt=_(WORKFLOW_PROMPT)))  # i18n-ok : WORKFLOW_PROMPT vient de N_()

        if settings_route:
            slug = settings_route.group(1)
            root, coord = project_roots().get(slug), dict(projects()).get(slug)
            if not root or not coord:
                return self.refuse(_("Unknown project."))
            action = (form.get("action") or [""])[0]
            if action in ("connecteurs", "connecteurs-relire"):
                try:
                    if action == "connecteurs-relire":
                        if read_connectors(root) is None:
                            return self.refuse(_("Claude Code did not give the list of connectors. Try again in a moment."))
                    else:
                        rows, _age = connectors_all()
                        if rows is None:
                            return self.refuse(_("The list of connectors is not known yet: reread it first."))
                        save_connectors(root, form.get("garder") or [], rows)
                except OSError as exc:
                    return self.refuse(_("The connectors could not be saved: %s") % exc)
                return self.redirect("/p/%s/reglages?ok=%s#connecteurs" % (slug, "relu" if action.endswith("relire") else "connecteurs"))
            settings, why = settings_from_form(form)
            if settings is None:
                return self.refuse(why)
            try:
                save_settings(root, coord, settings)
            except OSError as exc:
                return self.refuse(_("The settings could not be written: %s") % exc)
            return self.reply(200, ui.settings(slug, project_settings(root, coord), project_mode(root), TOKEN,
                                               global_info(), saved=True, coordinator=coordinator_state(root, coord),
                                               default_prompt=_(WORKFLOW_PROMPT), connectors=connectors_view(root)))  # i18n-ok : WORKFLOW_PROMPT vient de N_()

        if again_route:
            slug = again_route.group(1)
            root, coord = project_roots().get(slug), dict(projects()).get(slug)
            if not root or not coord:
                return self.refuse(_("Unknown project."))
            state = coordinator_state(root, coord)
            if not state["exists"]:
                return self.refuse(_("There is no background coordinator to restart."))
            if state["busy"]:
                return self.refuse(_("The coordinator is working: restart it once it has finished its turn, so you do not cut it off."))
            if not os.path.isfile(os.path.join(root, "coord", "child-opts.sh")):
                return self.refuse(_("This project must be updated first: run install-coordinator.sh again in its folder."))
            ok, why = relaunch_coordinator(root)
            if not ok:
                return self.refuse(why)
            return self.redirect("/p/%s/coordinateur" % slug)

        if trust_route:
            step = trust_route.group(1)
            back = safe_dir((form.get("retour") or [""])[0]) or HOME
            where = "/confiance?dossier=" + urllib.parse.quote(back)
            with _TRUST_LOCK:
                flow = _TRUST["flow"]
                if step == "demarrer":
                    folder = safe_dir((form.get("dossier") or [""])[0])
                    if not folder or folder == HOME:
                        return self.refuse(_("This folder does not exist, or is not inside your home folder."))
                    if folder not in {r["path"] for r in folder_view(back)["repos"]}:
                        return self.refuse(_("This folder is not a repository of this project."))
                    if flow is not None and flow.state in ("starting", "asking", "accepting"):
                        flow.cancel()
                    flow = TrustFlow(folder)
                    _TRUST["flow"] = flow
            if flow is None:
                return self.redirect(where)
            if step == "demarrer":
                flow.wait(("asking", "done", "failed", "declined"), 30)
            elif step == "accepter":
                if (form.get("dossier") or [""])[0] != flow.folder:
                    return self.refuse(_("This dialog is no longer the one for this folder: start again."))
                flow.accept()
            else:
                flow.cancel()
            _VIEWS.clear()
            return self.redirect(where)

        if act_route:
            slug, what = act_route.group(1), act_route.group(2)
            root, coord = project_roots().get(slug), dict(projects()).get(slug)
            if not root or not coord:
                return self.refuse(_("Unknown project."))
            one = lambda name: (form.get(name) or [""])[0]
            who = one("qui")
            if who and not (who == "coordinateur" or SLUG.match(who)):
                return self.refuse(_("Unknown recipient."))
            there = "/p/%s/%s" % (slug, "" if not who else ("coordinateur" if who == "coordinateur" else "c/" + who))
            if what == "geste":  # annuler, réessayer ou interrompre un message que tu as envoyé ; la page attend du JSON
                if not who:
                    ok, why, text = False, _("Unknown recipient."), ""
                else:
                    ok, why, text = cancel_message(slug, root, coord, who, one("id"), one("geste"))
                return self.reply(200 if ok else 409, json.dumps({"ok": ok, "message": why, "text": text}, ensure_ascii=False),
                                  "application/json; charset=utf-8")
            if what == "recherche":  # i18n-ok : route (valeur de what)
                action = one("action")
                if action == "ollama":
                    note = (_("Ollama is opening. Search by meaning comes back within a minute, and the missing vectors are "
                              "computed at the next update.") if ollama_start() else
                            _("Ollama is a service of this system: start it in a terminal with: %s") % OLLAMA_ENABLE
                            if ollama_unit() else _("Ollama could not be opened: open it by hand."))
                elif action == "modele":  # i18n-ok : valeur d'action envoyée par la page
                    model = (kb_cached(coord) or {}).get("model") or "bge-m3"
                    note = (_("Downloading the model %s (about 1 GB). Search by meaning starts once it is there.") % model
                            if ollama_pull(model) else _("The download could not start: run ollama pull %s in a terminal.") % model)
                elif action == "maj":  # i18n-ok : valeur d'action envoyée par la page
                    kb_update(root, coord)
                    note = _("Update started: the files are read again and the missing vectors computed, in the background.")
                elif action == "reconstruire":  # i18n-ok : valeur d'action envoyée par la page
                    ok, note = kb_rebuild(root, coord)
                    if not ok:
                        return self.refuse(note)
                elif action == "verifier":  # i18n-ok : valeur d'action envoyée par la page
                    kb_health(root, coord, fresh=True)
                    note = _("Search state checked again.")
                elif action == "auto":
                    on = one("valeur") == "on"  # i18n-ok : valeur de formulaire
                    save_rag_settings(auto_ollama=on)
                    note = (_("The front opens Ollama again by itself when it stops responding.") if on
                            else _("The front no longer opens Ollama by itself."))
                else:
                    return self.refuse(_("Invalid request."))
                return self.reply(200, context_page(slug, coord, note))
            if what == "tri":  # i18n-ok : route (valeur de what)
                ids = set(form.get("g") or [])
                if not ids:
                    return self.refuse(_("Nothing selected: tick what goes to the trash."))
                try:
                    count, size, trash = tri_apply(coord, ids, busy_children(coord))
                except OSError as exc:
                    return self.refuse(_("The sorting failed: %s") % exc)
                if not count:
                    return self.reply(200, context_page(slug, coord, _("Nothing was moved: these files changed in the meantime.")))
                kb_update(root, coord)
                return self.reply(200, context_page(slug, coord, _("%s (%s) moved to the project trash, on the computer: %s. Nothing is deleted.")
                                                    % (i18n.form(count, "%d file", "%d files") % count, ui.size_text(size), short_path(trash))))
            if what == "consolider":  # i18n-ok : route (valeur de what)
                if consolidate_asked(slug) is not None:
                    return self.redirect("/p/%s/contexte" % slug)
                text = consolidate_request(coord, consolidate_info(coord))
                act = activity_of(coordinator_session(root, force=True))
                if act == "terminal":
                    return self.refuse(STATUS_TEXT["terminal"])
                ok, why = start_with(root, coord, text) if act == "none" else say(root, coord, "coordinateur", text)
                if not ok:
                    return self.refuse(why)
                CONSOLIDATE_ASKED[slug] = time.time()
                return self.reply(200, context_page(slug, coord, _("Consolidation asked of the coordinator: it works on it in its "
                                                                   "thread, in several turns if needed.")))
            if what == "pause":
                script = "resume.sh" if one("action") == "reprendre" else "pause.sh"
                rc, out = run_script(["bash", os.path.join(root, "coord", script)], root, timeout=180)
                sessions(force=True)
                if rc != 0:
                    return self.refuse(_("The command failed: %s") % " ".join(scrub(out).split())[-300:])
                _ACTED[slug] = (time.time(), "reprise" if one("action") == "reprendre" else "pause", ())
                return self.redirect("/p/%s/" % slug)
            if what == "relancer":
                if os.path.exists(os.path.join(coord, "PAUSED")):
                    return self.refuse(_("The project is paused: lift the pause before resuming the children."))
                names, failures = relaunch_children(slug, root, coord, read_json(os.path.join(coord, "overview.json")) or {})
                if failures and not names:
                    return self.refuse(_("No child could be resumed. %s") % " ".join(failures))
                time.sleep(2)
                return self.redirect("/p/%s/" % slug)
            if what == "session":
                if not who:
                    return self.refuse(_("Unknown recipient."))
                if one("action") == "supprimer":
                    if who == "coordinateur":
                        return self.refuse(_("The coordinator cannot be deleted: stop it, or remove the project."))
                    ok, why = delete_child(root, coord, who)
                    if not ok:
                        return self.refuse(why)
                    return self.reply(200, ui.message(_("Child deleted"), why, global_info(), back="/p/%s/" % slug,
                                                      back_label=_("Back to project %s") % slug))
                if one("action") == "arreter":
                    ok, why = stop_by_hand(root, coord, who)
                    if not ok:
                        return self.refuse(why)
                elif who == "coordinateur":
                    ok, why = resume_coordinator(root, coord)
                    if not ok:
                        return self.refuse(why)
                elif os.path.exists(os.path.join(coord, "PAUSED")):
                    return self.refuse(_("The project is paused: lift the pause before resuming a child."))
                elif os.path.exists(os.path.join(coord, "children", who, "PAUSED")):
                    ok, why = resume_paused(root, coord, who)  # en pause : un message le relance, pas un réveil
                    if not ok:
                        return self.refuse(why)
                else:
                    ok, why = resume_child(root, coord, who)
                    if not ok:
                        return self.refuse(why)
                return self.redirect(there)
            if what == "autorisation":
                sid, ask = one("session"), one("demande")
                behavior = {"autoriser": "allow", "refuser": "deny"}.get(one("reponse"))
                if not (SESSION_ID.match(sid) and ASK_ID.match(ask) and behavior):
                    return self.refuse(_("Invalid request."))
                if not answer_ask(slug, sid, ask, behavior, one("message").strip()):
                    return self.refuse(_("This request no longer waits for an answer: it expired or was already handled."))
                return self.redirect(there)
            if what == "programme":
                action, tid = one("action"), one("id")

                def number(name, default):
                    return int(one(name)) if one(name).isdigit() else default
                try:
                    if action == "ajouter":  # i18n-ok : valeur d'action envoyée par la page
                        kind = {"jour": "day", "semaine": "week", "heures": "hours"}.get(one("frequence"))
                        at = planning.parse_clock(one("heure") or "8:00")
                        if kind is None or at is None:
                            return self.refuse(_("Invalid frequency or time."))
                        task = planning.make(kind, one("texte").replace("\r\n", "\n"), at[0], at[1],
                                             number("jour", 0), number("intervalle", 6))
                        planning.add(coord, task)
                        note = _("Scheduled task: %s.") % planning.describe(task)
                    elif action in ("suspendre", "reprendre"):
                        if planning.update(coord, tid, active=(action == "reprendre")) is None:
                            return self.refuse(_("This task no longer exists."))
                        note = _("Task resumed.") if action == "reprendre" else _("Task paused.")
                    elif action == "supprimer":
                        if not planning.remove(coord, tid):
                            return self.refuse(_("This task no longer exists."))
                        note = _("Task deleted.")
                    elif action == "lancer":  # i18n-ok : valeur d'action envoyée par la page
                        task = next((t for t in planning.load(coord) if t["id"] == tid), None)
                        if task is None:
                            return self.refuse(_("This task no longer exists."))
                        result = run_task(root, coord, task)
                        planning.update(coord, tid, last=time.time(), last_result=result)
                        note = result[:1].upper() + result[1:] + "."
                    else:
                        return self.refuse(_("Invalid request."))
                except ValueError as exc:
                    return self.refuse(str(exc))
                return self.reply(200, schedule_page(slug, coord, note))
            if what == "vue":
                target = view_path(coord)
                if activity_of(coordinator_session(root, force=True)) == "terminal":
                    return self.refuse(STATUS_TEXT["terminal"])
                made = False
                if one("action") == "actualiser" and os.path.isfile(target):
                    text = _("Update the project's custom view with the current state: each task that changed (coord/view.sh set …), and your free part of the page %s if it is no longer right.") % target
                else:
                    wish = one("texte").strip()[:2000] or _(VIEW_WISH)  # i18n-ok : VIEW_WISH vient de N_()
                    try:
                        made = customview.init(coord, _("Progress of %s") % slug)
                    except OSError as exc:
                        return self.refuse(_("The page could not be created: %s") % exc)
                    text = (_("Custom view of the project. My request: %s\nThe page is %s, which I just created from the template. Follow the \"Custom view\" section of your instructions: record each task of the project, done, in progress or to do, with coord/view.sh set, write your free part of the page, then keep everything up to date at each change that matters.")
                            if made else
                            _("Custom view of the project. My request: %s\nThe page is %s. Follow the \"Custom view\" section of your instructions: record each task of the project, done, in progress or to do, with coord/view.sh set, write your free part of the page, then keep everything up to date at each change that matters.")
                            ) % (wish, target)
                ok, why = to_coordinator(root, coord, text)
                if not ok:
                    if made:  # personne pour la remplir : pas de page vide laissée derrière
                        try:
                            os.remove(target)
                        except OSError:
                            pass
                    return self.refuse(why)
                return self.reply(200, view_page(slug, root, coord, why), extra=FRAME_POLICY)
            if what == "consignes":
                text = one("texte").replace("\r\n", "\n").replace("\r", "\n")
                if len(text) > TEXT_MAX:
                    return self.refuse(_("Text too long: %d characters at most.") % TEXT_MAX)
                try:
                    write_text(instructions_path(coord), text)
                except OSError as exc:
                    return self.refuse(_("The instructions could not be written: %s") % exc)
                return self.reply(200, ui.instructions(slug, read_text(instructions_path(coord)), TOKEN, global_info(), True))
            if what == "memoire":
                # Importer des fichiers de mémoire : envoyés d'ici, ou pris dans un dossier de ce Mac.
                items = [(fn, data) for fn, data in files if data]
                if not items and one("chemin").strip():
                    folder = safe_dir(one("chemin").strip())
                    if not folder:
                        return self.refuse(_("This folder does not exist, or is not inside your home folder."))
                    for fn in sorted(os.listdir(folder))[:2000]:
                        full = os.path.join(folder, fn)
                        if fn.lower().endswith((".md", ".txt")) and os.path.isfile(full) and os.path.getsize(full) <= 2 * 1024 * 1024:
                            with open(full, "rb") as fh:
                                items.append((fn, fh.read()))
                if not items:
                    return self.refuse(_("No memory file received: pick .md files, or give a folder that contains some."))
                try:
                    report = import_memory(coord, items, one("remplacer") == "on")
                except OSError as exc:
                    return self.refuse(_("The import failed: %s") % exc)
                return self.reply(200, ui.memory_import(slug, TOKEN, global_info(), report))
            if what == "fichier":  # i18n-ok : route (valeur de what)
                zone, rel = one("z"), one("f")
                full = resolve(coord, zone, rel)
                action = one("action")
                whole_folder = action == "retirer" and bool(rel.strip("/")) and zone in ("fichiers", "artefacts")
                whole_memory = action in ("demander", "forme") and zone == "memoire"  # une demande peut porter sur toute la mémoire
                if full is None or not (os.path.isfile(full) or ((whole_folder or whole_memory) and os.path.isdir(full))):
                    return self.refuse(_("This file no longer exists."))
                try:
                    if action == "retirer" and not zone.startswith("lie-"):
                        to_trash(coord, full)
                        launch(["bash", os.path.join(root, "coord", "kb.sh"), "index"], root)
                        return self.reply(200, context_page(slug, coord, _("%s removed. It stays in the project trash, on the computer.") % os.path.basename(full)))
                    if action == "enregistrer" and zone == "memoire":
                        text = one("texte").replace("\r\n", "\n").replace("\r", "\n")
                        if len(text) > VIEW_MAX:
                            return self.refuse(_("Text too long: %d characters at most.") % VIEW_MAX)
                        write_text(full, text)
                        memfile.touched(coord, full)  # sa date et sa ligne d'index suivent ; la page dit ce qui s'écarte de la forme
                        return self.reply(200, file_page(slug, root, coord, zone, rel, _("File saved.")))
                    if action == "forme" and zone == "memoire":
                        # Remise en forme par le coordinateur : d'un fichier, ou de tous ceux qui s'écartent de la forme.
                        one_file = os.path.isfile(full)
                        back = ("/p/%s/fichier?z=memoire&f=%s" % (slug, urllib.parse.quote(rel))) if one_file else "/p/%s/contexte" % slug  # i18n-ok : route
                        memfile.fill_dates(coord)
                        todo = {n: d["forme"] for n, d in memfile.overview(coord).items()
                                if d["forme"] and (not one_file or n == os.path.basename(full))}
                        if not todo or form_asked(slug, os.path.basename(full) if one_file else "*") is not None:
                            return self.redirect(back)  # déjà en règle, ou déjà demandé : la page le dit
                        text = form_request(coord, todo)
                        act = activity_of(coordinator_session(root, force=True))
                        if act == "terminal":
                            return self.refuse(STATUS_TEXT["terminal"])
                        ok, why = start_with(root, coord, text) if act == "none" else say(root, coord, "coordinateur", text)
                        if not ok:
                            return self.refuse(why)
                        FORM_ASKED[(slug, os.path.basename(full) if one_file else "*")] = time.time()
                        return self.redirect(back)
                    if action == "demander" and zone == "memoire":
                        wish = one("texte").strip()
                        if not wish:
                            return self.refuse(_("The request is empty."))
                        text = (_("Request about the project memory, in the file %s: %s\nChange only the memory (and its MEMORY.md index if it must follow), then confirm in one line what you changed.")
                                if os.path.isfile(full) else
                                _("Request about the project memory, in the folder %s: %s\nChange only the memory (and its MEMORY.md index if it must follow), then confirm in one line what you changed.")) % (full, wish)
                        act = activity_of(coordinator_session(root, force=True))
                        if act == "terminal":
                            return self.refuse(STATUS_TEXT["terminal"])
                        if act == "none":
                            # Pas de coordinateur : on le démarre, avec la demande pour première consigne.
                            ok, why = start_with(root, coord, text)
                            done = _("Coordinator started with your request. Its answer arrives in its thread.")
                        else:
                            ok, why = say(root, coord, "coordinateur", text)
                            done = (_("It is working: your request will go out as soon as it has finished its turn.") if went_to_queue(why)
                                    else _("Request handed to the coordinator. Its answer arrives in its thread."))
                        if not ok:
                            return self.refuse(why)
                        return self.reply(200, file_page(slug, root, coord, zone, rel, done))
                except OSError as exc:
                    return self.refuse(_("The operation failed: %s") % exc)
                return self.refuse(_("Invalid request."))
            # fichiers : dépôt (dans un dossier si on en vient), note, nouveau dossier, dossier lié ou délié
            note, into = "", one("dans").strip("/")  # i18n-ok : nom de champ de formulaire
            if into and (resolve(coord, "fichiers", into) is None or not os.path.isdir(resolve(coord, "fichiers", into))):
                return self.refuse(_("This folder no longer exists."))
            try:
                if files:
                    added = [n for n in (add_knowledge(coord, fn, data, into) for fn, data in files if data) if n]
                    note = (i18n.form(len(added), "%d document added.", "%d documents added.") % len(added)
                            if added else _("No document received."))
                elif one("action") == "note":
                    title, text = one("titre").strip(), one("texte").replace("\r\n", "\n").strip()
                    if not text:
                        return self.refuse(_("The note is empty."))
                    if len(text) > TEXT_MAX:
                        return self.refuse(_("Text too long: %d characters at most.") % TEXT_MAX)
                    name = add_knowledge(coord, (safe_name(title.replace("/", "-")) or "note") + ".md",
                                         (("# %s\n\n" % title if title else "") + text + "\n").encode("utf-8"), into)
                    note = _("Note added: %s.") % name
                elif one("action") == "dossier":
                    name = safe_name(one("nom").replace("/", "-"))
                    if not name:
                        return self.refuse(_("Give the folder a name."))
                    os.makedirs(os.path.join(coord, "knowledge", *([x for x in into.split("/") if x] + [name])), exist_ok=True)
                    note = _("Folder created: %s.") % name
                elif one("action") == "lier":
                    folder = safe_dir(one("chemin").strip())
                    if not folder or folder == HOME:
                        return self.refuse(_("This folder does not exist, or is not inside your home folder."))
                    linked = linked_sources(coord)
                    if folder not in linked:
                        set_linked_sources(coord, linked + [folder])
                    note = _("Folder linked: %s. It is read in place, nothing is copied.") % short_path(folder)
                elif one("action") == "delier":
                    linked = linked_sources(coord)
                    keep = [x for x in linked if x != one("chemin")]
                    if len(keep) == len(linked):
                        return self.refuse(_("This folder is not linked to this project."))
                    set_linked_sources(coord, keep)
                    note = _("Folder unlinked. Its files are untouched.")
                else:
                    return self.refuse(_("Invalid request."))
            except OSError as exc:
                return self.refuse(_("The operation failed: %s") % exc)
            launch(["bash", os.path.join(root, "coord", "kb.sh"), "index"], root)  # l'index suit, sans tokens
            if into:
                return self.reply(200, file_page(slug, root, coord, "fichiers", into, note))
            return self.reply(200, context_page(slug, coord, note))

        if start_route or watch_route:
            slug = (start_route or watch_route).group(1)
            root = project_roots().get(slug)
            if not root:
                return self.refuse(_("Unknown project."))
            if watch_route:
                run_script(["bash", os.path.join(root, "coord", "watch.sh"), "start"], root, timeout=120)
                time.sleep(2)
                return self.redirect("/p/%s/" % slug)
            ok, why = start_coordinator(root, (form.get("texte") or [""])[0].strip())
            if not ok:
                return self.refuse(why)
            return self.redirect("/p/%s/coordinateur" % slug)

        if path == "/dicter":
            audio = next((data for _name, data in files if data), b"")
            if not audio or len(audio) > DICT_MAX:
                ok, text = False, _("Recording empty or too long.")
            else:
                ok, text = transcribe(audio, files[0][0])
            return self.reply(200 if ok else 409, json.dumps({"ok": ok, "text" if ok else "message": text}, ensure_ascii=False),
                              "application/json; charset=utf-8")

        if say_route:
            slug = say_route.group(1)
            root, coord = project_roots().get(slug), dict(projects()).get(slug)
            who = (form.get("qui") or [""])[0]
            text = (form.get("texte") or [""])[0].strip()
            wants_json = "application/json" in (self.headers.get("Accept") or "")
            sent = [(name, data) for name, data in files if data]
            sent_id = ""
            if not root or not coord or not (who == "coordinateur" or SLUG.match(who)):
                ok, why = False, _("Unknown project or recipient.")
            elif not text and not sent:
                ok, why = False, _("The message is empty.")
            elif command_word(text) in COMMANDS_REFUSED:
                ok, why = False, COMMANDS_REFUSED[command_word(text)]
            elif command_word(text) and sent:
                ok, why = False, _("A \"/\" command goes without an attachment: the file list would become its arguments. Send the files in a separate message.")
            else:
                try:
                    paths, refused = keep_attachments(coord, who, sent)
                except OSError as exc:
                    paths, refused = [], [_("The attachments could not be stored: %s") % exc]
                if sent and not paths:
                    ok, why = False, " ".join(refused) or _("The attachments could not be stored.")
                else:
                    # Le message entre dans la file de son destinataire et la page a sa réponse aussitôt : la remise à
                    # la session, qui prend des secondes, se fait à part. L'identifiant choisi par la page évite qu'un
                    # envoi répété après une coupure du réseau ne parte deux fois.
                    full = with_attachments(text, paths)
                    ok, why, sent_id = post_message(root, coord, who, full, typed=text, files=paths,
                                                    send_id=(form.get("envoi") or [""])[0])
                    if ok and refused:
                        why += " " + " ".join(refused)
            if wants_json:
                return self.reply(200 if ok else 409, json.dumps({"ok": ok, "message": why, "id": sent_id}, ensure_ascii=False),
                                  "application/json; charset=utf-8")
            if not ok:
                return self.refuse(why)
            return self.redirect("/p/%s/%s" % (slug, "coordinateur" if who == "coordinateur" else "c/" + who))

        if mode_route:
            slug = mode_route.group(1)
            root = project_roots().get(slug)
            mode = (form.get("mode") or [""])[0]
            if not root or mode not in ui.MODES:
                return self.refuse(_("Unknown project or mode."))
            if mode == "bypassPermissions" and (form.get("confirm") or [""])[0] != "oui":
                return self.refuse(_("This mode removes every safeguard: tick the confirmation box to turn it on."))
            if mode == "bypassPermissions" and is_root():
                return self.refuse(_(ui.ROOT_NO_BYPASS))  # i18n-ok : ROOT_NO_BYPASS vient de N_()
            cmd = ["bash", os.path.join(root, "coord", "set-mode.sh"), mode]
            if (form.get("working") or [""])[0] == "oui":
                cmd.append("--relaunch-working")
            rc, out, err = acc.run(cmd, timeout=300, cwd=root)
            lines = [ln.strip() for ln in scrub(out + "\n" + err).splitlines() if ln.strip()]
            return self.reply(200, ui.mode(slug, project_mode(root), TOKEN, global_info(), (rc == 0, lines)))

        if path == "/switch":
            number = (form.get("account") or [""])[0]
            rows = accounts(force=True).get("accounts") or []
            target = next((a for a in rows if str(a.get("number")) == number), None)
            if target is None or target.get("active"):
                return self.refuse(_("This account does not exist or is already the active account."))
            asked = time.time()
            _NOTICE["text"] = ""  # une annonce plus ancienne (« compte ajouté, le compte actif n'a pas changé ») ne vaut plus
            proc = subprocess.Popen([sys.executable, ACCOUNTS, "switch", str(int(target["number"]))],
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    start_new_session=True)
            threading.Thread(target=proc.wait, daemon=True).start()
            # La bascule écrit « en cours » dès qu'elle démarre : on l'attend (quatre secondes au plus), pour que
            # l'accueil le montre aussitôt au lieu d'une page où rien ne semble avoir bougé.
            for __ in range(40):
                time.sleep(0.1)
                if switch_state()[1] >= asked or proc.poll() is not None:
                    break
            return self.redirect("/")

        cswap = acc.find_cswap()
        if not cswap:
            return self.refuse(_("claude-swap is not installed on this computer."))

        if path == "/accounts/add-current":
            rc, out, err = acc.run([cswap, "add"], timeout=90)
            forget_accounts()
            lines = [ln.strip() for ln in scrub(out + "\n" + err).splitlines() if ln.strip()]
            if rc == 0:
                notice("ok", _("Signed-in account saved. %s") % (lines[-1][:200] if lines else ""))
            else:
                notice("bad", _("Saving failed. claude-swap said: %s") % (" ".join(lines[-2:])[:400] or _("no details")))
            return self.redirect("/")

        target, label = None, ""
        wanted = (form.get("compte") or [""])[0] if path == "/accounts/login/start" else ""  # i18n-ok : nom de champ de formulaire
        if wanted:  # reconnecter un compte déjà enregistré, désigné par son numéro
            row = next((a for a in accounts(force=True).get("accounts") or [] if str(a.get("number")) == wanted), None)
            if row is None:
                return self.refuse(_("This account is not registered."))
            target, label = int(row["number"]), str(row.get("label") or "")
        with _LOGIN_LOCK:
            flow = _LOGIN["flow"]
            if path == "/accounts/login/start":
                alias = (form.get("alias") or [""])[0].strip()
                if alias and not ALIAS.match(alias):
                    return self.refuse(_("Invalid short name: letters, digits, dot, hyphen and underscore, 30 characters at most."))
                if flow is not None and flow.state in ("starting", "waiting_code", "finishing"):
                    return self.redirect("/accounts/login")
                flow = LoginFlow(cswap, "" if target else alias, target, label)
                _LOGIN["flow"] = flow
            elif flow is None:
                return self.redirect("/accounts/login")
        if path == "/accounts/login/start":
            flow.wait(("waiting_code", "failed", "done", "cancelled"), 20)
        elif path == "/accounts/login/code":
            code = "".join((form.get("code") or [""])[0].split())
            if flow.state != "waiting_code":
                return self.redirect("/accounts/login")
            if not CODE.match(code):
                return self.refuse(_("This does not look like a sign-in code: copy it in full from the Claude page."))
            flow.submit(code)
            flow.wait(("done", "failed", "cancelled"), 45)
        elif path == "/accounts/login/cancel":
            flow.cancel()
        return self.redirect("/accounts/login")

    def do_GET(self):
        path = self.path.split("?", 1)[0].split("#", 1)[0]
        if path == "/":
            asked = (urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get("q") or [""])[0]
            return self.reply(200, index_page(self.may_act() and self.host_ok(), " ".join(asked.split())[:80]))
        if path == "/healthz":
            return self.reply(200, "ok\n", "text/plain; charset=utf-8")
        if path == "/attente":  # ce qui t'attend, relu par chaque page ouverte : rien de plus que ce qu'elle montre déjà ; i18n-ok : adresse
            return self.reply(200, json.dumps(ui.waiting_marks(global_info()), ensure_ascii=False), "application/json; charset=utf-8")
        if path == "/statistiques":  # en lecture seule, comme la page d'un projet : seul le coût du coordinateur est réservé
            saved = (urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get("seuil") or [""])[0]
            return self.reply(200, stats_global_page(self.may_act() and self.host_ok(), stats_period(self.path),
                                                     saved if saved in ("fixe", "auto") else ""))
        if path in ("/manifest.webmanifest", "/sw.js") or re.match(r"^/icone(-[0-9a-f]{8})?\.png$", path):
            return self.reply_static(path)
        asset = re.match(r"^/assets/([0-9a-f]{12})/([a-z.]{1,20})$", path)
        if asset and asset.group(2) in ui.ASSETS:
            ctype, text = ui.ASSETS[asset.group(2)]
            return self.reply_asset(ctype, text, asset.group(1) == ui.ASSET_TAG)
        if path == "/whoami":
            proxied, login = self.identity()
            owner = str((read_json(IDENTITY) or {}).get("owner") or "")
            return self.reply(200, _("via Tailscale: %s\nTailscale user: %s\nexpected owner: %s\naccount switching allowed: %s\n")
                              % (_("yes") if proxied else _("no"), login or "-", owner or "-",
                                 _("yes") if (self.may_act() and self.host_ok()) else _("no")),
                              "text/plain; charset=utf-8")
        if path in ("/accounts/add", "/accounts/login"):
            if not (self.may_act() and self.host_ok()):
                return self.refuse(_("Adding an account is reserved for this computer and your Tailscale user."))
            if not acc.find_cswap():
                return self.redirect("/")
            if path == "/accounts/add":
                return self.reply(200, ui.add_account(TOKEN, global_info()))
            return self.reply(200, login_page(_LOGIN["flow"]))
        if path == "/projets/depots":
            if not (self.may_act() and self.host_ok()):
                return self.refuse(_("Choosing repositories is reserved for this computer and your Tailscale user."))
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            folder = safe_dir((query.get("dossier") or [""])[0])
            if not folder or folder == HOME:
                return self.refuse(_("First pick a folder for the project, inside your home folder."))
            if (query.get("rafraichir") or [""])[0]:
                github_repos(force=True)
            return self.reply(200, repos_page(folder, (query.get("q") or [""])[0][:80]))
        if path == "/projets/depot-neuf":
            if not (self.may_act() and self.host_ok()):
                return self.refuse(_("Creating a repository is reserved for this computer and your Tailscale user."))
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            folder = safe_dir((query.get("dossier") or [""])[0])
            if not folder or folder == HOME:
                return self.refuse(_("First pick a folder for the project, inside your home folder."))
            if (query.get("rafraichir") or [""])[0]:
                github_info(force=True)
            return self.reply(200, new_repo_page(folder))
        if path == "/projets/nouveau":
            if not (self.may_act() and self.host_ok()):
                return self.refuse(_("Adding a project is reserved for this computer and your Tailscale user."))
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            folder = safe_dir((query.get("dossier") or [""])[0])
            if not folder:
                return self.refuse(_("This folder does not exist, or is not inside your home folder."))
            known = {root: slug for slug, root in project_roots().items()}
            coord = dict(projects()).get(known.get(folder, ""))
            settings = project_settings(folder, coord) if coord else default_settings()
            return self.reply(200, ui.new_project(folder_view(folder), TOKEN, global_info(), settings=settings,
                                                  default_prompt=_(WORKFLOW_PROMPT)))  # i18n-ok : WORKFLOW_PROMPT vient de N_()
        if path == "/switch":
            if not (self.may_act() and self.host_ok()):
                return self.refuse(_("Switching account is reserved for this computer and your Tailscale user."))
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            number = (query.get("account") or [""])[0]
            target = next((a for a in accounts().get("accounts") or [] if str(a.get("number")) == number), None)
            if target is None or target.get("active"):
                return self.redirect("/")
            return self.reply(200, ui.confirm_switch(target, [s for s, __ in projects()], TOKEN, global_info(), switch_warning(target)))
        if path == "/comptes/auto":
            can_act = self.may_act() and self.host_ok()
            said = {}
            if can_act:
                said = dict(_AUTO_NOTE) if time.time() - _AUTO_NOTE["t"] < 20 else {}
                _AUTO_NOTE["t"] = 0.0  # le résultat du dernier envoi ne s'affiche qu'une fois, et qu'à toi
            return self.reply(200, ui.autoswitch(autoswitch_info(True), TOKEN if can_act else "", global_info(), can_act,
                                                 said.get("note", ""), said.get("error", ""), error_title=said.get("title", ""), error_kind=said.get("kind") or "bad"))
        if path in ("/notifications", "/accounts/remove", "/accounts/rename") or re.match(r"^/p/[A-Za-z0-9._-]+/(supprimer|c/[A-Za-z0-9._-]+/supprimer)$", path):
            if not (self.may_act() and self.host_ok()):
                return self.refuse(_("This page is reserved for this computer and your Tailscale user."))
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            if path == "/notifications":
                said = dict(_NOTIFY_NOTE) if time.time() - _NOTIFY_NOTE["t"] < 20 else {}
                _NOTIFY_NOTE["t"] = 0.0  # le résultat de la dernière action ne s'affiche qu'une fois
                return self.reply(200, ui.notifications(notify_config(), TOKEN, global_info(), said.get("note", ""),
                                                        said.get("error", ""), push_info(), IMESSAGE))
            if path == "/accounts/rename":
                number = (query.get("n") or [""])[0]
                target = next((a for a in accounts().get("accounts") or [] if str(a.get("number")) == number), None)
                if target is None:
                    return self.redirect("/")
                return self.reply(200, ui.rename_account(target, TOKEN, global_info()))
            if path == "/accounts/remove":
                number = (query.get("n") or [""])[0]
                target = next((a for a in accounts().get("accounts") or [] if str(a.get("number")) == number), None)
                if target is None or target.get("active"):
                    return self.redirect("/")
                return self.reply(200, ui.confirm(
                    _("Remove an account"), _("Remove account %s?") % (target.get("label") or number),
                    _("claude-swap forgets this account: its saved sign-in is erased from this computer, and it no longer takes part in account switching. The account itself is untouched; you can add it again by signing in to it."),
                    "/accounts/remove", (("n", number),), _("Remove this account"), TOKEN, global_info(), back="/"))
            slug = path.split("/")[2]
            found = registry_line(slug)
            if found is None:
                return self.redirect("/")
            if path.endswith("/supprimer") and "/c/" in path:
                name = path.split("/")[4]
                return self.reply(200, ui.confirm(
                    _("Delete a child"), _("Delete the child %s?") % name,
                    _("Its session and its working folder are deleted. Claude Code refuses by itself if some work is uncommitted or unpushed. Its PR, if there is one, is untouched. Its tracking folder (task, memory) goes to the project trash, on the computer."),
                    "/p/%s/session" % slug, (("qui", name), ("action", "supprimer")), _("Delete this child"), TOKEN,
                    global_info(), back="/p/%s/c/%s" % (slug, name)))
            coord = found[0]
            box = _('<label class="coche"><input type="checkbox" name="dossier"> Also move its coordination folder to the dashboard trash (instructions, memory, knowledge, view)</label>')
            return self.reply(200, ui.confirm(
                _("Remove a project"), _("Remove the project %s from the dashboard?") % slug,
                _("Its coordinator, its children and its supervisor are stopped, and it leaves the list. Its scheduled tasks no longer run. The project folder and its repositories are untouched. Its coordination folder stays in place (%s), unless you tick the box: you can then add it back later as it was.")
                % html.escape(short_path(coord) if coord else _("not found")),
                "/p/%s/supprimer" % slug, (), _("Remove this project"), TOKEN, global_info(), back="/p/%s/reglages" % slug,
                extra_html=box, raw=True))
        seen_route = re.match(r"^/p/([A-Za-z0-9._-]+)/joint$", path)
        if seen_route:
            coord = dict(projects()).get(seen_route.group(1))
            rel = (urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get("f") or [""])[0]
            if not coord or not (self.may_act() and self.host_ok()):
                return self.missing()
            return self.reply_attachment(coord, rel)
        cmd_route = re.match(r"^/p/([A-Za-z0-9._-]+)/commandes$", path)
        if cmd_route:
            # Les commandes « / » de la session à qui on écrit, pour le champ de saisie (voir session_commands).
            # Elle lance Claude Code : réservée à la page elle-même, pas à une image ou un lien d'un autre site.
            if not (self.may_act() and self.host_ok()) or (self.headers.get("Sec-Fetch-Site") or "same-origin") not in (
                    "same-origin", "none"):
                return self.reply(403, json.dumps({"ok": False, "message": _("Commands are reserved for this computer and your Tailscale user.")}, ensure_ascii=False),
                                  "application/json; charset=utf-8")
            root = project_roots().get(cmd_route.group(1))
            who = (urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get("qui") or [""])[0]
            folder = session_folder(root, who) if root and (who == "coordinateur" or SLUG.match(who)) else None
            if not folder:
                return self.reply(404, json.dumps({"ok": False, "message": _("No session to write to here.")},
                                                  ensure_ascii=False), "application/json; charset=utf-8")
            cmds, why = session_commands(folder)
            return self.reply(200, json.dumps({"ok": True, "commands": cmds} if cmds is not None else {"ok": False, "message": why},
                                              ensure_ascii=False), "application/json; charset=utf-8")
        sheet_route = re.match(r"^/p/([A-Za-z0-9._-]+)/c/([A-Za-z0-9._-]+)/(fiche|fichiers)$", path)
        if sheet_route:
            if not (self.may_act() and self.host_ok()):
                return self.refuse(_("The task sheet is reserved for this computer and your Tailscale user.")
                                   if sheet_route.group(3) == "fiche" else
                                   _("A child's files are reserved for this computer and your Tailscale user."))
            slug = sheet_route.group(1)
            coord = dict(projects()).get(slug)
            build = sheet_page if sheet_route.group(3) == "fiche" else child_files_page
            body = build(slug, coord, sheet_route.group(2)) if coord else None
            return self.reply(200, body) if body else self.missing()
        chat_route = re.match(r"^/p/([A-Za-z0-9._-]+)/(coordinateur|fil|c/([A-Za-z0-9._-]+))$", path)
        if chat_route:
            # Les fils contiennent tes conversations : ils ne sont montrés qu'à toi.
            if not (self.may_act() and self.host_ok()):
                return self.refuse(_("Conversation threads are reserved for this computer and your Tailscale user."))
            slug = chat_route.group(1)
            root, coord = project_roots().get(slug), dict(projects()).get(slug)
            if not root or not coord:
                return self.missing()
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            if chat_route.group(2) == "fil":
                who = (query.get("qui") or [""])[0]
                if not (who == "coordinateur" or SLUG.match(who)):
                    return self.missing()
                v = chat_view(slug, root, coord, who)
                return self.reply(200, json.dumps({"rev": v["rev"], "html": ui.thread_html(v["items"], slug),
                                                   "asks": ui.ask_block(slug, who, v["asks"], TOKEN),
                                                   "controls": ui.session_controls(slug, who, v["running"], v["resumable"], TOKEN),
                                                   "why": ui.reason_block(slug, who, v["why"], v["resumable"], TOKEN),
                                                   "plan": ui.plan_block(v["plan"]),
                                                   "work": ui.work_block(v["work"]),
                                                   "agents": ui.agents_block(v["agents"]),
                                                   "state": ui.status_line(v["activity"], v["status"], v["statusKind"]),
                                                   "pending": v["pending"]}, ensure_ascii=False),
                                  "application/json; charset=utf-8")
            who = "coordinateur" if chat_route.group(2) == "coordinateur" else chat_route.group(3)
            return self.reply(200, chat_page(slug, root, coord, who, bool(query.get("tout"))))
        if path == "/confiance":
            if not (self.may_act() and self.host_ok()):
                return self.refuse(_("Approving a folder is reserved for this computer and your Tailscale user."))
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            folder = safe_dir((query.get("dossier") or [""])[0])
            if not folder or folder == HOME:
                return self.refuse(_("This folder does not exist, or is not inside your home folder."))
            return self.reply(200, trust_page(folder))
        km = re.match(r"^/p/([A-Za-z0-9._-]+)/(consignes|connaissances|contexte|memoire|fichier|fichier/modifier"  # i18n-ok : route et valeurs d'URL
                      r"|fichier/brut|programme|vue|vue/page|tri|consolider)$", path)
        if km:
            # Le contexte d'un projet (instructions, mémoire, documents) n'est montré qu'à toi.
            if not (self.may_act() and self.host_ok()):
                return self.refuse(_("This page is reserved for this computer and your Tailscale user."))
            slug, what = km.group(1), km.group(2)
            coord, root = dict(projects()).get(slug), project_roots().get(slug)
            if not coord or not root:
                return self.redirect("/")
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            if what == "consignes":
                return self.reply(200, ui.instructions(slug, read_text(instructions_path(coord)), TOKEN, global_info()))
            if what == "contexte":
                return self.reply(200, context_page(slug, coord))
            if what == "tri":
                return self.reply(200, ui.sort_page(slug, tri_scan(coord, busy_children(coord)), TOKEN, global_info()))
            if what == "consolider":
                info = dict(consolidate_info(coord), asked=consolidate_asked(slug))
                return self.reply(200, ui.consolidate_page(slug, info, coordinator_ask(root), TOKEN, global_info()))
            if what == "programme":
                return self.reply(200, schedule_page(slug, coord))
            if what == "vue":
                return self.reply(200, view_page(slug, root, coord), extra=FRAME_POLICY)
            if what == "vue/page":
                return self.reply_view(slug, coord)
            if what == "memoire":
                return self.reply(200, ui.memory_import(slug, TOKEN, global_info()))
            if what == "connaissances":
                linked = [{"path": x, "short": short_path(x)} for x in linked_sources(coord)]
                return self.reply(200, ui.add_context(slug, linked, TOKEN, global_info()))
            zone, rel = (query.get("z") or [""])[0], (query.get("f") or [""])[0]
            if what == "fichier/brut":  # i18n-ok : route (valeur de what)
                if (self.headers.get("Sec-Fetch-Site") or "same-origin") not in ("same-origin", "none"):
                    return self.refuse(_("This file only opens from the dashboard."))
                full = resolve(coord, zone, rel)
                if full is None or not os.path.isfile(full):
                    return self.missing()
                return self.reply_file(full, download=(query.get("telecharger") or [""])[0] == "1", kinds=dict(self.INLINE_KINDS, **{".svg": "image/svg+xml"}),
                                       cache="private, max-age=60", dated=True)
            if what == "fichier/modifier":  # i18n-ok : route (valeur de what)
                full = resolve(coord, zone, rel) if zone == "memoire" else None
                if full is None or not os.path.isfile(full) or not looks_like_text(full):
                    return self.missing()
                if os.path.getsize(full) > VIEW_MAX:
                    return self.refuse(_("This file is too long to be edited here: ask the coordinator to change it."))
                return self.reply(200, ui.file_edit(slug, zone, rel, read_text(full, VIEW_MAX), TOKEN, global_info()))
            body = file_page(slug, root, coord, zone, rel, wanted=(query.get("s") or [""])[0])
            return self.reply(200, body) if body else self.missing()
        sm = re.match(r"^/p/([A-Za-z0-9._-]+)/reglages$", path)
        if sm:
            if not (self.may_act() and self.host_ok()):
                return self.refuse(_("The settings are reserved for this computer and your Tailscale user."))
            root, coord = project_roots().get(sm.group(1)), dict(projects()).get(sm.group(1))
            if not root or not coord:
                return self.redirect("/")
            return self.reply(200, ui.settings(sm.group(1), project_settings(root, coord), project_mode(root), TOKEN,
                                               global_info(), coordinator=coordinator_state(root, coord),
                                               default_prompt=_(WORKFLOW_PROMPT), repos=folder_view(root),  # i18n-ok : WORKFLOW_PROMPT vient de N_()
                                               connectors=connectors_view(root),
                                               saved=(urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get("ok") or [""])[0]))
        mm = re.match(r"^/p/([A-Za-z0-9._-]+)/mode$", path)
        if mm:
            if not (self.may_act() and self.host_ok()):
                return self.refuse(_("Changing the mode is reserved for this computer and your Tailscale user."))
            root = project_roots().get(mm.group(1))
            if not root:
                return self.redirect("/")
            return self.reply(200, ui.mode(mm.group(1), project_mode(root), TOKEN, global_info()))
        sc = re.match(r"^/p/([A-Za-z0-9._-]+)/statistiques/contributeur$", path)
        if sc:  # même accès que les statistiques du projet ; lecture seule
            if not dict(projects()).get(sc.group(1)):
                return self.redirect("/")
            asked = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            name = (asked.get("nom") or [""])[0].strip()[:200]
            if not name:
                return self.redirect("/p/%s/statistiques#contributeurs" % sc.group(1))
            try:
                page_no = max(1, min(100000, int((asked.get("page") or ["1"])[0])))
            except ValueError:
                page_no = 1
            return self.reply(200, stats_contributor_page(sc.group(1), name, contrib_range(self.path), stats_period(self.path), page_no))
        st = re.match(r"^/p/([A-Za-z0-9._-]+)/statistiques$", path)
        if st:  # même accès que la page du projet ; pas dans la regex « km », qui exige de pouvoir agir
            coord = dict(projects()).get(st.group(1))
            if not coord:
                return self.redirect("/")
            return self.reply(200, stats_project_page(st.group(1), coord, self.may_act() and self.host_ok(), stats_period(self.path),
                                                      contrib_range(self.path)))
        m = re.match(r"^/p/([A-Za-z0-9._-]+)(/|/overview\.json)?$", path)
        if m:
            coord = dict(projects()).get(m.group(1))
            if coord:
                if m.group(2) is None:
                    self.send_response(301)
                    self.send_header("Location", "/p/%s/" % m.group(1))
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return None
                if m.group(2) == "/":
                    asked = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                    if "groupe" in asked or "tri" in asked:  # choix de la vue : retenu dans un cookie, puis adresse nette
                        view = ui.clean_view({"groupe": (asked.get("groupe") or [""])[0], "tri": (asked.get("tri") or [""])[0]})
                        return self.redirect("/p/%s/" % m.group(1), {"Set-Cookie": (
                            "helie-vue-%s=%s.%s; Path=/p/%s/; Max-Age=31536000; SameSite=Lax; HttpOnly"
                            % (m.group(1), view["groupe"], view["tri"], m.group(1)))})
                    return self.reply(200, project_page(m.group(1), coord, self.may_act() and self.host_ok(),
                                                        view_cookie(self.headers.get("Cookie"), m.group(1))))
                data = read_json(os.path.join(coord, "overview.json"))
                return self.reply(200, json.dumps(data if data is not None else {}, ensure_ascii=False),
                                  "application/json; charset=utf-8")
        return self.missing()

    do_HEAD = do_GET


_PAGES = {}  # fil d'exécution -> (début, page) des lectures en cours


def _timed(method):
    def wrapper(self):
        key = threading.get_ident()
        _PAGES[key] = (time.time(), self.path.split("?", 1)[0])
        try:
            return method(self)
        finally:
            _PAGES.pop(key, None)
    return wrapper


Handler.do_GET = _timed(Handler.do_GET)


def slow_watch():
    """Quand une page met plus de 4 secondes à répondre, note une fois dans le journal ce qu'elle attend (la pile
    de son fil d'exécution) : c'est ce qui permet de corriger une lenteur au lieu de la deviner."""
    told = set()
    while True:
        time.sleep(1)
        now, frames = time.time(), sys._current_frames()
        for key, (began, what) in list(_PAGES.items()):
            if now - began > 4 and (key, began) not in told and key in frames:
                told.add((key, began))
                print(_("slow page: %s has been waiting for %.0f s (%s)\n%s") % (
                    what, now - began, time.strftime("%H:%M:%S"), "".join(traceback.format_stack(frames[key])[-7:])),
                    file=sys.stderr, flush=True)
        if len(told) > 500:
            told.clear()


def form_token(path=None):
    """Le jeton des formulaires, gardé d'un démarrage à l'autre (fichier lisible par toi seul) : une page ouverte avant
    une relance du front peut encore envoyer. Renouvelé seulement si le fichier manque ou est illisible."""
    path = path or FORM_TOKEN
    try:
        with open(path, encoding="utf-8") as f:
            kept = f.read().strip()
        if re.match(r"^[A-Za-z0-9_-]{32,64}$", kept):
            return kept
    except OSError:
        pass
    fresh = secrets.token_urlsafe(24)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            f.write(fresh + "\n")
        os.replace(tmp, path)
    except OSError:
        pass
    return fresh


def main():
    global TOKEN
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    TOKEN = form_token()
    # Le port d'abord : déjà pris, on s'arrête avec une ligne, sans avoir rien lancé (systemd relance sans fin).
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError as exc:
        if exc.errno != errno.EADDRINUSE:
            raise
        sys.exit(_("The front cannot start: port %d is already in use.") % port)
    threading.Thread(target=slow_watch, daemon=True).start()
    sessions_recall()
    threading.Thread(target=sessions_worker, daemon=True).start()
    threading.Thread(target=accounts_worker, daemon=True).start()
    threading.Thread(target=connectors_worker, daemon=True).start()
    box_recover()
    threading.Thread(target=outbox_worker, daemon=True).start()
    threading.Thread(target=update_checker, daemon=True).start()
    threading.Thread(target=schedule_worker, daemon=True).start()
    threading.Thread(target=events_worker, daemon=True).start()
    threading.Thread(target=notify_worker, daemon=True).start()
    threading.Thread(target=usage_worker, daemon=True).start()
    threading.Thread(target=autoswitch_worker, daemon=True).start()
    threading.Thread(target=kb_worker, daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
