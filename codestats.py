"""Le code des dépôts d'un projet : lignes, langages et contributeurs. Sans HTML, sans réseau, sans gh.

Ce module ne dépend ni de front ni de ui. Il lit les dépôts git du dossier d'un projet en lecture seule, par git
local (rev-parse, ls-tree, cat-file, log) avec GIT_OPTIONAL_LOCKS=0 : aucun verrou pris, rien d'écrit dans les
dépôts, rien demandé à GitHub. Le rendu (ui.py) se fait à partir de cette documentation seule.

Ce qu'on compte
---------------
* Les dépôts d'un projet : son dossier s'il est lui-même un dépôt, sinon ses sous-dossiers qui en sont un (comme
  coord/list-repos.sh).
* La branche comptée d'un dépôt : la branche distante que suit sa copie de travail (origin/develop quand la copie
  est sur develop), sinon la branche par défaut du dépôt distant (origin/HEAD), sinon HEAD. C'est l'état du dépôt
  tel qu'on le connaît sur ce Mac, sans aller le chercher sur GitHub : `last_ts` dit de quand il date.
* Une ligne de code est une ligne non vide d'un fichier de code, commentaires compris.
* Un fichier est classé par son extension, par son nom (Dockerfile, Makefile) ou, s'il n'a pas d'extension, par sa
  ligne « #! ». Il est de code (un langage), de documentation (Markdown, texte) ou de données et de réglages (JSON,
  YAML, CSV, XML…) ; les autres ne comptent pas. Ne comptent pas non plus : les dépendances recopiées et les
  fichiers produits (node_modules, dist, .venv, *.min.js, verrous de paquets…), les fichiers binaires, ceux de
  plus de 1 Mo.
* Contributeurs : les auteurs des commits de la branche comptée (nom git, .mailmap respecté), commits de fusion
  exclus, avec les lignes ajoutées et retirées dans les fichiers de code comme git les compte (lignes vides
  comprises ; même classement, par le nom seul : un fichier sans extension n'y compte que par son nom). Un même nom
  dans plusieurs dépôts est une seule personne.

project_code(root, start=None, end=None, cache_dir=None, wait=2.0) -> dict
------------------------------------------------------------------------
    Le calcul se fait dans un fil à part, un seul à la fois pour tous les projets ; son résultat est gardé et
    revérifié au plus toutes les RECHECK secondes (une branche qui a bougé est recomptée : les fichiers déjà lus ne
    sont pas relus, l'historique ne relit que les nouveaux commits). Sans résultat encore, l'appel attend au plus
    `wait` secondes. `cache_dir` : dossier où garder l'historique lu, d'un démarrage à l'autre (None : en mémoire
    seulement). [start, end) : la fenêtre des contributeurs, en epoch ; start None : tout l'historique.

    state      str   "ready" (résultat), "pending" (calcul en cours, rien à montrer encore), "none" (aucun
                     dépôt git dans ce dossier), "error" (aucun dépôt n'a pu être lu : voir note)
    note       str|None   la raison (dans la langue d'Helie), pour "error"
    updating   bool  un calcul plus récent est en cours ; le résultat montré est le précédent
    lines      int   lignes de code, tous dépôts
    files      int   fichiers de code
    tests      int   dont lignes de tests : fichiers de code sous un dossier de tests (test, tests, __tests__, spec,
                     e2e…) ou nommés comme tels (x.test.ts, x.spec.js, test_x.py, x_test.go)
    languages  list  de {name, lines, files, share} : les langages de code, du plus gros au plus petit ;
                     share = lines / lines du projet (None si le projet n'a aucune ligne de code)
    other      dict  {"doc": int, "data": int} : lignes de documentation, lignes de données et de réglages
    skipped    dict  {"big": int, "binary": int, "vendored": int} : fichiers écartés
    repos      list  de {name, path, branch, sha, last_ts, lines, files, tests, share, languages, other, error} dans
                     l'ordre des noms ; share = part des lignes du projet ; error : texte si ce dépôt n'a pas pu
                     être lu (ses chiffres valent alors 0 et sha, last_ts None)
    contributors list de {name, commits, added, deleted, share} sur [start, end), du plus de lignes ajoutées au
                     moins ; share = added / added de tous (None si personne n'a rien ajouté)
    period     dict  {"commits", "added", "deleted", "authors"} : la même fenêtre, tous auteurs
    repos[i]["web"] str|None  l'adresse du dépôt sur GitHub, GitLab ou Bitbucket (https://github.com/x/y), d'après
                     son dépôt distant ; None ailleurs (dépôt local, autre hébergeur)
    ranking    list  les noms de tous les auteurs depuis le premier commit, du plus de lignes ajoutées au moins : leur
                     rang ne dépend pas de la fenêtre (pour qu'une couleur suive une personne d'une fenêtre à l'autre)
    first_ts   int|None   date du premier commit, tous dépôts

author_commits(root, name, start=None, end=None, cache_dir=None, wait=2.0) -> dict
---------------------------------------------------------------------------
    Les commits d'un auteur (même calcul, même attente que project_code), du plus récent au plus ancien.
    state, note, updating   comme project_code
    name       str   l'auteur demandé
    commits    list  de {ts, sha, subject, repo, url, added, deleted} sur [start, end) ; url : la page du commit chez
                     l'hébergeur (None sans adresse connue) ; subject : la première ligne du message (200 caractères au plus)
    period     dict  {"commits", "added", "deleted"} : ses totaux sur la fenêtre
    rank       int|None   son rang depuis le premier commit (0 = le plus de lignes ajoutées) ; None s'il n'a aucun commit
    first_ts   int|None   date du premier commit du projet, tous auteurs
"""
import hashlib
import json
import os
import re
import subprocess
import threading
import time

