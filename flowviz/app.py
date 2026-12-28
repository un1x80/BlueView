"""Flowviz: riceve i log dei firewall da Vector, aggrega il traffico per IP
in una finestra mobile e lo spinge al browser via WebSocket ogni secondo."""
import asyncio, functools, ipaddress, json, os, re, socket, time
from collections import deque, defaultdict
from aiohttp import web, ClientSession, ClientTimeout
import fleet as F
import devices as D
import security as S
import cfgstate as CS
import topology as T
import geo as G
import drivers as DRV
DEMOS = DRV.demos()               # firewall dimostrativi (dati simulati): tipo -> modulo, solo dei driver che li offrono

def demo_of(fw):
    """Modulo dimostrativo del driver di questo firewall (None se il firewall non è dimostrativo)."""
    return DEMOS.get(fw["type"]) if fw.get("demo") else None
import auth as A
import zones as Z
import health as H
import geoupdate as GEO
import backup as B
import manage as M
import pairing as P
import rules as RU
import i18n as I
from i18n import _
I.load(DRV.lang_files())         # traduzioni dei driver aggiuntivi

WINDOW = int(os.environ.get("WINDOW_SECONDS", "60"))
PROM = os.environ.get("PROM_URL", "http://prometheus:9090")
MAX_HOSTS, MAX_DESTS = 14, 14
MAX_HOSTS_GROUP = 22

class Live:
    """Stato in tempo reale di un firewall."""
    def __init__(self, fid):
        fw = F.get(fid) or {}
        self.flows = deque()              # eventi connessione nella finestra
        self.recent = deque(maxlen=400)   # eventi arrivati dall'ultimo push (per le particelle)
        self.wan = {"in_bps": None, "out_bps": None, "ifname": fw.get("wan_if", "")}
        self.hog = {"key": None, "since": None, "alerted": False}     # chi si sta prendendo la banda, da quando, allarme partito
        self.con_bytes = {}               # con_id -> (sent, recv) già contati, per non contare due volte
        self.stats = {"events_total": 0, "last_event": None}
        self.attacks = deque(maxlen=600)      # blocchi da internet recenti (per il globo)
        self.att_by_hour = defaultdict(int)   # (ora, paese) -> blocchi, ultime 24 ore

class LiveMap(dict):
    """Stato dal vivo per firewall; uno aggiunto dalla pagina Gestione nasce al primo uso, senza riavviare."""
    def __missing__(self, fid):
        v = self[fid] = Live(fid)
        return v
live = LiveMap({f["id"]: Live(f["id"]) for f in F.FWS})
dns_cache, dns_pending = {}, set()
domain_by_ip = {}          # dominio visto dal web filter per un IP di destinazione
CON_MAX = 50000
clients = {}               # websocket -> (id firewall, filtro porta/protocollo)
START_TIME = time.time()

def scope(request):
    """Firewall singolo (?fw=), un gruppo (?fws=a,b: una sede) o tutti i firewall di un tenant (?tenant=): (lista id, tenant o None)."""
    if "fws" in request.query:
        ids = [i for i in request.query["fws"].split(",") if i in F.BY_ID]
        if not ids: raise web.HTTPNotFound(text=_("firewall sconosciuti"))
        return ids, F.BY_ID[ids[0]]["tenant"]
    if "tenant" in request.query:
        t = request.query["tenant"]
        ids = [f["id"] for f in F.FWS if (f["tenant"] or "") == t]
        if not ids: raise web.HTTPNotFound(text=_("tenant sconosciuto"))
        return ids, t
    return [fw_param(request)["id"]], None

# ---------- sessione della cornice (/embed): un solo firewall, sola lettura ----------
EMBED_PATHS = {"/", "/api/me", "/api/status", "/api/history", "/api/security", "/api/devices", "/api/device", "/api/pending",
               "/api/globe", "/api/globe/period", "/api/ipinfo", "/api/alerts", "/api/attacks", "/api/config", "/api/zones",
               "/api/rules", "/api/services", "/api/firewalls", "/ws", "/ws/replay"}
SCOPELESS = {"/", "/api/me", "/api/firewalls", "/api/device"}      # non scelgono il firewall con fw/fws (controllati a parte)

def embed_ok(request, fid):
    """La cornice vede solo il suo firewall: ogni richiesta deve indicarlo (fw= o fws= con lui solo), mai un tenant."""
    p = request.path
    if p.startswith("/static/"): return True
    if p not in EMBED_PATHS or "tenant" in request.query: return False
    if "fws" in request.query and request.query["fws"] != fid: return False
    if "fw" in request.query and request.query["fw"] != fid: return False
    return p in SCOPELESS or "fw" in request.query or "fws" in request.query

def embed_fw(request):
    u = request.get("user") or {}
    return u.get("fw") if u.get("src") == "embed" else None

def fw_param(request):
    fid = request.query.get("fw", "")
    if fid and fid not in F.BY_ID: raise web.HTTPNotFound(text=_("firewall sconosciuto"))
    fw = F.get(fid)
    if fw is None: raise web.HTTPNotFound(text=_("nessun firewall configurato"))
    return fw

PRIVATE = [ipaddress.ip_network(n) for n in
           ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10",
            "169.254.0.0/16", "fc00::/7", "fe80::/10")]

def is_private(ip):
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(a in n for n in PRIVATE)

def num(ev, *keys):
    for k in keys:
        v = ev.get(k)
        if v not in (None, ""):
            try: return int(float(v))
            except (TypeError, ValueError): pass
    return 0

def first(ev, *keys):
    for k in keys:
        v = ev.get(k)
        if v not in (None, "", "0"): return str(v)
    return ""

def normalize(ev, t=None, cstate=None):
    cstate = {} if cstate is None else cstate
    src, dst = first(ev, "src_ip"), first(ev, "dst_ip")
    if not src or not dst:
        return None
    # web filter: serve solo a dare un nome alla destinazione (i byte arrivano già dai log firewall)
    if ev.get("log_type") == "Content Filtering":
        dom = first(ev, "domain")
        if dom: domain_by_ip[dst] = dom
        if len(domain_by_ip) > 20000: domain_by_ip.clear()
        if (ev.get("log_subtype") or "").lower() != "denied":
            return None
    sub = (ev.get("log_subtype") or "").lower()
    denied = sub in ("denied", "drop", "dropped", "blocked", "reject") or "deny" in sub
    sent = num(ev, "bytes_sent", "sent_bytes")
    recv = num(ev, "bytes_received", "recv_bytes")
    con_event = (ev.get("con_event") or "").lower()
    cid = first(ev, "con_id")
    if cid and ev.get("log_type") == "Firewall" and not ev.get("bytes_delta"):
        # i contatori sono cumulativi per connessione: conta solo la differenza
        ps, pr = cstate.get(cid, (0, 0))
        cstate[cid] = (max(ps, sent), max(pr, recv))
        sent, recv = max(0, sent - ps), max(0, recv - pr)
        if con_event == "stop": cstate.pop(cid, None)
        if len(cstate) > CON_MAX: cstate.clear()
    new_conn = con_event in ("start", "") or denied
    sp, dp = is_private(src), is_private(dst)
    if not sp and not dp:       # nessun lato interno: traffico diretto al firewall (es. pacchetti tardivi sull'IP pubblico)
        host, remote, up, down, direction = dst, src, recv, sent, "fw"
    elif not sp and dp:         # connessione in ingresso (es. DNAT): l'host interno è dst
        host, remote, up, down, direction = dst, src, recv, sent, "in"
    else:
        host, remote, up, down, direction = src, dst, sent, recv, ("lan" if dp else "out")
    return {
        "t": t or time.time(), "host": host, "remote": remote, "up": up, "down": down,
        "dest": domain_by_ip.get(remote) or (first(ev, "dst_hostname") if remote == dst else "") or remote,     # nome dal driver, se lo dà
        "dir": direction, "denied": denied, "new": new_conn, "cid": cid or None,
        "dport": first(ev, "dst_port"), "proto": first(ev, "protocol"),
        "app": first(ev, "app_name", "application"),
        "user": first(ev, "user_name", "user"),
        "country": first(ev, "dst_country", "dst_country_code") if direction not in ("in", "fw")
                   else first(ev, "src_country", "src_country_code"),
        "rule": first(ev, "fw_rule_name", "fw_rule_id"),
        "type": ev.get("log_type", ""), "comp": ev.get("log_component", ""),
    }

def is_self(fid, ip):
    """L'IP è del firewall stesso (indirizzo di un'interfaccia, di gestione o da cui manda i log)?"""
    fw = F.BY_ID.get(fid) or {}
    return bool(ip) and (Z.zone_of(fid, ip)[0] == "fw" or ip == fw.get("host") or ip in fw.get("senders", ()))

def self_name(fid):
    return F.BY_ID[fid]["name"] + " (firewall)"

def tag_zones(fid, f):
    """Zona e interfaccia dei due lati, e la catena di firewallo (zona sorgente 2 zona destinazione, es. lan2wan)."""
    f["hz"], f["hd"] = Z.zone_of(fid, f["host"]); f["rz"], f["rd"] = Z.zone_of(fid, f["remote"])
    if f["dir"] in ("in", "fw"): s_, d_ = f["rz"], f["hz"]
    else: s_, d_ = f["hz"], f["rz"]
    f["chain"] = f"{s_}2{d_}" if s_ and d_ else ""

async def resolve(ip):
    if ip in dns_cache or ip in dns_pending: return
    dns_pending.add(ip)
    loop = asyncio.get_running_loop()
    try:
        name = (await asyncio.wait_for(loop.run_in_executor(None, socket.gethostbyaddr, ip), 3))[0]
    except Exception:
        name = ""
    dns_cache[ip] = name
    dns_pending.discard(ip)

async def ingest(request):
    body = await request.text()
    for line in body.splitlines():
        line = line.strip()
        if not line: continue
        try: ev = json.loads(line)
        except ValueError: continue
        process(ev if isinstance(ev, list) else [ev], time.time())
    return web.Response(text="ok")

