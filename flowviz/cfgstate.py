"""Configurazione letta dai firewall, per firewall: la riempiono i driver che hanno un'API (o la demo).
Senza driver con API resta vuota e le pagine che la usano (Configurazione, Mappa sedi) mostrano solo ciò che sanno dai log."""
states = {}      # fw id -> {"fetched", "error", "data", "checks", "denied"}

def state(fid):
    return states.setdefault(fid, {"fetched": None, "error": "", "data": {}, "checks": [], "denied": []})
