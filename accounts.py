#!/usr/bin/env python3
"""Comptes Claude : liste et changement de compte, en s'appuyant sur claude-swap (cswap).

Ce programme ne lit ni n'écrit aucun identifiant. Il demande à cswap, que tu as installé
et où tu as enregistré tes comptes toi-même, de faire la bascule. Quand cswap ne reconnaît pas
le compte actif, il fait comparer les jetons par le code de cswap, dans un processus à part,
et n'en reçoit qu'un numéro de compte (voir live_slot). Ensuite il relance, dans
chaque projet, les enfants qui s'étaient arrêtés en cours de tâche (à la limite d'usage, le
plus souvent) : ils reprennent dans la même session, sur le nouveau compte.

Les sessions qui tournent ne sont pas interrompues. Claude Code relit sa connexion de
lui-même avant un appel au modèle, dès qu'elle date de plus d'une trentaine de secondes
(observé le 2 décembre 2026, version 2.1.334) : enfants et coordinateur passent donc seuls
sur le nouveau compte, sans perdre l'étape en cours.

Usage : accounts.py list              liste des comptes (JSON)
        accounts.py switch <numéro>   bascule sur ce compte
        accounts.py adopt <numéro> [--from <n>] [--trigger <t>] [--at <instant>]
                                      prend acte d'une bascule déjà faite par claude-swap tout seul (bascule
                                      automatique, voir autoswitch.py) : écrit l'état et relance les enfants arrêtés
"""
import datetime
import json
import os
import pwd
import re
import shutil
import subprocess
import sys
import time

import i18n  # noqa: E402,F401
from i18n import _, N_  # noqa: E402,F401  (le code s'écrit en anglais : voir docs/i18n.md)

BIN = os.path.dirname(os.path.abspath(__file__))
FRONT = os.environ.get("HELIE_DATA") or os.environ.get("ORBITE_DATA") or os.path.expanduser("~/.claude-coord/_front")
REGISTRY = os.path.join(FRONT, "projects.tsv")
STATUS = os.path.join(FRONT, "switch-status.json")
LOCK = os.path.join(FRONT, "switch.lock")
LOG = os.path.join(FRONT, "switch.log")


def now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def fake_cswap():
    """Le faux cswap donné par un test (HELIE_CSWAP ; ORBITE_CSWAP, l'ancien nom d'Helie, est encore lu)."""
    return os.environ.get("HELIE_CSWAP") or os.environ.get("ORBITE_CSWAP") or ""


def real_front():
    """Le dossier du vrai front, d'après le dossier personnel de l'utilisateur dans l'annuaire du système : ni HOME ni
    expanduser, qu'un test ou un script peut changer. Ce n'est que la référence du garde-fou ; les chemins d'Helie
    ne changent pas."""
    return os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".claude-coord", "_front")


def unsafe_for_writes():
    """Vrai pour un dossier de données qui n'est pas celui du vrai front, sans faux cswap (HELIE_CSWAP) : rien de ce
    qui change les comptes de claude-swap ne doit alors partir."""
    return os.path.realpath(FRONT) != os.path.realpath(real_front()) and not fake_cswap()


def find_cswap():
    if fake_cswap():
        forced = fake_cswap()  # un faux cswap demandé : jamais de repli sur le vrai
        return forced if os.path.isfile(forced) and os.access(forced, os.X_OK) else None
    found = shutil.which("cswap")
    if found:
        return found
    for cand in ("~/.local/bin/cswap", "/opt/homebrew/bin/cswap", "/usr/local/bin/cswap"):
        cand = os.path.expanduser(cand)
        if os.access(cand, os.X_OK):
            return cand
    return None


def run(cmd, timeout=120, cwd=None, partial=False):
    """Lance un programme. Délai dépassé : code 124, et ce qu'il avait déjà écrit si partial est vrai."""
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout, cwd=cwd)
        return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")
    except subprocess.TimeoutExpired as exc:
        return 124, (exc.stdout or b"").decode("utf-8", "replace") if partial else "", _("timed out")
    except OSError as exc:
        return 127, "", str(exc)


def parse_json(text):
    start = text.find("{")
    if start < 0:
        return None
    try:
        return json.loads(text[start:])
    except ValueError:
        return None


def mask(email):
    """Ne montre pas l'adresse entière sur une page web : je***@exemple.com."""
    if "@" not in email:
        return email[:2] + "***" if email else "?"
    local, domain = email.split("@", 1)
    return local[:2] + "***@" + domain


