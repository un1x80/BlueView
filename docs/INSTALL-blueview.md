# BlueView: installazione del server

BlueView è la dashboard: riceve i log e le metriche dei firewall e li mostra in un'unica pagina web.
Gira in Docker su una macchina Linux qualsiasi (consigliata Debian 12/13) raggiungibile dai firewall.

*[English version](en/INSTALL-blueview.md)*

Per preparare i firewall vedi:
- firewallo: [INSTALL-firewallo.md](INSTALL-firewallo.md)

---

## 1. Requisiti

| | |
|---|---|
| Sistema | Linux x86_64 con Docker Engine e il plugin `docker compose` |
| Risorse | 2 CPU, 2 GB RAM, 20 GB disco (Loki cresce con il numero di firewall e il traffico) |
| Internet | per la prima installazione e gli aggiornamenti di BlueView (immagini Docker, tra cui quella già pronta di flowviz da ghcr.io) e poi per gli aggiornamenti automatici: elenchi di IP malevoli (ogni 6 ore) e database dei paesi (ogni mese) |

Porte usate sul server BlueView:

| Porta | Verso | A cosa serve |
|---|---|---|
| 443 TCP | browser → BlueView | dashboard web (HTTPS) |
| 80 TCP | browser → BlueView | rinvio a HTTPS; con Let's Encrypt anche la verifica del certificato |
| 514 TCP e UDP | firewall → BlueView | syslog (log dei firewall) |
| 5140 TCP | firewallo → BlueView | connessioni da conntrack (ulogd2, JSON) |
| 9100 TCP | BlueView → firewallo | metriche di sistema (node_exporter) |

La porta 8080 (flowviz) è raggiungibile solo dal server stesso; la 8081 (log da Vector) solo dalla rete interna di Docker.

Se sul server c'è un firewall locale, apri in ingresso 443/tcp, 80/tcp, 514/tcp, 514/udp e 5140/tcp.

Installazione di Docker e git su **Debian 13** (provata):
```
sudo apt install -y docker.io docker-compose git
```
Su **Debian 12** il pacchetto `docker-compose` è la versione vecchia, senza il comando `docker compose`: usa i
pacchetti ufficiali `docker-ce` + `docker-compose-plugin` da download.docker.com, più `apt install git`.
(oppure i pacchetti ufficiali `docker-ce` + `docker-compose-plugin` da download.docker.com)

---

## 2. Contenuto della cartella

Scarica BlueView nella cartella che preferisci:
```
git clone https://github.com/un1x80/BlueView.git blueview
cd blueview
git checkout $(git tag -l 'v*' --sort=-v:refname | head -n 1)      # l'ultima versione pubblicata
```
Il ramo `main` è quello di sviluppo: le installazioni usano sempre una versione (tag `vX.Y.Z`, elenco nella pagina
*Releases* su GitHub). flowviz non si compila: ogni versione ha la sua immagine già pronta.

```
blueview/
  docker-compose.yml        servizi: caddy, vector, loki, prometheus, snmp-exporter, flowviz (immagine già pronta)
  firewalls.example.json    esempio da copiare in firewalls.json (ELENCO DEI FIREWALL, da compilare)
  .env.example              esempio da copiare in .env (indirizzo, login, credenziali)
  vector/
    vector.yaml             ricezione syslog, comune a tutti
    driver-firewallo.yaml   parser dei log firewallo
  flowviz/
    drivers/firewallo.py    driver firewallo per la dashboard
  geoip/
    dbip-country-lite.mmdb  database IP -> paese
    iso2_iso3.csv
  caddy/Caddyfile           HTTPS davanti alla dashboard
  loki/ prometheus/         configurazioni dei servizi
  drivers.d/                driver aggiuntivi, una cartella ciascuno (vedi sotto)
  tools/blueview            comandi di servizio: versione, aggiornamento, driver (elenco, sync, pacchetto), test
  tools/fwsim/              simulatore di firewallo per le prove (punto 6)
  docs/                     questa documentazione
```

