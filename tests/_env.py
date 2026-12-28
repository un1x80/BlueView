"""Ambiente dei test: va importato PRIMA dei moduli di flowviz (che leggono la configurazione all'import).
Database, cartelle e firewalls.json sono temporanei: i dati veri (/data, /config) non vengono toccati."""
import hashlib, os, socket, sys, tempfile

if "BV_TEST_TMP" not in os.environ:
    TMP = tempfile.mkdtemp(prefix="bvtest-")
    os.environ["BV_TEST_TMP"] = TMP

    def free_port():
        s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p

    idp, bv = free_port(), free_port()
    salt = b"0123456789abcdef"; n, r, p = 2 ** 14, 8, 1
    pw_hash = f"scrypt:{n}:{r}:{p}:{salt.hex()}:" + hashlib.scrypt(b"password-di-prova", salt=salt, n=n, r=r, p=p).hex()
    os.environ.update({
        "DEVICES_DB": os.path.join(TMP, "devices.db"),
        "FIREWALLS_FILE": os.path.join(os.path.dirname(os.path.abspath(__file__)), "firewalls.test.json"),
        "PROM_SD_DIR": os.path.join(TMP, "sd"), "ZONES_CSV": os.path.join(TMP, "zones", "zones.csv"),
        "GEOIP_DIR": os.path.join(TMP, "geoip"), "BACKUP_DIR": os.path.join(TMP, "backup"), "PAIR_FILE": os.path.join(TMP, "pairings.json"),
        "SESSION_SECRET": "segreto-di-prova",
        "LOCAL_ADMIN_USER": "admin", "LOCAL_ADMIN_PASSWORD_HASH": pw_hash,
        "BLUEVIEW_URL": f"http://127.0.0.1:{bv}", "TEST_BV_PORT": str(bv), "TEST_IDP_PORT": str(idp),
        "OIDC_ISSUER": f"http://127.0.0.1:{idp}/", "OIDC_CLIENT_ID": "blueview", "OIDC_CLIENT_SECRET": "segreto-client",
        "OIDC_ADMIN_GROUPS": "bv-admin", "OIDC_VIEWER_GROUPS": "bv-viewer",
        "FW_SILENT_MIN": "15",
    })
    for d in ("sd", "zones", "geoip", "backup"): os.makedirs(os.path.join(TMP, d), exist_ok=True)
    # driver aggiuntivi di prova: uno valido (con un modulo suo e una traduzione) e uno che richiede una BlueView futura
    DRV = os.path.join(TMP, "drivers.d"); os.environ["DRIVERS_DIR"] = DRV
    files = {
        "prova/driver.json": '{"name": "prova", "version": "1.2.3", "requires": "0.1.0"}',
        "prova/driver.py": 'import aiuto\nCAPS = {"label": "Prova", "metrics": "node_exporter"}\nDEFAULT_WAN_IF = aiuto.WAN\n'
                           'def inspect(ev, f, mac, t, is_private, raise_alert):\n    return ev.get("log_type") == "Prova"\n'
                           'class DEMO:\n    JOB = "prova"\n    PROFILES = {"sede-prova": {}}\n',
        "prova/aiuto.py": 'WAN = "wan0"\n',
        "prova/lang/en.json": '{"Testo del driver di prova": "Test driver text"}',
        "futuro/driver.json": '{"name": "futuro", "version": "1.0.0", "requires": "99.0.0"}',
        "futuro/driver.py": 'raise RuntimeError("non deve essere caricato")\n',
    }
    for p, txt in files.items():
        os.makedirs(os.path.dirname(os.path.join(DRV, p)), exist_ok=True)
        with open(os.path.join(DRV, p), "w") as f: f.write(txt)

APP_DIR = os.environ.get("FLOWVIZ_DIR", "/app")
if APP_DIR not in sys.path: sys.path.insert(0, APP_DIR)
