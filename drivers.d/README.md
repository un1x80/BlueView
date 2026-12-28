# Driver aggiuntivi / Additional drivers

Ogni driver aggiuntivo è una cartella qui dentro: `drivers.d/<nome>/`. Il driver firewallo è di serie e non sta qui.
*Each additional driver is a folder in here: `drivers.d/<name>/`. The firewallo driver is built in and does not live here.*

## Installare / Installing
```
tar xzf blueview-driver-<nome>-<versione>.tar.gz -C drivers.d/
tools/blueview drivers sync
sudo docker compose up -d --build --force-recreate --remove-orphans
tools/blueview drivers          # elenco dei driver installati / installed drivers
```
Aggiornare = sostituire la cartella; togliere = cancellarla (poi `sync` e `up` come sopra).
In Panoramica un driver che richiede una BlueView più recente compare come non installato, con il motivo.
*Updating = replacing the folder; removing = deleting it (then `sync` and `up` as above).*

## Contenuto di una cartella / Folder contents

| File | Obbligatorio | A cosa serve |
|---|---|---|
| `driver.json` | sì | `name`, `version`, `requires` (versione minima di BlueView), `label`, `license` |
| `driver.py` | sì | modulo per flowviz: `CAPS`, `prepare`, `queries`, `prom_target`, `background`, `inspect`, `DEMO` (firewall dimostrativi)… (vedi `flowviz/drivers/__init__.py`) |
| altri `*.py` | no | moduli del driver, importabili per nome da `driver.py` |
| `vector.yaml` | sì | parser dei log: legge `syslog_udp`/`syslog_tcp`, scarta con `abort` ciò che non è suo, produce `drv_<nome>_out*` nel modello comune |
| `prometheus.yml` | no | `scrape_configs:` per le metriche del driver |
| `snmp.yml` | no | moduli e autenticazioni per **snmp-exporter**, che è del core e li carica da solo; nomi dei moduli e delle autenticazioni con il prefisso del driver (es. `<driver>_v3`), per non scontrarsi con gli altri |
| `compose.yml` | no | aggiunte ai servizi: per snmp-exporter solo `environment` con le credenziali (si sommano a quelle degli altri driver), oppure servizi in più con un nome proprio. Percorsi relativi alla cartella di BlueView |
| `lang/<lingua>.json` | no | traduzioni dei testi del driver (chiave = testo italiano) |
| `docs/` | no | guida del driver |
| `LICENSE` | consigliato | licenza del driver |

Licenza: un driver aggiuntivo può avere una licenza propria se è un *driver autorizzato* ai sensi di
[LICENSE-EXCEPTION](../LICENSE-EXCEPTION).
*Licence: an additional driver may have its own licence if it is an Authorised Driver under [LICENSE-EXCEPTION](../LICENSE-EXCEPTION).*
