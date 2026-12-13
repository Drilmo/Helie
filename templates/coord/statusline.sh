#!/usr/bin/env bash
# Barre d'état du coordinateur : garde une copie des données reçues de Claude Code
# (dont rate_limits) dans <COORD_DIR>/usage.json, puis affiche une ligne courte.
dir="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=/dev/null
. "$dir/config.env"
# shellcheck source=/dev/null
. "$dir/i18n.sh" 2>/dev/null || t() { local f="$1"; shift; printf -- "$f\n" "$@"; }
input="$(cat)"
tmp="$COORD_DIR/usage.json.tmp.$$"
if printf '%s\n' "$input" > "$tmp" 2>/dev/null; then
  mv -f "$tmp" "$COORD_DIR/usage.json" 2>/dev/null || rm -f "$tmp"
fi
if command -v jq >/dev/null 2>&1 && nums="$(printf '%s' "$input" | jq -r '"\(.rate_limits.seven_day.used_percentage // "?") " + (if .rate_limits.five_hour.used_percentage != null then "\(.rate_limits.five_hour.used_percentage)" else "" end)' 2>/dev/null)"; then
  read -r week five <<< "$nums"
  if [ -n "${five:-}" ]; then t "coordinator · week: %s%% · 5 h: %s%%" "$week" "$five"; else t "coordinator · week: %s%%" "$week"; fi
else
  t "coordinator"
fi