import i18n  # noqa: E402,F401
from i18n import _, N_  # noqa: E402,F401  (le code s'écrit en anglais : voir docs/i18n.md)
import memfile  # noqa: E402

VERSION = 2  # à changer quand le classement change : les historiques gardés sur disque sont alors relus
BIG = 1000000  # octets : au-delà, un fichier est tenu pour produit (données, paquet recopié)
RECHECK = 60  # secondes entre deux vérifications des branches d'un projet
GIT_TIMEOUT = 120
BLOBS_MAX = 400000

CODE = {
    ".py": "Python", ".pyi": "Python", ".pyx": "Python",
    ".ts": "TypeScript", ".tsx": "TypeScript", ".mts": "TypeScript", ".cts": "TypeScript",
    ".js": "JavaScript", ".jsx": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript",
    ".go": "Go", ".rs": "Rust", ".java": "Java", ".kt": "Kotlin", ".kts": "Kotlin", ".swift": "Swift",
    ".m": "Objective-C", ".mm": "Objective-C", ".c": "C", ".h": "C",
    ".cc": "C++", ".cpp": "C++", ".cxx": "C++", ".hpp": "C++", ".hh": "C++", ".hxx": "C++",
    ".cs": "C#", ".fs": "F#", ".vb": "Visual Basic", ".rb": "Ruby", ".php": "PHP", ".scala": "Scala",
    ".dart": "Dart", ".lua": "Lua", ".r": "R", ".jl": "Julia", ".ex": "Elixir", ".exs": "Elixir",
    ".erl": "Erlang", ".hs": "Haskell", ".clj": "Clojure", ".cljs": "Clojure", ".elm": "Elm", ".ml": "OCaml",
    ".pl": "Perl", ".pm": "Perl", ".groovy": "Groovy", ".gradle": "Gradle", ".zig": "Zig", ".nim": "Nim",
    ".sol": "Solidity", ".nix": "Nix", ".tf": "HCL", ".hcl": "HCL", ".cmake": "CMake",
    ".sh": "Shell", ".bash": "Shell", ".zsh": "Shell", ".fish": "Shell", ".ps1": "PowerShell",
    ".bat": "Batch", ".cmd": "Batch", ".applescript": "AppleScript", ".vim": "Vim Script", ".el": "Emacs Lisp",
    ".sql": "SQL", ".prisma": "Prisma", ".graphql": "GraphQL", ".gql": "GraphQL", ".proto": "Protocol Buffers",
    ".html": "HTML", ".htm": "HTML", ".css": "CSS", ".scss": "SCSS", ".sass": "Sass", ".less": "Less",
    ".vue": "Vue", ".svelte": "Svelte", ".astro": "Astro", ".glsl": "GLSL", ".wgsl": "WGSL",
}
NAMES = {"dockerfile": "Dockerfile", "containerfile": "Dockerfile", "makefile": "Makefile", "gnumakefile": "Makefile",
         "cmakelists.txt": "CMake", "rakefile": "Ruby", "gemfile": "Ruby", "vagrantfile": "Ruby", "justfile": "Just"}
