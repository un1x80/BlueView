"""Driver dei vendor: un modulo per tipo di firewall ("type" in firewalls.json).

Due posti:
- driver di serie, in questa cartella (flowviz/drivers/<tipo>.py): fanno parte dell'immagine;
- driver aggiuntivi, una cartella ciascuno in drivers.d/<tipo>/ (DRIVERS_DIR, montata da docker compose), con
  driver.json (nome, versione, versione minima di BlueView), driver.py e gli altri file del driver
  (vector.yaml, prometheus.yml, compose.yml, lang/, eventuali altri moduli Python che driver.py importa).
Un driver non installato = file o cartella assente: i firewall di quel tipo restano in elenco come "driver non installato".

Ogni modulo può definire:
  CAPS     cosa offre il vendor (snmp, api, label)
  prepare(ev, fw)   ritocca un evento già nel modello comune prima che lo usi il core
  background(session)   attività periodiche del driver (es. lettura della configurazione via API): lista di coroutine
  inspect(ev, f, mac, t, is_private, raise_alert)   allarmi propri del vendor (es. verdetti IPS/antivirus del firewall);
                    True = evento già trattato, il core non applica le sue regole
  DEMO     modulo con firewall dimostrativi (dati simulati), se il driver li offre: JOB (= tipo), PROFILES,
           PROFILE_FW, profile_of(fw), Demo(fw, ingest, loki_push).run(), status(fw, live); facoltativi
           setup_configs(fws) e history(fw, secs, step)
"""
import glob, importlib, importlib.util, json, os, pkgutil, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
DRIVERS_DIR = os.environ.get("DRIVERS_DIR", os.path.join(os.path.dirname(HERE), "drivers.d"))
try:
    with open(os.path.join(os.path.dirname(HERE), "VERSION")) as _f: VERSION = _f.read().strip()
except OSError: VERSION = "0.0.0"

AVAILABLE = {}       # tipo -> modulo
INFO = {}            # tipo -> {"version", "external", "error"} (anche per i driver aggiuntivi non caricati)


def _ver(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v))[:3]) + (0,) * (3 - len(re.findall(r"\d+", str(v))[:3]))


for _m in pkgutil.iter_modules([HERE]):
    try:
        AVAILABLE[_m.name] = importlib.import_module(f"{__name__}.{_m.name}")
        INFO[_m.name] = {"version": VERSION, "external": False, "error": ""}
    except Exception as e: print("driver", _m.name, "non caricato:", e)

for _dir in sorted(glob.glob(os.path.join(DRIVERS_DIR, "*", "driver.json"))):
    _dir = os.path.dirname(_dir)
    _name = os.path.basename(_dir)
    try:
        with open(os.path.join(_dir, "driver.json"), encoding="utf-8") as _f: _meta = json.load(_f)
        _name = _meta.get("name") or _name
        INFO[_name] = {"version": str(_meta.get("version", "")), "external": True, "error": ""}
        _req = str(_meta.get("requires", "")).lstrip(">= ")
        if _req and _ver(VERSION) < _ver(_req):
            INFO[_name]["error"] = f"richiede BlueView {_req}"
            print(f"driver {_name} non caricato: richiede BlueView {_req} (questa è la {VERSION})"); continue
        if _name in AVAILABLE:
            INFO[_name]["error"] = "nome già usato da un altro driver"
            print(f"driver {_name} non caricato: nome già usato"); continue
        if _dir not in sys.path: sys.path.append(_dir)          # i moduli del driver si importano tra loro per nome
        _spec = importlib.util.spec_from_file_location(f"bv_driver_{_name}", os.path.join(_dir, "driver.py"))
        _mod = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(_mod)
        _mod.DRIVER_DIR = _dir
        AVAILABLE[_name] = _mod
        print(f"driver {_name} {INFO[_name]['version']} caricato da {_dir}")
    except Exception as e:
        INFO.setdefault(_name, {"version": "", "external": True})["error"] = "non caricato: " + (str(e) or type(e).__name__)[:120]
        print("driver", _name, "non caricato:", e)


def caps(t):
    d = AVAILABLE.get(t)
    if d: return dict(getattr(d, "CAPS", {}), installed=True, version=INFO.get(t, {}).get("version", ""))
    return {"installed": False, "label": t, "error": INFO.get(t, {}).get("error", "")}


def demos():
    """Moduli dei firewall dimostrativi offerti dai driver installati: tipo -> modulo (vuoto se nessuno)."""
    return {n: d.DEMO for n, d in AVAILABLE.items() if getattr(d, "DEMO", None) is not None}


def demo():
    """Il primo modulo dimostrativo (per chi ne vuole uno solo; None se nessuno)."""
    return next(iter(demos().values()), None)


def lang_files():
    """Dizionari delle lingue portati dai driver aggiuntivi: drivers.d/<tipo>/lang/<lingua>.json."""
    return sorted(f for n, d in AVAILABLE.items() if INFO.get(n, {}).get("external")
                  for f in glob.glob(os.path.join(d.DRIVER_DIR, "lang", "*.json")))


def background(session):
    """Attività periodiche di tutti i driver installati (il core non sa cosa fanno)."""
    out = []
    for name, d in AVAILABLE.items():
        if hasattr(d, "background"):
            try: out += list(d.background(session))
            except Exception as e: print("driver", name, "attività non avviate:", e)
    return out


def inspect(fw, *a):
    d = AVAILABLE.get(fw.get("type")) if fw else None
    if d is not None and hasattr(d, "inspect"):
        try: return bool(d.inspect(*a))
        except Exception as e: print("driver", fw.get("type"), "controllo non riuscito:", e)
    return False


def prepare(ev, fw):
    d = AVAILABLE.get(fw.get("type"))
    if d is not None and hasattr(d, "prepare"): d.prepare(ev, fw)
