#!/usr/bin/env python3
"""Vérifie la traduction d'Helie. Le code est écrit en anglais ; chaque texte marqué doit avoir sa traduction dans
locales/<langue>.json (fr par défaut), sans placeholder ni balise perdus, et aucun texte français ne doit rester dans le code.

  python3 scripts/i18n_check.py [fichiers…]            résumé par fichier (tous les programmes sans argument)
  python3 scripts/i18n_check.py --list fichier.py      détail : textes sans traduction, français restant
  python3 scripts/i18n_check.py --missing out.json f…  écrit les textes sans traduction : {"English": ""}, à remplir
  python3 scripts/i18n_check.py --strict f…            code 1 au moindre manque, erreur ou texte français
  python3 scripts/i18n_check.py --lang es              vérifie locales/es.json au lieu de locales/fr.json

Un texte est marqué quand il est l'argument littéral de _(), N_(), p_(contexte, …), ou de form(), plural(),
plural0(), count() (le singulier et le pluriel), appelés directement ou par ui. / i18n. Un texte français qui doit
le rester (une expression régulière qui lit une sortie en français, un mot de commande français encore accepté…)
porte « i18n-ok » en commentaire sur sa ligne, avec la raison.
"""
import ast
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CTX = "\x04"
PROGRAMS = ["front.py", "ui.py", "stats.py", "codestats.py", "accounts.py", "autoswitch.py", "planning.py",
            "customview.py", "memfile.py", "planmcp.py", "webpush.py", "i18n.py", "kb", "front.sh",
            "install-coordinator.sh"]
# Fonctions dont des arguments sont des textes à traduire : nom -> positions des textes.
CALLS = {"_": (0,), "N_": (0,), "form": (1, 2), "plural": (1, 2), "plural0": (1, 2), "_plural": (1, 2), "count": (1, 2)}
OWNERS = ("ui", "i18n", "stats")  # ui.plural(…), i18n.form(…), stats._plural(…) ; mais pas "abc".count(x)
ACCENTS = "àâçéèêëîïôûùüÿœÀÂÇÉÈÊÎÔÛŒ"
# Ce qui trahit un texte français resté dans le code.
FRENCH = re.compile(r"[%s]|(?<![\w-])(?:le|la|les|des|une|est|pas|tu|ta|tes|et|pour|dans|sur|avec|aucun|aucune|"
                    r"projet|compte|enfant|fichier|ou|du|au|aux|ce|cette|il|elle|ne|rien|sans|encore|lancer|"
                    r"arrêter|attend|attente)(?![\w-])" % ACCENTS, re.I)
# Plus strict pour un texte marqué, qui doit être anglais (« plus », « ton » sont aussi des mots anglais).
FRENCH_KEY = re.compile(r"[%s]|(?<![\w-])(?:le|les|des|une|est|pas|et|pour|dans|avec|aucun|aucune|projet|compte|"
                        r"enfant|fichier|sans|encore|attend)(?![\w-])" % ACCENTS, re.I)
PLACEHOLDER = re.compile(r"%(?:\([A-Za-z_]\w*\))?[-+ #0]*\d*(?:\.\d+)?[sdfrxi%]|\{[A-Za-z_]\w*\}|\{\d*\}")
TAG = re.compile(r"</?(?:a|abbr|b|br|button|code|dd|del|details|div|dl|dt|em|form|h[1-6]|i|img|input|ins|kbd|label|"
                 r"li|mark|nav|ol|option|p|pre|s|section|select|small|span|strong|sub|summary|sup|svg|table|td|"
                 r"textarea|th|time|tr|u|ul|use)(?=[\s>/])")


def load_catalog(code="fr"):
    try:
        with open(os.path.join(ROOT, "locales", "%s.json" % code), encoding="utf-8") as f:
            return json.load(f)
    except OSError:
        return {}


def strip_tags(text):
    return re.sub(r"<[^>]+>", " ", text)


