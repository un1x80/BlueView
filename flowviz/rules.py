"""Regole delle catene di firewallo, lette dalle regole nft caricate (script blueview-zones -> node_exporter -> Prometheus):
  blueview_chain{fw, family, table, chain, hook, policy}
  blueview_rule_packets_total{fw, family, table, chain, pos, handle, rule}   valore = pacchetti contati (NaN senza counter)

Qui si traducono in italiano, si ricostruisce per ogni catena di zona (lan2wan, fw2wan...) da quali interfacce
si entra e si esce, cosa è permesso e come finisce il resto, e si confrontano i blocchi delle ultime 24 ore con
le regole ("nessuna regola permette UDP 123").
"""
import math, re, shlex
from i18n import _, N_

ZONES = ("lan", "wan", "dmz", "vpns", "fw")
ZONE_CHAIN = re.compile(r"^(%s)2(%s)$" % ("|".join(ZONES), "|".join(ZONES)))
ACTIONS = {"accept", "drop", "reject", "jump", "goto", "return", "masquerade", "snat", "dnat", "redirect", "queue", "continue", "notrack"}
STOP = ACTIONS | {"log", "counter", "limit", "ct", "meta", "ip", "ip6", "tcp", "udp", "sctp", "th", "icmp", "icmpv6", "iifname", "oifname", "iif", "oif"}
ICMP_NAMES = {"echo-request": N_("ping"), "echo-reply": N_("risposta al ping"), "destination-unreachable": N_("destinazione irraggiungibile"),
              "time-exceeded": N_("tempo scaduto (traceroute)"), "parameter-problem": N_("problema di parametri"), "source-quench": N_("rallentamento")}
SELF_SERVICES = {"53": "DNS", "123": "NTP"}       # servizi che il firewall stesso usa verso internet


# ---------------- lettura di una regola ----------------
def parse(text):
    """Testo di una regola nft (senza counter/handle) -> dizionario con condizioni e azione."""
    try: tok = shlex.split(text.replace("{", " { ").replace("}", " } "))
    except ValueError: tok = text.split()
    r = {"proto": "", "dport": [], "sport": [], "saddr": [], "daddr": [], "iif": [], "oif": [], "neg": set(),
         "state": [], "icmp": [], "flags": False, "log": False, "prefix": "", "action": "", "target": "", "extra": [], "limit": ""}
    i, n = 0, len(tok)

    def value(j):
        neg = False
        if j < n and tok[j] == "!=": neg, j = True, j + 1
        if j < n and tok[j] == "{":
            vals, j = [], j + 1
            while j < n and tok[j] != "}":
                vals += [v for v in tok[j].split(",") if v]; j += 1
            return vals, neg, j + 1
        return ([tok[j]] if j < n else []), neg, j + 1

    def put(key, j):
        v, neg, j = value(j); r[key] += v
        if neg: r["neg"].add(key)
        return j

    while i < n:
        t = tok[i]
        if t in ("iifname", "iif"): i = put("iif", i + 1)
        elif t in ("oifname", "oif"): i = put("oif", i + 1)
        elif t in ("ip", "ip6") and i + 1 < n and tok[i + 1] in ("saddr", "daddr"): i = put(tok[i + 1], i + 2)
        elif t in ("ip", "ip6") and i + 1 < n and tok[i + 1] in ("protocol", "nexthdr"):
            v, _x, i = value(i + 2); r["proto"] = (v or [""])[0]
        elif t == "meta" and i + 1 < n and tok[i + 1] == "l4proto":
            v, _x, i = value(i + 2); r["proto"] = (v or [""])[0]
        elif t in ("tcp", "udp", "sctp", "th") and i + 1 < n and tok[i + 1] in ("dport", "sport"):
            if t != "th": r["proto"] = t
            i = put(tok[i + 1], i + 2)
        elif t == "tcp" and i + 1 < n and tok[i + 1] == "flags":
            r["proto"], r["flags"], i = "tcp", True, i + 2
            while i < n and tok[i] not in STOP: i += 1
        elif t in ("icmp", "icmpv6") and i + 1 < n and tok[i + 1] == "type":
            r["proto"] = t; i = put("icmp", i + 2)
        elif t == "ct" and i + 1 < n and tok[i + 1] == "state":
            v, _x, i = value(i + 2); r["state"] += [s for x in v for s in x.split(",") if s]
        elif t == "log":
            r["log"], i = True, i + 1
            while i < n and tok[i] in ("prefix", "flags", "level", "group", "snaplen"):
                if tok[i] == "prefix" and i + 1 < n: r["prefix"] = tok[i + 1].strip()
                i += 2
        elif t == "counter": i += 1
        elif t == "limit" and i + 2 < n and tok[i + 1] == "rate":
            j = i + 2
            if tok[j] == "over": j += 1
            r["limit"] = tok[j] if j < n else ""; i = j + 1
            if i < n and tok[i] == "burst": i += 3
        elif t in ("accept", "drop", "return", "continue", "notrack", "masquerade"):
            r["action"], i = t, i + 1
            if t == "masquerade" and i < n and tok[i] == "to": r["target"], i = tok[i + 1] if i + 1 < n else "", i + 2
        elif t == "reject":
            r["action"], i = "reject", n
        elif t in ("jump", "goto"):
            r["action"], r["target"], i = t, tok[i + 1] if i + 1 < n else "", i + 2
        elif t in ("snat", "dnat", "redirect"):
            r["action"], i = t, i + 1
            if i < n and tok[i] in ("ip", "ip6"): i += 1
            if i < n and tok[i] == "to": r["target"], i = tok[i + 1] if i + 1 < n else "", i + 2
        elif t == "queue": r["action"], i = "queue", n
        else:
            r["extra"].append(t); i += 1
    if r["sport"] in (["1-65535"], ["0-65535"]): r["sport"] = []          # "qualsiasi porta sorgente"
    if r["daddr"] == ["0.0.0.0/0"]: r["daddr"] = []
    if r["saddr"] == ["0.0.0.0/0"]: r["saddr"] = []
    return r


