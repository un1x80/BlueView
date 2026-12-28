"""Rilevamento di connessioni sospette o pericolose.

Regole semplici e spiegabili, applicate a ogni log nel modello comune:
- liste pubbliche di IP malevoli (scaricate e confrontate in locale: nessun dato esce dalla rete)
- comportamenti: porte rischiose, esposizione verso l'esterno, scansioni, grandi invii, molti blocchi
- in più i controlli propri di ogni driver (inspect del driver), per i firewall che danno verdetti loro
"""
import asyncio, bisect, ipaddress, os, re, time
from collections import defaultdict, deque

import devices as D
import drivers as DRV
import fleet as F
from i18n import _, tr

db = D.db
db.executescript("""
CREATE TABLE IF NOT EXISTS alerts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, severity INTEGER, dkey TEXT,
  first_t REAL, last_t REAL, count INTEGER DEFAULT 1,
  mac TEXT DEFAULT '', ip TEXT DEFAULT '', remote TEXT DEFAULT '', remote_name TEXT DEFAULT '',
  country TEXT DEFAULT '', title TEXT, detail TEXT DEFAULT '', ack INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS alerts_last ON alerts (last_t);
CREATE INDEX IF NOT EXISTS alerts_key ON alerts (dkey, last_t);
""")
if "fw" not in [r[1] for r in db.execute("PRAGMA table_info(alerts)")]:
    db.execute("ALTER TABLE alerts ADD COLUMN fw TEXT DEFAULT ''")
db.execute("UPDATE alerts SET fw=?, dkey=? || '|' || dkey WHERE fw='' OR fw IS NULL", (F.DEFAULT, F.DEFAULT))

HIGH, MED, LOW = 3, 2, 1
DEDUP_WINDOW = 6 * 3600
UPLOAD_ALERT_MB = int(os.environ.get("UPLOAD_ALERT_MB", "500"))

# ---------------- liste di IP malevoli ----------------
TI_DIR = "/data/ti"
TI_LISTS = {
    # nome: (url, gravità, descrizione)
    "feodo": ("https://feodotracker.abuse.ch/downloads/ipblocklist.txt", HIGH, "server di controllo di botnet (abuse.ch Feodo)"),
    "et_compromised": ("https://rules.emergingthreats.net/blockrules/compromised-ips.txt", HIGH, "host compromesso noto (Emerging Threats)"),
    "firehol_level1": ("https://raw.githubusercontent.com/firehol/blocklist-ipsets/master/firehol_level1.netset", HIGH, "IP malevolo noto (FireHOL level 1)"),
    "tor_exit": ("https://check.torproject.org/torbulkexitlist", MED, "nodo di uscita della rete Tor"),
}
_ranges = []          # (start, end, lista) ordinati
_starts = []
ti_status = {}        # lista -> {"entries": n, "updated": t, "error": ""}

def _usable(net):
    return not (net.is_private or net.is_reserved or net.is_multicast or net.is_loopback or net.is_link_local or net.is_unspecified)

def _load_lists():
    global _ranges, _starts
    rng = []
    for name in TI_LISTS:
        path = os.path.join(TI_DIR, name + ".txt")
        n = 0
        try:
            with open(path) as f:
                for line in f:
                    line = line.split("#", 1)[0].strip()
                    if not line: continue
                    tok = line.split()[0]
                    try: net = ipaddress.ip_network(tok, strict=False)
                    except ValueError: continue
                    if net.version != 4 or not _usable(net): continue
                    rng.append((int(net.network_address), int(net.broadcast_address), name)); n += 1
            ti_status.setdefault(name, {})["entries"] = n
            ti_status[name]["updated"] = os.path.getmtime(path)
        except OSError:
            ti_status.setdefault(name, {})["entries"] = 0
    rng.sort()
    _ranges, _starts = rng, [r[0] for r in rng]