# Le compte de la connexion active, quand cswap ne le reconnaît pas. cswap reconnaît une connexion faite d'un
# jeton longue durée (sans jeton de rafraîchissement) à son contenu entier. Or Claude Code range dans la même
# entrée du trousseau les connexions de ses plugins (mcpOAuth, celle de Stripe par exemple) et cswap les y
# recopie à chaque bascule : le contenu ne correspond plus jamais au compte enregistré, et cswap dit « not
# managed » alors que c'est bien l'un de ses comptes (observé le 5 décembre 2026, cswap 1.4.0). Ce petit
# programme tourne avec l'interpréteur de cswap et ses propres fonctions de lecture ; il ne compare que le jeton
# de connexion à Claude et n'écrit que le numéro du compte qui le porte, rien quand il n'y en a pas un seul.
LIVE_SLOT = r"""
import json
from claude_swap.switcher import ClaudeAccountSwitcher
def token(raw):
    try:
        d = json.loads(raw or "").get("claudeAiOauth") or {}
    except (ValueError, AttributeError):
        return None
    return d.get("refreshToken") or d.get("accessToken") or None
s = ClaudeAccountSwitcher()
act = s._read_active_credentials()
live = token(act.value)
unsure = bool(getattr(act, "keychain_unavailable", False) or getattr(act, "degraded", False))
found = []
if live:
    for num, a in ((s._get_sequence_data() or {}).get("accounts") or {}).items():
        saved = token(s._read_account_credentials(num, a.get("email", ""), cached=True))
        if not saved:
            unsure = True  # trousseau lent ou en pause : cette copie n'a pas pu être lue, ce n'est pas « autre chose »
        elif saved == live:
            found.append(num)
print(json.dumps({"live": bool(live), "slot": found[0] if len(found) == 1 else None, "unsure": unsure and len(found) != 1}))
"""  # i18n-ok : programme Python lancé avec l'interpréteur de cswap, jamais affiché


def live_slot(cswap):
    """{"live": connexion présente, "slot": numéro du compte qui la porte ou None}, None si on ne sait pas."""
    try:
        with open(os.path.realpath(cswap), "rb") as f:
            first = f.readline(400).decode("utf-8", "replace").strip()
    except OSError:
        return None
    python = first[2:].strip() if first.startswith("#!") else ""
    if not python or " " in python or not os.access(python, os.X_OK):
        return None  # un lanceur « env python3 » ou un binaire : pas d'interpréteur sûr à reprendre
    rc, out, err = run([python, "-I", "-c", LIVE_SLOT], timeout=30)
    found = parse_json(out) if rc == 0 else None
    if not isinstance(found, dict):
        return None
    slot = found.get("slot")
    return {"live": bool(found.get("live")), "slot": int(slot) if str(slot or "").isdigit() else None,
            "unsure": bool(found.get("unsure"))}


def accounts():
    """Liste normalisée pour le front. Aucune adresse complète, aucun identifiant."""
    cswap = find_cswap()
    if not cswap:
        return {"tool": False, "accounts": []}
    rc, out, err = run([cswap, "list", "--json"], timeout=60)
    data = parse_json(out)
    if data is None or data.get("error"):
        detail = ((data or {}).get("error") or {})
        msg = detail.get("message") if isinstance(detail, dict) else str(detail)
        return {"tool": True, "accounts": [], "error": (msg or err or _("cswap did not answer")).strip()[:300]}
    rows = []
    for a in data.get("accounts") or []:
        if not isinstance(a, dict) or a.get("number") is None:
            continue
        usage = a.get("usage") or a.get("lastGoodUsage") or {}
        week = usage.get("sevenDay") or {}
        five = usage.get("fiveHour")
        plan = a.get("plan") or {}
        rows.append({
            "number": a["number"],
            "label": a.get("alias") or mask(a.get("email") or ""),
            "alias": a.get("alias") or "",
            "plan": plan.get("label") if isinstance(plan, dict) else None,
            "active": bool(a.get("active")),
            "status": a.get("usageStatus") or "",
            "stale": not a.get("usage") and bool(a.get("lastGoodUsage")),
            "staleAge": a.get("lastGoodAgeSeconds") if not a.get("usage") else None,  # âge de la dernière mesure servie
            "usageError": a.get("usageError") or "",
            "weekPct": week.get("pct"),
            "weekResetsAt": week.get("resetsAt"),
            "fivePct": (five or {}).get("pct") if isinstance(five, dict) else None,
            "disabled": bool(a.get("disabled")),
            "loginExpiresAt": a.get("loginExpiresAt"),
        })
    rows.sort(key=lambda r: r["number"])
    active = data.get("activeAccountNumber")
    out = {"tool": True, "active": active, "accounts": rows}
    if active is None and rows and not any(r["active"] for r in rows):
        found = live_slot(cswap)
        row = next((r for r in rows if found and r["number"] == found["slot"]), None)
        if row is not None:
            row["active"] = True
            out["active"] = row["number"]
        elif found is None or found["unsure"]:
            # Le trousseau n'a pas tout laissé lire (Mac chargé : claude-swap fait alors une pause d'une minute, observé
            # le 5 décembre 2026) : on ne sait pas, ce qui n'est pas « hors de claude-swap ». Le front garde le dernier
            # compte reconnu.
            out["unsure"] = True
        elif found["live"]:
            out["unmanaged"] = True  # Claude Code est connecté à un compte qui n'est pas dans cswap
    return out


