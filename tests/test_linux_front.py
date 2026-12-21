"""Tests du front et de la recherche sous Linux : Ollama en service du système, dossiers ordinaires, noms de fichiers
illisibles, premier lancement de Claude Code, iMessage, photos HEIC, compte root, fichiers relus quand l'outil arrive.

Aucun vrai claude, ollama, systemctl ni outil d'image : des faux dans un dossier temporaire, ou simulés."""
import importlib.machinery
import importlib.util
import io
import json
import os

os.environ["HELIE_LANG"] = "fr"
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
_DATA = tempfile.mkdtemp(prefix="helie-linux-")
os.environ["HELIE_DATA"] = _DATA
sys.path.insert(0, ROOT)
import codestats  # noqa: E402
import customview  # noqa: E402
import memfile  # noqa: E402
import ui  # noqa: E402
_spec = importlib.util.spec_from_file_location("front_linux", os.path.join(ROOT, "front.py"))
F = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(F)
_loader = importlib.machinery.SourceFileLoader("kb_linux", os.path.join(ROOT, "kb"))
K = importlib.util.module_from_spec(importlib.util.spec_from_loader("kb_linux", _loader))
_loader.exec_module(K)

LINUX = sys.platform.startswith("linux")


def tearDownModule():
    shutil.rmtree(_DATA, ignore_errors=True)


