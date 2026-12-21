"""The helie package and command, and the Version block of the front.

No network, no real folder, no real package manager: every outside command is replaced by a stand-in, and the data
of the front goes to a temporary folder."""
import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import helie  # noqa: E402
from helie import cli  # noqa: E402
import i18n  # noqa: E402
import ui  # noqa: E402

_DATA = tempfile.mkdtemp(prefix="helie-package-")
_saved = os.environ.get("HELIE_DATA")
os.environ["HELIE_DATA"] = _DATA  # before the import: front.py keeps its files there
_spec = importlib.util.spec_from_file_location("front_package", os.path.join(ROOT, "front.py"))
F = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(F)
if _saved is None:
    del os.environ["HELIE_DATA"]
else:
    os.environ["HELIE_DATA"] = _saved


def tearDownModule():
    shutil.rmtree(_DATA, ignore_errors=True)


def helie_files():
    with open(os.path.join(ROOT, "install-coordinator.sh"), encoding="utf-8") as f:
        return re.search(r"^HELIE_FILES=\(\n(.*?)\n\)$", f.read(), re.M | re.S).group(1).split()


def installed_in(n):
    """The last line of a refresh, in the language of the tests (another test may have set French)."""
    return i18n.form(n, "Helie %s is installed in %d project.", "Helie %s is installed in %d projects.") % (helie.version(), n)


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)


class Package(unittest.TestCase):
    def test_the_wheel_carries_every_file_the_installer_reads(self):
        with open(os.path.join(ROOT, "pyproject.toml"), encoding="utf-8") as f:
            text = f.read()
        wheel = dict(re.findall(r'^"([^"]+)" = "helie/([^"]+)"$', text, re.M))
        self.assertTrue(all(k == v for k, v in wheel.items()), wheel)  # each file keeps its place under helie/
        sdist = re.search(r"\[tool\.hatch\.build\.targets\.sdist\]\ninclude = \[(.*?)\]", text, re.S).group(1)
        sdist = re.findall(r'"/([^"]+)"', sdist)
        for rel in helie_files() + ["install-coordinator.sh"]:
            top = rel.split("/")[0]
            self.assertTrue(rel in wheel or top in wheel, rel)
            self.assertTrue(rel in sdist or top in sdist, rel)
        self.assertIn("helie", sdist)
        self.assertIn('helie = "helie.cli:main"', text)

    def test_one_version(self):
        with open(os.path.join(ROOT, "VERSION"), encoding="utf-8") as f:
            v = f.read()
        self.assertRegex(v, r"^\d+\.\d+\.\d+\n$")
        self.assertEqual(helie.version(), v.strip())
        self.assertEqual(helie.source_dir(), ROOT)  # in a clone, the Helie folder is the repository

    def test_version_order(self):
        for newer, older in (("0.2.1", "0.2.0"), ("0.10.0", "0.9.9"), ("1.0.0", "1.0.0rc1"), ("0.3", "0.2.9")):
            self.assertTrue(cli.is_newer(newer, older), (newer, older))
            self.assertFalse(cli.is_newer(older, newer), (older, newer))
            self.assertEqual(F.version_key(newer), cli.version_key(newer))
        for newer, older in (("0.2.0.post1", "0.2.0"), ("0.2.0.1", "0.2.0"), ("0.2.1", "0.2.0.post1")):
            self.assertTrue(cli.is_newer(newer, older), (newer, older))  # a post-release comes after its release
            self.assertEqual(F.version_key(newer), cli.version_key(newer))
        self.assertFalse(cli.is_newer("0.2.0", "0.2.0"))
        self.assertFalse(cli.is_newer("garbage", "0.1.0"))