def projects():
    out = []
    try:
        with open(REGISTRY, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        lines = []
    for line in lines:
        p = line.split("\t")
        if len(p) >= 3 and os.path.isdir(p[1]) and os.path.isfile(os.path.join(p[2], "coord", "pause.sh")):
            out.append({"name": p[0], "coord": p[1], "root": p[2]})
    return out


def write_status(state):
    state["updated"] = now()
    tmp = STATUS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATUS)


def log(text):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write("%s %s\n" % (now(), text))


def event(coord, detail, kind="account_switched"):
    try:
        with open(os.path.join(coord, "events.log"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": now(), "child": "-", "event": kind, "detail": detail},
                               ensure_ascii=False) + "\n")
    except OSError:
        pass


def resume_projects(state, step, label):
    """Relance, dans chaque projet, les enfants arrêtés en cours de tâche, puis le note dans le journal du coordinateur."""
    for p in projects():
        rc, out, err = run(["bash", os.path.join(p["root"], "coord", "resume-child.sh"), "--all"],
                           timeout=300, cwd=p["root"], partial=True)
        if "en pause" in err or "paused" in err:  # i18n-ok : sortie lue de resume-child.sh, en français ou en anglais
            state["paused"].append(p["name"])
            step(_("%s: paused, nothing is resumed") % p["name"])
            continue
        failed = len(re.findall(r"^\s*(?:relaunch of .+ failed|échec de la relance de )", err, flags=re.M))  # i18n-ok : sortie lue de resume-child.sh, en français ou en anglais
        relaunched = max(0, len(re.findall(r"^(?:relance de |resuming )", out, flags=re.M)) - failed)  # i18n-ok : sortie lue de resume-child.sh, en français ou en anglais
        said = ("%d %s" % (relaunched, i18n.form(relaunched, "stopped child resumed", "stopped children resumed"))
                if relaunched else _("no child to resume"))
        if relaunched:
            state["relaunched"][p["name"]] = relaunched
        if failed:
            said += ", " + (_("1 could not be resumed") if failed == 1 else _("%d could not be resumed") % failed)
        if rc == 124:  # arrêté au milieu : le dire, sinon les autres resteraient arrêtés sans que personne le sache
            said += ", " + _("not finished in time: run coord/resume-child.sh --all for the others")
        # « account_switched » ne réveille pas le coordinateur : rien à faire. S'il en reste à relancer, si.
        event(p["coord"], _("account %s; %s") % (label, said), "resume_incomplete" if failed or rc == 124 else "account_switched")
        step("%s : %s" % (p["name"], said))


def take_lock():
    """Prend le verrou des changements de compte ; False s'il est déjà pris. Un verrou de plus de dix minutes est périmé."""
    try:
        if os.path.exists(LOCK) and time.time() - os.stat(LOCK).st_mtime > 600:
            os.remove(LOCK)
        fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(fd)
        return True
    except OSError:
        return False


def release_lock():
    try:
        os.remove(LOCK)
    except OSError:
        pass


