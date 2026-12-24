#!/usr/bin/env python3
# Vue d'ensemble du projet, sans consommer de tokens.
# Lit l'état des sessions (claude agents --json), des PR (gh) et des transcripts locaux, puis écrit :
#   <COORD_DIR>/overview.html   la page à ouvrir dans un navigateur (se rafraîchit seule)
#   <COORD_DIR>/overview.json   le même état, complet (le front et les statistiques le lisent)
#   <COORD_DIR>/overview.brief.json   le même, sans l'historique des enfants résolus : ce que lit le coordinateur
#   <COORD_DIR>/events.log      les changements d'état, un par ligne
# Envoie une notification macOS quand un enfant a besoin de toi.
import datetime
import fcntl
import glob
import html
import json
import os
import re
import subprocess
import sys
import time

_I18N = {"mod": None}


def use_i18n(cfg):
    """i18n.py, installed next to kb (KB_BIN in coord/config.env). Without it, texts stay in English."""
    front = cfg.get("FRONT_DIR") or ""
    default = os.path.expanduser("~/.claude-coord/_front")
    given = os.environ.get("HELIE_DATA") or os.environ.get("ORBITE_DATA")  # ORBITE_DATA : l'ancien nom d'Helie
    if front and not given and os.path.realpath(front) != os.path.realpath(default):
        os.environ["HELIE_DATA"] = front  # the project's data folder (HELIE_DATA at install): its "lang" file
    folder = os.path.dirname(cfg.get("KB_BIN") or "")
    try:
        if folder and folder not in sys.path:
            sys.path.insert(0, folder)
        import i18n
        _I18N["mod"] = i18n
    except Exception:
        _I18N["mod"] = None
    return _I18N["mod"]


def _(text):
    mod = _I18N["mod"]
    return mod._(text) if mod else text


def N_(text):
    return text


def p_(context, text):
    mod = _I18N["mod"]
    return mod.p_(context, text) if mod else text


def lang_code():
    mod = _I18N["mod"]
    try:
        return mod.lang() if mod else "en"
    except Exception:
        return "en"


GROUPS = [  # i18n-ok : les groupes d'overview.json sont des identifiants (ui.GROUP_LABELS les affiche)
    "En attente de toi",  # i18n-ok : identifiant
    "Prêt pour relecture",  # i18n-ok : identifiant
    "En cours",
    "En cours de fusion",
    "Attend une autre PR",  # i18n-ok : identifiant
    "Arrêté",  # i18n-ok : identifiant
    "En pause",
    "Inactif",
    "Pas encore lancé",  # i18n-ok : identifiant
    "Résolu",  # i18n-ok : identifiant
]
GROUP_LABELS = {  # i18n-ok : clés = groupes d'overview.json ; mêmes libellés que ui.GROUP_LABELS
    "En attente de toi": N_("Waiting on you"), "Prêt pour relecture": N_("Ready for review"), "En cours": N_("In progress"),  # i18n-ok : identifiant
    "En cours de fusion": N_("Merging"), "Attend une autre PR": N_("Waiting for another PR"), "Arrêté": N_("Stopped"),  # i18n-ok : identifiant
    "En pause": N_("Paused"), "Inactif": N_("Idle"), "Pas encore lancé": N_("Not started yet"), "Résolu": N_("Resolved"),  # i18n-ok : identifiant
}
PR_EVERY = 300  # secondes entre deux lectures d'une même PR
WAIT_GRACE = 1800  # secondes laissées au coordinateur pour relancer un enfant dont les PR attendues sont fusionnées
RESUME_WAIT = 900  # secondes pendant lesquelles un enfant en pause dont la relance est demandée est montré « en relance »
SOFT_WAIT = 900  # secondes d'une pause douce (coord/pause.sh --soft) avant que le suivi arrête ceux qui travaillent encore
BAD_CHECKS = {"FAILURE", "ERROR", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED", "STARTUP_FAILURE"}


def run(cmd, timeout=60):
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout)
        return r.returncode, r.stdout.decode("utf-8", "replace")
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""


