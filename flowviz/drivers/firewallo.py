"""Driver firewallo (Debian + nftables): log del kernel via rsyslog (parser in vector/driver-firewallo.yaml)
e metriche di sistema da prometheus-node-exporter (porta 9100). Niente API: Configurazione non disponibile."""
CAPS = {"label": "firewallo", "snmp": False, "api": False, "metrics": "node_exporter"}
IF_RE = r"^(?!lo$)"         # tutte le interfacce tranne lo
NODE_PORT = 9100
PROM_FILE = "node.json"     # letto dal job node di Prometheus

def prepare(ev, fw):
    # un MAC visto su un'interfaccia WAN è quello del router a monte, non di un dispositivo della rete
    if ev.get("src_mac_if") and ev["src_mac_if"] in fw["wan_ifs"]:
        ev["src_zone_type"] = "WAN"

def prom_target(fw):
    """node_exporter sull'IP di gestione; instance = IP senza porta, come per gli altri firewall."""
    return "node.json", {"targets": [f'{fw["host"]}:{fw.get("metrics_port") or NODE_PORT}'], "labels": {"instance": fw["host"], "fw": fw["id"], "fw_name": fw["name"], "tenant": fw["tenant"]}}

def _if(expr):                     # etichetta device -> ifName, come le metriche SNMP
    return f'label_replace({expr}, "ifName", "$1", "device", "(.*)")'

def queries(fw, I, w="2m"):
    wan = "|".join(fw["wan_ifs"]) or "^$"
    W = f'{I}, device=~"{wan}"'
    D = f'{I}, device!="lo"'
    R = f'{I}, mountpoint="/"'
    return {
        # rapporto idle/totale: su alcune VM i contatori non avanzano di 1 s al secondo
        "cpu": f'100 * (1 - sum(rate(node_cpu_seconds_total{{{I}, mode="idle"}}[{w}])) / sum(rate(node_cpu_seconds_total{{{I}}}[{w}])))',
        "mem": f"100 * (1 - max(node_memory_MemAvailable_bytes{{{I}}}) / max(node_memory_MemTotal_bytes{{{I}}}))",
        "disk": f"100 * (1 - max(node_filesystem_avail_bytes{{{R}}}) / max(node_filesystem_size_bytes{{{R}}}))",
        "swap": f"100 * (1 - max(node_memory_SwapFree_bytes{{{I}}}) / (max(node_memory_SwapTotal_bytes{{{I}}}) > 0))",
        "mem_mb": f"max(node_memory_MemTotal_bytes{{{I}}}) / 1048576", "disk_mb": f"max(node_filesystem_size_bytes{{{R}}}) / 1048576",
        "uptime": f"time() - max(node_boot_time_seconds{{{I}}})",
        "wan_in": f"sum(rate(node_network_receive_bytes_total{{{W}}}[{w}]))*8", "wan_out": f"sum(rate(node_network_transmit_bytes_total{{{W}}}[{w}]))*8",
        "up": f'max(up{{job="node", {I}}})',
        "info": f'node_os_info{{{I}}} or node_uname_info{{{I}}}',
        "if_in": _if(f"rate(node_network_receive_bytes_total{{{D}}}[{w}])*8"), "if_out": _if(f"rate(node_network_transmit_bytes_total{{{D}}}[{w}])*8"),
        "if_oper": _if(f'2 - (node_network_carrier{{{D}}} or node_network_up{{{D}}})'),     # 1 = attiva, 2 = giù (come ifOperStatus)
    }

def parse_info(rows):
    inf = {}
    for r in rows:
        m = r["metric"]
        if m.get("__name__") == "node_os_info": inf["firmware"] = m.get("pretty_name", "")
        if m.get("__name__") == "node_uname_info": inf["kernel"] = m.get("release", ""); inf["hostname"] = m.get("nodename", "")
    inf["device_type"] = "firewallo" + (f' · {inf["hostname"]}' if inf.get("hostname") else "")
    return inf