def process(items, now):
        for it in items:
            if not isinstance(it, dict): continue
            fid = F.fw_of(it, now)
            if fid is None: continue          # firewall non configurato: compare solo nella panoramica
            L = live[fid]
            DRV.prepare(it, F.BY_ID[fid])
            D.learn(it, now, fid)
            f = normalize(it, now, L.con_bytes)
            if f:
                tag_zones(fid, f)
                if f["hz"] == "fw" or is_self(fid, f["host"]):     # traffico del firewall stesso: non è un dispositivo della rete
                    f["mac"] = ""
                else:
                    f["mac"] = D.mac_for(f["host"], it, host_is_src=(f["dir"] != "in"), fw=fid) or Z.mac_of(fid, f["host"])
                    D.account(f, f["mac"], now, is_private, fid)
                L.flows.append(f); L.recent.append(f)
                if f["denied"] and f["dir"] in ("in", "fw") and not (f["rz"] == "fw" or is_self(fid, f["remote"])):   # bloccato in arrivo da internet (non il firewall stesso): per il globo
                    cc = (f["country"] or "").upper()
                    L.attacks.append({"t": now, "c": cc, "ip": f["remote"], "port": f["dport"] or "", "fw": fid})
                    h = int(now // 3600); L.att_by_hour[(h, cc)] += 1
                    if len(L.att_by_hour) > 5000 or (h - 24, cc) in L.att_by_hour:
                        for k in [k for k in L.att_by_hour if k[0] < h - 24]: del L.att_by_hour[k]
            try:
                S.inspect(it, f, f["mac"] if f else D.mac_for(it.get("src_ip", ""), it, fw=fid), now, is_private, fw=fid)
            except Exception as e:
                print("inspect error:", e)
            L.stats["events_total"] += 1; L.stats["last_event"] = now

def snapshot(fid, consume=True, flt=None, lv=None, now=None):
    lv = lv or live; now = now or time.time()
    L = lv[fid]; flows = L.flows
    while flows and flows[0]["t"] < now - WINDOW:
        flows.popleft()
    if flt: flows = [f for f in flows if flt_match(flt, f)]
    hosts = defaultdict(lambda: {"mac": "", "cids": set(), "up": 0, "down": 0, "conns": 0, "denied": 0, "users": set(), "apps": defaultdict(int)})
    dests = defaultdict(lambda: {"cids": set(), "up": 0, "down": 0, "conns": 0, "denied": 0, "country": "", "app": "", "hosts": set()})
    edges = defaultdict(lambda: {"up": 0, "down": 0, "denied": 0})
    for f in flows:
        if f["dir"] == "fw":    # non riguarda nessun host interno: conta solo nei totali e nelle particelle
            continue
        h = hosts[f["host"]]
        h["up"] += f["up"]; h["down"] += f["down"]; h["cids"].add(f["cid"] or id(f)); h["mac"] = h["mac"] or f.get("mac", ""); h["denied"] += f["denied"]
        if f["user"]: h["users"].add(f["user"])
        if f["app"]: h["apps"][f["app"]] += f["up"] + f["down"] + 1
        d = dests[f["remote"]]
        d["up"] += f["up"]; d["down"] += f["down"]; d["cids"].add(f["cid"] or id(f)); d["denied"] += f["denied"]
        d["country"] = d["country"] or f["country"]; d["app"] = d["app"] or f["app"]
        d["hosts"].add(f["host"])
        e = edges[(f["host"], f["remote"])]
        e["up"] += f["up"]; e["down"] += f["down"]; e["denied"] += f["denied"]
        e["port"], e["proto"], e["chain"], e["dir"] = f["dport"] or "", f["proto"] or "", f.get("chain", ""), f["dir"]   # l'ultima vista
    score = lambda kv: kv[1]["up"] + kv[1]["down"] + len(kv[1]["cids"])
    top_h = sorted(hosts.items(), key=score, reverse=True)
    top_d = sorted(dests.items(), key=score, reverse=True)
    shown_h = {k for k, _x in top_h[:MAX_HOSTS]}; shown_d = {k for k, _x in top_d[:MAX_DESTS]}
    for ip, _x in top_h[:MAX_HOSTS] + top_d[:MAX_DESTS]:
        if ip not in dns_cache: asyncio.create_task(resolve(ip))
    def host_out(ip, h):
        apps = sorted(h["apps"].items(), key=lambda x: -x[1])[:3]
        mac = h["mac"] or D.mac_for(ip, fw=fid)
        lv = alert_levels(fid)
        name = self_name(fid) if not mac and is_self(fid, ip) else D.display_name(mac, "", dns_cache.get(ip, ""), fid) if mac else D.name_for_ip(ip, dns_cache.get(ip, ""), fid)
        return {"ip": ip, "fw": fid, "mac": mac, "name": name,
                "vendor": I.tr(D.dev.get(mac, {}).get("vendor", "")), "alert": max(lv.get(ip, 0), lv.get(mac, 0) if mac else 0),
                "up": h["up"], "down": h["down"],
                "conns": len(h["cids"]), "denied": h["denied"], "users": sorted(h["users"])[:3],
                "apps": [a for a, _x in apps]}
    def dest_out(ip, d):
        return {"ip": ip, "name": domain_by_ip.get(ip) or dns_cache.get(ip, ""), "up": d["up"], "down": d["down"],
                "conns": len(d["cids"]), "denied": d["denied"], "country": d["country"],
                "app": d["app"], "nhosts": len(d["hosts"])}
    ev = [{"host": f["host"], "remote": f["remote"], "up": f["up"], "down": f["down"],
           "denied": f["denied"], "dir": f["dir"], "new": f["new"]} for f in (getattr(L, "last_recent", []) if consume else []) if flt_match(flt, f)]
    tot_up = sum(h["up"] for h in hosts.values()); tot_down = sum(h["down"] for h in hosts.values())
    return {
        "now": now, "window": WINDOW, "wan": L.wan, "fw": fid,
        "firewalls": [{"id": fid, "name": F.BY_ID[fid]["name"], "site": F.BY_ID[fid]["site"], "host": F.BY_ID[fid]["host"],
                       "demo": F.BY_ID[fid]["demo"], "wan": L.wan, "hosts": len(hosts), "last_event": L.stats["last_event"]}],
        "totals": {"hosts": len(hosts), "conns": len({f["cid"] or id(f) for f in flows}), "denied": sum(f["denied"] for f in flows),
                   "up_bps": tot_up * 8 / WINDOW, "down_bps": tot_down * 8 / WINDOW},
        "hosts": [host_out(k, v) for k, v in top_h[:50]], "bw": bandwidth([fid], lv=lv, now=now),
        "dests": [dest_out(k, v) for k, v in top_d[:MAX_DESTS]],
        "edges": [{"host": h, "remote": r, **v} for (h, r), v in edges.items() if h in shown_h and r in shown_d],
        "events": ev,
        "status": {"events_total": L.stats["events_total"], "last_event": L.stats["last_event"]},
    }

def _in(ip, nets):
    try: a = ipaddress.ip_address(ip)
    except ValueError: return False
    return any(a in n for n in nets or ())

def owner_of(ip, cands):
    """Il firewall (tra cands) a cui è collegata direttamente la rete dell'IP, secondo la configurazione."""
    for fid in cands:
        if _in(ip, T.local_nets(fid)): return fid
    return None

def group_snapshot(ids, consume=True, flt=None, only=None, lv=None, now=None):
    """Live di più firewall insieme (un tenant o una sede). Una connessione che attraversa più firewall del gruppo
    (es. sede remota -> VPN -> server) viene contata una volta sola: si tiene la copia del firewall a cui è collegato
    l'host; se nessuno del gruppo lo è, quella del firewall che ha la destinazione in rete locale."""
    lv = lv or live; now = now or time.time()
    tenant_ids = [f["id"] for f in F.FWS if f["tenant"] == F.BY_ID[ids[0]]["tenant"]]
    known = {fid: T.local_nets(fid) is not None for fid in ids}
    def keep(fid, f):
        if f["dir"] == "fw" or not known[fid]: return True
        if _in(f["host"], T.local_nets(fid)): return True
        if owner_of(f["host"], [i for i in ids if known[i]]): return False
        if _in(f["remote"], T.local_nets(fid)): return True
        return not any(_in(f["remote"], T.local_nets(i)) for i in ids if i != fid and known[i]) and fid == next(i for i in ids if known[i])
    hosts = defaultdict(lambda: {"mac": "", "cids": set(), "up": 0, "down": 0, "conns": 0, "denied": 0, "users": set(), "apps": defaultdict(int), "fws": set()})
    dests = defaultdict(lambda: {"cids": set(), "up": 0, "down": 0, "conns": 0, "denied": 0, "country": "", "app": "", "hosts": set()})
    edges = defaultdict(lambda: {"up": 0, "down": 0, "denied": 0})
    gk = {}
    def hkey(fid, ip):
        """Un dispositivo su una rete condivisa da più firewall del gruppo è un solo nodo, collegato a tutti quelli che usa."""
        k = (fid, ip)
        if k not in gk: gk[k] = (owner_of(ip, [i for i in ids if known[i]]) or fid) + "/" + ip
        return gk[k]
    fstat = {fid: {"hosts": set(), "conns": 0, "denied": 0, "up": 0, "down": 0} for fid in ids}
    ev, conns, denied = [], 0, 0
    gflt = flt
    for fid in ids:
        L = lv[fid]
        flt = gflt if not only or fid in only else None      # filtro limitato ad alcuni firewall del gruppo
        while L.flows and L.flows[0]["t"] < now - WINDOW: L.flows.popleft()
        for f in L.flows:
            if not flt_match(flt, f) or not keep(fid, f): continue
            conns += 1; denied += f["denied"]; fs = fstat[fid]; fs["conns"] += 1; fs["denied"] += f["denied"]; fs["up"] += f["up"]; fs["down"] += f["down"]
            if f["dir"] == "fw": continue
            hk = hkey(fid, f["host"]); fs["hosts"].add(hk)
            h = hosts[hk]; cid = (fid, f["cid"] or id(f)); h["fws"].add(fid)
            h["up"] += f["up"]; h["down"] += f["down"]; h["cids"].add(cid); h["mac"] = h["mac"] or f.get("mac", ""); h["denied"] += f["denied"]
            if f["user"]: h["users"].add(f["user"])
            if f["app"]: h["apps"][f["app"]] += f["up"] + f["down"] + 1
            d = dests[f["remote"]]
            d["up"] += f["up"]; d["down"] += f["down"]; d["cids"].add(cid); d["denied"] += f["denied"]
            d["country"] = d["country"] or f["country"]; d["app"] = d["app"] or f["app"]; d["hosts"].add(hk)
            e = edges[(hk, f["remote"], fid)]; e["up"] += f["up"]; e["down"] += f["down"]; e["denied"] += f["denied"]
        for f in (getattr(L, "last_recent", []) if consume else []):
            if flt_match(flt, f) and keep(fid, f):
                ev.append({"host": hkey(fid, f["host"]) if f["dir"] != "fw" else f["host"], "remote": f["remote"], "up": f["up"], "down": f["down"], "denied": f["denied"],
                           "dir": f["dir"], "new": f["new"], "fw": fid})
    score = lambda kv: kv[1]["up"] + kv[1]["down"] + len(kv[1]["cids"])
    top_h = sorted(hosts.items(), key=score, reverse=True)
    # ogni firewall ha almeno qualche host in vista, anche se poco attivo
    per_fw, shown = defaultdict(int), []
    for k, v in top_h:
        fid = k.split("/", 1)[0]
        if per_fw[fid] < 3: shown.append((k, v)); per_fw[fid] += 1
    for kv in top_h:
        if len(shown) >= MAX_HOSTS_GROUP: break
        if kv not in shown: shown.append(kv)
    top_d = sorted(dests.items(), key=score, reverse=True)[:MAX_DESTS]
    shown_h = {k for k, _x in shown}; shown_d = {k for k, _x in top_d}
    for k, _x in shown:
        ip = k.split("/", 1)[1]
        if ip not in dns_cache: asyncio.create_task(resolve(ip))
    for ip, _x in top_d:
        if ip not in dns_cache: asyncio.create_task(resolve(ip))
    def host_out(key, h):
        fid, ip = key.split("/", 1)
        own = owner_of(ip, tenant_ids) or fid
        apps = sorted(h["apps"].items(), key=lambda x: -x[1])[:3]
        mac = h["mac"] or D.mac_for(ip, fw=own)
        lv = alert_levels(own)
        return {"ip": ip, "key": key, "fw": fid, "fws": sorted(h["fws"]), "mac": mac,
                "name": self_name(own) if not mac and is_self(own, ip) else D.display_name(mac, "", dns_cache.get(ip, ""), own) if mac else D.name_for_ip(ip, dns_cache.get(ip, ""), own),
                "vendor": I.tr(D.dev.get(mac, {}).get("vendor", "")), "alert": max(lv.get(ip, 0), lv.get(mac, 0) if mac else 0),
                "up": h["up"], "down": h["down"], "conns": len(h["cids"]), "denied": h["denied"], "users": sorted(h["users"])[:3],
                "apps": [a for a, _x in apps], "remote_site": F.BY_ID[own]["site"] if own != fid else ""}
    def dest_out(ip, d):
        own = owner_of(ip, tenant_ids) if not _public(ip) else None
        name = (D.name_for_ip(ip, "", own) if own else "") or domain_by_ip.get(ip) or dns_cache.get(ip, "")
        return {"ip": ip, "name": name, "up": d["up"], "down": d["down"], "conns": len(d["cids"]), "denied": d["denied"],
                "country": "" if own else d["country"], "site": F.BY_ID[own]["site"] if own else "", "internal": bool(own),
                "app": d["app"], "nhosts": len(d["hosts"])}
    fws_out = []
    for fid in ids:
        fw, L, fs = F.BY_ID[fid], lv[fid], fstat[fid]
        fws_out.append({"id": fid, "name": fw["name"], "site": fw["site"], "host": fw["host"], "demo": fw["demo"], "wan": L.wan,
                        "hosts": len(fs["hosts"]), "conns": fs["conns"], "denied": fs["denied"],
                        "last_event": L.stats["last_event"]})
    tot_up = sum(h["up"] for h in hosts.values()); tot_down = sum(h["down"] for h in hosts.values())
    wsum = lambda k: sum((lv[i].wan.get(k) or 0) for i in ids) if any(lv[i].wan.get(k) is not None for i in ids) else None
    last = max((lv[i].stats["last_event"] or 0) for i in ids) or None
    return {"now": now, "window": WINDOW, "group": ids, "fw": None, "firewalls": fws_out,
            "wan": {"in_bps": wsum("in_bps"), "out_bps": wsum("out_bps")},
            "totals": {"hosts": len(hosts), "conns": conns, "denied": denied, "up_bps": tot_up * 8 / WINDOW, "down_bps": tot_down * 8 / WINDOW},
            "hosts": [host_out(k, v) for k, v in shown], "dests": [dest_out(k, v) for k, v in top_d], "bw": bandwidth(list(ids), lv=lv, now=now),
            "edges": [{"host": h, "remote": r, "fw": fw_, **v} for (h, r, fw_), v in edges.items() if h in shown_h and r in shown_d],
            "events": ev, "status": {"events_total": sum(lv[i].stats["events_total"] for i in ids), "last_event": last}}

def _public(ip):
    try: return ipaddress.ip_address(ip).is_global
    except ValueError: return False

async def pusher(app):
    while True:
        await asyncio.sleep(1)
        now = time.time()
        for L in live.values():         # eventi arrivati nell'ultimo secondo (particelle), uguali per tutti i filtri
            L.last_recent = list(L.recent); L.recent.clear()
            while L.flows and L.flows[0]["t"] < now - WINDOW: L.flows.popleft()
        for key in set(clients.values()):
            ids, flt, only, lg = key
            tok = I.lang_var.set(lg)                 # i nomi automatici nella lingua di chi guarda
            try: msg = json.dumps(snapshot(ids[0], True, flt) if len(ids) == 1 else group_snapshot(list(ids), True, flt, only))
            except Exception as e:
                print("snapshot error:", e); continue
            finally: I.lang_var.reset(tok)
            for ws in [w for w, k in list(clients.items()) if k == key]:
                try: await ws.send_str(msg)
                except Exception: clients.pop(ws, None)

def isel(fw):
    """Selettore PromQL per le metriche (SNMP, node_exporter) di un firewall (per IP: vale anche per lo storico già raccolto)."""
    return f'instance="{fw["host"]}"'

# ---------- chi consuma la banda (senza legarsi alla capacità della linea) ----------
HOG_SHARE = float(os.environ.get("HOG_SHARE", "0.70"))        # quota del traffico internet presa da un solo dispositivo
HOG_CLEAR = HOG_SHARE - 0.10                                   # rientro
HOG_MIN_BPS = float(os.environ.get("HOG_MIN_MBPS", "5")) * 1e6 # sotto questo totale non conta (linea quasi ferma)
HOG_SECS = int(os.environ.get("HOG_SECS", "120"))              # durata minima

def bandwidth(ids, n=3, lv=None, now=None):
    """Traffico verso internet degli ultimi 60 s: i primi n dispositivi e il totale (bit/s), dai log delle connessioni."""
    lv = lv or live; now = now or time.time(); agg = {}; tot_d = tot_u = 0
    for fid in ids:
        if F.BY_ID[fid]["demo"] and not demo_of(F.BY_ID[fid]).profile_of(F.BY_ID[fid])["wan"]: continue   # firewall interno: il traffico lo conta il perimetrale
        for f in lv[fid].flows:
            if f["t"] < now - WINDOW or f["dir"] not in ("out", "in") or f["denied"]: continue    # out/in = l'altro lato è su internet
            tot_d += f["down"]; tot_u += f["up"]
            a = agg.setdefault((fid, f["host"]), {"down": 0, "up": 0, "apps": defaultdict(int), "mac": ""})
            a["down"] += f["down"]; a["up"] += f["up"]; a["mac"] = a["mac"] or f.get("mac", "")
            if f["app"]: a["apps"][f["app"]] += f["down"] + f["up"]
    total = (tot_d + tot_u) or 1
    out = []
    for (fid, ip), a in sorted(agg.items(), key=lambda kv: -(kv[1]["down"] + kv[1]["up"]))[:n]:
        mac = a["mac"] or D.mac_for(ip, fw=fid) or next((m for m in (D.mac_for(ip, fw=o) for o in ids if o != fid) if m), "")   # rete condivisa: il MAC lo vede l'altro firewall
        app_ = max(a["apps"].items(), key=lambda x: x[1])[0] if a["apps"] else (domain_by_ip.get(ip) or "")
        out.append({"ip": ip, "fw": fid, "mac": mac, "name": self_name(fid) if not mac and is_self(fid, ip) else D.display_name(mac, ip, dns_cache.get(ip, ""), fid) if mac else D.name_for_ip(ip, dns_cache.get(ip, ""), fid) or ip,
                    "down_bps": a["down"] * 8 / WINDOW, "up_bps": a["up"] * 8 / WINDOW, "share": (a["down"] + a["up"]) / total, "app": app_})
    return {"hogs": out, "down_bps": tot_d * 8 / WINDOW, "up_bps": tot_u * 8 / WINDOW}

def check_hog(fw):
    """Un solo dispositivo si prende oltre il 70% del traffico internet (con almeno 5 Mbit/s in tutto) per più di 2 minuti."""
    L = live[fw["id"]]; now = time.time()
    b = bandwidth([fw["id"]], 1); h = b["hogs"][0] if b["hogs"] else None
    busy = h and b["down_bps"] + b["up_bps"] >= HOG_MIN_BPS
    if busy and h["share"] >= HOG_SHARE:
        if L.hog["key"] != h["ip"]: L.hog = {"key": h["ip"], "since": now, "alerted": False}    # cambia il colpevole: nuovo episodio
        if not L.hog["alerted"] and now - L.hog["since"] >= HOG_SECS:
            L.hog["alerted"] = True
            S._raise("bandwidth_hog", S.MED, now, f"{h['name']} sta usando il {h['share']*100:.0f}% della banda internet",
                     f"↓ {h['down_bps']/1e6:.1f} ↑ {h['up_bps']/1e6:.1f} Mbit/s{' · ' + h['app'] if h['app'] else ''} "
                     f"su {(b['down_bps'] + b['up_bps'])/1e6:.1f} Mbit/s totali", mac=h["mac"], ip=h["ip"], fw=fw["id"])
    elif not busy or h["share"] < HOG_CLEAR:
        L.hog = {"key": None, "since": None, "alerted": False}

async def wan_poller(app):
    async with ClientSession(timeout=ClientTimeout(total=5)) as s:
        while True:
            for fw in F.FWS:
                if fw["demo"]:              # demo: la "banda WAN" è il traffico simulato dell'ultimo minuto
                    L = live[fw["id"]]
                    if not demo_of(fw).profile_of(fw)["wan"]: L.wan["in_bps"] = L.wan["out_bps"] = None; continue
                    L.wan["in_bps"] = sum(f["down"] for f in L.flows) * 8 / WINDOW; L.wan["out_bps"] = sum(f["up"] for f in L.flows) * 8 / WINDOW
                    if not L.wan["in_bps"] and not L.wan["out_bps"]:       # demo senza byte nei log (es. flussi senza contatori): la banda la dà la demo
                        st = demo_of(fw).status(fw, L)
                        L.wan["in_bps"], L.wan["out_bps"] = st.get("wan_in"), st.get("wan_out")
                    continue
                drv = DRV.AVAILABLE.get(fw["type"])
                if drv is None or not hasattr(drv, "queries"): continue
                Q = drv.queries(fw, isel(fw))
                for key, q in (("in_bps", Q.get("wan_in")), ("out_bps", Q.get("wan_out"))):
                    if not q: continue
                    try:
                        async with s.get(f"{PROM}/api/v1/query", params={"query": q}) as r:
                            res = (await r.json())["data"]["result"]
                            live[fw["id"]].wan[key] = float(res[0]["value"][1]) if res else None
                    except Exception:
                        pass
            for fw in F.FWS:
                try: check_hog(fw)
                except Exception as e: print("bandwidth check:", e)
            await asyncio.sleep(10)

async def ws_handler(request):
    ids = tuple(scope(request)[0]) if ("fws" in request.query or "tenant" in request.query) else (fw_param(request)["id"],)
    ws = web.WebSocketResponse(heartbeat=20)
    await ws.prepare(request)
    try: flt = parse_flt(request.query, ids[0] if len(ids) == 1 else None)
    except web.HTTPBadRequest as e:        # filtro sbagliato: lo si dice alla pagina invece di farla riconnettere all'infinito
        await ws.send_str(json.dumps({"error": e.text})); await ws.close(); return ws
    only = flt_only(request.query) if flt and len(ids) > 1 else None
    await ws.send_str(json.dumps(snapshot(ids[0], False, flt) if len(ids) == 1 else group_snapshot(list(ids), False, flt, only)))
    clients[ws] = (ids, flt, only, I.lang())
    try:
        async for _x in ws: pass
    finally:
        clients.pop(ws, None)
    return ws


# ======================= replay "macchina del tempo" =======================
REPLAY_DAYS = 30                      # quanto tiene Loki
REPLAY_SPEEDS = (1, 10, 60)

class ReplayState:
    """Stato del live ricostruito dai log salvati (stessa forma di Live)."""
    def __init__(self, fid):
        self.flows = deque(); self.recent = deque(maxlen=400); self.last_recent = []
        self.con_bytes = {}; self.wan = {"in_bps": None, "out_bps": None}
        self.stats = {"events_total": 0, "last_event": None}
        self.attacks = []

async def ws_replay(request):
    """Rilegge da Loki i log di un firewall o di un gruppo da un istante scelto, con orologio virtuale (×1, ×10, ×60).
    Ogni secondo manda lo stesso snapshot del live (con l'ora virtuale) più i blocchi da internet per il globo.
    Comandi dalla pagina: {"cmd": "pause"|"play"|"speed"|"seek", "v": ...}."""
    ids = tuple(scope(request)[0]) if ("fws" in request.query or "tenant" in request.query) else (fw_param(request)["id"],)
    ws = web.WebSocketResponse(heartbeat=20); await ws.prepare(request)
    try: flt = parse_flt(request.query, ids[0] if len(ids) == 1 else None)
    except web.HTTPBadRequest as e:
        await ws.send_str(json.dumps({"error": e.text})); await ws.close(); return ws
    only = flt_only(request.query) if flt and len(ids) > 1 else None
    fws = [F.BY_ID[i] for i in ids]
    vals = [re.escape(v) for f in fws for v in f["serials"] + f["senders"]]
    jobs = "|".join(sorted({f["type"] for f in fws}))
    q = '{job=~"' + jobs + '", log_type="Firewall"' + ((', fwkey=~`(' + "|".join(vals) + ')?`') if vals else "") + '} ' + \
        '|~ `"(sender|device_serial_id)":"(' + ("|".join(vals) or "^$") + ')"`'
    sites = []
    for f in fws:
        if f["demo"] and not demo_of(f).profile_of(f)["wan"]: continue
        lat, lon, exact = G.locate(f); sites.append({"id": f["id"], "name": f["name"], "site": f["site"], "lat": lat, "lon": lon, "exact": exact})
    now0 = time.time()
    st = {"vt": max(now0 - REPLAY_DAYS * 86400, min(now0 - 60, float(request.query.get("from") or now0 - 3600))),
          "speed": int(request.query.get("speed") or 10), "paused": False, "seek": True}
    s = await http()

    async def fetch(a, b):
        """Eventi tra a e b (secondi), in ordine; a blocchi da 5000."""
        out, cur = [], a
        while cur < b:
            p = {"query": q, "start": str(int(cur * 1e9)), "end": str(int(b * 1e9)), "limit": "5000", "direction": "forward"}
            try:
                async with s.get(f"{LOKI}/loki/api/v1/query_range", params=p) as r:
                    res = (await r.json())["data"]["result"]
            except Exception as e:
                print("replay loki:", e); break
            ent = sorted((int(ts), line) for stv in res for ts, line in stv["values"])
            for ts, line in ent:
                try: out.append((ts / 1e9, json.loads(line)))
                except ValueError: pass
            if len(ent) < 5000: break
            cur = ent[-1][0] / 1e9 + 1e-6
            if len(out) > 60000: break
        return out

    async def reader():
        async for m in ws:
            if m.type != web.WSMsgType.TEXT: continue
            try: c = json.loads(m.data)
            except ValueError: continue
            if c.get("cmd") == "pause": st["paused"] = True
            elif c.get("cmd") == "play": st["paused"] = False
            elif c.get("cmd") == "speed" and int(c.get("v") or 0) in REPLAY_SPEEDS: st["speed"] = int(c["v"])
            elif c.get("cmd") == "seek":
                t = float(c.get("v") or 0); n = time.time()
                st["vt"] = max(n - REPLAY_DAYS * 86400, min(n - 60, t)); st["seek"] = True
    rt = asyncio.create_task(reader())
    lv = {}; buf = deque(); cursor = 0.0; by_c = defaultdict(int)
    def feed(ts, ev, quiet=False):
        fid = F.fw_of(ev, ts)
        if fid not in lv: return
        L = lv[fid]; f = normalize(ev, ts, L.con_bytes)
        if not f: return
        tag_zones(fid, f)     # mappa attuale (approssimata per il passato)
        f["mac"] = D.mac_for(f["host"], ev, host_is_src=(f["dir"] != "in"), fw=fid)
        L.flows.append(f)
        if not quiet: L.recent.append(f)
        L.stats["events_total"] += 1; L.stats["last_event"] = ts
        if f["denied"] and f["dir"] in ("in", "fw") and not quiet and not (f["rz"] == "fw" or is_self(fid, f["remote"])):
            cc = (f["country"] or "").upper(); by_c[cc] += 1
            L.attacks.append({"t": ts, "c": cc, "ip": f["remote"], "port": f["dport"] or "", "fw": fid})
    try:
        while not ws.closed:
            t_tick = time.time()
            if st["seek"]:                    # salto: si riparte con la finestra di 60 s prima dell'istante scelto già piena
                st["seek"] = False; lv = {i: ReplayState(i) for i in ids}; buf.clear(); by_c.clear()
                for ts, ev in await fetch(st["vt"] - WINDOW, st["vt"]): feed(ts, ev, quiet=True)
                cursor = st["vt"]
            if not st["paused"]:
                target = min(time.time() - 5, st["vt"] + st["speed"])
                ahead = min(time.time() - 5, target + st["speed"] * 2)        # un po' di anticipo, mai oltre il presente
                while cursor < ahead - 0.5:
                    nxt = min(ahead, cursor + max(10, st["speed"] * 4))
                    buf.extend(await fetch(cursor, nxt)); cursor = nxt
                while buf and buf[0][0] <= target:
                    ts, ev = buf.popleft(); feed(ts, ev)
                st["vt"] = max(st["vt"], target)
            vt = st["vt"]
            for L in lv.values():
                L.last_recent = list(L.recent); L.recent.clear()
                while L.flows and L.flows[0]["t"] < vt - WINDOW: L.flows.popleft()
                L.wan["in_bps"] = sum(f["down"] for f in L.flows if f["dir"] in ("out", "in")) * 8 / WINDOW
                L.wan["out_bps"] = sum(f["up"] for f in L.flows if f["dir"] in ("out", "in")) * 8 / WINDOW
            try:
                snap = snapshot(ids[0], True, flt, lv=lv, now=vt) if len(ids) == 1 else group_snapshot(list(ids), True, flt, only, lv=lv, now=vt)
            except Exception as e:
                print("replay snapshot:", e); snap = {}
            att = [a for L in lv.values() for a in L.attacks]
            for L in lv.values(): L.attacks = []
            snap["replay"] = {"vt": vt, "speed": st["speed"], "paused": st["paused"], "at_end": vt >= time.time() - 10,
                              "min": time.time() - REPLAY_DAYS * 86400}
            snap["globe"] = {"sites": sites, "attacks": sorted(att, key=lambda a: a["t"])[-200:],
                             "countries": sorted(({"k": k, "v": v} for k, v in by_c.items()), key=lambda x: -x["v"])[:15]}
            await ws.send_str(json.dumps(snap))
            await asyncio.sleep(max(0.05, 1 - (time.time() - t_tick)))
    except (ConnectionResetError, asyncio.CancelledError):
        pass
    finally:
        rt.cancel()
    return ws


# ======================= API per la dashboard unica =======================
LOKI = os.environ.get("LOKI_URL", "http://loki:3100")
RANGES = {"1h": 3600, "6h": 6 * 3600, "24h": 86400, "7d": 7 * 86400}
RANGE_TTL = {"1h": 30, "6h": 60, "24h": 180, "7d": 600}   # sui periodi lunghi le query Loki costano decine di secondi
_pending = {}
_fail = [0]                # query fallite: un risultato costruito mentre ne falliva qualcuna non resta a lungo in cache
_cache = {}
_http = None

async def http():
    global _http
    if _http is None:
        _http = ClientSession(timeout=ClientTimeout(total=90))
    return _http

async def cached(key, ttl, fn):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    t = _pending.get(key)           # la stessa richiesta già in corso (query Loki lunghe): si aspetta quella
    if t is None:
        async def run():
            f0 = _fail[0]; v = await fn()
            _cache[key] = (time.time() - (max(0, ttl - 15) if _fail[0] != f0 else 0), v)
            return v
        t = _pending[key] = asyncio.ensure_future(run())
        t.add_done_callback(lambda _x: _pending.pop(key, None))
    return await asyncio.shield(t)

async def prom(q):
    s = await http()
    try:
        async with s.get(f"{PROM}/api/v1/query", params={"query": q}) as r:
            return (await r.json())["data"]["result"]
    except Exception as e:
        _fail[0] += 1; print("query fallita:", type(e).__name__, q[:100])
        return []

async def prom_range(q, secs, step):
    s = await http(); end = time.time()
    try:
        async with s.get(f"{PROM}/api/v1/query_range",
                         params={"query": q, "start": end - secs, "end": end, "step": step}) as r:
            return (await r.json())["data"]["result"]
    except Exception as e:
        _fail[0] += 1; print("query fallita:", type(e).__name__, q[:100])
        return []

async def loki(q, secs):
    s = await http(); end = time.time()
    try:
        async with s.get(f"{LOKI}/loki/api/v1/query", params={"query": q, "time": str(int(end * 1e9))}) as r:
            return (await r.json())["data"]["result"]
    except Exception as e:
        _fail[0] += 1; print("query fallita:", type(e).__name__, q[:100])
        return []

async def loki_range(q, secs, step, limit=None):
    s = await http(); end = time.time()
    p = {"query": q, "start": str(int((end - secs) * 1e9)), "end": str(int(end * 1e9)), "step": f"{step}s"}
    if limit: p.update(limit=str(limit), direction="backward")
    try:
        async with s.get(f"{LOKI}/loki/api/v1/query_range", params=p) as r:
            return (await r.json())["data"]["result"]
    except Exception as e:
        _fail[0] += 1; print("query fallita:", type(e).__name__, q[:100])
        return []

def val(res, default=None):
    try: return float(res[0]["value"][1])
    except (IndexError, KeyError, ValueError, TypeError): return default

def series(res, label=None):
    return [{"label": (r["metric"].get(label, "") if label else ""),
             "points": [[float(t), float(v)] for t, v in r["values"]]} for r in res]

def ranked(res, label, n=10):
    out = [{"k": r["metric"].get(label, "") or "–", "v": float(r["value"][1])} for r in res]
    return sorted(out, key=lambda x: -x["v"])[:n]

SCALARS = ("cpu", "mem", "disk", "swap", "mem_mb", "disk_mb", "uptime", "users", "wan_in", "wan_out", "up")
LISTS = ("services", "licenses", "license_expiry", "info", "if_in", "if_out", "if_oper", "vpn")

async def status_of(fw):
        if fw["demo"]:
            out = dict(demo_of(fw).status(fw, live[fw["id"]]))
            drv = DRV.AVAILABLE.get(fw["type"])      # gli stessi campi che dà un firewall vero
            out.setdefault("wan_if", fw["wan_if"]); out.setdefault("wan_ifs", fw["wan_ifs"])
            out.setdefault("if_re", getattr(drv, "IF_RE", "") if drv is not None else "")
            out.setdefault("source", DRV.caps(fw["type"]).get("metrics") or "")
            for k in ("services", "licenses", "interfaces"): out.setdefault(k, [])
            out.setdefault("info", {}); out.setdefault("vpn", {})
            return out
        drv = DRV.AVAILABLE.get(fw["type"])
        Q = drv.queries(fw, isel(fw)) if drv is not None and hasattr(drv, "queries") else {}
        async def q(k):
            return await prom(Q[k]) if Q.get(k) else []
        res = await asyncio.gather(*(q(k) for k in SCALARS + LISTS))
        out = {k: val(res[i]) for i, k in enumerate(SCALARS)}
        svc, lic, exp, info, rin, rout, oper, vpn = res[len(SCALARS):]
        out["services"] = sorted([{"name": r["metric"]["service"], "state": int(float(r["value"][1]))} for r in svc], key=lambda x: x["name"])
        expiry = {r["metric"].get("license"): r["metric"].get(f'sfos_license_expiry_{r["metric"].get("license")}', "") for r in exp}
        out["licenses"] = sorted([{"name": r["metric"]["license"], "state": int(float(r["value"][1])),
                                   "expiry": expiry.get(r["metric"]["license"], "")} for r in lic], key=lambda x: x["name"])
        out["info"] = drv.parse_info(info) if drv is not None and hasattr(drv, "parse_info") else {}
        ifs = {}
        for lst, key in ((rin, "in"), (rout, "out")):
            for r in lst:
                ifs.setdefault(r["metric"]["ifName"], {})[key] = float(r["value"][1])
        for r in oper:
            ifs.setdefault(r["metric"]["ifName"], {})["oper"] = int(float(r["value"][1]))
        out["interfaces"] = [{"name": k, **v} for k, v in sorted(ifs.items())]
        out["wan_if"] = fw["wan_if"]; out["wan_ifs"] = fw["wan_ifs"]
        out["if_re"] = getattr(drv, "IF_RE", "") if drv is not None else ""
        out["source"] = DRV.caps(fw["type"]).get("metrics") or ""
        out["vpn"] = {r["metric"].get("conn_name", ""): int(float(r["value"][1])) for r in vpn}
        return out

async def api_status(request):
    fw = fw_param(request)
    out = dict(await cached("status" + fw["id"], 10, lambda: status_of(fw)))
    out["bw"] = bandwidth([fw["id"]])
    return web.json_response(out)

async def api_history(request):
    fw = fw_param(request)
    rng = request.query.get("range", "24h"); secs = RANGES.get(rng, 86400)
    step = max(30, secs // 240)
    async def build():
        dm = demo_of(fw)
        if dm is not None:          # demo: storico simulato (non c'è Prometheus dietro)
            h = dm.history(fw, secs, step) if hasattr(dm, "history") else {}
            return {"range": rng, "step": step, **{k: h.get(k, []) for k in ("wan_in", "wan_out", "cpu", "mem")}}
        w = f"{max(2, step * 2 // 60)}m"
        drv = DRV.AVAILABLE.get(fw["type"])
        Q = drv.queries(fw, isel(fw), w) if drv is not None and hasattr(drv, "queries") else {}
        async def r(k): return await prom_range(Q[k], secs, step) if Q.get(k) else []
        a, b, c, d = await asyncio.gather(r("wan_in"), r("wan_out"), r("cpu"), r("mem"))
        return {"range": rng, "step": step, "wan_in": series(a), "wan_out": series(b), "cpu": series(c), "mem": series(d)}
    return web.json_response(await cached("hist" + fw["id"] + rng, 20, build))

async def api_security(request):
    fw = fw_param(request); fid = fw["id"]; flt = parse_flt(request.query, fid)
    rng = request.query.get("range", "24h"); secs = RANGES.get(rng, 86400)
    R = f"[{secs}s]"; step = max(60, secs // 96)
    FW = F.sel(fw, ', log_component=~"Firewall Rule|Conntrack"') + flt_logql(flt)
    DEN = F.sel(fw, ', log_subtype="Denied"') + flt_logql(flt)
    CF = F.sel(fw, ', log_type="Content Filtering"') + flt_logql(flt)
    async def build():
        q = await asyncio.gather(
            loki_range(f'sum by (log_component) (count_over_time({DEN}[{step}s]))', secs, step),
            loki(f'topk(10, sum by (ip) (count_over_time({DEN} | json ip="src_ip" {R})))', secs),
            loki(f'topk(10, sum by (port) (count_over_time({DEN} | json port="dst_port" {R})))', secs),
            loki(f'topk(10, sum by (h) (sum_over_time({FW} | json h="src_ip", b="bytes_received" | unwrap b {R})))', secs),
            loki(f'topk(10, sum by (app) (sum_over_time({FW} | json app="app_name", b="bytes_received" | app!="" | unwrap b {R})))', secs),
            loki(f'topk(10, sum by (c) (sum_over_time({FW} | json c="dst_country", b="bytes_received" | unwrap b {R})))', secs),
            loki(f'topk(10, sum by (cat) (count_over_time({CF} | json cat="http_category" {R})))', secs),
            loki(f'topk(10, sum by (d) (count_over_time({CF} | json d="domain" {R})))', secs),
            loki(f'sum(count_over_time({DEN}{R}))', secs),
            loki(f'sum(count_over_time({F.sel(fw)}{flt_logql(flt)} {R}))', secs),
            loki_range(F.sel(fw, ', log_type!="Firewall"') + flt_logql(flt) + ' | log_type!="Content Filtering" or log_subtype="Denied"', secs, step, limit=40),
        )
        events = []
        for st in q[10]:
            for ts, line in st["values"]:
                try: e = json.loads(line)
                except ValueError: continue
                if e.get("log_component") == "API" and f"User {fw['api_user']} " in (e.get("message") or ""):
                    continue            # le interrogazioni API della dashboard stessa
                events.append({"t": int(ts) / 1e9, "type": e.get("log_type", ""), "comp": e.get("log_component", ""),
                               "sub": e.get("log_subtype", ""), "sev": e.get("severity", ""),
                               "src": e.get("src_ip", "") or e.get("reported_ip", ""), "dst": e.get("domain") or e.get("dst_ip", ""),
                               "user": e.get("user_name", ""),
                               "msg": e.get("message") or e.get("app_name") or e.get("http_category") or e.get("signature_msg") or e.get("url", "")})
        events.sort(key=lambda e: -e["t"])
        for item in ranked(q[1], "ip") + ranked(q[3], "h"):
            ip = item["k"]
            if ip not in dns_cache: asyncio.create_task(resolve(ip))
        # col filtro il registro dispositivi non basta (non sa le porte): host per traffico direttamente dai log
        top_hosts = ranked(q[3], "h") if flt else D.top_devices(time.time() - secs, fw=fid)
        return {"range": rng, "step": step,
                "denied_series": series(q[0], "log_component"),
                "top_denied_src": ranked(q[1], "ip"), "top_denied_port": ranked(q[2], "port"),
                "top_hosts": top_hosts, "filtered": bool(flt), "top_apps": ranked(q[4], "app"), "top_countries": ranked(q[5], "c"),
                "web_categories": ranked(q[6], "cat"), "top_domains": ranked(q[7], "d"),
                "denied_total": val(q[8], 0), "events_total": val(q[9], 0), "events": events[:40],
                "names": {ip: nm for ip in {e["src"] for e in events} | {i["k"] for i in ranked(q[1], "ip") + (top_hosts if flt else [])}
                          if (nm := self_name(fid) if is_self(fid, ip) else D.name_for_ip(ip, dns_cache.get(ip, ""), fid))}}
    return web.json_response(await cached("sec" + fid + rng + flt_key(flt), RANGE_TTL.get(rng, 30), build))

_purged = set()
def purge_self_devices():
    """Toglie dal registro il traffico attribuito agli indirizzi del firewall stesso (contato come dispositivo prima di saperli)."""
    for fw in F.FWS:
        for ip in set(Z.own_ips(fw["id"])) | {fw["host"], *fw["senders"]}:
            k = D.pkey(fw["id"], ip)
            if not ip or k in _purged: continue
            _purged.add(k)
            n = sum(D.db.execute(f"DELETE FROM {t} WHERE mac=?", (k,)).rowcount for t in ("usage", "usage_app", "usage_dest"))
            if n: print(f"{fw['id']}: tolto {ip} dai dispositivi (è il firewall stesso), {n} righe")

async def zones_poller(app):
    while True:
        try:
            await Z.refresh(prom)
            Z.write_csv(lambda fid: F.BY_ID[fid]["senders"] if fid in F.BY_ID else [])
            D.flush(); purge_self_devices()
        except Exception as e: print("zone:", type(e).__name__, e)
        await asyncio.sleep(60)

# ---------- firewall muto: niente log o niente metriche da troppo tempo ----------
async def health_poller(app):
    await asyncio.sleep(30)
    while True:
        up = {}
        for fw in F.FWS:
            drv = DRV.AVAILABLE.get(fw["type"])
            Q = drv.queries(fw, isel(fw)) if fw["host"] and not fw["demo"] and drv is not None and hasattr(drv, "queries") else {}
            if Q.get("up"):
                res = await prom(Q["up"])
                up[fw["id"]] = None if not res else val(res) == 1      # nessuna serie: Prometheus non ha (ancora) il target
        try: H.check(time.time(), START_TIME, lambda fid: live[fid].stats["last_event"], lambda fid: up.get(fid))
        except Exception as e: print("controllo firewall muti:", type(e).__name__, e)
        await asyncio.sleep(30)

async def api_zones(request):
    """Zone di firewallo: interfacce e reti per zona, traffico tra zone negli ultimi WINDOW secondi (dal Live), peer WireGuard."""
    ids, _x = scope(request)
    now = time.time(); out = []
    for fid in ids:
        fw = F.BY_ID[fid]; L = live[fid]
        while L.flows and L.flows[0]["t"] < now - WINDOW: L.flows.popleft()
        mat = defaultdict(lambda: {"bytes": 0, "cids": set(), "denied": 0})
        itf = defaultdict(lambda: {"bytes": 0, "hosts": set(), "denied": 0, "cids": set()})
        for f in L.flows:
            if f["dir"] in ("in", "fw"): sz, dz = f.get("rz"), f.get("hz")
            else: sz, dz = f.get("hz"), f.get("rz")
            b = f["up"] + f["down"]; cid = f["cid"] or id(f)
            m = mat[(sz or "?", dz or "?")]; m["bytes"] += b; m["cids"].add(cid); m["denied"] += f["denied"]
            for z, d, ip in ((f.get("hz"), f.get("hd"), f["host"]), (f.get("rz"), f.get("rd"), f["remote"])):
                if not d or z == "wan" and not d: continue
                i = itf[d]; i["bytes"] += b; i["cids"].add(cid); i["denied"] += f["denied"]
                if z not in ("wan", "fw"): i["hosts"].add(ip)
        zones = {}
        for i in Z.interfaces(fid):
            st = itf.get(i["device"], {"bytes": 0, "hosts": set(), "denied": 0, "cids": set()})
            zones.setdefault(i["zone"], []).append({**i, "bps": st["bytes"] * 8 / WINDOW, "hosts": len(st["hosts"]),
                                                    "conns": len(st["cids"]), "denied": st["denied"]})
        peers = [{k: v for k, v in p.items() if k != "nets"} for p in Z.wg_peers(fid)]
        out.append({"id": fid, "name": fw["name"], "site": fw["site"], "type": fw["type"], "has_map": Z.has_map(fid), "updated": Z.updated(fid),
                    "zones": [{"zone": z, "label": Z.LABEL.get(z, z), "ifaces": zones[z]} for z in sorted(zones, key=lambda z: Z.ORDER.index(z) if z in Z.ORDER else 99)],
                    "matrix": sorted([{"src": a, "dst": b_, "chain": f"{a}2{b_}", "bps": v["bytes"] * 8 / WINDOW, "conns": len(v["cids"]), "denied": v["denied"]}
                                      for (a, b_), v in mat.items()], key=lambda x: -x["bps"]),
                    "wg": {"total": len(peers), "online": sum(p["online"] for p in peers), "peers": peers}})
    return web.json_response({"window": WINDOW, "firewalls": out})

async def rules_of(fw):
    """Regole nft del firewall (Prometheus, dallo script blueview-zones) + blocchi delle ultime 24 ore per catena (Loki)."""
    async def prom_all():
        ch, ru, hi = await asyncio.gather(prom("blueview_chain"), prom("blueview_rule_packets_total"),
                                          prom("increase(blueview_rule_packets_total[24h])"))
        return ch, ru, hi
    ch, ru, hi = await cached("rules:prom", 30, prom_all)
    mine = lambda res: [r for r in res if r["metric"].get("fw") == fw["id"]]
    chains = [r["metric"] for r in mine(ch)]
    rules = [{**r["metric"], "packets": float(r["value"][1])} for r in mine(ru)]
    hits = {}
    for r in mine(hi):
        m = r["metric"]; v = float(r["value"][1])
        if v == v: hits[(m.get("table"), m.get("chain"), m.get("handle"))] = round(v)
    async def blocks():
        den = F.sel(fw, ', log_subtype="Denied"')
        res, tot = await asyncio.gather(
            loki(f'topk(10, sum by (chain, pr, p) (count_over_time({den} | json pr="protocol", p="dst_port" [24h]))) by (chain)', 86400),
            loki(f'sum by (chain) (count_over_time({den} [24h]))', 86400))
        return ([{"chain": r["metric"].get("chain", ""), "proto": r["metric"].get("pr", ""), "port": r["metric"].get("p", ""), "n": float(r["value"][1])}
                 for r in res if r["metric"].get("chain")],
                {r["metric"].get("chain", ""): float(r["value"][1]) for r in tot})
    bl, btot = await cached("rules:blk" + fw["id"], 120, blocks)
    out = {"id": fw["id"], "name": fw["name"], "site": fw["site"], "type": fw["type"], "has_rules": bool(rules)}
    if rules: out.update(RU.analyze(chains, rules, hits, bl, PORT_NAMES, totals=btot))
    return out

async def api_rules(request):
    """Regole delle catene di firewallo (sola lettura): cosa permette ogni catena di zona, contatori, blocchi spiegati, NAT."""
    ids, _x = scope(request)
    fws = [F.BY_ID[i] for i in ids if F.BY_ID[i]["type"] == "firewallo" and not F.BY_ID[i]["demo"]]
    return web.json_response({"firewalls": await asyncio.gather(*(rules_of(f) for f in fws))})

async def api_devices(request):
    ids, _x = scope(request)
    secs = RANGES.get(request.query.get("range", "24h"), 86400)
    out = D.list_devices(time.time() - secs, ids)
    for d in out:
        if not d["mac"].startswith("ip:") and not d["alias"] and not d["hostname"] and d["ip"]:
            r = dns_cache.get(d["ip"])
            if r: d["name"] = r
            elif r is None: asyncio.create_task(resolve(d["ip"]))
    return web.json_response(out)

async def api_device(request):
    mac = request.query.get("mac", "")
    ef = embed_fw(request)
    if ef and not (mac.startswith(f"ip:{ef}/") or ef in D.dev.get(mac, {}).get("fws", set())):
        raise web.HTTPNotFound(text=_("dispositivo sconosciuto"))
    secs = RANGES.get(request.query.get("range", "24h"), 86400)
    return web.json_response(D.device_detail(mac, time.time() - secs, max(300, secs // 120)))

async def api_alias(request):
    try: body = await request.json()
    except ValueError: return web.json_response({"ok": False}, status=400)
    ok = D.set_alias(str(body.get("mac", "")), str(body.get("alias", "")))
    return web.json_response({"ok": ok}, status=200 if ok else 404)

async def api_globe(request):
    """Globo degli attacchi: sedi (con coordinate), blocchi da internet recenti e conteggio per paese nelle ultime 24 ore."""
    ids, _x = scope(request)
    since = float(request.query.get("since") or 0); now = time.time(); h = int(now // 3600)
    sites, recent, by_c = [], [], defaultdict(int)
    for fid in ids:
        fw = F.BY_ID[fid]
        if fw["demo"] and not demo_of(fw).profile_of(fw)["wan"]: continue      # firewall interno: niente internet
        lat, lon, exact = G.locate(fw)
        sites.append({"id": fid, "name": fw["name"], "site": fw["site"], "lat": lat, "lon": lon, "exact": exact, "demo": fw["demo"]})
        L = live[fid]
        recent += [a for a in L.attacks if a["t"] > max(since, now - 60)]
        for (hh, cc), n in L.att_by_hour.items():
            if hh > h - 24: by_c[cc] += n
    recent.sort(key=lambda a: a["t"])
    return web.json_response({"now": now, "sites": sites, "recent": recent[-400:],
                              "countries": sorted(({"k": k, "v": v} for k, v in by_c.items()), key=lambda x: -x["v"])[:15],
                              "total24": sum(by_c.values()), "since_start": START_TIME})

async def api_globe_period(request):
    """Globo, periodo scelto (1h/6h/24h/7d): blocchi da internet per paese e per sede, e IP più insistenti, dai log in Loki."""
    ids, _x = scope(request)
    rng = request.query.get("range", "24h"); secs = RANGES.get(rng, 86400); R_ = f"[{secs}s]"
    async def one(fw):
        BASE = F.sel(fw, ', log_subtype="Denied"') + ' | json s="src_ip"' + from_outside(fw) + ' | json c="src_country"'
        async def build():
            byc, ips, cips, cports = await asyncio.gather(
                loki(f'sum by (c) (count_over_time({BASE} {R_}))', secs),
                loki(f'topk(10, sum by (s, c) (count_over_time({BASE} {R_})))', secs),
                loki(f'topk(4, sum by (c, s) (count_over_time({BASE} {R_}))) by (c)', secs),                     # IP più insistenti per paese
                loki(f'topk(4, sum by (c, p) (count_over_time({BASE} | json p="dst_port" {R_}))) by (c)', secs))  # porte più provate per paese
            return {"byc": [(r["metric"].get("c", ""), float(r["value"][1])) for r in byc],
                    "ips": [(r["metric"].get("s", ""), r["metric"].get("c", ""), float(r["value"][1])) for r in ips],
                    "cips": [(r["metric"].get("c", ""), r["metric"].get("s", ""), float(r["value"][1])) for r in cips],
                    "cports": [(r["metric"].get("c", ""), r["metric"].get("p", ""), float(r["value"][1])) for r in cports]}
        return fw["id"], await cached("globe" + fw["id"] + rng, RANGE_TTL.get(rng, 60), build)
    fws = [F.BY_ID[i] for i in ids if not (F.BY_ID[i]["demo"] and not demo_of(F.BY_ID[i]).profile_of(F.BY_ID[i])["wan"])]
    res = await asyncio.gather(*(one(f) for f in fws))
    flows, byc, ips = [], defaultdict(float), []
    det = defaultdict(lambda: {"ips": defaultdict(float), "ports": defaultdict(float), "fws": defaultdict(float)})
    for fid, r in res:
        for c, n in r["byc"]:
            if c and c not in ("R1", "-"): flows.append({"c": c, "fw": fid, "n": n}); byc[c] += n; det[c]["fws"][fid] += n
        ips += [{"ip": ip, "c": c, "v": n, "fw": fid} for ip, c, n in r["ips"]]
        for c, ip, n in r.get("cips", []): det[c]["ips"][ip] += n
        for c, pt, n in r.get("cports", []): det[c]["ports"][pt] += n
    ips.sort(key=lambda x: -x["v"])
    top = lambda d, k: [{"k": a, "v": b} for a, b in sorted(d.items(), key=lambda x: -x[1])[:k]]
    details = {c: {"ips": top(v["ips"], 4), "ports": [{**x, "name": PORT_NAMES.get(x["k"], "")} for x in top(v["ports"], 4)],
                   "fws": top(v["fws"], 6)} for c, v in det.items() if c in byc}
    return web.json_response({"range": rng, "total": sum(byc.values()), "flows": flows, "details": details,
                              "countries": sorted(({"k": k, "v": v} for k, v in byc.items()), key=lambda x: -x["v"])[:15],
                              "ips": ips[:10]})

async def api_ipinfo(request):
    """Scheda di un IP che ci ha provato: quante volte nel periodo, su quali porte e sedi, liste di IP malevoli, nome DNS."""
    ids, _x = scope(request)
    ip = request.query.get("ip", "")
    try: ipaddress.ip_address(ip)
    except ValueError: return web.json_response({"error": _("IP non valido")}, status=400)
    rng = request.query.get("range", "24h"); secs = RANGES.get(rng, 86400); R_ = f"[{secs}s]"
    async def one(fw):
        BASE = F.sel(fw, ', log_subtype="Denied"') + f' |= `"{ip}"` | json s="src_ip" | s="{ip}"'
        async def build():
            n, ports, comp, last, chains = await asyncio.gather(
                loki(f'sum(count_over_time({BASE} {R_}))', secs),
                loki(f'topk(8, sum by (p, pr) (count_over_time({BASE} | json p="dst_port", pr="protocol" {R_})))', secs),
                loki(f'sum by (log_component) (count_over_time({BASE} {R_}))', secs),
                loki_range(BASE, secs, max(60, secs // 96), limit=1),
                loki(f'sum by (c) (count_over_time({BASE} | json c="chain" | c!="" {R_}))', secs))   # catena (zona2zona), se il driver la dà
            lt, country = None, ""
            for st in last:
                for ts, line in st["values"]:
                    lt = max(lt or 0, int(ts) / 1e9)
                    try: country = json.loads(line).get("src_country", "") or country
                    except ValueError: pass
            return {"n": val(n, 0) or 0, "ports": [(r["metric"].get("p", ""), r["metric"].get("pr", ""), float(r["value"][1])) for r in ports],
                    "comp": [(r["metric"].get("log_component", ""), float(r["value"][1])) for r in comp], "last": lt, "country": country,
                    "chains": [(r["metric"].get("c", ""), float(r["value"][1])) for r in chains if r["metric"].get("c")]}
        return fw["id"], await cached("ipinfo" + fw["id"] + rng + ip, 60, build)
    res = await asyncio.gather(*(one(F.BY_ID[i]) for i in ids))
    ports, comp, chains, fws, last, country = defaultdict(float), defaultdict(float), defaultdict(float), [], None, ""
    for fid, r in res:
        if r["n"]: fws.append({"fw": fid, "name": F.BY_ID[fid]["name"], "site": F.BY_ID[fid]["site"], "n": r["n"]})
        for p_, pr, n in r["ports"]: ports[(p_, pr)] += n
        for c, n in r["comp"]: comp[c] += n
        for c, n in r.get("chains", []): chains[c] += n
        if r["last"] and (not last or r["last"] > last): last = r["last"]
        country = country or r["country"]
    if ip not in dns_cache: await resolve(ip)
    fws.sort(key=lambda x: -x["n"])
    return web.json_response({"ip": ip, "range": rng, "total": sum(f["n"] for f in fws), "country": country, "last": last,
                              "rdns": dns_cache.get(ip, ""), "lists": S.ti_lookup(ip), "fws": fws,
                              "ports": [{"port": p_, "proto": pr, "name": PORT_NAMES.get(p_, ""), "v": n} for (p_, pr), n in sorted(ports.items(), key=lambda x: -x[1])[:8]],
                              "kinds": [{"k": k, "v": v} for k, v in sorted(comp.items(), key=lambda x: -x[1])],
                              "chains": [k for k, _v in sorted(chains.items(), key=lambda x: -x[1])]})

async def api_device_status(request):
    """Caccia all'intruso: classifica un dispositivo (conosciuto / sospetto), con nome facoltativo."""
    try: body = await request.json()
    except ValueError: return web.json_response({"ok": False}, status=400)
    mac, st = str(body.get("mac", "")), str(body.get("status", ""))
    if body.get("alias"): D.set_alias(mac, str(body["alias"]))
    ok = D.set_status(mac, st)
    if ok and st == "suspect": S.suspect_marked(D.norm_mac(mac))
    if ok and st:                       # l'allarme "nuovo dispositivo" è risolto
        S.db.execute("UPDATE alerts SET ack=1 WHERE kind='new_device' AND mac=?", (D.norm_mac(mac),))
    return web.json_response({"ok": ok}, status=200 if ok else 400)

async def api_pending(request):
    """Dispositivi da riconoscere nell'ambito richiesto (fw, gruppo o tutto se manca)."""
    ids = scope(request)[0] if ("fw" in request.query or "fws" in request.query or "tenant" in request.query) else None
    out = []
    for d in D.pending(ids)[:50]:
        det = D.device_detail(d["mac"], (d["first_seen"] or time.time()) - 3600, 3600)   # app e destinazioni sono a blocchi di un'ora
        out.append({"mac": d["mac"], "name": D.display_name(d["mac"]), "vendor": I.tr(d["vendor"]), "random": D.is_random_mac(d["mac"]),
                    "ip": d["last_ip"], "fw": d["fw"], "fws": sorted(d["fws"]), "hostname": d["hostname"],
                    "first_seen": d["first_seen"], "last_seen": d["last_seen"],
                    "dests": [x["k"] for x in det["dests"][:6]], "apps": [x["k"] for x in det["apps"][:4]],
                    "demo": bool(F.BY_ID.get(d["fw"], {}).get("demo"))})
    return web.json_response({"count": len(D.pending(ids)), "items": out})

async def api_import_leases(request):
    fw = fw_param(request)
    text = await request.text()
    if len(text) > 2_000_000: return web.json_response({"ok": False}, status=413)
    return web.json_response({"ok": True, **D.import_leases(text, fw["id"])})

def from_outside(fw):
    """Stadi LogQL (dopo | json s="src_ip"): mittente su internet e NON il firewall stesso. I suoi pacchetti in uscita
    bloccati (es. NTP o DNS del firewall verso internet) non sono attacchi: li riconosce la zona "fw" scritta da Vector
    (firewallo, vale anche per l'IP PPPoE che cambia) e, per gli altri driver, gli indirizzi noti del firewall."""
    own = sorted({fw["host"], *fw["senders"], *Z.own_ips(fw["id"])} - {""})
    return f' | {PUBLIC_SRC} | json sz="src_zone" | sz!="fw"' + (' | s!~`^(' + "|".join(re.escape(i) for i in own) + ')$`' if own else "")

PUBLIC_SRC = "s!~`(10\\.|192\\.168\\.|172\\.(1[6-9]|2[0-9]|3[01])\\.|100\\.(6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7])\\.|127\\.|169\\.254\\.|f[cd]|fe80).*`"
PORT_NAMES = {"21": "FTP", "22": "SSH", "23": "Telnet", "25": "SMTP", "53": "DNS", "80": "HTTP", "110": "POP3", "123": "NTP",
              "135": "RPC", "137": "NetBIOS", "139": "NetBIOS", "143": "IMAP", "161": "SNMP", "443": "HTTPS", "445": "SMB",
              "500": "IPsec IKE", "1194": "OpenVPN", "1433": "SQL Server", "1723": "PPTP", "1900": "UPnP", "3306": "MySQL",
              "3389": "RDP", "4444": "Admin firewall", "4500": "IPsec NAT-T", "5060": "SIP", "5432": "PostgreSQL", "5900": "VNC",
              "6379": "Redis", "8080": "HTTP alt", "8443": "HTTPS alt", "8291": "MikroTik", "9200": "Elasticsearch", "27017": "MongoDB"}
SVC_PORTS = {v.lower().replace(" ", ""): k for k, v in PORT_NAMES.items()}

def flt_only(qs):
    """?pffws=a,b: il filtro porta/protocollo vale solo per questi firewall (assente = per tutti)."""
    v = {x for x in (qs.get("pffws") or "").split(",") if x}
    return frozenset(v) or None

def parse_flt(qs, fid=None):
    """Filtro per porta di destinazione e protocollo: ?port=443,8000-8100,ssh&proto=tcp -> ((intervalli), "TCP") o None.
    Con fid e ?pffws=..., None se il filtro non riguarda quel firewall."""
    proto = (qs.get("proto") or "").strip().upper()
    if proto not in ("TCP", "UDP", "ICMP"): proto = ""
    rngs = []
    for tok in re.split(r"[\s,;]+", (qs.get("port") or "").strip()):
        if not tok: continue
        m = re.fullmatch(r"(\d{1,5})(?:-(\d{1,5}))?", SVC_PORTS.get(tok.lower(), tok))
        if not m or int(m[2] or m[1]) > 65535: raise web.HTTPBadRequest(text=_("porta non valida: {x}", x=tok))
        a, b = sorted((int(m[1]), int(m[2] or m[1])))
        rngs.append((a, b))
    zone = (qs.get("zone") or "").strip().lower()
    if zone and not re.fullmatch(r"[a-z]+(2[a-z]+|/[\w.@:-]+)?", zone): raise web.HTTPBadRequest(text=_("zona non valida: {x}", x=zone))
    only = flt_only(qs)
    if fid and only and fid not in only and not zone: return None
    if fid and only and fid not in only: rngs, proto = [], ""      # porta/protocollo solo su altri firewall; la zona vale qui
    return (tuple(rngs), proto, zone) if rngs or proto or zone else None

def flt_match(flt, f):
    """Un evento del live (normalize) rispetta il filtro?"""
    if not flt: return True
    rngs, proto, zone = flt
    if zone and "/" not in zone and "2" in zone:       # catena: lan2wan
        if f.get("chain") != zone: return False
    elif zone:
        z, _x, dev = zone.partition("/")
        if not ((f.get("hz") == z and (not dev or f.get("hd") == dev)) or (f.get("rz") == z and (not dev or f.get("rd") == dev))): return False
    if proto and (f.get("proto") or "").upper() != proto: return False
    if not rngs: return True
    try: p = int(f.get("dport") or "")
    except (TypeError, ValueError): return False
    return any(a <= p <= b for a, b in rngs)

def flt_logql(flt):
    """Lo stesso filtro come stadi di pipeline LogQL (da mettere dopo il selettore)."""
    if not flt: return ""
    rngs, proto, zone = flt
    s = ""
    if zone and "/" not in zone and "2" in zone:          # catena: etichetta di Loki (firewallo)
        s += f' | chain="{zone}"'
    if not rngs and not proto and not (zone and ("/" in zone or "2" not in zone)): return s
    s += ' | json fport="dst_port", fproto="protocol", fsz="src_zone", fdz="dst_zone", fsi="src_if", fdi="dst_if"'
    if zone and ("/" in zone or "2" not in zone):
        z, _x, dev = zone.partition("/")
        s += f' | (fsz="{z}"' + (f' and fsi="{dev}"' if dev else "") + f') or (fdz="{z}"' + (f' and fdi="{dev}"' if dev else "") + ")"
    if proto: s += f' | fproto=~"(?i){proto}"'
    if rngs: s += " | " + " or ".join(f'fport="{a}"' if a == b else f'(fport>={a} and fport<={b})' for a, b in rngs)
    return s + ' | __error__=""'

def flt_key(flt):
    return "" if not flt else ",".join(f"{a}-{b}" for a, b in flt[0]) + "/" + flt[1] + "/" + flt[2]


# ---------- mappa dei servizi: chi parla con chi (driver che danno un nome e un gruppo alle due estremità) ----------
SVC_MAX_EDGES = 300

def services_map(rows):
    """Righe di Loki (s, sz, d, dz, p, sub, r -> conteggio) -> nodi raggruppati e collegamenti con porte e regole."""
    nodes, edges = {}, {}
    for r in rows:
        m, n = r["metric"], float(r["value"][1])
        s, d = m.get("s") or "", m.get("d") or ""
        if not s or not d or s == d: continue
        try:
            if ipaddress.ip_address(d).is_multicast: continue        # annunci multicast (IPv6, mDNS...): rumore
        except ValueError: pass
        for name, grp in ((s, m.get("sz") or ""), (d, m.get("dz") or "")):
            nd = nodes.setdefault(name, {"id": name, "group": "", "out": 0, "in": 0, "denied_out": 0, "denied_in": 0})
            if grp and not nd["group"]: nd["group"] = "internet" if grp == "WAN" else grp
        denied = m.get("sub") == "Denied"
        e = edges.setdefault((s, d), {"src": s, "dst": d, "allowed": 0, "denied": 0, "ports": {}, "rules": {}})
        e["denied" if denied else "allowed"] += n
        pp = e["ports"].setdefault(m.get("p") or "", {"allowed": 0, "denied": 0})
        pp["denied" if denied else "allowed"] += n
        if m.get("r"): e["rules"][m["r"]] = e["rules"].get(m["r"], 0) + n
        nodes[s]["denied_out" if denied else "out"] += n; nodes[d]["denied_in" if denied else "in"] += n
    for nd in nodes.values():
        if not nd["group"]: nd["group"] = "internet" if nd["id"] == "internet" else "–"
    out = sorted(edges.values(), key=lambda e: -(e["allowed"] + e["denied"] * 3))[:SVC_MAX_EDGES]
    for e in out:
        e["ports"] = [{"port": p, **v} for p, v in sorted(e["ports"].items(), key=lambda x: -(x[1]["allowed"] + x[1]["denied"]))]
        e["rules"] = [{"rule": k, "n": v} for k, v in sorted(e["rules"].items(), key=lambda x: -x[1])]
    used = {e["src"] for e in out} | {e["dst"] for e in out}
    return {"nodes": [n for n in nodes.values() if n["id"] in used], "edges": out}

async def api_services(request):
    fw = fw_param(request)
    rng = request.query.get("range", "1h"); secs = RANGES.get(rng, 3600)
    if not DRV.caps(fw["type"]).get("servicemap"):
        return web.json_response({"range": rng, "nodes": [], "edges": [], "available": False})
    q = ("sum by (s, sz, d, dz, p, sub, r) (count_over_time(" + F.sel(fw, ', log_type="Firewall"') +
         ' | json s="src_hostname", sz="src_zone", szt="src_zone_type", d="dst_hostname", dz="dst_zone", dzt="dst_zone_type",'
         ' sip="src_ip", dip="dst_ip", p="dst_port", r="fw_rule_name" | __error__=""'
         ' | label_format sub="{{.log_subtype}}",'
         ' d=`{{ if .d }}{{ .d }}{{ else if eq .dzt "WAN" }}internet{{ else }}{{ .dip }}{{ end }}`,'
         ' dz=`{{ if .dz }}{{ .dz }}{{ else if eq .dzt "WAN" }}WAN{{ end }}`,'
         ' s=`{{ if .s }}{{ .s }}{{ else if eq .szt "WAN" }}internet{{ else }}{{ .sip }}{{ end }}`,'
         f' sz=`{{{{ if .sz }}}}{{{{ .sz }}}}{{{{ else if eq .szt "WAN" }}}}WAN{{{{ end }}}}` [{secs}s]))')
    async def build():
        return {"range": rng, "available": True, **services_map(await loki(q, secs))}
    return web.json_response(await cached("svc" + fw["id"] + rng, RANGE_TTL.get(rng, 30), build))


async def api_attacks(request):
    fw = fw_param(request); flt = parse_flt(request.query, fw["id"])
    rng = request.query.get("range", "24h"); secs = RANGES.get(rng, 86400)
    R_ = f"[{secs}s]"; step = max(60, secs // 96)
    ipf = request.query.get("ip", "")
    try: ipaddress.ip_address(ipf)
    except ValueError: ipf = ""
    SEL = F.sel(fw, ', log_subtype="Denied"') + flt_logql(flt) + ' | json s="src_ip"' + (f' | s="{ipf}"' if ipf else "")
    BASE = SEL + from_outside(fw)
    async def build():
        q = await asyncio.gather(
            loki_range(f'sum by (log_component) (count_over_time({BASE} [{step}s]))', secs, step),
            loki(f'topk(15, sum by (s, c) (count_over_time({BASE} | json c="src_country" {R_})))', secs),
            loki(f'topk(12, sum by (p) (count_over_time({BASE} | json p="dst_port" {R_})))', secs),
            loki(f'topk(10, sum by (c) (count_over_time({BASE} | json c="src_country" {R_})))', secs),
            loki(f'sum by (log_component) (count_over_time({BASE} {R_}))', secs),
            loki_range(f'{BASE}', secs, step, limit=30),
        )
        attackers = []
        for r in q[1]:
            ip = r["metric"].get("s", ""); attackers.append({"ip": ip, "country": r["metric"].get("c", ""), "v": float(r["value"][1]),
                                                             "lists": S.ti_lookup(ip), "name": dns_cache.get(ip, "")})
            if ip not in dns_cache: asyncio.create_task(resolve(ip))
        attackers.sort(key=lambda x: -x["v"])
        ports = [{"k": (r["metric"].get("p") or "–"), "name": PORT_NAMES.get(r["metric"].get("p", ""), ""), "v": float(r["value"][1])} for r in q[2]]
        ports.sort(key=lambda x: -x["v"])
        recent = []
        for st in q[5]:
            for ts, line in st["values"]:
                try: e = json.loads(line)
                except ValueError: continue
                recent.append({"t": int(ts) / 1e9, "comp": e.get("log_component", ""), "src": e.get("src_ip", ""), "country": e.get("src_country", ""),
                               "dst": e.get("dst_ip", ""), "port": e.get("dst_port", ""), "proto": e.get("protocol", ""),
                               "msg": e.get("message") or e.get("signature_msg") or e.get("app_name") or ""})
        recent.sort(key=lambda x: -x["t"])
        by_comp = {r["metric"].get("log_component", ""): float(r["value"][1]) for r in q[4]}
        return {"range": rng, "step": step, "series": series(q[0], "log_component"), "attackers": attackers[:15],
                "ports": ports, "countries": ranked(q[3], "c"), "by_comp": by_comp, "total": sum(by_comp.values()), "recent": recent[:30]}
    return web.json_response(await cached("att" + fw["id"] + rng + flt_key(flt) + ipf, RANGE_TTL.get(rng, 30), build))

async def api_config(request):
    st = CS.state(fw_param(request)["id"])
    checks = [{**c, **{k: I.tr(c[k]) for k in ("title", "why", "fix") if c.get(k)}} for c in st["checks"]]   # testi dei controlli nella lingua di chi guarda
    return web.json_response({"fetched": st["fetched"], "error": I.tr(st["error"]), "denied": st["denied"],
                              "checks": checks, **st["data"]})

async def api_alerts(request):
    ids, _x = scope(request)
    secs = RANGES.get(request.query.get("range", "24h"), 86400)
    al = S.list_alerts(time.time() - secs, ids)
    for a in al:
        if a["remote"] and not a["remote_name"]:
            a["remote_name"] = domain_by_ip.get(a["remote"]) or dns_cache.get(a["remote"]) or ""
    open_ = [a for a in al if not a["ack"]]
    return web.json_response({"alerts": al, "open": {str(k): sum(1 for a in open_ if a["severity"] == k) for k in (1, 2, 3)},
                              "lists": S.status(), "geoip": {**GEO.status, "error": I.tr(GEO.status.get("error"))}})

async def api_alerts_ack(request):
    try: body = await request.json()
    except ValueError: return web.json_response({"ok": False}, status=400)
    S.ack(ids=body.get("ids"), all_=bool(body.get("all")), fw=scope(request)[0])
    return web.json_response({"ok": True})

async def api_tenant(request):
    """Mappa del tenant: firewall, reti, tunnel VPN e traffico dell'ultimo minuto su ogni collegamento."""
    t = request.query.get("t", "")
    sel = [i for i in request.query.get("fws", "").split(",") if i in F.BY_ID]
    fws = [F.BY_ID[i] for i in sel] if sel else [f for f in F.FWS if (f["tenant"] or "") == t]
    if not fws: raise web.HTTPNotFound(text=_("tenant sconosciuto"))
    t = fws[0]["tenant"]; key = ",".join(f["id"] for f in fws)
    async def build():
        sts = await asyncio.gather(*(cached("status" + f["id"], 10, lambda f=f: status_of(f)) for f in fws))
        topo = T.build([f["id"] for f in fws], live, {f["id"]: s for f, s in zip(fws, sts)}, WINDOW, t)
        opens = S.open_counts(time.time() - 86400)
        for f in topo["firewalls"]:
            f["alerts"] = opens.get(f["id"], {})
        return topo
    return web.json_response(await cached("tenant" + key, 1, build))

_alert_lv = {}
def alert_levels(fid):
    c = _alert_lv.get(fid)
    if not c or time.time() - c[0] > 5:
        c = _alert_lv[fid] = (time.time(), S.active_levels(time.time() - 86400, fid))
    return c[1]

async def api_firewalls(request):
    """Panoramica: tutti i firewall con lo stato essenziale."""
    async def build():
        sts = await asyncio.gather(*(status_of(fw) for fw in F.FWS))
        opens = S.open_counts(time.time() - 86400)
        out = []
        for fw, st in zip(F.FWS, sts):
            L = live[fw["id"]]; cs = CS.state(fw["id"])
            chk = {str(k): sum(1 for c in cs["checks"] if c["severity"] == k) for k in (1, 2, 3)}
            snap_now = time.time()
            recent = [f for f in L.flows if f["t"] >= snap_now - WINDOW]
            out.append({**{k: v for k, v in F.public()[F.FWS.index(fw)].items()},
                        "snmp_up": bool(st.get("up")), "cpu": st.get("cpu"), "mem": st.get("mem"), "disk": st.get("disk"),
                        "uptime": st.get("uptime"), "wan_in": st.get("wan_in"), "wan_out": st.get("wan_out"),
                        "firmware": (st.get("info") or {}).get("firmware", ""), "model": (st.get("info") or {}).get("device_type", ""),
                        "services_down": sum(1 for s in st.get("services", []) if s["state"] in (1, 4, 5, 6)),
                        "last_log": L.stats["last_event"], "hosts": len({f["host"] for f in recent if f["dir"] != "fw"}),
                        "conns": len({f["cid"] or id(f) for f in recent}), "denied": sum(f["denied"] for f in recent),
                        "alerts": opens.get(fw["id"], {}), "checks": chk, "config_at": cs["fetched"], "config_error": cs["error"]})
        unk = [{"sender": k, **v} for k, v in F.unknown.items() if time.time() - v["last"] < 86400]
        return {"firewalls": out, "unknown": unk}
    data = await cached("fleet", 5, build)
    ef = embed_fw(request)
    if ef: data = {"firewalls": [f for f in data["firewalls"] if f["id"] == ef], "unknown": []}
    return web.json_response(data)

# ---------- Gestione: aggiungere firewall, clienti e sedi (solo admin) ----------
def bv_address():
    """Indirizzo di BlueView da scrivere nella configurazione dei firewall (modificabile nella procedura)."""
    return (os.environ.get("BLUEVIEW_HOST") or "").strip()

async def api_manage(request):
    now = time.time()
    unk = sorted(({"sender": k, **v} for k, v in F.unknown.items() if now - v["last"] < 7 * 86400 and k != "?"), key=lambda x: -x["last"])
    return web.json_response({"writable": F.writable(), "bv": bv_address(), "types": M.types(), "tree": M.tree(), "unknown": unk,
                              "pairs": [{**p, "fw_name": (F.BY_ID.get(p["fw"]) or {}).get("name", p["fw"])} for p in P.public()],
                              "env_origins": (os.environ.get("BLUEVIEW_FRAME_ORIGINS") or "").split(),
                              "manual": [{"fw": r["id"], "fw_name": (F.BY_ID.get(r["id"]) or {}).get("name", r["id"]), "env": r["embed_key_env"],
                                          "active": bool((F.BY_ID.get(r["id"]) or {}).get("embed_key"))}
                                         for r in F.read_raw() if isinstance(r, dict) and r.get("embed_key_env") and r.get("id") in F.BY_ID]})

async def api_manage_steps(request):
    q = request.query
    typ = q.get("type", F.DEFAULT_TYPE)
    host = M._ip_or_host(q.get("host", "").strip()) or ""
    bv = M._ip_or_host(q.get("bv", "").strip()) or bv_address() or "BV"
    return web.json_response({"steps": M.setup_steps({"type": typ, "host": host}, bv)})

async def api_manage_probe(request):
    try: body = await request.json()
    except ValueError: return web.json_response({"ok": False}, status=400)
    d = DRV.AVAILABLE.get(str(body.get("type") or F.DEFAULT_TYPE))
    host = M._ip_or_host(str(body.get("host") or "").strip())
    if d is None or not hasattr(d, "probe"): return web.json_response({"ok": None})
    if not host: return web.json_response({"ok": False, "error": _("indirizzo IP o nome non valido")})
    return web.json_response(await d.probe(await http(), {"host": host}))

async def api_manage_add(request):
    try: body = await request.json()
    except ValueError: return web.json_response({"ok": False}, status=400)
    r, err = M.add(body if isinstance(body, dict) else {})
    if err: return web.json_response({"ok": False, "errors": err}, status=400)
    print(f"gestione: {(request.get('user') or {}).get('u', '?')} aggiunge il firewall {r['id']} ({r['type']}, {r.get('tenant', '')} / {r['site']})")
    return web.json_response({"ok": True, "fw": r, "env": M.env_lines(r)})

def _who(request):
    return (request.get("user") or {}).get("u", "?")

async def _body(request):
    try: body = await request.json()
    except ValueError: return {}
    return body if isinstance(body, dict) else {}

async def api_manage_fw(request):
    f = M.form_of(request.query.get("fw", ""))
    if f is None: raise web.HTTPNotFound(text=_("firewall sconosciuto"))
    return web.json_response(f)

async def api_manage_update(request):
    body = await _body(request); fid = str(body.get("id") or "")
    r, err = M.update(fid, body)
    if err: return web.json_response({"ok": False, "errors": err}, status=400)
    print(f"gestione: {_who(request)} modifica il firewall {fid} ({r.get('tenant', '')} / {r.get('site', '')})")
    return web.json_response({"ok": True, "fw": r})

async def api_manage_delete(request):
    body = await _body(request); fid = str(body.get("id") or "")
    ok, err = M.remove(fid)
    if err: return web.json_response({"ok": False, "errors": err}, status=400)
    P.remove_fw(fid); live.pop(fid, None)
    print(f"gestione: {_who(request)} toglie il firewall {fid}")
    return web.json_response({"ok": True})

async def api_manage_rename(request):
    body = await _body(request)
    n, err = M.rename_group(body)
    if err: return web.json_response({"ok": False, "errors": err}, status=400)
    what = f"la sede {body.get('site')}" if body.get("site") else "il cliente"
    print(f"gestione: {_who(request)} rinomina {what} di {body.get('tenant')!r} in {body.get('new')!r} ({n} firewall)")
    return web.json_response({"ok": True, "n": n})

async def api_manage_check(request):
    """Semafori dopo l'aggiunta: arrivano i log? si leggono le metriche? risponde l'API?"""
    fw = F.BY_ID.get(request.query.get("fw", ""))
    if not fw: raise web.HTTPNotFound(text=_("firewall sconosciuto"))
    caps = DRV.caps(fw["type"])
    last = live[fw["id"]].stats["last_event"]
    out = {"logs": {"ok": bool(last), "last": last}}
    if caps.get("metrics"):
        st = await status_of(fw)
        out["metrics"] = {"ok": bool(st.get("up")), "source": caps.get("metrics")}
    if F.has_api(fw):
        cs = CS.state(fw["id"])
        out["api"] = {"ok": bool(cs["fetched"]) and not cs["error"], "error": cs["error"] or ""}
    return web.json_response(out)

# ---------- applicazioni collegate (/pair): chiave della cornice creata da BlueView, con il consenso dell'admin ----------
def frame_origins():
    """Chi può mostrare BlueView in una cornice: BLUEVIEW_FRAME_ORIGINS (.env) più le applicazioni collegate."""
    return sorted(set((os.environ.get("BLUEVIEW_FRAME_ORIGINS") or "").split()) | set(P.all_origins()))

NO_FRAME = ("/login", "/logout", "/auth/", "/pair", "/api/pair/")
async def set_frame_policy(request, response):
    """frame-ancestors lo mette flowviz (non più Caddy), così un'applicazione collegata vale subito, senza riavvio.
    Login e consenso non si possono mai mettere in una cornice (niente clic estorti)."""
    o = [] if request.path.startswith(NO_FRAME) else frame_origins()
    response.headers["Content-Security-Policy"] = "frame-ancestors " + (" ".join(o) if o else "'none'")

async def pair_page(request):
    with open(os.path.join(STATIC, "pair.html"), encoding="utf-8") as f:
        html = f.read().replace("<!--I18N-->", I.page_script(I.lang()))
    return web.Response(text=html, content_type="text/html", headers={"Cache-Control": "no-store"})

def _pair_req(qs):
    from urllib.parse import parse_qs
    q = {k: v[0] for k, v in parse_qs(qs or "", keep_blank_values=True).items()}
    return P.check(q, [f for f in F.FWS if not f["demo"]])

async def api_pair_check(request):
    d, err = _pair_req(request.query_string)
    fws = [{"id": f["id"], "name": f["name"], "tenant": f["tenant"], "site": f["site"]} for f in F.FWS if not f["demo"]]
    return web.json_response({**{k: d[k] for k in ("app", "origin", "match", "plain_http")}, "errors": err, "fws": fws})

async def api_pair_allow(request):
    try: body = await request.json()
    except ValueError: return web.json_response({"error": _("richiesta non valida")}, status=400)
    d, err = _pair_req(str(body.get("q") or ""))
    fw = F.BY_ID.get(str(body.get("fw") or ""))
    if err or not fw or fw["demo"]: return web.json_response({"error": _("Richiesta di collegamento non valida.")}, status=400)
    who = (request.get("user") or {}).get("u", "?")
    key = P.add(fw["id"], d["origin"], d["app"], who)
    print(f"collegamento: {who} collega {d['app']} ({d['origin']}) al firewall {fw['id']}")
    return web.json_response({"redirect": P.redirect(d["back"], d["state"], id=fw["id"], key=key)})

async def api_pair_deny(request):
    try: body = await request.json()
    except ValueError: return web.json_response({"error": _("richiesta non valida")}, status=400)
    d, err = _pair_req(str(body.get("q") or ""))
    if err: return web.json_response({"error": _("Richiesta di collegamento non valida.")}, status=400)
    return web.json_response({"redirect": P.redirect(d["back"], d["state"], error="denied")})

async def api_manage_unembed(request):
    """Scollega un collegamento fatto a mano: toglie embed_key_env dalla voce del firewall (la riga in .env resta, inutile).
    Le cornici aperte con quella chiave si chiudono (la sessione porta l'impronta della chiave)."""
    try: body = await request.json()
    except ValueError: return web.json_response({"ok": False}, status=400)
    if not F.writable(): return web.json_response({"ok": False, "error": _("firewalls.json non è scrivibile da BlueView: vedi la guida (permessi del file)")}, status=400)
    fid, lst, ok = str(body.get("fw") or ""), F.read_raw(), False
    for r in lst:
        if isinstance(r, dict) and r.get("id") == fid and r.pop("embed_key_env", None): ok = True
    if ok:
        F.save_raw(lst); F.reload()
        print(f"collegamento: {(request.get('user') or {}).get('u', '?')} scollega la chiave a mano del firewall {fid}")
    return web.json_response({"ok": ok})

async def api_pair_remove(request):
    try: body = await request.json()
    except ValueError: return web.json_response({"ok": False}, status=400)
    ok = P.remove(str(body.get("fw") or ""), str(body.get("origin") or ""))
    if ok: print(f"collegamento: {(request.get('user') or {}).get('u', '?')} scollega {body.get('origin')} dal firewall {body.get('fw')}")
    return web.json_response({"ok": ok})

async def api_backup(request):
    """Archivio di backup da scaricare (solo admin): devices.db + firewalls.json."""
    data = await asyncio.get_running_loop().run_in_executor(None, B.archive)
    name = time.strftime("blueview-backup-%Y%m%d-%H%M.tar.gz")
    return web.Response(body=data, content_type="application/gzip",
                        headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})

async def api_maint(request):
    """Stato delle attività automatiche: backup notturno, database dei paesi, liste di IP malevoli."""
    return web.json_response({"backup": {**B.status, "error": I.tr(B.status.get("error")), "keep": B.KEEP, "hour": B.HOUR},
                              "geoip": {**GEO.status, "error": I.tr(GEO.status.get("error"))}, "lists": S.status()})

async def device_maintenance(app):
    n = 0
    while True:
        await asyncio.sleep(30)
        try:
            D.flush(); n += 1
            if n % 2880 == 1: D.prune()
        except Exception as e:
            print("flush error:", e)

async def replay(q, end_all, handler):
    """Rilegge da Loki in ordine cronologico gli ultimi 30 giorni di log fino a end_all."""
    total = 0
    s = await http()
    start = end_all - 30 * 86400
    while start < end_all:
        end = min(start + 3600, end_all)
        cur = start
        while True:
            p = {"query": q, "start": str(int(cur * 1e9)), "end": str(int(end * 1e9)), "limit": "5000", "direction": "forward"}
            try:
                async with s.get(f"{LOKI}/loki/api/v1/query_range", params=p) as r:
                    res = (await r.json())["data"]["result"]
            except Exception as e:
                print("backfill error:", e); await asyncio.sleep(5); continue
            entries = sorted((int(ts), line) for st in res for ts, line in st["values"])
            for ts, line in entries:
                try: ev = json.loads(line)
                except ValueError: continue
                handler(ev, ts / 1e9)
                total += 1
            if len(entries) < 5000: break
            cur = entries[-1][0] / 1e9 + 1e-6
        start = end
        await asyncio.sleep(0)
    return total

async def backfill(app):
    """Una sola volta per firewall: ricostruisce registro dispositivi e allarmi dai log già presenti in Loki."""
    end_all = START_TIME
    for fw in F.FWS:
        fid = fw["id"]
        if fw["demo"]: continue
        q = F.sel(fw)
        if not D.get_meta(f"backfilled:{fid}"):
            cstate = {}
            def h_dev(ev, t):
                D.learn(ev, t, fid)
                f = normalize(ev, t, cstate)
                if f: D.account(f, D.mac_for(f["host"], ev, host_is_src=(f["dir"] != "in"), fw=fid), t, is_private, fid)
            n = await replay(q, end_all, h_dev)
            D.flush(); D.set_meta(f"backfilled:{fid}", int(end_all)); print(f"backfill dispositivi {fid}: {n} eventi")
        if not D.get_meta(f"alerts_backfilled:{fid}"):
            for _x in range(60):                      # aspetta che le liste di IP malevoli siano scaricate
                if all(v.get("entries") for v in S.ti_status.values()) and len(S.ti_status) == len(S.TI_LISTS): break
                await asyncio.sleep(2)
            cstate = {}
            def h_alert(ev, t):
                f = normalize(ev, t, cstate)
                mac = D.mac_for(f["host"], ev, host_is_src=(f["dir"] != "in"), fw=fid) if f else D.mac_for(ev.get("src_ip", ""), ev, fw=fid)
                S.inspect(ev, f, mac, t, is_private, fw=fid)
            n = await replay(q, end_all, h_alert)
            D.set_meta(f"alerts_backfilled:{fid}", int(end_all)); print(f"backfill allarmi {fid}: {n} eventi")
    D.on_new = S.new_device

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")

def asset_version():
    """Versione dei file della pagina (cambia a ogni modifica): ?v= nei link, così il browser non usa copie vecchie."""
    return str(int(max(os.path.getmtime(os.path.join(dp, f)) for dp, _x, fs in os.walk(STATIC) for f in fs if f.endswith((".js", ".css", ".html")))))

async def index(request):
    with open(os.path.join(STATIC, "index.html"), encoding="utf-8") as f:
        html = f.read().replace("{{V}}", asset_version()).replace("{{LANG}}", I.lang()).replace("<!--I18N-->", I.page_script(I.lang()))
    return web.Response(text=html, content_type="text/html", headers={"Cache-Control": "no-cache"})

async def loki_push(events, now, job="demo"):
    """Scrive in Loki i log simulati della demo, con le stesse etichette di Vector (job = tipo del driver)."""
    streams = defaultdict(list)
    for e in events:
        lab = (e.get("log_type", "unknown"), e.get("log_component", "unknown"), e.get("log_subtype", "unknown"), e.get("severity", "unknown"),
               e.get("device_serial_id") or e.get("sender", ""))
        streams[lab].append([str(int(now * 1e9) + len(streams[lab])), json.dumps(e, separators=(",", ":"))])
    body = {"streams": [{"stream": {"job": job, "log_type": a, "log_component": b, "log_subtype": c, "severity": d, "fwkey": k}, "values": v}
                        for (a, b, c, d, k), v in streams.items()]}
    s = await http()
    async with s.post(f"{LOKI}/loki/api/v1/push", json=body) as r:
        if r.status >= 300: print("loki push demo:", r.status, (await r.text())[:200])

def demo_housekeeping():
    """Cancella i dati delle demo tolte da firewalls.json; prepara configurazione simulata per quelle attive."""
    now_demo = [f["id"] for f in F.FWS if f["demo"]]
    old = json.loads(D.get_meta("demo_fws") or "[]")
    for fid in old:
        if fid in now_demo: continue
        macs = [r[0] for r in D.db.execute("SELECT mac FROM devices WHERE fw=?", (fid,))]
        for m in macs:
            for t in ("devices", "ip_history", "usage", "usage_app", "usage_dest"): D.db.execute(f"DELETE FROM {t} WHERE mac=?", (m,))
            D.dev.pop(m, None)
        for t in ("usage", "usage_app", "usage_dest"): D.db.execute(f"DELETE FROM {t} WHERE mac LIKE ?", (f"ip:{fid}/%",))
        D.db.execute("DELETE FROM alerts WHERE fw=?", (fid,)); D.db.execute("DELETE FROM meta WHERE k LIKE ?", (f"%:{fid}",))
        print(f"demo {fid} rimossa: cancellati {len(macs)} dispositivi e i suoi allarmi")
    D.set_meta("demo_fws", json.dumps(now_demo))
    for typ, dm in DEMOS.items():
        if hasattr(dm, "setup_configs"):     # configurazione simulata (Configurazione, nomi)
            dm.setup_configs([F.BY_ID[fid] for fid in now_demo if F.BY_ID[fid]["type"] == typ])

async def start_bg(app):
    F.write_prom_targets()
    demo_housekeeping()
    for typ, dm in DEMOS.items():
        dm.PROFILE_FW.update({f["demo_profile"]: f for f in F.FWS if f["demo"] and f["type"] == typ and f["demo_profile"]})
        push = functools.partial(loki_push, job=typ)
        for fw in F.FWS:
            if fw["demo"] and fw["type"] == typ: app["demo_" + fw["id"]] = asyncio.create_task(dm.Demo(fw, process, push).run())
    app["t1"] = asyncio.create_task(pusher(app))
    app["t2"] = asyncio.create_task(wan_poller(app))
    app["t3"] = asyncio.create_task(device_maintenance(app))
    app["t4"] = asyncio.create_task(backfill(app))
    app["t5"] = asyncio.create_task(S.refresh_lists(await http()))
    app["drv"] = [asyncio.create_task(c) for c in DRV.background(await http())]     # es. configurazione via API (driver che ce l'hanno)
    app["t7"] = asyncio.create_task(zones_poller(app))
    app["t8"] = asyncio.create_task(health_poller(app))
    app["t9"] = asyncio.create_task(GEO.loop(await http()))
    app["t10"] = asyncio.create_task(B.loop())

app = web.Application(client_max_size=32 * 1024 * 1024)
app.add_routes([web.get("/", index), web.get("/api/status", api_status), web.get("/api/history", api_history), web.get("/api/security", api_security),
                web.get("/api/devices", api_devices), web.get("/api/device", api_device), web.post("/api/device/alias", api_alias), web.post("/api/device/status", api_device_status), web.get("/api/pending", api_pending), web.get("/ws/replay", ws_replay), web.get("/api/globe", api_globe), web.get("/api/globe/period", api_globe_period), web.get("/api/ipinfo", api_ipinfo),
                web.post("/api/import-leases", api_import_leases),
                web.get("/api/alerts", api_alerts), web.get("/api/attacks", api_attacks), web.get("/api/config", api_config), web.get("/api/zones", api_zones), web.get("/api/rules", api_rules), web.get("/api/firewalls", api_firewalls), web.get("/api/tenant", api_tenant), web.get("/api/services", api_services), web.post("/api/alerts/ack", api_alerts_ack), web.get("/ws", ws_handler),
                web.get("/api/backup", api_backup), web.get("/api/maint", api_maint),
                web.get("/api/manage", api_manage), web.get("/api/manage/steps", api_manage_steps), web.get("/api/manage/check", api_manage_check),
                web.post("/api/manage/probe", api_manage_probe), web.post("/api/manage/add", api_manage_add),
                web.get("/pair", pair_page), web.get("/api/pair/check", api_pair_check), web.post("/api/pair/allow", api_pair_allow),
                web.post("/api/pair/deny", api_pair_deny), web.post("/api/pair/remove", api_pair_remove), web.post("/api/manage/unembed", api_manage_unembed),
                web.get("/api/manage/fw", api_manage_fw), web.post("/api/manage/update", api_manage_update),
                web.post("/api/manage/delete", api_manage_delete), web.post("/api/manage/rename", api_manage_rename),
                web.static("/static", STATIC)])
A.setup(app, admin_only={"/api/backup", "/api/manage", "/api/manage/steps", "/api/manage/check", "/api/manage/fw", "/pair", "/api/pair/check"}, embed_ok=embed_ok,
        key_of=lambda fid: [k for k in [(F.BY_ID.get(fid) or {}).get("embed_key", "")] + P.keys_for(fid) if k], origins_of=P.origins_for)
# login per tutto; ogni POST (rinomina, allarmi visti, lease...) e il backup solo admin
app.on_response_prepare.append(set_frame_policy)
app.on_startup.append(start_bg)

# /ingest (log da Vector) su una porta separata, raggiungibile solo dalla rete interna di Docker: non passa dal login
ingest_app = web.Application(client_max_size=32 * 1024 * 1024)
ingest_app.add_routes([web.post("/ingest", ingest)])

async def main():
    for a, port in ((app, 8080), (ingest_app, 8081)):
        r = web.AppRunner(a, access_log=None); await r.setup(); await web.TCPSite(r, port=port).start()
    print("flowviz in ascolto: 8080 (dashboard), 8081 (ingest, solo interno)")
    await asyncio.Event().wait()

if __name__ == "__main__":
    asyncio.run(main())
