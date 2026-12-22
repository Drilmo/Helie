"""The helie command: install Helie in a project, show its version, upgrade it, drive the front.

The package carries the Helie folder (the installer, the programs and the templates). `helie init` runs that
installer in the current folder. `helie upgrade` asks the package manager that installed Helie (uv, pipx, Homebrew or
pip) for the new version, then installs it again in every project the front knows, so that their scripts follow.
"""
import argparse
import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

from helie import source_dir, version

SRC = source_dir()
sys.path.insert(0, SRC)
import i18n  # noqa: E402  (next to the installer, in the Helie folder)
from i18n import _  # noqa: E402

PYPI_JSON = "https://pypi.org/pypi/helie/json"
HOME = os.path.expanduser("~")
CHANNELS = ("uv", "pipx", "brew", "pip", "git")
QUIET_WAIT = 120  # seconds: how long an upgrade waits for the messages on their way to sessions
# The settings the installer reads from its environment. A refresh installs each project again with its own saved
# settings (coord/config.env): these are never taken from the environment helie runs in (the front's, a shell's).
PROJECT_SETTINGS = ("PROFILE", "ALLOW_CMDS", "COORD_MODEL", "COORD_EFFORT", "CHILD_MODEL", "CHILD_EFFORT", "ULTRACODE",
                    "MAX_CHILDREN", "AUTO_MERGE", "MERGE_METHOD", "AUTO_CLEAN", "PERMISSION_MODE", "COORD_DIR", "PROJECT_NAME",
                    "KB_BIN", "FRONT", "AUTOSTART")
# The settings the installer does not read back from coord/config.env by itself: a refresh passes them on (the
# models, the efforts and the permission mode, the installer keeps by itself).
SAVED_SETTINGS = ("KB_BIN", "FRONT", "AUTOSTART", "AUTO_CLEAN")
# Where uv and pipx keep their tools: the front, started by launchd, does not have the variables of your shell.
TOOL_VARS = ("UV_TOOL_DIR", "UV_TOOL_BIN_DIR", "PIPX_HOME", "PIPX_BIN_DIR")


# The lines of the installer's output that a refresh shows, in English and in French.
INSTALLER_NEWS = ("Warning", "Attention", "front: reloaded", "front : rechargé", "already exists and differs",  # i18n-ok : sortie de l'installeur
                  "existe déjà et diffère", "completed:", "complété", "settings added", "réglages ajoutés")  # i18n-ok : sortie de l'installeur


def front_dir():
    return i18n.data_dir()


def bin_dir():
    """The folder of the front's programs: next to the kb command (KB_BIN), as the installer decides it."""
    kb = os.environ.get("KB_BIN") or os.path.join(HOME, ".claude-coord", "_bin", "kb")
    return os.path.dirname(kb)


def version_key(text):
    """« 0.10.2 » -> (0, 10, 2, 1); a pre-release (« 0.3.0rc1 ») comes before its release, a post-release
    (« 0.3.0.post1 », « 0.3.0.1 ») after it. None if unreadable."""
    m = re.match(r"^\s*v?(\d+)\.(\d+)(?:\.(\d+))?(\S*)\s*$", text or "")
    if not m:
        return None
    rest = m.group(4)
    kind = 1 if not rest else 2 if re.match(r"^[.-]?(post|\d)", rest) else 0
    return int(m.group(1)), int(m.group(2)), int(m.group(3) or 0), kind


def is_newer(candidate, current):
    a, b = version_key(candidate), version_key(current)
    return bool(a and b and a > b)


def channel():
    """How this copy of Helie was installed: uv, pipx, brew, pip, or git (a clone, which git pull updates)."""
    src = os.path.realpath(SRC)
    if os.path.exists(os.path.join(src, ".git")):
        return "git"
    if os.path.isfile(os.path.join(sys.prefix, "uv-receipt.toml")):
        return "uv"
    if os.path.isfile(os.path.join(sys.prefix, "pipx_metadata.json")):
        return "pipx"
    if "/Cellar/" in src.replace(os.sep, "/"):
        return "brew"
    return "pip"


