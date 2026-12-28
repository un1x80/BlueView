"""Applicazioni collegate: chiavi della cornice create da BlueView con un abbinamento (/pair), senza modificare file a mano.

Un'applicazione (es. l'interfaccia web di un firewall) manda l'admin su /pair?v=1&app=&origin=&back=&state=[&host=&name=];
l'admin sceglie il firewall e consente; BlueView crea una chiave casuale, la salva qui (file 600 nel volume /data),
ammette quell'origine per la cornice e rimanda il browser a back#v=1&state=..&id=..&key=.. (il frammento non arriva
ai server e non finisce nei log). Vale subito, senza riavvio. Le chiavi di .env (embed_key_env) restano valide.
"""
import json, os, re, secrets, time
from urllib.parse import urlsplit

PATH = os.environ.get("PAIR_FILE", "/data/pairings.json")
STATE_RE = re.compile(r"^[A-Za-z0-9_-]{16,128}$")
APP_RE = re.compile(r"^[^\x00-\x1f<>\"\\]{1,40}$")
LOCAL = {"127.0.0.1", "localhost", "::1"}

_pairs = []


def _load():
    global _pairs
    try:
        with open(PATH) as f:
            data = json.load(f)
        _pairs = [p for p in data.get("pairs", []) if isinstance(p, dict) and p.get("fw") and p.get("key") and p.get("origin")]
    except FileNotFoundError:
        _pairs = []
    except (OSError, ValueError) as e:
        print("applicazioni collegate non leggibili:", e)
        _pairs = []


def _save():
    tmp = PATH + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"pairs": _pairs}, f, indent=1)
    os.chmod(tmp, 0o600)
    os.replace(tmp, PATH)


def origin_of(url):
    """schema://host[:porta] di un indirizzo http(s) senza utente e password, oppure None."""
    try:
        u = urlsplit(url)
    except ValueError:
        return None
    if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password or "@" in u.netloc:
        return None
    try:
        port = u.port
    except ValueError:
        return None
    host = f"[{u.hostname}]" if ":" in u.hostname else u.hostname
    return f"{u.scheme}://{host}" + (f":{port}" if port else "")


def check(q, fws):
    """Controlla una richiesta di abbinamento. Restituisce (dati, errori). Niente redirect se ci sono errori."""
    err = []
    if q.get("v") != "1":
        err.append("versione del protocollo non supportata")
    app = (q.get("app") or "").strip()
    if not APP_RE.match(app):
        err.append("nome dell'applicazione mancante o non valido")
    origin = (q.get("origin") or "").strip()
    if origin_of(origin) != origin.rstrip("/") or urlsplit(origin).path not in ("", "/"):
        err.append("origine non valida")
    origin = origin.rstrip("/")
    back = (q.get("back") or "").strip()
    if not back or origin_of(back) != origin or "#" in back:
        err.append("indirizzo di ritorno non valido (deve essere della stessa origine)")
    state = q.get("state") or ""
    if not STATE_RE.match(state):
        err.append("parametro state non valido")
    host, name = (q.get("host") or "").strip()[:253], (q.get("name") or "").strip()[:60]
    match = [f["id"] for f in fws if host and (host == f["host"] or host in f["senders"])]
    plain = origin.startswith("http://") and urlsplit(origin).hostname not in LOCAL
    return {"app": app, "origin": origin, "back": back, "state": state, "host": host, "name": name,
            "match": match[0] if len(match) == 1 else "", "plain_http": plain}, err


def add(fid, origin, app, by=""):
    """Nuova chiave per (firewall, origine): sostituisce quella della stessa coppia, non tocca le altre."""
    global _pairs
    key = secrets.token_urlsafe(32)
    _pairs = [p for p in _pairs if not (p["fw"] == fid and p["origin"] == origin)]
    _pairs.append({"fw": fid, "origin": origin, "app": app, "key": key, "created": int(time.time()), "by": by})
    _save()
    return key


def remove(fid, origin):
    global _pairs
    n = len(_pairs)
    _pairs = [p for p in _pairs if not (p["fw"] == fid and p["origin"] == origin)]
    if len(_pairs) != n:
        _save()
    return len(_pairs) != n


def remove_fw(fid):
    """Firewall tolto da BlueView: anche i suoi collegamenti."""
    for p in [p for p in _pairs if p["fw"] == fid]:
        remove(fid, p["origin"])


def keys_for(fid):
    return [p["key"] for p in _pairs if p["fw"] == fid]


def origins_for(fid):
    return [p["origin"] for p in _pairs if p["fw"] == fid]


def all_origins():
    return sorted({p["origin"] for p in _pairs})


def public():
    """Per la pagina Gestione: mai le chiavi."""
    return [{k: p.get(k) for k in ("fw", "origin", "app", "created", "by")} for p in _pairs]


def redirect(back, state, **values):
    from urllib.parse import urlencode
    return back + "#" + urlencode({"v": "1", "state": state, **values})


_load()
