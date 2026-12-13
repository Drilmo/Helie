#!/usr/bin/env python3
"""Ajoute des traductions à un catalogue : python3 scripts/i18n_merge.py [--lang fr] fragment.json [autre.json…]

Un fragment est un objet JSON {"English text": "traduction"}. Une traduction vide est ignorée ; une traduction qui
change une entrée existante est signalée, puis appliquée. Le catalogue (locales/<langue>.json) est récrit trié,
une entrée par ligne.
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main(paths, code="fr"):
    catalog = os.path.join(ROOT, "locales", "%s.json" % code)
    try:
        with open(catalog, encoding="utf-8") as f:
            cat = json.load(f)
    except OSError:
        cat = {}
    added = changed = 0
    for path in paths:
        with open(path, encoding="utf-8") as f:
            frag = json.load(f)
        for k, v in frag.items():
            if not isinstance(v, str) or not v.strip():
                continue
            if k in cat and cat[k] != v:
                print("changed: %r\n  before: %r\n  after: %r" % (k, cat[k], v))
                changed += 1
            elif k not in cat:
                added += 1
            cat[k] = v
    os.makedirs(os.path.dirname(catalog), exist_ok=True)
    tmp = catalog + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cat, f, ensure_ascii=False, indent=0, sort_keys=True)
        f.write("\n")
    os.replace(tmp, catalog)
    print("%d added, %d changed, %d in total" % (added, changed, len(cat)))


if __name__ == "__main__":
    args = sys.argv[1:]
    code = "fr"
    if args[:1] == ["--lang"]:
        code, args = args[1], args[2:]
    main(args, code)
