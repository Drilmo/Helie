#!/usr/bin/env bash
# Carte du code avec graphify : structure, appels et dépendances de chaque dépôt.
# Construite à partir du code seulement (analyse syntaxique), donc sans LLM et sans tokens.
# Usage : coord/graph.sh update   (re)construit le graphe de chaque dépôt
#         coord/graph.sh list     affiche le fichier de graphe de chaque dépôt
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
# shellcheck source=/dev/null
source coord/config.env
GRAPH_DIR="$COORD_DIR/graph"
mkdir -p "$GRAPH_DIR"

graph_file() { # nom du fichier de graphe pour un dépôt
  if [ "$1" = "." ]; then echo "$GRAPH_DIR/main.json"; else echo "$GRAPH_DIR/$1.json"; fi
}

case "${1:-list}" in
  update)
    if ! command -v graphify >/dev/null 2>&1; then
      echo "graphify not found: the code map is not built." >&2
      exit 1
    fi
    # Une seule mise à jour à la fois : si la précédente tourne encore, celle-ci laisse la place.
    LOCK="$GRAPH_DIR/.update.pid"
    if [ -f "$LOCK" ] && kill -0 "$(cat "$LOCK" 2>/dev/null)" 2>/dev/null; then
      exit 0
    fi
    echo $$ > "$LOCK"
    trap 'rm -f "$LOCK"' EXIT
    coord/list-repos.sh | while IFS= read -r repo; do
      dir="$ROOT/$repo"
      out="$(graph_file "$repo")"
      # Rien n'a bougé dans ce dépôt depuis sa dernière carte (même commit, mêmes modifications en cours) : on la garde.
      sig=""
      if (cd "$dir" && git rev-parse HEAD >/dev/null 2>&1); then
        sig="$(cd "$dir" && { git rev-parse HEAD; git status --porcelain; git diff HEAD; } 2>/dev/null | cksum | tr -d ' ')" || sig=""
      fi
      if [ -n "$sig" ] && [ -f "$out" ] && [ "$(cat "$out.sig" 2>/dev/null || true)" = "$sig" ]; then
        continue
      fi
      # graphify écrit dans <dépôt>/graphify-out : on l'ignore localement, sans toucher au .gitignore
      excl="$(cd "$dir" && git rev-parse --git-path info/exclude 2>/dev/null || true)"
      if [ -n "$excl" ]; then
        case "$excl" in /*) ;; *) excl="$dir/$excl" ;; esac
        mkdir -p "$(dirname "$excl")"
        if ! grep -qx 'graphify-out/' "$excl" 2>/dev/null; then echo 'graphify-out/' >> "$excl"; fi
      fi
      if (cd "$dir" && graphify update . >/dev/null 2>&1) && [ -f "$dir/graphify-out/graph.json" ]; then
        cp "$dir/graphify-out/graph.json" "$out"
        if [ -n "$sig" ]; then echo "$sig" > "$out.sig"; fi
        echo "graph up to date: $repo"
      else
        echo "graph failed: $repo" >&2
      fi
    done
    ;;
  list)
    coord/list-repos.sh | while IFS= read -r repo; do
      f="$(graph_file "$repo")"
      if [ -f "$f" ]; then echo "$repo: $f"; else echo "$repo: not built yet (coord/graph.sh update)"; fi
    done
    ;;
  *)
    echo "usage: coord/graph.sh update | list" >&2
    exit 1
    ;;
esac
