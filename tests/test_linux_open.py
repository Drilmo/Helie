"""Linux (bêta) : la commande helie, la langue, l'installeur et les scripts coord/ sur un système qui n'est pas macOS.
Rien d'extérieur n'est lancé : claude, gh, uname, defaults, id… sont des remplaçants placés dans le PATH."""
import contextlib
import http.server
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import i18n  # noqa: E402
from helie import cli  # noqa: E402

INSTALLER = os.path.join(ROOT, "install-coordinator.sh")
# La langue attendue hors macOS, la même règle en Python et en bash.
LANG_CASES = (({"LANG": "fr_FR.UTF-8"}, "fr"), ({"LANG": "en_US.UTF-8"}, "en"), ({}, "en"),
              ({"LC_ALL": "en_US.UTF-8", "LANG": "fr_FR.UTF-8"}, "en"),
              ({"LC_MESSAGES": "fr_BE.UTF-8", "LANGUAGE": "en"}, "fr"), ({"LANGUAGE": "fr:en", "LANG": "en_US"}, "fr"),
              ({"LANGUAGE": "en:fr", "LANG": "fr_FR"}, "en"), ({"LC_ALL": "", "LANG": "fr_CA"}, "fr"))


def shim(folder, name, body):
    path = os.path.join(folder, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write("#!/bin/sh\n%s\n" % body)
    os.chmod(path, 0o755)


class Command(unittest.TestCase):
    def setUp(self):
        self.lang = i18n.override("en")
        self.lang.__enter__()
        self.addCleanup(self.lang.__exit__, None, None, None)

    def test_macos_and_linux_are_accepted(self):
        for system in ("darwin", "linux"):
            with mock.patch.object(sys, "platform", system):
                self.assertTrue(cli.supported_system(), system)
        err = io.StringIO()
        with mock.patch.object(sys, "platform", "win32"), contextlib.redirect_stderr(err):
            self.assertEqual(cli.main(["refresh"]), 2)
        self.assertIn("On Windows, use WSL.", err.getvalue())

    def test_tools_are_found_in_linuxbrew(self):
        with mock.patch.object(cli.shutil, "which", lambda name, path: path):
            self.assertIn("/home/linuxbrew/.linuxbrew/bin", cli.find_tool("uv").split(os.pathsep))

    def front_open(self, system, env, state="ours"):
        """« helie front open » : (code, commandes lancées, texte affiché, erreurs)."""
        ran, out, err = [], io.StringIO(), io.StringIO()

        def run(cmd, **kw):
            ran.append(cmd)
            return subprocess.CompletedProcess(cmd, 0)

        def popen(cmd, **kw):
            ran.append(cmd)
            self.assertTrue(kw["start_new_session"])
            self.assertEqual((kw["stdout"], kw["stderr"]), (subprocess.DEVNULL, subprocess.DEVNULL))
            return mock.Mock(wait=mock.Mock(side_effect=subprocess.TimeoutExpired(cmd, 2)))  # reste au premier plan
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(sys, "platform", system), \
                mock.patch.object(cli, "find_tool", lambda name: "/x/" + name), \
                mock.patch.object(cli.os.path, "isfile", lambda path: True), \
                mock.patch.object(cli, "front_port", lambda: "9100"), \
                mock.patch.object(cli, "front_state", lambda port: state), \
                mock.patch.object(cli.subprocess, "run", run), mock.patch.object(cli.subprocess, "Popen", popen), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["front", "open"])
        return code, ran, out.getvalue(), err.getvalue()

    def test_front_open(self):
        url = "http://127.0.0.1:9100/"
        for env in ({"DISPLAY": ":0"}, {"WAYLAND_DISPLAY": "wayland-0"}):
            self.assertEqual(self.front_open("linux", env), (0, [["/x/xdg-open", url]], url + "\n", ""))
        self.assertEqual(self.front_open("linux", {}), (0, [], url + "\n", ""))
        self.assertEqual(self.front_open("darwin", {}), (0, [["/x/open", url]], "", ""))

    def test_front_open_says_when_it_is_not_ours(self):
        code, ran, out, err = self.front_open("linux", {"DISPLAY": ":0"}, state="stopped")
        self.assertEqual((code, ran, out), (1, [], ""))
        self.assertIn("helie front start", err)
        code, ran, out, err = self.front_open("linux", {"DISPLAY": ":0"}, state="other")
        self.assertEqual((code, ran, out), (1, [], ""))
        self.assertIn("FRONT_PORT", err)
        code, ran, _out, err = self.front_open("darwin", {}, state="stopped")
        self.assertEqual((code, len(ran)), (0, 1))
        self.assertIn("helie front start", err)

    def test_ssh_command(self):
        def said(connection):
            return self.front_open("linux", {"SSH_CONNECTION": connection, "USER": "ana"})[2]
        self.assertIn("run ssh -L 9100:127.0.0.1:9100 ana@10.0.0.9,", said("10.0.0.2 50000 10.0.0.9 22"))
        self.assertIn("run ssh -p 2222 -L 9100:127.0.0.1:9100 ana@10.0.0.9,", said("10.0.0.2 50000 10.0.0.9 2222"))
        self.assertIn("ana@this-machine", said("fe80::1%eth0 50000 fe80::2%eth0 22"))

    def test_front_state(self):
        class Answer(http.server.BaseHTTPRequestHandler):
            code, mark = 200, "X-Coord-Front"

            def do_GET(self):
                self.send_response(self.code)
                if self.mark:
                    self.send_header(self.mark, "1")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *a):
                pass
        server = http.server.HTTPServer(("127.0.0.1", 0), Answer)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        port = server.server_address[1]
        try:
            self.assertEqual(cli.front_state(port), "ours")
            Answer.code, Answer.mark = 403, "X-Coord-Other"
            self.assertEqual(cli.front_state(port), "other")
            Answer.mark = ""  # un autre programme qui refuse
            self.assertEqual(cli.front_state(port), "stopped")
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(cli.front_state(port), "stopped")

    def test_pip_refused_on_linux(self):
        err = io.StringIO()
        with mock.patch.object(sys, "platform", "linux"), mock.patch.object(cli, "channel", lambda: "pip"), \
                mock.patch.object(cli.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1)), \
                contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["upgrade"]), 1)
        self.assertIn("uv tool install helie", err.getvalue())


