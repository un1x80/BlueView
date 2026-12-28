"""Topologia di un tenant: firewall, reti interne (anche condivise tra più firewall), internet e tunnel VPN tra sedi,
con il traffico dell'ultimo minuto su ogni collegamento.

Le informazioni vengono dalla configurazione letta via API (interfacce, connessioni IPsec, oggetti rete, SSL VPN),
dallo stato SNMP dei tunnel e dai log di traffico di ogni firewall.
"""
import ipaddress, time
from collections import defaultdict

import fleet as F
import cfgstate as C

def _net(ip, mask):
    try: return ipaddress.ip_network(f"{ip}/{mask}", strict=False)
    except ValueError: return None

def _resolve(names, cfg):
    """Nomi di oggetti rete della configurazione del firewall o CIDR -> lista di reti."""
    objs = {h["name"]: h for h in cfg.get("hosts", [])}
    out = []
    for n in names:
        try: out.append(ipaddress.ip_network(n, strict=False)); continue
        except ValueError: pass
        h = objs.get(n)
        if h and h.get("ip"):
            nw = _net(h["ip"], h.get("mask") or "255.255.255.255")
            if nw: out.append(nw)
    return out

def _ip(s):
    try: return ipaddress.ip_address(s)
    except ValueError: return None

_ln = {}
def local_nets(fid):
    """Reti interne direttamente collegate a un firewall (dalla configurazione letta via API), con cache breve."""
    c = _ln.get(fid)
    if c and time.time() - c[0] < 30: return c[1]
    cfg = C.state(fid)["data"] or {}
    out = []
    for i in cfg.get("interfaces", []):
        if not i.get("ip") or (i.get("zone") or "").upper() == "WAN" or "disabled" in (i.get("status") or "").lower(): continue
        nw = _net(i["ip"], i.get("mask") or "255.255.255.0")
        if nw and nw.prefixlen < 30: out.append(nw)
    v = cfg.get("sslvpn") or {}
    if v.get("lease_ip"):
        nw = _net(v["lease_ip"], v.get("lease_mask") or "255.255.255.0")
        if nw: out.append(nw)
    _ln[fid] = (time.time(), out if cfg else None)
    return _ln[fid][1]