def config(root):
    cfg = {}
    with open(os.path.join(root, "coord", "config.env"), encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                cfg[k] = v.strip().strip("'")
    return cfg


def view_state_of(c):
    """L'état d'une tâche dans la vue personnalisée et la ligne d'alerte à y mettre, d'après ce que le
    superviseur observe de l'enfant. (None, "") : on ne touche pas à la tâche."""
    group, pr = c.get("group"), c.get("pr") or {}
    if group == "Résolu":  # i18n-ok : groupe d'overview.json ; "fait", "attend", "en-cours" : états de la vue (identifiants)
        return "fait", ""  # i18n-ok : état de la vue
    if group == "En attente de toi":  # i18n-ok : groupe
        if c.get("ask"):
            return "attend", _("Waiting for your permission, to give from the front.")  # i18n-ok : état de la vue
        if c.get("mergeError"):
            return "attend", _("Merge refused: %s") % str(c["mergeError"])[:140]  # i18n-ok : état de la vue
        if c.get("state") == "failed":
            return "attend", _("Failed: to resume or relaunch.")  # i18n-ok : état de la vue
        if c.get("waits") == "closed":
            return "attend", _("A PR it was waiting for was closed without merging: what comes next is up to you.")  # i18n-ok : état de la vue
        if c.get("waits") == "late":
            return "attend", _("The PRs it was waiting for are merged, but it has not resumed: relaunch it.")  # i18n-ok : état de la vue
        return "attend", _("Waiting for your answer.")  # i18n-ok : état de la vue
    if group == "Prêt pour relecture":  # i18n-ok : groupe
        return "attend", _("PR ready: it is waiting for your review.")  # i18n-ok : état de la vue
    if group == "En cours de fusion":  # i18n-ok : groupe
        return "en-cours", (_("Merge waiting for CI.") if pr.get("checks") == "en cours"  # i18n-ok : état de la vue, valeur de pr.checks
                            else _("Merge pending."))
    if group == "Attend une autre PR":  # i18n-ok : groupe
        names = ", ".join(pr_label(w) for w in c.get("waitsOn") or [] if w.get("state") != "MERGED")
        if names:
            return "en-cours", _("Waiting for %s to be merged before resuming.") % names  # i18n-ok : état de la vue
        return "en-cours", _("Awaited PRs merged: the coordinator is relaunching it.")  # i18n-ok : état de la vue
    if group == "En pause":  # i18n-ok : groupe
        return "attend", _("Paused: to relaunch when the pause is lifted.")  # i18n-ok : état de la vue
    if group == "Arrêté":  # i18n-ok : groupe
        return "attend", _("Stopped before finishing: to relaunch.")  # i18n-ok : état de la vue
    if group == "En cours":  # i18n-ok : groupe
        return "en-cours", ""  # i18n-ok : état de la vue
    return None, ""


def view_sync(cfg, coord, children):
    """Reporte dans la vue personnalisée du projet l'état réel de chaque enfant, sans tokens.

    Sans cela, un enfant bloqué, arrêté ou dont la PR attend restait affiché « en cours » tant qu'aucune session
    ne passait corriger. La page n'est récrite que si quelque chose a changé. Les notes et les étapes restent
    celles de l'enfant ; une vieille tâche résolue qui n'est pas dans la vue n'y est pas ajoutée après coup.
    """
    tool = os.path.join(os.path.dirname(cfg.get("KB_BIN") or ""), "customview.py")
    if not (os.path.isfile(tool) and os.path.isfile(os.path.join(coord, "view", "index.html"))):
        return
    data = read_json(os.path.join(coord, "view", "tasks.json"), None) or {}
    known = {t.get("name"): t for t in (data.get("tasks") or []) if isinstance(t, dict)}
    for c in children:
        state, alert = view_state_of(c)
        cur = known.get(c.get("name"))
        if state is None or (cur is None and state == "fait"):
            continue
        if cur is not None and cur.get("state") == state and (cur.get("alert") or "") == alert:
            continue
        cmd = [sys.executable, tool, "--dir", coord, "set", c["name"], "--etat", state, "--alerte", alert,  # i18n-ok : options de view.sh
               "--par", _("the supervisor")]
        if state == "fait" and (c.get("pr") or {}).get("state") == "MERGED":
            cmd += ["--note", _("PR merged.")]
        try:
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            pass


def memory_sync(cfg, coord, children):
    """Note dans la mémoire d'une tâche résolue qu'elle est close, sans tokens.

    L'enfant écrit sa mémoire avant la fusion de sa PR, puis sa session est supprimée : sans cela son fichier
    dirait pour toujours « en attente de relecture ». La marque n'est posée qu'une fois par tâche.
    """
    tool = os.path.join(os.path.dirname(cfg.get("KB_BIN") or ""), "memfile.py")
    if not os.path.isfile(tool):
        return
    for c in children:
        if c.get("group") != "Résolu" or not c.get("name"):  # i18n-ok : groupe
            continue
        stem = "".join(ch if ch.isalnum() and ch.isascii() else "-" for ch in str(c["name"]).lower()).strip("-")
        while "--" in stem:
            stem = stem.replace("--", "-")
        try:
            with open(os.path.join(coord, "project", "tache-%s.md" % stem), encoding="utf-8", errors="replace") as f:
                if "Tâche close." in f.read():  # i18n-ok : marque fixe posée par memfile.py
                    continue
        except OSError:
            continue  # pas de mémoire de tâche : rien à noter
        pr = c.get("pr") or {}
        note = (_("PR merged: %s.") % pr["url"]) if pr.get("state") == "MERGED" and pr.get("url") else (
            _("PR merged.") if pr.get("state") == "MERGED" else _("Resolved without a merged PR."))
        try:
            subprocess.run([sys.executable, tool, "--dir", coord, "close", c["name"], note],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            pass


def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def first_after(path, heading):
    """Première ligne non vide sous un titre markdown (heading : un titre, ou un tuple de titres : français, anglais)."""
    headings = [h.lower() for h in ((heading,) if isinstance(heading, str) else heading)]
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return ""
    for i, line in enumerate(lines):
        if line.strip().lower() in headings:
            for nxt in lines[i + 1:]:
                s = nxt.strip()
                if s.startswith("#"):
                    break
                if s:
                    return s[:160]
    return ""


def sessions(root):
    """Dernière session en arrière-plan de chaque nom, sous le dossier du projet. None si indisponible."""
    rc, out = run(["claude", "agents", "--json", "--all"])
    start = out.find("[")
    if rc != 0 or start < 0:
        return None
    try:
        data = json.loads(out[start:])
    except ValueError:
        return None
    real = os.path.realpath(root)
    latest, ids = {}, {}
    for s in data:
        if not isinstance(s, dict) or s.get("kind") != "background" or not s.get("name"):
            continue
        cwd = os.path.realpath(s.get("cwd") or "")
        if not (cwd == real or cwd.startswith(real + os.sep)):
            continue
        ids.setdefault(s["name"], []).append(s.get("id"))
        cur = latest.get(s["name"])
        if not cur or (s.get("startedAt") or 0) > (cur.get("startedAt") or 0):
            latest[s["name"]] = s
    home = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    for name, s in latest.items():
        s["older"] = [i for i in ids.get(name, []) if i and i != s.get("id")]
        # Après une commande « / » locale (/context, /cost, /effort, /compact…), Claude Code remet la session à
        # « working » alors qu'aucun tour ne tourne. main() retrouve l'état qu'elle avait avant (state_before_command).
        if s.get("state") == "working" and s.get("status") == "idle" and ended_on_command(s.get("sessionId"), home):
            s["afterCommand"] = True
    return latest


def pr_info(url):
    rc, out = run(["gh", "pr", "view", url, "--json",
                   "state,isDraft,reviewDecision,statusCheckRollup,title,number,comments,reviews,"
                   "headRefName,mergeable,createdAt"])
    if rc != 0:
        return None
    try:
        d = json.loads(out)
    except ValueError:
        return None
    roll = d.get("statusCheckRollup") or []
    checks = "aucune"  # i18n-ok : valeurs de pr.checks (identifiants : aucune, échec, en cours, ok)
    if roll:
        vals = [(c.get("conclusion") or c.get("state") or "").upper() for c in roll]
        pending = [c for c in roll
                   if (c.get("status") or "").upper() not in ("", "COMPLETED")
                   or (c.get("state") or "").upper() in ("PENDING", "EXPECTED")]
        checks = "échec" if any(v in BAD_CHECKS for v in vals) else ("en cours" if pending else "ok")  # i18n-ok : identifiants
    return {
        "url": url,
        "number": d.get("number"),
        "title": d.get("title") or "",
        "state": (d.get("state") or "").upper(),
        "draft": bool(d.get("isDraft")),
        "review": (d.get("reviewDecision") or "").upper(),
        "checks": checks,
        "comments": len(d.get("comments") or []) + len(d.get("reviews") or []),
        "head": d.get("headRefName") or "",
        "mergeable": (d.get("mergeable") or "").upper(),
        "created": epoch(d.get("createdAt")),
    }


def pr_cached(url, cache, now):
    """L'état d'une PR, relu sur GitHub au plus toutes les PR_EVERY secondes, et plus du tout une fois fusionnée ou
    fermée. None si elle n'a jamais pu être lue."""
    c = cache.get(url)
    if c and (now - c.get("t", 0) < PR_EVERY or c["info"].get("state") in ("MERGED", "CLOSED")):
        return c["info"]
    info = pr_info(url)
    if info:
        cache[url] = {"t": now, "info": info}
        return info
    return c["info"] if c else None


def pr_label(w):
    """« boutique-api#61 » pour https://github.com/<propriétaire>/boutique-api/pull/61."""
    bits = str(w.get("url") or "").rstrip("/").split("/")
    if len(bits) >= 4 and bits[-2] == "pull":
        return "%s#%s" % (bits[-3], bits[-1])
    return "#%s" % w["number"] if w.get("number") else str(w.get("url") or "")


def waits_of(d, cache, now):
    """Les PR dont l'enfant attend la fusion avant de reprendre : une URL par ligne dans son fichier WAIT."""
    try:
        with open(os.path.join(d, "WAIT"), encoding="utf-8") as f:
            urls = [ln.strip() for ln in f.read().splitlines()]
    except OSError:
        return []
    out = []
    for url in dict.fromkeys(u for u in urls if u.startswith("https://")):
        info = pr_cached(url, cache, now) or {}
        out.append({"url": url, "number": info.get("number"), "state": info.get("state") or ""})
    return out


def run_all(cmd, timeout=120):
    """Comme run, mais avec la sortie d'erreur : (code, texte)."""
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout)
        return r.returncode, " ".join((r.stdout + b" " + r.stderr).decode("utf-8", "replace").split())
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)


def pending_asks(cfg, root):
    """Demandes d'autorisation qui attendent ta réponse dans le front : {identifiant de session: nombre}."""
    front_sh = cfg.get("FRONT_SH") or ""
    if not front_sh:
        return {}
    front = cfg.get("FRONT_DIR") or os.path.join(os.path.dirname(os.path.dirname(front_sh)), "_front")
    slug = ""
    try:
        with open(os.path.join(front, "projects.tsv"), encoding="utf-8") as f:
            for line in f:
                parts = line.rstrip("\n").split("\t")
                if len(parts) >= 3 and os.path.realpath(parts[2]) == os.path.realpath(root):
                    slug = parts[0]
                    break
    except OSError:
        return {}
    out = {}
    for path in glob.glob(os.path.join(front, "asks", slug, "*.json")) if slug else []:
        try:
            if time.time() - os.stat(path).st_mtime > 60:
                continue  # le hook ne donne plus signe de vie
        except OSError:
            continue
        d = read_json(path, None)
        if isinstance(d, dict) and d.get("session_id"):
            out[d["session_id"]] = out.get(d["session_id"], 0) + 1
    return out


def try_merge(name, d, pr, cfg, now):
    """Fusionne la PR d'un enfant qui a fini. Renvoie (fusionnée, raison du refus).

    Le superviseur ne fusionne que la PR dont la branche est celle du dossier de travail de l'enfant :
    une adresse de PR écrite par erreur dans son fichier ne suffit pas. Après un refus, il attend dix
    minutes avant de réessayer, cinq fois au plus.
    """
    note_path = os.path.join(d, "MERGE.json")
    note = read_json(note_path, None) or {}
    if note.get("tries", 0) >= 5 or now - (note.get("t") or 0) < 600:
        return False, note.get("error") or ""
    repo = ""
    try:
        with open(os.path.join(d, "REPO"), encoding="utf-8") as f:
            repo = f.read().strip()
    except OSError:
        pass
    work = os.path.join(repo, ".claude", "worktrees", name) if repo else ""
    branch = ""
    if work and os.path.isdir(work):
        rc, out = run(["git", "-C", work, "rev-parse", "--abbrev-ref", "HEAD"], timeout=20)
        branch = out.strip() if rc == 0 else ""
    error = ""
    if not branch or branch != pr.get("head"):
        error = _("the PR branch (%s) is not the one of the child's working folder (%s)") % (
            pr.get("head") or "?", branch or _("not found"))
    else:
        if pr.get("draft"):
            rc, out = run_all(["gh", "pr", "ready", pr["url"]])
            if rc != 0:
                error = _("the PR could not leave draft state: %s") % out[:300]
        if not error:
            # La méthode réglée pour le projet est une règle (« commit de merge, jamais squash ») : si le dépôt la
            # refuse, on le dit et on ne fusionne pas autrement à sa place.
            wanted = cfg.get("MERGE_METHOD") if cfg.get("MERGE_METHOD") in ("squash", "merge", "rebase") else "squash"
            rc, out = run_all(["gh", "pr", "merge", pr["url"], "--" + wanted])
            if rc != 0:
                error = out[:400] or _("gh pr merge failed")
                if "not allowed" in out.lower() or "merge method" in out.lower():
                    error = (_("the repository refuses the merge method “%s”: change it in the project Settings, or "
                               "allow it on GitHub. %s") % (wanted, error[:200]))
    if not error:
        try:
            os.remove(note_path)
        except OSError:
            pass
        return True, ""
    try:
        with open(note_path, "w", encoding="utf-8") as f:
            json.dump({"t": now, "tries": note.get("tries", 0) + 1, "error": error}, f, ensure_ascii=False)
    except OSError:
        pass
    return False, error


