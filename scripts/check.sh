#!/usr/bin/env bash
set -euo pipefail

PY="${1:-python3}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

check() {
    local name="$1"
    local cmd="$2"
    echo "Checking $name..."
    if eval "$cmd"; then
        echo "  OK"
    else
        echo "  FAILED"
        echo
        echo "The check '$name' failed."
        exit 1
    fi
}

check "mirror"          "$PY $SCRIPT_DIR/mirror.py check ."
check "i18n"            "$PY $SCRIPT_DIR/i18n_check.py --strict"
check "unit tests"      "$PY -m unittest discover -s $PROJECT_DIR/tests"
check "shell syntax"    "for f in install-coordinator.sh front.sh i18n.sh; do bash -n \"$f\"; done"