def ti_lookup(ip):
    """Restituisce le liste che contengono l'IP (le reti di FireHOL possono sovrapporsi)."""
    try: a = ipaddress.ip_address(ip)
    except ValueError: return []
    if a.version != 4 or not _starts or not a.is_global: return []     # IP riservati/di documentazione: le liste "bogon" non sono minacce
    v = int(a); hits = []
    i = bisect.bisect_right(_starts, v) - 1
    # risale finché le reti possono ancora contenere v (le liste sono piccole: pochi passi)
    while i >= 0 and len(hits) < 4:
        s, e, name = _ranges[i]
        if s <= v <= e and name not in hits: hits.append(name)
        if v - s > 1 << 24: break
        i -= 1
    return hits

async def refresh_lists(session, every=6 * 3600):
    os.makedirs(TI_DIR, exist_ok=True)
    _load_lists()
    while True:
        changed = False
        for name, (url, _, _) in TI_LISTS.items():
            path = os.path.join(TI_DIR, name + ".txt")
            try:
                if os.path.exists(path) and time.time() - os.path.getmtime(path) < every - 60:
                    continue
                async with session.get(url) as r:
                    if r.status != 200: raise RuntimeError(f"HTTP {r.status}")
                    data = await r.read()
                if len(data) < 50: raise RuntimeError("lista vuota")
                with open(path + ".tmp", "wb") as f: f.write(data)
                os.replace(path + ".tmp", path)
                ti_status.setdefault(name, {})["error"] = ""
                changed = True
            except Exception as e:
                ti_status.setdefault(name, {})["error"] = str(e)[:120]
        if changed: _load_lists()
        await asyncio.sleep(1800)

# ---------------- registrazione degli allarmi ----------------
_recent_keys = {}     # dkey -> (id, last_t)

def _raise(kind, severity, t, title, detail="", mac="", ip="", remote="", remote_name="", country="", key_extra="", fw=None):
    fw = fw or F.DEFAULT
    dkey = f"{fw}|{kind}|{mac or ip}|{remote}|{key_extra}"
    hit = _recent_keys.get(dkey)
    if hit is None:
        r = db.execute("SELECT id, last_t FROM alerts WHERE dkey=? ORDER BY last_t DESC LIMIT 1", (dkey,)).fetchone()
        hit = (r[0], r[1]) if r else None
    if hit and t - hit[1] < DEDUP_WINDOW and t >= hit[1] - DEDUP_WINDOW:
        db.execute("UPDATE alerts SET count=count+1, last_t=max(last_t, ?), first_t=min(first_t, ?), ack=CASE WHEN ? > last_t + 3600 THEN 0 ELSE ack END, detail=CASE WHEN ?<>'' THEN ? ELSE detail END WHERE id=?",
                   (t, t, t, detail, detail, hit[0]))
        _recent_keys[dkey] = (hit[0], max(hit[1], t))
        return hit[0]
    cur = db.execute("""INSERT INTO alerts (kind, severity, dkey, first_t, last_t, mac, ip, remote, remote_name, country, title, detail, fw)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""", (kind, severity, dkey, t, t, mac, ip, remote, remote_name, country, title, detail, fw))
    _recent_keys[dkey] = (cur.lastrowid, t)
    if len(_recent_keys) > 20000: _recent_keys.clear()
    return cur.lastrowid

# ---------------- regole ----------------
RISKY_PORTS = {
    "23": "Telnet (in chiaro)", "25": "SMTP diretto (tipico dei PC che inviano spam)", "135": "RPC Windows", "139": "NetBIOS/SMB",
    "445": "SMB/condivisione file Windows", "3389": "Desktop remoto (RDP)", "5900": "VNC", "1433": "SQL Server", "3306": "MySQL",
    "5432": "PostgreSQL", "4444": "porta tipica di shell remote (Metasploit)", "1080": "proxy SOCKS", "6667": "IRC (usato da botnet)",
    "6697": "IRC", "9001": "Tor", "9030": "Tor",
}
# domini contattati dalla dashboard stessa per scaricare le liste: non sono allarmi
SELF_DOMAINS = {re.sub(r"^https?://([^/]+).*$", r"\1", u) for u, _, _ in TI_LISTS.values()}

_scan = defaultdict(lambda: deque())         # host -> deque[(t, dst, port)]
_denied = defaultdict(lambda: deque())       # host -> deque[t]
_upload = defaultdict(int)                   # (host, ora) -> byte

