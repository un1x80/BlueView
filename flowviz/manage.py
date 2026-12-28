"""Pagina Gestione (solo admin): aggiungere firewall e costruire la struttura cliente -> sede -> firewall.

Scrive firewalls.json (fleet.save_raw, con copia di sicurezza) e lo rilegge senza riavviare. Le credenziali non passano
mai di qui: nel file vanno solo i NOMI delle variabili di .env (api_token_env...), i valori li mette l'amministratore.
I driver possono offrire:
  setup_steps(fw, bv)   passi da fare sul firewall, già compilati (lista di {"title", "text", "code"})
  probe(session, fw)    prova prima di salvare (es. metriche raggiungibili e interfacce viste), async
"""
import ipaddress, re, unicodedata
import drivers
import fleet as F
from i18n import _

NAME_MAX = 60
HOST_RE = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?$")
IF_RE = re.compile(r"^[A-Za-z0-9_.:@-]{1,32}$")
ENV_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,63}$")
SERIAL_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
TEXT_RE = re.compile(r"^[^\x00-\x1f<>\"\\]{1,60}$")        # nomi di cliente, sede, città: niente caratteri di controllo né markup


def slug(s):
    """Identificativo dal nome: minuscolo, senza accenti, solo lettere, numeri e trattini."""
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", s)).strip("-")[:28] or "fw"


def free_id(base, used):
    fid, n = base, 2
    while fid in used:
        fid = f"{base}-{n}"; n += 1
    return fid


def _ip_or_host(v):
    try:
        return str(ipaddress.ip_address(v))
    except ValueError:
        return v if HOST_RE.match(v) else None


def types():
    """I driver installati, con quello che serve alla procedura."""
    out = []
    for t, d in drivers.AVAILABLE.items():
        c = drivers.caps(t)
        out.append({"type": t, "label": c.get("label") or t, "snmp": bool(c.get("snmp")), "api": bool(c.get("api")),
                    "metrics": c.get("metrics") or "", "default_wan_if": getattr(d, "DEFAULT_WAN_IF", ""),
                    "probe": hasattr(d, "probe")})
    return sorted(out, key=lambda x: (x["type"] != F.DEFAULT_TYPE, x["label"].lower()))


def tree():
    """Clienti -> sedi -> firewall, come sono ora (anche i dimostrativi, segnati)."""
    out = {}
    for f in F.FWS:
        t = out.setdefault(f["tenant"] or "", {})
        s = t.setdefault(f["site"], {"city": f["city"], "fws": []})
        s["city"] = s["city"] or f["city"]
        s["fws"].append({"id": f["id"], "name": f["name"], "type": f["type"], "host": f["host"], "demo": f["demo"]})
    return [{"tenant": t, "sites": [{"site": s, **v} for s, v in sorted(sites.items())]} for t, sites in sorted(out.items())]


