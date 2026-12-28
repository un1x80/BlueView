# BlueView

**Una sola dashboard per tutti i firewall di un'azienda e delle sue sedi.**

*[English version](README.en.md)*

BlueView raccoglie i log e le metriche dei firewall e li mostra in tempo reale in un'unica pagina web.
Ci trovi chi sta usando la rete, quanto traffico fa e verso dove, cosa viene bloccato e da quale paese
arriva, lo stato delle sedi e delle VPN, e gli allarmi da guardare.
È pensato per chi gestisce la rete di un cliente con più sedi: un'installazione per cliente, con tutti i
suoi firewall, anche di marche diverse.

L'interfaccia è in **italiano e in inglese**: la lingua predefinita dell'installazione si sceglie con
`BLUEVIEW_LANG` in `.env` e ogni utente può cambiarla in alto a destra.

---

## Cosa fa

| Pagina | Cosa mostra |
|---|---|
| **Panoramica** | tutti i firewall a colpo d'occhio: raggiungibili, banda WAN, CPU/RAM, allarmi aperti, ultimo log |
| **Mappa sedi e VPN** | le sedi del cliente, le reti di ciascuna e i tunnel VPN tra loro, con lo stato in tempo reale |
| **Globo** | da quali paesi arrivano i tentativi di accesso bloccati, in diretta o nelle ultime ore/giorni |
| **Live** | grafo animato dell'ultimo minuto: dispositivi della rete, destinazioni, byte e connessioni bloccate |
| **Zone** | (firewallo) le catene da zona a zona (`lan2wan`, `fw2wan`…): traffico dell'ultimo minuto e **regole** in italiano, con contatori, regole mai usate, blocchi delle ultime 24 ore spiegati ("nessuna regola permette UDP 123") e NAT |
| **Allarmi** | eventi da guardare, con gravità: dispositivi nuovi, contatti con IP malevoli noti, scansioni, "chi consuma la banda", firewall che non mandano più log o metriche |
| **Dispositivi** | ogni dispositivo riconosciuto dal MAC, con nome, produttore, storico degli IP, traffico e destinazioni. I dispositivi nuovi vanno riconosciuti ("Chi è questo?") |
| **Traffico** | chi consuma di più, applicazioni, paesi e domini, nel periodo scelto |
| **Attacchi** | blocchi da internet: IP, porte, paesi più insistenti, con scheda di approfondimento per ogni IP |
| **Stato** | CPU, RAM, disco, uptime, interfacce, storico della banda WAN |
| **Configurazione** | controlli automatici sulla configurazione del firewall (dove il firewall lo permette) |

Inoltre:
- **viste per sede e per cliente intero**, oltre che per singolo firewall;
- **filtro per porta e protocollo**, condiviso da Live, Traffico e Attacchi;
- **modalità TV**: schermo intero, le pagine ruotano da sole e si fermano se arriva un allarme grave;
- **replay**: riguarda il traffico di un momento passato (fino a 30 giorni) come se fosse in diretta;
- **simulatore** di firewall (`tools/fwsim`), con dati segnalati come simulati, per provare BlueView senza un firewall vero.

## Firewall supportati

Ogni marca di firewall ha un **driver**. I driver sono moduli separati: si installano solo quelli che servono.
Questo repository contiene il driver firewallo; altri driver possono essere distribuiti a parte, con una
licenza propria.