DOC = {".md", ".mdx", ".markdown", ".rst", ".txt", ".adoc", ".org", ".tex"}
DATA = {".json", ".jsonc", ".json5", ".jsonl", ".ndjson", ".geojson", ".yaml", ".yml", ".toml", ".xml", ".csv",
        ".tsv", ".ini", ".cfg", ".conf", ".properties", ".plist", ".svg", ".ipynb", ".env"}
SHEBANG = (("python", "Python"), ("node", "JavaScript"), ("deno", "TypeScript"), ("bun", "TypeScript"),
           ("bash", "Shell"), ("zsh", "Shell"), ("/sh", "Shell"), (" sh", "Shell"), ("ruby", "Ruby"), ("perl", "Perl"))
VENDOR = {"node_modules", "bower_components", "vendor", "third_party", "third-party", "dist", ".next", ".nuxt",
          ".svelte-kit", ".turbo", "coverage", "__pycache__", ".venv", "venv", "site-packages", ".yarn",
          ".pnpm-store", "graphify-out"}
LOCKS = {"package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", "bun.lock", "bun.lockb",
         "poetry.lock", "pipfile.lock", "uv.lock", "cargo.lock", "composer.lock", "gemfile.lock", "go.sum",
         "flake.lock", "mix.lock", "pubspec.lock", "package.resolved"}
PRODUCED = (".min.js", ".min.css", ".map", ".pb.go", "_pb2.py", "_pb2_grpc.py")
TEST_DIRS = {"test", "tests", "__tests__", "spec", "specs", "e2e", "__mocks__", "testing"}


class GitError(Exception):
    pass


def _env():
    return dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", LC_ALL="C")


def _git(path, *args, **kw):
    """Sortie (octets) d'une commande git en lecture seule ; GitError, avec la dernière ligne d'erreur, si elle échoue."""
    cmd = ["git", "-C", path, "-c", "core.quotepath=off", "-c", "log.showSignature=false"] + list(args)
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=kw.get("timeout", GIT_TIMEOUT), env=_env())
    except subprocess.TimeoutExpired:
        raise GitError(_("git took too long to answer"))
    except OSError:
        raise GitError(_("git was not found"))
    if r.returncode != 0:
        err = r.stderr.decode("utf-8", "replace").strip().splitlines()
        raise GitError(err[-1] if err else _("git failed (code %d)") % r.returncode)
    return r.stdout


def vendored(rel):
    """Dépendance recopiée ou fichier produit : ne compte pas."""
    parts = rel.split("/")
    if any(p in VENDOR for p in parts[:-1]):
        return True
    name = parts[-1].lower()
    return name in LOCKS or name.endswith(PRODUCED)