class Language(unittest.TestCase):
    def test_python_outside_macos(self):
        for env, want in LANG_CASES:
            with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(sys, "platform", "linux"), \
                    mock.patch.object(i18n, "lang_file", lambda: "/nonexistent/lang"):
                self.assertEqual(i18n._resolve(), want, env)

    def test_macos_keeps_its_own_language(self):
        with mock.patch.dict(os.environ, {"LANG": "fr_FR.UTF-8"}, clear=True), mock.patch.object(sys, "platform", "darwin"), \
                mock.patch.object(i18n, "_mac_lang", lambda: "en"), \
                mock.patch.object(i18n, "lang_file", lambda: "/nonexistent/lang"):
            self.assertEqual(i18n._resolve(), "en")

    def test_shell_follows_the_same_rule(self):
        tmp = tempfile.mkdtemp(prefix="helie-lang-")
        self.addCleanup(shutil.rmtree, tmp)
        shim(tmp, "defaults", "printf '(\\n    \"en-US\"\\n)\\n'")
        script = '. "%s"; printf %%s "$I18N_LANG"' % os.path.join(ROOT, "i18n.sh")

        def said(system, env):
            shim(tmp, "uname", "echo " + system)
            return subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                                  env=dict(env, HOME=tmp, PATH=tmp + ":/usr/bin:/bin")).stdout
        for env, want in LANG_CASES:
            self.assertEqual(said("Linux", env), want, env)
        self.assertEqual(said("Darwin", {"LANG": "fr_FR.UTF-8"}), "en")