def inspect(ev, f, mac, t, is_private, dest_name="", fw=None):
    """Applica le regole a un evento. `f` è il flusso normalizzato (può essere None)."""
    fw = fw or F.DEFAULT
    def raise_alert(*a, **k): return _raise(*a, fw=fw, **k)
    lt = ev.get("log_type", "")
    src, dst = ev.get("src_ip", ""), ev.get("dst_ip", "")
    # 0) dispositivo segnalato come sospetto da chi usa la dashboard: ogni sua attività è un allarme (raggruppato ogni 6 ore)
    if mac and D.dev.get(mac, {}).get("status") == "suspect" and f and f.get("new"):
        raise_alert("suspect_device", HIGH, t, "Attività di un dispositivo segnalato come sospetto",
                    f"verso {dest_name or f.get('remote', '')} porta {f.get('dport', '')}".strip(), mac=mac, ip=f.get("host", ""))
    # 1) controlli propri del driver (verdetti del firewall stesso, categorie web, app a rischio...)
    if DRV.inspect(F.get(fw), ev, f, mac, t, is_private, raise_alert): return
    if f is None or lt != "Firewall": return
    host, remote, denied, direction = f["host"], f["remote"], f["denied"], f["dir"]
    if direction == "fw" or not is_private(host): return     # rumore di internet verso il firewall
    country, port = f.get("country", ""), f.get("dport", "")
    rname = f.get("dest", "") if f.get("dest") != remote else dest_name
    # 3) liste di IP malevoli (contatti in uscita o in ingresso accettati, e tentativi in uscita bloccati)
    if direction in ("out", "in") and not (denied and direction == "in"):
        for lst in ti_lookup(remote):
            _, sev, desc = TI_LISTS[lst]
            verb = "verso" if direction == "out" else "da"
            raise_alert("ti_" + lst, sev, t, f"Connessione {verb} {desc}" + (" — bloccata" if denied else ""),
                        f"porta {port} {f.get('proto','')}".strip(), mac=mac, ip=host, remote=remote, remote_name=rname, country=country)
    if denied:
        dq = _denied[(fw, host)]; dq.append((t, f.get("app") or (rname or remote) + (":" + port if port else "")))
        while dq and dq[0][0] < t - 600: dq.popleft()
        if len(dq) == 30:
            top = defaultdict(int)
            for _, what in dq: top[what] += 1
            main = ", ".join(f"{w} ({n})" for w, n in sorted(top.items(), key=lambda x: -x[1])[:3])
            raise_alert("many_denied", LOW, t, "Molte connessioni bloccate in pochi minuti",
                        f"30 blocchi in 10 minuti, soprattutto: {main}", mac=mac, ip=host)
        return
    # 4) porte rischiose verso internet
    if direction == "out" and port in RISKY_PORTS and f["new"]:
        raise_alert("risky_port", MED, t, f"Porta rischiosa verso internet: {port}", RISKY_PORTS[port],
                    mac=mac, ip=host, remote=remote, remote_name=rname, country=country, key_extra=port)
    # 5) connessioni dall'esterno accettate verso un dispositivo interno
    if direction == "in" and f["new"]:
        raise_alert("inbound", MED, t, "Connessione dall'esterno accettata verso un dispositivo interno",
                    f"porta {port} {f.get('proto','')} — verifica che il port forwarding sia voluto".strip(),
                    mac=mac, ip=host, remote=remote, country=country, key_extra=port)
    # 6) scansioni (molte porte o molti IP diversi in un minuto)
    if f["new"]:
        dq = _scan[(fw, host)]; dq.append((t, remote, port))
        while dq and dq[0][0] < t - 60: dq.popleft()
        if len(dq) >= 50:
            ports = {p for _, r, p in dq if r == remote}
            ips = {r for _, r, p in dq if p not in ("80", "443", "53", "123", "853")}
            if len(ports) >= 50:
                raise_alert("port_scan", MED, t, "Possibile scansione di porte", f"{len(ports)} porte diverse su {remote} in un minuto",
                            mac=mac, ip=host, remote=remote)
            elif len(ips) >= 60:
                raise_alert("net_scan", MED, t, "Possibile scansione della rete", f"{len(ips)} indirizzi diversi in un minuto",
                            mac=mac, ip=host)
    # 7) grandi invii di dati
    if f["up"]:
        h = int(t) // 3600
        before = _upload[(fw, host, h)]; _upload[(fw, host, h)] = after = before + f["up"]
        lim = UPLOAD_ALERT_MB * 1048576
        if before < lim <= after:
            raise_alert("big_upload", MED, t, f"Invio di oltre {UPLOAD_ALERT_MB} MB in un'ora",
                        "verifica che sia un backup o un caricamento voluto", mac=mac, ip=host, key_extra=str(h))
        if len(_upload) > 50000: _upload.clear()

