"""The installer reads the files it installs from the Helie folder (SRC) instead of carrying copies of them."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INSTALLER = os.path.join(ROOT, "install-coordinator.sh")
# Outside programs the installer might call: in these tests, each one is a stand-in that does nothing and fails.
OUTSIDE = ("launchctl", "tailscale", "claude", "gh", "cswap", "claude-swap", "curl", "open", "osascript", "caffeinate",
           "graphify", "npm", "npx", "brew", "ollama", "macparakeet-cli", "ffmpeg")


def installer():
    with open(INSTALLER, encoding="utf-8") as f:
        return f.read()


def helie_files(text):
    m = re.search(r"^HELIE_FILES=\(\n(.*?)\n\)$", text, re.M | re.S)
    return m.group(1).split()


class InstallerFiles(unittest.TestCase):
    def test_every_file_read_from_src_is_listed_and_exists(self):
        text = installer()
        read = re.findall(r'^(?:tool|put) \S+ < "\$SRC/([^"]+)"$', text, re.M)
        self.assertIn("IFS= read -r -d '' I18N_SH < \"$SRC/i18n.sh\" || true", text.split("\n"))
        listed = helie_files(text)
        self.assertEqual(len(listed), len(set(listed)))
        self.assertIn('python3 "$SRC/session_settings.py" merge', text)  # lancé depuis SRC, jamais installé dans un projet
        self.assertEqual(sorted(set(read) | {"i18n.sh", "session_settings.py"}), sorted(listed))
        for rel in listed:
            self.assertTrue(os.path.isfile(os.path.join(ROOT, rel)), rel)

    def test_memfile_is_installed_before_kb(self):
        text = installer()  # kb importe memfile
        self.assertLess(text.index('tool "$FRONT_BIN_DIR/memfile.py"'), text.index('tool "$KB_BIN"'))

    def test_every_template_is_installed(self):
        listed = set(helie_files(installer()))
        for folder, _dirs, files in os.walk(os.path.join(ROOT, "templates")):
            for name in files:
                if not name.startswith("."):  # .DS_Store and the like, which git ignores
                    self.assertIn(os.path.relpath(os.path.join(folder, name), ROOT), listed)

    def test_no_embedded_copies(self):
        text = installer()
        self.assertFalse(re.findall(r"^(?:tool|put) \S+ <<.*$", text, re.M))
        self.assertNotIn("<<'__SH__'", text)

    def test_programs_have_no_render_markers(self):
        # tool and put pass every file through render, which replaces @@...@@: a program must not contain any.
        for rel in helie_files(installer()):
            if not rel.startswith("templates/"):
                with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
                    self.assertNotIn("@@", f.read(), rel)

    def test_missing_files_stop_the_installer_before_anything(self):
        # Test bench rules: a temporary HOME, FRONT=off, AUTOSTART=off, another port. The script stops at its first
        # check, before writing anything.
        tmp = tempfile.mkdtemp(prefix="helie-src-")
        try:
            home = os.path.join(tmp, "home")
            os.makedirs(home)
            env = {"HOME": home, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8", "HELIE_LANG": "en",
                   "FRONT": "off", "AUTOSTART": "off", "FRONT_PORT": "18765"}
            alone = os.path.join(tmp, "alone")
            os.makedirs(alone)
            shutil.copy(INSTALLER, alone)
            r = subprocess.run(["bash", os.path.join(alone, "install-coordinator.sh")], cwd=tmp, env=env,
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 1)
            self.assertIn("then run helie init in your project's folder.", r.stderr)
            shutil.copy(os.path.join(ROOT, "i18n.sh"), alone)
            r = subprocess.run(["bash", os.path.join(alone, "install-coordinator.sh")], cwd=tmp, env=env,
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 1)
            self.assertIn("VERSION is missing next to the installer", r.stderr)
            self.assertEqual(os.listdir(home), [])
        finally:
            shutil.rmtree(tmp)

    def test_src_follows_links_and_ignores_cdpath(self):
        # The lines that find SRC, run alone: through a chain of relative links, with an exported CDPATH that would
        # make cd print the folder.
        text = installer()
        start = text.index('helie_self="$0"\n')
        end = text.index("\n", text.index('SRC="$(CDPATH= cd'))
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="helie-src-"))
        try:
            for d in ("real", "link", "link2"):
                os.makedirs(os.path.join(tmp, d))
            with open(os.path.join(tmp, "real", "s.sh"), "w", encoding="utf-8") as f:
                f.write("set -euo pipefail\n" + text[start:end] + "\nprintf '%s' \"$SRC\"\n")
            os.symlink(os.path.join("..", "real", "s.sh"), os.path.join(tmp, "link", "s.sh"))
            os.symlink(os.path.join("..", "link", "s.sh"), os.path.join(tmp, "link2", "s.sh"))
            for script in ("real/s.sh", "link/s.sh", "link2/s.sh", os.path.join(tmp, "link2", "s.sh")):
                r = subprocess.run(["bash", script], cwd=tmp, capture_output=True, text=True,
                                   env={"PATH": "/usr/bin:/bin", "CDPATH": tmp})
                self.assertEqual((r.returncode, r.stdout, r.stderr), (0, os.path.join(tmp, "real"), ""), script)
        finally:
            shutil.rmtree(tmp)

    def test_the_front_runs_its_own_copy(self):
        # The front adds a project by running the copy of the installer that sits next to it, in ~/.claude-coord/_bin.
        # Test bench rules: a temporary HOME, FRONT=off, AUTOSTART=off, another port, and stand-ins for every outside
        # program, so that nothing outside the temporary folder is touched.
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="helie-front-"))
        try:
            home, shims = os.path.join(tmp, "home"), os.path.join(tmp, "shims")
            os.makedirs(home)
            os.makedirs(shims)
            for name in OUTSIDE:
                with open(os.path.join(shims, name), "w", encoding="utf-8") as f:
                    f.write("#!/bin/sh\necho \"$0 $*\" >> \"%s\"\nexit 1\n" % os.path.join(tmp, "calls.log"))
                os.chmod(os.path.join(shims, name), 0o755)
            env = {"HOME": home, "PATH": shims + ":/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8",
                   "HELIE_LANG": "en", "HELIE_DATA": os.path.join(home, ".claude-coord", "_front"), "FRONT": "off",
                   "AUTOSTART": "off", "FRONT_PORT": "18765", "GIT_AUTHOR_NAME": "test", "GIT_COMMITTER_NAME": "test",
                   "GIT_AUTHOR_EMAIL": "test@example.invalid", "GIT_COMMITTER_EMAIL": "test@example.invalid"}
            projects = []
            for name in ("first", "second"):
                project = os.path.join(tmp, name)
                os.makedirs(project)
                for cmd in (["git", "init", "-q"], ["git", "commit", "-q", "--allow-empty", "-m", "test"]):
                    subprocess.run(cmd, cwd=project, env=env, check=True)
                projects.append(project)
            bin_dir = os.path.join(home, ".claude-coord", "_bin")
            link = os.path.join(tmp, "helie-install")
            os.symlink(INSTALLER, link)  # run through a link, as from a folder of the PATH
            r = subprocess.run(["bash", link], cwd=projects[0], env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            for rel in ["install-coordinator.sh"] + helie_files(installer()):
                with open(os.path.join(ROOT, rel), "rb") as a, open(os.path.join(bin_dir, rel), "rb") as b:
                    self.assertEqual(a.read(), b.read(), rel)
            r = subprocess.run(["bash", os.path.join(bin_dir, "install-coordinator.sh"), "--user"], cwd=projects[1],
                               env=dict(env, KB_BIN=os.path.join(bin_dir, "kb")), capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)  # as the front does it: with --user and KB_BIN
            self.assertNotIn("Warning: ", r.stdout + r.stderr)
            self.assertTrue(os.path.isfile(os.path.join(projects[0], ".claude", "agents", "coordinator.md")))
            self.assertTrue(os.path.isfile(os.path.join(home, ".claude", "agents", "coordinator.md")))
            for name in sorted(os.listdir(os.path.join(projects[0], "coord"))):
                path = os.path.join(projects[0], "coord", name)
                if name.endswith((".sh", ".py")) and os.path.isfile(path):
                    with open(path, "rb") as a, open(os.path.join(projects[1], "coord", name), "rb") as b:
                        self.assertEqual(a.read(), b.read(), name)
            self.assertFalse(os.path.exists(os.path.join(tmp, "calls.log")))
        finally:
            shutil.rmtree(tmp)

    def test_only_the_front_of_this_installation_is_reloaded(self):
        # After an update of the front's programs, the installer reloads the front only if its own pid file (in the
        # data folder of this installation) names a live process: a front of another HOME on the same port is left
        # alone. Stand-ins for every outside program; curl only notes that it was called.
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="helie-reload-"))
        try:
            home, shims, project = os.path.join(tmp, "home"), os.path.join(tmp, "shims"), os.path.join(tmp, "project")
            for d in (home, shims, project):
                os.makedirs(d)
            log = os.path.join(tmp, "calls.log")
            for name in OUTSIDE:
                with open(os.path.join(shims, name), "w", encoding="utf-8") as f:
                    f.write("#!/bin/sh\necho \"%s $*\" >> \"%s\"\nexit 1\n" % (name, log))
                os.chmod(os.path.join(shims, name), 0o755)
            data = os.path.join(home, ".claude-coord", "_front")
            env = {"HOME": home, "PATH": shims + ":/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8",
                   "HELIE_LANG": "en", "HELIE_DATA": data, "FRONT": "off", "AUTOSTART": "off", "FRONT_PORT": "18765",
                   "GIT_AUTHOR_NAME": "test", "GIT_COMMITTER_NAME": "test",
                   "GIT_AUTHOR_EMAIL": "test@example.invalid", "GIT_COMMITTER_EMAIL": "test@example.invalid"}
            for cmd in (["git", "init", "-q"], ["git", "commit", "-q", "--allow-empty", "-m", "test"]):
                subprocess.run(cmd, cwd=project, env=env, check=True)
            front_py = os.path.join(home, ".claude-coord", "_bin", "front.py")
            for pid in (None, None, os.getpid()):
                if os.path.exists(front_py):
                    with open(front_py, "a", encoding="utf-8") as f:
                        f.write("# older\n")  # the next run updates it: the front's programs changed
                pidfile = os.path.join(data, "front.pid")
                if pid:
                    with open(pidfile, "w", encoding="utf-8") as f:
                        f.write("%d\n" % pid)
                r = subprocess.run(["bash", INSTALLER], cwd=project, env=env, capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            with open(log, encoding="utf-8") as f:
                calls = f.read().splitlines()
            self.assertEqual(len(calls), 1, calls)  # only the third run, whose pid file names a live process
            self.assertTrue(calls[0].startswith("curl "), calls)
        finally:
            shutil.rmtree(tmp)

    def test_a_project_keeps_its_permission_mode(self):
        # The mode chosen from the front (bypassPermissions included) stays when the installer runs again without
        # PERMISSION_MODE, as helie refresh does; a new installation may not ask for bypassPermissions.
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="helie-mode-"))
        try:
            home, shims, project = os.path.join(tmp, "home"), os.path.join(tmp, "shims"), os.path.join(tmp, "project")
            for d in (home, shims, project):
                os.makedirs(d)
            for name in OUTSIDE:
                with open(os.path.join(shims, name), "w", encoding="utf-8") as f:
                    f.write("#!/bin/sh\nexit 1\n")
                os.chmod(os.path.join(shims, name), 0o755)
            env = {"HOME": home, "PATH": shims + ":/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8",
                   "HELIE_LANG": "en", "HELIE_DATA": os.path.join(home, ".claude-coord", "_front"), "FRONT": "off",
                   "AUTOSTART": "off", "FRONT_PORT": "18765", "GIT_AUTHOR_NAME": "test", "GIT_COMMITTER_NAME": "test",
                   "GIT_AUTHOR_EMAIL": "test@example.invalid", "GIT_COMMITTER_EMAIL": "test@example.invalid"}
            for cmd in (["git", "init", "-q"], ["git", "commit", "-q", "--allow-empty", "-m", "test"]):
                subprocess.run(cmd, cwd=project, env=env, check=True)
            r = subprocess.run(["bash", INSTALLER], cwd=project, env=dict(env, PERMISSION_MODE="bypassPermissions"),
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 1)
            self.assertIn("PERMISSION_MODE must be auto or acceptEdits.", r.stderr)
            r = subprocess.run(["bash", INSTALLER], cwd=project, env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            config = os.path.join(project, "coord", "config.env")
            with open(config, encoding="utf-8") as f:
                text = f.read()
            for key, old, new in (("CHILD_PERMISSION_MODE", "auto", "bypassPermissions"),
                                  ("COORD_PERMISSION_MODE", "auto", "bypassPermissions")):  # as coord/set-mode.sh does
                text = text.replace("%s='%s'" % (key, old), "%s='%s'" % (key, new))
            with open(config, "w", encoding="utf-8") as f:
                f.write(text)
            r = subprocess.run(["bash", INSTALLER], cwd=project, env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("Permission mode: bypassPermissions", r.stdout)
            self.assertFalse(os.path.exists(config + ".new"))
            with open(config, encoding="utf-8") as f:
                self.assertIn("CHILD_PERMISSION_MODE='bypassPermissions'", f.read())
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