class Installed(unittest.TestCase):
    """L'installeur et les scripts qu'il pose, avec un HOME temporaire et un faux claude et un faux gh."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="helie-linux-"))
        self.addCleanup(shutil.rmtree, self.tmp)
        self.home, self.shims, self.project = (os.path.join(self.tmp, n) for n in ("home", "shims", "project"))
        for d in (self.home, self.shims, self.project):
            os.makedirs(d)
        # systemctl aussi : sans doublure, ces tests verraient (et pourraient toucher) le vrai systemd de la machine
        for name in ("claude", "gh", "curl", "launchctl", "defaults", "systemctl"):
            shim(self.shims, name, "exit 1")
        self.system("Linux")
        self.env = {"HOME": self.home, "PATH": self.shims + ":/usr/bin:/bin:/usr/sbin:/sbin", "HELIE_LANG": "en",
                    "FRONT": "off", "AUTOSTART": "off", "FRONT_PORT": "18765"}
        subprocess.run(["git", "init", "-q"], cwd=self.project, env=self.env, check=True)

    def system(self, name):
        shim(self.shims, "uname", "echo " + name)

    def install(self, **env):
        return subprocess.run(["bash", INSTALLER], cwd=self.project, env=dict(self.env, **env), capture_output=True,
                              text=True)

    def test_required_tools_are_checked_before_anything(self):
        for missing in ("git", "python3", "awk"):
            folder = os.path.join(self.tmp, "without-" + missing)
            os.makedirs(folder)
            for d in ("/usr/bin", "/bin"):
                for name in os.listdir(d):
                    if name not in (missing, "uname", "apt-get") and not os.path.lexists(os.path.join(folder, name)):
                        os.symlink(os.path.join(d, name), os.path.join(folder, name))
            shim(folder, "uname", "echo Linux")
            shim(folder, "apt-get", "exit 1")
            r = subprocess.run([shutil.which("bash"), INSTALLER], cwd=self.project, env=dict(self.env, PATH=folder),
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 1, missing)
            package = "gawk" if missing == "awk" else missing
            said = [line for line in r.stderr.splitlines() if "is required" in line]
            self.assertEqual(len(said), 1, r.stderr)
            self.assertIn("'%s'" % missing, said[0])
            self.assertIn("sudo apt install %s" % package, said[0])
            self.assertNotIn("root of a git repository", r.stderr)
            self.assertEqual(os.listdir(self.home), [])
            self.assertEqual(os.listdir(self.project), [".git"])

    def test_linux_end_texts_language_and_private_folder(self):
        env = dict(LANG="fr_FR.UTF-8", AUTOSTART="on")
        del self.env["HELIE_LANG"]
        r = self.install(**env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        data = os.path.join(self.home, ".claude-coord")
        with open(os.path.join(data, "_front", "lang"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "fr\n")
        self.assertIn("Après un redémarrage de cet ordinateur", r.stdout)
        self.assertNotIn("veille", r.stdout)
        self.assertEqual(stat.S_IMODE(os.stat(data).st_mode), 0o700)

    def test_what_the_units_do_is_said_with_systemd(self):
        shim(self.shims, "systemctl", "exit 0")
        shim(self.shims, "timeout", 'shift; exec "$@"')
        r = self.install(AUTOSTART="on")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("asks the system not to sleep", r.stdout)
        self.assertIn("restart by themselves when you log in", r.stdout)
        self.assertNotIn("After a restart of this computer", r.stdout)

    def test_what_launchd_does_is_still_said_on_macos(self):
        self.system("Darwin")
        r = self.install(AUTOSTART="on")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("The supervisor prevents sleep", r.stdout)
        self.assertIn("restart by themselves when you log in", r.stdout)
        self.assertNotIn("After a restart of this computer", r.stdout)

    def test_a_folder_of_your_own_keeps_its_rights(self):
        mine = os.path.join(self.tmp, "mine")
        os.makedirs(mine)
        os.chmod(mine, 0o755)
        r = self.install(COORD_DIR=mine)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(stat.S_IMODE(os.stat(mine).st_mode), 0o755)

    def test_claude_outside_the_path(self):
        os.remove(os.path.join(self.shims, "claude"))
        local = os.path.join(self.home, ".local", "bin")
        os.makedirs(local)
        shim(local, "claude", "exit 1")
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('export PATH="$HOME/.local/bin:$PATH"', r.stderr)

    def test_no_coordinator_without_claude(self):
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        shim(os.path.join(self.project, "coord"), "watch.sh", "exit 0")  # no supervisor here
        os.remove(os.path.join(self.shims, "claude"))
        r = subprocess.run(["bash", "coord/start-coordinator.sh"], cwd=self.project, env=self.env,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("the coordinator is not started", r.stderr)
        self.assertNotIn("To talk to it", r.stdout)

    def start(self, claude):
        """start-coordinator.sh avec ce faux claude ($1 $2 : la commande demandée)."""
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        shim(os.path.join(self.project, "coord"), "watch.sh", "exit 0")
        shim(self.shims, "claude", claude)
        launched = os.path.join(self.home, ".claude-coord", "project", "COORDINATOR_LAUNCH")
        r = subprocess.run(["bash", "coord/start-coordinator.sh"], cwd=self.project, env=self.env, capture_output=True,
                           text=True)
        return r, os.path.exists(launched)

    def test_coordinator_that_did_not_start(self):
        r, noted = self.start('case "$1" in --bg) echo "Workspace not trusted." ;; *) exit 1 ;; esac')
        self.assertEqual((r.returncode, noted), (1, False), r.stdout + r.stderr)
        self.assertIn("Workspace not trusted.", r.stderr)
        self.assertNotIn("To talk to it", r.stdout)

    def test_coordinator_signed_out_or_not(self):
        fake = ('case "$1" in --bg) echo "backgrounded · 1234 · coordinator-project" ;; '
                'auth) echo \'{ "loggedIn": %s }\'; exit 1 ;; *) exit 1 ;; esac')
        r, noted = self.start(fake % "false")
        self.assertEqual((r.returncode, noted), (0, True), r.stdout + r.stderr)
        self.assertIn("not seem to be signed in", r.stderr)
        self.assertIn("To talk to it", r.stdout)
        r, _noted = self.start(fake % "true")
        self.assertNotIn("signed in", r.stderr)

    def test_a_failed_coordinator_gets_a_message_not_a_respawn(self):
        calls = os.path.join(self.tmp, "calls")
        fake = ("[ \"$1\" = agents ] || printf '%%s\\n' \"$*\" >> '%s'\n"
                "[ \"$1\" = agents ] && cat '%s.json'\n[ \"$1\" != auth ]" % (calls, calls))

        def run(state, pid, *args, paused=False):
            with open(calls + ".json", "w", encoding="utf-8") as f:
                json.dump([{"id": "ab12", "sessionId": "sid-1", "name": "coordinator-project", "kind": "background",
                            "cwd": os.path.realpath(self.project), "startedAt": 1, "state": state, "pid": pid}], f)
            open(calls, "w").close()
            mark = os.path.join(self.home, ".claude-coord", "project", "PAUSED")
            if paused:
                open(mark, "w").close()
            elif os.path.exists(mark):
                os.remove(mark)
            r = subprocess.run(["bash", "coord/start-coordinator.sh"] + list(args), cwd=self.project, env=self.env,
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            with open(calls, encoding="utf-8") as f:
                return [line for line in f.read().splitlines() if not line.startswith("auth")], r.stdout
        self.start(fake)
        shim(self.shims, "sleep", "exit 0")
        back = "Check where the project stands, then pick your work back up where you left off."
        did, said = run("failed", None)
        self.assertEqual(did, ["--resume sid-1 --bg Your session stopped on an error. " + back])
        self.assertIn("it is getting back to work", said)
        self.assertEqual(run("failed", 1, "Go on")[0], ["stop ab12", "--resume sid-1 --bg Go on"])  # ouverte : arrêtée d'abord
        did, said = run("failed", None, paused=True)
        self.assertEqual(did, [])  # l'échec reste noté : il sera signalé quand la pause sera levée
        self.assertIn("lift the pause", said)
        self.assertEqual(run("stopped", None)[0], ["respawn ab12"])
        self.assertEqual(run("done", 1)[0], [])
        copy = run("failed", None, "--relaunch")[0]
        self.assertEqual(len(copy), 1)
        self.assertIn("--agent coordinator", copy[0])
        self.assertIn("pick your work back up", copy[0])
        for state, paused in (("failed", True), ("done", False)):
            self.assertIn("wait for my next instruction", run(state, None, "--relaunch", paused=paused)[0][0])

    def test_status_says_when_gh_is_missing_or_fails(self):
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

        def status():
            r = subprocess.run(["bash", "coord/status.sh"], cwd=self.project, env=self.env, capture_output=True,
                               text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            return r.stdout
        shim(self.shims, "claude", "echo '[]'")
        shim(self.shims, "gh", "echo 'please run gh auth login' >&2; echo more >&2; exit 4")
        self.assertIn("gh failed, the pull requests are not listed: please run gh auth login\n", status())
        shim(self.shims, "gh", "echo '12  a fix'")
        self.assertIn("== Open PRs: .\n12  a fix\n", status())
        os.remove(os.path.join(self.shims, "gh"))
        if not shutil.which("gh", path=self.env["PATH"]):
            self.assertIn("gh cannot be found", status())

    def test_missing_claude_and_gh_say_where_to_get_them(self):
        for name in ("claude", "gh"):
            os.remove(os.path.join(self.shims, name))
        if shutil.which("claude", path=self.env["PATH"]) or shutil.which("gh", path=self.env["PATH"]):
            self.skipTest("claude ou gh installé sur ce système")
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("https://docs.claude.com/en/docs/claude-code/setup", r.stderr)
        self.assertIn("https://cli.github.com, not from the Ubuntu or Debian package", r.stderr)

    def test_path_that_is_not_utf8_is_refused_before_anything(self):
        folder = os.fsencode(self.tmp) + b"/proj\xe9t"
        try:
            os.makedirs(folder)
        except OSError:
            self.skipTest("ce système de fichiers refuse ce nom")
        subprocess.run(["git", "init", "-q"], cwd=folder, env=self.env, check=True)
        r = subprocess.run(["bash", INSTALLER], cwd=folder, env=self.env, capture_output=True)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn(b"not UTF-8", r.stderr)
        self.assertEqual(os.listdir(folder), [b".git"])
        self.assertEqual(os.listdir(self.home), [])

    def test_installs_without_cmp(self):
        folder = os.path.join(self.tmp, "without-cmp")
        os.makedirs(folder)
        for d in ("/usr/bin", "/bin"):
            for name in os.listdir(d):
                if name not in ("cmp", "uname") and name not in os.listdir(self.shims) \
                        and not os.path.lexists(os.path.join(folder, name)):
                    os.symlink(os.path.join(d, name), os.path.join(folder, name))
        self.env["PATH"] = self.shims + ":" + folder
        for _again in (1, 2):
            r = subprocess.run([shutil.which("bash"), INSTALLER], cwd=self.project, env=self.env, capture_output=True,
                               text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertNotIn("cmp:", r.stderr)
        self.assertNotIn("differs", r.stdout)
        self.assertNotIn("updated:", r.stdout)

    def test_front_of_another_account_holds_the_port(self):
        marked = [True]

        class Refuse(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(403)
                if marked:
                    self.send_header("X-Coord-Other", "1")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *a):
                pass
        server = http.server.HTTPServer(("127.0.0.1", 0), Refuse)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        data = os.path.join(self.tmp, "data")
        os.makedirs(data)
        with open(os.path.join(data, "config.env"), "w", encoding="utf-8") as f:
            f.write("FRONT_PORT='%d'\nFRONT_TAILSCALE='off'\nFRONT_AUTOSTART='off'\n" % server.server_address[1])

        def start():
            r = subprocess.run(["bash", os.path.join(ROOT, "front.sh"), "start"], env=dict(self.env, HELIE_DATA=data),
                               capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            return r.stderr
        said = start()
        self.assertIn("another account", said)
        self.assertIn("helie refresh", said)
        self.assertLess(said.index("helie front stop"), said.index("FRONT_PORT='"))
        self.assertRegex(said, r"FRONT_PORT='\d+'")
        marked.clear()
        said = start()
        self.assertNotIn("another account", said)
        self.assertIn("may be taken", said)

    def test_changing_the_front_port_leaves_no_new_file(self):
        data = os.path.join(self.home, ".claude-coord", "_front")
        rules = os.path.join(self.project, "coord", "child-settings.json")
        self.assertEqual(self.install().returncode, 0)
        os.makedirs(data, exist_ok=True)
        # toute écriture que front.sh accepte : la dernière ligne l'emporte, avec ou sans guillemets
        for port, text in (("18766", "FRONT_PORT='18766'\n"), ("18767", "FRONT_PORT=18767\n"),
                           ("18768", 'FRONT_PORT="18768"  # mine\n'), ("18769", "FRONT_PORT='8765'\nFRONT_PORT='18769'\n"),
                           ("18769", "FRONT_PORT='18769'\n")):
            with open(os.path.join(data, "config.env"), "w", encoding="utf-8") as f:
                f.write(text)
            r = self.install()
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            with open(rules, encoding="utf-8") as f:
                self.assertIn("Bash(*localhost:%s*)" % port, f.read())
            self.assertFalse(os.path.exists(rules + ".new"), r.stdout)
            with mock.patch.object(cli, "front_dir", lambda: data):
                self.assertEqual(cli.front_port(), port)

    def test_a_broken_python_is_not_a_wrong_name(self):
        shim(self.shims, "python3", "echo version not installed >&2; exit 1")
        r = self.install()
        self.assertEqual(r.returncode, 1)
        self.assertIn("version not installed", r.stderr)
        self.assertNotIn("UTF-8", r.stderr)
        self.assertEqual(os.listdir(self.project), [".git"])

    def test_root_may_not_bypass_permissions(self):
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        shim(self.shims, "id", "echo 0")
        r = subprocess.run(["bash", "coord/set-mode.sh", "bypassPermissions"], cwd=self.project, env=self.env,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("for root", r.stderr)
        r = self.install(PERMISSION_MODE="bypassPermissions")
        self.assertEqual(r.returncode, 1)
        self.assertIn("refuses the bypassPermissions mode for root", r.stderr)


if __name__ == "__main__":
    unittest.main()
