"""Registro dei dispositivi: identità stabile basata sul MAC.

- impara IP <-> MAC dai log firewall (src_mac) e dai lease DHCP (con il nome dichiarato dal dispositivo)
- tiene lo storico degli IP di ogni MAC
- accumula il traffico per dispositivo (bucket da 5 minuti) e per app/destinazione (bucket orari)
"""
import os, re, sqlite3, time
from collections import defaultdict
import fleet as F
from i18n import _, tr

DB_PATH = os.environ.get("DEVICES_DB", "/data/devices.db")
BUCKET = 300           # secondi, per l'utilizzo per dispositivo
HOUR = 3600
KEEP_DAYS = int(os.environ.get("DEVICES_KEEP_DAYS", "90"))
MAC_RE = re.compile(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$")

db = sqlite3.connect(DB_PATH, isolation_level=None, check_same_thread=False)
db.executescript("""
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS devices (
  mac TEXT PRIMARY KEY, alias TEXT DEFAULT '', hostname TEXT DEFAULT '', vendor TEXT DEFAULT '',
  first_seen REAL, last_seen REAL, last_ip TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS ip_history (
  mac TEXT, ip TEXT, first_seen REAL, last_seen REAL, PRIMARY KEY (mac, ip));
CREATE TABLE IF NOT EXISTS usage (
  mac TEXT, t INTEGER, up INTEGER DEFAULT 0, down INTEGER DEFAULT 0, conns INTEGER DEFAULT 0,
  denied INTEGER DEFAULT 0, PRIMARY KEY (mac, t));
CREATE TABLE IF NOT EXISTS usage_app (
  mac TEXT, t INTEGER, app TEXT, bytes INTEGER DEFAULT 0, conns INTEGER DEFAULT 0, PRIMARY KEY (mac, t, app));
CREATE TABLE IF NOT EXISTS usage_dest (
  mac TEXT, t INTEGER, dest TEXT, bytes INTEGER DEFAULT 0, conns INTEGER DEFAULT 0, PRIMARY KEY (mac, t, dest));
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
CREATE INDEX IF NOT EXISTS usage_t ON usage (t);
""")
# --- migrazione a più firewall: ogni dispositivo appartiene al firewall che l'ha visto per ultimo ---
if "fw" not in [r[1] for r in db.execute("PRAGMA table_info(devices)")]:
    db.execute("ALTER TABLE devices ADD COLUMN fw TEXT DEFAULT ''")
db.execute("UPDATE devices SET fw=? WHERE fw='' OR fw IS NULL", (F.DEFAULT,))
if "fws" not in [r[1] for r in db.execute("PRAGMA table_info(devices)")]:      # firewall che vedono il dispositivo (rete condivisa)
    db.execute("ALTER TABLE devices ADD COLUMN fws TEXT DEFAULT ''")
db.execute("UPDATE devices SET fws=fw WHERE fws='' OR fws IS NULL")
# --- caccia all'intruso: status '' = da riconoscere, 'known' = conosciuto, 'suspect' = sospetto.
#     Quelli già registrati quando è nata la funzione sono la base di partenza: conosciuti.
if "status" not in [r[1] for r in db.execute("PRAGMA table_info(devices)")]:
    db.execute("ALTER TABLE devices ADD COLUMN status TEXT DEFAULT ''")
    db.execute("UPDATE devices SET status='known'")
db.execute("UPDATE devices SET status='known' WHERE alias<>'' AND status=''")
STATUSES = ("", "known", "suspect")
for _tbl in ("usage", "usage_app", "usage_dest"):     # chiavi senza MAC: "ip:<ip>" -> "ip:<fw>/<ip>"
    db.execute(f"UPDATE OR IGNORE {_tbl} SET mac='ip:' || ? || '/' || substr(mac, 4) WHERE mac LIKE 'ip:%' AND instr(mac, '/')=0", (F.DEFAULT,))
for _k in ("backfilled", "alerts_backfilled"):
    _r = db.execute("SELECT v FROM meta WHERE k=?", (_k,)).fetchone()
    if _r: db.execute("INSERT OR IGNORE INTO meta (k, v) VALUES (?,?)", (f"{_k}:{F.DEFAULT}", _r[0]))

def pkey(fw, ip): return f"ip:{fw}/{ip}"
def pkey_ip(k): return k.split("/", 1)[1] if "/" in k else k[3:]
def pkey_fw(k): return k[3:].split("/", 1)[0] if "/" in k else F.DEFAULT

# ---------------- produttore dal MAC (database OUI di Wireshark, scaricato in fase di build) ----------------
OUI = {}
def _load_oui(path=os.environ.get("OUI_FILE", "/app/manuf")):
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            for line in f:
                if not line or line[0] == "#": continue
                parts = line.rstrip("\n").split("\t")
                if len(parts) < 2: continue
                pfx = parts[0].upper()
                if "/" in pfx: continue          # prefissi più lunghi di 24 bit: non servono qui
                name = parts[2] if len(parts) > 2 and parts[2] else parts[1]
                OUI[pfx[:8]] = name.strip()
    except OSError:
        pass
_load_oui()

def is_random_mac(mac):
    if mac in cfg_vendor_mac: return False          # MAC inventato dal driver, non un MAC casuale di un telefono
    try: return bool(int(mac[0:2], 16) & 0x02)
    except ValueError: return False

def vendor_of(mac):
    if mac in cfg_vendor_mac: return cfg_vendor_mac[mac]
    if is_random_mac(mac): return "MAC privato (casuale)"
    return OUI.get(mac[:8], "")

# ---------------- stato in memoria ----------------
ip_mac = {}                     # (fw, ip) -> (mac, last_seen) per gli eventi senza MAC
on_new = None                   # callback(mac, ip, t, fw) per i dispositivi mai visti (attivata solo dal vivo)
cfg_name_mac = {}               # nomi dalle prenotazioni DHCP statiche lette via API (MAC -> nome)
cfg_name_ip = {}                # nomi degli oggetti host IP letti via API ((fw, IP) -> nome)
cfg_vendor_mac = {}             # tipo di dispositivo dato dal driver quando il MAC lo inventa lui (MAC -> testo)
dev = {}                        # mac -> dict della riga devices (cache)
pend_usage = defaultdict(lambda: [0, 0, 0, 0])
pend_app = defaultdict(lambda: [0, 0])
pend_dest = defaultdict(lambda: [0, 0])
pend_seen = {}                  # (mac, ip) -> (first, last)

db.execute("UPDATE devices SET hostname='' WHERE lower(hostname) IN ('(null)', 'null', 'unknown', '*', 'localhost')")
for r in db.execute("SELECT mac, alias, hostname, vendor, first_seen, last_seen, last_ip, fw, fws, status FROM devices"):
    dev[r[0]] = {"mac": r[0], "alias": r[1], "hostname": r[2], "vendor": r[3], "first_seen": r[4], "last_seen": r[5], "last_ip": r[6], "fw": r[7],
                 "fws": set(filter(None, (r[8] or r[7] or "").split(","))), "status": r[9] or ""}
    if r[6]: ip_mac[(r[7], r[6])] = (r[0], r[5] or 0)

def norm_mac(m):
    m = (m or "").strip().upper().replace("-", ":")
    return m if MAC_RE.match(m) and m not in ("00:00:00:00:00:00", "FF:FF:FF:FF:FF:FF") else ""

def _touch(mac, ip, t, hostname="", fw=None):
    fw = fw or F.DEFAULT
    d = dev.get(mac)
    if d is None:
        d = dev[mac] = {"mac": mac, "alias": "", "hostname": "", "vendor": vendor_of(mac),
                        "first_seen": t, "last_seen": t, "last_ip": ip, "fw": fw, "fws": {fw}, "status": ""}
        db.execute("INSERT OR IGNORE INTO devices (mac, vendor, first_seen, last_seen, last_ip, fw) VALUES (?,?,?,?,?,?)",
                   (mac, d["vendor"], t, t, ip, fw))
        if on_new:
            try: on_new(mac, ip, t, fw)
            except Exception as e: print("on_new error:", e)
    if hostname and hostname != d["hostname"]:
        d["hostname"] = hostname
        db.execute("UPDATE devices SET hostname=? WHERE mac=?", (hostname, mac))
    d["fws"].add(fw)
    if t >= (d["last_seen"] or 0):
        d["last_seen"] = t
        if ip: d["last_ip"] = ip
        d["fw"] = fw
    d["first_seen"] = min(d["first_seen"] or t, t)
    if ip:
        f, l = pend_seen.get((mac, ip), (t, t))
        pend_seen[(mac, ip)] = (min(f, t), max(l, t))
        cur = ip_mac.get((fw, ip))
        if cur is None or t >= cur[1]:
            ip_mac[(fw, ip)] = (mac, t)

def learn(ev, t, fw=None):
    """Impara le associazioni IP/MAC/nome da un evento nel modello comune."""
    comp = ev.get("log_component", "")
    if comp == "DHCP Server":
        mac, ip = norm_mac(ev.get("src_mac")), ev.get("reported_ip") or ""
        if mac and ip:
            hn = (ev.get("reported_host") or "").strip()
            if hn.lower() in ("(null)", "null", "unknown", "*", "localhost"): hn = ""
            _touch(mac, ip, t, hn, fw)
        return
    if ev.get("log_type") != "Firewall": return
    mac, ip = norm_mac(ev.get("src_mac")), ev.get("src_ip") or ""
    # solo il lato sorgente in una zona interna: il MAC visto è quello del dispositivo stesso
    if mac and ip and (ev.get("src_zone_type") or "LAN") not in ("WAN", "VPN"):
        # nome della macchina, se il firewall lo mette nei log di traffico (campo comune src_hostname)
        hn = (ev.get("src_hostname") or "").strip()
        if hn.lower() in ("(null)", "null", "unknown", "*", "localhost"): hn = ""
        _touch(mac, ip, t, hn, fw)

def mac_for(ip, ev=None, host_is_src=True, fw=None):
    if ev is not None and host_is_src:
        m = norm_mac(ev.get("src_mac"))
        if m and ev.get("src_ip") == ip: return m
    cur = ip_mac.get((fw or F.DEFAULT, ip))
    return cur[0] if cur else ""

def account(f, mac, t, is_private=None, fw=None):
    """Accumula traffico di un flusso normalizzato sul dispositivo."""
    if not mac and is_private is not None and not is_private(f["host"]):
        return                      # l'host è un IP pubblico: non è un dispositivo della rete
    key = mac or pkey(fw or F.DEFAULT, f["host"])
    b = int(t) // BUCKET * BUCKET
    u = pend_usage[(key, b)]
    u[0] += f["up"]; u[1] += f["down"]; u[2] += 1 if f["new"] else 0; u[3] += 1 if f["denied"] else 0
    h = int(t) // HOUR * HOUR
    if f["app"] and not f["denied"]:
        a = pend_app[(key, h, f["app"])]; a[0] += f["up"] + f["down"]; a[1] += 1 if f["new"] else 0
    if not f["denied"]:
        d = pend_dest[(key, h, f.get("dest") or f["remote"])]; d[0] += f["up"] + f["down"]; d[1] += 1 if f["new"] else 0

def flush():
    global pend_usage, pend_app, pend_dest, pend_seen
    if not (pend_usage or pend_app or pend_dest or pend_seen): return
    pu, pa, pd, ps = pend_usage, pend_app, pend_dest, pend_seen
    pend_usage = defaultdict(lambda: [0, 0, 0, 0]); pend_app = defaultdict(lambda: [0, 0])
    pend_dest = defaultdict(lambda: [0, 0]); pend_seen = {}
    db.execute("BEGIN")
    db.executemany("""INSERT INTO usage (mac, t, up, down, conns, denied) VALUES (?,?,?,?,?,?)
        ON CONFLICT(mac, t) DO UPDATE SET up=up+excluded.up, down=down+excluded.down,
        conns=conns+excluded.conns, denied=denied+excluded.denied""", [(k[0], k[1], *v) for k, v in pu.items()])
    db.executemany("""INSERT INTO usage_app (mac, t, app, bytes, conns) VALUES (?,?,?,?,?)
        ON CONFLICT(mac, t, app) DO UPDATE SET bytes=bytes+excluded.bytes, conns=conns+excluded.conns""",
        [(*k, *v) for k, v in pa.items()])
    db.executemany("""INSERT INTO usage_dest (mac, t, dest, bytes, conns) VALUES (?,?,?,?,?)
        ON CONFLICT(mac, t, dest) DO UPDATE SET bytes=bytes+excluded.bytes, conns=conns+excluded.conns""",
        [(*k, *v) for k, v in pd.items()])
    db.executemany("""INSERT INTO ip_history (mac, ip, first_seen, last_seen) VALUES (?,?,?,?)
        ON CONFLICT(mac, ip) DO UPDATE SET first_seen=min(first_seen, excluded.first_seen),
        last_seen=max(last_seen, excluded.last_seen)""", [(k[0], k[1], v[0], v[1]) for k, v in ps.items()])
    db.executemany("UPDATE devices SET first_seen=?, last_seen=?, last_ip=?, fw=?, fws=? WHERE mac=?",
        [(d["first_seen"], d["last_seen"], d["last_ip"], d["fw"], ",".join(sorted(d["fws"])), d["mac"]) for d in dev.values()])
    db.execute("COMMIT")

def prune():
    cut = time.time() - KEEP_DAYS * 86400
    for tbl in ("usage", "usage_app", "usage_dest"):
        db.execute(f"DELETE FROM {tbl} WHERE t < ?", (cut,))

# ---------------- nomi e lettura ----------------
def display_name(mac, ip="", rdns="", fw=None):
    d = dev.get(mac)
    if d:
        if d["alias"]: return d["alias"]
        if mac in cfg_name_mac: return cfg_name_mac[mac]
        if d["hostname"]: return d["hostname"]
        if (d["fw"], d["last_ip"]) in cfg_name_ip: return cfg_name_ip[(d["fw"], d["last_ip"])]
        fw = fw or d["fw"]
    if (fw or F.DEFAULT, ip) in cfg_name_ip: return cfg_name_ip[(fw or F.DEFAULT, ip)]
    if rdns: return rdns
    if d:
        v = d["vendor"] or _("Dispositivo")
        short = _("Privato") if v.startswith("MAC privato") else re.split(r"[ ,.]", v)[0]
        return f"{short} ·{mac[-5:]}"
    return ip

def name_for_ip(ip, rdns="", fw=None):
    m = mac_for(ip, fw=fw)
    return display_name(m, ip, rdns, fw) if m else (cfg_name_ip.get((fw or F.DEFAULT, ip)) or rdns or "")

def set_alias(mac, alias):
    mac = norm_mac(mac)
    if mac not in dev: return False
    alias = alias.strip()[:64]
    dev[mac]["alias"] = alias
    db.execute("UPDATE devices SET alias=? WHERE mac=?", (alias, mac))
    if alias and not dev[mac]["status"]: set_status(mac, "known")     # chi gli dà un nome lo conosce
    return True

def set_status(mac, status):
    mac = norm_mac(mac)
    if mac not in dev or status not in STATUSES: return False
    dev[mac]["status"] = status
    db.execute("UPDATE devices SET status=? WHERE mac=?", (status, mac))
    return True

def pending(fws=None):
    """Dispositivi da riconoscere (mai classificati), i più recenti prima."""
    fws = {fws} if isinstance(fws, str) else set(fws or [])
    return sorted((d for d in dev.values() if not d["status"] and (not fws or d["fws"] & fws)), key=lambda d: -(d["first_seen"] or 0))

def get_meta(k):
    r = db.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
    return r[0] if r else None

def set_meta(k, v):
    db.execute("INSERT INTO meta (k, v) VALUES (?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, str(v)))

def list_devices(since, fw=None):
    fws = {fw} if isinstance(fw, str) else set(fw or [])
    flush()
    use = {r[0]: r[1:] for r in db.execute(
        "SELECT mac, SUM(up), SUM(down), SUM(conns), SUM(denied) FROM usage WHERE t >= ? GROUP BY mac", (since,))}
    ips = defaultdict(list)
    for mac, ip, f, l in db.execute("SELECT mac, ip, first_seen, last_seen FROM ip_history ORDER BY last_seen DESC"):
        ips[mac].append({"ip": ip, "first": f, "last": l})
    out = []
    for mac, d in dev.items():
        if fws and not (d["fws"] & fws): continue
        u = use.get(mac, (0, 0, 0, 0))
        out.append({"mac": mac, "name": display_name(mac), "alias": d["alias"], "hostname": d["hostname"] or cfg_name_mac.get(mac, ""),
                    "vendor": tr(d["vendor"]), "random": is_random_mac(mac), "ip": d["last_ip"], "fw": d["fw"], "fws": sorted(d["fws"]), "status": d["status"],
                    "ips": ips.get(mac, []), "first_seen": d["first_seen"], "last_seen": d["last_seen"],
                    "up": u[0] or 0, "down": u[1] or 0, "conns": u[2] or 0, "denied": u[3] or 0})
    for key, u in use.items():          # traffico senza MAC noto (es. host dietro un altro router)
        if key.startswith("ip:") and (not fws or pkey_fw(key) in fws):
            out.append({"mac": key, "name": pkey_ip(key), "alias": "", "hostname": "", "vendor": "", "random": False,
                        "ip": pkey_ip(key), "fw": pkey_fw(key), "fws": [pkey_fw(key)], "ips": [], "first_seen": None, "last_seen": None,
                        "up": u[0] or 0, "down": u[1] or 0, "conns": u[2] or 0, "denied": u[3] or 0})
    return out

def device_detail(mac, since, step):
    flush()
    step = max(BUCKET, step // BUCKET * BUCKET)
    series = [list(r) for r in db.execute(
        f"SELECT (t / {step}) * {step} AS b, SUM(down), SUM(up), SUM(conns), SUM(denied) FROM usage WHERE mac=? AND t >= ? GROUP BY b ORDER BY b",
        (mac, since))]
    apps = [{"k": r[0], "v": r[1], "c": r[2]} for r in db.execute(
        "SELECT app, SUM(bytes) s, SUM(conns) FROM usage_app WHERE mac=? AND t >= ? GROUP BY app ORDER BY s DESC LIMIT 10", (mac, since))]
    dests = [{"k": r[0], "v": r[1], "c": r[2]} for r in db.execute(
        "SELECT dest, SUM(bytes) s, SUM(conns) FROM usage_dest WHERE mac=? AND t >= ? GROUP BY dest ORDER BY s DESC LIMIT 12", (mac, since))]
    ips = [{"ip": r[0], "first": r[1], "last": r[2]} for r in db.execute(
        "SELECT ip, first_seen, last_seen FROM ip_history WHERE mac=? ORDER BY last_seen DESC", (mac,))]
    d = dev.get(mac, {})
    pseudo = mac.startswith("ip:")
    return {"mac": mac, "name": display_name(mac, pkey_ip(mac), fw=pkey_fw(mac)) if pseudo else display_name(mac), "alias": d.get("alias", ""),
            "status": d.get("status", "known" if pseudo else ""), "fws": sorted(d.get("fws", [])),
            "fw": pkey_fw(mac) if pseudo else d.get("fw", ""),
            "hostname": d.get("hostname", ""), "vendor": tr(d.get("vendor", "")), "random": is_random_mac(mac) if not mac.startswith("ip:") else False,
            "first_seen": d.get("first_seen"), "last_seen": d.get("last_seen"), "ip": pkey_ip(mac) if pseudo else d.get("last_ip", ""),
            "step": step, "series": series, "apps": apps, "dests": dests, "ips": ips}

def top_devices(since, n=10, fw=None):
    flush()
    rows = db.execute("SELECT mac, SUM(down) s FROM usage WHERE t >= ? GROUP BY mac ORDER BY s DESC", (since,)).fetchall()
    if fw:
        fset = {fw} if isinstance(fw, str) else set(fw)
        rows = [r for r in rows if (pkey_fw(r[0]) in fset if r[0].startswith("ip:") else bool(fset & dev.get(r[0], {}).get("fws", set())))]
    out = []
    for m, s in rows[:n]:
        pseudo = m.startswith("ip:")
        ip = pkey_ip(m) if pseudo else dev.get(m, {}).get("last_ip", "")
        nm = display_name(m, ip, fw=fw) if not pseudo else (name_for_ip(ip, fw=fw) or ip)
        out.append({"k": nm, "ip": ip if ip != nm else "", "mac": m, "v": s or 0})
    return out

# ---------------- import della tabella lease copiata dalla console del firewall ----------------
LEASE_IP = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")
LEASE_MAC = re.compile(r"^[0-9A-Fa-f]{2}([:-][0-9A-Fa-f]{2}){5}$")
LEASE_DATE = re.compile(r"^\w{3} (\d{2} \w{3} \d{2}:\d{2}:\d{2} \d{4})$")

def _lease_time(s):
    m = LEASE_DATE.match(s)
    if not m: return None
    try: return time.mktime(time.strptime(m.group(1), "%d %b %H:%M:%S %Y"))
    except ValueError: return None

def import_leases(text, fw=None):
    """Accetta il testo della pagina 'DHCP leases' (un campo per riga, o separato da tab):
    IP, inizio, fine, MAC, nome host, tipo. Restituisce quanti lease ha letto e quanti nomi ha impostato."""
    toks = [t.strip() for line in text.splitlines() for t in line.split("\t")]
    toks = [t for t in toks if t]
    read, named, new = 0, 0, 0
    i = 0
    while i < len(toks):
        if not LEASE_IP.match(toks[i]): i += 1; continue
        ip = toks[i]; j = i + 1; start = None; mac = ""; host = ""
        while j < len(toks) and j <= i + 6 and not LEASE_IP.match(toks[j]):
            t = toks[j]
            if LEASE_MAC.match(t): mac = norm_mac(t); host = toks[j + 1] if j + 1 < len(toks) else ""; break
            if start is None: start = _lease_time(t)
            j += 1
        if mac:
            if host in ("-", "Dynamic", "Static", "Reserved") or LEASE_IP.match(host): host = ""
            if host.lower() in ("(null)", "null", "unknown", "*", "localhost"): host = ""
            if mac not in dev: new += 1
            _touch(mac, ip, start or time.time(), host, fw)
            read += 1; named += 1 if host else 0
        i = j + 1
    flush()
    return {"leases": read, "named": named, "new_devices": new}
