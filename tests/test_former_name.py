"""Helie s'appelait Orbite. Ce que l'ancien nom a laissé sur le disque et dans les projets déjà installés reste lu :
les variables ORBITE_*, les événements « orbite-* » de l'historique des comptes, le cookie de vue « orbite-vue-* » et
le serveur du plan « orbite » de coord/mcp.json."""
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
_DATA = tempfile.mkdtemp(prefix="helie-ancien-")
os.environ.setdefault("HELIE_DATA", _DATA)
os.environ.pop("HELIE_CSWAP", None)
sys.path.insert(0, ROOT)
import accounts  # noqa: E402
import autoswitch as auto  # noqa: E402
import ui  # noqa: E402
_spec = importlib.util.spec_from_file_location("front_former", os.path.join(ROOT, "front.py"))
F = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(F)


def _clean_env(**extra):
    """Un environnement sans réglage d'Helie ni d'Orbite hérité."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("HELIE_", "ORBITE_", "I18N_", "FRONT_"))}
    env.update(extra)
    return env


class History(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="helie-ancien-h-")
        self.history = os.path.join(self.tmp, "history.jsonl")
        self.status = os.path.join(self.tmp, "status.json")

    def test_old_events_read_under_new_names(self):
        with open(self.history, "w", encoding="utf-8") as f:
            for event in ("orbite-start", "orbite-reload", "switch", "orbite-exit", "helie-stop"):
                f.write(json.dumps({"event": event, "code": 1}) + "\n")
        with mock.patch.object(auto, "HISTORY", self.history):
            events = [h["event"] for h in auto.history()]
        self.assertEqual(events, ["helie-stop", "helie-exit", "switch", "helie-reload", "helie-start"])

    def test_old_error_source_read_as_new(self):
        for source, want in (("orbite", "helie"), ("helie", "helie"), ("cswap", "cswap")):
            with open(self.status, "w", encoding="utf-8") as f:
                json.dump({"lastError": {"text": "x", "source": source, "ts": 1}}, f)
            with mock.patch.object(auto, "STATUS", self.status):
                self.assertEqual(auto.status()["lastError"]["source"], want)

    def test_old_exit_shown_on_the_page(self):
        with open(self.history, "w", encoding="utf-8") as f:
            f.write(json.dumps({"event": "orbite-exit", "code": 3}) + "\n")
        with mock.patch.object(auto, "HISTORY", self.history):
            label, icon = ui.auto_event(auto.history()[0], {})
        self.assertIn("3", label)
        self.assertEqual(icon, "attend")


class Cookie(unittest.TestCase):
    def test_old_cookie_kept_until_the_new_one(self):
        group, sort = [k for k, __ in ui.VIEW_GROUPS][-1], [k for k, __ in ui.VIEW_SORTS][-1]
        chosen = {"groupe": group, "tri": sort}
        self.assertNotEqual(chosen, ui.VIEW_DEFAULT)
        self.assertEqual(F.view_cookie("orbite-vue-p=%s.%s" % (group, sort), "p"), chosen)
        self.assertEqual(F.view_cookie("a=1; helie-vue-p=%s.%s" % (group, sort), "p"), chosen)
        # le nouveau cookie passe devant l'ancien, dans un ordre comme dans l'autre
        new = "helie-vue-p=%s.%s" % (ui.VIEW_DEFAULT["groupe"], ui.VIEW_DEFAULT["tri"])
        old = "orbite-vue-p=%s.%s" % (group, sort)
        self.assertEqual(F.view_cookie(old + "; " + new, "p"), ui.VIEW_DEFAULT)
        self.assertEqual(F.view_cookie(new + "; " + old, "p"), ui.VIEW_DEFAULT)


class PlanServer(unittest.TestCase):
    def project(self, servers):
        root = tempfile.mkdtemp(prefix="helie-ancien-p-")
        os.makedirs(os.path.join(root, "coord"))
        if servers is not None:
            with open(os.path.join(root, "coord", "mcp.json"), "w", encoding="utf-8") as f:
                json.dump({"mcpServers": {name: {"command": "python3"} for name in servers}}, f)
        return root

    def test_name_follows_the_project(self):
        for servers, want in ((["orbite"], "orbite"), (["orbite", "gmail"], "orbite"), (["helie"], "helie"),
                              (["helie", "orbite"], "helie"), ([], "helie"), (None, "helie")):
            self.assertEqual(F.plan_server(self.project(servers)), want, servers)

    def test_both_names_hidden_from_connectors(self):
        out = ("orbite: python3 /b/planmcp.py - ✓ Connected\nhelie: python3 /b/planmcp.py - ✓ Connected\n"
               "gmail: https://gmail.example/mcp - ✓ Connected")
        self.assertEqual([r["name"] for r in F.parse_connectors(out)], ["gmail"])

    def test_saved_list_keeps_the_project_plan_server(self):
        for servers in (["orbite"], ["helie"]):
            root = self.project(servers)
            for path in F.session_settings(root):
                with open(path, "w", encoding="utf-8") as f:
                    json.dump({"allowedMcpServers": [{"serverName": "orbite"}]}, f)
            F.save_connectors(root, [], [])
            with open(F.session_settings(root)[0], encoding="utf-8") as f:
                self.assertEqual(json.load(f)["allowedMcpServers"], [{"serverName": servers[0]}])


class Variables(unittest.TestCase):
    def test_python_reads_old_variables(self):
        home = tempfile.mkdtemp(prefix="helie-ancien-v-")
        code = "import sys; sys.path.insert(0, %r); import i18n; print(i18n.data_dir() + '|' + i18n.lang())" % ROOT
        for extra, want in (({"ORBITE_DATA": "/tmp/ancien", "ORBITE_LANG": "en"}, "/tmp/ancien|en"),
                            ({"ORBITE_DATA": "/tmp/ancien", "HELIE_DATA": "/tmp/neuf", "ORBITE_LANG": "fr", "HELIE_LANG": "en"},
                             "/tmp/neuf|en")):
            out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True,
                                 env=_clean_env(HOME=home, **extra)).stdout.strip()
            self.assertEqual(out, want)

    def test_fake_cswap_under_old_name(self):
        with mock.patch.dict(os.environ, _clean_env(ORBITE_CSWAP="/tmp/faux-cswap"), clear=True):
            self.assertEqual(accounts.fake_cswap(), "/tmp/faux-cswap")
        with mock.patch.dict(os.environ, _clean_env(ORBITE_CSWAP="/tmp/a", HELIE_CSWAP="/tmp/b"), clear=True):
            self.assertEqual(accounts.fake_cswap(), "/tmp/b")
        with mock.patch.dict(os.environ, _clean_env(), clear=True):
            self.assertEqual(accounts.fake_cswap(), "")

    def test_i18n_sh_reads_old_variables(self):
        home = tempfile.mkdtemp(prefix="helie-ancien-s-")
        script = '. "%s"; printf "%%s|%%s" "${HELIE_DATA:-}" "$I18N_LANG"' % os.path.join(ROOT, "i18n.sh")
        for extra, want in (({"ORBITE_DATA": "/tmp/ancien", "ORBITE_LANG": "en"}, "/tmp/ancien|en"),
                            ({"ORBITE_DATA": "/tmp/ancien", "HELIE_DATA": "/tmp/neuf", "ORBITE_LANG": "fr", "HELIE_LANG": "en"},
                             "/tmp/neuf|en")):
            out = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                                 env=_clean_env(HOME=home, **extra)).stdout
            self.assertEqual(out, want)

    def test_front_sh_reads_old_data_folder(self):
        home = tempfile.mkdtemp(prefix="helie-ancien-f-")
        data = os.path.join(home, "donnees")
        os.makedirs(data)
        with open(os.path.join(data, "config.env"), "w") as f:
            f.write("FRONT_PORT='abc'\nFRONT_TAILSCALE='off'\n")
        with open(os.path.join(data, "lang"), "w") as f:
            f.write("en\n")
        r = subprocess.run(["bash", os.path.join(ROOT, "front.sh"), "status"], capture_output=True, text=True,
                           env=_clean_env(HOME=home, ORBITE_DATA=data, PATH=os.environ["PATH"]))
        self.assertEqual((r.returncode, r.stderr.strip()), (1, "FRONT_PORT and FRONT_TS_PORT must be numbers."))


class Installer(unittest.TestCase):
    """Les passages de l'installeur qui touchent un projet déjà installé : le serveur du plan dans coord/mcp.json et
    la liste d'autorisés des réglages des sessions."""

    def block(self, start):
        with open(os.path.join(ROOT, "install-coordinator.sh"), encoding="utf-8") as f:
            text = f.read()
        i = text.index(start)
        i = text.index("\n", i) + 1
        return text[i:text.index("\n__PY__", i)]

    def test_mcp_json_renames_the_plan_server(self):
        code = self.block("python3 - \"$PLAN_BIN\" coord/mcp.json <<'__PY__'")
        path = os.path.join(tempfile.mkdtemp(prefix="helie-ancien-m-"), "mcp.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"mcpServers": {"orbite": {"command": "python3"}, "gmail": {"url": "x"}}}, f)
        out = subprocess.run([sys.executable, "-c", code, "/b/planmcp.py", path], capture_output=True, text=True).stdout
        self.assertEqual(list(json.loads(out)["mcpServers"]), ["helie", "gmail"])

    def test_settings_merge_adds_the_new_name(self):
        code = self.block('TOOL_ALLOW_LIST="${2:-}" python3 - "$1" "$1.new" "$said" <<\'__PY__\'')
        tmp = tempfile.mkdtemp(prefix="helie-ancien-r-")
        cur, new = os.path.join(tmp, "cur.json"), os.path.join(tmp, "new.json")
        with open(cur, "w", encoding="utf-8") as f:
            json.dump({"allowedMcpServers": [{"serverName": "orbite"}, {"serverName": "gmail"}]}, f)
        with open(new, "w", encoding="utf-8") as f:
            json.dump({"allowedMcpServers": [{"serverName": "helie"}]}, f)
        said = os.path.join(tmp, "said.txt")
        subprocess.run([sys.executable, "-c", code, cur, new, said], capture_output=True, text=True,
                       env=_clean_env(FRONT_DENY_LIST="", TOOL_ALLOW_LIST=""))
        with open(cur, encoding="utf-8") as f:
            names = [e["serverName"] for e in json.load(f)["allowedMcpServers"]]
        self.assertEqual(names, ["helie", "orbite", "gmail"])

    def put_script(self):
        with open(os.path.join(ROOT, "install-coordinator.sh"), encoding="utf-8") as f:
            text = f.read()
        funcs = text[text.index("same_settings() {"):text.index("\ntool() {")]
        return 't() { local f="$1"; shift; printf -- "$f\\n" "$@"; }\nrender() { cat; }\n' + funcs

    def test_put_renames_kept_instructions(self):
        tmp = tempfile.mkdtemp(prefix="helie-ancien-a-")
        real = os.path.join(tmp, "dotfiles-coordinator.md")
        target = os.path.join(tmp, "coordinator.md")
        os.symlink(real, target)  # gérée comme un lien (dépôt de réglages) : le lien doit rester
        old = ("Write to me in Orbite's language (“Orbite's language is …”).\n"
               "- You have a plan tool, `plan` (full name `mcp__orbite__plan`). Go.\nMine: Orbite stays here.\n")
        both = "(full name `mcp__helie__plan`; `mcp__orbite__plan` in a project not reinstalled since Orbite became Helie)"
        want = ("Write to me in Helie's language (“Helie's language is …”).\n"
                "- You have a plan tool, `plan` " + both + ". Go.\nMine: Orbite stays here.\n")
        with open(real, "w", encoding="utf-8") as f:
            f.write(old)
        script = self.put_script() + '\nprintf "%s\\n" "new version" | put "$1"\n'
        for round_ in range(2):  # une seconde fois : plus rien à renommer
            out = subprocess.run(["bash", "-c", script, "put", target], capture_output=True, text=True, env=_clean_env()).stdout
            self.assertTrue(os.path.islink(target))
            with open(real, encoding="utf-8") as f:
                self.assertEqual(f.read(), want)
            self.assertEqual("Orbite is now Helie" in out, round_ == 0)
            self.assertTrue(os.path.exists(target + ".new"))  # tes lignes à toi restent : la nouvelle version est à côté
            os.remove(target + ".new")

    def test_new_instructions_name_both_tools(self):
        text = ""
        for rel in ("install-coordinator.sh", "templates/agents/coordinator.md", "templates/agents/child-lead.md",
                    "templates/agents/planner-reviewer.md", "templates/agents/editor.md", "templates/agents/scout.md",
                    "templates/workflows/ship-task.js") + tuple(
                        os.path.join("templates", "coord", n) for n in sorted(os.listdir(os.path.join(ROOT, "templates", "coord")))
                        if not n.startswith(".") and os.path.isfile(os.path.join(ROOT, "templates", "coord", n))):
            with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
                text += f.read()
        both = "(full name `mcp__helie__plan`; `mcp__orbite__plan` in a project not reinstalled since Orbite became Helie)"
        self.assertEqual(len([l for l in text.split("\n") if l.startswith("- ") and both in l]), 2)  # coordinateur et enfant
        self.assertNotIn("(full name `mcp__helie__plan`)", text)

    def test_plan_reminder_names_the_session_tool(self):
        with open(os.path.join(ROOT, "templates", "coord", "session-context.py"), encoding="utf-8") as f:
            code = f.read()
        ns = {"__name__": "coord_test"}
        exec(compile(code, "session-context.py", "exec"), ns)
        coord = tempfile.mkdtemp(prefix="helie-ancien-c-")
        os.makedirs(os.path.join(coord, "plans"))
        steps = [{"texte": "a", "etat": "en-cours"}, {"texte": "b", "etat": "a-faire"}]
        # un plan gardé sans nom d'outil l'a été avant le renommage, par une session qui a l'outil « orbite »
        for saved, want in (({"steps": steps}, "mcp__orbite__plan"), ({"steps": steps, "tool": "mcp__orbite__plan"}, "mcp__orbite__plan"),
                            ({"steps": steps, "tool": "mcp__helie__plan"}, "mcp__helie__plan"), ({"steps": steps, "tool": None}, "mcp__helie__plan")):
            with open(os.path.join(coord, "plans", "s1.json"), "w", encoding="utf-8") as f:
                json.dump(saved, f)
            self.assertIn("(“plan” tool, %s)" % want, ns["plan_reminder"](coord, "s1"))

    def test_put_sees_settings_equal_without_former_name(self):
        tmp = tempfile.mkdtemp(prefix="helie-ancien-b-")
        target = os.path.join(tmp, "child-settings.json")
        new = {"allowedMcpServers": [{"serverName": "helie"}], "permissions": {"allow": ["a", "mcp__helie__plan"], "deny": []}}
        kept = {"allowedMcpServers": [{"serverName": "helie"}, {"serverName": "orbite"}],
                "permissions": {"allow": ["mcp__orbite__plan", "a", "mcp__helie__plan"], "deny": []}}
        for current, want in ((kept, "unchanged"), (dict(kept, permissions={"allow": ["b"], "deny": []}), "differs")):
            with open(target, "w", encoding="utf-8") as f:
                json.dump(current, f)
            script = self.put_script() + "\nprintf '%s\\n' '" + json.dumps(new) + "' | put \"$1\"\n"
            out = subprocess.run(["bash", "-c", script, "put", target], capture_output=True, text=True, env=_clean_env()).stdout
            self.assertIn(want, out)
            if os.path.exists(target + ".new"):
                os.remove(target + ".new")



class Pages(unittest.TestCase):
    """Le nom affiché dans les pages, y compris l'écran d'ouverture de l'app, qui l'écrit une lettre par balise."""

    def test_opening_spells_the_name(self):
        self.assertEqual(ui.NAME, "Helie")
        self.assertIn('<span class="o-mot">%s</span>' % "".join("<i>%s</i>" % c for c in ui.NAME), ui.OPENING_BODY)
        self.assertIn(ui.OPENING_BODY, ui.page("t", "<p>x</p>"))

    def test_former_name_not_spelled_between_tags(self):
        between = r"(?:\s*<[^>]*>\s*)+"
        pattern = re.compile(between.join("Orbite"), re.I)
        found = []
        for name in subprocess.check_output(["git", "ls-files"], cwd=ROOT, text=True).split():
            try:
                with open(os.path.join(ROOT, name), encoding="utf-8") as f:
                    text = f.read()
            except (UnicodeDecodeError, IsADirectoryError, FileNotFoundError):
                continue
            found += ["%s:%d" % (name, text.count("\n", 0, m.start()) + 1) for m in pattern.finditer(text)]
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
