#!/usr/bin/env python3
"""Bascule automatique de compte : fait tourner `cswap auto` en fond et rend compte de ce qu'il fait.

claude-swap sait changer de compte tout seul quand le compte actif approche de sa limite (`cswap auto`, une boucle
qui tourne au premier plan). Ce programme la fait tourner pour le front d'Helie :
- `autoswitch.py run` est le processus de fond. Il lance `cswap auto --json`, lit ses événements ligne à ligne, tient
  `autoswitch-status.json` (l'état courant) et `autoswitch.jsonl` (les événements notables, sans adresse e-mail), et
  relance cswap s'il s'arrête. Quand cswap a changé de compte, il lance `accounts.py adopt`, qui fait ce qu'on fait
  après un changement à la main : relancer les enfants arrêtés de chaque projet et écrire `switch-status.json`.
- les fonctions du bas (enabled, start, stop, settings, save...) sont celles du front (`import autoswitch as auto`).

Garde-fou : un dossier de données qui n'est pas celui du vrai front (<dossier personnel>/.claude-coord/_front, lu dans
l'annuaire du système et non dans HOME) est un dossier de test. Sans HELIE_CSWAP (un faux cswap, donné par le test),
`run` refuse alors de démarrer et aucune commande de cswap qui écrit (config set/unset, threshold, priority) n'est
lancée : un serveur de test ne peut jamais toucher aux comptes réels (voir accounts.unsafe_for_writes).
La bascule est désactivée par défaut : sans `autoswitch.json`, rien ne tourne.

Usage : autoswitch.py run --data <dossier>   le processus de fond (une seule instance, verrou autoswitch.lock) ;
                                              le dossier doit être celui de ce programme : c'est ce qui permet de
                                              reconnaître SON `run`, et pas celui d'une copie du dossier de données
        autoswitch.py stop    l'arrête, sans désactiver la bascule (elle repart au prochain démarrage du front)
"""
import collections
import datetime
import fcntl
import json
import math
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import traceback

import i18n  # noqa: E402,F401
from i18n import _, N_  # noqa: E402,F401  (le code s'écrit en anglais : voir docs/i18n.md)

BIN = os.path.dirname(os.path.abspath(__file__))
if BIN not in sys.path:
    sys.path.insert(0, BIN)
import accounts as acc  # noqa: E402  (même dossier : recherche de cswap, libellés)

FRONT = os.environ.get("HELIE_DATA") or os.environ.get("ORBITE_DATA") or os.path.expanduser("~/.claude-coord/_front")
CONFIG = os.path.join(FRONT, "autoswitch.json")
STATUS = os.path.join(FRONT, "autoswitch-status.json")
HISTORY = os.path.join(FRONT, "autoswitch.jsonl")
LOCKFILE = os.path.join(FRONT, "autoswitch.lock")
LOG = os.path.join(FRONT, "autoswitch.log")
RUNLOG = os.path.join(FRONT, "autoswitch-run.log")  # la sortie brute de `run` (traces, erreurs de Python)

HISTORY_MAX, HISTORY_KEEP = 1000, 500
LOG_MAX = 200 * 1024
RETRY_FIRST = float(os.environ.get("HELIE_AUTOSWITCH_RETRY") or os.environ.get("ORBITE_AUTOSWITCH_RETRY") or 30)  # la variable ne sert qu'aux tests
RETRY_MAX, STABLE = RETRY_FIRST * 20, 600
STOP_WAIT = 90
REPEAT_ERROR = 600
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")

STRATEGIES = ("best", "weekly-first", "consume-first", "priority-consume-first")

_IO = threading.Lock()
_HIST = {"lines": None}


def now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def unsafe():
    return acc.unsafe_for_writes()


def cswap_path():
    return acc.find_cswap()


def cswap_cmd(args, write=False, timeout=60):
    """(code, sortie, erreur) d'une commande de cswap. Une commande qui écrit est refusée dans un dossier de test
    sans faux cswap."""
    if write and unsafe():
        return 2, "", _("refused: test folder without HELIE_CSWAP, the real claude-swap settings are not touched")
    path = cswap_path()
    if not path:
        return 127, "", _("claude-swap (cswap) was not found")
    return acc.run([path] + list(args), timeout=timeout)