def task_title(path, name):
    """Le titre court d'une tâche : la première ligne « # Tâche : … » de son fichier, si elle en a un."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()[:6]
    except OSError:
        return ""
    for line in lines:
        if line.startswith("# "):
            title = line[2:].strip()
            m = re.match(r"(?:Tâche|Tache|Task)\s*:\s*", title, re.I)  # i18n-ok : « # Tâche : » (fr) ou « # Task: » (en)
            if m:  # le deux-points est exigé : « # Tasks page » garde son titre entier
                title = title[m.end():].strip()
            if title and title.lower() != name.lower() and not title.startswith("<"):
                return title[:120]
            return ""
    return ""


def last_said(session_id, claude_home):
    """(dernière phrase dite par la session, heure de sa dernière activité), lues dans sa conversation."""
    if not session_id:
        return "", None
    files = glob.glob(os.path.join(claude_home, "projects", "*", session_id + ".jsonl"))
    if not files:
        return "", None
    try:
        st = os.stat(files[0])
        with open(files[0], "rb") as fh:
            fh.seek(max(0, st.st_size - 300000))
            tail = fh.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return "", None
    for line in reversed(tail):
        if '"assistant"' not in line:
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("type") != "assistant" or d.get("isSidechain"):
            continue
        for block in reversed((d.get("message") or {}).get("content") or []):
            if isinstance(block, dict) and block.get("type") == "text" and (block.get("text") or "").strip():
                return " ".join(block["text"].split())[:200], st.st_mtime
    return "", st.st_mtime


def tokens_for(session_id, claude_home, cache, seen):
    """Somme des tokens d'une session et de ses sous-agents, lue dans les transcripts locaux."""
    if not session_id:
        return None
    base = os.path.join(claude_home, "projects", "*")
    files = glob.glob(os.path.join(base, session_id + ".jsonl"))
    files += glob.glob(os.path.join(base, session_id, "subagents", "**", "*.jsonl"), recursive=True)
    if not files:
        return None
    total = {"in": 0, "out": 0, "cache_read": 0, "cache_write": 0}
    for f in files:
        try:
            st = os.stat(f)
        except OSError:
            continue
        seen.add(f)
        sig = [st.st_mtime, st.st_size]
        c = cache.get(f)
        if not c or c.get("sig") != sig:
            per = {}
            try:
                with open(f, encoding="utf-8", errors="replace") as fh:
                    for line in fh:
                        if '"usage"' not in line:
                            continue
                        try:
                            d = json.loads(line)
                        except ValueError:
                            continue
                        m = d.get("message")
                        if isinstance(m, dict) and isinstance(m.get("usage"), dict):
                            per[m.get("id") or len(per)] = m["usage"]
            except OSError:
                continue
            sums = {"in": 0, "out": 0, "cache_read": 0, "cache_write": 0}
            for u in per.values():
                sums["in"] += u.get("input_tokens") or 0
                sums["out"] += u.get("output_tokens") or 0
                sums["cache_read"] += u.get("cache_read_input_tokens") or 0
                sums["cache_write"] += u.get("cache_creation_input_tokens") or 0
            c = {"sig": sig, "sums": sums}
            cache[f] = c
        for k in total:
            total[k] += c["sums"][k]
    return total


LOCAL_OUT = ("<local-command-stdout>", "<local-command-stderr>")
BACK_LIMIT = 8 << 20  # octets relus au plus depuis la fin d'un fichier


def lines_back(path, limit=BACK_LIMIT, block=256 << 10):
    """Les lignes non vides d'un fichier, de la dernière à la première, sans lire plus de limit octets depuis la fin.
    Une ligne coupée par cette limite n'est pas rendue."""
    with open(path, "rb") as f:
        end = pos = f.seek(0, 2)
        rest = b""
        while pos > 0 and end - pos < limit:
            n = min(block, pos)
            pos -= n
            f.seek(pos)
            parts = (f.read(n) + rest).split(b"\n")
            rest = parts.pop(0)  # le début de la première ligne est peut-être plus haut
            for line in reversed(parts):
                if line.strip():
                    yield line
        if pos == 0 and rest.strip():
            yield rest


def ended_on_command(session_id, claude_home):
    """Vrai si la conversation se termine sur la sortie d'une commande « / » locale, sans rien après : ni réponse du
    modèle, ni message. Les lignes de service, les notes pour le modèle, les pièces jointes (après /compact, elles
    pèsent souvent plusieurs centaines de Ko) et les autres lignes système sont sautées."""
    if not session_id:
        return False
    for path in glob.glob(os.path.join(claude_home, "projects", "*", session_id + ".jsonl")):
        try:
            for line in lines_back(path):
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(o, dict) or o.get("isSidechain"):
                    continue
                kind = o.get("type")
                if kind == "assistant":
                    return False
                if kind == "system":
                    if o.get("subtype") == "local_command":
                        return str(o.get("content") or "").lstrip().startswith(LOCAL_OUT)
                    continue  # durée d'un tour, erreur d'API, bord de compaction… : on remonte
                if kind == "user" and not o.get("isMeta") and not o.get("isCompactSummary"):
                    content = (o.get("message") or {}).get("content")
                    return isinstance(content, str) and content.lstrip().startswith(LOCAL_OUT)
                # pièces jointes, lignes de service : on remonte
        except OSError:
            continue
        return False
    return False


def job_last_state(job_id, claude_home):
    """Le dernier état noté dans le fil du job (~/.claude/jobs/<id>/timeline.jsonl) et son instant, ou (None, 0).
    Claude Code y note chaque étape d'un tour et, le plus souvent, sa fin (done, blocked) ; ni un arrêt ni une commande
    « / » locale n'y écrivent."""
    if not job_id:
        return None, 0
    try:
        for line in lines_back(os.path.join(claude_home, "jobs", job_id, "timeline.jsonl"), limit=1 << 20):
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if isinstance(o, dict) and o.get("state"):
                return o["state"], epoch(o.get("at")) or 0
    except OSError:
        pass
    return None, 0


RESUME_WORDS = ("la pause est levée", "the pause is lifted")  # i18n-ok : lit les deux langues ; le message de reprise (« La pause est levée : reprends… »), fr ou en


def soft_since(coord):
    """L'heure du début d'une pause douce (coord/pause.sh --soft écrit « soft » dans PAUSED), 0 sinon."""
    path = os.path.join(coord, "PAUSED")
    try:
        with open(path, encoding="utf-8") as f:
            soft = f.read(4) == "soft"
        return os.path.getmtime(path) if soft else 0
    except OSError:
        return 0


def resume_seen(session_id, claude_home, since):
    """Vrai si la conversation montre, après l'instant since, le message de reprise d'une pause : un message reçu (de
    toi, du front, ou du coordinateur par message entre sessions) qui dit « la pause est levée ». Les résumés de
    compaction et les notes pour le modèle ne comptent pas : ils peuvent redire un ancien message."""
    if not session_id or not since:
        return False
    for path in glob.glob(os.path.join(claude_home, "projects", "*", session_id + ".jsonl")):
        try:
            for line in lines_back(path):
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(o, dict):
                    continue
                at = epoch(o.get("timestamp"))
                if at is None:
                    continue
                if at <= since:
                    return False  # on est remonté avant la marque
                if o.get("type") != "user" or o.get("isSidechain") or o.get("isCompactSummary"):
                    continue
                origin, message = o.get("origin"), o.get("message")
                if o.get("isMeta") and not (isinstance(origin, dict) and origin.get("kind") == "peer"):
                    continue
                content = message.get("content") if isinstance(message, dict) else None
                if isinstance(content, list):
                    content = " ".join(str(b.get("text") or "") for b in content if isinstance(b, dict) and b.get("type") == "text")
                if any(w in " ".join(str(content or "").split()).lower() for w in RESUME_WORDS):
                    return True
        except OSError:
            continue
        return False
    return False


def state_before_command(job_id, claude_home, seen, last_pass):
    """L'état qu'avait une session avant la commande « / » qui l'a remise à « working » : (état, nouveau) ou None.
    seen est l'état vu au passage précédent, fait à l'instant last_pass (0 s'il n'y en a pas eu). nouveau dit si le
    tour a fini depuis ce passage : sinon, le changement d'état n'apprend rien et n'est pas un événement.
    None : on ne sait pas (un tour depuis le passage précédent, puis un arrêt), la session reste « working »."""
    noted, at = job_last_state(job_id, claude_home)
    if not last_pass or at > last_pass:  # le fil est plus récent que ce qu'on a vu
        return (noted, True) if noted in ("done", "blocked") else None
    if seen in ("done", "blocked", "failed", "stopped"):
        return seen, False
    if noted in ("done", "blocked"):  # fini avant le passage précédent, qui l'a vue déjà après la commande
        return noted, False
    return None


