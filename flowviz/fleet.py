"""Elenco dei firewall gestiti dalla dashboard (file firewalls.json).

Ogni firewall:
  id        identificativo breve (lettere, numeri, - e _)
  name      nome mostrato
  tenant    gruppo/cliente a cui appartiene (facoltativo)
  host      IP o nome dell'interfaccia di gestione (da qui si leggono le metriche)
  syslog_from   IP da cui arrivano i syslog (default: host)
  serial    numero di serie (device_serial_id nei log), facoltativo: utile se i log arrivano da un IP diverso
  wan_if    interfacce WAN; per firewallo separate da spazi (es. "ppp0 ens19"). Default dal driver (DEFAULT_WAN_IF)
  api_user_env / api_pass_env   nomi delle variabili d'ambiente (.env) con le credenziali API in sola lettura (driver con API)
  api_token_env nome della variabile d'ambiente (.env) con un token API in sola lettura (driver che usano un token)
  embed_key_env nome della variabile d'ambiente (.env) con la chiave condivisa con un'applicazione che mostra la pagina
                di questo firewall in una sua cornice (/embed, vedi docs/INSTALL-blueview.md); almeno 32 caratteri
  altri campi   restano disponibili al driver in fw["raw"] (es. porta o vdom dell'API)
  snmp_auth autenticazione SNMP (driver con SNMP)
  type      driver: nome del file in drivers/ (default "firewallo")
  silent_min    minuti senza log o metriche prima dell'allarme "firewall muto" (default FW_SILENT_MIN = 15; 0 = mai)
  demo      profilo di firewall dimostrativo (solo se il driver indicato in type ha una demo; senza type: la prima)
"""
import json, os, re, time
import drivers

PATH = os.environ.get("FIREWALLS_FILE", "/config/firewalls.json")
SD_DIR = os.environ.get("PROM_SD_DIR", "/prom-sd")
DEMOS = drivers.demos()          # driver che offrono firewall dimostrativi (dati simulati): tipo -> modulo


def demo_type(r):
    """Driver di un firewall dimostrativo: quello indicato in type, altrimenti quello la cui demo ha il profilo."""
    t = str(r.get("type") or "").strip().lower()
    if t: return t if t in DEMOS else None
    prof = r.get("demo") if isinstance(r.get("demo"), str) else ""
    return next((n for n, d in DEMOS.items() if prof in getattr(d, "PROFILES", {})), next(iter(DEMOS), None))

DEFAULT_TYPE = "firewallo"
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")

FWS = []          # lista di dict nell'ordine del file
BY_ID = {}
_by_sender, _by_serial = {}, {}
unknown = {}      # sender -> {"first": t, "last": t, "serial": ...}  log da firewall non configurati

def _embed_key(fid, env):
    k = os.environ.get(env or "", "")
    if k and len(k) < 32:
        print("chiave della cornice troppo corta (servono almeno 32 caratteri), ignorata:", fid); return ""
    return k

def read_raw():
    """Il contenuto di firewalls.json com'è (con i nomi delle variabili *_env), per la pagina Gestione."""
    with open(PATH) as f:
        raw = json.load(f)
    return raw.get("firewalls", []) if isinstance(raw, dict) else raw

def writable():
    return os.access(PATH, os.W_OK)

BACKUP_DIR = os.environ.get("BACKUP_DIR", "/data/backup")

def save_raw(lst):
    """Riscrive firewalls.json (pagina Gestione), dopo una copia di sicurezza in BACKUP_DIR (tenute le ultime 30).
    Scrive sul posto: il file è montato da solo nel container, non si può sostituire con un rename."""
    with open(PATH) as f:
        prima = f.read()
    try:
        old = json.loads(prima)
    except ValueError:
        old = None
    data = {**old, "firewalls": lst} if isinstance(old, dict) else {"firewalls": lst}
    testo = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    try:
        os.makedirs(BACKUP_DIR, exist_ok=True)
        with open(os.path.join(BACKUP_DIR, time.strftime("firewalls-%Y%m%d-%H%M%S.json")), "w") as b:
            b.write(prima)
        vecchie = sorted(n for n in os.listdir(BACKUP_DIR) if n.startswith("firewalls-") and n.endswith(".json"))
        for n in vecchie[:-30]:
            os.remove(os.path.join(BACKUP_DIR, n))
    except OSError as e:
        print("copia di sicurezza di firewalls.json non riuscita:", e)
    with open(PATH, "r+") as f:
        f.seek(0); f.write(testo); f.truncate()

def reload():
    """Rilegge firewalls.json senza riavviare flowviz; i mittenti ora conosciuti spariscono da quelli in attesa."""
    _load()
    for s in list(unknown):
        if s in _by_sender or unknown[s].get("serial") in _by_serial: unknown.pop(s, None)

