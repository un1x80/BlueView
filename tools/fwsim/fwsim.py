#!/usr/bin/env python3
"""Simulatore di un firewallo grande, per i test di carico di BlueView.

Si comporta come un firewall vero visto da BlueView:
  - eventi conntrack in JSON, come ulogd2 (NFCT -> JSON) in TCP: NEW all'apertura, DESTROY alla chiusura con i
    byte totali, UPDATE ogni 60 s per le connessioni aperte da più di un minuto (contatori cumulativi);
  - log del kernel dei pacchetti bloccati (prefissi firewallo) via syslog TCP 514, formato RFC5424 come rsyslog;
  - pagina /metrics come node_exporter, più le metriche del collector textfile di BlueView
    (mappa reti -> interfaccia -> zona, vicini IP -> MAC, peer WireGuard).

Rete simulata: N VLAN in zona lan, 2 in dmz, interfacce WireGuard con molti peer (zona vpns), WAN ppp0.

Uso:
  python3 fwsim.py --rate 5000 --gbps 2 --drops 300 --bv 192.168.10.5 --duration 600
"""
import argparse, heapq, http.server, ipaddress, json, math, os, random, socket, sys, threading, time

p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument("--bv", default="127.0.0.1", help="IP del server BlueView")
p.add_argument("--ct-port", type=int, default=5140, help="porta degli eventi conntrack su BlueView")
p.add_argument("--syslog-port", type=int, default=514)
p.add_argument("--metrics-port", type=int, default=9101, help="porta locale della pagina /metrics")
p.add_argument("--name", default="fwsim", help="nome del firewall (hostname nei syslog, dvc negli eventi ct)")
p.add_argument("--rate", type=float, default=1000, help="nuove connessioni al secondo")
p.add_argument("--gbps", type=float, default=2.0, help="traffico medio totale in Gbit/s")
p.add_argument("--drops", type=float, default=200, help="pacchetti bloccati loggati al secondo")
p.add_argument("--vlans", type=int, default=40)
p.add_argument("--hosts", type=int, default=100, help="dispositivi per VLAN")
p.add_argument("--wg-if", type=int, default=3, help="interfacce WireGuard")
p.add_argument("--wg-peers", type=int, default=700)
p.add_argument("--duration", type=float, default=0, help="secondi (0 = finché non lo fermi)")
p.add_argument("--seed", type=int, default=1)
a = p.parse_args()
R = random.Random(a.seed)

# ---------------- rete simulata ----------------
NETS = []          # (device, cidr, zona)
HOSTS = []         # (ip, mac, device, zona)
for v in range(a.vlans):
    dev, net = f"bond0.{100 + v}", f"10.{20 + v // 4}.{(v % 4) * 64}.0/26" if a.vlans > 64 else f"10.{20 + v}.0.0/24"
    NETS.append((dev, net, "lan"))
for d in range(2):
    NETS.append((f"bond0.{900 + d}", f"172.16.{d}.0/24", "dmz"))
WG_NETS = []
for w in range(a.wg_if):
    NETS.append((f"wg{w}", f"10.200.{w * 4}.0/22", "vpns")); WG_NETS.append((f"wg{w}", ipaddress.ip_network(f"10.200.{w * 4}.0/22")))
NETS.append(("ppp0", "203.0.113.44/32", "wan"))
for dev, cidr, zone in NETS:
    if zone not in ("lan", "dmz"): continue
    hs = list(ipaddress.ip_network(cidr).hosts())[1:]
    for h in hs[: (a.hosts if zone == "lan" else 12)]:
        HOSTS.append((str(h), "02:%02x:%02x:%02x:%02x:%02x" % tuple(R.randrange(256) for _ in range(5)), dev, zone))