def find_tool(name):
    """A command, looked up in PATH and in the usual folders: the front runs this with a short PATH."""
    extra = [os.path.join(HOME, ".local", "bin"), os.path.join(HOME, ".cargo", "bin"), "/opt/homebrew/bin", "/usr/local/bin",
             "/home/linuxbrew/.linuxbrew/bin"]
    return shutil.which(name, path=os.pathsep.join([os.environ.get("PATH", "")] + extra))


def upgrade_command(how):
    if how == "uv":
        tool = find_tool("uv")
        return [tool, "tool", "upgrade", "helie"] if tool else None
    if how == "pipx":
        tool = find_tool("pipx")
        return [tool, "upgrade", "helie"] if tool else None
    if how == "brew":
        tool = find_tool("brew")
        return [tool, "upgrade", "helie"] if tool else None
    if how == "pip":
        return [sys.executable, "-m", "pip", "install", "--upgrade", "helie"]
    return None


def cli_command():
    """How to run this helie again, after an upgrade too: its command, else this Python with -m helie (Homebrew
    removes the old Python of a formula: there, the helie command it links)."""
    exe = os.path.abspath(sys.argv[0]) if sys.argv and sys.argv[0] else ""
    if os.path.basename(exe) == "helie" and os.path.isfile(exe):
        return [exe]
    if channel() == "brew" and find_tool("helie"):
        return [find_tool("helie")]
    return [sys.executable, "-m", "helie"]


def tool_env():
    """Where the tool that installed Helie keeps it, read from this installation: the front passes it on, so that
    an upgrade started there finds the same uv or pipx folders as your shell."""
    how, command = channel(), cli_command()
    links = os.path.dirname(command[0]) if os.path.basename(command[0]) == "helie" else None
    if how == "uv":
        return dict({"UV_TOOL_DIR": os.path.dirname(sys.prefix)}, **({"UV_TOOL_BIN_DIR": links} if links else {}))
    if how == "pipx":
        return dict({"PIPX_HOME": os.path.dirname(os.path.dirname(sys.prefix))}, **({"PIPX_BIN_DIR": links} if links else {}))
    return {}