class Command(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="helie-cli-"))
        self.data = os.path.join(self.tmp, "_front")
        os.makedirs(self.data)
        # HELIE_LANG: without it, i18n asks macOS for its language with a subprocess, which these tests replace.
        # KB_BIN: the front's programs of this test (none, unless a test puts some); HELIE_PYPI_JSON: no network.
        self.bin = os.path.join(self.tmp, "_bin")
        self.env = mock.patch.dict(os.environ, {"HELIE_DATA": self.data, "HELIE_LANG": "en",
                                                "KB_BIN": os.path.join(self.bin, "kb"),
                                                "HELIE_PYPI_JSON": "file://" + os.path.join(self.tmp, "no-pypi.json")})
        self.env.start()
        # override: English here, without leaving it in i18n's memory for the tests that come after
        self.lang = i18n.override("en")
        self.lang.__enter__()

    def tearDown(self):
        self.lang.__exit__(None, None, None)
        self.env.stop()
        shutil.rmtree(self.tmp)

    def fake_package(self, marker):
        """A folder that looks like the virtual environment of a tool installed by uv or pipx."""
        prefix = os.path.join(self.tmp, "venv")
        pkg = os.path.join(prefix, "lib", "site-packages", "helie")
        os.makedirs(pkg)
        open(os.path.join(prefix, marker), "w").close()
        return prefix, pkg

    def test_channel(self):
        self.assertEqual(cli.channel(), "git")  # this repository
        for marker, how in (("uv-receipt.toml", "uv"), ("pipx_metadata.json", "pipx")):
            prefix, pkg = self.fake_package(marker)
            with mock.patch.object(cli, "SRC", pkg), mock.patch.object(sys, "prefix", prefix):
                self.assertEqual(cli.channel(), how)
            shutil.rmtree(prefix)
        cellar = os.path.join(self.tmp, "opt", "Cellar", "helie", "0.2.0", "libexec", "helie")
        os.makedirs(cellar)
        with mock.patch.object(cli, "SRC", cellar), mock.patch.object(sys, "prefix", self.tmp):
            self.assertEqual(cli.channel(), "brew")
        with mock.patch.object(cli, "SRC", self.tmp), mock.patch.object(sys, "prefix", self.tmp):
            self.assertEqual(cli.channel(), "pip")

    def test_upgrade_commands(self):
        with mock.patch.object(cli, "find_tool", lambda name: "/x/" + name):
            self.assertEqual(cli.upgrade_command("uv"), ["/x/uv", "tool", "upgrade", "helie"])
            self.assertEqual(cli.upgrade_command("pipx"), ["/x/pipx", "upgrade", "helie"])
            self.assertEqual(cli.upgrade_command("brew"), ["/x/brew", "upgrade", "helie"])
        self.assertEqual(cli.upgrade_command("pip"), [sys.executable, "-m", "pip", "install", "--upgrade", "helie"])
        self.assertIsNone(cli.upgrade_command("git"))
        with mock.patch.object(cli, "find_tool", lambda name: None):
            self.assertIsNone(cli.upgrade_command("uv"))

    def test_a_clone_is_never_upgraded_by_the_command(self):
        with mock.patch.object(cli.subprocess, "run", side_effect=AssertionError("nothing may run")):
            self.assertEqual(cli.main(["upgrade"]), 2)

    def test_upgrade_then_refresh_with_the_new_code(self):
        calls = []

        def run(cmd, **kw):
            calls.append(cmd)
            if cmd[-1] == "--version":
                return subprocess.CompletedProcess(cmd, 0, "helie 99.0.0\n", "")
            return subprocess.CompletedProcess(cmd, 0)
        with mock.patch.object(cli, "channel", lambda: "uv"), mock.patch.object(cli, "find_tool", lambda n: "/x/" + n), \
                mock.patch.object(cli, "cli_command", lambda: ["/bin/helie"]), mock.patch.object(cli.subprocess, "run", run):
            self.assertEqual(cli.main(["upgrade"]), 0)
        self.assertEqual(calls, [["/x/uv", "tool", "upgrade", "helie"], ["/bin/helie", "--version"], ["/bin/helie", "refresh"]])

    def test_nothing_new_means_no_refresh(self):
        calls = []

        def run(cmd, **kw):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "helie %s\n" % helie.version(), "")
        with mock.patch.object(cli, "channel", lambda: "pipx"), mock.patch.object(cli, "find_tool", lambda n: "/x/" + n), \
                mock.patch.object(cli, "cli_command", lambda: ["/bin/helie"]), mock.patch.object(cli.subprocess, "run", run):
            self.assertEqual(cli.main(["upgrade"]), 0)
        self.assertEqual(calls, [["/x/pipx", "upgrade", "helie"], ["/bin/helie", "--version"]])
        with open(os.path.join(self.data, "install.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["command"], ["/bin/helie"])

    def upgrade_with_nothing_new(self, how="uv"):
        calls = []

        def run(cmd, **kw):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "helie %s\n" % helie.version(), "")
        err = io.StringIO()
        with mock.patch.object(cli, "channel", lambda: how), mock.patch.object(cli, "find_tool", lambda n: "/x/" + n), \
                mock.patch.object(cli, "cli_command", lambda: ["/bin/helie"]), mock.patch.object(cli.subprocess, "run", run), \
                contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = cli.main(["upgrade"])
        return code, calls, err.getvalue()

    def test_programs_left_behind_are_refreshed(self):
        # uv tool upgrade --all, or a refresh that stopped: the package is new, the front's programs are not
        os.makedirs(self.bin)
        open(os.path.join(self.bin, "front.py"), "w").close()
        with open(os.path.join(self.bin, "VERSION"), "w", encoding="utf-8") as f:
            f.write("0.0.1\n")
        code, calls, _err = self.upgrade_with_nothing_new()
        self.assertEqual((code, calls[-1]), (0, ["/bin/helie", "refresh"]))
        os.remove(os.path.join(self.bin, "VERSION"))  # installed from a 0.1.0 clone, which had no VERSION
        self.assertEqual(self.upgrade_with_nothing_new()[1][-1], ["/bin/helie", "refresh"])
        with open(os.path.join(self.bin, "VERSION"), "w", encoding="utf-8") as f:
            f.write(helie.version() + "\n")
        self.assertEqual(self.upgrade_with_nothing_new()[1][-1], ["/bin/helie", "--version"])

    def test_a_pinned_version_is_said(self):
        path = os.path.join(self.tmp, "pypi.json")
        write_json(path, {"info": {"version": "99.0.0"}})
        with mock.patch.dict(os.environ, {"HELIE_PYPI_JSON": "file://" + path}):
            code, calls, err = self.upgrade_with_nothing_new()
        self.assertEqual(code, 1)
        self.assertNotIn(["/bin/helie", "refresh"], calls)
        self.assertIn("uv tool install helie@latest", err)

    def test_install_json_says_where_the_tool_keeps_helie(self):
        prefix, pkg = self.fake_package("uv-receipt.toml")
        with mock.patch.object(cli, "SRC", pkg), mock.patch.object(sys, "prefix", prefix), \
                mock.patch.object(cli, "cli_command", lambda: [os.path.join(self.tmp, "bin", "helie")]):
            cli.record_install()
        with open(os.path.join(self.data, "install.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["env"], {"UV_TOOL_DIR": self.tmp, "UV_TOOL_BIN_DIR": os.path.join(self.tmp, "bin")})

    def test_a_failed_upgrade_changes_nothing(self):
        with mock.patch.object(cli, "channel", lambda: "uv"), mock.patch.object(cli, "find_tool", lambda n: "/x/" + n), \
                mock.patch.object(cli.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 3)):
            self.assertEqual(cli.main(["upgrade"]), 3)
        self.assertFalse(os.path.exists(os.path.join(self.data, "install.json")))

    def projects(self):
        rows = []
        for name, repo_level in (("alpha", True), ("beta", False)):
            root, coord = os.path.join(self.tmp, name), os.path.join(self.tmp, "coord-" + name)
            os.makedirs(coord)
            os.makedirs(os.path.join(root, ".claude", "agents") if repo_level else root)
            if repo_level:
                open(os.path.join(root, ".claude", "agents", "coordinator.md"), "w").close()
            rows.append("%s\t%s\t%s" % (name, coord, root))
        rows.append("gone\t%s\t%s" % (os.path.join(self.tmp, "nowhere"), self.tmp))
        with open(os.path.join(self.data, "projects.tsv"), "w", encoding="utf-8") as f:
            f.write("\n".join(rows) + "\n")

    def test_refresh_installs_each_project_as_it_was(self):
        self.projects()
        seen = []

        def installer(folder, user, quiet=False, env=None):
            seen.append((os.path.basename(folder), user, env["PROJECT_NAME"], os.path.basename(env["COORD_DIR"]), env["HELIE_DATA"]))
            for key in ("PROFILE", "FRONT", "AUTOSTART", "KB_BIN"):  # never those of the environment helie runs in
                self.assertNotIn(key, env)
            return subprocess.CompletedProcess([], 0, "created: x\nWarning: something to know\n")
        out = io.StringIO()
        with mock.patch.object(cli, "run_installer", installer), mock.patch.object(cli, "supported_system", lambda: True), \
                mock.patch.dict(os.environ, {"PROFILE": "max", "FRONT": "/some/folder", "AUTOSTART": "off"}), \
                contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["refresh"]), 0)
        self.assertEqual(seen, [("alpha", False, "alpha", "coord-alpha", self.data), ("beta", True, "beta", "coord-beta", self.data)])
        self.assertIn(installed_in(2), out.getvalue())
        with open(os.path.join(self.data, "install.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["version"], helie.version())

    def test_refresh_keeps_each_projects_own_settings(self):
        # a folder whose name is not a project name (« Mon Projet »), and settings given at its installation
        root, coord = os.path.join(self.tmp, "Mon Projet"), os.path.join(self.tmp, "elsewhere", "Mon Projet")
        os.makedirs(os.path.join(root, "coord"))
        os.makedirs(coord)
        with open(os.path.join(root, "coord", "config.env"), "w", encoding="utf-8") as f:
            f.write("COORD_DIR='%s'\nPROJECT_NAME='Mon Projet'\nCHILD_PERMISSION_MODE='bypassPermissions'\nKB_BIN='/x/bin/kb'\n"
                    "AUTO_CLEAN='off'\nAUTOSTART='off'  # a comment\nFRONT='off'\nFRONT_DIR='/x/front'\n" % coord)
        open(os.path.join(root, "a.md.new"), "w").close()
        with open(os.path.join(self.data, "projects.tsv"), "w", encoding="utf-8") as f:
            f.write("Mon-Projet\t%s\t%s\n" % (coord, root))
        seen = []

        def installer(folder, user, quiet=False, env=None):
            seen.append(env)
            return subprocess.CompletedProcess([], 0, "created: x\nalready exists and differs -> new version in %s/a.md.new\n"
                                               "already exists and differs -> new version in coord/child-settings.json.new\n"
                                               "settings added to coord/config.env: PR_WATCH\nkept: y\n" % root)
        out = io.StringIO()
        with mock.patch.object(cli, "run_installer", installer), mock.patch.object(cli, "supported_system", lambda: True), \
                contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["refresh"]), 0)
        env = seen[0]
        self.assertNotIn("PROJECT_NAME", env)  # the installer takes the folder's name again, as at the installation
        self.assertEqual({k: env.get(k) for k in ("COORD_DIR", "KB_BIN", "FRONT", "AUTOSTART", "AUTO_CLEAN")},
                         {"COORD_DIR": coord, "KB_BIN": "/x/bin/kb", "FRONT": "off", "AUTOSTART": "off", "AUTO_CLEAN": "off"})
        self.assertNotIn("PERMISSION_MODE", env)  # the installer keeps the project's mode by itself
        shown = out.getvalue()
        self.assertIn("  already exists and differs -> new version in %s/a.md.new" % root, shown)  # you learn about it
        self.assertNotIn("child-settings.json.new", shown)  # completed instead, and removed: nothing to compare
        self.assertIn("  settings added to coord/config.env: PR_WATCH", shown)
        self.assertNotIn("created: x", shown)
        self.assertIn(installed_in(1), shown)

    def test_refresh_waits_for_messages_on_their_way(self):
        self.projects()
        write_json(os.path.join(self.tmp, "coord-beta", "outbox.json"), {"coordinator": [{"id": "1", "text": "x", "state": "sending"}]})
        with mock.patch.object(cli, "run_installer", side_effect=AssertionError("must wait")), \
                mock.patch.object(cli, "supported_system", lambda: True), mock.patch.object(cli, "QUIET_WAIT", 0):
            self.assertEqual(cli.main(["refresh"]), 1)
        write_json(os.path.join(self.tmp, "coord-beta", "outbox.json"), {"coordinator": [{"id": "1", "text": "x", "state": "queued"}]})
        self.assertEqual(cli.messages_on_their_way(cli.registered_projects()), [])

    def test_latest_version_from_a_local_file(self):
        path = os.path.join(self.tmp, "pypi.json")
        write_json(path, {"info": {"version": "9.8.7"}})
        with mock.patch.dict(os.environ, {"HELIE_PYPI_JSON": "file://" + path}):
            self.assertEqual(cli.latest_version(), "9.8.7")
        with mock.patch.dict(os.environ, {"HELIE_PYPI_JSON": "file://" + os.path.join(self.tmp, "missing.json")}):
            self.assertIsNone(cli.latest_version())


