"""Zone di firewallo (lan, wan, dmz, vpns) per IP.

La mappa arriva dal firewall stesso: lo script blueview-zones pubblica per node_exporter
  blueview_net{device, cidr, zone}           reti delle interfacce
  blueview_neigh{ip, device, mac, zone}      vicini IP -> MAC
  blueview_wg_*{device, peer, allowed_ips}   peer WireGuard
e Prometheus le raccoglie con l'etichetta fw. Qui si tengono in memoria e si aggiornano ogni minuto.

zone_of(fid, ip) -> (zona, interfaccia):
  - "fw"   un indirizzo del firewall stesso
  - la zona della rete collegata che contiene l'IP (la più specifica)
  - "vpns" un IP dentro gli allowed_ips di un peer WireGuard
  - "wan"  IP pubblico non in nessuna rete collegata (internet)
  - ("", "") se non si sa (rete instradata altrove, o mappa non disponibile)
"""
import ipaddress, os, time

ORDER = ["lan", "dmz", "vpns", "wan", "fw", "altro"]
LABEL = {"lan": "LAN", "dmz": "DMZ", "vpns": "VPN", "wan": "Internet / WAN", "fw": "Firewall", "altro": "Altro"}

_nets = {}       # fid -> [(network, device, zone)] dal prefisso più lungo
_own = {}        # fid -> {ip del firewall: device}
_neigh = {}      # fid -> {ip: (mac, device)}
_wg = {}         # fid -> [peer dict]
_cache = {}      # (fid, ip) -> (zone, device)
_updated = {}    # fid -> epoch dell'ultima mappa ricevuta


def has_map(fid):
    return fid in _nets


def zone_of(fid, ip):
    nets = _nets.get(fid)
    if nets is None or not ip: return ("", "")
    k = (fid, ip)
    r = _cache.get(k)
    if r is not None: return r
    try: a = ipaddress.ip_address(ip)
    except ValueError: return ("", "")
    if ip in _own.get(fid, {}):
        r = ("fw", _own[fid][ip])
    else:
        r = None
        for net, dev, zone in nets:
            if a.version == net.version and a in net:
                r = (zone, dev); break
        if r is None:
            for p in _wg.get(fid, []):
                if any(a.version == n.version and a in n for n in p["nets"]):
                    r = ("vpns", p["device"]); break
        if r is None:
            r = ("wan", "") if a.is_global else ("", "")
    if len(_cache) > 200000: _cache.clear()
    _cache[k] = r
    return r


def own_ips(fid):
    """Indirizzi del firewall stesso (dalle sue interfacce)."""
    return list(_own.get(fid, {}))


def mac_of(fid, ip):
    v = _neigh.get(fid, {}).get(ip)
    return v[0] if v else ""


def interfaces(fid):
    """Interfacce note del firewall con zona e reti, per la pagina Zone."""
    out = {}
    for net, dev, zone in _nets.get(fid, []):
        if net.prefixlen in (32, 128): continue
        out.setdefault(dev, {"device": dev, "zone": zone, "nets": []})["nets"].append(str(net))
    for ip, dev in _own.get(fid, {}).items():
        out.setdefault(dev, {"device": dev, "zone": next((z for n, d, z in _nets.get(fid, []) if d == dev), "altro"), "nets": []})
    for p in _wg.get(fid, []):
        out.setdefault(p["device"], {"device": p["device"], "zone": "vpns", "nets": []})
    return sorted(out.values(), key=lambda i: (ORDER.index(i["zone"]) if i["zone"] in ORDER else 99, i["device"]))


def wg_peers(fid):
    return _wg.get(fid, [])


def updated(fid):
    return _updated.get(fid)


async def refresh(prom):
    """prom(q) -> risultato instant query. Aggiorna le mappe di tutti i firewall che le pubblicano."""
    nets, own, neigh, wg = {}, {}, {}, {}
    for r in (await prom("blueview_net") or []):
        m = r["metric"]; fid = m.get("fw"); cidr = m.get("cidr")
        if not fid or not cidr: continue
        try: itf = ipaddress.ip_interface(cidr)
        except ValueError: continue
        nets.setdefault(fid, []).append((itf.network, m.get("device", ""), m.get("zone", "altro")))
        own.setdefault(fid, {})[str(itf.ip)] = m.get("device", "")
    for r in (await prom("blueview_neigh") or []):
        m = r["metric"]; fid = m.get("fw")
        if fid and m.get("ip") and m.get("mac"):
            neigh.setdefault(fid, {})[m["ip"]] = (m["mac"].lower(), m.get("device", ""))
    hs = await prom("blueview_wg_latest_handshake_seconds") or []
    rx = {_pk(r["metric"]): float(r["value"][1]) for r in (await prom("rate(blueview_wg_receive_bytes_total[5m])") or [])}
    tx = {_pk(r["metric"]): float(r["value"][1]) for r in (await prom("rate(blueview_wg_transmit_bytes_total[5m])") or [])}
    now = time.time()
    for r in hs:
        m = r["metric"]; fid = m.get("fw")
        if not fid: continue
        pn = []
        for s in (m.get("allowed_ips") or "").split(","):
            try: pn.append(ipaddress.ip_network(s.strip(), strict=False))
            except ValueError: pass
        h = float(r["value"][1]); k = _pk(m)
        wg.setdefault(fid, []).append({"device": m.get("device", ""), "peer": m.get("peer", ""), "allowed_ips": m.get("allowed_ips", ""),
                                       "endpoint": m.get("endpoint", ""), "handshake": h or None,
                                       "online": bool(h) and now - h < 180,       # WireGuard rifà l'handshake ogni 2 minuti se c'è traffico
                                       "rx_bps": rx.get(k, 0) * 8, "tx_bps": tx.get(k, 0) * 8, "nets": pn})
    for fid, lst in nets.items():
        lst.sort(key=lambda x: -x[0].prefixlen)
        _nets[fid] = lst; _own[fid] = own.get(fid, {}); _updated[fid] = now
    for fid in neigh: _neigh[fid] = neigh[fid]
    for fid in set(_wg) | set(wg): _wg[fid] = wg.get(fid, [])
    _cache.clear()


CSV = os.environ.get("ZONES_CSV", "/zones/zones.csv")
_last_csv = [None]

def write_csv(keys_of):
    """Mappa per Vector (tabella di arricchimento fwzones): una riga per rete, prima gli indirizzi del firewall,
    poi le reti dalla più specifica. keys_of(fid) -> fwkey con cui arrivano i log di quel firewall (IP mittente)."""
    rows = ["fwkey,cidr,zone,device"]
    for fid, nets in sorted(_nets.items()):
        keys = keys_of(fid)
        lst = [(f"{ip}/{128 if ':' in ip else 32}", "fw", dev) for ip, dev in _own.get(fid, {}).items()]
        lst += [(str(n), z, d) for n, d, z in nets if n.prefixlen not in (32, 128)]
        lst += [(str(n), "vpns", p["device"]) for p in _wg.get(fid, []) for n in p["nets"]]
        for k in keys:
            for c, z, d in lst: rows.append(f"{k},{c},{z},{d}")
    txt = "\n".join(rows) + "\n"
    if txt == _last_csv[0] or not os.path.isdir(os.path.dirname(CSV)): return
    tmp = CSV + ".tmp"
    with open(tmp, "w") as f: f.write(txt)
    os.replace(tmp, CSV); _last_csv[0] = txt


def _pk(m):
    return (m.get("fw"), m.get("device"), m.get("peer"))
