"""Un projet, une coordination : naming.py, session_settings.py, et l'installeur qui s'en sert.

L'installeur tourne avec un HOME temporaire et des doublures pour tout programme extérieur ; rien n'est lancé."""
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import naming  # noqa: E402
import session_settings  # noqa: E402

INSTALLER = os.path.join(ROOT, "install-coordinator.sh")
OUTSIDE = ("claude", "gh", "curl", "launchctl", "defaults", "systemctl", "tailscale", "cswap", "osascript", "open")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


class Folder(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="helie-names-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home = os.path.join(self.tmp, "home")
        self.base = os.path.join(self.home, ".claude-coord")
        self.front = os.path.join(self.base, "_front")
        os.makedirs(self.front)

    def path(self, *parts):
        return os.path.join(self.tmp, *parts)


class Names(Folder):
    """Les règles seules : la liste du front, les marques et les coord/config.env sont écrits à la main."""

    def project(self, rel, name, coord=None, listed=True, marked=True, installed=True):
        root, coord = self.path(rel), coord or os.path.join(self.base, name)
        os.makedirs(root, exist_ok=True)
        os.makedirs(os.path.join(coord, "project"), exist_ok=True)
        if installed:
            write(os.path.join(root, "coord", "config.env"), "COORD_DIR='%s'\nPROJECT_NAME='%s'\n" % (coord, name))
        if listed:
            with open(os.path.join(self.front, "projects.tsv"), "a", encoding="utf-8") as f:
                f.write("%s\t%s\t%s\n" % (name, coord, root))
        if marked:
            write(os.path.join(coord, naming.OWNER), root + "\n")
        return root

    def resolve(self, rel, **given):
        os.makedirs(self.path(rel), exist_ok=True)
        what, name, coord, other = naming.resolve(self.path(rel), self.base, self.front, **given)
        return what, name, os.path.relpath(coord, self.base), other and os.path.relpath(other[2], self.tmp)

    def test_a_second_folder_of_the_same_name_gets_its_own(self):
        self.assertEqual(self.resolve("work/app"), ("new", "app", "app", None))
        for listed, marked in ((True, False), (False, True)):  # connu du front seulement, ou par sa marque seulement
            with self.subTest(listed=listed):
                shutil.rmtree(self.base)
                os.makedirs(self.front)
                self.project("work/app", "app", listed=listed, marked=marked)
                self.assertEqual(self.resolve("clients/app"), ("renamed", "app-2", "app-2", "work/app"))
        self.project("clients/app", "app-2")
        self.assertEqual(self.resolve("third/app"), ("renamed", "app-3", "app-3", "work/app"))
        self.assertEqual(self.resolve("work/app"), ("keep", "app", "app", None))
        self.assertEqual(self.resolve("clients/app"), ("keep", "app-2", "app-2", None))

    def test_names_that_would_be_confused_are_the_same_name(self):
        self.project("work/My.App", "My.App")
        self.assertEqual(self.resolve("clients/my.app")[:2], ("renamed", "my.app-2"))  # même dossier sur un disque de Mac
        self.project("work/a b", "a b")
        self.assertEqual(self.resolve("clients/a-b")[:2], ("renamed", "a-b-2"))  # même nom de session, même étiquette
        self.assertEqual(self.resolve("clients/_front")[:2], ("renamed", "_front-2"))  # dossier d'Helie
        self.assertEqual(self.resolve("clients/a.b")[:2], ("new", "a.b"))

    def test_a_removed_project_finds_its_coordination_again(self):
        root = self.project("work/app", "app", listed=False)
        shutil.rmtree(os.path.join(root, "coord"))
        self.assertEqual(self.resolve("work/app"), ("keep", "app", "app", None))
        self.assertEqual(self.resolve("clients/app")[:2], ("renamed", "app-2"))
        os.remove(os.path.join(self.base, "app", naming.OWNER))  # d'une version sans marque : à qui il est, on l'ignore
        self.assertEqual(self.resolve("clients/app"), ("new", "app", "app", None))

    def test_a_vanished_folder_is_not_taken_over_silently(self):
        root = self.project("work/app", "app")
        os.rename(root, self.path("work/moved"))
        self.assertEqual(self.resolve("work/moved"), ("keep", "app", "app", None))  # déplacé avec coord/ : le même
        self.assertEqual(self.resolve("clients/app"), ("gone", "app-2", "app-2", "work/app"))
        self.assertEqual(self.resolve("clients/app", coord=os.path.join(self.base, "app")), ("keep", "app", "app", None))
        self.assertEqual(self.resolve("clients/app", name="other"), ("new", "other", "other", None))

    def test_projects_that_share_are_separated_only_by_hand(self):
        app = os.path.join(self.base, "app")
        self.project("work/app", "app", listed=False, marked=False)  # la version précédente : le second a pris la place
        self.project("clients/app", "app")
        self.assertEqual(self.resolve("clients/app", name="app", coord=app), ("keep", "app", "app", None))  # helie refresh
        self.assertEqual(self.resolve("work/app"), ("split", "app-2", "app-2", "clients/app"))
        self.assertEqual(self.resolve("work/app", name="mine"), ("split", "mine", "mine", "clients/app"))
        self.assertEqual(self.resolve("work/app", name="app"), ("taken", "app", "app", "clients/app"))
        # une copie d'un projet installé (cp -r) porte son config.env
        shutil.copytree(self.path("clients/app"), self.path("clients/copy"))
        self.assertEqual(self.resolve("clients/copy"), ("split", "copy", "copy", "clients/app"))

    def test_two_listed_projects_that_share_are_told(self):
        shared = os.path.join(self.base, "App")
        self.project("work/App", "App", coord=shared)
        os.symlink(shared, os.path.join(self.base, "link"))  # comme « app » et « App » sur un disque de Mac
        self.project("clients/app", "app", coord=os.path.join(self.base, "link"))
        for rel, coord, other in (("work/App", shared, "clients/app"), ("clients/app", os.path.join(self.base, "link"), "work/App")):
            self.assertEqual(self.resolve(rel, coord=coord)[::3], ("shared", other))
        self.assertEqual(self.resolve("clients/app")[:2], ("split", "app-2"))

    def test_a_folder_name_that_the_split_cannot_reuse(self):
        self.project("work/app", "app")
        shutil.copytree(self.path("work/app"), self.path("clients/app"))
        with open(os.path.join(self.front, "projects.tsv"), "a", encoding="utf-8") as f:
            f.write("app-2\t%s\t%s\n" % (os.path.join(self.base, "app"), self.path("clients/app")))
        self.assertEqual(self.resolve("clients/app")[:2], ("split", "app-2"))

    def test_config_env_is_read_as_bash_reads_it(self):
        home = os.path.expanduser("~")
        for line, want in (("'/a b/c'", "/a b/c"), ("'/a'  # mine", "/a"), ('"$HOME/x"', home + "/x"), ('"${HOME}/x"', home + "/x"),
                           ("~/x", home + "/x"), ("/a/b", "/a/b"), ("'$HOME/x'", None), ('"$OTHER/x"', None), ("x/y", None),
                           ("'/a", None), ("", None)):
            write(self.path("p/coord/config.env"), "COORD_DIR=%s\nPROJECT_NAME='app'  # my name\n" % line)
            self.assertEqual(naming.config(self.path("p")), dict({"PROJECT_NAME": "app"}, **({"COORD_DIR": want} if want else {})), line)

    def test_another_home_folder(self):
        root = self.project("work/app", "app")
        old = "COORD_DIR='%s/.claude-coord/app'\nPROJECT_NAME='app'\n"
        write(os.path.join(root, "coord", "config.env"), old % self.path("old"))
        write(os.path.join(self.base, "app", naming.OWNER), self.path("old", "work/app") + "\n")
        os.remove(os.path.join(self.front, "projects.tsv"))
        self.assertEqual(self.resolve("work/app"), ("home", "app", "app", None))
        self.assertEqual(self.resolve("work/app", coord=os.path.join(self.base, "app"))[:3], ("home", "app", "app"))
        self.assertEqual(self.resolve("work/app", name="app")[:3], ("home", "app", "app"))  # son propre nom, redonné
        for home in ("/Users/nobody-here", "/home/nobody-here"):
            write(os.path.join(root, "coord", "config.env"), old % home)
            self.assertEqual(self.resolve("work/app")[:3], ("home", "app", "app"))
        self.project("clients/app", "app")  # ce nom est déjà pris ici
        self.assertEqual(self.resolve("work/app"), ("home", "app-2", "app-2", None))
        # un dossier choisi à la main, sur un disque débranché : ce n'est pas à nous d'en changer
        for coord in ("/nowhere/disk/app", "/Volumes/not-here/.claude-coord/app"):
            write(os.path.join(root, "coord", "config.env"), "COORD_DIR='%s'\nPROJECT_NAME='app'\n" % coord)
            self.assertEqual(naming.resolve(root, self.base, self.front)[::2], ("keep", coord))

    def test_a_project_deleted_with_its_coordination_frees_its_name(self):
        shutil.rmtree(self.project("work/app", "app"))
        shutil.rmtree(os.path.join(self.base, "app"))
        self.assertEqual(self.resolve("clients/app"), ("new", "app", "app", None))

    def test_a_given_name_or_folder_that_is_taken_is_refused(self):
        self.project("work/app", "app")
        self.assertEqual(self.resolve("clients/x", name="APP")[0], "taken")
        self.assertEqual(self.resolve("clients/x", coord=os.path.join(self.base, "app"))[0], "held")
        write(os.path.join(self.base, "notes", "a.txt"), "x")  # pas une coordination
        self.assertEqual(self.resolve("clients/notes")[:2], ("renamed", "notes-2"))
        self.assertEqual(self.resolve("clients/x", name="notes")[0], "taken")
        # un second projet dans un dossier choisi à la main : son nom reste à lui
        self.assertEqual(self.resolve("clients/app", coord=self.path("elsewhere"))[:2], ("keep", "app-2"))


class Settings(unittest.TestCase):
    NEW = {"crossSessionInbound": "accept", "disableClaudeAiConnectors": True, "allowedMcpServers": [{"serverName": "helie"}],
           "hooks": {"PreToolUse": [{"hooks": [{"command": "python3 '/w/app/coord/session-context.py'"}]}]},
           "permissions": {"allow": ["a", "b"], "deny": ["d"]}}

    def changed(self, **kw):
        return dict(json.loads(json.dumps(self.NEW)), **kw)

    def test_your_additions_are_not_a_new_version(self):
        for cur in (self.changed(), self.changed(permissions={"allow": ["mine", "b", "a"], "deny": ["d", "old port"]}),
                    self.changed(allowedMcpServers=[{"serverName": "helie"}, {"serverUrl": "u"}], disableClaudeAiConnectors=False),
                    self.changed(env={"X": "1"})):
            self.assertTrue(session_settings.nothing_new(self.NEW, cur), cur)
        for cur in (self.changed(permissions={"allow": ["a"], "deny": ["d"]}), self.changed(permissions={"allow": ["a", "b"]}),
                    self.changed(crossSessionInbound="ask"), self.changed(hooks={}), {}, self.changed(permissions=None)):
            self.assertFalse(session_settings.nothing_new(self.NEW, cur), cur)

    def test_paths_follow_the_project(self):
        doc = {"a": ["Read(//w/app/**)", "Read(//w/app-2/**)", "Read(//w/w/app/**)", "Bash(*/w/app/x*)", "python3 '/w/app/coord/x'", "/w/app",
                     "Read(//w/app 2/**)", "/w/app copy", "Bash(cat /w/app *)"]}
        self.assertEqual(session_settings.move(doc, [("/w/app", "/new")])["a"],
                         ["Read(//new/**)", "Read(//w/app-2/**)", "Read(//w/w/app/**)", "Bash(*/new/x*)", "python3 '/new/coord/x'", "/new",
                          "Read(//w/app 2/**)", "/w/app copy", "Bash(cat /new *)"])


class Installed(Folder):
    def setUp(self):
        super().setUp()
        shims = self.path("shims")
        for name in OUTSIDE:
            write(os.path.join(shims, name), "#!/bin/sh\nexit 1\n")
            os.chmod(os.path.join(shims, name), 0o755)
        self.env = {"HOME": self.home, "PATH": shims + ":/usr/bin:/bin:/usr/sbin:/sbin", "HELIE_LANG": "en", "FRONT": "off",
                    "AUTOSTART": "off", "FRONT_PORT": "18765", "LANG": "en_US.UTF-8"}

    def init(self, rel, code=0, **env):
        root = self.path(rel)
        if not os.path.isdir(os.path.join(root, ".git")):
            os.makedirs(root, exist_ok=True)
            subprocess.run(["git", "init", "-q"], cwd=root, env=self.env, check=True)
        r = subprocess.run(["bash", INSTALLER], cwd=root, env=dict(self.env, **env), stdin=subprocess.DEVNULL,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def refresh(self):
        r = subprocess.run([sys.executable, "-m", "helie", "refresh"], cwd=ROOT, env=dict(self.env, PYTHONPATH=ROOT),
                           stdin=subprocess.DEVNULL, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def config(self, rel):
        c = naming.config(self.path(rel))
        return c["PROJECT_NAME"], os.path.relpath(c["COORD_DIR"], self.base), c["COORD_NAME"]

    def listed(self):
        return {line.split("\t")[0]: os.path.relpath(line.split("\t")[2], self.tmp)
                for line in read(os.path.join(self.front, "projects.tsv")).splitlines()}

    def new_files(self):
        return [os.path.join(d, f) for d, _s, files in os.walk(self.tmp) for f in files if f.endswith(".new")]

    def test_same_name_then_copy_then_move(self):
        self.init("work/app")
        self.assertIn("already belongs to another project (%s): this one is called app-2." % self.path("work/app"), self.init("clients/app"))
        self.assertEqual(self.config("clients/app"), ("app-2", "app-2", "coordinator-app-2"))
        self.assertEqual(self.listed(), {"app": "work/app", "app-2": "clients/app"})
        instructions = os.path.join(self.base, "app", "project", "INSTRUCTIONS.md")
        write(instructions, "mine\n")

        shutil.copytree(self.path("work/app"), self.path("work/copy"))
        for script in ("watch.sh", "start-coordinator.sh"):  # avant helie init, la copie n'écrit rien chez l'original
            r = subprocess.run(["bash", "coord/" + script], cwd=self.path("work/copy"), env=self.env, stdin=subprocess.DEVNULL,
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("This folder is a copy of another project (%s)" % self.path("work/app"), r.stderr)
        self.assertIn("It now has its own, under the name copy", self.init("work/copy"))
        self.assertEqual(self.config("work/copy"), ("copy", "copy", "coordinator-copy"))
        for name in ("child-settings.json", "coordinator-settings.json"):
            text = read(self.path("work/copy", "coord", name))
            for old in (self.path("work/app") + "/", os.path.join(self.base, "app") + "/"):
                self.assertNotIn(old, text)
            self.assertIn(self.path("work/copy") + "/", text)
            self.assertIn(os.path.join(self.base, "copy") + "/", text)
        self.assertEqual(read(instructions), "mine\n")
        self.assertEqual(self.config("work/app"), ("app", "app", "coordinator-app"))

        # la proposition d'une version précédente, restée là, nomme l'ancien dossier : elle ne doit rien y remettre
        shutil.copy(self.path("clients/app/coord/child-settings.json"), self.path("clients/app/coord/child-settings.json.new"))
        os.rename(self.path("clients/app"), self.path("moved"))
        self.init("moved")
        self.assertEqual(self.config("moved"), ("app-2", "app-2", "coordinator-app-2"))
        self.assertNotIn(self.path("clients/app"), read(self.path("moved/coord/child-settings.json")))
        self.assertEqual(self.listed(), {"app": "work/app", "copy": "work/copy", "app-2": "moved"})
        self.assertEqual(self.new_files(), [])

    def test_two_projects_a_previous_version_let_share(self):
        self.init("work/app")
        self.init("work/R&D")  # deviendra le second « app » : même coordination, connue de lui seul
        for name in ("config.env", "child-settings.json"):
            text = read(self.path("work/R&D/coord", name))
            write(self.path("work/R&D/coord", name), text.replace(os.path.join(self.base, "R&D"), os.path.join(self.base, "app"))
                  .replace("PROJECT_NAME='R&D'", "PROJECT_NAME='app'"))
        listed = os.path.join(self.front, "projects.tsv")
        write(listed, "".join(line for line in read(listed).splitlines(True) if "R&D" not in line))
        shutil.rmtree(os.path.join(self.base, "R&D"))
        plists = [os.path.join(self.home, "Library/LaunchAgents/com.claude-coord.watch.%s.plist" % n) for n in ("app", "other")]
        for plist, root in zip(plists, ("work/R&D", "work/app")):
            os.makedirs(os.path.dirname(plist), exist_ok=True)
            with open(plist, "wb") as f:
                plistlib.dump({"ProgramArguments": ["/bin/bash", self.path(root, "coord/watch.sh"), "run"]}, f)
        self.assertNotIn("Warning", self.refresh())
        write(os.path.join(self.home, ".claude.json"), json.dumps({"projects": {self.path("work/R&D"): {}, self.path("work/app"): {}}}))
        self.assertIn("another folder uses the coordination of this project: %s." % self.path("work/R&D"), self.refresh())
        said = self.init("work/R&D")
        self.assertIn("It now has its own, under the name R&D", said)
        self.assertIn("Warning: the sessions already open in this folder", said)
        self.assertNotIn("Warning", self.refresh())
        self.assertEqual([os.path.exists(p) for p in plists], [sys.platform != "darwin", True])

    def loop(self, rel):
        """Une boucle factice, sous le nom de la vraie, dont le script est remis en place."""
        script = self.path(rel, "coord/watch.sh")
        real, ready = read(script), script + ".ready"
        # comme la vraie : une copie d'elle-même travaille à part
        write(script, '( sleep 60; : ) &\ntrap "kill $! 2>/dev/null" EXIT\ntrap "exit 0" TERM\n: > "$0.ready"\nwait\n')
        p = subprocess.Popen(["/bin/bash", script, "run"])
        self.addCleanup(p.wait)
        self.addCleanup(p.terminate)
        for _ in range(200):
            if os.path.exists(ready):
                break
            time.sleep(0.05)
        os.remove(ready)
        write(script + ".tmp", real)
        os.rename(script + ".tmp", script)
        return p

    def watch(self, rel, what):
        r = subprocess.run(["bash", "coord/watch.sh", what], cwd=self.path(rel), env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.splitlines()[0]

    def test_stop_finds_every_loop_of_its_folder_and_no_other(self):
        self.init("work/app")
        shutil.copytree(self.path("work/app"), self.path("work/copy"))
        first, second, copy = self.loop("work/app"), self.loop("work/app"), self.loop("work/copy")
        pidfile = os.path.join(self.base, "app", "watch.pid")
        write(pidfile, "%d\n" % first.pid)
        self.assertEqual(self.watch("work/copy", "status"), "Supervisor running (PID %d)." % copy.pid)
        self.assertEqual(self.watch("work/copy", "stop"), "Supervisor stopped. It will not restart on its own.")
        copy.wait(10)
        self.assertEqual((first.poll(), second.poll(), read(pidfile)), (None, None, "%d\n" % first.pid))
        first.terminate()  # celle que note watch.pid s'arrête, l'autre reste : elle est retrouvée, pas doublée
        first.wait(10)
        self.assertEqual(self.watch("work/app", "status"), "Supervisor running (PID %d)." % second.pid)
        self.assertEqual(self.watch("work/app", "start"), "Supervisor already running (PID %d)." % second.pid)
        third = self.loop("work/app")
        self.assertEqual(self.watch("work/app", "stop"), "Supervisor stopped. It will not restart on its own.")
        second.wait(10), third.wait(10)
        self.assertEqual(self.watch("work/app", "stop"), "The supervisor was not running.")
        self.assertFalse(os.path.exists(pidfile))
        out = subprocess.run(["ps", "-axww", "-o", "command="], env=self.env, capture_output=True, text=True, errors="replace").stdout
        self.assertNotIn(self.path("work"), out)  # ni boucle, ni double

    def test_a_project_installed_twice_under_two_names(self):
        self.init("work/site-web", PROJECT_NAME="site")
        empty = os.path.join(self.base, "site-web")
        os.makedirs(empty)
        with open(os.path.join(self.front, "projects.tsv"), "a", encoding="utf-8") as f:
            f.write("site-web\t%s\t%s\n" % (empty, self.path("work/site-web")))
        self.refresh()
        self.assertEqual(read(os.path.join(self.front, "projects.tsv")),
                         "site\t%s\t%s\n" % (os.path.join(self.base, "site"), self.path("work/site-web")))

    def test_another_home_folder_is_written_everywhere(self):
        self.init("work/app")
        self.init("work/-t")  # un nom qui commence par un tiret n'est pas une option
        old, listed = self.path("old"), os.path.join(self.front, "projects.tsv")
        before = {name: read(self.path("work/app/coord", name)).replace(self.home, old) for name in ("config.env", "child-settings.json")}
        for name, text in before.items():
            write(self.path("work/app/coord", name), text)
        write(listed, "app\t%s/.claude-coord/app\t%s/work/app\n" % (old, old) + read(listed).split("\n", 1)[1])
        # un refus ne laisse rien à moitié fait
        self.assertIn("HELIE_LANG must be", self.init("work/app", code=1, HELIE_LANG="es"))
        self.assertIn("double quotes", self.init("work/app", code=1, ALLOW_CMDS='npm run "x"'))
        self.assertEqual({name: read(self.path("work/app/coord", name)) for name in before}, before)
        # helie refresh transmet l'outil de l'ancien dossier
        said = self.init("work/app", KB_BIN=old + "/.claude-coord/_bin/kb")
        self.assertIn("It is now %s" % os.path.join(self.base, "app"), said)
        self.assertIn("registered under the name app\n", said)
        for name in before:
            self.assertNotIn(old + "/", read(self.path("work/app/coord", name)))
        self.assertFalse(os.path.exists(old))
        self.assertEqual(self.config("work/app"), ("app", "app", "coordinator-app"))
        self.assertNotIn("failed", self.refresh())
        self.assertEqual(self.new_files(), [])

    def test_a_vanished_project_is_asked_about_and_nothing_is_installed(self):
        self.init("work/app")
        shutil.rmtree(self.path("work/app"))
        said = self.init("clients/app", code=1)
        coord = os.path.join(self.base, "app")
        self.assertIn("COORD_DIR='%s' helie init" % coord, said)
        self.assertIn("PROJECT_NAME='app-2' helie init", said)
        self.assertFalse(os.path.exists(self.path("clients/app/coord")))
        self.init("clients/app", COORD_DIR=coord)
        self.assertEqual(self.config("clients/app"), ("app", "app", "coordinator-app"))
        self.assertEqual(self.listed(), {"app": "clients/app"})

    def test_a_profile_asked_for_stays_proposed(self):
        self.init("work/app")
        self.init("work/app", PROFILE="max")
        asked = sorted(os.path.basename(f) for f in self.new_files())
        self.assertIn("config.env.new", asked)
        self.assertGreater(len(asked), 1)
        self.refresh()
        self.assertEqual(sorted(os.path.basename(f) for f in self.new_files()), asked)

    def test_a_refresh_leaves_no_new_file_for_your_additions(self):
        self.init("work/app", ALLOW_CMDS="npm test,make lint")
        settings = self.path("work/app/coord/child-settings.json")
        doc = json.loads(read(settings))
        doc["permissions"]["allow"].append("Bash(by hand *)")
        doc["allowedMcpServers"].append({"serverUrl": "https://mcp.example"})
        doc["disableClaudeAiConnectors"] = False
        write(settings, json.dumps(doc))
        config = self.path("work/app/coord/config.env")
        write(config, read(config).replace("WATCH_INTERVAL='60'", "WATCH_INTERVAL='30'").replace("AUTO_CLEAN='on'", "AUTO_CLEAN='off'")
              .replace("PR_WATCH='on'\n", "") + "MINE='1'")  # sans saut de ligne final
        for name, old in (("child-settings.json", json.dumps({"permissions": {}})), ("config.env", "WATCH_INTERVAL='60'\nAUTO_CLEAN='on'\n")):
            write(self.path("work/app/coord", name + ".new"), old)  # laissés par une version précédente
        self.assertNotIn(".new", self.init("work/app"))
        self.assertEqual(self.new_files(), [])
        self.assertIn("MINE='1'\n", read(config))
        self.assertIn("PR_WATCH='on'\n", read(config))
        before = read(settings), read(config)
        self.assertNotIn(".new", self.refresh())
        self.assertEqual((read(settings), read(config)), before)
        self.assertNotIn("No test command declared", self.init("work/app"))
        said = self.init("work/app", ALLOW_CMDS="pytest -q")  # donné à un projet déjà installé : appliqué
        self.assertNotIn(".new", said)
        self.assertEqual([r for r in json.loads(read(settings))["permissions"]["allow"] if "pytest" in r], ["Bash(pytest -q *)"])
        self.assertEqual(self.new_files(), [])
        # une règle d'Helie retirée à la main manque : la nouvelle version est bien proposée
        doc = json.loads(read(settings))
        doc["permissions"]["allow"].remove("Bash(gh pr view *)")
        write(settings, json.dumps(doc))
        self.assertIn("new version in coord/child-settings.json.new", self.refresh())


if __name__ == "__main__":
    unittest.main()