def last_activity(session_id, claude_home):
    """L'instant de la dernière trace de travail d'une session : sa dernière ligne datée, ou la dernière écriture d'un
    de ses agents. La date du fichier ne suffit pas : Claude Code y ajoute des lignes de service sans que rien n'avance."""
    best = 0.0
    if not session_id:
        return best
    for path in glob.glob(os.path.join(claude_home, "projects", "*", session_id + ".jsonl")):
        try:
            with open(path, "rb") as f:
                f.seek(0, 2)
                f.seek(max(0, f.tell() - 300000))
                tail = f.read().decode("utf-8", "replace").splitlines()
        except OSError:
            continue
        for line in reversed(tail):
            if '"timestamp"' not in line:
                continue
            try:
                at = epoch(json.loads(line).get("timestamp"))
            except ValueError:
                continue
            if at:
                best = max(best, at)
                break
        base = os.path.join(os.path.dirname(path), session_id)
        for sub in ("subagents", "workflows"):
            for item in glob.glob(os.path.join(base, sub, "**", "*"), recursive=True):
                try:
                    st = os.stat(item)
                except OSError:
                    continue
                if not os.path.isdir(item):
                    best = max(best, st.st_mtime)
    return best


_PS = {}
CPU_SPAN = 1.0  # secondes entre les deux relevés de /proc, sous Linux


def proc_ticks(proc="/proc"):
    """{pid: (parent, temps de processeur utilisé, en tics)} d'après /proc/<pid>/stat."""
    out = {}
    for entry in os.listdir(proc):
        if not entry.isdigit():
            continue
        try:
            with open(os.path.join(proc, entry, "stat"), "rb") as f:
                # le nom du programme peut contenir des espaces et des parenthèses : on repart de la dernière
                bits = f.read().rsplit(b")", 1)[1].split()
            out[int(entry)] = (int(bits[1]), int(bits[11]) + int(bits[12]))  # utime + stime
        except (OSError, IndexError, ValueError):
            continue  # parti entre-temps
    return out


def cpu_rows():
    """{pid: (parent, % de processeur)}. Sous Linux, le %cpu de ps est une moyenne depuis le lancement du processus (un
    enfant figé ne serait signalé qu'après des heures) : on mesure l'usage sur une seconde. macOS garde ps."""
    rows = {}
    if sys.platform.startswith("linux"):
        try:
            first, start = proc_ticks(), time.monotonic()
            time.sleep(CPU_SPAN)
            second, span = proc_ticks(), time.monotonic() - start
            per_tick = 100.0 / os.sysconf("SC_CLK_TCK") / span
        except (OSError, ValueError, ZeroDivisionError):
            return rows
        for pid, (parent, ticks) in second.items():
            rows[pid] = (parent, max(0, ticks - first.get(pid, (0, 0))[1]) * per_tick)
        return rows
    rc, out = run(["ps", "-axo", "pid=,ppid=,%cpu="], timeout=20)
    for line in out.splitlines() if rc == 0 else []:
        bits = line.split()
        if len(bits) == 3:
            try:
                rows[int(bits[0])] = (int(bits[1]), float(bits[2].replace(",", ".")))
            except ValueError:
                pass
    return rows


def cpu_of(pid):
    """Part de processeur que prennent, à l'instant, un processus et tous ceux qu'il a lancés. 100 si on ne peut pas le
    savoir : dans le doute, on ne signale personne."""
    if not pid:
        return 100.0
    if "rows" not in _PS:
        _PS["rows"] = cpu_rows()
    rows = _PS["rows"]
    if not rows or int(pid) not in rows:
        return 100.0
    kids = {}
    for child, (parent, _cpu) in rows.items():
        kids.setdefault(parent, []).append(child)
    total, todo, seen = 0.0, [int(pid)], set()
    while todo:
        cur = todo.pop()
        if cur in seen:
            continue
        seen.add(cur)
        total += rows.get(cur, (0, 0.0))[1]
        todo.extend(kids.get(cur, []))
    return total


def group_of(c):  # i18n-ok : les groupes rendus sont des identifiants d'overview.json
    pr = c.get("pr") or {}
    state = c.get("state")
    if c.get("resolved") or c.get("cleaned") or pr.get("state") in ("MERGED", "CLOSED"):
        return "Résolu"  # i18n-ok : identifiant
    # Interrompu par une pause du projet (fichier PAUSED de l'enfant) : il attend qu'on le relance, il n'est ni inactif
    # ni arrêté par accident. S'il travaille quand même, ou s'il attend une réponse, c'est ce qui prime.
    if c.get("paused") and state not in ("working", "blocked", "failed") and not c.get("ask"):
        return "En pause"
    # Il attend la fusion d'autres PR (fichier WAIT) : le superviseur les suit, puis le coordinateur le relance.
    waits = c.get("waits")
    if c.get("yours"):  # arrêté par toi : ni la fusion attendue ni son échec ne le font relancer par le coordinateur
        state, waits = "stopped", None
    if waits in ("pending", "merged") and state not in ("working", "failed") and not c.get("ask"):
        return "Attend une autre PR"  # i18n-ok : identifiant
    if waits in ("closed", "late") and state != "working":  # la suite n'est plus toute tracée : à toi de voir
        return "En attente de toi"  # i18n-ok : identifiant
    if state in ("blocked", "failed") or c.get("ask"):
        return "En attente de toi"  # i18n-ok : identifiant
    if state == "working":
        return "En cours"
    if pr.get("state") == "OPEN":
        if c.get("mergeError"):
            return "En attente de toi"  # i18n-ok : identifiant
        if c.get("autoMerge") and pr.get("checks") != "échec" and pr.get("review") != "CHANGES_REQUESTED":  # i18n-ok : identifiant
            return "En cours de fusion"
        return "En cours de fusion" if pr.get("review") == "APPROVED" else "Prêt pour relecture"  # i18n-ok : identifiant
    if state == "stopped":
        return "Arrêté"  # i18n-ok : identifiant
    if state is None:
        return "Pas encore lancé"  # i18n-ok : identifiant
    return "Inactif"


def accounts_info(cfg):
    """Comptes enregistrés et leur limite hebdomadaire, lus par l'outil des comptes (claude-swap). None si indisponible."""
    front_sh = cfg.get("FRONT_SH") or ""
    tool = os.path.join(os.path.dirname(front_sh), "accounts.py") if front_sh else ""
    if not tool or not os.path.isfile(tool):
        return None
    try:
        r = subprocess.run([sys.executable, tool, "list"], capture_output=True, timeout=75)
        data = json.loads(r.stdout.decode("utf-8", "replace") or "{}")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    return data if isinstance(data, dict) else None


def epoch(iso):
    try:
        return datetime.datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
    except (ValueError, TypeError):
        return None


def session_listed(sid):
    rc, out = run(["claude", "agents", "--json", "--all"])
    start = out.find("[")
    if rc != 0 or start < 0:
        return True  # dans le doute, on considère qu'elle est encore là
    try:
        return any(isinstance(x, dict) and x.get("id") == sid for x in json.loads(out[start:]))
    except ValueError:
        return True


def clean_session(child, final_path, now):
    """Supprime la session d'un enfant et son dossier de travail, si Claude Code le juge sûr.

    On n'utilise jamais les options qui forcent : s'il reste du travail non committé ou
    non poussé, Claude Code refuse et rien n'est supprimé. La conversation reste sur le disque.
    """
    final = {
        "cleaned_at": datetime.datetime.fromtimestamp(now).isoformat(timespec="seconds"),
        "id": child.get("id"),
        "sessionId": child.get("sessionId"),
        "startedAt": child.get("startedAt"),
        "tokens": child.get("tokens"),
        "last": child.get("last"),
        "activeAt": child.get("activeAt"),
        "pr": (child.get("pr") or {}).get("url"),
    }
    try:
        r = subprocess.run(["claude", "rm", child["id"]], capture_output=True, timeout=120)
        rc = r.returncode
        msg = (r.stdout + b"\n" + r.stderr).decode("utf-8", "replace")
    except (OSError, subprocess.TimeoutExpired) as exc:
        rc, msg = 1, str(exc)
    msg = " ".join(msg.split())[:400]
    if rc != 0 or session_listed(child["id"]):
        return False, msg or _("deletion refused")
    # Un enfant relancé dans un autre mode laisse d'anciennes sessions du même nom : on les retire aussi.
    for old in child.get("older") or []:
        try:
            subprocess.run(["claude", "rm", old], capture_output=True, timeout=120)
        except (OSError, subprocess.TimeoutExpired):
            pass
    try:
        with open(final_path, "w", encoding="utf-8") as f:
            json.dump(final, f, ensure_ascii=False, indent=1)
    except OSError:
        pass
    return True, msg


