"""Solo per lo sviluppo (docker-compose.dev.yml): avvia flowviz dalla cartella montata e lo riavvia quando cambia
un file .py o un dizionario delle lingue. HTML, CSS e JS non richiedono riavvio: basta ricaricare la pagina."""
import os, subprocess, sys, time

ROOTS = [r for r in sys.argv[2:] if os.path.isdir(r)]


def stato():
    out = {}
    for root in ROOTS:
        for dp, dn, fs in os.walk(root):
            dn[:] = [d for d in dn if d != "__pycache__"]
            for f in fs:
                if f.endswith((".py", ".json")) and "static" not in dp:
                    p = os.path.join(dp, f)
                    try: out[p] = os.stat(p).st_mtime
                    except OSError: pass
    return out


prima = stato()
while True:
    proc = subprocess.Popen([sys.executable, "-u", sys.argv[1]])
    while proc.poll() is None:
        time.sleep(1)
        ora = stato()
        if ora != prima:
            cambiati = sorted(set(ora.items()) ^ set(prima.items()))
            print(f"sviluppo: cambiato {os.path.basename(cambiati[0][0])}, riavvio flowviz", flush=True)
            prima = ora
            proc.terminate()
            try: proc.wait(10)
            except subprocess.TimeoutExpired: proc.kill()
            break
    else:
        print(f"sviluppo: flowviz uscito (codice {proc.returncode}), riparto quando cambia un file", flush=True)
        while stato() == prima: time.sleep(1)
        prima = stato()
