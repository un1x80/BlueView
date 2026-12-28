"""Lingue dell'interfaccia. Il codice è scritto in italiano; le altre lingue si traducono con i dizionari
lang/<lingua>.json (più eventuali lang/<lingua>-<driver>.json dei driver), chiave = testo italiano, anche con {segnaposto}.

Lingua di una richiesta: cookie bv_lang (scelto da chi usa la pagina), altrimenti BLUEVIEW_LANG dell'installazione.
- _(testo, **valori): traduce un testo scritto nel codice (con i segnaposto riempiti);
- tr(testo): traduce un testo già composto in italiano e salvato (es. titolo di un allarme nel database),
  riconoscendo le frasi con segnaposto e traducendo anche i valori al loro interno."""
import contextvars
import functools
import glob
import json
import os
import re

LANGS = {"it": "Italiano", "en": "English"}
LOCALE = {"it": "it-IT", "en": "en-GB"}
DEFAULT = (os.environ.get("BLUEVIEW_LANG") or "it").strip().lower()[:2]
if DEFAULT not in LANGS: DEFAULT = "it"
COOKIE = "bv_lang"
DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lang")

DICT = {}            # lingua -> {italiano: traduzione}


def load(files):
    """Aggiunge dizionari: il nome del file dice la lingua (en.json, en-<driver>.json)."""
    for f in files:
        lg = os.path.basename(f).split(".")[0].split("-")[0]
        try:
            with open(f, encoding="utf-8") as fh: DICT.setdefault(lg, {}).update(json.load(fh))
        except Exception as e: print("dizionario non leggibile:", f, e)
    _TEMPLATES.clear(); _tr.cache_clear()



_PH = re.compile(r"\{(\w+)\}")
_TEMPLATES = {}      # lingua -> [(regex della frase italiana, chiave)], le più specifiche prima


def _templates(lang):
    if lang not in _TEMPLATES:
        out = []
        for k in DICT.get(lang, {}):
            if not _PH.search(k) or not _PH.sub("", k).strip(): continue      # "{proto} {ports}": troppo generica al contrario
            parts, last, names = [], 0, set()
            for m in _PH.finditer(k):
                parts.append(re.escape(k[last:m.start()]))
                parts.append("(?P<%s>(?:(?! · ).)+?)" % m[1] if m[1] not in names else "(?P=%s)" % m[1]); names.add(m[1])
                last = m.end()
            parts.append(re.escape(k[last:]))
            out.append((re.compile("".join(parts), re.S), k, len(_PH.sub("", k))))
        out.sort(key=lambda x: -x[2])                       # più testo fisso = più specifica
        _TEMPLATES[lang] = [(rx, k) for rx, k, _ in out]
    return _TEMPLATES[lang]


lang_var = contextvars.ContextVar("lang", default=DEFAULT)


def lang():
    return lang_var.get()


def pick(value):
    """Lingua valida da un valore (cookie, parametro), altrimenti quella dell'installazione."""
    v = (value or "").strip().lower()[:2]
    return v if v in LANGS else DEFAULT


def fill(text, values):
    return _PH.sub(lambda m: str(values[m[1]]) if m[1] in values else m[0], text)


def _(text, **values):
    lg = lang_var.get()
    if lg != "it": text = DICT.get(lg, {}).get(text, text)
    return fill(text, values) if values else text


def N_(text):
    """Segna un testo da tradurre scritto in una tabella (si traduce poi con _ quando lo si usa)."""
    return text


def tr(text):
    """Traduce un testo italiano già composto (vedi sopra). Restituisce il testo com'è se non lo riconosce."""
    lg = lang_var.get()
    if lg == "it" or not text or not isinstance(text, str): return text
    return _tr(lg, text)


@functools.lru_cache(maxsize=20000)
def _tr(lg, text):
    d = DICT.get(lg, {})
    if text in d: return d[text]
    if " · " in text: return " · ".join(_tr(lg, p) for p in text.split(" · "))    # dettagli composti da più parti
    for rx, k in _templates(lg):
        m = rx.fullmatch(text)
        if m: return fill(d[k], {n: _tr(lg, v) for n, v in m.groupdict().items()})
    if ", " in text: return ", ".join(_tr(lg, p) for p in text.split(", "))       # elenchi
    return text


load(sorted(glob.glob(os.path.join(DIR, "*.json"))))      # dizionari di serie (quelli dei driver: load() dall'app)


def page_script(lg):
    """<script> con lingua e dizionario per la pagina (solo le voci che servono: tutto il dizionario della lingua)."""
    data = {"lang": lg, "locale": LOCALE.get(lg, "it-IT"), "langs": LANGS, "dict": DICT.get(lg, {}) if lg != "it" else {}}
    return "<script>window.I18N=" + json.dumps(data, ensure_ascii=False).replace("</", "<\\/") + ";</script>"