def notify(title, message):
    if sys.platform != "darwin":
        return
    script = ["osascript", "-e", "on run argv", "-e",
              "display notification (item 1 of argv) with title (item 2 of argv)", "-e", "end run",
              message, title]
    try:
        subprocess.run(script, capture_output=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        pass


def short(n):
    if n >= 1000000:
        mod = _I18N["mod"]
        return ("%s M" % mod.decimal(n / 1000000.0)) if mod else "%.1f M" % (n / 1000000.0)
    if n >= 1000:
        return "%d k" % round(n / 1000.0)
    return str(n)


def hours_minutes(h, m):
    mod = _I18N["mod"]
    return mod.hours_minutes(h, m) if mod else "%d h %02d min" % (h, m)


def when(ts):
    try:
        if lang_code() == "en":
            return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
        return datetime.datetime.fromtimestamp(ts).strftime("%d/%m %H:%M")
    except (OverflowError, OSError, ValueError, TypeError):
        return ""


CSS = """
:root{--bg:#f6f5f2;--card:#fff;--ink:#1d1c1a;--mute:#6b6862;--line:#e3e0d9;--ok:#2e7d4f;--warn:#a05f00;--bad:#b3261e;--info:#2b5fa8}
@media (prefers-color-scheme:dark){:root{--bg:#161614;--card:#1f1f1c;--ink:#ecebe6;--mute:#9a978f;--line:#33322e;--ok:#6fcf97;--warn:#f2b55a;--bad:#f28b82;--info:#8ab4f8}}
*{box-sizing:border-box}
body{margin:0;padding:24px 16px;background:var(--bg);color:var(--ink);font:15px/1.45 -apple-system,BlinkMacSystemFont,system-ui,"Segoe UI",sans-serif}
main{max-width:1000px;margin:0 auto}
h1{font-size:22px;margin:0 0 4px}
.sub{color:var(--mute);margin:0 0 20px}
.bar{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:8px}
.meter{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px;min-width:180px;flex:1}
.meter b{font-size:20px;font-variant-numeric:tabular-nums}
.meter span{color:var(--mute);display:block;font-size:13px}
.track{height:6px;border-radius:3px;background:var(--line);margin-top:8px;overflow:hidden}
.fill{height:100%;background:var(--info)}
.fill.hot{background:var(--bad)}
h2{font-size:13px;text-transform:uppercase;letter-spacing:.06em;color:var(--mute);margin:24px 0 8px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px;margin-bottom:8px}
.row{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;align-items:baseline}
.name{font-weight:600}
.goal{color:var(--mute);margin:4px 0 0}
.meta{color:var(--mute);font-size:13px;margin:6px 0 0;font-variant-numeric:tabular-nums}
.tag{display:inline-block;border:1px solid var(--line);border-radius:999px;padding:1px 8px;font-size:12px;margin-left:6px;color:var(--mute);white-space:nowrap}
.tag.bad{color:var(--bad);border-color:var(--bad)}
.tag.ok{color:var(--ok);border-color:var(--ok)}
.tag.warn{color:var(--warn);border-color:var(--warn)}
.banner{border:1px solid var(--warn);color:var(--warn);border-radius:10px;padding:10px 14px;margin-bottom:16px}
.empty{color:var(--mute)}
a{color:var(--info)}
"""


def ci_text(checks):
    """Le libellé d'une valeur de pr.checks (identifiants : aucune, échec, en cours, ok)."""
    if checks == "aucune":  # i18n-ok : identifiant
        return p_("ci", "none")
    if checks == "échec":  # i18n-ok : identifiant
        return p_("ci", "failed")
    if checks == "en cours":  # i18n-ok : identifiant
        return p_("ci", "running")
    return p_("ci", "ok") if checks == "ok" else str(checks)


def pct_text(value):
    mod = _I18N["mod"]
    return mod.percent(value) if mod else "%s%%" % value


def render(project, children, limits, source, accounts, usage_age, paused, cli_ok, now):
    e = html.escape
    out = ['<!doctype html><html lang="%s"><head><meta charset="utf-8">' % lang_code(),
           '<meta http-equiv="refresh" content="30">',
           '<meta name="viewport" content="width=device-width, initial-scale=1">',
           "<title>%s</title><style>%s</style></head><body><main>" % (e(_("Project %s") % project), CSS),
           "<h1>%s</h1>" % e(_("Project %s") % project),
           '<p class="sub">%s</p>' % e(_("Updated %s. This page refreshes by itself.") % when(now))]
    if paused:
        out.append('<div class="banner">%s</div>' % e(_("Project paused: no child can be launched. Resume with coord/resume.sh.")))
    if not cli_ok:
        out.append('<div class="banner">%s</div>' % _("The “claude agents” command does not respond: the session state is not up to date."))
    out.append('<div class="bar">')
    out.append("<!--limits:start-->")
    # Un abonnement Ultra n'a qu'une limite hebdomadaire : elle est toujours affichée.
    # La fenêtre de 5 heures n'apparaît que si le compte en signale une.
    for key, label, always in (("seven_day", N_("Weekly limit"), True), ("five_hour", N_("5-hour window"), False)):
        w = limits.get(key) or {}
        pct = w.get("used_percentage")
        if pct is None:
            if always:
                out.append('<div class="meter"><span>%s</span><b>?</b><span>%s</span></div>' % (e(_(label)), e(_("no measurement yet"))))  # i18n-ok : libellé venu de N_()
            continue
        reset = when(w.get("resets_at")) if w.get("resets_at") else ""
        title = e(_(label)) + ((" · " + e(source)) if source else "")  # i18n-ok : libellé venu de N_()
        out.append('<div class="meter"><span>%s</span><b>%s</b><span>%s</span>'
                   '<div class="track"><div class="fill%s" style="width:%d%%"></div></div></div>'
                   % (title, pct_text(round(pct)), e(_("reset on %s") % reset) if reset else "",
                      " hot" if pct >= 80 else "", max(0, min(100, round(pct)))))
    out.append("<!--limits:end-->")
    total_out = sum((c.get("tokens") or {}).get("out", 0) for c in children)
    out.append('<div class="meter"><span>%s</span><b>%d</b><span>%s</span></div>'
               % (e(_("Children")), len(children), e(_("%s output tokens in total") % short(total_out))))
    out.append("</div>")
    out.append("<!--usage-notes:start-->")
    if source:
        out.append('<p class="sub">%s</p>' % e(_("Usage of the active account, read by claude-swap.")))
    elif usage_age is not None:
        out.append('<p class="sub">%s</p>' % e(_("Usage read %d min ago in the coordinator session.") % (usage_age // 60)))
    if len(accounts) > 1 or (accounts and not source):
        out.append("<h2>%s</h2>" % e(_("Weekly limit per account")))
        for a in accounts:
            pct = a.get("weekPct")
            tags = '<span class="tag ok">%s</span>' % e(p_("overview", "active")) if a.get("active") else ""
            if a.get("plan"):
                tags += '<span class="tag">%s</span>' % e(str(a["plan"]))
            if pct is None:
                body = '<p class="meta">%s</p>' % e(_("no measurement"))
            else:
                reset = when(epoch(a.get("weekResetsAt"))) if a.get("weekResetsAt") else ""
                body = ('<p class="meta">%s%s%s</p><div class="track"><div class="fill%s" style="width:%d%%"></div></div>'
                        % (pct_text(round(pct)), (" · " + e(_("reset on %s") % reset)) if reset else "",
                           (" · " + e(_("last known measurement"))) if a.get("stale") else "",
                           " hot" if pct >= 80 else "", max(0, min(100, round(pct)))))
            out.append('<div class="card"><div class="row"><span class="name">%s</span><span>%s</span></div>%s</div>'
                       % (e(_("Account %s · %s") % (a.get("number"), a.get("label") or "")), tags, body))
    out.append("<!--usage-notes:end-->")
    if not children:
        out.append('<p class="empty">%s</p>' % _("No child yet."))
    for g in GROUPS:
        rows = [c for c in children if c["group"] == g]  # i18n-ok : identifiants de groupe
        if not rows:
            continue
        out.append("<h2>%s (%d)</h2>" % (e(_(GROUP_LABELS[g])), len(rows)))  # i18n-ok : libellé venu de N_()
        for c in rows:
            tags = ""
            if c.get("waitingFor"):
                tags += '<span class="tag bad">%s</span>' % e(c["waitingFor"])
            if c.get("state") == "failed":
                tags += '<span class="tag bad">%s</span>' % e(p_("overview", "failed"))
            for w in c.get("waitsOn") or []:
                done = w.get("state") == "MERGED"
                tags += '<span class="tag %s">%s %s</span>' % ("ok" if done else "warn", e(_("merged:") if done else _("waiting for")),
                                                               e(pr_label(w)))
            pr = c.get("pr")
            if pr:
                cls = {"échec": "bad", "ok": "ok", "en cours": "warn"}.get(pr["checks"], "")  # i18n-ok : identifiants
                tags += '<span class="tag %s">%s</span>' % (cls, e(_("CI: %s") % ci_text(pr["checks"])))
                if pr.get("review") == "CHANGES_REQUESTED":
                    tags += '<span class="tag bad">%s</span>' % e(_("requested changes"))
                elif pr.get("review") == "APPROVED":
                    tags += '<span class="tag ok">%s</span>' % e(_("approved"))
                if pr.get("draft"):
                    tags += '<span class="tag">%s</span>' % e(_("draft"))
            out.append('<div class="card"><div class="row"><span class="name">%s</span><span>%s</span></div>'
                       % (e(c["name"]), tags))
            if c.get("goal"):
                out.append('<p class="goal">%s</p>' % e(c["goal"]))
            bits = []
            if c.get("repo"):
                bits.append(e(_("repository %s") % c["repo"]))
            if pr:
                bits.append('<a href="%s">PR #%s</a>' % (e(pr["url"]), e(str(pr.get("number") or ""))))
            t = c.get("tokens")
            if t:
                bits.append(e(_("%s output tokens, %s read from cache") % (short(t["out"]), short(t["cache_read"]))))
            if c.get("startedAt"):
                bits.append(e(_("launched on %s") % when(c["startedAt"] / 1000.0)))
            if c.get("id"):
                bits.append("claude attach " + e(c["id"]))
            if c.get("cleaned"):
                bits.append(e(_("session deleted")))
            if bits:
                out.append('<p class="meta">%s</p>' % " · ".join(bits))
            out.append("</div>")
    out.append("</main></body></html>")
    return "\n".join(out)


BRIEF_RESOLVED = 10  # enfants résolus gardés dans overview.brief.json : les plus récents


def brief(state):
    """L'état pour le coordinateur : les enfants pas encore résolus, et seulement les BRIEF_RESOLVED derniers résolus.
    L'historique complet reste dans overview.json ; resolved_hidden dit combien sont laissés de côté."""
    kids = state.get("children") or []
    done = [c for c in kids if c.get("group") == "Résolu"]  # i18n-ok : identifiant (groupe)

    def when(c):
        at, started = c.get("activeAt"), c.get("startedAt")
        if isinstance(at, (int, float)) and not isinstance(at, bool):
            return float(at)
        return started / 1000.0 if isinstance(started, (int, float)) and not isinstance(started, bool) else 0.0
    recent = {id(c) for c in sorted(done, key=when, reverse=True)[:BRIEF_RESOLVED]}
    shown = [c for c in kids if c.get("group") != "Résolu" or id(c) in recent]  # i18n-ok : identifiant (groupe)
    return dict(state, children=shown, resolved_hidden=len(done) - len(recent))


def launch_info(cfg, now):
    """Le seuil de lancement calculé par le front (launch.json), s'il est lisible et récent (moins de 15 min), sinon None."""
    try:
        front_sh = cfg.get("FRONT_SH") or ""
        front = cfg.get("FRONT_DIR") or (os.path.join(os.path.dirname(os.path.dirname(front_sh)), "_front") if front_sh else "")
        d = read_json(os.path.join(front, "launch.json"), None) if front else None
        at = d.get("at") if isinstance(d, dict) else None
        if isinstance(at, (int, float)) and not isinstance(at, bool) and -120 <= now - at < 900:  # `at` peut être de la passe en cours
            return d
    except Exception:
        pass
    return None


PASS_WAIT = 60  # secondes laissées à un autre passage pour finir
PASS_BUSY = 75  # code de sortie d'un « --clean » qui n'a rien fait parce qu'un autre passage tourne encore (lu par le front)


def lock_pass(coord):
    """Un seul passage à la fois (il fusionne des PR et relance des enfants). Rend le fichier verrouillé, à garder ouvert
    jusqu'à la fin ; les programmes lancés n'en héritent pas. None : un autre passage tourne encore après PASS_WAIT."""
    f = open(os.path.join(coord, "overview.lock"), "a")
    end = time.monotonic() + PASS_WAIT
    while True:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return f
        except OSError:
            if time.monotonic() >= end:
                f.close()
                return None
            time.sleep(0.2)


def main():
    # overview.py <racine>                 : une passe normale
    # overview.py <racine> --clean         : idem, et retente la suppression des enfants dont la PR est fusionnée
    # overview.py <racine> --clean <nom>   : supprime la session de cet enfant, quelle que soit sa PR
    args = sys.argv[1:]
    force_clean, target = False, None
    if "--clean" in args:
        i = args.index("--clean")
        force_clean = True
        target = args[i + 1] if len(args) > i + 1 else None
        args = args[:i]
    root = os.path.abspath(args[0]) if args else os.getcwd()
    cfg = config(root)
    use_i18n(cfg)
    coord = cfg["COORD_DIR"]
    os.makedirs(coord, exist_ok=True)
    lock = lock_pass(coord)  # tenu jusqu'à la fin du processus
    if lock is None:
        if force_clean:  # demandé à la main ou par le front : dire pourquoi rien n'a été supprimé
            print(_("Another pass of the supervisor is still running: nothing was deleted, try again in a minute."))
            sys.exit(PASS_BUSY)
        return
    auto_clean = cfg.get("AUTO_CLEAN", "on") == "on"
    auto_merge = cfg.get("AUTO_MERGE", "off") == "on"
    paused = os.path.exists(os.path.join(coord, "PAUSED"))
    asks = pending_asks(cfg, root)
    target_seen = False
    claude_home = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    state_path = os.path.join(coord, "overview-state.json")
    state = read_json(state_path, {})
    prev = state.get("children") or {}
    try:  # l'instant du passage précédent
        last_pass = float(state.get("at") or (os.path.getmtime(state_path) if state else 0))
    except (OSError, TypeError, ValueError):
        last_pass = 0
    tok_cache = state.get("tokens") or {}
    pr_cache = state.get("prs") or {}
    now = time.time()

    # Pause douce trop longue : ceux qui travaillent encore sont arrêtés, comme par coord/pause.sh --finish. Personne
    # d'autre ne le ferait : pendant une pause, aucune tâche programmée ne tourne et aucun événement ne réveille le
    # coordinateur.
    soft = soft_since(coord) if paused else 0
    if soft and now - soft >= SOFT_WAIT:
        rc, out = run_all(["bash", os.path.join(root, "coord", "pause.sh"), "--finish"], timeout=180)
        print(_("Soft pause longer than %d min: coord/pause.sh --finish %s. %s")
              % (SOFT_WAIT // 60, p_("pause finish", "done") if rc == 0 else p_("pause finish", "failed"), out[-300:]))
        paused = os.path.exists(os.path.join(coord, "PAUSED"))

    sess = sessions(root)
    cli_ok = sess is not None
    # L'heure de la dernière lecture réussie : une passe qui n'a pas pu lire les sessions répète ce que disait celle-là.
    read_at = time.time() if cli_ok else state.get("sessions_at") or 0
    cdir = os.path.join(coord, "children")
    names = []
    if os.path.isdir(cdir):
        names = sorted(d for d in os.listdir(cdir) if d != "_template" and os.path.isdir(os.path.join(cdir, d)))

    children, sigs, events, seen_files = [], {}, [], set()
    try:  # minutes sans rien produire avant de signaler un enfant « en cours » (STALL_MINUTES dans coord/config.env)
        stall_after = max(10, int(str(cfg.get("STALL_MINUTES") or 45).strip("'\"")))
    except ValueError:
        stall_after = 45
    for name in names:
        d = os.path.join(cdir, name)
        before = prev.get(name) or {}
        s = (sess or {}).get(name)
        url = ""
        try:
            with open(os.path.join(d, "PR"), encoding="utf-8") as f:
                url = (f.read().strip().splitlines() or [""])[0].strip()
        except OSError:
            pass
        pr = pr_cached(url, pr_cache, now) if url else None
        child = {
            "name": name,
            "title": task_title(os.path.join(d, "TASK.md"), name),
            "repo": first_after(os.path.join(d, "TASK.md"), ("## Dépôt", "## Repository")),  # i18n-ok : titres de TASK.md
            "goal": first_after(os.path.join(d, "TASK.md"), ("## Objectif", "## Goal")),  # i18n-ok : titres de TASK.md
            "state": s.get("state") if s else (before.get("state") if not cli_ok else None),
            "status": s.get("status") if s else None,
            "waitingFor": s.get("waitingFor") if s else None,
            "id": s.get("id") if s else None,
            "sessionId": s.get("sessionId") if s else None,
            "startedAt": s.get("startedAt") if s else None,
            "older": s.get("older") if s else [],
            "pr": pr,
            "resolved": os.path.exists(os.path.join(d, "RESOLVED")),
            # Marque posée par coord/pause.sh : la tâche a été interrompue par une pause du projet. Elle ne tombe que sur
            # le message de reprise (voir plus bas).
            "paused": os.path.exists(os.path.join(d, "PAUSED")),
        }
        # Une commande « / » locale l'a remise à « working » : on reprend l'état d'avant (fini, en attente de toi,
        # arrêté…). Sans cela, un enfant qui avait fini resterait « En cours » et sa PR ne serait pas fusionnée.
        hushed = False
        if s and s.get("afterCommand"):
            got = state_before_command(child["id"], claude_home, before.get("state"), last_pass)
            if got:
                child["state"], hushed = got[0], not got[1]
        child["tokens"] = tokens_for(child["sessionId"], claude_home, tok_cache, seen_files)
        child["last"], child["activeAt"] = last_said(child["sessionId"], claude_home)

        # Enfant en pause (marque PAUSED de coord/pause.sh). La pause ne tombe que sur le message de reprise : sa
        # conversation montre « La pause est levée… » (du front, du coordinateur ou de toi) après la date de la marque, que
        # coord/resume.sh met à l'heure de la levée. Toute autre activité la laisse en place : un réveil pour lui écrire,
        # une copie de session après un changement de mode, la fin du tour commencé avant la pause. Tant qu'elle est là,
        # il n'est jamais tenu pour fini et sa PR n'est pas fusionnée. Sans session, ou sa PR fusionnée ou fermée, il
        # n'y a plus rien à reprendre : elle tombe aussi.
        # lifted : la pause tombe pendant ce passage. L'état des sessions a été lu au début du passage, peut-être avant
        # l'arrivée du message : « fini » peut être la fin du tour d'avant la reprise. Il n'est donc pas tenu pour fini
        # avant le passage suivant, qui lira un état postérieur au message.
        held, resuming = os.path.join(d, "PAUSED"), os.path.join(d, "RESUMING")
        lifted = False
        if child["paused"]:
            try:
                since = os.path.getmtime(held)
            except OSError:
                since = 0
            over = (cli_ok and not s) or child["resolved"] or (pr or {}).get("state") in ("MERGED", "CLOSED")
            if over or (not paused and since and resume_seen(child["sessionId"], claude_home, since)):
                for mark in (held, resuming):
                    try:
                        os.remove(mark)
                    except OSError:
                        pass
                child["paused"], lifted = False, not over
        # RESUMING (posée par le front ou coord/resume-child.sh --paused, qui y écrivent « front », « coord » ou
        # « coord-wait » : relance qui attend la fin de son tour) dit seulement qu'une relance est demandée : le front ne
        # la propose plus pendant RESUME_WAIT. Tant que l'enfant est dans le tour commencé avant la pause, sa relance
        # attend la fin de ce tour : la demande reste fraîche.
        try:
            asked = os.path.getmtime(resuming)
        except OSError:
            asked = 0
        if asked and child["paused"] and child["state"] in ("working", "blocked"):
            try:
                os.utime(resuming, None)
                asked = now
            except OSError:
                pass
        if asked and (not child["paused"] or now - asked >= RESUME_WAIT):
            try:
                os.remove(resuming)
            except OSError:
                pass
            asked = 0
        child["resuming"] = bool(asked)
        resume_by = ""
        if asked:
            try:
                with open(resuming, encoding="utf-8") as f:
                    resume_by = f.read(16).strip()
            except OSError:
                pass

        # Marque « tâche terminée » : elle évite de relancer comme interrompu un enfant qui avait fini.
        done_marker = os.path.join(d, "DONE")
        try:
            # En pause, un enfant « terminé » a seulement fini son tour à un point sûr : pas de marque. Pause levée à ce
            # passage : son état « terminé » peut dater d'avant le message de reprise, on attend le passage suivant.
            if child["state"] == "done" and not child["paused"] and not lifted and not os.path.exists(done_marker):
                open(done_marker, "w").close()
            elif child["state"] == "working" and child["status"] == "busy" and os.path.exists(done_marker):
                os.remove(done_marker)
        except OSError:
            pass

        # Marque « arrêté par toi » (posée par le front, lue par coord/resume-child.sh --all) : elle tombe dès qu'il est
        # reparti. Une minute de marge : la liste des sessions de ce passage peut dater d'avant l'arrêt. Une session en
        # échec que tu arrêtes reste « en échec » : la marque y vaut aussi.
        by_hand = os.path.join(d, "STOPPED")
        try:
            if cli_ok and s and child["state"] not in ("stopped", "failed") and now - os.path.getmtime(by_hand) > 60:
                os.remove(by_hand)
        except OSError:
            pass
        child["yours"] = child["state"] in ("stopped", "failed") and not child["paused"] and os.path.exists(by_hand)

        # Les PR qu'il attend avant de reprendre. pending : l'une n'est pas encore fusionnée ; merged : toutes le sont,
        # le coordinateur doit le relancer ; closed : l'une a été fermée sans fusion, il faut décider de la suite ;
        # late : fusionnées depuis plus de WAIT_GRACE sans qu'il ait repris, c'est de nouveau à toi de voir.
        waits = waits_of(d, pr_cache, now)
        child["waitsOn"], child["waits"], child["waitsAt"] = waits or None, None, None
        if waits:
            states = [w["state"] for w in waits]
            if "CLOSED" in states:
                child["waits"] = "closed"
            elif any(s_ != "MERGED" for s_ in states):
                child["waits"] = "pending"
            elif child["state"] == "working" or (pr and pr.get("state") == "OPEN" and not (
                    pr.get("mergeable") == "CONFLICTING" or pr.get("checks") == "échec"  # i18n-ok : identifiant
                    or pr.get("review") == "CHANGES_REQUESTED" or before.get("merge_error"))):
                # Il a repris, ou sa propre PR n'attendait qu'elles : la suite est le cours normal. Si sa PR est en
                # conflit, en échec de CI ou refusée, la fusion attendue ne la débloque pas seule : comme pour un enfant
                # sans PR, le coordinateur reçoit waits_merged et le relance pour qu'il la corrige.
                try:
                    os.remove(os.path.join(d, "WAIT"))
                except OSError:
                    pass
                child["waitsOn"] = None
            else:
                child["waitsAt"] = before.get("waits_at") or now
                child["waits"] = "merged" if now - child["waitsAt"] < WAIT_GRACE else "late"

        # Une demande d'autorisation passée au front : la session « travaille », mais c'est toi qu'elle attend.
        if child["sessionId"] and asks.get(child["sessionId"]):
            child["ask"] = asks[child["sessionId"]]
            child["waitingFor"] = child["waitingFor"] or "permission"

        # Fusion par le superviseur : l'enfant a fini, la CI est verte, personne ne demande de changement.
        child["autoMerge"] = auto_merge
        if auto_merge and pr and pr.get("state") == "OPEN" and cli_ok and not paused:
            finished = (os.path.exists(done_marker) and not child["paused"] and not lifted
                        and child["state"] not in ("working", "blocked") and not child.get("ask")
                        and child.get("waits") not in ("pending", "closed"))
            settled = pr.get("checks") == "ok" or (pr.get("checks") == "aucune" and now - (pr.get("created") or now) > 180)  # i18n-ok : identifiant
            if finished and settled and pr.get("review") != "CHANGES_REQUESTED" and pr.get("mergeable") != "CONFLICTING":
                merged_now, why = try_merge(name, d, pr, cfg, now)
                if merged_now:
                    print(_("%s: PR merged by the supervisor.") % name)
                    info = pr_info(url)
                    if info:
                        pr_cache[url] = {"t": now, "info": info}
                        pr = child["pr"] = info
                elif why:
                    child["mergeError"] = why
            elif pr.get("mergeable") == "CONFLICTING" and not child["paused"]:  # en pause : rien n'a été tenté
                child["mergeError"] = _("the PR conflicts with the main branch")

        # Session déjà supprimée : on garde ce qu'on avait noté d'elle.
        final_path = os.path.join(d, "FINAL.json")
        final = read_json(final_path, None)
        if not s and cli_ok and isinstance(final, dict):
            child["cleaned"] = True
            child["state"] = None
            child["tokens"] = final.get("tokens")
            child["startedAt"] = final.get("startedAt")
            child["last"], child["activeAt"] = final.get("last") or "", final.get("activeAt")

        # Suppression de la session et du dossier de travail d'un enfant qui n'en a plus besoin.
        merged = (pr or {}).get("state") == "MERGED"
        busy = child["state"] == "blocked" or child["status"] == "busy"
        refused = bool(before.get("clean_refused"))
        if target == name:
            target_seen = True
        if s and cli_ok and child["id"]:
            want = (target == name) if target else (merged and (force_clean or (auto_clean and not refused)))
            if want and busy:
                if force_clean:  # en passe automatique, on attend simplement qu'il ait fini
                    print(_("%s is working or waiting for an answer: nothing is deleted.") % name)
            elif want:
                ok, msg = clean_session(child, final_path, now)
                if ok:
                    print(_("%s: session and working folder deleted.") % name)
                    events.append((name, "cleaned", ""))
                    refused = False
                    child.update({"cleaned": True, "state": None, "status": None, "waitingFor": None,
                                  "id": None, "sessionId": None})
                else:
                    print(_("%s: deletion refused. %s") % (name, msg))
                    if not refused:
                        events.append((name, "clean_refused", msg))
                    refused = True

        child["group"] = group_of(child)
        children.append(child)

        sig = {"state": child["state"], "pr_state": (pr or {}).get("state"), "checks": (pr or {}).get("checks"),
               "review": (pr or {}).get("review"), "comments": (pr or {}).get("comments") or 0,
               "yours": child["yours"], "clean_refused": refused, "ask": bool(child.get("ask")), "merge_error": bool(child.get("mergeError")),
               "waits": child.get("waits"), "waits_at": child.get("waitsAt")}
        if child["paused"]:
            # En pause, rien ne doit lui être demandé (CI, relecture, commentaires, PR attendues) : ces changements ne
            # sont pas encore notés, ils partiront au coordinateur au premier passage après la levée de sa pause.
            for key in ("checks", "review", "waits"):
                sig[key] = before.get(key)
            sig["comments"] = before.get("comments") or 0
        # Un enfant « en cours » qui ne produit plus rien, et dont les processus ne consomment rien : il attend sans
        # doute une commande qui ne finira pas (une suite de tests figée). Signalé quand le seuil est passé trois
        # passages de suite, puis une seconde fois au triple du seuil.
        quiet = 0
        if cli_ok and child["state"] == "working" and child["status"] == "busy" and not child["resolved"]:
            seen_at = max(last_activity(child["sessionId"], claude_home), (child.get("startedAt") or 0) / 1000.0)
            if seen_at and now - seen_at >= stall_after * 60 and cpu_of((s or {}).get("pid")) < 3.0:
                quiet = int((now - seen_at) / 60)
        passes = (before.get("stall_passes") or 0) + 1 if quiet else 0
        level = 0 if passes < 3 else (2 if quiet >= 3 * stall_after else 1)
        child["stalledFor"] = quiet if level else None
        sig["stall_passes"], sig["stall"] = passes, level
        if level > (before.get("stall") or 0):
            events.append((name, "stalled", _("nothing produced for %s")
                           % ("%d min" % quiet if quiet < 120 else hours_minutes(*divmod(quiet, 60)))))
        sigs[name] = sig
        awaited = " ".join(w["url"] for w in child.get("waitsOn") or [])
        yours = _("stopped from the front: not to be resumed unless asked") if child["yours"] else ""
        if yours and cli_ok and not (before.get("yours") and sig["state"] == before.get("state")):
            events.append((name, "stopped", yours))  # même sans changement d'état : une session en échec le reste
        elif (cli_ok and sig["state"] != before.get("state") and sig["state"] in ("blocked", "failed", "stopped", "done")
                and not hushed):
            if child["group"] == "Attend une autre PR":  # i18n-ok : groupe ; il l'a dit au coordinateur : rien à faire avant la fusion
                events.append((name, "waiting", awaited))
            elif (child["paused"] and sig["state"] in ("done", "stopped") and not paused and resume_by == "coord-wait"
                  and before.get("state") in ("working", "blocked")):
                # Sa relance a été demandée au coordinateur alors qu'il finissait le tour commencé avant la pause.
                events.append((name, "resume_due", _("paused, it finished its turn: relaunch it (coord/resume-child.sh "
                                                     "--paused, then the resume message)")))
            elif child["paused"] and sig["state"] in ("done", "stopped"):  # arrêté pour la pause : rien à faire
                events.append((name, "paused", _("interrupted by the project pause: to relaunch when the pause is lifted")))
            else:
                events.append((name, sig["state"], child.get("waitingFor") or ""))
        if sig["waits"] == "merged" and before.get("waits") != "merged":
            events.append((name, "waits_merged", "%s (%s)" % (_("awaited PRs merged: %s") % awaited, yours) if yours else
                           _("awaited PRs merged, the child can resume its task: %s") % awaited))
        if sig["waits"] == "late" and before.get("waits") != "late":
            events.append((name, "waits_late", _("awaited PRs merged %d min ago, the child has not resumed: %s")
                           % (WAIT_GRACE // 60, awaited) + (" (%s)" % yours if yours else "")))
        if sig["waits"] == "closed" and before.get("waits") != "closed":
            events.append((name, "waits_closed", _("awaited PR closed without merging: %s") % " ".join(
                w["url"] for w in child.get("waitsOn") or [] if w["state"] == "CLOSED")))
        if sig["ask"] and not before.get("ask"):
            events.append((name, "blocked", _("permission to give from the front")))
        if sig["merge_error"] and not before.get("merge_error"):
            events.append((name, "merge_refused", child.get("mergeError") or ""))
        if before:
            if sig["checks"] == "échec" and before.get("checks") != "échec":  # i18n-ok : identifiant
                events.append((name, "ci_failed", url))
            if sig["review"] == "CHANGES_REQUESTED" and before.get("review") != "CHANGES_REQUESTED":
                events.append((name, "changes_requested", url))
            if sig["comments"] > (before.get("comments") or 0):
                events.append((name, "new_comments", url))
            if sig["pr_state"] == "MERGED" and before.get("pr_state") != "MERGED":
                events.append((name, "merged", url))

    view_sync(cfg, coord, children)
    memory_sync(cfg, coord, children)
    if events:
        stamp = datetime.datetime.now().isoformat(timespec="seconds")
        with open(os.path.join(coord, "events.log"), "a", encoding="utf-8") as f:
            for name, event, detail in events:
                f.write(json.dumps({"t": stamp, "child": name, "event": event, "detail": detail}, ensure_ascii=False) + "\n")
        project = cfg.get("PROJECT_NAME") or os.path.basename(root)
        # Ce que le front remet d'abord au coordinateur ne te notifie pas ici : il répond à l'enfant ou le relance, et
        # le front te prévient s'il te le laisse. Sans coordinateur, ou en pause (rien ne lui est remis), tout te notifie.
        relayed = {"blocked", "failed", "merge_refused", "waits_closed", "waits_late"}
        if cfg.get("PR_WATCH") == "on":
            relayed |= {"ci_failed", "changes_requested"}
        coord_alive = bool((sess or {}).get(cfg.get("COORD_NAME") or "coordinator")) and not paused
        for name, event, detail in events:
            if coord_alive and event in relayed and not ("autorisation" in detail.lower() or "permission to give" in detail.lower()):  # i18n-ok : lit les deux langues
                continue
            if event == "blocked":
                notify(_("Project %s") % project, _("%s is waiting for your answer (%s)") % (name, detail or _("question")))
            elif event == "failed":
                notify(_("Project %s") % project, _("%s has failed") % name)
            elif event == "stalled":
                notify(_("Project %s") % project, _("%s is no longer making progress: %s") % (name, detail))
            elif event == "ci_failed":
                notify(_("Project %s") % project, _("The CI of %s's PR is failing") % name)
            elif event == "changes_requested":
                notify(_("Project %s") % project, _("Changes are requested on %s's PR") % name)
            elif event == "clean_refused":
                notify(_("Project %s") % project, _("Deletion of %s refused: some work is not saved") % name)
            elif event == "merge_refused":
                notify(_("Project %s") % project, _("Merge of %s's PR refused") % name)
            elif event == "waits_closed":
                notify(_("Project %s") % project, _("A PR that %s was waiting for was closed without merging") % name)
            elif event == "waits_late":
                notify(_("Project %s") % project, _("%s has not resumed after the PRs it was waiting for were merged") % name)

    if target and not target_seen:
        print(_("No child named %s.") % target)

    usage_path = os.path.join(coord, "usage.json")
    usage = read_json(usage_path, None)
    usage_age = None
    if usage is not None:
        try:
            usage_age = int(now - os.stat(usage_path).st_mtime)
        except OSError:
            pass

    def write(path, text):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)

    # La consommation affichée est celle du compte actif, relevée par claude-swap quand des comptes
    # y sont enregistrés. Sinon, on garde la mesure de la barre d'état du coordinateur.
    acc_rows = (accounts_info(cfg) or {}).get("accounts") or []
    active = next((a for a in acc_rows if a.get("active")), None)
    limits = (usage or {}).get("rate_limits") or {}
    source = ""
    if active is not None and active.get("weekPct") is not None:
        limits = {"seven_day": {"used_percentage": active["weekPct"], "resets_at": epoch(active.get("weekResetsAt"))}}
        if active.get("fivePct") is not None:
            limits["five_hour"] = {"used_percentage": active["fivePct"]}
        source = _("account %s · %s") % (active.get("number"), active.get("label") or "")

    write(os.path.join(coord, "overview.html"),
          render(cfg.get("PROJECT_NAME") or os.path.basename(root), children, limits, source, acc_rows,
                 usage_age, paused, cli_ok, now))
    state = {
        "updated": datetime.datetime.fromtimestamp(now).isoformat(timespec="seconds"),
        "paused": paused,
        "sessions_available": cli_ok,
        "sessions_at": read_at,
        "rate_limits": limits or None,
        "usage_source": source or _("coordinator session"),
        "accounts": acc_rows,
        "launch": launch_info(cfg, now),
        "children": children,
    }
    write(os.path.join(coord, "overview.json"), json.dumps(state, ensure_ascii=False, indent=1))
    write(os.path.join(coord, "overview.brief.json"), json.dumps(brief(state), ensure_ascii=False, indent=1))
    # Avec le front installé, la page autonome prend la même mise en page que lui.
    try:
        front_dir = os.path.dirname(cfg.get("FRONT_SH") or "")
        if front_dir and os.path.isfile(os.path.join(front_dir, "ui.py")):
            sys.path.insert(0, front_dir)
            import ui
            write(os.path.join(coord, "overview.html"),
                  ui.project(cfg.get("PROJECT_NAME") or os.path.basename(root),
                             read_json(os.path.join(coord, "overview.json"), None), 0, "", None, False, None,
                             standalone=True))
    except Exception:
        pass

    write(state_path, json.dumps({
        "at": now,
        "sessions_at": read_at,
        "children": sigs,
        "prs": {u: v for u, v in pr_cache.items() if any((c.get("pr") or {}).get("url") == u for c in children)},
        "tokens": {f: v for f, v in tok_cache.items() if f in seen_files},
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
