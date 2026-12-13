"""Langue d'Helie : l'anglais, le français ou l'espagnol.

Le code est écrit en anglais, à la manière de gettext : _("Projects") rend « Projets » en français, et le texte
tel quel en anglais (ou tant qu'il n'a pas de traduction). Chaque autre langue a son catalogue dans locales/
(locales/fr.json : {"texte anglais": "traduction"}) ; scripts/i18n_check.py vérifie qu'il n'en manque aucune.

  _(texte)                 le texte dans la langue d'Helie (jamais à l'import : la langue peut changer)
  N_(texte)                marque une constante du module, traduite ensuite à l'usage par _(constante)
  p_(contexte, texte)      pareil, quand un même texte anglais se traduit de deux façons selon l'endroit
  form(n, un, plusieurs)   la forme qui convient au nombre, traduite (sans le nombre)
  thousands, decimal, percent, clock, money, date_text… : nombres et dates à la façon de la langue

La langue : HELIE_LANG (fr, en ou es) s'il est donné ; sinon le fichier « lang » des données du front
(HELIE_DATA/lang, ou ~/.claude-coord/_front/lang), écrit par l'installeur et par le front ; sinon la langue du
Mac (le français s'il est la première langue préférée) ; sinon l'anglais. Le fichier est relu au plus toutes les
dix secondes : un changement fait depuis le front gagne aussi les autres programmes (superviseur, scripts).
Helie s'appelait Orbite : ORBITE_LANG et ORBITE_DATA sont encore lus quand HELIE_LANG et HELIE_DATA manquent.

Sans dépendance hors de la bibliothèque standard.
"""
import datetime
import json
import os
import subprocess
import tempfile
import threading
import time

LANGS = ("en", "fr", "es")
SOURCE = "en"  # la langue du code
NAMES = {"fr": "Français", "en": "English", "es": "Español"}  # i18n-ok
CTX = "\x04"  # sépare le contexte du texte dans une clé du catalogue, comme gettext
HERE = os.path.dirname(os.path.abspath(__file__))

_lock = threading.Lock()
_state = {"lang": None, "checked": 0.0, "mac": None, "forced": None}
_catalogs = {}


def data_dir():
    return os.environ.get("HELIE_DATA") or os.environ.get("ORBITE_DATA") or os.path.expanduser("~/.claude-coord/_front")


def lang_file():
    return os.path.join(data_dir(), "lang")


def _mac_lang():
    """La première langue préférée du Mac, lue une fois ; launchd donne LANG=en_US au front, inutilisable ici."""
    if _state["mac"] is None:
        found = ""
        try:
            out = subprocess.run(["defaults", "read", "-g", "AppleLanguages"], capture_output=True, timeout=5).stdout
            for part in out.decode("utf-8", "replace").replace("(", " ").replace(")", " ").split(","):
                code = part.strip().strip('"').lower()
                if code:
                    found = code[:2]
                    break
        except (OSError, subprocess.SubprocessError):
            pass
        _state["mac"] = found
    return _state["mac"]


def _resolve():
    env = (os.environ.get("HELIE_LANG") or os.environ.get("ORBITE_LANG") or "").strip().lower()
    if env in LANGS:
        return env
    try:
        with open(lang_file(), encoding="utf-8") as f:
            code = f.read().strip().lower()
        if code in LANGS:
            return code
    except OSError:
        pass
    mac = _mac_lang()
    return mac if mac in LANGS else "en"


def lang():
    """« fr », « en » ou « es »."""
    if _state["forced"]:
        return _state["forced"]
    now = time.time()
    if _state["lang"] is None or now - _state["checked"] > 10:
        with _lock:
            _state["lang"], _state["checked"] = _resolve(), now
    return _state["lang"]


def set_lang(code, persist=True):
    """Change la langue de ce programme et, si persist, l'écrit pour tous les autres (fichier « lang »)."""
    code = (code or "").strip().lower()
    if code not in LANGS:
        raise ValueError("langue inconnue : %r" % code)
    if persist:
        path = lang_file()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".lang-")  # un nom à soi : deux envois à la fois ne se gênent pas
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(code + "\n")
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        for name in ("HELIE_LANG", "ORBITE_LANG"):  # la variable passe avant le fichier : elle suit le choix, sinon il ne tiendrait que 10 s
            if os.environ.get(name):
                os.environ[name] = code
    with _lock:
        _state["lang"], _state["checked"] = code, time.time()
    return code


class override(object):
    """Pour les tests : « with i18n.override("en"): … » impose une langue, quoi que disent HELIE_LANG et le fichier."""

    def __init__(self, code):
        if code not in LANGS:
            raise ValueError("langue inconnue : %r" % code)
        self.code, self.before = code, None

    def __enter__(self):
        self.before, _state["forced"] = _state["forced"], self.code
        return self

    def __exit__(self, *exc):
        _state["forced"] = self.before
        return False


def catalog_path(code):
    return os.path.join(HERE, "locales", "%s.json" % code)


def catalog(code):
    """Le catalogue d'une langue : {texte anglais: traduction}, lu une fois."""
    if code not in _catalogs:
        try:
            with open(catalog_path(code), encoding="utf-8") as f:
                _catalogs[code] = json.load(f)
        except (OSError, ValueError):
            _catalogs[code] = {}
    return _catalogs[code]