def build(body, self_id=None):
    """Dal modulo della procedura alla voce di firewalls.json. Restituisce (voce, errori): errori = {campo: messaggio}.
    self_id = firewall che si sta modificando (non conta come doppione di se stesso)."""
    g = lambda k: str(body.get(k) or "").strip()
    err, r = {}, {}
    typ = g("type") or F.DEFAULT_TYPE
    if typ not in drivers.AVAILABLE:
        err["type"] = _("tipo di firewall non installato")
    caps = drivers.caps(typ)
    name = g("name")
    if not TEXT_RE.match(name):
        err["name"] = _("nome obbligatorio, al massimo {n} caratteri", n=NAME_MAX)
    for k in ("tenant", "site", "city"):
        if g(k) and not TEXT_RE.match(g(k)):
            err[k] = _("al massimo {n} caratteri, senza < > \" \\", n=NAME_MAX)
    if not g("site"):
        err["site"] = _("scegli o scrivi la sede")
    host = g("host")
    if host and not _ip_or_host(host):
        err["host"] = _("indirizzo IP o nome non valido")
    senders = [s for s in re.split(r"[\s,]+", g("syslog_from")) if s]
    for s in senders:
        if not _ip_or_host(s):
            err["syslog_from"] = _("indirizzo IP o nome non valido: {v}", v=s)
    serial = g("serial")
    if serial and not SERIAL_RE.match(serial):
        err["serial"] = _("numero di serie non valido")
    if not (host or senders or serial):
        err["host"] = _("serve almeno l'indirizzo di gestione, quello da cui arrivano i log o il numero di serie")
    wan = g("wan_if").split()
    if len(wan) > 8 or any(not IF_RE.match(w) for w in wan):
        err["wan_if"] = _("nomi di interfaccia separati da spazi (es. ppp0 eth1)")
    envs = {}
    for k in ("api_token_env", "api_user_env", "api_pass_env"):
        if g(k):
            if not caps.get("api"):
                continue
            if not ENV_RE.match(g(k)):
                err[k] = _("nome di variabile: lettere maiuscole, numeri e _ (es. FW_SEDE_TOKEN)")
            envs[k] = g(k)
    if bool(envs.get("api_user_env")) != bool(envs.get("api_pass_env")):
        err["api_pass_env"] = _("servono sia utente sia password, oppure un token")
    snmp = g("snmp_auth")
    if snmp and (not caps.get("snmp") or not re.match(r"^[A-Za-z0-9_-]{1,40}$", snmp)):
        err["snmp_auth"] = _("nome dell'autenticazione SNMP non valido")
    # nessun altro firewall deve già prendere questi log
    for f in F.FWS:
        if f["id"] == self_id: continue
        for s in senders or ([host] if host else []):
            if s in f["senders"]:
                err["syslog_from"] = _("i log da {v} li riceve già {fw}", v=s, fw=f["name"])
        if serial and serial in f["serials"]:
            err["serial"] = _("questo numero di serie è già di {fw}", fw=f["name"])
    if err:
        return None, err
    r["id"] = free_id(slug(name), {f["id"] for f in F.FWS} | {str(x.get("id", "")) for x in F.read_raw()})
    r.update({"name": name, "type": typ, "tenant": g("tenant"), "site": g("site")})
    if g("city"): r["city"] = g("city")
    if host: r["host"] = host
    if senders and senders != [host]: r["syslog_from"] = senders
    if serial: r["serial"] = serial
    if wan: r["wan_if"] = " ".join(wan)
    if snmp: r["snmp_auth"] = snmp
    r.update(envs)
    return r, {}


def add(body):
    """Aggiunge il firewall in firewalls.json e lo rende attivo subito."""
    if not F.writable():
        return None, _not_writable()
    r, err = build(body)
    if err:
        return None, err
    lst = F.read_raw()
    lst.append(r)
    _write(lst)
    return r, {}


# campi che il modulo gestisce: in modifica si riscrivono questi, il resto della voce (demo, embed_key_env, campi propri
# del driver come api_port o vdom, silent_min, lat/lon...) resta com'era
FORM_KEYS = ("name", "tenant", "site", "city", "host", "syslog_from", "serial", "wan_if", "snmp_auth",
             "api_token_env", "api_user_env", "api_pass_env")


def _write(lst):
    F.save_raw(lst)
    F.reload()
    F.write_prom_targets()


def _not_writable():
    return {"_": _("firewalls.json non è scrivibile da BlueView: vedi la guida (permessi del file)")}


def form_of(fid):
    """I valori attuali di un firewall per il modulo di modifica (solo nomi delle variabili, mai i valori)."""
    r = next((x for x in F.read_raw() if isinstance(x, dict) and x.get("id") == fid), None)
    f = F.BY_ID.get(fid)
    if r is None or f is None:
        return None
    sf = r.get("syslog_from") or []
    return {"id": fid, "type": f["type"], "demo": f["demo"], "name": f["name"], "tenant": f["tenant"], "site": f["site"],
            "city": r.get("city") or "", "host": r.get("host") or "", "syslog_from": " ".join([sf] if isinstance(sf, str) else sf),
            "serial": " ".join(f["serials"]) if not f["demo"] else "", "wan_if": r.get("wan_if") or "",
            "snmp_auth": r.get("snmp_auth") or "", **{k: r.get(k) or "" for k in ("api_token_env", "api_user_env", "api_pass_env")}}


