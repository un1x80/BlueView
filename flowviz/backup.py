"""Backup del database di BlueView (dispositivi, nomi, allarmi, traffico per dispositivo).

- ogni notte una copia coerente di devices.db in /data/backup (volume flowviz-data), tenute le ultime KEEP
- su richiesta (solo admin) un archivio .tar.gz da scaricare: devices.db + firewalls.json + LEGGIMI.txt
Non contiene .env (credenziali) né lo storico di Loki/Prometheus: vedi docs/INSTALL-blueview.md, "Backup e ripristino".
"""
import asyncio, glob, io, os, sqlite3, tarfile, tempfile, time

import devices as D
from i18n import _

DIR = os.environ.get("BACKUP_DIR", "/data/backup")
KEEP = int(os.environ.get("BACKUP_KEEP", "7"))
HOUR = int(os.environ.get("BACKUP_HOUR", "3"))          # ora locale della copia notturna
FW_FILE = os.environ.get("FIREWALLS_FILE", "/config/firewalls.json")
status = {"last": None, "error": "", "file": ""}

README = """Backup di BlueView ({when})

devices.db       registro dei dispositivi (nomi, stato), allarmi, traffico per dispositivo (90 giorni)
firewalls.json   elenco dei firewall

NON contiene:
- .env (credenziali e password): copialo a parte, in un posto sicuro
- lo storico dei log (Loki) e delle metriche (Prometheus): si ricostruisce con il tempo

Ripristino: docs/INSTALL-blueview.md, sezione "Backup e ripristino".
"""


def snapshot(dest):
    """Copia coerente del database anche mentre è in uso (API di backup di SQLite, con una connessione sua)."""
    src = sqlite3.connect(D.DB_PATH)
    try:
        out = sqlite3.connect(dest)
        with out: src.backup(out)
        out.close()
    finally:
        src.close()


def nightly_once(now=None):
    os.makedirs(DIR, exist_ok=True)
    name = os.path.join(DIR, time.strftime("devices-%Y%m%d.db", time.localtime(now or time.time())))
    snapshot(name + ".tmp"); os.replace(name + ".tmp", name)
    for old in sorted(glob.glob(os.path.join(DIR, "devices-*.db")))[:-KEEP]:
        os.remove(old)
    status.update(last=time.time(), error="", file=os.path.basename(name))
    return name


def archive():
    """Archivio .tar.gz da scaricare (bytes)."""
    buf = io.BytesIO()
    with tempfile.TemporaryDirectory() as td:
        db = os.path.join(td, "devices.db"); snapshot(db)
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            tar.add(db, arcname="blueview-backup/devices.db")
            if os.path.exists(FW_FILE): tar.add(FW_FILE, arcname="blueview-backup/firewalls.json")
            txt = _(README, when=time.strftime("%d/%m/%Y %H:%M")).encode()          # nella lingua di chi lo scarica
            ti = tarfile.TarInfo("blueview-backup/" + _("LEGGIMI.txt")); ti.size = len(txt); ti.mtime = time.time()
            tar.addfile(ti, io.BytesIO(txt))
    return buf.getvalue()


def _last_existing():
    files = sorted(glob.glob(os.path.join(DIR, "devices-*.db")))
    if files: status.update(last=os.path.getmtime(files[-1]), file=os.path.basename(files[-1]))


async def loop():
    _last_existing()
    while True:
        now = time.time(); lt = time.localtime(now)
        nxt = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, HOUR, 0, 0, 0, 0, -1))
        if nxt <= now: nxt += 86400
        # all'avvio: se manca la copia di oggi (o di ieri notte) la fa subito
        if not status["last"] or now - status["last"] > 26 * 3600: nxt = now + 120
        await asyncio.sleep(nxt - now)
        try:
            await asyncio.get_running_loop().run_in_executor(None, nightly_once)
        except Exception as e:
            status["error"] = (str(e) or type(e).__name__)[:160]; print("backup non riuscito:", status["error"])
            await asyncio.sleep(3600)