def is_test(rel):
    """Un fichier de tests : sous un dossier de tests, ou nommé comme tel (x.test.ts, x.spec.js, test_x.py, x_test.go)."""
    parts = rel.lower().split("/")
    if any(p in TEST_DIRS for p in parts[:-1]):
        return True
    name = parts[-1]
    return ".test." in name or ".spec." in name or name.startswith("test_") or name.rsplit(".", 1)[0].endswith("_test")


def classify(rel):
    """(langage, genre) d'un chemin, par son nom seul : genre "code", "doc" ou "data" ; langage None hors code.
    None si le nom ne dit rien (un fichier sans extension peut encore être du code par sa ligne #!)."""
    name = rel.rsplit("/", 1)[-1]
    low = name.lower()
    if low in NAMES or low.startswith("dockerfile.") or low.endswith(".dockerfile"):
        return (NAMES.get(low, "Dockerfile"), "code")
    dot = low.rfind(".")
    if dot <= 0:
        return None
    ext = low[dot:]
    if ext in CODE:
        return (CODE[ext], "code")
    if ext in DOC:
        return (None, "doc")
    if ext in DATA:
        return (None, "data")
    return None


def _shebang(head):
    """Le langage d'un script sans extension, d'après sa première ligne (None si elle n'en dit rien)."""
    if not head.startswith(b"#!"):
        return None
    line = head.split(b"\n", 1)[0].decode("utf-8", "replace").lower()
    for word, lang in SHEBANG:
        if word in line:
            return lang
    return None


def repos_of(root):
    """[(nom, chemin)] des dépôts du projet : le dossier lui-même s'il en est un, sinon ses sous-dossiers qui en sont."""
    if os.path.exists(os.path.join(root, ".git")):
        return [(os.path.basename(root.rstrip(os.sep)) or root, root)]
    out = []
    try:
        names = sorted(os.listdir(root), key=str.lower)
    except OSError:
        return []
    for n in names:
        full = os.path.join(root, n)
        if not n.startswith(".") and memfile.utf8_name(n) and os.path.isdir(full) and os.path.exists(os.path.join(full, ".git")):
            out.append((n, full))
    return out


HOSTS = ("github.com", "gitlab.com", "bitbucket.org")


def web_of(remote_url):
    """https://github.com/x/y d'une adresse de dépôt distant (https, ssh ou git@hôte:x/y) chez GitHub, GitLab ou
    Bitbucket ; None ailleurs. Rien de ce qui précède l'hôte (identifiant, jeton) n'est gardé."""
    m = re.match(r"^(?:https?://|ssh://|git://)?(?:[^@/]+@)?([A-Za-z0-9.-]+)(?::\d+)?[:/]+([A-Za-z0-9._/-]+?)(?:\.git)?/*$",
                 (remote_url or "").strip())
    if not m or m.group(1).lower() not in HOSTS or "/" not in m.group(2) or ".." in m.group(2):
        return None
    return "https://%s/%s" % (m.group(1).lower(), m.group(2))


def commit_url(web, sha):
    if not web or not sha:
        return None
    if web.startswith("https://gitlab.com/"):
        return "%s/-/commit/%s" % (web, sha)
    if web.startswith("https://bitbucket.org/"):
        return "%s/commits/%s" % (web, sha)
    return "%s/commit/%s" % (web, sha)


def branch_of(path):
    """(référence comptée, nom montré) : la branche suivie par la copie de travail, sinon origin/HEAD, sinon HEAD."""
    for args in (("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"),
                 ("symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD")):
        try:
            ref = _git(path, *args, timeout=15).decode("utf-8", "replace").strip()
        except GitError:
            continue
        if ref:
            return ref, ref[len("origin/"):] if ref.startswith("origin/") else ref
    try:
        here = _git(path, "rev-parse", "--abbrev-ref", "HEAD", timeout=15).decode("utf-8", "replace").strip()
    except GitError:
        here = "HEAD"
    return "HEAD", here or "HEAD"


# --------------------------------------------------------------------------- fichiers de la branche