LAN_HOSTS = [h for h in HOSTS if h[3] == "lan"]
DMZ_HOSTS = [h for h in HOSTS if h[3] == "dmz"]
PEERS = []
for i in range(a.wg_peers):
    dev, net = WG_NETS[i % len(WG_NETS)]
    ip = str(net[2 + i // len(WG_NETS)])
    PEERS.append({"dev": dev, "ip": ip, "key": "%044x" % R.getrandbits(176), "endpoint": "%d.%d.%d.%d:%d" % (
        R.randrange(2, 223), R.randrange(256), R.randrange(256), R.randrange(1, 255), R.randrange(1024, 65535)),
        "rx": 0, "tx": 0, "hs": time.time() - R.randrange(0, 100), "up": R.random() > 0.05})
PUBLIC_DST = ["142.250.%d.%d", "157.240.%d.%d", "52.%d.%d.10", "104.16.%d.%d", "151.101.%d.%d", "20.%d.%d.5", "185.199.%d.%d", "8.8.%d.%d"]
WAN_IP = "203.0.113.44"

def pub():
    return R.choice(PUBLIC_DST) % (R.randrange(256), R.randrange(1, 255))

def attacker():
    return "%d.%d.%d.%d" % (R.choice([45, 80, 89, 91, 103, 141, 185, 193, 194, 212, 218, 222]), R.randrange(256), R.randrange(256), R.randrange(1, 255))

PORTS = [(443, 6, 60), (80, 6, 8), (53, 17, 12), (443, 17, 6), (123, 17, 1), (22, 6, 1), (3389, 6, 1), (445, 6, 2), (993, 6, 1), (5060, 17, 1), (8080, 6, 1)]
PW = [w for *_, w in PORTS]

# ---------------- connessioni ----------------
MEAN_BYTES = a.gbps * 1e9 / 8 / max(a.rate, 1)
class Flow:
    __slots__ = ("id", "src", "dst", "sp", "dp", "proto", "start", "end", "ob", "rb", "op", "rp", "next_upd", "chain")

def new_flow(now, cid):
    f = Flow(); f.id = cid; f.start = now
    r = R.random()
    port, proto, _ = R.choices(PORTS, PW)[0]
    if r < 0.70:      # lan -> internet
        h = R.choice(LAN_HOSTS); f.src, f.dst, f.chain = h[0], pub(), "lan2wan"
    elif r < 0.85:    # lan -> dmz (server interni)
        h = R.choice(LAN_HOSTS); f.src, f.dst, f.chain = h[0], R.choice(DMZ_HOSTS)[0], "lan2dmz"
    elif r < 0.95:    # peer vpn -> lan / dmz
        pe = R.choice(PEERS); f.src = pe["ip"]; f.dst = R.choice(DMZ_HOSTS + LAN_HOSTS[:200])[0]; f.chain = "vpns2lan"
    else:             # lan -> lan tra vlan
        f.src, f.dst, f.chain = R.choice(LAN_HOSTS)[0], R.choice(LAN_HOSTS)[0], "lan2lan"
    f.sp, f.dp, f.proto = R.randrange(32768, 61000), port, proto
    # durata: per lo più brevi, coda lunga (download, sessioni, VPN)
    dur = min(7200, R.lognormvariate(0.7, 1.6))
    if proto == 17 and port == 53: dur = R.uniform(0.01, 0.2)
    f.end = now + dur
    total = R.paretovariate(1.25) * MEAN_BYTES * 0.2      # coda pesante; media ~ MEAN_BYTES
    down = R.uniform(0.75, 0.97) if f.chain == "lan2wan" else R.uniform(0.3, 0.8)
    f.rb, f.ob = int(total * down), int(total * (1 - down)) + 60
    f.op, f.rp = max(1, f.ob // 900), max(1, f.rb // 1300)
    f.next_upd = now + 60
    return f

def ct_line(ev, f, now):
    """Evento come lo scrive ulogd2 (NFCT -> IP2STR -> JSON). ev: 1=NEW, 2=UPDATE, 4=DESTROY."""
    if ev == 1: ob = rb = op = rp = 0
    elif ev == 2:
        frac = min(1.0, (now - f.start) / max(f.end - f.start, 1e-3))
        ob, rb, op, rp = int(f.ob * frac), int(f.rb * frac), int(f.op * frac), int(f.rp * frac)
    else: ob, rb, op, rp = f.ob, f.rb, f.op, f.rp
    # NAT verso internet: la risposta torna all'IP WAN
    rdst = WAN_IP if f.chain == "lan2wan" else f.src
    d = {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now)) + ".%06d+0000" % int((now % 1) * 1e6), "dvc": a.name,
         "ct.event": ev, "ct.id": f.id, "ct.mark": 0,
         "orig.ip.saddr.str": f.src, "orig.ip.daddr.str": f.dst, "orig.ip.protocol": f.proto,
         "orig.l4.sport": f.sp, "orig.l4.dport": f.dp, "orig.raw.pktlen": ob, "orig.raw.pktcount": op,
         "reply.ip.saddr.str": f.dst, "reply.ip.daddr.str": rdst, "reply.ip.protocol": f.proto,
         "reply.l4.sport": f.dp, "reply.l4.dport": f.sp, "reply.raw.pktlen": rb, "reply.raw.pktcount": rp,
         "flow.start.sec": int(f.start), "flow.start.usec": int((f.start % 1) * 1e6), "oob.family": 2, "oob.protocol": 0}
    if ev == 4: d["flow.end.sec"], d["flow.end.usec"] = int(now), int((now % 1) * 1e6)
    return json.dumps(d, separators=(",", ":")) + "\n"

def drop_line(now):
    t = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(now))
    if R.random() < 0.9:       # da internet verso l'IP pubblico
        src, dst, port = attacker(), WAN_IP, R.choice([22, 23, 445, 3389, 5900, 8080, 1433, 3306, 6379, 9200, 25, 81, 8443, R.randrange(1, 65535)])
        pre, iif, oif, mac = "INPUT_DROP", "ppp0", "", ""
    else:                      # dalla lan, regola di blocco
        h = R.choice(LAN_HOSTS); src, dst, port = h[0], pub(), R.choice([25, 6667, 4444, 1194, 51820])
        pre, iif, oif, mac = "DROP lan2wan", h[2], "ppp0", " MAC=02:00:00:00:00:01:%s:08:00" % h[1]
    return (f"<4>1 {t} {a.name} kernel - - - {pre} : IN={iif} OUT={oif}{mac} SRC={src} DST={dst} LEN=60 TOS=0x00 PREC=0x00 TTL=51 "
            f"ID={R.randrange(65535)} DF PROTO=TCP SPT={R.randrange(1024, 65535)} DPT={port} WINDOW=1024 RES=0x00 SYN URGP=0 \n")