def _ports(vals, names):
    out = []
    for v in vals:
        a, _x, b = v.partition("-")
        out.append(f"{a}–{b}" if b else (f"{v} ({names[v]})" if names.get(v) else v))
    return ", ".join(out)


ACTION_LABEL = {"log": N_("solo registrato nei log"), "accept": N_("permesso"), "drop": N_("bloccato"), "reject": N_("rifiutato"),
                "return": N_("torna alla catena di prima"), "masquerade": N_("NAT (masquerade)"), "snat": N_("NAT verso"), "dnat": N_("inoltrato a"),
                "redirect": N_("rediretto a"), "queue": N_("passato a un programma (coda)"), "continue": N_("prosegue"), "notrack": N_("non tracciato")}
COND_LABEL = {("saddr", False): N_("da {list}"), ("saddr", True): N_("da tutto tranne {list}"),
              ("daddr", False): N_("verso {list}"), ("daddr", True): N_("verso tutto tranne {list}"),
              ("iif", False): N_("entrando da {list}"), ("iif", True): N_("entrando da tutto tranne {list}"),
              ("oif", False): N_("uscendo da {list}"), ("oif", True): N_("uscendo da tutto tranne {list}")}
LIMIT_LABEL = {"second": N_("al massimo {n} al secondo"), "minute": N_("al massimo {n} al minuto"), "hour": N_("al massimo {n} all'ora"),
               "day": N_("al massimo {n} al giorno")}
ENDS = {(True, True): N_("tutto il resto: bloccato (torna in {base}, politica {policy}, registrato nei log)"),
        (True, False): N_("tutto il resto: bloccato (torna in {base}, politica {policy})"),
        (False, True): N_("tutto il resto: PERMESSO (torna in {base}, politica {policy}, registrato nei log)"),
        (False, False): N_("tutto il resto: PERMESSO (torna in {base}, politica {policy})")}