_BLOBS = {}  # sha d'un contenu -> (lignes non vides, langage d'après #! ou None, binaire) : un contenu ne change jamais
_BLOBS_LOCK = threading.Lock()


def _read_blobs(path, shas):
    """Lit ces contenus par un seul `git cat-file --batch` et les range dans _BLOBS."""
    if not shas:
        return
    p = subprocess.Popen(["git", "-C", path, "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, env=_env())
    guard = threading.Timer(GIT_TIMEOUT, p.kill)
    guard.daemon = True
    guard.start()

    def feed():
        try:
            for s in shas:
                p.stdin.write((s + "\n").encode())
            p.stdin.close()
        except (OSError, ValueError):
            pass

    writer = threading.Thread(target=feed, daemon=True)
    writer.start()
    found = {}
    try:
        for __ in shas:
            head = p.stdout.readline()
            if not head:
                raise GitError(_("git took too long to answer"))
            parts = head.split()
            if len(parts) != 3:
                continue  # « <sha> missing »
            data = p.stdout.read(int(parts[2]))
            p.stdout.read(1)
            if b"\0" in data[:8000]:
                found[parts[0].decode()] = (0, None, True)
                continue
            n = 0
            for line in data.split(b"\n"):
                if line.strip():
                    n += 1
            found[parts[0].decode()] = (n, _shebang(data[:200]), False)
    finally:
        guard.cancel()
        try:
            p.stdout.close()
        except OSError:
            pass
        p.kill()
        p.wait()
    with _BLOBS_LOCK:
        if len(_BLOBS) + len(found) > BLOBS_MAX:
            _BLOBS.clear()
        _BLOBS.update(found)


def _empty_snap():
    return {"languages": {}, "tests": 0, "doc": 0, "data": 0, "big": 0, "binary": 0, "vendored": 0}


def snapshot(path, sha):
    """Les fichiers de ce commit : {languages: {nom: [lignes, fichiers]}, tests, doc, data, big, binary, vendored}."""
    out = _git(path, "ls-tree", "-r", "-z", "--long", sha)
    snap = _empty_snap()
    todo = []  # (sha du contenu, langage, genre, chemin) ; genre None : sans extension, à juger par sa ligne #!
    for rec in out.split(b"\0"):
        if not rec:
            continue
        meta, __, rel = rec.partition(b"\t")
        parts = meta.split()
        if len(parts) != 4 or parts[1] != b"blob" or parts[0] == b"120000":
            continue  # sous-module ou lien symbolique
        rel = rel.decode("utf-8", "replace")
        if vendored(rel):
            snap["vendored"] += 1
            continue
        kind = classify(rel)
        name = rel.rsplit("/", 1)[-1]
        if kind is None and ("." in name.lstrip(".") or name.startswith(".")):
            continue  # extension inconnue, ou fichier caché (.gitignore, .env…) : ne compte pas
        try:
            size = int(parts[3])
        except ValueError:
            continue
        if size > BIG:
            snap["big"] += 1
            continue
        todo.append((parts[2].decode(), kind[0] if kind else None, kind[1] if kind else None, rel))
    with _BLOBS_LOCK:
        missing = sorted({t[0] for t in todo if t[0] not in _BLOBS})
    _read_blobs(path, missing)
    with _BLOBS_LOCK:
        known = {t[0]: _BLOBS.get(t[0]) for t in todo}
    for blob, lang, kind, rel in todo:
        got = known.get(blob)
        if got is None:
            continue
        lines, bang, binary = got
        if binary:
            snap["binary"] += 1
            continue
        if kind is None:
            if not bang:
                continue
            lang, kind = bang, "code"
        if kind == "code":
            cur = snap["languages"].setdefault(lang, [0, 0])
            cur[0] += lines
            cur[1] += 1
            if is_test(rel):
                snap["tests"] += lines
        else:
            snap[kind] += lines
    return snap


# --------------------------------------------------------------------------- historique

_HIST = {}  # chemin du dépôt -> {"v", "tip", "commits": [[ts, auteur, ajoutées, retirées, sha, titre], …]}


def _hist_file(cache_dir, path):
    return os.path.join(cache_dir, "code-%s.json" % hashlib.sha1(path.encode("utf-8")).hexdigest()[:16])


def _load_hist(cache_dir, path):
    if path in _HIST:
        return _HIST[path]
    if not cache_dir:
        return None
    try:
        with open(_hist_file(cache_dir, path), encoding="utf-8") as f:
            h = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(h, dict) or h.get("v") != VERSION or h.get("path") != path or not isinstance(h.get("commits"), list):
        return None
    _HIST[path] = h
    return h


def _save_hist(cache_dir, path, h):
    _HIST[path] = h
    if not cache_dir:
        return
    try:
        os.makedirs(cache_dir, exist_ok=True)
        target = _hist_file(cache_dir, path)
        tmp = target + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(h, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, target)
    except OSError:
        pass


LOG_FORMAT = "--format=%x00%ct%x09%H%x09%aN%x09%s"


def parse_log(raw):
    """[[ts, auteur, ajoutées, retirées, sha, titre]] d'une sortie de `git log --numstat` au format LOG_FORMAT."""
    out = []
    for chunk in raw.decode("utf-8", "replace").split("\0"):
        if not chunk.strip():
            continue
        head, __, rest = chunk.partition("\n")
        ts, sha, author, subject = (head.split("\t", 3) + ["", "", ""])[:4]
        try:
            ts = int(ts)
        except ValueError:
            continue
        added = deleted = 0
        for line in rest.split("\n"):
            bits = line.split("\t", 2)
            if len(bits) != 3 or bits[0] == "-" or not bits[0].isdigit() or not bits[1].isdigit():
                continue
            rel = bits[2]
            if len(rel) > 1 and rel[0] == '"' and rel[-1] == '"':
                rel = rel[1:-1]
            kind = classify(rel)
            if kind is None or kind[1] != "code" or vendored(rel):
                continue
            added += int(bits[0])
            deleted += int(bits[1])
        out.append([ts, author.strip() or "inconnu", added, deleted, sha.strip(), subject.strip()[:200]])
    return out


def _is_ancestor(path, old, new):
    try:
        r = subprocess.run(["git", "-C", path, "merge-base", "--is-ancestor", old, new], capture_output=True,
                           timeout=30, env=_env())
    except (subprocess.TimeoutExpired, OSError):
        return False
    return r.returncode == 0


def history(path, sha, cache_dir=None):
    """Les commits (hors fusions) jusqu'à ce commit ; seuls ceux qui manquent à l'historique gardé sont relus."""
    h = _load_hist(cache_dir, path)
    if h and h.get("tip") == sha:
        return h["commits"]
    base, rng = [], sha
    if h and h.get("tip") and _is_ancestor(path, h["tip"], sha):
        base, rng = h["commits"], "%s..%s" % (h["tip"], sha)
    raw = _git(path, "log", "--no-merges", "--no-renames", "--no-color", "--numstat", LOG_FORMAT, rng)
    commits = base + parse_log(raw)
    _save_hist(cache_dir, path, {"v": VERSION, "path": path, "tip": sha, "commits": commits})
    return commits


# --------------------------------------------------------------------------- calcul en arrière-plan

_LOCK = threading.Lock()
_RUN = threading.Lock()  # un seul calcul à la fois, tous projets confondus
_STATE = {}  # dossier du projet -> {"base", "thread", "checked", "error"}


def _repo(name, path, old, cache_dir):
    """Ce qu'on sait d'un dépôt : sa branche, son dernier commit, ses fichiers et son historique."""
    ref, label = branch_of(path)
    try:
        sha, __, ts = _git(path, "log", "-1", "--format=%H%x09%ct", ref, "--", timeout=15).decode().strip().partition("\t")
    except GitError:
        return {"name": name, "path": path, "branch": label, "sha": None, "last_ts": None, "snap": _empty_snap(),
                "commits": [], "error": _("no readable commit on %s") % label, "web": None}
    if old and old.get("sha") == sha and not old.get("error"):
        return old
    remote = ref.split("/", 1)[0] if "/" in ref else "origin"
    try:
        web = web_of(_git(path, "config", "--get", "remote.%s.url" % remote, timeout=15).decode("utf-8", "replace"))
    except GitError:
        web = None
    try:
        snap = snapshot(path, sha)
        commits = history(path, sha, cache_dir)
    except GitError as err:
        return {"name": name, "path": path, "branch": label, "sha": None, "last_ts": None, "snap": _empty_snap(),
                "commits": [], "error": str(err), "web": web}
    return {"name": name, "path": path, "branch": label, "sha": sha, "last_ts": int(ts) if ts.isdigit() else None,
            "snap": snap, "commits": commits, "error": None, "web": web}


def _work(root, repos, cache_dir):
    st = _STATE[root]
    try:
        with _RUN:
            before = {r["path"]: r for r in ((st.get("base") or {}).get("repos") or [])}
            done = [_repo(n, p, before.get(p), cache_dir) for n, p in repos]
        with _LOCK:
            if all(r["error"] for r in done):  # on garde le résultat précédent, s'il y en a un
                st["error"] = done[0]["error"] if len(done) == 1 else _("no repository could be read (%s)") % done[0]["error"]
                return
            st["error"] = None
            st["base"] = {"repos": done}
    except Exception as err:  # le fil ne doit jamais tomber sans le dire
        with _LOCK:
            st["error"] = _("counting failed: %s") % err


def _langs(table, total):
    rows = [{"name": k, "lines": v[0], "files": v[1], "share": (v[0] / float(total)) if total else None}
            for k, v in table.items() if v[0] > 0]
    rows.sort(key=lambda r: (-r["lines"], r["name"].lower()))
    return rows


def _view(base, start, end, updating):
    total_langs = {}
    skipped = {"big": 0, "binary": 0, "vendored": 0}
    other = {"doc": 0, "data": 0}
    tests = 0
    repos = []
    people = {}
    ever = {}
    first_ts = None
    period = {"commits": 0, "added": 0, "deleted": 0, "authors": 0}
    for r in base["repos"]:
        s = r["snap"]
        lines = sum(v[0] for v in s["languages"].values())
        files = sum(v[1] for v in s["languages"].values() if v[0] > 0)
        for k, v in s["languages"].items():
            cur = total_langs.setdefault(k, [0, 0])
            cur[0] += v[0]
            cur[1] += v[1]
        for k in skipped:
            skipped[k] += s[k]
        for k in other:
            other[k] += s[k]
        tests += s.get("tests", 0)
        repos.append({"name": r["name"], "path": r["path"], "branch": r["branch"], "sha": r["sha"], "last_ts": r["last_ts"],
                      "lines": lines, "files": files, "tests": s.get("tests", 0), "languages": _langs(s["languages"], lines),
                      "other": {"doc": s["doc"], "data": s["data"]}, "error": r["error"], "web": r.get("web")})
        for ts, who, add, rem in (c[:4] for c in r["commits"]):
            e = ever.setdefault(who, [0, 0])
            e[0] += add
            e[1] += 1
            if first_ts is None or ts < first_ts:
                first_ts = ts
            if start is not None and ts < start:
                continue
            if end is not None and ts >= end:
                continue
            p = people.setdefault(who, [0, 0, 0])
            p[0] += 1
            p[1] += add
            p[2] += rem
    lines = sum(v[0] for v in total_langs.values())
    files = sum(v[1] for v in total_langs.values() if v[0] > 0)
    for r in repos:
        r["share"] = (r["lines"] / float(lines)) if lines else None
    added = sum(p[1] for p in people.values())
    contributors = [{"name": k, "commits": v[0], "added": v[1], "deleted": v[2],
                     "share": (v[1] / float(added)) if added else None} for k, v in people.items()]
    contributors.sort(key=lambda c: (-c["added"], -c["commits"], c["name"].lower()))
    period.update(commits=sum(p[0] for p in people.values()), added=added,
                  deleted=sum(p[2] for p in people.values()), authors=len(people))
    return {"state": "ready", "note": None, "updating": updating, "lines": lines, "files": files, "tests": tests,
            "languages": _langs(total_langs, lines), "other": other, "skipped": skipped, "repos": repos,
            "contributors": contributors, "period": period, "first_ts": first_ts,
            "ranking": sorted(ever, key=lambda k: (-ever[k][0], -ever[k][1], k.lower()))}


def _get(root, repos, cache_dir, wait):
    """(résultat gardé ou None, calcul en cours, erreur) ; lance le calcul s'il est dû, attend au plus wait sans résultat."""
    now = time.time()
    with _LOCK:
        st = _STATE.setdefault(root, {"base": None, "thread": None, "checked": 0.0, "error": None})
        t = st["thread"]
        busy = t is not None and t.is_alive()
        if not busy and now - st["checked"] >= RECHECK:
            st["checked"] = now
            t = threading.Thread(target=_work, args=(root, repos, cache_dir), name="codestats", daemon=True)
            st["thread"] = t
            t.start()
            busy = True
        has_base = st["base"] is not None
    if not has_base and busy and wait > 0:
        t.join(wait)
    with _LOCK:
        return st["base"], t is not None and t.is_alive(), st["error"]


def _not_ready(base, busy, error):
    if base is not None:
        return None
    if error and not busy:
        return {"state": "error", "note": error, "updating": False}
    return {"state": "pending", "note": None, "updating": True}


def project_code(root, start=None, end=None, cache_dir=None, wait=2.0):
    """Le code du projet dont le dossier est root (voir l'en-tête du module)."""
    repos = repos_of(root) if root else []
    if not repos:
        return {"state": "none", "note": None, "updating": False}
    base, busy, error = _get(root, repos, cache_dir, wait)
    return _not_ready(base, busy, error) or _view(base, start, end, busy)


def author_commits(root, name, start=None, end=None, cache_dir=None, wait=2.0):
    """Les commits d'un auteur, du plus récent au plus ancien (voir l'en-tête du module)."""
    repos = repos_of(root) if root else []
    if not repos:
        return {"state": "none", "note": None, "updating": False}
    base, busy, error = _get(root, repos, cache_dir, wait)
    waiting = _not_ready(base, busy, error)
    if waiting:
        return waiting
    out, ever, first_ts = [], {}, None
    for r in base["repos"]:
        for c in r["commits"]:
            ts, who, add = c[0], c[1], c[2]
            e = ever.setdefault(who, [0, 0])
            e[0] += add
            e[1] += 1
            if first_ts is None or ts < first_ts:
                first_ts = ts
            if who != name or (start is not None and ts < start) or (end is not None and ts >= end):
                continue
            sha = c[4] if len(c) > 4 else ""
            out.append({"ts": ts, "sha": sha, "subject": c[5] if len(c) > 5 else "", "repo": r["name"],
                        "url": commit_url(r.get("web"), sha), "added": add, "deleted": c[3]})
    out.sort(key=lambda c: (-c["ts"], c["repo"], c["sha"]))
    ranking = sorted(ever, key=lambda k: (-ever[k][0], -ever[k][1], k.lower()))
    return {"state": "ready", "note": None, "updating": busy, "name": name, "commits": out,
            "period": {"commits": len(out), "added": sum(c["added"] for c in out), "deleted": sum(c["deleted"] for c in out)},
            "rank": ranking.index(name) if name in ever else None, "first_ts": first_ts}