# ---------------- /metrics (node_exporter + textfile BlueView) ----------------
STATS = {"ct": 0, "drops": 0, "bytes": 0, "active": 0, "start": time.time()}
IFB = {dev: [0, 0] for dev, *_ in NETS}

def metrics():
    now = time.time(); up = now - STATS["start"]
    out = ["# simulatore fwsim", f'node_boot_time_seconds {STATS["start"] - 86400 * 3:.0f}',
           "node_memory_MemTotal_bytes 34359738368", f"node_memory_MemAvailable_bytes {int(34359738368 * 0.55)}",
           "node_memory_SwapTotal_bytes 0", "node_memory_SwapFree_bytes 0",
           'node_filesystem_size_bytes{mountpoint="/"} 107374182400', 'node_filesystem_avail_bytes{mountpoint="/"} 64424509440',
           f'node_os_info{{pretty_name="Debian GNU/Linux 12 (bookworm) · SIMULATO"}} 1', f'node_uname_info{{nodename="{a.name}",release="6.1.0-sim"}} 1']
    for c in range(8):
        busy = 0.25 + 0.1 * math.sin(now / 60 + c)
        out.append(f'node_cpu_seconds_total{{cpu="{c}",mode="idle"}} {up * (1 - busy):.2f}')
        out.append(f'node_cpu_seconds_total{{cpu="{c}",mode="system"}} {up * busy:.2f}')
    for dev, (rx, tx) in IFB.items():
        out += [f'node_network_receive_bytes_total{{device="{dev}"}} {rx}', f'node_network_transmit_bytes_total{{device="{dev}"}} {tx}',
                f'node_network_up{{device="{dev}"}} 1', f'node_network_carrier{{device="{dev}"}} 1']
    # textfile collector di BlueView
    for dev, cidr, zone in NETS:
        out.append(f'blueview_net{{device="{dev}",cidr="{cidr}",zone="{zone}"}} 1')
    for ip, mac, dev, _ in HOSTS:
        out.append(f'blueview_neigh{{ip="{ip}",mac="{mac}",device="{dev}"}} 1')
    for pe in PEERS:
        if pe["up"]: pe["hs"] = now - R.randrange(0, 120)
        lab = f'device="{pe["dev"]}",peer="{pe["key"][:16]}",allowed_ips="{pe["ip"]}/32",endpoint="{pe["endpoint"]}"'
        out += [f'blueview_wg_latest_handshake_seconds{{{lab}}} {pe["hs"]:.0f}',
                f'blueview_wg_receive_bytes_total{{{lab}}} {pe["rx"]}', f'blueview_wg_transmit_bytes_total{{{lab}}} {pe["tx"]}']
    return "\n".join(out) + "\n"