def build(ids, live, statuses, window, tenant=""):
    fws = [F.BY_ID[i] for i in ids if i in F.BY_ID]
    ids = [f["id"] for f in fws]
    cfg = {f["id"]: C.state(f["id"])["data"] or {} for f in fws}
    # ---- reti di ogni firewall (interfacce non WAN) + rete degli utenti SSL VPN ----
    nets = {}                    # cidr -> {"cidr", "names", "zone", "fws": [..]}
    fw_nets = defaultdict(list)  # fw -> [ip_network]
    wan_ip = {}
    for fid in ids:
        c = cfg[fid]
        for i in c.get("interfaces", []):
            if not i.get("ip") or "disabled" in (i.get("status") or "").lower(): continue
            if (i.get("zone") or "").upper() == "WAN":
                wan_ip[fid] = i["ip"]; continue
            nw = _net(i["ip"], i.get("mask") or "255.255.255.0")
            if not nw or nw.prefixlen >= 30: continue           # link punto-punto (es. HA): non è una rete di utenti
            n = nets.setdefault(str(nw), {"cidr": str(nw), "names": [], "zone": i.get("zone", ""), "fws": []})
            if i.get("name") and i["name"] not in n["names"]: n["names"].append(i["name"])
            if fid not in n["fws"]: n["fws"].append(fid)
            fw_nets[fid].append(nw)
        v = c.get("sslvpn") or {}
        if v.get("lease_ip"):
            nw = _net(v["lease_ip"], v.get("lease_mask") or "255.255.255.0")
            if nw:
                n = nets.setdefault(str(nw), {"cidr": str(nw), "names": ["Utenti remoti (SSL VPN)"], "zone": "VPN", "fws": []})
                if fid not in n["fws"]: n["fws"].append(fid)
                fw_nets[fid].append(nw)
    by_host = {F.BY_ID[i]["host"]: i for i in ids if F.BY_ID[i]["host"]}
    def owner_of_gw(gw):
        for fid, ip in wan_ip.items():
            if ip == gw: return fid
        return by_host.get(gw)
    # ---- tunnel IPsec: abbina il gateway remoto all'IP WAN di un altro firewall del tenant ----
    links, ext = {}, {}
    tun = defaultdict(list)     # fw -> [(reti remote, chiave link)]
    for fid in ids:
        vst = (statuses.get(fid) or {}).get("vpn") or {}
        for v in cfg[fid].get("vpn", []):
            peer = owner_of_gw(v["remote"])
            if peer == fid: continue
            st = vst.get(v["name"])
            if peer:
                a, b = sorted((fid, peer)); key = f"{a}~{b}"
            else:
                key = f"{fid}~ext:{v['remote'] or v['name']}"
                ext[f"ext:{v['remote'] or v['name']}"] = {"id": f"ext:{v['remote'] or v['name']}", "name": v["name"], "ip": v["remote"], "fw": fid}
                a, b = fid, f"ext:{v['remote'] or v['name']}"
            L = links.setdefault(key, {"id": key, "a": a, "b": b, "kind": "ipsec", "names": [], "status": {}, "ab": 0, "ba": 0, "obs": {}})
            if v["name"] not in L["names"]: L["names"].append(v["name"])
            L["status"][fid] = st if st is not None else (1 if v.get("enabled", True) else 0) if F.BY_ID[fid]["demo"] else None
            remote_nets = _resolve(v.get("remote_nets", []), cfg[fid]) or (fw_nets.get(peer, []) if peer else [])
            tun[fid].append((remote_nets, key, peer))
    # ---- traffico dell'ultimo minuto ----
    now = time.time()
    edge = defaultdict(lambda: {"bytes": 0, "conns": 0, "denied": 0})       # (fw, cidr|"internet") -> traffico
    obs = defaultdict(lambda: [0, 0])                                       # (link, osservatore) -> [a->b, b->a]
    transit = {}
    for fid in ids:
        if fid in wan_ip: continue
        for nw in fw_nets[fid]:
            if any(o != fid and o in wan_ip for o in nets.get(str(nw), {}).get("fws", [])): transit[fid] = str(nw); break
    def net_of(fid, ip):
        a = _ip(ip)
        if a is None: return None
        for nw in fw_nets[fid]:
            if a in nw: return str(nw)
        return None
    local_hosts = defaultdict(set)
    for fid in ids:
        L = live.get(fid)
        if not L: continue
        for f in L.flows:
            if f["t"] < now - window: continue
            b = f["up"] + f["down"]
            if f["dir"] in ("fw", "in"):
                e = edge[(fid, "internet")]; e["denied"] += f["denied"]; e["bytes"] += b; e["conns"] += 1 if f["new"] else 0
                continue
            hn, rn = net_of(fid, f["host"]), net_of(fid, f["remote"])
            if hn:
                local_hosts[fid].add(f["host"])
                e = edge[(fid, hn)]; e["bytes"] += b; e["conns"] += 1 if f["new"] else 0; e["denied"] += f["denied"]
            if f["dir"] == "out":
                k = (fid, "internet") if (fid in wan_ip or fid not in transit) else (fid, transit[fid])
                e = edge[k]; e["bytes"] += b; e["conns"] += 1 if f["new"] else 0; e["denied"] += f["denied"]
                continue
            if rn and rn != hn:
                e = edge[(fid, rn)]; e["bytes"] += b; e["conns"] += 1 if f["new"] else 0
            # traffico tra sedi: un lato è dietro un tunnel di questo firewall
            ha, ra = _ip(f["host"]), _ip(f["remote"])
            for rnets, key, peer in tun.get(fid, []):
                if ra and any(ra in n for n in rnets) and not rn:          # host locale -> sede remota
                    o = obs[(key, fid)]; local_is_a = links[key]["a"] == fid
                    o[0 if local_is_a else 1] += f["up"]; o[1 if local_is_a else 0] += f["down"]; break
                if ha and any(ha in n for n in rnets) and not hn:          # host della sede remota -> rete locale
                    o = obs[(key, fid)]; local_is_a = links[key]["a"] == fid
                    o[1 if local_is_a else 0] += f["up"]; o[0 if local_is_a else 1] += f["down"]; break
    for (key, fid), (ab, ba) in obs.items():
        L = links[key]; L["ab"] = max(L["ab"], ab); L["ba"] = max(L["ba"], ba)   # lo stesso traffico è visto da entrambe le sedi
    # ---- risultato ----
    out_links = []
    for L in links.values():
        sts = [s for s in L["status"].values() if s is not None]
        state = "unknown" if not sts else "up" if all(s == 1 for s in sts) else "down" if all(s == 0 for s in sts) else "partial"
        out_links.append({"id": L["id"], "a": L["a"], "b": L["b"], "kind": L["kind"], "name": " / ".join(L["names"]), "state": state,
                          "ab_bps": L["ab"] * 8 / window, "ba_bps": L["ba"] * 8 / window})
    fw_out = []
    for f in fws:
        st = statuses.get(f["id"]) or {}
        e = edge.get((f["id"], "internet"), {"bytes": 0, "conns": 0, "denied": 0})
        fw_out.append({"id": f["id"], "name": f["name"], "host": f["host"], "demo": f["demo"], "wan_ip": wan_ip.get(f["id"], ""),
                       "has_wan": f["id"] in wan_ip or f["id"] not in transit, "snmp_up": bool(st.get("up")),
                       "wan_in": st.get("wan_in") if st.get("wan_in") is not None else None, "wan_out": st.get("wan_out"),
                       "inet_bps": e["bytes"] * 8 / window, "inet_denied": e["denied"], "config": bool(cfg[f["id"]]),
                       "hosts": len(local_hosts[f["id"]]),
                       "last_log": live[f["id"]].stats["last_event"] if f["id"] in live else None})
    net_out = []
    for n in nets.values():
        per = {fid: edge.get((fid, n["cidr"]), {"bytes": 0, "conns": 0, "denied": 0}) for fid in n["fws"]}
        net_out.append({**n, "traffic": {fid: {"bps": v["bytes"] * 8 / window, "conns": v["conns"], "denied": v["denied"]} for fid, v in per.items()}})
    return {"tenant": tenant, "window": window, "firewalls": fw_out, "networks": net_out, "links": out_links, "external": list(ext.values()),
            "missing_config": [f["id"] for f in fws if not cfg[f["id"]]]}
