"""Firewall muto: allarme quando un firewall smette di mandare log o le sue metriche non arrivano più.

- log: nessun evento da più di SILENT_MIN minuti (dall'avvio di BlueView se non ne è mai arrivato uno) -> gravità alta
- metriche: la raccolta di Prometheus (node_exporter, SNMP) fallisce da più di SILENT_MIN minuti -> gravità media
Un allarme per episodio; quando i dati tornano, il dettaglio dell'allarme dice quando sono ripresi.
Per firewall: "silent_min" in firewalls.json (0 = mai). I firewall dimostrativi non si controllano.
"""
import os, time

import fleet as F
import security as S

SILENT_MIN = float(os.environ.get("FW_SILENT_MIN", "15"))

_ep = {}        # (fid, "logs"|"metrics") -> {"since": inizio del silenzio, "alert": id allarme o None}


def _hm(t):
    return time.strftime("%d/%m %H:%M", time.localtime(t))


def _mins(s):
    m = int(s // 60)
    return f"{m // 60} h {m % 60} min" if m >= 120 else f"{m} minuti"


def limit_of(fw):
    v = fw.get("silent_min")
    return SILENT_MIN * 60 if v is None else float(v) * 60


def check(now, started, last_event, metrics_up, raise_=None):
    """last_event(fid) -> epoch dell'ultimo log o None; metrics_up(fid) -> True/False, None se il firewall non ha metriche.
    started = avvio di BlueView (base per chi non ha ancora mandato niente). Restituisce gli episodi aperti adesso."""
    raise_ = raise_ or S._raise
    open_ = []
    for fw in F.FWS:
        if fw["demo"]: continue
        lim = limit_of(fw)
        if lim <= 0: continue
        fid = fw["id"]
        last = last_event(fid)
        _step(fid, "logs", now, last is None and now - started > lim or last is not None and now - last > lim,
              last if last is not None else started, lim, fw, raise_, never=last is None)
        up = metrics_up(fid)
        _step(fid, "metrics", now, up is False, None, lim, fw, raise_)
        open_ += [k for k in ((fid, "logs"), (fid, "metrics")) if _ep.get(k, {}).get("alert")]
    return open_


def _step(fid, what, now, bad, since_hint, lim, fw, raise_, never=False):
    k = (fid, what)
    ep = _ep.get(k)
    if bad:
        if ep is None:
            ep = _ep[k] = {"since": since_hint if since_hint is not None else now, "alert": None}
        if ep["alert"] is None and now - ep["since"] >= (0 if what == "logs" else lim):
            if what == "logs":
                title = f"Il firewall {fw['name']} non manda log da {_mins(now - ep['since'])}"
                det = ("nessun log da quando BlueView è partito alle " if never else "ultimo log alle ") + _hm(ep["since"]) + \
                      " · controlla che il firewall sia acceso e raggiungibile e che mandi i log a BlueView"
                ep["alert"] = raise_("fw_silent", S.HIGH, now, title, det, fw=fid, key_extra=str(int(ep["since"])))
            else:
                title = f"Le metriche del firewall {fw['name']} non arrivano da {_mins(now - ep['since'])}"
                det = "Prometheus non riesce a leggerle (node_exporter o SNMP) dalle " + _hm(ep["since"]) + \
                      " · controlla che il servizio sia attivo sul firewall e che la porta sia aperta verso BlueView"
                ep["alert"] = raise_("metrics_silent", S.MED, now, title, det, fw=fid, key_extra=str(int(ep["since"])))
    elif ep is not None:
        if ep["alert"]:
            S.db.execute("UPDATE alerts SET detail = detail || ? WHERE id=?",
                         (f" · ripresi alle {_hm(now)} dopo {_mins(now - ep['since'])}", ep["alert"]))
        _ep.pop(k, None)