# ---------- pagina Gestione: aggiungere un firewallo ----------
def setup_steps(fw, bv):
    """Cosa fare sul firewall, con gli indirizzi già al loro posto (riassunto di docs/INSTALL-firewallo.md)."""
    from i18n import _
    h = fw.get("host") or "FW"
    rs = ('# BlueView: invio log kernel (regole firewallo) a BlueView\n'
          '# scarta i log dei pacchetti syslog verso BlueView (eviterebbe un loop)\n'
          f'if $syslogfacility-text == "kern" and ($msg contains "DST={bv} " or $msg contains "SRC={bv} ") '
          'and ($msg contains "DPT=514 " or $msg contains "SPT=514 ") then stop\n\n'
          f'kern.*  action(type="omfwd" target="{bv}" port="514" protocol="tcp"\n'
          '               template="RSYSLOG_SyslogProtocol23Format"\n'
          '               queue.type="LinkedList" queue.size="100000"\n'
          '               queue.saveOnShutdown="on" action.resumeRetryCount="-1")')
    return [
        {"title": _("1. Invio dei log (rsyslog)"),
         "text": _("Copia e incolla tutto nel terminale del firewall, come root: crea /etc/rsyslog.d/90-blueview.conf e riavvia rsyslog (se c'è già, lo riscrive uguale)."),
         "code": "apt install -y rsyslog\ncat > /etc/rsyslog.d/90-blueview.conf <<'EOF'\n" + rs + "\nEOF\nrsyslogd -N1 && systemctl restart rsyslog"},
        {"title": _("2. Metriche (node_exporter)"),
         "text": _("Copia e incolla nel terminale del firewall: installa prometheus-node-exporter e lo fa ascoltare solo sull'indirizzo di gestione."),
         "code": "apt install -y --no-install-recommends prometheus-node-exporter\n"
                 "# solo se non è già configurato (non cancella altre opzioni, es. il collector textfile delle zone)\n"
                 "grep -q 'web.listen-address' /etc/default/prometheus-node-exporter || "
                 f"echo 'ARGS=\"--web.listen-address={h}:9100\"' > /etc/default/prometheus-node-exporter\n"
                 "systemctl restart prometheus-node-exporter"},
        {"title": _("3. Regole firewallo"),
         "text": _("Copia e incolla nel terminale del firewall: aggiunge le due regole in fondo a fw2lan e lan2fw (solo se non ci sono già) e le carica. Con firewallo 27.1 restano per 120 secondi: apri una seconda sessione SSH e, se entri, conferma con il passo 4. Con firewallo 24.9 il riavvio basta. Se BlueView sta in DMZ o in VPN cambia i file con quelli di quelle zone."),
         "code": "grep -q 'BlueView: invio dei log' /etc/firewallo/filter/fw2lan || cat >> /etc/firewallo/filter/fw2lan <<'EOF'\n"
                 f'# BlueView: invio dei log (514) e delle connessioni conntrack (5140)\n/usr/sbin/nft "add rule ip filter fw2lan ip daddr {bv} tcp dport {{ 514, 5140 }} counter accept"\nEOF\n'
                 "grep -q 'BlueView: lettura metriche' /etc/firewallo/filter/lan2fw || cat >> /etc/firewallo/filter/lan2fw <<'EOF'\n"
                 f'# BlueView: lettura metriche node_exporter\n/usr/sbin/nft "add rule ip filter lan2fw ip saddr {bv} tcp dport 9100 counter accept"\nEOF\n'
                 "# firewallo 27.1 e successivi: carica, e torna indietro da solo se non confermi entro 120 s\n"
                 "command -v firewallo-ctl >/dev/null && firewallo-ctl apply 120\n"
                 "# firewallo 24.9.1.x: riavvio\n"
                 "command -v firewallo-ctl >/dev/null || nohup /etc/init.d/firewallo.nft restart >/dev/null 2>&1 &"},
        {"title": _("4. Conferma (solo firewallo 27.1)"),
         "text": _("Dalla seconda sessione SSH, se sei entrato: tiene le regole caricate, anche al riavvio del firewall."),
         "code": "firewallo-ctl confirm && firewallo-ctl save"},
        {"title": _("5. Il resto"),
         "text": _("Connessioni da conntrack (ulogd2) e zone (blueview-zones) sono facoltative: vedi docs/INSTALL-firewallo.md, punti 3bis e 3ter."),
         "code": ""},
    ]


async def probe(session, fw):
    """Prova prima di salvare: legge node_exporter sull'indirizzo di gestione e restituisce le interfacce viste
    (le ppp* proposte come WAN). Solo l'indirizzo scritto dall'amministratore, solo la porta delle metriche."""
    import asyncio, re, aiohttp
    host = fw.get("host") or ""
    if not host:
        return {"ok": False, "error": "manca l'indirizzo di gestione"}
    url = f"http://{'[' + host + ']' if ':' in host else host}:{fw.get('metrics_port') or NODE_PORT}/metrics"
    try:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=5)) as r:
            if r.status != 200:
                return {"ok": False, "error": f"HTTP {r.status}"}
            text = await r.text()
    except (OSError, asyncio.TimeoutError, aiohttp.ClientError) as e:
        return {"ok": False, "error": type(e).__name__}
    ifs, name = {}, ""
    for m in re.finditer(r'^node_network_up\{[^}]*device="([^"]+)"[^}]*\}\s+(\S+)', text, re.M):
        if m.group(1) != "lo": ifs[m.group(1)] = m.group(2) == "1"
    m = re.search(r'^node_uname_info\{[^}]*nodename="([^"]*)"', text, re.M)
    if m: name = m.group(1)
    return {"ok": True, "hostname": name, "ifaces": [{"name": k, "up": v, "wan": k.startswith(("ppp", "wan"))} for k, v in sorted(ifs.items())]}