class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = metrics().encode() if self.path.startswith("/metrics") else b"fwsim\n"
        self.send_response(200); self.send_header("Content-Type", "text/plain; version=0.0.4"); self.end_headers(); self.wfile.write(body)
    def log_message(self, *x): pass

# ---------------- invio ----------------
def connect(port):
    while True:
        try:
            s = socket.create_connection((a.bv, port), timeout=5); s.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4 << 20); return s
        except OSError as e:
            print(f"connessione a {a.bv}:{port} non riuscita ({e}), riprovo", file=sys.stderr); time.sleep(2)

def main():
    threading.Thread(target=http.server.ThreadingHTTPServer(("0.0.0.0", a.metrics_port), H).serve_forever, daemon=True).start()
    ct, sl = connect(a.ct_port), connect(a.syslog_port)
    heap, nid, t0, last_rep, owed_c, owed_d = [], R.randrange(1 << 30), time.time(), time.time(), 0.0, 0.0
    upd = []          # (prossimo aggiornamento, id) per le connessioni lunghe
    by_id = {}
    print(f"fwsim: {len(NETS)} reti, {len(HOSTS)} dispositivi, {len(PEERS)} peer WireGuard; {a.rate:.0f} conn/s, {a.gbps} Gbit/s, "
          f"{a.drops:.0f} blocchi/s -> {a.bv} (ct :{a.ct_port}, syslog :{a.syslog_port}), /metrics su :{a.metrics_port}", flush=True)
    prev = time.time()
    while not a.duration or time.time() - t0 < a.duration:
        now = time.time(); dt = now - prev; prev = now
        buf_ct, buf_sl = [], []
        owed_c += a.rate * dt; owed_d += a.drops * dt
        for _ in range(int(owed_c)):
            nid += 1; f = new_flow(now, nid); by_id[nid] = f
            heapq.heappush(heap, (f.end, nid)); buf_ct.append(ct_line(1, f, now))
            if f.end - f.start > 60: heapq.heappush(upd, (f.next_upd, nid))
        owed_c -= int(owed_c)
        for _ in range(int(owed_d)): buf_sl.append(drop_line(now)); STATS["drops"] += 1
        owed_d -= int(owed_d)
        while upd and upd[0][0] <= now:
            _, i = heapq.heappop(upd); f = by_id.get(i)
            if f and f.end > now:
                buf_ct.append(ct_line(2, f, now)); f.next_upd = now + 60; heapq.heappush(upd, (f.next_upd, i))
        while heap and heap[0][0] <= now:
            _, i = heapq.heappop(heap); f = by_id.pop(i, None)
            if not f: continue
            buf_ct.append(ct_line(4, f, now)); STATS["bytes"] += f.ob + f.rb
            IFB["ppp0"][0] += f.rb if f.chain == "lan2wan" else 0; IFB["ppp0"][1] += f.ob if f.chain == "lan2wan" else 0
            if f.chain == "vpns2lan":
                for pe in PEERS:
                    if pe["ip"] == f.src: pe["rx"] += f.ob; pe["tx"] += f.rb; break
        STATS["ct"] += len(buf_ct); STATS["active"] = len(by_id)
        for sock_name, buf in (("ct", buf_ct), ("sl", buf_sl)):
            if not buf: continue
            data = "".join(buf).encode()
            try: (ct if sock_name == "ct" else sl).sendall(data)
            except OSError:
                print("connessione persa, riconnetto", file=sys.stderr)
                if sock_name == "ct": ct = connect(a.ct_port)
                else: sl = connect(a.syslog_port)
        if now - last_rep >= 10:
            el = now - t0
            print(f"{el:6.0f}s  eventi ct {STATS['ct'] / el:8.0f}/s  blocchi {STATS['drops'] / el:6.0f}/s  connessioni aperte {STATS['active']:7d}  "
                  f"traffico chiuso {STATS['bytes'] * 8 / el / 1e9:5.2f} Gbit/s", flush=True)
            last_rep = now
        time.sleep(max(0, 0.05 - (time.time() - now)))

if __name__ == "__main__":
    try: main()
    except KeyboardInterrupt: pass
