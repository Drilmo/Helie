# Helie's language for shell messages, same rules as i18n.py: HELIE_LANG, then the "lang" file of the front's
# data, then the system's language (helie_system_lang). One catalog: locales/fr.json next to i18n.py ({English: French}).
#   t "English text" [printf arguments...]  prints the text in Helie's language, then a newline.
#   The text is a printf format (%s, %d, %% for a percent sign), on one line, without $, backquote, backslash
#   or straight double quote inside. Cost: nothing in English; in French an awk lookup in $I18N_TSV when it is
#   set (installer, ~3 ms), otherwise one python3 run reading the catalog (~40 ms).
# The front's data folder: HELIE_DATA if given, otherwise the project's own (FRONT_DIR, from coord/config.env) when
# it is not the default one, exported for what is launched from here (sessions, supervisor, Python programs).
# Helie was called Orbite: ORBITE_DATA and ORBITE_LANG are still read when HELIE_DATA and HELIE_LANG are not given.
[ -n "${HELIE_DATA:-}" ] || [ -z "${ORBITE_DATA:-}" ] || export HELIE_DATA="$ORBITE_DATA"
[ -n "${HELIE_LANG:-}" ] || [ -z "${ORBITE_LANG:-}" ] || export HELIE_LANG="$ORBITE_LANG"
[ -n "${HELIE_DATA:-}" ] || [ "${FRONT_DIR:-$HOME/.claude-coord/_front}" = "$HOME/.claude-coord/_front" ] || export HELIE_DATA="$FRONT_DIR"
helie_system_lang() { # fr ou en : la langue du Mac ; hors macOS, la première variable de langue posée
  local code=""
  if [ "$(uname -s)" = "Darwin" ]; then
    code="$(defaults read -g AppleLanguages 2>/dev/null | tr -d ' \n"()' | cut -c1-2 || true)"
  else
    code="${LC_ALL:-${LC_MESSAGES:-${LANGUAGE:-${LANG:-}}}}"
    code="${code%%:*}"  # LANGUAGE est une liste : son premier élément
  fi
  case "$code" in fr*) echo fr ;; *) echo en ;; esac
}
if [ -z "${I18N_LANG:-}" ]; then
  case "${HELIE_LANG:-}" in
    fr|en) I18N_LANG="$HELIE_LANG" ;;
    *) I18N_LANG="$(head -n 1 "${HELIE_DATA:-${FRONT_DIR:-$HOME/.claude-coord/_front}}/lang" 2>/dev/null | tr -d '[:space:]' || true)"
       case "$I18N_LANG" in
         fr|en) ;;
         *) I18N_LANG="$(helie_system_lang)" ;;
       esac ;;
  esac
fi
I18N_CATALOG="${I18N_CATALOG:-$(dirname "${KB_BIN:-$HOME/.claude-coord/_bin/kb}")/locales/fr.json}"
t() {
  local text="$1" found=""
  shift
  if [ "$I18N_LANG" = "fr" ]; then
    if [ -n "${I18N_TSV:-}" ] && [ -s "$I18N_TSV" ]; then
      found="$(I18N_KEY="$text" awk -F '\t' '$1 == ENVIRON["I18N_KEY"] { print $2; exit }' "$I18N_TSV" 2>/dev/null || true)"
    elif [ -f "$I18N_CATALOG" ]; then
      found="$(python3 -I -c 'import json, sys
try:
    v = json.load(open(sys.argv[1], encoding="utf-8")).get(sys.argv[2])
except Exception:
    v = None
if isinstance(v, str) and v.strip():
    sys.stdout.write(v.replace("\\", "\\\\").replace("\n", "\\n"))' "$I18N_CATALOG" "$text" 2>/dev/null || true)"
    fi
  fi
  # shellcheck disable=SC2059
  printf -- "${found:-$text}\n" "$@"
}