def no_ollama(*a, **kw):
    raise OSError("connection refused")


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="helie-linux-t-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def put(self, rel, data="x", mode=None):
        path = os.path.join(self.tmp, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(data)
        if mode:
            os.chmod(path, mode)
        return path

    def tool(self, name, script):
        """Un faux programme dans <tmp>/bin."""
        return self.put("bin/" + name, "#!/bin/sh\n" + script + "\n", 0o755)


@unittest.skipUnless(LINUX, "seul Linux accepte un nom qui n'est pas de l'UTF-8")
class Names(Tmp):
    def setUp(self):
        super().setUp()
        for d in ("outputs/kid", "project", "kb"):
            os.makedirs(os.path.join(self.tmp, d))
        self.put("outputs/kid/bon.md", "un compte rendu lisible")
        self.put("project/note.md", "une note")
        root = os.fsencode(self.tmp)
        for rel in (b"outputs/r\xe9sum\xe9.md", b"outputs/kid/r\xe9sum\xe9.md", b"project/r\xe9sum\xe9.md", b"r\xe9sum\xe9.md"):
            with open(os.path.join(root, rel), "wb") as f:
                f.write(b"illisible")
        for rel in (b"outputs/T\xe9l", b"T\xe9l", b"T\xe9l/.git"):
            os.makedirs(os.path.join(root, rel))
        with open(os.path.join(root, b"outputs/T\xe9l/dedans.md"), "wb") as f:
            f.write(b"dedans")

    def readable(self, value):
        json.dumps(value, ensure_ascii=False).encode("utf-8")

    def test_search(self):
        with mock.patch.object(K, "ollama", side_effect=no_ollama):
            con = K.connect(self.tmp)
            self.addCleanup(con.close)
            with redirect_stdout(io.StringIO()):
                K.index(con, self.tmp)
        paths = [p for p, in con.execute("SELECT path FROM files")]
        self.assertIn("outputs/kid/bon.md", paths)
        self.assertEqual(len(paths), 2)

    def test_listings(self):
        out = os.path.join(self.tmp, "outputs")
        self.assertEqual([d["name"] for d in F.list_dir(out)[0]], ["kid"])
        self.assertEqual(F.list_dir(out)[1], [])
        info = F.outputs_info(out)
        self.assertEqual([x["rel"] for x in info["recent"]], ["kid/bon.md"])
        scan = F.tri_scan(self.tmp, now=2e9)
        self.readable(scan)
        self.assertNotIn("T\udce9l", F.sub_dirs(self.tmp))
        self.assertEqual(F.sub_dirs(self.tmp), ["kb", "outputs", "project"])
        self.readable(F.scan_folder(self.tmp))
        self.assertNotIn("T\udce9l", [n for n, __ in codestats.repos_of(self.tmp)])
        self.readable(memfile.overview(self.tmp))

    def test_left_out_names_are_counted(self):
        info = F.context_info(self.tmp)
        self.assertEqual(info["skipped"], {"memory": 1, "files": 0, "outputs": 3})
        with open(os.path.join(os.fsencode(self.tmp), b"project/autre\xe9.md"), "wb"):
            pass
        self.assertEqual(F.context_info(self.tmp)["skipped"]["memory"], 2)
        page = ui.context("p", F.context_info(self.tmp), "t", F.global_info())
        self.assertIn("2 fichiers laissés de côté", page)
        self.assertIn("3 fichiers laissés de côté", page)


class MissingTools(Tmp):
    def test_gh_advice_follows_the_system(self):
        with mock.patch.object(F, "gh", return_value=(127, "", "")):
            for system, word in (("linux", "https://cli.github.com"), ("darwin", "brew install gh")):
                with mock.patch.object(F.sys, "platform", system):
                    for said in (F.github_repos(force=True)[1], F.github_info(force=True)["error"]):
                        self.assertIn(word, said)
        F._REPOS.update({"t": 0, "rows": None, "error": ""})
        F._GH_INFO.update({"t": 0, "data": None})

    def test_new_repository_page_without_git(self):
        with mock.patch.object(F, "git_installed", return_value=False), \
                mock.patch.object(F, "github_info", return_value={"login": "a", "orgs": [], "gitignore": [], "licenses": [],
                                                                 "error": ""}), \
                mock.patch.object(F, "repo_place", return_value=("init", "")):
            page = ui.new_repo(F.new_repo_view(self.tmp), None, "t", F.global_info())
        self.assertIn("git n'est pas installé", page)
        self.assertNotIn("Git ne connaît pas", page)


class Folders(unittest.TestCase):
    def test_protected_only_on_macos(self):
        self.assertEqual(bool(F.PROTECTED), sys.platform == "darwin")


class Ollama(unittest.TestCase):
    DOWN = {"files": 1, "passages": 2, "keywords": True, "ollama": False, "semantic": False}

    def linux(self, rc=0):
        for p in (mock.patch.object(F.sys, "platform", "linux"),
                  mock.patch.object(F.subprocess, "run", return_value=mock.Mock(returncode=rc))):
            p.start()
            self.addCleanup(p.stop)

    def test_service_is_never_doubled(self):
        self.linux()
        with mock.patch.object(F, "launch") as launch, mock.patch.object(F, "ollama_bin", return_value="/usr/bin/ollama"):
            self.assertFalse(F.ollama_start())
            F._OLLAMA["started"] = 0.0
            with mock.patch.object(F, "kb_health", return_value=self.DOWN), \
                    mock.patch.object(F, "rag_settings", return_value={"auto_ollama": True}), \
                    mock.patch.object(F, "ollama_installed", return_value=True), \
                    mock.patch.object(F, "kb_progress", return_value={"running": True}):
                self.assertEqual(F.kb_tend("/r", "/c", now=1e9), "running")
        launch.assert_not_called()

    def test_without_service_it_is_served(self):
        self.linux(rc=1)
        with mock.patch.object(F, "launch") as launch, mock.patch.object(F, "ollama_bin", return_value="/usr/bin/ollama"), \
                mock.patch.object(F, "OLLAMA_APP", "/nonexistent"):
            self.assertTrue(F.ollama_start())
        launch.assert_called_once_with(["/usr/bin/ollama", "serve"], F.HOME)

    def test_page_gives_the_command(self):
        state = F.rag_state(self.DOWN, unit=True)
        self.assertEqual((state["actions"], state["command"]), ([], "sudo systemctl enable --now ollama"))
        h = ui.rag_section("P", {"health": self.DOWN, "state": state, "unit": True, "auto": True}, "T", 1e9)
        self.assertIn('user-select:all">sudo systemctl enable --now ollama</pre>', h)
        self.assertNotIn('id="rag-auto"', h)
        self.assertNotIn("open -a", h)

    def test_open_a_only_on_macos(self):
        rag = {"health": self.DOWN, "state": F.rag_state(self.DOWN), "unit": False}
        for platform, there in (("darwin", True), ("linux", False)):
            with mock.patch.object(ui.sys, "platform", platform):
                self.assertEqual("open -a Ollama" in ui.rag_section("P", rag, "T", 1e9), there)


class FirstRun(Tmp):
    WELCOME = "printf 'Welcome to Claude Code v2.1.354\\r\\n\\r\\n Let%ss get started.\\r\\n\\r\\n \\342\\235\\257 Dark mode\\r\\n' \"'\""
    USUAL = "printf 'Claude Code v2.1.354\\r\\n\\r\\n\\342\\235\\257 \\r\\n'"
    DIALOG = "printf 'Do you trust this folder?\\r\\n \\342\\235\\257 No, exit\\r\\n Yes, I trust this folder\\r\\n'"

    def flow(self, screen, config=None):
        self.tool("claude", screen + "\nexec sleep 60")
        folder = os.path.join(self.tmp, "repo")
        os.makedirs(folder, exist_ok=True)
        if config is not None:
            self.put("cfg/.claude.json", json.dumps(config))
        env = {"PATH": os.path.join(self.tmp, "bin") + os.pathsep + os.environ["PATH"],
               "CLAUDE_CONFIG_DIR": os.path.join(self.tmp, "cfg")}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        flow = F.TrustFlow(folder)
        self.addCleanup(flow._kill)
        flow.wait(("asking", "done", "failed", "declined"), 40)
        return flow

    def assert_never_opened(self, flow):
        self.assertEqual(flow.state, "failed")
        self.assertIn("jamais été ouvert", flow.message)

    def test_welcome_screen(self):
        self.assert_never_opened(self.flow(self.WELCOME))

    def test_editor_welcome_after_onboarding(self):
        flow = self.flow(self.WELCOME + "\nsleep 2\nexit 0", config={"hasCompletedOnboarding": True})
        self.assertNotIn("jamais été ouvert", flow.message)
        self.assertIn("arrêté avant la fin", flow.message)

    def test_not_onboarded_is_not_approved(self):
        flow = self.flow(self.USUAL, config={"numStartups": 1})
        self.assert_never_opened(flow)
        self.assertNotIn(flow.folder, F.opened_unasked())

    def test_dialog_still_works(self):
        self.assertEqual(self.flow(self.DIALOG, config={}).state, "asking")

    def test_missing_config_does_not_block(self):
        self.assertEqual(self.flow(self.USUAL).state, "done")


class _Handler(F.Handler):
    def __init__(self, path, form):
        body = F.urllib.parse.urlencode(dict(form, token=F.TOKEN)).encode("utf-8")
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

    def refuse(self, why, *a):
        self.sent = ("refuse", why)


def post(path, form):
    h = _Handler(path, form)
    h.do_POST()
    return h.sent


class IMessage(Tmp):
    def test_off_outside_macos(self):
        saved = self.put("notify.json", json.dumps({"to": "+33612345678", "on": True}))
        with mock.patch.object(F, "NOTIFY", saved), mock.patch.object(F, "IMESSAGE", False), \
                mock.patch.object(F, "send_push", return_value=(0, [])), mock.patch.object(F, "push_subs", return_value=[]), \
                mock.patch.object(F, "send_message") as send:
            self.assertEqual(F.notify_all("t", "b", "/"), (False, []))
            self.assertFalse(F.notify_state()["on"])
            for action in ("enregistrer", "desactiver"):
                self.assertEqual(post("/notifications", {"action": action, "destinataire": "+33612345678"})[0], "refuse")
        send.assert_not_called()
        with open(saved) as f:
            self.assertTrue(json.load(f)["on"])

    def test_page(self):
        glob = {}
        self.assertNotIn('id="imessage"', ui.notifications({}, "T", glob, imessage=False))
        self.assertIn('id="push"', ui.notifications({}, "T", glob, imessage=False))
        self.assertIn('id="imessage"', ui.notifications({}, "T", glob))


class Photos(Tmp):
    def keep(self, name):
        with mock.patch.object(F, "SIPS", "/nonexistent"), \
                mock.patch.object(F, "tool_env", return_value={"PATH": os.path.join(self.tmp, "bin")}):
            return F.keep_attachments(self.tmp, "kid", [(name, b"data")])

    def test_heic_without_tool_is_refused(self):
        paths, refused = self.keep("IMG_1.HEIC")
        self.assertEqual(paths, [])
        self.assertIn("JPEG ou en PNG", refused[0])
        self.assertEqual(os.listdir(os.path.join(self.tmp, "inbox", "kid")), [])

    def test_heic_converted(self):
        for name in ("heif-convert", "magick", "convert"):
            with self.subTest(name):
                shutil.rmtree(os.path.join(self.tmp, "bin"), True)
                self.tool(name, 'for last; do :; done\n/bin/cp "${1%\\[0\\]}" "$last"')
                paths, refused = self.keep("IMG_1.heic")
                self.assertEqual((len(paths), refused), (1, []))
                self.assertTrue(paths[0].endswith("IMG_1.jpg"))

    def test_failing_tool_refuses(self):
        self.tool("heif-convert", "exit 1")
        self.assertEqual(self.keep("IMG_1.heic")[0], [])

    def test_jpeg_without_tool_passes(self):
        self.assertEqual(len(self.keep("photo.jpg")[0]), 1)


class RootAccount(Tmp):
    def setUp(self):
        super().setUp()
        self.put("coord/config.env", "CHILD_PERMISSION_MODE='bypassPermissions'\n")
        self.put("coord/set-mode.sh", "")

    def test_mode_refused(self):
        with mock.patch.object(F, "is_root", return_value=True), mock.patch.object(F.acc, "run") as run, \
                mock.patch.object(F, "project_roots", return_value={"P": self.tmp}):
            sent = post("/p/P/mode", {"mode": "bypassPermissions", "confirm": "oui"})
        self.assertEqual(sent[0], "refuse")
        self.assertIn("root", sent[1])
        run.assert_not_called()

    def test_add_project_refused(self):
        settings = {"coord_model": "opus", "coord_effort": "", "child_model": "opus", "child_effort": "",
                    "ultracode": False, "max_children": 2, "prompt": ""}
        with mock.patch.object(F, "is_root", return_value=True), mock.patch.object(F, "run_script") as run, \
                mock.patch.object(F, "project_roots", return_value={}), mock.patch.object(F, "INSTALLER", __file__):
            ok, lines = F.install_project(self.tmp, "P", "", settings)
        self.assertFalse(ok)
        self.assertIn("root", lines[0])
        run.assert_not_called()

    def test_mode_page_says_why(self):
        for uid, offered in ((0, False), (1000, True)):
            with mock.patch.object(ui.os, "geteuid", return_value=uid):
                h = ui.mode("P", "auto", "T", {})
            self.assertEqual('value="bypassPermissions"' in h, offered)
            self.assertEqual("tourne en root" in h, not offered)


class Documents(Tmp):
    def test_pdf_read_once_the_tool_is_there(self):
        for d in ("outputs", "project", "kb", "bin"):
            os.makedirs(os.path.join(self.tmp, d))
        self.put("outputs/doc.pdf", "%PDF")
        with mock.patch.object(K, "ollama", side_effect=no_ollama), \
                mock.patch.dict(os.environ, {"PATH": os.path.join(self.tmp, "bin")}):
            con = K.connect(self.tmp)
            self.addCleanup(con.close)
            with redirect_stdout(io.StringIO()):
                K.index(con, self.tmp)
                self.assertEqual(con.execute("SELECT note FROM files").fetchone(), (K.NOTE_PDF,))
                self.tool("pdftotext", "echo facture")
                K.index(con, self.tmp)
        self.assertEqual(con.execute("SELECT note FROM files").fetchone(), (None,))

    def test_advice_follows_the_system(self):
        with mock.patch.object(K.sys, "platform", "linux"), \
                mock.patch.object(K.shutil, "which", side_effect=lambda n: n == "dnf"):
            self.assertIn("sudo dnf install poppler-utils", K.note_text(K.NOTE_PDF))
        with mock.patch.object(K.sys, "platform", "darwin"):
            self.assertIn("brew install poppler", K.note_text(K.NOTE_PDF))


class Fonts(unittest.TestCase):
    def test_system_ui(self):
        for path in (ui.__file__, customview.__file__, os.path.join(ROOT, "templates", "coord", "overview.py")):
            with open(path, encoding="utf-8") as f:
                self.assertIn("BlinkMacSystemFont,system-ui,", f.read(), path)


class SignedOut(unittest.TestCase):
    def test_the_page_repeats_the_warning_of_the_script(self):
        said = F._("Claude Code does not seem to be signed in: open claude in a terminal and sign in.")
        with mock.patch.object(F, "sessions", lambda **kw: []), mock.patch.object(F.time, "sleep", lambda s: None), \
                mock.patch.object(F, "coordinator_session", lambda *a, **kw: {"state": "blocked"}):
            for out, warned in (("backgrounded\n" + said + "\n", True), ("backgrounded\n", False)):
                with mock.patch.object(F, "run_script", lambda *a, **kw: (0, out)):
                    for done, text in (F.start_coordinator("/p", ""), F.relaunch_coordinator("/p")):
                        self.assertTrue(done)
                        self.assertEqual(said in text, warned)


if __name__ == "__main__":
    unittest.main()