def update(fid, body):
    """Modifica un firewall (nome, cliente, sede, indirizzi...). L'id e il tipo non cambiano: lo storico resta suo."""
    if not F.writable(): return None, _not_writable()
    lst = F.read_raw()
    i = next((n for n, x in enumerate(lst) if isinstance(x, dict) and x.get("id") == fid), None)
    f = F.BY_ID.get(fid)
    if i is None or f is None: return None, {"_": _("firewall non trovato")}
    old = lst[i]
    if f["demo"]:      # dimostrativo: si cambiano solo nome e posizione, gli indirizzi sono finti
        g = lambda k: str(body.get(k) or "").strip()
        err = {k: _("al massimo {n} caratteri, senza < > \" \\", n=NAME_MAX) for k in ("name", "tenant", "site", "city") if g(k) and not TEXT_RE.match(g(k))}
        if not g("name"): err["name"] = _("nome obbligatorio, al massimo {n} caratteri", n=NAME_MAX)
        if not g("site"): err["site"] = _("scegli o scrivi la sede")
        if err: return None, err
        new = {**old, "name": g("name"), "tenant": g("tenant"), "site": g("site")}
        if g("city"): new["city"] = g("city")
        else: new.pop("city", None)
    else:
        r, err = build({**body, "type": f["type"]}, self_id=fid)
        if err: return None, err
        new = {k: v for k, v in old.items() if k not in FORM_KEYS}
        new.update({k: v for k, v in r.items() if k != "id"})
        new["id"] = fid
        new = {"id": fid, **{k: v for k, v in new.items() if k != "id"}}
    lst[i] = new
    _write(lst)
    return new, {}


def remove(fid):
    """Toglie il firewall da BlueView. I dati già raccolti (log, metriche) restano finché scadono; non si vedono più."""
    if not F.writable(): return False, _not_writable()
    lst = F.read_raw()
    rest = [x for x in lst if not (isinstance(x, dict) and x.get("id") == fid)]
    if len(rest) == len(lst): return False, {"_": _("firewall non trovato")}
    _write(rest)
    return True, {}


def rename_group(body):
    """Rinomina un cliente (tutti i suoi firewall) o una sede (anche spostandola in un altro cliente, e la città)."""
    if not F.writable(): return 0, _not_writable()
    g = lambda k: str(body.get(k) or "").strip()
    tenant, site, new = g("tenant"), g("site"), g("new")
    if new and not TEXT_RE.match(new):                  # cliente vuoto = firewall senza cliente (ammesso)
        return 0, {"new": _("al massimo {n} caratteri, senza < > \" \\", n=NAME_MAX)}
    if site and not new:
        return 0, {"new": _("scegli o scrivi la sede")}
    new_tenant = g("new_tenant") if "new_tenant" in body else tenant
    if new_tenant and not TEXT_RE.match(new_tenant):
        return 0, {"new_tenant": _("al massimo {n} caratteri, senza < > \" \\", n=NAME_MAX)}
    city = g("city")
    if city and not TEXT_RE.match(city):
        return 0, {"city": _("al massimo {n} caratteri, senza < > \" \\", n=NAME_MAX)}
    ids = {f["id"] for f in F.FWS if f["tenant"] == tenant and (not site or f["site"] == site)}
    if not ids: return 0, {"_": _("niente da cambiare")}
    lst = F.read_raw()
    for x in lst:
        if isinstance(x, dict) and x.get("id") in ids:
            if site:
                x["site"] = new; x["tenant"] = new_tenant
                if "city" in body:
                    if city: x["city"] = city
                    else: x.pop("city", None)
            else:
                x["tenant"] = new
    _write(lst)
    return len(ids), {}


def env_lines(r):
    """Le righe da aggiungere a .env per le credenziali indicate (i valori li scrive l'amministratore)."""
    return [f"{r[k]}=" for k in ("api_token_env", "api_user_env", "api_pass_env") if r.get(k)]


def setup_steps(fw, bv):
    d = drivers.AVAILABLE.get(fw.get("type") or F.DEFAULT_TYPE)
    if d is not None and hasattr(d, "setup_steps"):
        return d.setup_steps(fw, bv)
    return [{"title": _("Invio dei log"), "text": _("Configura il firewall perché mandi i syslog a {bv}, porta 514 (TCP o UDP). Le istruzioni complete sono nella guida del driver.", bv=bv), "code": ""}]