def switch(number):
    if unsafe_for_writes():
        print(_("Test folder without HELIE_CSWAP: the account is not switched."))
        return 2
    cswap = find_cswap()
    if not cswap:
        print(_("claude-swap (cswap) was not found: install it and add your accounts first."))
        return 2
    listing = accounts()
    target = next((a for a in listing.get("accounts") or [] if a["number"] == number), None)
    if target is None:
        print(_("No account number %s in claude-swap.") % number)
        return 2
    if target["active"]:
        print(_("Account %s (%s) is already the active account.") % (number, target["label"]))
        return 0

    # Un seul changement à la fois.
    if not take_lock():
        print(_("An account switch is already in progress."))
        return 3

    # relaunched : {projet: nombre d'enfants arrêtés relancés} ; paused : les projets en pause, laissés tels quels.
    state = {"state": "running", "target": number, "label": target["label"], "started": now(), "steps": [],
             "relaunched": {}, "paused": []}
    write_status(state)  # tout de suite : le front montre « en cours » pendant que cswap travaille

    def step(text):
        state["steps"].append(text)
        write_status(state)
        log(text)
        print(text)

    try:
        # 1. La bascule elle-même, faite par cswap. Si elle échoue, rien d'autre n'est touché.
        rc, out, err = run([cswap, "switch", str(number), "--json"], timeout=180)
        result = parse_json(out) or {}
        after = accounts()
        for __ in range(4):  # trousseau en pause (une minute au plus) : on attend de savoir avant de conclure
            if not after.get("unsure") or after.get("active") == number:
                break
            time.sleep(20)
            after = accounts()
        if after.get("active") != number:
            detail = result.get("error") or result.get("reason") or err.strip() or _("unknown reason")
            if isinstance(detail, dict):
                detail = detail.get("message") or json.dumps(detail, ensure_ascii=False)
            state["reason"] = " ".join(str(detail).split())[:300]
            state["state"] = "failed"
            state["message"] = _("The account did not change.")
            step(_("Switch refused by cswap: %s") % state["reason"])
            return 1
        step(_("Active account: %s") % target["label"])

        # 2. Les enfants arrêtés en cours de tâche sont relancés et reprennent là où ils en étaient. Ceux qui
        #    tournent ne sont pas touchés : ils relisent leur connexion d'eux-mêmes (voir l'en-tête).
        resume_projects(state, step, target["label"])
        state["state"] = "done"
        state["message"] = _("Account switched.")
        write_status(state)
        return 0
    except Exception as exc:  # jamais d'état « en cours » laissé derrière soi
        state["state"] = "failed"
        state["message"] = _("The switch was interrupted.")
        state["reason"] = " ".join(str(exc).split())[:300]
        write_status(state)
        raise
    finally:
        release_lock()


def adopt(number, origin=None, trigger="", at=None):
    """Prend acte d'une bascule que claude-swap a faite tout seul : même état que switch(), marqué « auto ».
    at : l'instant de la bascule (secondes), pour « started » ; sans lui, l'heure courante."""
    if unsafe_for_writes():
        print(_("Test folder without HELIE_CSWAP: nothing is done."))
        return 2
    if not take_lock():
        log(_("Automatic switch to account %s: a manual switch is in progress, nothing is resumed") % number)
        print(_("An account switch is already in progress."))
        return 3
    try:
        target = next((a for a in accounts().get("accounts") or [] if a["number"] == number), None)
        label = target["label"] if target else str(number)
        state = {"state": "running", "target": number, "label": label, "started": now(), "steps": [],
                 "relaunched": {}, "paused": [], "auto": True, "from": origin, "trigger": trigger}
        if at is not None and 0 < at < time.time() + 60:
            state["started"] = datetime.datetime.fromtimestamp(at).isoformat(timespec="seconds")
        write_status(state)

        def step(text):
            state["steps"].append(text)
            write_status(state)
            log(text)
            print(text)

        try:
            step(_("Account switched automatically by claude-swap: %s") % label)
            resume_projects(state, step, label)
            state["state"] = "done"
            state["message"] = _("Account switched automatically.")
            write_status(state)
            return 0
        except Exception as exc:
            state["state"] = "failed"
            state["message"] = _("The switch was interrupted.")
            state["reason"] = " ".join(str(exc).split())[:300]
            write_status(state)
            raise
    finally:
        release_lock()


def main():
    args = sys.argv[1:]
    if args[:1] == ["list"]:
        print(json.dumps(accounts(), ensure_ascii=False))
        return 0
    if args[:1] == ["switch"] and len(args) == 2 and args[1].isdigit():
        os.makedirs(FRONT, exist_ok=True)
        return switch(int(args[1]))
    if args[:1] == ["adopt"] and len(args) >= 2 and args[1].isdigit():
        rest, origin, trigger, at = args[2:], None, "", None
        while rest:
            if rest[0] == "--from" and len(rest) >= 2 and rest[1].isdigit():
                origin = int(rest[1])
            elif rest[0] == "--trigger" and len(rest) >= 2:
                trigger = rest[1][:40]
            elif rest[0] == "--at" and len(rest) >= 2 and re.match(r"^\d+(\.\d+)?$", rest[1]):
                at = float(rest[1])
            else:
                break
            rest = rest[2:]
        if not rest:
            os.makedirs(FRONT, exist_ok=True)
            return adopt(int(args[1]), origin, trigger, at)
    print(_("usage: accounts.py list | switch <number> | adopt <number> [--from <n>] [--trigger <t>] [--at <when>]"), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