| Firewall | Log | Metriche | Configurazione |
|---|---|---|---|
| [**firewallo**](https://github.com/un1x80/firewallo) (Debian + nftables/iptables) | log del kernel via rsyslog | node_exporter | – |

BlueView **non modifica mai i firewall**: legge soltanto.

## Come funziona

```
  firewall ──syslog 514──►  Vector ──►  Loki         (log, 30 giorni)
     │                        │
     │                        └──────►  flowviz ◄──── Caddy (HTTPS, 443) ◄──── browser
     │                                    ▲  │
     └──metriche (node_exporter, SNMP…)───┘  └── SQLite (dispositivi, allarmi, consumi)
                     Prometheus (metriche, 90 giorni)
```

Tutto gira in Docker sul server di BlueView:
- **Vector** riceve i syslog e, con il driver del firewall, li traduce in un formato comune;
- **Loki** e **Prometheus** conservano log e metriche;
- **flowviz** è la dashboard;
- **Caddy** la pubblica in HTTPS.

## Requisiti

- Un server Linux (consigliato Debian 12/13) con **Docker** e **docker compose**, 2 CPU, 2 GB RAM, 20 GB disco.
- I firewall devono poter mandare i syslog al server (TCP/UDP 514) e il server deve poter leggere le loro
  metriche.
- Internet sul server per installazione e aggiornamenti, e per gli aggiornamenti automatici degli elenchi di IP
  malevoli e del database dei paesi.

## Installazione

⚡ **[Installazione rapida](docs/QUICK-INSTALL.md)**: server BlueView e un firewall firewallo, solo comandi da copiare.

📖 **[Guida completa](docs/GUIDA-COMPLETA.md)**: un esempio dall'inizio alla fine (un cliente, due sedi in VPN, indirizzi inventati) con i diagrammi della rete e dei componenti, la pagina Gestione, il collegamento a un'applicazione web, aggiornamenti, backup e driver aggiuntivi.

Guide dettagliate:
- 📘 [Installazione del server BlueView](docs/INSTALL-blueview.md): HTTPS, login SSO, primo accesso, verifiche, problemi comuni
- 🔥 [Preparare un firewall firewallo](docs/INSTALL-firewallo.md): rsyslog, node_exporter, regole

## Accesso e sicurezza

- **HTTPS** sempre: certificato della CA interna (rete aziendale) oppure Let's Encrypt (nome pubblico).
- **Login SSO con OpenID Connect**: Authentik, Keycloak, Microsoft Entra ID o qualsiasi provider OIDC.
  Il ruolo dipende dai gruppi dell'utente:
  - **admin**: può anche rinominare i dispositivi, riconoscerli e confermare gli allarmi;
  - **viewer**: vede tutto, in sola lettura.
- **Account locale di emergenza**, per la prima configurazione e se il provider SSO non risponde.
- I firewall si leggono con credenziali in sola lettura. Le password stanno solo in `.env` sul server.

## Dati conservati

| Dato | Dove | Per quanto |
|---|---|---|
| log dei firewall | Loki | 30 giorni |
| metriche (CPU, RAM, interfacce) | Prometheus | 90 giorni |
| dispositivi, allarmi, consumi orari | SQLite | 90 giorni |

Ogni notte BlueView fa una copia del proprio database (dispositivi, nomi, allarmi) e ne tiene 7; dalla
Panoramica un admin può scaricare un archivio di backup. Dettagli e ripristino in
[INSTALL-blueview.md](docs/INSTALL-blueview.md#backup-e-ripristino).

Tutto resta sul server di BlueView: i dati non vengono mandati altrove. Gli unici collegamenti esterni
sono il download degli elenchi pubblici di IP malevoli e del database dei paesi, e i link di
approfondimento (AbuseIPDB, VirusTotal, …), che si aprono solo se li clicchi.

## Sviluppo

Test automatici (unittest, girano nell'immagine di flowviz con dati temporanei, senza toccare quelli veri):
```
tools/blueview test          # costruisce l'immagine dai file di questa cartella e lancia i test
```
Rilasciare una versione: scrivi le novità in `CHANGELOG.md` e `CHANGELOG.en.md` sotto "## X.Y.Z (in preparazione)",
fai il commit, poi `tools/blueview release X.Y.Z`. Lo script controlla (ramo, file salvati, test, niente driver
privati), scrive versione e data, crea il tag e lo manda su GitHub; GitHub Actions compila l'immagine
`ghcr.io/un1x80/blueview-flowviz:X.Y.Z` e crea la pagina della versione. Sui server: `tools/blueview update`.
Coprono elenco dei firewall, normalizzazione dei log, filtri, driver firewallo, allarmi, firewall muto,
database dei paesi, backup, il login (OIDC completo contro un provider finto, ruoli, CSRF, account locale),
regole delle catene e traduzioni.

La pagina è `flowviz/static/index.html` con lo stile in `static/app.css` e gli script in `static/js/`
(`live.js` = grafo Live, `app.js` = tutte le altre pagine). Controllo della sintassi: `node --check static/js/*.js`.

### Traduzioni

Il codice è scritto in italiano; ogni testo visibile passa da `_()` (in Python e nella pagina) e la sua
traduzione sta in `flowviz/lang/<lingua>.json`, con chiave = testo italiano e `{segnaposto}`.
I testi salvati in italiano (per esempio i titoli degli allarmi nel database) si traducono quando si
mostrano, riconoscendo le stesse frasi. Ogni testo deve avere la voce inglese: il test `tests/test_i18n.py`
fallisce se ne manca una o se i segnaposto sono diversi. Un driver distribuito a parte può portare un
proprio dizionario, `flowviz/lang/<lingua>-<driver>.json`.

## Licenza

BlueView è software libero: puoi ridistribuirlo e/o modificarlo secondo i termini della
**GNU General Public License versione 3** (GPLv3) pubblicata dalla Free Software Foundation.
BlueView è distribuito nella speranza che sia utile, ma **senza alcuna garanzia**. Il testo completo è nel
file [LICENSE](LICENSE).

**Eccezione per i driver.** Come permesso aggiuntivo (sezione 7 della GPLv3), BlueView si può combinare e
distribuire insieme ai *driver autorizzati* (scritti o autorizzati per iscritto dal titolare del copyright)
anche se questi hanno una licenza diversa; BlueView stesso resta GPLv3. Testo in
[LICENSE-EXCEPTION](LICENSE-EXCEPTION) (traduzione: [LICENSE-EXCEPTION.it.md](LICENSE-EXCEPTION.it.md)).

Copyright (C) 2026 Matteo Fioriti

### Componenti e dati di terze parti
- **DB-IP IP to Country Lite** — database IP → paese, © [DB-IP.com](https://db-ip.com), licenza
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- **Natural Earth** — confini dei paesi del globo, pubblico dominio ([naturalearthdata.com](https://www.naturalearthdata.com)).
- **Wireshark manuf** — elenco dei produttori di schede di rete, scaricato durante la build ([wireshark.org](https://www.wireshark.org)).
- Elenchi pubblici di IP malevoli (abuse.ch Feodo Tracker, Emerging Threats, FireHOL), scaricati a ogni avvio e
  ogni 6 ore.
- Servizi in container: [Vector](https://vector.dev), [Grafana Loki](https://grafana.com/oss/loki/),
  [Prometheus](https://prometheus.io), [Caddy](https://caddyserver.com), ciascuno con la propria licenza.