def record_install():
    """What the front needs to show the version and to upgrade: written in its data folder (install.json)."""
    data = {"version": version(), "channel": channel(), "command": cli_command(), "env": tool_env(),
            "at": int(time.time())}
    path = os.path.join(front_dir(), "install.json")
    try:
        os.makedirs(front_dir(), exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(path + ".tmp", path)
    except OSError:
        pass


def latest_version(timeout=8):
    """The latest version published on PyPI, or None if it can't be read. HELIE_PYPI_JSON replaces the address."""
    url = os.environ.get("HELIE_PYPI_JSON") or PYPI_JSON
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            got = json.loads(r.read().decode("utf-8")).get("info", {}).get("version")
    except (OSError, ValueError, AttributeError):
        return None
    return got if version_key(got) else None


def registered_projects():
    """The projects the front knows: [(name, coordination folder, project folder)], those still on disk."""
    out = []
    try:
        with open(os.path.join(front_dir(), "projects.tsv"), encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return out
    for line in lines:
        parts = line.split("\t")
        if len(parts) >= 3 and parts[0] and os.path.isdir(parts[1]) and os.path.isdir(parts[2]):
            if parts[0] not in [p[0] for p in out]:
                out.append((parts[0], parts[1], parts[2]))
    # A project listed twice (installed under two names, one after the other): only the coordination it uses counts.
    used = {p[2]: saved_settings(p[2]).get("COORD_DIR") for p in out}
    return [p for p in out if p[1] == used[p[2]] or not any(q[2] == p[2] and q[1] == used[p[2]] for q in out)]


def messages_on_their_way(projects):
    """The projects where the front is handing a message to a session right now."""
    busy = []
    for name, coord, _root in projects:
        try:
            with open(os.path.join(coord, "outbox.json"), encoding="utf-8") as f:
                box = json.load(f)
        except (OSError, ValueError):
            continue
        rows = [r for v in (box.values() if isinstance(box, dict) else ()) if isinstance(v, list) for r in v]
        if any(isinstance(r, dict) and r.get("state") in ("delivering", "sending") for r in rows):
            busy.append(name)
    return busy


def saved_settings(root):
    """The settings of a project, as its coord/config.env keeps them: {NAME: value}."""
    out = {}
    try:
        with open(os.path.join(root, "coord", "config.env"), encoding="utf-8") as f:
            for line in f:
                m = re.match(r"^([A-Z_]+)='([^']*)'", line)
                if m and m.group(1) not in out:
                    out[m.group(1)] = m.group(2)
    except OSError:
        pass
    return out


def refresh_env(name, coord, root):
    """The installer's environment for one project of a refresh: its own coordination folder and settings, never
    those of the environment helie runs in. name: its name in the front, used only if the project has no settings."""
    env = {k: v for k, v in os.environ.items() if k not in PROJECT_SETTINGS}
    saved = saved_settings(root)
    project = saved.get("PROJECT_NAME") if saved else name
    if project and re.match(r"^[A-Za-z0-9._-]+$", project):
        env["PROJECT_NAME"] = project  # else the folder's own name, which the installer takes again by itself
    for key in SAVED_SETTINGS:
        if saved.get(key):
            env[key] = saved[key]
    env.update({"COORD_DIR": coord, "HELIE_DATA": front_dir()})
    return env


def programs_behind(new):
    """The folders of the front's programs (one per KB_BIN the projects use) that hold another version than new:
    an upgrade done by uv, pipx or brew alone, or a refresh that stopped, leaves them behind."""
    folders = {bin_dir()}
    for _name, _coord, root in registered_projects():
        kb = saved_settings(root).get("KB_BIN")
        if kb:
            folders.add(os.path.dirname(kb))
    behind = []
    for folder in sorted(folders):
        if not os.path.isfile(os.path.join(folder, "front.py")):
            continue  # nothing installed there
        try:
            with open(os.path.join(folder, "VERSION"), encoding="utf-8") as f:
                there = f.read().strip()
        except OSError:
            there = None  # installed by a version without this file: 0.1.0, from a clone
        if there != new:
            behind.append(folder)
    return behind


def run_installer(folder, user, quiet=False, env=None):
    """Runs the installer in this folder. quiet: its output is kept (r.stdout, with the errors) instead of shown."""
    env = dict(os.environ if env is None else env)
    cmd = ["bash", os.path.join(SRC, "install-coordinator.sh")] + (["--user"] if user else [])
    if quiet:
        return subprocess.run(cmd, cwd=folder, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return subprocess.run(cmd, cwd=folder, env=env)


def supported_system():
    """macOS, et Linux en bêta ; Windows passe par WSL, qui est un Linux."""
    if sys.platform == "darwin" or sys.platform.startswith("linux"):
        return True
    print(_("Helie runs on macOS and on Linux (beta), not on this system. On Windows, use WSL."), file=sys.stderr)
    return False


def cmd_init(args):
    if not supported_system():
        return 2
    r = run_installer(os.getcwd(), args.user)
    if r.returncode == 0:
        record_install()
    return r.returncode


def describe(how):
    return {"uv": _("installed with uv"), "pipx": _("installed with pipx"), "brew": _("installed with Homebrew"),
            "pip": _("installed with pip"), "git": _("git development copy")}[how]


def cmd_version(args):
    how = channel()
    print("Helie %s (%s)" % (version(), describe(how)))
    if not args.check:
        return 0
    latest = latest_version()
    if latest is None:
        print(_("Could not read the latest version on pypi.org."))
        return 1
    if is_newer(latest, version()):
        print(_("Helie %s is available: run helie upgrade.") % latest if how != "git"
              else _("Helie %s is available: update this copy with git pull.") % latest)
    else:
        print(_("This is the latest version."))
    return 0


def reinstall_hint(how):
    return {"uv": "uv tool install helie@latest", "pipx": "pipx install --force helie",
            "brew": "brew update && brew upgrade helie", "pip": "pip install --upgrade helie"}.get(how, "")


def run_new(args_after):
    """Runs the helie that the upgrade has just installed (a new process, with its new code)."""
    return subprocess.run(cli_command() + args_after)


def cmd_upgrade(args):
    how = channel()
    if how == "git":
        print(_("This Helie is a git clone: update it with git pull, then run its installer again in your projects."), file=sys.stderr)
        return 2
    cmd = upgrade_command(how)
    if not cmd:
        print(_("The command that installed Helie (%s) cannot be found on this computer.") % how, file=sys.stderr)
        return 1
    before = version()
    print(_("Helie %s: looking for a new version…") % before, flush=True)
    r = subprocess.run(cmd)
    if r.returncode != 0:
        print(_("The upgrade failed (%s): Helie stays in version %s.") % (" ".join(cmd), before), file=sys.stderr)
        if how == "pip" and sys.platform.startswith("linux"):  # PEP 668 : pip refuse le Python de la distribution
            print(_("If pip refuses to install here, move to uv or pipx: %s, then %s.")
                  % ("pip uninstall --break-system-packages helie", "uv tool install helie"), file=sys.stderr)
        return r.returncode
    try:
        out = subprocess.run(cli_command() + ["--version"], capture_output=True, text=True).stdout
        after = (re.findall(r"\d+\.\d+\S*", out) or [before])[0]
        if is_newer(after, before) or args.refresh or programs_behind(after):
            if after != before:
                print(_("Helie %s -> %s.") % (before, after), flush=True)
            return run_new(["refresh"]).returncode
    except OSError as exc:
        print(_("The new helie command could not be run (%s): run helie refresh.") % exc, file=sys.stderr)
        return 1
    latest = latest_version()
    if latest and is_newer(latest, after):
        print(_("Helie stays in version %s although %s is out: the tool that installed it keeps it there (a pinned "
                "version?). To install the latest one: %s") % (after, latest, reinstall_hint(how)), file=sys.stderr)
        record_install()
        return 1
    print(_("Helie is up to date (%s).") % after)
    record_install()
    return 0


def cmd_refresh(args):
    """Installs Helie again in every project the front knows: their scripts, and the front's own programs."""
    if not supported_system():
        return 2
    projects = registered_projects()
    deadline = time.time() + QUIET_WAIT
    while True:
        busy = messages_on_their_way(projects)
        if not busy:
            break
        if time.time() > deadline:
            print(_("A message is still on its way to a session (%s): try again in a moment.") % ", ".join(busy), file=sys.stderr)
            return 1
        time.sleep(2)
    if not projects:
        print(_("No project yet: run helie init in a project's folder."))
        record_install()
        return 0
    failed = []
    for name, coord, root in projects:
        user = not os.path.isfile(os.path.join(root, ".claude", "agents", "coordinator.md"))
        r = run_installer(root, user, quiet=True, env=refresh_env(name, coord, root))
        lines = [line.rstrip() for line in (r.stdout or "").splitlines() if line.strip()]
        if r.returncode != 0:
            failed.append(name)
            print(_("Project %s: the installation failed.") % name, flush=True)
            for line in lines[-15:]:
                print("  " + line)
            continue
        print(_("Project %s: up to date.") % name, flush=True)
        for line in lines:  # what the installer says you should know, in either language: warnings, a new version
            # of a file you changed (.new), settings completed, the front reloaded
            if not line.startswith(INSTALLER_NEWS):
                continue
            new = re.search(r"-> \S+ \S+ \S+ (.+\.new)$", line)  # « -> new version in X », « -> nouvelle version dans X »
            if new and not os.path.exists(os.path.join(root, new.group(1))):
                continue  # the settings were completed instead, and that .new removed
            print("  " + line.replace(HOME, "~"))
    record_install()
    if failed:
        print(_("Helie %s, but the installation failed in: %s.") % (version(), ", ".join(failed)), file=sys.stderr)
        return 1
    print(i18n.form(len(projects), "Helie %s is installed in %d project.", "Helie %s is installed in %d projects.")
          % (version(), len(projects)))
    return 0


def front_port():
    port = "8765"
    try:
        with open(os.path.join(front_dir(), "config.env"), encoding="utf-8") as f:
            for line in f:
                m = re.match(r"""^FRONT_PORT=["']?(\d+)""", line)
                if m:
                    port = m.group(1)
    except OSError:
        pass
    return port


def front_state(port):
    """Qui répond à /healthz, comme front.sh le lit : « ours » (en-tête X-Coord-Front), « other » (X-Coord-Other : le
    front d'un autre compte), « stopped », ou « slow » (quelqu'un écoute sans répondre à temps : on ne conclut rien)."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open("http://127.0.0.1:%s/healthz" % port, timeout=5) as r:
            return "ours" if "x-coord-front" in r.headers else "stopped"
    except urllib.error.HTTPError as exc:
        if "x-coord-front" in exc.headers:
            return "ours"
        return "other" if "x-coord-other" in exc.headers else "stopped"
    except (OSError, http.client.HTTPException) as exc:
        return "slow" if isinstance(getattr(exc, "reason", exc), socket.timeout) else "stopped"


def open_url(url):
    """Ouvre l'adresse dans le navigateur. Hors macOS l'adresse est toujours affichée, et xdg-open part à part, sans
    sa sortie : il peut rester au premier plan avec le navigateur, ou se plaindre longuement de n'en trouver aucun."""
    if sys.platform == "darwin":
        tool = find_tool("open")
        if tool:
            return subprocess.run([tool, url]).returncode
        print(url)
        return 0
    print(url, flush=True)
    tool = find_tool("xdg-open") if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY") else None
    if tool:
        try:
            subprocess.Popen([tool, url], start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL).wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            pass
    return 0


def tunnel_hint(port):
    """Par SSH, 127.0.0.1 désigne la machine distante : la commande qui ouvre le front depuis l'autre ordinateur."""
    seen = os.environ.get("SSH_CONNECTION", "").split()  # client, son port, serveur, son port
    if not seen:
        return
    host = seen[2] if len(seen) > 2 else socket.gethostname()
    if "%" in host:  # adresse de lien local : sa zone nomme une carte réseau de cette machine-ci
        host = "this-machine"
    user = os.environ.get("USER") or os.environ.get("LOGNAME")
    target = "%s@%s" % (user or "user", host) if user or host == "this-machine" else host
    option = "-p %s " % seen[3] if len(seen) > 3 and seen[3] != "22" else ""
    print(_("You are connected over SSH. On your other computer, run %s, then open %s there.")
          % ("ssh %s-L %s:127.0.0.1:%s %s" % (option, port, port, target), "http://127.0.0.1:%s/" % port))


def cmd_front(args):
    script = os.path.join(bin_dir(), "front.sh")
    if not os.path.isfile(script):
        print(_("The front isn't installed yet: run helie init in a project's folder."), file=sys.stderr)
        return 1
    if args.action == "open":
        port = front_port()
        state = front_state(port)
        if state == "stopped":
            print(_("The front is stopped: start it with %s.") % "helie front start", file=sys.stderr)
        elif state == "other":
            print(_("Port %s serves the front of another account on this computer. Run %s, write another FRONT_PORT in %s, then run %s and %s.")
                  % (port, "helie front stop", os.path.join(front_dir(), "config.env"), "helie refresh", "helie front start"), file=sys.stderr)
        if state in ("stopped", "other") and sys.platform != "darwin":
            return 1
        code = open_url("http://127.0.0.1:%s/" % port)
        tunnel_hint(port)
        return code
    return subprocess.run(["bash", script, args.action]).returncode


def parser():
    p = argparse.ArgumentParser(prog="helie", description=_("Helie: a coordinator for parallel Claude Code sessions."))
    p.add_argument("--version", action="version", version="helie %s" % version())
    sub = p.add_subparsers(dest="command", metavar=_("command"))
    s = sub.add_parser("init", help=_("install Helie in the project of this folder"))
    s.add_argument("--user", action="store_true", help=_("agents and workflow in your personal Claude folder"))
    s.set_defaults(run=cmd_init)
    s = sub.add_parser("version", help=_("show the version"))
    s.add_argument("--check", action="store_true", help=_("also ask pypi.org for the latest version"))
    s.set_defaults(run=cmd_version)
    s = sub.add_parser("upgrade", help=_("upgrade Helie, then the projects and the front"))
    s.add_argument("--refresh", action="store_true", help=_("install again in the projects, even without a new version"))
    s.set_defaults(run=cmd_upgrade)
    s = sub.add_parser("refresh", help=_("install this version again in every project the front knows"))
    s.set_defaults(run=cmd_refresh)
    s = sub.add_parser("front", help=_("start, stop or open the front"))
    s.add_argument("action", choices=("start", "stop", "restart", "status", "open"))
    s.set_defaults(run=cmd_front)
    return p


def main(argv=None):
    p = parser()
    args = p.parse_args(argv)
    if not getattr(args, "run", None):
        p.print_help()
        return 0
    try:
        return args.run(args)
    except KeyboardInterrupt:
        return 130