def clean(text):
    """Tout texte venu de cswap ou des fichiers d'état : adresses e-mail masquées, espaces repliés, 300 caractères au
    plus. L'échappement se fait ensuite, à l'affichage."""
    text = EMAIL.sub(lambda m: acc.mask(m.group(0)), " ".join(str("" if text is None else text).split()))
    return text[:300]


def finite(value):
    """Le nombre, s'il en est un et qu'il est fini ; sinon None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return value


def epoch(value):
    """Un instant en secondes, d'un nombre (les millisecondes sont reconnues) ou d'une date ISO ; None sinon."""
    if isinstance(value, str):
        try:
            return datetime.datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        except (ValueError, OverflowError, OSError):
            return None
    value = finite(value)
    if value is None:
        return None
    return value / 1000.0 if value > 1e11 else float(value)


def dictionary(value):
    return value if isinstance(value, dict) else {}


def pct_map(value):
    """{numéro: pourcentage} ; les valeurs qui n'en sont pas deviennent None."""
    return {clean(k)[:10]: finite(v) for k, v in list(dictionary(value).items())[:50]}


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def trim_file(path, keep_lines=None, keep_bytes=None):
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return
    if keep_lines is not None:
        data = b"".join(data.splitlines(True)[-keep_lines:])
    else:
        data = data[-keep_bytes:]
        data = data[data.find(b"\n") + 1:]  # pas de ligne coupée en deux
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def log(text):
    with _IO:
        try:
            os.makedirs(FRONT, exist_ok=True)
            with open(LOG, "a", encoding="utf-8") as f:
                f.write("%s %s\n" % (now(), text))
            if os.path.getsize(LOG) > LOG_MAX:
                trim_file(LOG, keep_bytes=LOG_MAX // 2)
        except OSError:
            pass


def append_history(entry):
    entry = dict({"ts": now()}, **entry)
    with _IO:
        try:
            os.makedirs(FRONT, exist_ok=True)
            if _HIST["lines"] is None:
                try:
                    with open(HISTORY, "rb") as f:
                        _HIST["lines"] = sum(1 for __ in f)
                except OSError:
                    _HIST["lines"] = 0
            with open(HISTORY, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            _HIST["lines"] += 1
            if _HIST["lines"] > HISTORY_MAX:
                trim_file(HISTORY, keep_lines=HISTORY_KEEP)
                _HIST["lines"] = HISTORY_KEEP
        except OSError:
            pass


def number_of(account):
    """{"number": n} d'un compte de cswap (jamais son e-mail), ou None."""
    value = dictionary(account).get("number")
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return {"number": value}
    if isinstance(value, str) and value.isdigit() and len(value) < 6:
        return {"number": int(value)}
    return None


def notable(ev):
    """L'événement de cswap réduit à ce qui vaut d'être gardé : jamais d'adresse e-mail."""
    kind = ev.get("event")
    out = {"event": clean(kind)[:40]}
    if kind == "switch":
        warnings = ev.get("warnings") if isinstance(ev.get("warnings"), list) else []
        out.update(trigger=clean(ev.get("trigger"))[:40], dryRun=bool(ev.get("dryRun")), warnings=[clean(w) for w in warnings][:5])
        out["from"], out["to"] = number_of(ev.get("from")), number_of(ev.get("to"))
    elif kind in ("account-quarantined", "account-unquarantined"):
        number = number_of(ev)
        out.update(number=number["number"] if number else clean(ev.get("number"))[:10], reason=clean(ev.get("reason")))
    elif kind == "all-exhausted":
        reset = ev.get("earliestResetAt")
        out["earliestResetAt"] = finite(reset) if not isinstance(reset, str) else clean(reset)
    elif kind == "error":
        out.update(message=clean(ev.get("message")), transient=bool(ev.get("transient")))
    elif kind == "config-warning":
        out["message"] = clean(ev.get("message"))
    return out


def poll_summary(ev):
    """Ce qu'on garde d'un relevé : des nombres et des numéros de compte, sans e-mail."""
    out = {"ts": now(), "active": number_of(ev.get("active")), "threshold": finite(ev.get("threshold")),
           "weeklyThreshold": finite(ev.get("weeklyThreshold")), "headroomPct": pct_map(ev.get("headroomPct")),
           "windowsPct": {k: pct_map(v) for k, v in list(dictionary(ev.get("windowsPct")).items())[:50]}}
    out["windowsPct"] = {clean(k)[:10]: v for k, v in out["windowsPct"].items()}
    out["fetchErrors"] = {clean(k)[:10]: clean(v)[:100] for k, v in list(dictionary(ev.get("fetchErrors")).items())[:50]}
    return out


PS = shutil.which("ps") or "/bin/ps"


def command_of(pid):
    """La ligne de commande du processus (sans les espaces de fin), ou "" s'il n'existe pas."""
    try:
        pid = int(pid)
        if pid <= 1:
            return ""
        os.kill(pid, 0)
    except (TypeError, ValueError, OSError):
        return ""
    rc, out, err = acc.run([PS, "-ww", "-o", "command=", "-p", str(pid)], timeout=10)
    return out.strip() if rc == 0 else ""


def parent_of(pid):
    rc, out, err = acc.run([PS, "-ww", "-o", "ppid=", "-p", str(pid)], timeout=10)
    return int(out.strip()) if rc == 0 and out.strip().isdigit() else None


def exists(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass
    return True


def alive_with(pid, *words):
    """Le processus vit-il, et sa ligne de commande contient-elle tous ces morceaux ? (Un pid réutilisé par un
    autre programme ne compte pas.)"""
    command = command_of(pid)
    return bool(command) and all(w in command for w in words)


def run_command_tail():
    """La fin de ligne de commande de CE dossier de données : un `run` d'une copie du dossier n'est pas le nôtre."""
    return "autoswitch.py run --data %s" % os.path.realpath(FRONT)


def code_stamp():
    """Date des fichiers dont dépend `run` : change à chaque déploiement, et le front relance alors `run`."""
    try:
        return sum(os.stat(os.path.join(BIN, name)).st_mtime for name in ("autoswitch.py", "accounts.py"))
    except OSError:
        return 0.0


# ---------------------------------------------------------------------------
# Le processus de fond
# ---------------------------------------------------------------------------
class Runner:
    def __init__(self):
        self.status = {}
        self.status_lock = threading.Lock()
        # Pas un Event : un signal reçu pendant son clear() ou son wait() attendrait un verrou que ce même fil tient déjà,
        # et `run` ne s'arrêterait plus. Le put() d'une SimpleQueue, lui, peut interrompre un get() du même fil.
        self.wake = queue.SimpleQueue()
        self.stopping = False          # SIGTERM ou désactivation : durable, le réveil seul peut se perdre
        self.reload_requested = False  # SIGHUP : remis à faux au moment où cswap est relancé
        self.proc = None
        self.last_error = ("", 0.0)

    def set_status(self, drop=(), **fields):
        with self.status_lock:
            self.status.update(fields)
            for key in drop:
                self.status.pop(key, None)
            self.status["updated"] = now()
            try:
                write_json(STATUS, self.status)
            except OSError:
                pass

    def terminate(self):
        """SIGTERM à cswap, puis SIGKILL s'il n'est pas parti au bout de 90 secondes."""
        proc = self.proc
        if proc is None or proc.poll() is not None:
            return

        def later():
            try:
                proc.wait(STOP_WAIT)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                except OSError:
                    pass
        try:
            proc.terminate()
        except OSError:
            return
        threading.Thread(target=later, daemon=True).start()

    def on_term(self, *__):
        self.stopping = True
        self.wake.put(None)
        self.terminate()

    def on_hup(self, *__):
        self.reload_requested = True
        self.wake.put(None)
        self.terminate()

    def shutdown(self):
        """L'arrêt propre : SIGTERM à cswap, attente de 90 secondes au plus, puis SIGKILL."""
        self.stopping = True
        self.wake.put(None)
        self.terminate()
        proc = self.proc
        if proc is not None:
            try:
                proc.wait(STOP_WAIT)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                    proc.wait(5)
                except (OSError, subprocess.TimeoutExpired):
                    pass

    def watch_config(self):
        """Désactivée pendant que cswap se tait : la bascule s'arrête sans attendre son prochain événement."""
        while not self.stopping:
            if not enabled():
                self.on_term()
                return
            time.sleep(1)

    def kill_orphan(self):
        """Un `cswap auto` resté d'une vie précédente de `run` (tué sans préavis) changerait les comptes en double :
        on l'arrête avant d'en lancer un autre."""
        old = status().get("cswapPid")
        # Un vrai orphelin : le pid noté, une ligne de commande de `cswap auto`, et un parent qui n'est pas un `run` vivant
        # (processus 1, ou sous Linux « systemd --user »). Le cswap d'un `run` vivant (le nôtre ou celui d'une copie du
        # dossier) n'est jamais touché.
        if not alive_with(old, "cswap", "auto --json"):
            return
        parent = parent_of(old)
        if parent is None:  # ps trop lent : dans le doute, rien
            return
        command = command_of(parent)
        if "autoswitch.py run" in command or (not command and parent > 1 and exists(parent)):  # un `run`, ou illisible
            return
        log(_("cswap auto left over from a previous launch (pid %s): stopping it") % old)
        try:
            os.kill(int(old), signal.SIGTERM)
        except OSError:
            return
        end = time.time() + STOP_WAIT
        while time.time() < end and alive_with(old, "cswap", "auto --json"):
            time.sleep(0.2)
        if alive_with(old, "cswap", "auto --json"):
            try:
                os.kill(int(old), signal.SIGKILL)
            except OSError:
                pass

    def adopt(self, ev):
        to, origin = number_of(ev.get("to")), number_of(ev.get("from"))
        if not to:
            return
        cmd = [sys.executable, os.path.join(BIN, "accounts.py"), "adopt", str(to["number"])]
        if origin:
            cmd += ["--from", str(origin["number"])]
        trigger = clean(ev.get("trigger"))[:40]
        if re.match(r"^[A-Za-z0-9_-]+$", trigger):
            cmd += ["--trigger", trigger]
        at = epoch(ev.get("ts"))
        if at is not None:
            cmd += ["--at", "%.0f" % at]
        try:
            child = subprocess.Popen(cmd, start_new_session=True, stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as exc:
            log(_("adopt: %s") % exc)
            return
        threading.Thread(target=child.wait, daemon=True).start()

    def error(self, message, transient=False):
        """Une erreur que cswap annonce : dans l'historique (sauf la même, répétée), et dans le status."""
        message = clean(message)
        previous, at = self.last_error
        if not (message == previous and time.time() - at < REPEAT_ERROR):
            append_history({"event": "error", "message": message, "transient": bool(transient)})
            self.last_error = (message, time.time())
        self.set_status(lastError={"text": message, "source": "cswap", "ts": now()})

    def own_error(self, text):
        """Une erreur d'Helie lui-même (pas de cswap) : dans le status seulement."""
        self.set_status(lastError={"text": clean(text), "source": "helie", "ts": now()})

    def handle(self, ev):
        kind = ev.get("event")
        if kind == "poll":
            self.set_status(drop=("downSince",), lastPoll=poll_summary(ev))
        elif kind == "no-switch":
            self.set_status(lastDecision={"reason": clean(ev.get("reason"))[:60], "detail": clean(ev.get("detail")), "ts": now()})
        elif kind == "sleep":
            self.set_status(sleepUntil=clean(ev.get("until"))[:40])
        elif kind == "switch":
            entry = notable(ev)
            append_history(entry)
            if ev.get("dryRun"):
                return
            self.set_status(lastSwitch=dict(entry, ts=now()))
            self.adopt(ev)
        elif kind in ("all-exhausted", "account-quarantined", "account-unquarantined", "config-warning"):
            append_history(notable(ev))
        elif kind == "error":
            self.error(ev.get("message"), ev.get("transient"))
        elif isinstance(ev.get("error"), (dict, str)):  # l'enveloppe d'un échec au démarrage
            detail = ev["error"]
            self.error(detail.get("message") if isinstance(detail, dict) else detail)

    def launch(self):
        cswap = cswap_path()
        if not cswap:
            return None
        return subprocess.Popen([cswap, "auto", "--json"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE)

    def run_once(self):
        """Une vie de cswap. Rend (code de sortie, dernières lignes de stderr, durée), ou None s'il n'a pas pu partir."""
        # La demande de relance est prise ici, juste avant le lancement : cswap relira alors des réglages déjà enregistrés
        # (le SIGHUP part après l'enregistrement). Un SIGHUP qui arrive après ce point rend reload_requested vrai de nouveau.
        self.reload_requested = False
        self.launch_error = ""
        try:
            proc = self.launch()
        except OSError as exc:
            log(_("launching cswap: %s") % exc)
            self.launch_error = clean(exc.strerror or str(exc))  # présent mais impossible à lancer : pas « introuvable »
            proc = None
        if proc is None:
            return None
        self.proc = proc
        started = time.time()
        tail = collections.deque(maxlen=20)

        def pump_stderr():
            for raw in iter(proc.stderr.readline, b""):
                line = raw.decode("utf-8", "replace").rstrip()
                if line:
                    tail.append(line)
                    log(_("cswap: %s") % line[:1000])
        pumper = threading.Thread(target=pump_stderr, daemon=True)
        pumper.start()
        self.set_status(state="running", pid=os.getpid(), cswapPid=proc.pid, started=now())
        if self.stopping or self.reload_requested:  # un signal est arrivé avant que self.proc existe
            self.terminate()
        for raw in iter(proc.stdout.readline, b""):
            line = raw.decode("utf-8", "replace").strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
                if isinstance(ev, dict):
                    self.handle(ev)
            except Exception as exc:  # une ligne ou un événement mal formé ne tue jamais `run` (RecursionError compris)
                log(_("line ignored (%s): %s") % (type(exc).__name__, line[:300]))
            if not self.stopping and not enabled():
                self.on_term()
        try:
            proc.wait(STOP_WAIT)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        pumper.join(2)
        proc.stdout.close()
        proc.stderr.close()
        return proc.returncode, list(tail)[-5:], time.time() - started

    def loop(self):
        self.kill_orphan()
        self.set_status(drop=("lastError", "lastExit", "downSince", "cswapPid", "lastPoll", "retryAt"), state="starting",
                        pid=os.getpid(), code=code_stamp())
        append_history({"event": "helie-start"})
        threading.Thread(target=self.watch_config, daemon=True).start()
        delay = None
        while not self.stopping and enabled():
            if self.reload_requested:
                append_history({"event": "helie-reload"})
            result = self.run_once()
            if self.stopping:
                break
            if self.reload_requested:  # un SIGHUP pendant la vie de cswap : relance tout de suite, sans délai
                continue
            missing = result is None
            code, tail, ran = result if result else (None, [], 0)
            entry = {"event": "helie-exit", "code": code, "stderr": [clean(x) for x in tail]}
            if missing:
                why = getattr(self, "launch_error", "")
                text = _("claude-swap could not be launched: %s") % why if why else _("claude-swap was not found on this computer")
                entry["stderr"] = [text]
                entry["missing"] = True
                self.own_error(text)
            append_history(entry)
            if not enabled():
                break
            delay = RETRY_FIRST if (delay is None or ran > STABLE) else min(RETRY_MAX, delay * 2)
            fields = {"state": "waiting", "cswapPid": None, "lastExit": {"code": code, "ts": now(), "missing": missing},
                      "retryAt": datetime.datetime.fromtimestamp(time.time() + delay).isoformat(timespec="seconds")}
            if "downSince" not in self.status:
                fields["downSince"] = now()  # début de la série de plantages : remis à zéro au premier relevé qui suit
            self.set_status(**fields)
            time.sleep(float(os.environ.get("HELIE_AUTOSWITCH_WINDOW") or os.environ.get("ORBITE_AUTOSWITCH_WINDOW") or 0))  # élargit la fenêtre qui suit, pour les tests
            self.wake = queue.SimpleQueue()
            # Un signal arrivé avant cette ligne n'a plus laissé de trace dans la file : les drapeaux durables le gardent.
            if self.stopping or self.reload_requested or not enabled():
                continue
            try:
                self.wake.get(timeout=delay)
            except queue.Empty:
                pass
        self.shutdown()
        self.set_status(state="stopped", cswapPid=None)
        append_history({"event": "helie-stop"})
        return 0


def run(data=None):
    if unsafe():
        print(_("autoswitch.py: test folder (%s) without HELIE_CSWAP, automatic switching does not start.") % FRONT,
              file=sys.stderr)
        return 2
    if data is None or os.path.realpath(data) != os.path.realpath(FRONT):
        print(_("autoswitch.py run: --data must be the data folder of this program (%s).") % os.path.realpath(FRONT),
              file=sys.stderr)
        return 2
    os.makedirs(FRONT, exist_ok=True)
    fd = os.open(LOCKFILE, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return 0  # une autre instance tourne
    os.ftruncate(fd, 0)
    os.write(fd, str(os.getpid()).encode())  # le verrou reste pris tant que ce processus vit ; running() lit ce pid
    runner = Runner()
    signal.signal(signal.SIGTERM, runner.on_term)
    signal.signal(signal.SIGHUP, runner.on_hup)
    try:
        return runner.loop()
    except BaseException as exc:  # jamais de mort silencieuse : la trace va dans le journal, l'arrêt reste propre
        log(_("internal error: %s") % traceback.format_exc()[-2000:])
        try:
            runner.shutdown()
            runner.set_status(state="stopped", cswapPid=None)
            runner.own_error(_("Helie internal error: %s: %s") % (type(exc).__name__, exc))
            append_history({"event": "helie-stop"})
        except Exception:
            pass
        return 1


# ---------------------------------------------------------------------------
# Pour le front
# ---------------------------------------------------------------------------
def enabled():
    cfg = read_json(CONFIG)
    return bool(isinstance(cfg, dict) and cfg.get("on"))


def set_enabled(on):
    write_json(CONFIG, {"on": bool(on), "changed": now()})


def running():
    """Le pid du processus de fond de CE dossier de données, ou None. Aucun verrou n'est pris pour sonder : on lit le
    pid que `run` a écrit dans LOCKFILE et on vérifie que ce processus vit et que sa ligne de commande se termine par
    `autoswitch.py run --data <ce dossier>` (la copie d'un dossier garde un LOCKFILE qui désigne le `run` d'un autre)."""
    try:
        with open(LOCKFILE, "rb") as f:
            text = f.read(20).decode("ascii", "replace").strip()
    except OSError:
        return None
    if not text.isdigit() or not command_of(text).endswith(run_command_tail()):
        return None
    return int(text)


def start():
    """Lance le processus de fond s'il ne tourne pas. Son pid, ou None s'il n'a pas pu démarrer. Sa sortie va dans
    autoswitch-run.log, rogné ici (au-delà de 200 Ko, les 100 derniers Ko) : aucun `run` ne vit à ce moment."""
    pid = running()
    if pid:
        return pid
    try:
        os.makedirs(FRONT, exist_ok=True)
        if os.path.getsize(RUNLOG) > 200 * 1024:
            trim_file(RUNLOG, keep_bytes=100 * 1024)
    except OSError:
        pass
    try:
        old = read_json(STATUS)
        if isinstance(old, dict) and any(k in old for k in ("lastError", "lastExit", "downSince")):
            for key in ("lastError", "lastExit", "downSince"):
                old.pop(key, None)
            write_json(STATUS, old)  # l'erreur d'un lancement précédent ne doit pas passer pour celle de celui-ci
        with open(RUNLOG, "ab") as out:
            subprocess.Popen([sys.executable, os.path.abspath(__file__), "run", "--data", os.path.realpath(FRONT)],
                             start_new_session=True, stdin=subprocess.DEVNULL, stdout=out, stderr=out)
    except OSError:
        return None
    for __ in range(30):
        time.sleep(0.1)
        pid = running()
        if pid:
            return pid
    return None


def signal_it(sig):
    pid = running()
    if not pid:
        return False
    try:
        os.kill(pid, sig)
        return True
    except OSError:
        return False


def stop():
    return signal_it(signal.SIGTERM)


def reload():
    return signal_it(signal.SIGHUP)


def status():
    data = read_json(STATUS)
    if not isinstance(data, dict):
        return {}
    err = data.get("lastError")
    if isinstance(err, dict) and err.get("source") == "orbite":  # écrit sous l'ancien nom d'Helie
        data["lastError"] = dict(err, source="helie")
    return data


def history(n=30):
    """Les n derniers événements, du plus récent au plus ancien."""
    try:
        with open(HISTORY, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return []
    out = []
    for line in reversed(lines):
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            event = item.get("event")
            if isinstance(event, str) and event.startswith("orbite-"):  # écrit sous l'ancien nom d'Helie
                item["event"] = "helie-" + event[len("orbite-"):]
            out.append(item)
            if len(out) >= n:
                break
    return out


def settings():
    """{clé: {"value", "isSet"}} pour les réglages autoswitch.* de claude-swap ; None si la lecture échoue."""
    rc, out, err = cswap_cmd(["config", "list", "--json"], timeout=30)
    data = acc.parse_json(out) if rc == 0 else None
    if not isinstance(data, dict) or not isinstance(data.get("settings"), list):
        return None
    found = {}
    for item in data["settings"]:
        if isinstance(item, dict) and str(item.get("key") or "").startswith("autoswitch."):
            found[item["key"]] = {"value": item.get("value"), "isSet": bool(item.get("isSet"))}
    return found


# Les réglages propres à chaque compte, lus avec l'interpréteur de cswap (comme LIVE_SLOT dans accounts.py).
POLICIES = r"""
import json
from claude_swap.switcher import ClaudeAccountSwitcher
out = {}
for num, p in ClaudeAccountSwitcher().account_policies().items():
    out[str(num)] = {"priority": int(p.priority), "threshold": p.threshold}
print(json.dumps(out))
"""


def policies():
    """{numéro: {"priority", "threshold"}} ; None si on n'a pas pu les lire."""
    cswap = cswap_path()
    if not cswap:
        return None
    try:
        with open(os.path.realpath(cswap), "rb") as f:
            first = f.readline(400).decode("utf-8", "replace").strip()
    except OSError:
        return None
    python = first[2:].strip() if first.startswith("#!") else ""
    if not python or " " in python or not os.access(python, os.X_OK):
        return None
    return read_policies(python)


def read_policies(python):
    """Les réglages de chaque compte, lus par un programme que l'interpréteur de cswap fait tourner (-I : rien d'autre
    que ses propres paquets)."""
    rc, out, err = acc.run([python, "-I", "-c", POLICIES], timeout=30)
    data = acc.parse_json(out) if rc == 0 else None
    if not isinstance(data, dict):
        return None
    found = {}
    for k, v in data.items():
        if isinstance(v, dict):
            priority = v.get("priority")
            found[str(k)] = {"priority": int(priority) if finite(priority) is not None else 0,
                             "threshold": finite(v.get("threshold"))}
    return found


def number(text, low, high):
    """Le nombre écrit dans un champ (virgule acceptée), ou None s'il est absent ou hors des bornes."""
    try:
        value = float(str(text).strip().replace(",", "."))
    except ValueError:
        return None
    return value if low <= value <= high else None


def fmt(value):
    """Le nombre sans perte (97.75 reste 97.75), pour cswap."""
    return "%.10g" % value


def differs(a, b):
    a, b = finite(a), finite(b)
    return a is None or b is None or abs(a - b) > 1e-9


def save(values, current, current_policies):
    """Enregistre les réglages dans claude-swap, un appel pour chaque valeur qui a changé.
    values : {"threshold", "weeklyThreshold", "strategy", "model" : texte ; "thresholds", "priorities" : {numéro: texte}}.
    Renvoie (ok, messages)."""
    values = values or {}
    current = current or {}
    problems, calls = [], []

    def cur(key):
        return (current.get(key) or {}).get("value"), bool((current.get(key) or {}).get("isSet"))

    text = str(values.get("threshold", "")).strip()
    value = number(text, 40, 99.9)
    if value is None:
        problems.append(_("The switch threshold must be a percentage from 40 to 99.9."))
    elif differs(value, cur("autoswitch.threshold")[0]):
        calls.append((["config", "set", "autoswitch.threshold", fmt(value)], _("threshold")))

    text = str(values.get("weeklyThreshold", "")).strip()
    old, is_set = cur("autoswitch.weeklyThreshold")
    if not text:
        if is_set:
            calls.append((["config", "unset", "autoswitch.weeklyThreshold"], _("weekly threshold")))
    else:
        value = number(text, 50, 99.9)
        if value is None:
            problems.append(_("The weekly threshold must be empty or a percentage from 50 to 99.9."))
        elif not is_set or differs(value, old):
            calls.append((["config", "set", "autoswitch.weeklyThreshold", fmt(value)], _("weekly threshold")))

    strategy = str(values.get("strategy", "")).strip()
    if strategy not in STRATEGIES:
        problems.append(_("Choose one of the listed strategies."))
    elif strategy != cur("autoswitch.strategy")[0]:
        calls.append((["config", "set", "autoswitch.strategy", strategy], _("strategy")))

    model = str(values.get("model", "")).strip()
    old, is_set = cur("autoswitch.model")
    if not model:
        if is_set and old:
            calls.append((["config", "unset", "autoswitch.model"], _("model")))
    elif model not in ("Fable", "all") and model != old:
        problems.append(_("The model must be empty, Fable or all models."))
    elif model != old:
        calls.append((["config", "set", "autoswitch.model", model], _("model")))

    for num, text in sorted((values.get("thresholds") or {}).items()):
        if current_policies is None or str(num) not in current_policies:
            continue
        text, old = str(text).strip(), current_policies[str(num)].get("threshold")
        if not text:
            if old is not None:
                calls.append((["threshold", str(num), "--unset"], _("threshold of account %s") % num))
            continue
        value = number(text, 40, 99.9)
        if value is None:
            problems.append(_("The own threshold of account %s must be empty or a percentage from 40 to 99.9.") % num)
        elif differs(value, old):
            calls.append((["threshold", str(num), fmt(value)], _("threshold of account %s") % num))

    for num, text in sorted((values.get("priorities") or {}).items()):
        if current_policies is None or str(num) not in current_policies:
            continue
        text, old = str(text).strip(), int(current_policies[str(num)].get("priority") or 0)
        if not text:
            if old != 0:
                calls.append((["priority", str(num), "--unset"], _("priority of account %s") % num))
            continue
        if not re.match(r"^\d{1,4}$", text) or not 0 <= int(text) <= 1000:
            problems.append(_("The priority of account %s must be a whole number from 0 to 1000.") % num)
        elif int(text) != old:
            calls.append((["priority", str(num), str(int(text))], _("priority of account %s") % num))

    if problems:
        return False, problems
    messages, done = [], []
    for args, what in calls:
        rc, out, err = cswap_cmd(args, write=True)
        if rc != 0:
            detail = ((acc.parse_json(out) or {}).get("error") or {}) if out.strip().startswith("{") else {}
            detail = detail.get("message") if isinstance(detail, dict) else detail
            refused = _("claude-swap refused the setting “%s” (claude-swap: %s).") % (what, clean(err or detail or out or _("no details given")))
            if done:
                messages.append(_("Saved: %s.") % ", ".join(done))
            messages.append(refused)
            if done and running():
                reload()
            return False, messages
        done.append(what)
    if done and running():
        reload()
    return True, [_("Settings saved.") if done else _("Nothing to change.")]


def main():
    args = sys.argv[1:]
    if len(args) == 3 and args[:2] == ["run", "--data"]:
        return run(args[2])
    if args == ["run"]:
        return run()
    if args == ["stop"]:
        return 0 if stop() else 1  # 0 : un processus a reçu l'ordre de s'arrêter ; autoswitch.json n'est pas touché
    print(_("usage: autoswitch.py run --data <folder> | stop"), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