def suspect_marked(mac):
    d = D.dev.get(mac, {})
    _raise("suspect_device", HIGH, time.time(), "Dispositivo segnalato come sospetto",
           f"{d.get('vendor') or 'produttore sconosciuto'} — {mac}: segnalato dalla dashboard", mac=mac, ip=d.get("last_ip", ""), fw=d.get("fw"))

def new_device(mac, ip, t, fw=None):
    d = D.dev.get(mac, {})
    _raise("new_device", LOW, t, "Nuovo dispositivo in rete", f"{d.get('vendor') or 'produttore sconosciuto'} — {mac}",
           mac=mac, ip=ip, fw=fw)

# ---------------- lettura ----------------
def list_alerts(since, fw=None):
    fws = [fw] if isinstance(fw, str) else list(fw or [])
    flt = f"AND fw IN ({','.join('?' * len(fws))})" if fws else ""
    rows = db.execute(f"""SELECT id, kind, severity, first_t, last_t, count, mac, ip, remote, remote_name, country, title, detail, ack, fw
                         FROM alerts WHERE last_t >= ? {flt} ORDER BY ack, severity DESC, last_t DESC LIMIT 500""", (since, *fws)).fetchall()
    out = []
    for r in rows:
        mac, ip = r[6], r[7]
        name = D.display_name(mac, ip, fw=r[14]) if mac else D.name_for_ip(ip, fw=r[14]) or ip
        if not mac and not ip: name = _("firewall {name}", name=F.BY_ID.get(r[14], {}).get("name", r[14] or ""))    # allarme del firewall stesso (es. muto)
        out.append({"id": r[0], "kind": r[1], "severity": r[2], "first": r[3], "last": r[4], "count": r[5], "mac": mac, "ip": ip,
                    "name": name, "fw": r[14],
                    "remote": r[8], "remote_name": r[9], "country": r[10], "title": tr(r[11]), "detail": tr(r[12]), "ack": bool(r[13])})   # salvati in italiano
    return out

def active_levels(since, fw=None):
    """Gravità massima degli allarmi non ancora visti, per IP e per MAC (per evidenziare il live)."""
    lv = {}
    for mac, ip, sev in db.execute("SELECT mac, ip, MAX(severity) FROM alerts WHERE ack=0 AND last_t >= ? AND (? IS NULL OR fw = ?) GROUP BY mac, ip", (since, fw, fw)):
        for k in (mac, ip):
            if k: lv[k] = max(lv.get(k, 0), sev)
    return lv

def open_counts(since):
    """Allarmi non visti per firewall e gravità: {fw: {sev: n}}."""
    out = {}
    for fw, sev, n in db.execute("SELECT fw, severity, COUNT(*) FROM alerts WHERE ack=0 AND last_t >= ? GROUP BY fw, severity", (since,)):
        out.setdefault(fw, {})[str(sev)] = n
    return out

def ack(ids=None, all_=False, fw=None):
    fws = [fw] if isinstance(fw, str) else list(fw or [])
    if all_ and fws: db.execute(f"UPDATE alerts SET ack=1 WHERE ack=0 AND fw IN ({','.join('?' * len(fws))})", fws)
    elif all_: db.execute("UPDATE alerts SET ack=1 WHERE ack=0")
    elif ids: db.executemany("UPDATE alerts SET ack=1 WHERE id=?", [(int(i),) for i in ids])

def status():
    return {k: {"entries": v.get("entries", 0), "updated": v.get("updated"), "error": v.get("error", "")} for k, v in ti_status.items()}