def describe(r, names=None):
    """Regola -> {"what": cosa riguarda, "cond": [condizioni], "action": ..., "label": ...} in italiano."""
    names = names or {}
    P = r["proto"].upper()
    if r["state"]:
        what = _("connessioni già aperte ({states})", states=", ".join(r["state"]))
    elif r["flags"]:
        what = _("pacchetti TCP con flag anomali (tipici delle scansioni)")
    elif r["icmp"]:
        what = "ICMP " + ", ".join(f"{t} ({_(ICMP_NAMES.get(t))})" if t in ICMP_NAMES else t for t in r["icmp"])
    elif r["dport"]:
        tpl = {(True, True): N_("{proto} non {ports}"), (True, False): N_("{proto} {ports}"),
               (False, True): N_("porta non {ports}"), (False, False): N_("porta {ports}")}[(bool(P), "dport" in r["neg"])]
        what = _(tpl, proto=P, ports=_ports(r["dport"], names))
    elif r["sport"]:
        what = _("{proto} dalla porta {ports}" if P else "dalla porta {ports}", proto=P, ports=_ports(r["sport"], names))
    elif P:
        what = _("tutto {proto}", proto=P)
    else:
        what = _("tutto il traffico")
    cond = []
    for key in ("saddr", "daddr", "iif", "oif"):
        if r[key]:
            lab = COND_LABEL[(key, key in r["neg"])]
            cond.append(_(lab, list=", ".join(r[key])))
    if r["sport"] and r["dport"]: cond.append(_("porta di origine {ports}", ports=_ports(r["sport"], {})))
    if r["limit"]:
        num, _x, unit = r["limit"].partition("/")
        lab = LIMIT_LABEL.get(unit)
        cond.append(_(lab, n=num) if lab else _("al massimo {n} per {unit}", n=num, unit=unit))
    if r["extra"]: cond.append(_("altre condizioni: {x}", x=" ".join(r["extra"])[:80]))
    a = r["action"] or ("log" if r["log"] else "")
    act = ACTION_LABEL.get(a, a)
    label = (_("→ catena {name}", name=r["target"]) if a in ("jump", "goto") else
             _(act) + (" " + r["target"] if r["target"] and a in ("snat", "dnat", "redirect", "masquerade") else ""))
    return {"what": what, "cond": cond, "action": a, "label": label, "log": r["log"], "prefix": r["prefix"]}


def allows(r, proto, port):
    """La regola (accept) lascia passare questo protocollo/porta? -> None, "sì" o "solo se ..." (altre condizioni)."""
    if r["action"] != "accept" or r["state"] or r["flags"]: return None
    if r["proto"] and proto and r["proto"].lower() != proto.lower(): return None
    if r["icmp"]: return None
    if r["dport"]:
        try: p = int(port)
        except (TypeError, ValueError): return None
        inside = any(int(a) <= p <= int(b or a) for a, _x, b in (v.partition("-") for v in r["dport"]) if a.isdigit())
        if inside == ("dport" in r["neg"]): return None
    d = describe(r)
    return _("solo {cond}", cond="; ".join(d["cond"])) if d["cond"] else "sì"