class FrontVersion(unittest.TestCase):
    def setUp(self):
        for name in ("install.json", "update.json", "upgrade.json", "upgrade.log"):
            try:
                os.remove(os.path.join(F.FRONT, name))
            except OSError:
                pass
        F._UPGRADE.clear()
        self.patches = [mock.patch.object(F, "dev_commit", lambda: None), mock.patch.object(F, "helie_version", lambda: "0.2.0")]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def installed(self, latest=None, **more):
        write_json(os.path.join(F.FRONT, "install.json"), dict({"version": "0.2.0", "channel": "uv", "command": ["/bin/helie"]}, **more))
        if latest:
            write_json(os.path.join(F.FRONT, "update.json"), {"checked": int(time.time()), "latest": latest})

    def test_states(self):
        self.assertEqual(F.helie_info()["channel"], "clone")
        self.installed()
        self.assertNotIn("latest", F.helie_info())
        self.installed(latest="0.2.0")
        self.assertNotIn("latest", F.helie_info())
        self.installed(latest="0.3.0")
        info = F.helie_info()
        self.assertEqual((info["channel"], info["latest"], info["running"], info["failed"]), ("uv", "0.3.0", False, None))
        with mock.patch.object(F, "dev_commit", lambda: "abc1234"):
            self.assertEqual(F.helie_info()["channel"], "git")

    def test_the_block(self):
        self.installed(latest="0.3.0")
        html = ui.helie_block(F.helie_info(), "tok", True)
        self.assertIn('action="/helie/mise-a-jour"', html)
        self.assertIn("0.3.0", html)
        self.assertNotIn('action="/helie/mise-a-jour"', ui.helie_block(F.helie_info(), "", False))
        self.assertNotIn("<form", ui.helie_block({"version": "0.2.0", "channel": "git", "commit": "abc1234"}, "tok", True))
        self.assertIn("abc1234", ui.helie_block({"version": "0.2.0", "channel": "git", "commit": "abc1234"}, "tok", True))

    def test_check_once_a_day(self):
        self.installed()
        path = os.path.join(F.FRONT, "pypi.json")
        write_json(path, {"info": {"version": "0.4.0"}})
        with mock.patch.object(F, "PYPI_JSON", "file://" + path):
            self.assertTrue(F.check_update())
            self.assertFalse(F.check_update())  # read less than a day ago
            self.assertEqual(F.helie_info()["latest"], "0.4.0")
            with mock.patch.object(F, "UPDATE_CHECK", False):
                os.remove(os.path.join(F.FRONT, "update.json"))
                self.assertFalse(F.check_update())

    def test_an_unread_pypi_is_not_up_to_date(self):
        self.installed()
        with mock.patch.object(F, "PYPI_JSON", "file://" + os.path.join(F.FRONT, "missing.json")):
            self.assertTrue(F.check_update())
            self.assertFalse(F.check_update())  # tried again in an hour, not at once
        info = F.helie_info()
        self.assertFalse(info["checked"])
        self.assertNotIn(i18n._("up to date"), ui.helie_block(info, "tok", True))
        write_json(os.path.join(F.FRONT, "update.json"), {"checked": int(time.time()) - 10, "latest": "0.2.0"})
        self.assertIn(i18n._("up to date"), ui.helie_block(F.helie_info(), "tok", True))

    def test_start_upgrade(self):
        self.assertFalse(F.start_upgrade()[0])  # not installed by a package manager
        self.installed(latest="0.3.0")
        started = []

        class Proc:
            pid = 4242

            def poll(self):
                return None

            def wait(self):
                return 0

        def popen(cmd, **kw):
            started.append((cmd, kw.get("start_new_session")))
            return Proc()
        with mock.patch.object(F, "projects", lambda: []), mock.patch.object(F.subprocess, "Popen", popen):
            self.assertEqual(F.start_upgrade(), (True, ""))
            self.assertTrue(F.helie_info()["running"])
            self.assertFalse(F.start_upgrade()[0])  # already running
            F._UPGRADE["started"] -= F.UPGRADE_MAX + 1
            self.assertFalse(F.helie_info()["running"])  # stuck for too long: the button comes back
        self.assertEqual(started, [(["/bin/sh", "-c", '"$@"; echo "helie-exit $?"', "sh", "/bin/helie", "upgrade"], True)])

    def test_the_upgrade_finds_the_tool_where_it_keeps_helie(self):
        self.installed(latest="0.3.0", env={"UV_TOOL_DIR": "/x/tools", "PATH": "/evil", "UV_TOOL_BIN_DIR": 3})
        envs = []

        class Proc:
            pid = 4243

            def poll(self):
                return 0

            def wait(self):
                return 0
        with mock.patch.object(F, "projects", lambda: []), \
                mock.patch.object(F.subprocess, "Popen", lambda cmd, **kw: envs.append(kw["env"]) or Proc()):
            self.assertTrue(F.start_upgrade()[0])
        self.assertEqual(envs[0]["UV_TOOL_DIR"], "/x/tools")
        self.assertNotEqual(envs[0]["PATH"], "/evil")  # only the tool folders are taken from install.json
        self.assertNotIn("UV_TOOL_BIN_DIR", envs[0])

    def test_no_upgrade_while_a_message_is_on_its_way(self):
        self.installed(latest="0.3.0")
        coord = os.path.join(F.FRONT, "coord-x")
        write_json(os.path.join(coord, "outbox.json"), {"coordinator": [{"id": "1", "text": "x", "state": "delivering"}]})
        with mock.patch.object(F, "projects", lambda: [("x", coord)]), \
                mock.patch.object(F.subprocess, "Popen", side_effect=AssertionError("must not start")):
            self.assertFalse(F.start_upgrade()[0])

    def test_a_failed_upgrade_is_shown(self):
        self.installed(latest="0.3.0")
        with open(os.path.join(F.FRONT, "upgrade.log"), "w", encoding="utf-8") as f:
            f.write("uv: error\nhelie-exit 1\n")
        self.assertTrue(F.helie_info()["failed"].endswith("upgrade.log"))
        log = os.path.join(F.FRONT, "upgrade.log")
        os.utime(log, (time.time() - 60, time.time() - 60))
        self.installed(latest="0.3.0", at=int(time.time()))  # repaired since, from a terminal
        self.assertIsNone(F.helie_info()["failed"])
        with open(log, "w", encoding="utf-8") as f:
            f.write("Helie 0.3.0 is installed in 2 projects.\nhelie-exit 0\n")
        self.assertIsNone(F.helie_info()["failed"])