# Blocs de code dans une constante de module (le CSS, le JavaScript des pages) : leurs commentaires ne se montrent pas ;
# leurs textes montrés s'écrivent tx('English') (voir ui.SCRIPT), et toute autre chaîne en français y est signalée.
JS_CALL = re.compile(r"""\btx\((['"])((?:(?!\1)[^\\\n])*)\1\)""")
JS_STR = re.compile(r"""(['"`])((?:(?!\1)[^\\\n]|\\.)*)\1""")
CODE_COMMENT = re.compile(r"""/\*.*?\*/|(?<![:'"\\])//[^\n]*""", re.S)


def code_blocks(tree):
    """Les constantes de module qui contiennent du code (CSS ou JavaScript) : [nœud de la chaîne]."""
    out = []
    for node in tree.body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id.isupper() and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
                and len(node.value.value) >= 400 and "{" in node.value.value and ";" in node.value.value):
            out.append(node.value)
    return out


def scan(path):
    """(textes marqués [(clé, ligne)], textes français restants [(texte, ligne)], avertissements [(message, ligne)])."""
    src = open(path, encoding="utf-8").read()
    if path.endswith(".sh"):
        return scan_installer(src, path)
    return scan_source(src, path)


# L'installeur : ses blocs miroir (copies des programmes, vérifiées par mirror.py) et les consignes des agents ne
# sont pas à vérifier ici ; ses programmes coord/*.py le sont comme des fichiers Python ; ses lignes bash le sont
# par t "English" (voir la fonction t, écrite dans coord/i18n.sh), le français qui reste étant signalé.
MIRROR_HEAD = re.compile(r"""^tool "\$(?:KB_BIN|FRONT_SH|FRONT_BIN_DIR/[^"]+)" <<'__END__'$""")
AGENT_HEAD = re.compile(r"""^put "\$(?:AGENTS_DIR|WORKFLOWS_DIR)[^"]*" <<'__END__'$""")
COORD_PY_HEAD = re.compile(r"""^tool (coord/[\w.-]+\.py) <<'__END__'$""")
BASH_T = re.compile(r'(?<![\w-])t "((?:[^"\\$\x60])*)"')
HEREDOC = re.compile(r"<<-?\s*'?([A-Za-z_]+)'?")
# Les heredocs de code (scripts coord, Python, i18n.sh) : une ligne « # » y est un commentaire. Les autres (un modèle
# markdown écrit par cat <<…) sont du texte montré : tout s'y vérifie, même une ligne « ## Titre ».
CODE_HEREDOC = re.compile(r"""^(?:tool coord/[\w.-]+ |(?:IFS= )?read\b|.*\bpython3\b)""")
# Un message bash entre guillemets : la liste large, la typographie française (« Nom : valeur ») et quelques mots
# de messages sans accent (« Nom invalide. », « Front introuvable »).
BASH_FRENCH = re.compile(FRENCH.pattern + r"| [:;?!](?:\s|$)|(?<![\w-])(?:nom|invalide|introuvable|inconnue?|erreur|"
                         r"dossier|relance|reprise|fini|lance)(?![\w-])", re.I)
QUOTED = re.compile(r'"((?:[^"\\]|\\.)*)"|\'([^\']*)\'')


