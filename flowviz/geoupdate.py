"""Aggiornamento automatico del database IP -> paese (DB-IP IP to Country Lite, CC BY 4.0, https://db-ip.com).

DB-IP pubblica una versione nuova ogni mese. Qui si scarica quella del mese corrente (se non c'è ancora, la si
riprova più tardi), si controlla che sia un database valido e si sostituisce il file nella cartella geoip/,
che Vector rilegge da solo. Il mese della versione installata è in geoip/.version.
"""
import asyncio, gzip, os, time

DIR = os.environ.get("GEOIP_DIR", "/geoip")
FILE = "dbip-country-lite.mmdb"
URL = "https://download.db-ip.com/free/dbip-country-lite-{ym}.mmdb.gz"
MARK = b"\xab\xcd\xefMaxMind.com"      # inizio dei metadati di ogni file .mmdb
status = {"version": "", "updated": None, "error": "", "checked": None}


def path(): return os.path.join(DIR, FILE)


def valid(data):
    """Un .mmdb plausibile: abbastanza grande e con i metadati MaxMind nella parte finale."""
    return len(data) > 1_000_000 and MARK in data[-200_000:]


def installed_version():
    try:
        with open(os.path.join(DIR, ".version")) as f: return f.read().strip()
    except OSError: return ""


def _refresh_status():
    status["version"] = installed_version()
    try: status["updated"] = os.path.getmtime(path())
    except OSError: status["updated"] = None


def install(data, ym):
    """Sostituisce il database in modo atomico (Vector non vede mai un file a metà)."""
    if not valid(data): raise ValueError("file scaricato non valido")
    tmp = os.path.join(DIR, "." + FILE + ".tmp")
    with open(tmp, "wb") as f: f.write(data)
    os.replace(tmp, path())
    with open(os.path.join(DIR, ".version.tmp"), "w") as f: f.write(ym + "\n")
    os.replace(os.path.join(DIR, ".version.tmp"), os.path.join(DIR, ".version"))


async def update_once(session, now=None):
    ym = time.strftime("%Y-%m", time.localtime(now or time.time()))
    status["checked"] = time.time()
    if installed_version() == ym and os.path.exists(path()):
        status["error"] = ""; return False
    try:
        async with session.get(URL.format(ym=ym)) as r:
            if r.status == 404:           # nei primi giorni del mese la versione nuova può non esserci ancora
                status["error"] = "" if os.path.exists(path()) else f"versione {ym} non ancora pubblicata"
                return False
            if r.status != 200: raise RuntimeError(f"HTTP {r.status}")
            gz = await r.read()
        data = await asyncio.get_running_loop().run_in_executor(None, gzip.decompress, gz)
        install(data, ym)
        status["error"] = ""; print(f"database GeoIP aggiornato alla versione {ym}")
        return True
    except Exception as e:
        status["error"] = (str(e) or type(e).__name__)[:160]
        print("aggiornamento GeoIP non riuscito:", status["error"])
        return False
    finally:
        _refresh_status()


async def loop(session):
    _refresh_status()
    if not os.path.isdir(DIR): status["error"] = "cartella geoip non montata"; return
    if os.path.exists(path()): await asyncio.sleep(60)     # c'è già: prima lascia scaricare il resto (liste di IP malevoli)
    while True:
        await update_once(session)
        # errore: riprova presto se il file manca del tutto (es. cartella non ancora scrivibile al primo avvio)
        await asyncio.sleep((60 if not os.path.exists(path()) else 600) if status["error"] else 6 * 3600)