def _load():
    global FWS
    try:
        raw = read_raw()
    except (OSError, ValueError) as e:
        print("firewalls.json non leggibile, nessun firewall configurato:", e)
        raw = []
    out = []
    for r in raw:
        fid = str(r.get("id", "")).strip()
        if not ID_RE.match(fid) or fid in {f["id"] for f in out}:
            print("firewall ignorato, id non valido o doppio:", fid); continue
        host = str(r.get("host", "")).strip()
        demo = bool(r.get("demo"))
        if demo and not demo_type(r):
            print("firewall dimostrativo ignorato, demo non installata:", fid, r.get("type") or ""); continue
        senders = [f"demo-{fid}"] if demo else (r.get("syslog_from") or ([host] if host else []))
        if isinstance(senders, str): senders = [senders]
        serials = r.get("serial") or []
        if isinstance(serials, str): serials = [serials]
        if demo: serials = [f"DEMO-{fid}"]         # i log simulati portano device_serial_id "DEMO-<id>" (anche nell'etichetta fwkey di Loki)
        typ = demo_type(r) if demo else str(r.get("type") or DEFAULT_TYPE).strip().lower()
        wan_if = r.get("wan_if") or getattr(drivers.AVAILABLE.get(typ), "DEFAULT_WAN_IF", "")
        out.append({
            "id": fid, "type": typ, "wan_ifs": wan_if.split(), "demo": demo, "demo_profile": r.get("demo") if isinstance(r.get("demo"), str) else "", "name": r.get("name") or fid, "tenant": r.get("tenant") or "", "site": r.get("site") or r.get("name") or fid, "host": host,
            "senders": [s.strip() for s in senders if s.strip()], "serials": [s.strip() for s in serials if s.strip()],
            "wan_if": wan_if, "snmp_auth": r.get("snmp_auth") or "",
            "metrics_port": r.get("metrics_port"),   # porta di node_exporter se non è la standard (es. simulatore)
            "silent_min": r.get("silent_min"),       # allarme "firewall muto" (None = default)
            "city": r.get("city") or "",          # per il globo degli attacchi (facoltativo)
            "lat": r.get("lat"), "lon": r.get("lon"),   # coordinate precise della sede (facoltative, prevalgono su city)
            "api_user": os.environ.get(r.get("api_user_env") or "", ""), "api_pass": os.environ.get(r.get("api_pass_env") or "", ""),
            "api_token": os.environ.get(r.get("api_token_env") or "", ""),
            "embed_key": _embed_key(fid, r.get("embed_key_env")),
            "raw": {k: v for k, v in r.items() if not k.endswith("_env")},   # campi propri del driver (mai le credenziali)
        })
    FWS = out
    BY_ID.clear(); BY_ID.update({f["id"]: f for f in FWS})
    _by_sender.clear(); _by_serial.clear()
    for f in FWS:
        for s in f["senders"]: _by_sender[s] = f["id"]
        for s in f["serials"]: _by_serial[s] = f["id"]

_load()
DEFAULT = FWS[0]["id"] if FWS else "fw1"

def get(fid):
    return BY_ID.get(fid) or (BY_ID.get(DEFAULT) if FWS else None)

def fw_of(ev, t=0):
    """A quale firewall appartiene un log (per numero di serie o per IP del mittente)."""
    s = ev.get("device_serial_id")
    if s and s in _by_serial: return _by_serial[s]
    snd = ev.get("sender", "")
    if snd in _by_sender: return _by_sender[snd]
    u = unknown.setdefault(snd or "?", {"first": t, "last": t, "serial": s or "", "name": ev.get("device_name", ""), "model": ev.get("device_model", ""),
                                        "vendor": ev.get("vendor", ""), "n": 0})
    u["n"] = u.get("n", 0) + 1
    u["last"] = max(u["last"], t)
    return None

def log_filter(fw):
    """Filtro di riga LogQL che tiene solo i log di questo firewall (vale anche per i log già salvati)."""
    vals = [re.escape(v) for v in fw["senders"] + fw["serials"]] or ["^$"]
    return '|~ `"(sender|device_serial_id)":"(' + "|".join(vals) + ')"`'

def sel(fw, extra=""):
    """Selettore LogQL dei log di questo firewall. L'etichetta fwkey (seriale, o IP del mittente) fa saltare a Loki
    gli stream degli altri firewall; i log salvati prima che esistesse non ce l'hanno e li tiene il filtro di riga."""
    vals = [re.escape(v) for v in fw["serials"] + fw["senders"]]
    lab = (', fwkey=~`(' + "|".join(vals) + ')?`') if vals else ""
    return '{job="' + fw["type"] + '"' + extra + lab + '} ' + log_filter(fw)

def write_prom_targets():
    """File di target per Prometheus (file_sd), uno per tipo di raccolta (es. node.json = node_exporter).
    Ogni driver dichiara il suo file in PROM_FILE, così viene riscritto (anche vuoto) a ogni avvio."""
    files = {getattr(d, "PROM_FILE"): [] for d in drivers.AVAILABLE.values() if hasattr(d, "PROM_FILE")}
    for f in FWS:
        d = drivers.AVAILABLE.get(f["type"])
        if not f["host"] or f["demo"] or d is None or not hasattr(d, "prom_target"): continue
        name, entry = d.prom_target(f)
        files.setdefault(name, []).append(entry)
    base = SD_DIR
    for name, data in files.items():
        try:
            os.makedirs(base, exist_ok=True)
            path = os.path.join(base, name); tmp = path + ".tmp"
            with open(tmp, "w") as fh: json.dump(data, fh, indent=1)
            os.replace(tmp, path)
        except OSError as e:
            print("impossibile scrivere i target di Prometheus:", e)

def has_api(f):
    """Il firewall ha credenziali per leggere la configurazione (o è una demo, che ha la sua simulata)."""
    return bool(f["api_user"] and f["api_pass"]) or bool(f["api_token"]) or f["demo"]

def public():
    return [{"id": f["id"], "name": f["name"], "tenant": f["tenant"], "site": f["site"], "host": f["host"], "wan_if": f["wan_if"],
             "api": has_api(f), "demo": f["demo"],
             "type": f["type"], "caps": drivers.caps(f["type"])} for f in FWS]