class _Handler(F.Handler):
    """A request to the front, without a socket: what it answers is kept in sent."""
    def __init__(self, path, form):
        body = F.urllib.parse.urlencode(form).encode("utf-8")
        self.path = path
        self.headers = {"Content-Length": str(len(body)), "Content-Type": "application/x-www-form-urlencoded"}
        self.rfile = io.BytesIO(body)
        self.sent = None

    def may_act(self):
        return True

    def host_ok(self):
        return True

    def redirect(self, where, extra=None):
        self.sent = ("redirect", where)

    def reply(self, code, body, ctype=None, *a, **k):
        self.sent = ("reply", code)


class FrontButton(unittest.TestCase):
    def post(self, form):
        h = _Handler("/helie/mise-a-jour", form)
        h.do_POST()
        return h.sent

    def test_the_button_starts_the_upgrade(self):
        with mock.patch.object(F, "start_upgrade", lambda: (True, "")):
            self.assertEqual(self.post({"token": F.TOKEN}), ("redirect", "/#helie"))
        with mock.patch.object(F, "start_upgrade", side_effect=AssertionError("expired page: nothing starts")):
            self.assertNotEqual(self.post({"token": "old"}), ("redirect", "/#helie"))
        with mock.patch.object(F, "start_upgrade", lambda: (False, "busy")):
            self.assertEqual(self.post({"token": F.TOKEN})[0], "reply")


if __name__ == "__main__":
    unittest.main()