# ---------------- analisi di un firewall ----------------
def analyze(chains, rules, hits, blocks, names=None, self_ports=SELF_SERVICES, totals=None):
    """chains: [{table, chain, hook, policy}]; rules: [{table, chain, pos, handle, rule, packets}];
    hits: {(table, chain, handle): pacchetti nelle 24 ore}; blocks: [{chain, proto, port, n}] dai log (24 ore), i più frequenti;
    totals: {catena: blocchi nelle 24 ore in tutto} (senza: somma di blocks).
    -> {"zones": {catena: ...}, "common": [...], "nat": [...], "total_rules": n}"""
    names = names or {}
    by_chain = {}
    for r in sorted(rules, key=lambda r: (r["table"], r["chain"], int(r["pos"]))):
        p = parse(r["rule"])
        pk = r.get("packets")
        by_chain.setdefault((r["table"], r["chain"]), []).append({
            "pos": int(r["pos"]), "handle": r["handle"], "text": r["rule"], "p": p, **describe(p, names),
            "packets": None if pk is None or (isinstance(pk, float) and math.isnan(pk)) else int(pk),
            "hits24": hits.get((r["table"], r["chain"], r["handle"]))})
    info = {(c["table"], c["chain"]): c for c in chains}
    base = [k for k, c in info.items() if c.get("hook") and k[0] == "filter"] or [k for k, c in info.items() if c.get("hook")]
    # da dove si entra in ogni catena di zona, cosa c'è prima (catene comuni) e come finisce il resto
    parents, common = {}, {}
    for b in base:
        lst = by_chain.get(b, [])
        jumps = [x for x in lst if x["action"] in ("jump", "goto") and ZONE_CHAIN.match(x["p"]["target"] or "")]
        first = jumps[0]["pos"] if jumps else 10 ** 6
        last = jumps[-1]["pos"] if jumps else -1
        tail = [x for x in lst if x["pos"] > last]
        end = {"policy": info[b].get("policy") or "accept", "logged": any(x["log"] and not x["p"]["dport"] and not x["p"]["saddr"] and not x["p"]["iif"] for x in tail),
               "base": b[1]}
        for x in lst:
            if x["pos"] < first and x["action"] in ("jump", "goto", "accept", "drop", "reject"):
                common.setdefault(b[1], []).append({"label": x["label"], "what": x["what"], "cond": x["cond"], "target": x["p"]["target"],
                                                    "packets": x["packets"]})
        for x in jumps:
            p = parents.setdefault(x["p"]["target"], {"from": [], "to": [], "via": set(), "end": end, "packets": 0})
            p["from"] += [i for i in x["p"]["iif"] if i not in p["from"]]; p["to"] += [o for o in x["p"]["oif"] if o not in p["to"]]
            p["via"].add(b[1]); p["packets"] += x["packets"] or 0
    common_chains = {}
    for b, lst in common.items():
        for c in lst:
            if c["target"] and c["target"] not in common_chains:
                common_chains[c["target"]] = [{"what": x["what"], "cond": x["cond"], "label": x["label"], "packets": x["packets"]}
                                              for x in by_chain.get(("filter", c["target"]), [])]
    blk = {}
    for bl in blocks: blk.setdefault(bl["chain"], []).append(bl)
    zones = {}
    for (tbl, ch), c in info.items():
        if tbl != "filter" or not ZONE_CHAIN.match(ch): continue
        lst = by_chain.get((tbl, ch), [])
        src, dst = ZONE_CHAIN.match(ch).groups()
        par = parents.get(ch, {"from": [], "to": [], "via": set(), "end": None, "packets": 0})
        last = lst[-1] if lst else None
        if last and last["action"] in ("drop", "reject") and not last["cond"] and not last["p"]["dport"] and not last["p"]["proto"]:
            act = ACTION_LABEL[last["action"]]
            ends = _("tutto il resto: {action} dall'ultima regola della catena", action=_(act))
        elif par["end"]:
            e = par["end"]
            tpl = ENDS[(e["policy"] == "drop", bool(e["logged"]))]
            ends = _(tpl, base=e["base"], policy=e["policy"].upper())
        else:
            ends = _("catena non usata: nessuna regola ci salta dentro")
        bl_out, warn = [], []
        for b in sorted(blk.get(ch, []), key=lambda x: -x["n"]):
            why = None
            for x in lst:
                ok = allows(x["p"], b["proto"], b["port"])
                if ok: why = _("permesso {how}", how=ok) if ok != "sì" else _("una regola lo permette: bloccato prima (es. pacchetto anomalo o fuori connessione)"); break
            hint = ""
            if not why:
                why = _("nessuna regola lo permette")
                if src == "fw" and dst == "wan" and b["port"] in self_ports:
                    svc = self_ports[b["port"]]
                    hint = _("il firewall stesso non riesce a usare {svc} verso internet: probabilmente manca una regola in {chain}", svc=svc, chain=ch)
                    warn.append(hint)
            bl_out.append({**b, "name": names.get(b["port"], ""), "why": why, "hint": hint})
        zones[ch] = {"chain": ch, "src": src, "dst": dst, "from": par["from"], "to": par["to"], "via": sorted(par["via"]),
                     "entered": par["packets"], "ends": ends,
                     "rules": [{k: x[k] for k in ("pos", "handle", "text", "what", "cond", "action", "label", "log", "prefix", "packets", "hits24")} for x in lst],
                     "unused": sum(1 for x in lst if x["packets"] == 0), "blocks": bl_out[:12],
                     "blocked24": totals.get(ch, 0) if totals is not None else sum(b["n"] for b in blk.get(ch, [])), "warn": warn}
    nat = []
    for (tbl, ch), lst in sorted(by_chain.items()):
        if tbl != "nat": continue
        for x in lst:
            if x["action"] in ("masquerade", "snat", "dnat", "redirect"):
                nat.append({"chain": ch, "what": x["what"], "cond": x["cond"], "label": x["label"], "action": x["action"],
                            "packets": x["packets"], "hits24": x["hits24"], "text": x["text"]})
    return {"zones": zones, "common": [{"chain": k, "rules": v} for k, v in common_chains.items()],
            "base": [{"chain": b[1], "hook": info[b].get("hook"), "policy": info[b].get("policy")} for b in base],
            "nat": nat, "total_rules": len(rules)}