def _(text):
    """Le texte dans la langue d'Helie (le texte anglais lui-même tant qu'il n'a pas de traduction)."""
    code = lang()
    if code == SOURCE or not text:
        return text
    return catalog(code).get(text) or text


def N_(text):
    """Marque un texte à traduire sans le traduire : pour une constante du module, traduite à l'usage par _(constante).
    (Un _() évalué à l'import figerait la langue du moment.)"""
    return text


def p_(context, text):
    """Comme _, pour un texte dont la traduction dépend de l'endroit (« running » d'une session ou d'une CI)."""
    code = lang()
    if code == SOURCE or not text:
        return text
    cat = catalog(code)
    return cat.get(context + CTX + text) or cat.get(text) or text


def is_en():
    return lang() == "en"


def form(n, one, many, zero_one=False):
    """La forme qui convient au nombre n, traduite ; one et many sont en anglais. En anglais, seul 1 est au singulier
    (« 0 PRs merged ») ; en français, zero_one=True met aussi 0 au singulier (« 0 PR fusionnée »)."""
    if lang() == "fr":
        return _(one) if (n < 2 if zero_one else n == 1) else _(many)  # i18n-ok : marqués à l'appel de form()
    return _(one) if n == 1 else _(many)  # i18n-ok : marqués à l'appel de form()


# --------------------------------------------------------------------------- nombres

def thousands(n):
    """926069 -> « 926 069 » (espace fine insécable) en français, « 926.069 » en espagnol, « 926,069 » en anglais."""
    s = "{:,}".format(int(n))
    if lang() == "en":
        return s
    if lang() == "es":
        return s.replace(",", ".")
    return s.replace(",", " ")


def decimal(x, digits=1):
    """3.25 -> « 3,3 » / « 3.3 »."""
    s = "%.*f" % (digits, x)
    return s if lang() == "en" else s.replace(".", ",")


def percent(value):
    """Un pourcentage déjà arrondi (32) -> « 32 % » / « 32% »."""
    return ("%s%%" if lang() == "en" else "%s %%") % value


def money(x):
    """En dollars : « 120,05 $ » / « $120.05 »."""
    return ("$%.2f" % x) if lang() == "en" else ("%.2f $" % x).replace(".", ",")


def clock(h, m, always_minutes=False):
    """« 9 h 04 », « 9 h » / « 9:04 », « 9:00 »."""
    if lang() != "fr":
        return "%d:%02d" % (h, m)
    return "%d h %02d" % (h, m) if (m or always_minutes) else "%d h" % h


def hours_minutes(h, m):
    """Une durée en heures et minutes : « 1 h 53 » / « 1 h 53 min » (l'anglais dit l'unité des minutes)."""
    return ("%d h %02d" if lang() == "fr" else "%d h %02d min") % (h, m)


def upper_first(text):
    """La première lettre en capitale, le reste intact (str.capitalize met le reste en minuscules : « December »)."""
    return text[:1].upper() + text[1:]


def day_unit():
    """L'abréviation du jour dans une durée : « 6 j » / « 6 d »."""
    return "j" if lang() == "fr" else "d"


DAYS = {"fr": ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"],
        "en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
        "es": ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]}  # i18n-ok : noms espagnols
DAYS_SHORT = {"fr": ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."],
              "en": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
              "es": ["lun.", "mar.", "mié.", "jue.", "vie.", "sáb.", "dom."]}  # i18n-ok : noms espagnols
MONTHS = {"fr": ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",  # i18n-ok
                 "novembre", "décembre"],  # i18n-ok
          "en": ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
                 "November", "December"],
          "es": ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",  # i18n-ok : noms espagnols
                 "noviembre", "diciembre"]}  # i18n-ok : noms espagnols
MONTHS_SHORT = {"fr": ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."],  # i18n-ok
                "en": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
                "es": ["ene.", "feb.", "mar.", "abr.", "may.", "jun.", "jul.", "ago.", "sept.", "oct.", "nov.", "dic."]}  # i18n-ok : noms espagnols


def day_name(weekday, short=False):
    return (DAYS_SHORT if short else DAYS)[lang()][weekday]


def month_name(month, short=False):
    """month : de 1 à 12."""
    return (MONTHS_SHORT if short else MONTHS)[lang()][month - 1]


def date_text(d, weekday=False, year=False, short=False, short_day=None):
    """Une date, à la façon de la langue. d : date, datetime ou horodatage.
    fr : « vendredi 1er décembre 2026 », « 11 déc. » ; en : « Friday, December 1, 2026 », « Dec 11 » ;
    es : « martes 1 de diciembre de 2026 », « 11 dic. ».
    short abrège le mois et le jour ; short_day=False garde le jour en toutes lettres (« samedi 12 déc. »)."""
    if isinstance(d, (int, float)):
        d = datetime.datetime.fromtimestamp(d)
    code = lang()
    month = month_name(d.month, short)
    day = day_name(d.weekday(), short if short_day is None else short_day) if weekday else ""
    if code == "en":
        out = "%s %d" % (month, d.day)
        if year:
            out += ", %d" % d.year
        return ("%s, %s" % (day, out)) if weekday else out
    if code == "es":
        out = "%d de %s" % (d.day, month)
        if year:
            out += " de %d" % d.year
        return ("%s %s" % (day, out)) if weekday else out
    out = "%s %s" % ("1er" if d.day == 1 else d.day, month)
    if year:
        out += " %d" % d.year
    return ("%s %s" % (day, out)) if weekday else out