def scan_installer(src, path):
    lines = src.split("\n")
    keys, loose, warns = [], [], []
    skip = set()  # numéros de ligne (à partir de 1) qui ne se vérifient pas en bash
    text = set()  # lignes d'un heredoc de texte : tout s'y vérifie
    i = 0
    while i < len(lines):
        head = lines[i]
        here = HEREDOC.search(head) if "<<<" not in head else None
        if MIRROR_HEAD.match(head) or AGENT_HEAD.match(head) or COORD_PY_HEAD.match(head):
            end = lines.index("__END__", i + 1)
            skip.update(range(i + 2, end + 1))
            m = COORD_PY_HEAD.match(head)
            if m:
                body = "\n".join(lines[i + 1:end]) + "\n"
                try:
                    k, lo, wa = scan_source(body, m.group(1))
                except SyntaxError as exc:
                    warns.append(("%s: unreadable syntax (%s)" % (m.group(1), exc.msg), i + 1))
                    k, lo, wa = [], [], []
                keys += [(a, b + i + 1) for a, b in k]
                loose += [(a, b + i + 1) for a, b in lo]
                warns += [(a, b + i + 1) for a, b in wa]
            i = end
        elif here and not head.lstrip().startswith("tool coord/"):  # un script coord peut contenir ses heredocs
            end = next((j for j in range(i + 1, len(lines)) if lines[j].strip() == here.group(1)), i)
            if not CODE_HEREDOC.match(head.lstrip()):
                text.update(range(i + 2, end + 1))
            i = end
        i += 1

    def ok(n):  # « i18n-ok » sur la ligne même, ou seul dans un commentaire juste au-dessus
        above = lines[n - 2].lstrip() if n > 1 else ""
        return "i18n-ok" in lines[n - 1] or (above.startswith("#") and "i18n-ok" in above)

    for n, line in enumerate(lines, 1):
        if n in skip or (n not in text and line.lstrip().startswith("#")):
            continue
        for m in BASH_T.finditer(line):
            keys.append((m.group(1), n))
            if FRENCH_KEY.search(m.group(1)) and not ok(n):
                warns.append(("marked text in French, the code is written in English: %r" % m.group(1)[:70], n))
        bare = BASH_T.sub("", line)
        if n in text:
            french = FRENCH_KEY.search(bare)
        else:
            for m in re.finditer(r"\s#(?:\s|$)", bare):  # commentaire de fin de ligne (hors guillemets)
                if bare[:m.start()].count('"') % 2 == 0 and bare[:m.start()].count("'") % 2 == 0:
                    bare = bare[:m.start()]
                    break
            # Un accent n'importe où, ou des mots français dans un texte entre guillemets (« Nom invalide. »).
            french = (any(c in bare for c in ACCENTS)
                      or any(BASH_FRENCH.search(a or b) for a, b in QUOTED.findall(bare)))
        if french and not ok(n):
            loose.append((line.strip(), n))
    return keys, loose, warns


def scan_source(src, path):
    """Comme scan(), sur un texte Python déjà lu (path : seulement pour les messages d'erreur)."""
    lines = src.split("\n")
    tree = ast.parse(src, path)

    def ok(first, last=None):
        return any("i18n-ok" in lines[i - 1] for i in range(first, (last or first) + 1) if 0 < i <= len(lines))

    skip = set()
    for node in ast.walk(tree):  # docstrings : des commentaires, pas des textes montrés
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                skip.add(id(first.value))
    keys, warns, loose = [], [], []
    for node in code_blocks(tree):
        skip.add(id(node))
        text = node.value
        for m in JS_CALL.finditer(text):
            line = node.lineno + text[:m.start()].count("\n")
            keys.append((m.group(2), line))
            if FRENCH_KEY.search(m.group(2)) and not ok(line):
                warns.append(("marked text in French, the code is written in English: %r" % m.group(2)[:70], line))
        bare = CODE_COMMENT.sub(lambda m: "\n" * m.group(0).count("\n"), text)
        bare = JS_CALL.sub(lambda m: " " * len(m.group(0)), bare)
        for m in JS_STR.finditer(bare):
            line = node.lineno + bare[:m.start()].count("\n")
            if len(m.group(2).strip()) > 1 and FRENCH.search(strip_tags(m.group(2))) and not ok(line):
                loose.append((m.group(2), line))

    def mark(arg):
        keys.append((arg.value, arg.lineno))
        skip.add(id(arg))
        if FRENCH_KEY.search(strip_tags(arg.value)) and not ok(arg.lineno):
            warns.append(("marked text in French, the code is written in English: %r" % arg.value[:70], arg.lineno))

    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == "_" and isinstance(node.ctx, ast.Store):
            warns.append(("assignment to _: rename this variable (for example __), _ is the translation", node.lineno))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            if any(a.arg == "_" for a in node.args.args + node.args.kwonlyargs):
                warns.append(("parameter named _: rename it, _ is the translation", node.lineno))
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None
        if isinstance(f, ast.Attribute) and not (isinstance(f.value, ast.Name) and f.value.id in OWNERS):
            continue
        if name == "p_" and len(node.args) >= 2:
            a, b = node.args[0], node.args[1]
            if all(isinstance(x, ast.Constant) and isinstance(x.value, str) for x in (a, b)):
                mark(b)
                keys[-1] = (a.value + CTX + b.value, b.lineno)
                skip.add(id(a))
            elif not ok(node.lineno):
                warns.append(("p_() without literal texts", node.lineno))
            continue
        for pos in CALLS.get(name, ()):
            if pos >= len(node.args):
                continue
            arg = node.args[pos]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                mark(arg)
            elif name == "_" and not ok(node.lineno):
                warns.append(("_() on an expression: only a literal text is translated (mark the line i18n-ok if "
                              "the expression comes from N_())", node.lineno))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip:
            text = strip_tags(node.value)
            if len(text.strip()) > 1 and FRENCH.search(text) and not ok(node.lineno, getattr(node, "end_lineno", None)):
                loose.append((node.value, node.lineno))
    return keys, loose, warns