**Driver.** Ogni tipo di firewall ha un driver. Il driver firewallo è **di serie**: `vector/driver-firewallo.yaml`
e `flowviz/drivers/firewallo.py`. Gli altri driver sono **aggiuntivi**: una cartella ciascuno in
`drivers.d/<driver>/`, con tutto quello che serve (parser dei log, modulo per la dashboard, eventuali servizi,
job di Prometheus, traduzioni, guida e licenza). Si installano così:
```
tar xzf blueview-driver-<nome>-<versione>.tar.gz -C drivers.d/
tools/blueview drivers sync          # aggiunge i servizi del driver a COMPOSE_FILE in .env
docker compose up -d --force-recreate --remove-orphans
tools/blueview drivers               # elenco dei driver installati, con versione
```
Se un driver non c'è, i log di quel tipo vengono ignorati e in Panoramica il firewall compare come
"driver non installato"; se richiede una BlueView più recente, compare il motivo. I driver distribuiti a
parte hanno le proprie istruzioni e la propria licenza (vedi `drivers.d/README.md` e `LICENSE-EXCEPTION`).

---

## 3. Database dei paesi (GeoIP)

Serve al Globo e alla pagina Attacchi per sapere da che paese arriva un IP.
BlueView usa **DB-IP IP to Country Lite** (gratuito, licenza CC BY 4.0, https://db-ip.com).

**Si aggiorna da solo**: DB-IP pubblica una versione nuova ogni mese e flowviz la scarica, la controlla e
sostituisce il file in `geoip/` (Vector lo rilegge senza riavvio). La versione installata e l'esito
dell'ultimo aggiornamento sono nella **Panoramica**, riquadro "Manutenzione automatica".

Al primo avvio conviene scaricarlo a mano, così Vector parte subito (senza il file non si avvia finché
flowviz non l'ha scaricato). Serve anche su un server senza accesso a internet, dove va aggiornato a mano:

```
cd blueview/geoip
curl -fsSL -o c.mmdb.gz "https://download.db-ip.com/free/dbip-country-lite-$(date +%Y-%m).mmdb.gz"
gunzip -f c.mmdb.gz && mv c.mmdb dbip-country-lite.mmdb
cd ..
```

---

## 4. File `.env`: accesso e credenziali

Contiene le impostazioni di accesso e le credenziali, letto da Docker Compose. Va protetto:
```
chmod 600 .env
```

### 4.1 Indirizzo e HTTPS
```
BLUEVIEW_HOST=blueview.example.com      # nome (o IP) con cui si apre BlueView
BLUEVIEW_URL=https://blueview.example.com
BLUEVIEW_TLS=internal                   # oppure il tuo indirizzo email per Let's Encrypt
BLUEVIEW_TZ=Europe/Rome                 # fuso orario della dashboard (default Europe/Rome)
BLUEVIEW_LANG=it                        # lingua predefinita: it o en (ogni utente può cambiarla in alto a destra)
```
- **`internal`**: per una rete interna. Caddy crea una propria CA e firma il certificato. I browser la
  segnalano come sconosciuta finché non la installi come attendibile sui PC che usano BlueView. Il
  certificato della CA si estrae così:
  ```
  docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt ./blueview-ca.crt
  ```
- **email (Let's Encrypt)**: certificato pubblico automatico. Servono un nome DNS pubblico che punti al server
  e le porte 80 e 443 raggiungibili da internet.

### 4.2 Login
Chi apre BlueView deve accedere. Ci sono due ruoli:

| Ruolo | Può |
|---|---|
| **admin** | tutto: rinominare dispositivi, segnarli conosciuti o sospetti, confermare gli allarmi, importare lease |
| **viewer** | vedere tutto, senza modificare niente |

Ci sono due modi di accedere, attivabili insieme.

**Account locale di emergenza** (sempre admin). Serve per la prima configurazione e se il provider SSO
non è raggiungibile.
```
docker compose run --rm flowviz python /app/auth.py hash     # chiede la password e stampa la riga da copiare
```
```
LOCAL_ADMIN_USER=admin
LOCAL_ADMIN_PASSWORD_HASH=scrypt:32768:8:1:...
```
Dopo 5 password sbagliate dallo stesso IP l'accesso locale si blocca per 5 minuti.

**Login SSO con OpenID Connect**: funziona con qualsiasi provider OIDC (Authentik, Keycloak, Microsoft
Entra ID, ...). Il ruolo dipende dai **gruppi** dell'utente nel provider. Chi non è in nessuno dei gruppi
indicati non entra.
```
OIDC_NAME=Authentik                          # testo del pulsante "Accedi con ..."
OIDC_ISSUER=https://auth.example.com/application/o/blueview/
OIDC_CLIENT_ID=...
OIDC_CLIENT_SECRET=...
OIDC_ADMIN_GROUPS=blueview-admins            # più gruppi separati da virgola
OIDC_VIEWER_GROUPS=blueview-viewers          # "*" = qualsiasi utente che riesce ad autenticarsi
#OIDC_GROUPS_CLAIM=groups                    # nome del claim con i gruppi, se il provider ne usa un altro
#OIDC_SCOPES=openid email profile
#OIDC_CA_FILE=/data/idp-ca.crt               # se il provider ha un certificato di una CA privata
```
Altre impostazioni: `SESSION_HOURS` (durata dell'accesso, default 12 ore).

**Configurare Authentik**
1. *Applications → Providers → Create → OAuth2/OpenID Provider*
   - Client type: **Confidential**
   - Redirect URIs: `https://blueview.example.com/auth/callback` (cioè `BLUEVIEW_URL` + `/auth/callback`)
   - Signing Key: una chiave qualsiasi (es. "authentik Self-signed Certificate")
   - Scopes: lascia `openid`, `email`, `profile` (il gruppo dell'utente arriva nel claim `groups` dello scope `profile`)
2. *Applications → Applications → Create*: nome "BlueView", slug `blueview`, provider quello appena creato.
   L'issuer sarà `https://<authentik>/application/o/blueview/`.
3. Copia **Client ID** e **Client Secret** del provider in `.env`.
4. *Directory → Groups*: crea `blueview-admins` e `blueview-viewers` e mettici gli utenti.

Su altri provider i passi sono equivalenti: un client OIDC "confidential" con l'indirizzo di ritorno
`BLUEVIEW_URL/auth/callback`, e i gruppi nel token (in Keycloak serve un mapper "Group Membership" con
nome `groups` e "Full group path" disattivato).

### 4.3 Credenziali dei firewall
Per firewallo non servono: firewallo non usa password.
I driver che leggono i firewall via API o SNMP usano credenziali in sola lettura, sempre in `.env`; in
`firewalls.json` si indicano solo i **nomi** delle variabili (`api_user_env`, `api_pass_env`).

Dopo ogni modifica di `.env`:
```
docker compose up -d --force-recreate flowviz caddy
```

### 4.4 BlueView dentro un'altra applicazione (cornice)
Un'altra applicazione, per esempio l'interfaccia web di un firewall, può mostrare la pagina di **un** firewall di
BlueView in una sua cornice (iframe) senza far chiedere la password. Dentro la cornice BlueView è **in sola lettura**
e mostra **solo quel firewall**: niente altri firewall, clienti o panoramica, anche cambiando l'indirizzo.
Serve BlueView in HTTPS.

**Collegamento con un clic (consigliato).** Se l'applicazione lo prevede (per esempio un pulsante "Collega" nell'interfaccia web del firewall), basta
quello: il browser apre `https://<BlueView>/pair?...`, un admin di BlueView sceglie il firewall e preme **Consenti**.
BlueView crea la chiave (in `/data/pairings.json`, permessi 600), ammette l'indirizzo dell'applicazione e consegna la
chiave all'applicazione tramite il browser. Vale subito, senza riavvii e senza toccare `.env` o `firewalls.json`.
Le applicazioni collegate si vedono e si scollegano in **Gestione → Applicazioni collegate**; scollegando, anche le
cornici già aperte con quella chiave smettono di funzionare.

Protocollo per chi scrive l'applicazione: `GET /pair?v=1&app=<nome>&origin=<schema://host[:porta]>&back=<indirizzo
di ritorno, stessa origine>&state=<16-128 caratteri A-Z a-z 0-9 _ ->[&host=<IP del firewall>&name=<nome>]`. Con
Consenti il browser torna a `back#v=1&state=..&id=<id del firewall in BlueView>&key=<chiave>`, con Annulla a
`back#v=1&state=..&error=denied` (nel frammento: non arriva ai server). L'applicazione controlla `state`, toglie
subito il frammento dalla barra (`history.replaceState`) e salva la chiave; poi usa i biglietti come sotto, con `kid`
= `id`. Richieste con parametri non validi non vengono rimandate indietro. La pagina del consenso, come il login,
non si può mettere in una cornice.

**Collegamento a mano** (in alternativa):

1. Una chiave per il firewall (almeno 32 caratteri, la genera di solito l'altra applicazione), in `.env`:
   ```
   FW_PERUGIA_EMBED=<chiave>
   BLUEVIEW_FRAME_ORIGINS=https://fw-web.example.it
   ```
   `BLUEVIEW_FRAME_ORIGINS` = indirizzi delle applicazioni che possono mostrare BlueView in una cornice, separati da
   spazi (senza, nessuno può).
2. In `firewalls.json`, nella voce del firewall: `"embed_key_env": "FW_PERUGIA_EMBED"`.
3. L'applicazione apre la cornice su `https://<BlueView>/embed?t=<biglietto>`. Il biglietto è un JWT firmato HS256
   con la chiave, nuovo a ogni apertura:
   - header `kid` = id del firewall;
   - claim `fw` = id del firewall, `iat`, `exp` (al più 5 minuti dopo `iat`; consigliati 60 secondi), `jti` = valore
     casuale (ogni biglietto vale una volta sola);
   - facoltativi: `u` = utente dell'applicazione, `app` = nome dell'applicazione (compaiono in alto e nel log),
     `lang` = `it` o `en`.

**Proposte di blocco.** Se il biglietto contiene anche `origin` (l'indirizzo dell'applicazione, uno di quelli in
`BLUEVIEW_FRAME_ORIGINS`) e `actions: ["block"]`, nella cornice compaiono i pulsanti "Blocca in …": nel Live (accanto
alle destinazioni di un dispositivo, e "Isola dispositivo da internet") e nella scheda di un IP (Globo, Attacchi).
BlueView non cambia niente: manda alla pagina che lo contiene, solo verso quell'origine, il messaggio
```
{ "type": "blueview:block", "v": 1, "fw": "<id>", "what": "ip" | "connection" | "host",
  "remote": "<IP esterno>", "remote_name": "", "country": "<ISO3>", "host": "<IP interno>", "host_name": "",
  "port": "<porta>", "proto": "tcp" | "udp", "chain": "<es. lan2wan>", "chains": "<catene viste, es. wan2fw,wan2lan>",
  "dir": "in" | "out" | "lan" }
```
(i campi che non servono mancano). L'applicazione deve accettarlo solo se `event.origin` è BlueView e `event.source`
è la sua cornice, ricontrollare ogni campo, e scrivere la regola solo dopo la conferma di chi la sta guardando.

Il browser tiene la sessione della cornice separata da quella normale (cookie partizionato). Chrome, Edge e Firefox
la accettano; Safari e alcuni browser aziendali possono bloccare i cookie dentro le cornici di altri siti: in quel
caso l'applicazione va aperta con lo stesso nome host di BlueView. Per togliere l'accesso basta cambiare o togliere
la chiave in `.env`.

---

## 5. File `firewalls.json`: l'elenco dei firewall

Il file non è nella distribuzione (contiene IP e posizioni reali): crealo partendo dall'esempio (punto 6)
```
cp firewalls.example.json firewalls.json
```
Un elemento per firewall. Esempio con un firewallo:

```json
{
  "firewalls": [
    {
      "id": "fw-perugia",
      "name": "Sede di Perugia",
      "type": "firewallo",
      "tenant": "Cliente Esempio",
      "site": "Perugia",
      "host": "192.168.10.1",
      "syslog_from": ["192.168.10.1"],
      "wan_if": "ppp0 ens19 ens22",
      "city": "Perugia"
    }
  ]
}
```

| Campo | Obbligatorio | Significato |
|---|---|---|
| `id` | sì | identificativo breve: lettere, numeri, `-` e `_` (max 32). Compare negli indirizzi della dashboard |
| `name` | no | nome mostrato (default: `id`) |
| `type` | no | driver del firewall: nome del file in `flowviz/drivers/` (default `firewallo`) |
| `tenant` | no | cliente a cui appartiene: raggruppa i firewall nel menu e nelle viste "tutto il cliente" |
| `site` | no | sede: più firewall con la stessa sede si possono vedere insieme |
| `host` | sì | IP di gestione del firewall: BlueView ci legge le metriche (node_exporter :9100 per firewallo) |
| `syslog_from` | no | IP da cui arrivano i syslog, se diverso da `host` (lista) |
| `wan_if` | consigliato | **firewallo:** interfacce WAN separate da spazi, come `WANIF` in firewallo.conf (es. `"ppp0 ens19"`). Servono per la banda WAN e per non scambiare il router a monte per un dispositivo della rete |
| `city` | no | città italiana della sede, per il Globo (es. `"Perugia"`) |
| `lat`, `lon` | no | coordinate precise della sede (prevalgono su `city`) |
| `silent_min` | no | minuti senza log o senza metriche prima dell'allarme "firewall muto" (default 15, oppure `FW_SILENT_MIN` in `.env`; `0` = mai). Utile per un firewall che di notte resta davvero senza traffico |

Dopo ogni modifica di `firewalls.json`:
```
docker compose up -d --force-recreate flowviz
```

**Dalla pagina Gestione** (menu in alto, solo per gli admin) si aggiungono i firewall senza toccare il file: si
sceglie cliente e sede (anche nuovi), il tipo e gli indirizzi, si prova il collegamento (per firewallo: metriche
raggiungibili e interfacce, tra cui scegliere le WAN), si copiano i passi da fare sul firewall già compilati, e
dopo il salvataggio dei semafori dicono se arrivano log, metriche e configurazione. Il firewall è attivo subito,
senza riavvii. I mittenti di log non configurati compaiono in "Firewall in attesa" con il pulsante **Aggancia**.
Nello stesso albero: **Modifica** ed **Elimina** su ogni firewall (il tipo non si cambia; eliminato, se i suoi log
continuano ad arrivare torna tra i firewall in attesa), **Modifica sede** (nome, cliente, città) e **Rinomina** del
cliente. I dati già raccolti restano.
BlueView scrive `firewalls.json` sul posto (copia di sicurezza in `/data/backup`, le ultime 30): il file deve
essere scrivibile dal gruppo `65534` (l'utente di flowviz nel container):
```
sudo chgrp 65534 firewalls.json && chmod 664 firewalls.json
```
Le password non passano dalla pagina: nel file vanno solo i nomi delle variabili, i valori si scrivono in `.env`.
Se modifichi il file a mano con un editor che lo sostituisce (vim, alcuni editor grafici), ricrea flowviz.

---

## 6. Primo avvio e primo accesso

Dalla cartella di BlueView, in ordine:

**1. Impostazioni**
```
cp .env.example .env
chmod 600 .env
```
In `.env` compila almeno `BLUEVIEW_HOST`, `BLUEVIEW_URL` e `BLUEVIEW_TLS` (punto 4.1). `BLUEVIEW_VERSION` è già
quella dei file scaricati: non cambiarla a mano, la aggiorna `tools/blueview update`.

**2. Elenco dei firewall**
```
cp firewalls.example.json firewalls.json
sudo chgrp 65534 firewalls.json && chmod 664 firewalls.json     # la pagina Gestione lo può scrivere
```
Crealo prima di qualunque comando `docker compose`: se manca, Docker al suo posto crea una cartella vuota.
Modificalo con i tuoi firewall (punto 5).

*Prova senza un firewall vero:* `tools/fwsim/fwsim.py` simula un firewallo (eventi conntrack, log dei
blocchi e pagina `/metrics`) e manda tutto a BlueView. **I dati sono simulati.** Avvialo su un'altra macchina
(serve solo Python 3), con valori bassi per una prova:
```
python3 fwsim.py --bv <IP-di-BlueView> --rate 50 --gbps 0.05 --drops 5 --vlans 4 --hosts 10 --wg-peers 20
```
e in `firewalls.json` aggiungi un firewall che lo rappresenta (IP della macchina del simulatore):
```json
{ "id": "fwsim", "name": "Simulatore (dati simulati)", "type": "firewallo", "tenant": "Prova",
  "host": "<IP-del-simulatore>", "metrics_port": 9101, "wan_if": "ppp0" }
```

**3. Database dei paesi** (punto 3), se nella cartella `geoip/` manca `dbip-country-lite.mmdb`.

**4. Password dell'account locale**
```
docker compose pull flowviz           # immagine già pronta: niente compilazione
docker compose run --rm flowviz python /app/auth.py hash
```
Inserisci una password di almeno 10 caratteri. Il comando stampa una riga
`LOCAL_ADMIN_PASSWORD_HASH=scrypt:...`: copiala in `.env` al posto di quella vuota. Conserva la password
in un posto sicuro (es. il gestore di password): è l'accesso di emergenza.

**5. Avvio**
```
docker compose up -d
docker compose ps                     # tutti i servizi "running"
docker compose logs flowviz | grep login     # deve dire: "login: account locale admin"
```

**6. Primo accesso**
1. Apri **https://BLUEVIEW_HOST** (`http://` rimanda da solo a `https://`).
2. Con `BLUEVIEW_TLS=internal` il browser avvisa che il certificato non è attendibile. Per toglierlo
   installa la CA di Caddy sui PC che usano BlueView:
   ```
   docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt ./blueview-ca.crt
   ```
   - Windows: doppio clic sul file → *Installa certificato* → *Computer locale* →
     *Autorità di certificazione radice attendibili*
   - macOS: doppio clic → *Portachiavi Sistema* → sul certificato *Fidati sempre*
   - Linux (Debian/Ubuntu): copialo in `/usr/local/share/ca-certificates/` e lancia `update-ca-certificates`
   - Firefox usa un archivio suo: *Impostazioni → Privacy e sicurezza → Certificati → Mostra certificati →
     Autorità → Importa*

   Per una prima prova puoi anche accettare l'avviso del browser.
3. Apri **Account locale di emergenza**, entra con `admin` e la password del passo 4.
   In alto a destra compaiono il nome, il ruolo (*admin*) ed **Esci**.
4. In **Panoramica** controlla che i firewall mandino log e metriche (punto 7).

**7. Login SSO (consigliato)**
1. Configura il provider (es. Authentik) e le righe `OIDC_*` in `.env` (punto 4.2).
2. `docker compose up -d --force-recreate flowviz`
3. Esci e rientra con **Accedi con …**, provando:
   - un utente del gruppo viewer: deve vedere tutto, ma senza i comandi di modifica (rinomina, "visto"…);
   - un utente del gruppo admin: deve vedere anche i comandi di modifica.

Lascia attivo l'account locale anche dopo, ma usalo solo se l'SSO non funziona. Per disattivarlo
svuota `LOCAL_ADMIN_USER` e ricrea flowviz: senza un'alternativa funzionante, però, nessuno potrà
più entrare.

**Aggiornare a una versione nuova.** flowviz non si compila più sul server: ogni versione ha la sua immagine
già pronta (`ghcr.io/un1x80/blueview-flowviz:<versione>`), e `BLUEVIEW_VERSION` in `.env` dice quale usare.
Se la cartella di BlueView è un clone git:
```
tools/blueview update            # l'ultima versione (o: tools/blueview update 0.2.0)
```
Scarica i file della versione (`.env`, `firewalls.json`, `geoip/` e `drivers.d/` restano), scrive
`BLUEVIEW_VERSION`, scarica l'immagine e riavvia. Per tornare indietro: `tools/blueview update <versione di prima>`
(il comando la stampa alla fine). Se i file li hai copiati a mano: sostituiscili tenendo quelli sopra, metti la
versione in `BLUEVIEW_VERSION`, poi `tools/blueview drivers sync` e
`docker compose pull && docker compose up -d --force-recreate --remove-orphans`.

**Dalla 0.1.0 alla 0.2.0** (una volta sola: nella 0.1.0 `tools/blueview update` non c'è ancora):
```
git fetch --tags && git checkout v0.2.0
echo BLUEVIEW_VERSION=0.2.0 >> .env
sudo chgrp 65534 firewalls.json && chmod 664 firewalls.json     # la pagina Gestione lo scrive
tools/blueview drivers sync
sudo docker compose pull && sudo docker compose up -d --force-recreate --remove-orphans
```
Dalla 0.2.0 in poi basta `tools/blueview update`. La versione in uso la dice `tools/blueview version`; le novità
sono in `CHANGELOG.md` e nella pagina *Releases* su GitHub.

---

## 7. Verifiche

1. **I log arrivano.** In **Panoramica**, la scheda del firewall mostra "Ultimo log: pochi secondi fa".
   Se il firewall manda log ma non è in `firewalls.json` (o l'IP non corrisponde), compare nel riquadro
   **"Log da firewall non configurati"** con l'IP mittente: copialo in `host` / `syslog_from`.
2. **Le metriche arrivano.** La scheda mostra CPU e RAM, e nella pagina **Stato** del firewall
   "node_exporter ● raggiungibile". Dal server:
   ```
   curl -s http://IP-FIREWALL:9100/metrics | head -3
   ```
3. **Log dei servizi**, se qualcosa non va:
   ```
   docker compose logs --tail 50 vector
   docker compose logs --tail 50 flowviz
   ```

---

## 8. Dati e conservazione

| Dove | Cosa | Per quanto |
|---|---|---|
| Loki (volume `loki-data`) | log grezzi dei firewall | 30 giorni (`loki/loki.yml`, `retention_period`) |
| Prometheus (volume `prometheus-data`) | metriche (CPU, RAM, interfacce) | 90 giorni (`docker-compose.yml`, `--storage.tsdb.retention.time`) |
| flowviz (volume `flowviz-data`, SQLite) | dispositivi, nomi, allarmi, consumi orari | 90 giorni |

### Backup e ripristino

**Automatico.** Ogni notte alle 3 flowviz copia il proprio database (`devices.db`: dispositivi, nomi dati a
mano, stato "conosciuto/sospetto", allarmi, consumi) in `backup/` dentro il volume `flowviz-data`, e tiene
le ultime 7 copie. L'ora e il numero di copie si cambiano in `.env` con `BACKUP_HOUR` e `BACKUP_KEEP`.

**Da scaricare.** In **Panoramica → Manutenzione automatica**, il pulsante **Scarica backup** (solo admin)
dà un archivio con `devices.db` e `firewalls.json`. Le copie restano sullo stesso disco del server: per
proteggerti da un guasto del disco scarica ogni tanto l'archivio e conservalo altrove.

Il backup **non** contiene:
- `.env` (password e credenziali): copialo a parte, in un posto sicuro;
- lo storico dei log (Loki) e delle metriche (Prometheus): si ricostruisce con il tempo. Per tenerlo
  copia anche i volumi `loki-data` e `prometheus-data` a servizi fermi (`docker compose stop`).

**Ripristino** da un archivio scaricato, anche su un server nuovo installato come ai punti 2–5 (con il
suo `.env`). Nella cartella di BlueView:
```
tar xzf blueview-backup-*.tar.gz
cp blueview-backup/firewalls.json firewalls.json
docker compose stop flowviz
docker compose run --rm --no-deps -u 0 -v "$PWD/blueview-backup:/restore:ro" flowviz \
  sh -c 'cp /restore/devices.db /data/devices.db && rm -f /data/devices.db-wal /data/devices.db-shm && chown nobody /data/devices.db'
docker compose up -d flowviz
```
Da una copia notturna (stesso server): `AAAAMMGG` è la data della copia, l'elenco lo dà il primo comando.
```
docker compose run --rm --no-deps flowviz ls /data/backup
docker compose stop flowviz
docker compose run --rm --no-deps flowviz \
  sh -c 'cp /data/backup/devices-AAAAMMGG.db /data/devices.db && rm -f /data/devices.db-wal /data/devices.db-shm'
docker compose up -d flowviz
```

---

## 9. Problemi comuni

| Sintomo | Causa probabile |
|---|---|
| Allarme "non manda log" / "metriche non arrivano" | il firewall è spento o irraggiungibile, oppure rsyslog/ulogd2/node_exporter si sono fermati (vedi guida firewallo). L'allarme si aggiorna da solo con "ripresi alle …" quando i dati tornano |
| "nessun log recente" | firewall che non invia (vedi guida firewallo), porta 514 chiusa sul server, oppure IP mittente diverso da `host`/`syslog_from` |
| "node_exporter non risponde" | node_exporter fermo sul firewall, oppure porta 9100 non aperta dal firewall verso BlueView |
| "driver … non installato" | manca la cartella `drivers.d/<tipo>/` (o, per firewallo, i suoi file di serie); oppure il driver richiede una BlueView più recente (`tools/blueview drivers`) |
| Globo vuoto | nessun blocco da internet nel periodo scelto, oppure manca il database GeoIP (stato in Panoramica → Manutenzione automatica) |
| Il browser segnala il certificato | con `BLUEVIEW_TLS=internal` è normale finché la CA di Caddy non è installata sul PC (punto 4.1) |
| "Login non riuscito" con SSO | dettagli in `docker compose logs flowviz`: di solito Redirect URI diversa da `BLUEVIEW_URL/auth/callback`, client secret sbagliato o issuer scritto diverso da come lo pubblica il provider (attenzione alla `/` finale) |
| "accesso non autorizzato" | l'utente è autenticato ma non è in nessun gruppo di `OIDC_ADMIN_GROUPS` / `OIDC_VIEWER_GROUPS`; nei log di flowviz sono elencati i gruppi ricevuti |
| Live e Traffico vuoti | nessun dispositivo naviga attraverso il firewall |