def problems(key, value):
    """Ce qui ne va pas dans une traduction : placeholders ou balises qui diffèrent."""
    src = key.split(CTX, 1)[-1]
    out = []
    if sorted(PLACEHOLDER.findall(src)) != sorted(PLACEHOLDER.findall(value)):
        out.append("placeholders %s ≠ %s" % (PLACEHOLDER.findall(src), PLACEHOLDER.findall(value)))
    if sorted(TAG.findall(src)) != sorted(TAG.findall(value)):
        out.append("tags %s ≠ %s" % (TAG.findall(src), TAG.findall(value)))
    return out


def check(paths, catalog):
    report = {}
    for path in paths:
        keys, loose, warns = scan(path)
        present = {k for k, _l in keys}
        missing = sorted(k for k in present if not str(catalog.get(k) or "").strip())
        bad = sorted((k, p) for k in present if str(catalog.get(k) or "").strip() for p in problems(k, catalog[k]))
        report[path] = {"keys": keys, "missing": missing, "bad": bad, "loose": loose, "warns": warns}
    return report


def main(argv):
    args = list(argv)
    show, strict, out = "--list" in args, "--strict" in args, None
    code = "fr"
    if "--lang" in args:
        i = args.index("--lang")
        code = args[i + 1]
        del args[i:i + 2]
    if "--missing" in args:
        i = args.index("--missing")
        out = args[i + 1]
        del args[i:i + 2]
    args = [a for a in args if a not in ("--list", "--strict")]
    paths = [a if os.path.isabs(a) else os.path.join(ROOT, a) for a in (args or PROGRAMS)]
    catalog = load_catalog(code)
    report = check(paths, catalog)
    used, failed = set(), False
    for path, r in report.items():
        used.update(k for k, _l in r["keys"])
        print("%-22s %5d marked texts  %4d untranslated  %3d errors  %4d French left%s"
              % (os.path.basename(path), len({k for k, _l in r["keys"]}), len(r["missing"]), len(r["bad"]),
                 len(r["loose"]), ("  %d warnings" % len(r["warns"])) if r["warns"] else ""))
        failed |= bool(r["missing"] or r["bad"] or r["loose"] or r["warns"])
        if show:
            for k in r["missing"]:
                print("  untranslated: %r" % k)
            for k, p in r["bad"]:
                print("  error: %r: %s" % (k, p))
            for t, line in r["loose"]:
                print("  French, line %d: %r" % (line, t[:140]))
            for w, line in r["warns"]:
                print("  warning, line %d: %s" % (line, w))
    if out:
        missing = sorted({k for r in report.values() for k in r["missing"]})
        with open(out, "w", encoding="utf-8") as f:
            json.dump({k: "" for k in missing}, f, ensure_ascii=False, indent=1, sort_keys=True)
        print("%d texts to translate written to %s" % (len(missing), out))
    if not args:
        # « plural\x04X » : le pluriel d'un texte X marqué par N_(), demandé par p_("plural", X) avec X variable.
        unused = sorted(k for k in set(catalog) - used if not (k.startswith("plural" + CTX) and k[7:] in used))
        if unused:
            print("%d translations are no longer used (remove them from locales/%s.json)" % (len(unused), code))
    return 1 if (strict and failed) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
