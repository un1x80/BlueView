# BlueView: guida completa, dall'installazione all'uso

Questa guida segue un caso d'esempio dall'inizio alla fine:
1. installazione del server;
2. due firewall in due sedi, uno sulla stessa rete e uno raggiunto attraverso una VPN;
3. controlli, collegamento a un'applicazione web, aggiornamenti e backup.

Nomi e indirizzi sono **inventati**: sostituiscili con i tuoi. Spiegazioni più dettagliate e varianti sono in
[INSTALL-blueview.md](INSTALL-blueview.md) e [INSTALL-firewallo.md](INSTALL-firewallo.md).

*[English version](en/FULL-GUIDE.md)*

---

## 1. Il caso d'esempio

Il cliente d'esempio (**Cliente Esempio**) ha due sedi, collegate da una VPN WireGuard:

| Cosa | Nome | Indirizzi |
|---|---|---|
| Firewall della sede di Perugia | `fw-perugia` | WAN `203.0.113.10` (ens19), LAN `192.168.10.1/24` |
| Firewall della sede di Firenze | `fw-firenze` | WAN `198.51.100.20` (PPPoE, ppp0), LAN `192.168.20.1/24` |
| VPN tra le due sedi | WireGuard | `10.99.0.1` (Perugia) ↔ `10.99.0.2` (Firenze) |
| Server BlueView | `blueview` | `192.168.10.5`, nella LAN di Perugia |
| Server Firewebbo (facoltativo, punto 7) | `firewebbo` | `192.168.10.6`, porta 8443 |
| PC dell'amministratore | | `192.168.10.50` |

```mermaid
flowchart LR
  INET((Internet))
  subgraph PG["Sede di Perugia · 192.168.10.0/24"]
    FWPG["fw-perugia<br/>WAN 203.0.113.10<br/>LAN 192.168.10.1"]
    BV["Server BlueView<br/>192.168.10.5"]
    FWB["Server Firewebbo<br/>192.168.10.6 (facoltativo)"]
    PC["PC dell'amministratore<br/>192.168.10.50"]
  end
  subgraph FI["Sede di Firenze · 192.168.20.0/24"]
    FWFI["fw-firenze<br/>WAN 198.51.100.20 (PPPoE)<br/>LAN 192.168.20.1"]
  end
  INET --- FWPG
  INET --- FWFI
  FWPG <-.->|"VPN WireGuard<br/>10.99.0.1 ↔ 10.99.0.2"| FWFI
  FWPG -->|"log TCP 514<br/>connessioni TCP 5140"| BV
  BV -->|"metriche TCP 9100"| FWPG
  FWFI -.->|"log 514 e connessioni 5140<br/>dentro la VPN"| BV
  BV -.->|"metriche 9100<br/>dentro la VPN"| FWFI
  PC -->|"HTTPS 443"| BV
  PC -.->|"HTTPS 8443"| FWB
```

**Chi apre la connessione:**
- I firewall **mandano** a BlueView i log (TCP 514) e le connessioni (TCP 5140).
- BlueView **legge** dai firewall le metriche: CPU, RAM, interfacce (TCP 9100).
- L'amministratore apre BlueView nel browser (HTTPS 443).

Le porte da aprire sono quindi queste:

| Dove | Regola |
|---|---|
| Server BlueView | in entrata 514/tcp, 5140/tcp dai firewall; 443/tcp (e 80/tcp) dai PC |
| `fw-perugia` (BlueView è nella sua LAN) | catena `fw2lan`: verso 192.168.10.5 porte 514 e 5140; catena `lan2fw`: da 192.168.10.5 porta 9100 |
| `fw-firenze` (BlueView è oltre la VPN) | catena `fw2vpns`: verso 192.168.10.5 porte 514 e 5140; catena `vpns2fw`: da 192.168.10.5 porta 9100 |
| `fw-perugia`, per il traffico della VPN | il traffico tra 192.168.10.5 e 192.168.20.1 attraversa anche Perugia: devono passare 514, 5140 e 9100 (vedi il punto 4.3) |

---

## 2. Come funziona BlueView

Sul server gira tutto in Docker:

```mermaid
flowchart LR
  FW["Firewall"]
  subgraph SRV["Server BlueView · Docker"]
    V["Vector<br/>traduce i log con il driver"]
    L[("Loki<br/>log, 30 giorni")]
    P[("Prometheus<br/>metriche, 90 giorni")]
    F["flowviz<br/>la dashboard"]
    S[("SQLite<br/>dispositivi, allarmi, consumi")]
    C["Caddy<br/>HTTPS"]
  end
  B["Browser"]
  FW -->|"syslog TCP 514<br/>conntrack TCP 5140"| V
  V --> L
  V -->|"eventi"| F
  P -.->|"legge TCP 9100"| FW
  L --> F
  P --> F
  F --- S
  F --> C
  C -->|"HTTPS 443"| B
```

- **Vector** riceve i log e, con il **driver** del tipo di firewall, li porta in un formato comune.
- **Loki** e **Prometheus** conservano log e metriche.
- **flowviz** è la dashboard: Panoramica, Live, Traffico, Globo, Zone, allarmi, Gestione.
- **Caddy** la pubblica in HTTPS.
- Il driver `firewallo` è compreso. Altri tipi di firewall si aggiungono con i **driver aggiuntivi** (punto 9).

---

## 3. Il server BlueView (192.168.10.5)

Serve un server **Debian 13** con 2 CPU, 4 GB di RAM e 30 GB di disco (bastano per qualche firewall), con
accesso a internet per scaricare. Tutti i comandi si danno dalla propria utenza con `sudo`.

### 3.1 Docker, git e BlueView
```
sudo apt install -y docker.io docker-compose git
git clone https://github.com/un1x80/BlueView.git blueview && cd blueview
git checkout $(git tag -l 'v*' --sort=-v:refname | head -n 1)   # ultima versione
```
Con Debian 12 il pacchetto `docker-compose` è troppo vecchio: vedi [INSTALL-blueview.md](INSTALL-blueview.md), punto 1.

### 3.2 Impostazioni (`.env`)
```
cp .env.example .env && chmod 600 .env
sed -i 's|^BLUEVIEW_HOST=.*|BLUEVIEW_HOST=192.168.10.5|; s|^BLUEVIEW_URL=.*|BLUEVIEW_URL=https://192.168.10.5|' .env
```
In `.env` ci sono anche:
- `BLUEVIEW_TLS=internal`: certificato della CA interna. Con un nome pubblico metti il tuo indirizzo email e il
  certificato arriva da Let's Encrypt.
- `BLUEVIEW_TZ` (fuso orario) e `BLUEVIEW_LANG` (`it` o `en`).
- Login SSO facoltativo (`OIDC_*`): vedi [INSTALL-blueview.md](INSTALL-blueview.md), punto 4.2.

`.env` contiene password e chiavi: resta con permessi 600 e **non va mai copiato in git**.

### 3.3 Database dei paesi
```
curl -fsSL "https://download.db-ip.com/free/dbip-country-lite-$(date +%Y-%m).mmdb.gz" | gunzip > geoip/dbip-country-lite.mmdb
```
Serve la prima volta: poi BlueView lo aggiorna da solo ogni mese.

### 3.4 Elenco dei firewall (`firewalls.json`)
Va creato **prima** di qualunque comando `docker compose`. Se manca, Docker al suo posto crea una cartella vuota.
```
cat > firewalls.json <<'EOF'
{
  "firewalls": [
    { "id": "fw-perugia", "name": "Sede di Perugia", "type": "firewallo",
      "tenant": "Cliente Esempio", "site": "Perugia", "city": "Perugia",
      "host": "192.168.10.1", "wan_if": "ens19" },
    { "id": "fw-firenze", "name": "Sede di Firenze", "type": "firewallo",
      "tenant": "Cliente Esempio", "site": "Firenze", "city": "Firenze",
      "host": "192.168.20.1", "syslog_from": ["192.168.20.1", "10.99.0.2"], "wan_if": "ppp0" }
  ]
}
EOF
sudo chgrp 65534 firewalls.json && chmod 664 firewalls.json   # la pagina Gestione lo può scrivere
```
| Campo | Significato |
|---|---|
| `id` | nome breve e fisso del firewall (lettere minuscole, numeri, `-`) |
| `name` | nome mostrato |
| `type` | tipo di firewall, cioè il driver (`firewallo` è compreso) |
| `tenant`, `site`, `city` | cliente, sede e città (la città serve per la mappa e il globo) |
| `host` | indirizzo di gestione: da qui BlueView legge le metriche |
| `syslog_from` | indirizzi da cui arrivano i log, se diversi da `host`. A Firenze i log attraversano la VPN e possono partire dall'indirizzo del tunnel `10.99.0.2` |
| `wan_if` | interfacce WAN, separate da spazi: le stesse di `WANIF` in `/etc/firewallo/firewallo.conf`; con PPPoE c'è `ppp0` |

Questo file si può anche lasciare vuoto (`{ "firewalls": [] }`) e aggiungere i firewall dalla pagina
**Gestione** (punto 5).

### 3.5 Password dell'amministratore e avvio
```
sudo docker compose pull flowviz     # immagine già pronta, niente da compilare
read -rsp "Password admin: " PW; echo
H=$(printf %s "$PW" | sudo docker compose run --rm -T flowviz python -c "import sys,auth;print(auth.hash_password(sys.stdin.read()))")
sed -i "s|^LOCAL_ADMIN_PASSWORD_HASH=.*|LOCAL_ADMIN_PASSWORD_HASH=$H|" .env; unset PW H
sudo docker compose up -d
```
La password deve avere almeno 10 caratteri. In `.env` va solo il suo hash, non la password.

Dal PC apri **https://192.168.10.5** ed entra con utente `admin`. Con `BLUEVIEW_TLS=internal` il browser segnala
il certificato come sconosciuto. Per toglierlo, installa sui PC la CA di Caddy:
```
sudo docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt ./blueview-ca.crt
```

---

## 4. Preparare i firewall

Sono firewall **firewallo** (Debian con nftables). I comandi si danno sul firewall, come root. Per un altro tipo
di firewall vale la guida del suo driver.

### 4.1 fw-perugia (BlueView nella sua LAN)

Imposta le variabili:
```
BV=192.168.10.5        # server BlueView
FW=192.168.10.1        # indirizzo di gestione del firewall, verso BlueView
NAME=fw-perugia        # come "id" in firewalls.json
```

**1. Pacchetti**
```
apt install -y --no-install-recommends rsyslog prometheus-node-exporter ulogd2 ulogd2-json conntrack
```

**2. Log del kernel a BlueView.** La prima riga scarta i log dell'invio stesso, che altrimenti girerebbero in tondo.
```
cat > /etc/rsyslog.d/90-blueview.conf <<EOF
if \$syslogfacility-text == "kern" and (\$msg contains "DST=$BV " or \$msg contains "SRC=$BV ") and (\$msg contains "DPT=514 " or \$msg contains "SPT=514 ") then stop
kern.*  action(type="omfwd" target="$BV" port="514" protocol="tcp" template="RSYSLOG_SyslogProtocol23Format"
               queue.type="LinkedList" queue.size="100000" queue.saveOnShutdown="on" action.resumeRetryCount="-1")
EOF
rsyslogd -N1 && systemctl restart rsyslog
```

**3. Connessioni con i byte (conntrack e ulogd2)**
```
printf 'net.netfilter.nf_conntrack_acct=1\nnet.netfilter.nf_conntrack_timestamp=1\n' > /etc/sysctl.d/90-blueview.conf
echo nf_conntrack > /etc/modules-load.d/blueview.conf
modprobe nf_conntrack && sysctl -p /etc/sysctl.d/90-blueview.conf
for s in ulogd2 prometheus-node-exporter; do mkdir -p /etc/systemd/system/$s.service.d
printf '[Unit]\nWants=network-online.target\nAfter=network-online.target\nStartLimitIntervalSec=0\n[Service]\nRestart=always\nRestartSec=15\n' > /etc/systemd/system/$s.service.d/blueview.conf; done
systemctl daemon-reload
cp /etc/ulogd.conf /etc/ulogd.conf.orig
cat > /etc/ulogd.conf <<EOF
[global]
logfile="syslog"
loglevel=3
plugin="/usr/lib/x86_64-linux-gnu/ulogd/ulogd_inpflow_NFCT.so"
plugin="/usr/lib/x86_64-linux-gnu/ulogd/ulogd_filter_IP2STR.so"
plugin="/usr/lib/x86_64-linux-gnu/ulogd/ulogd_output_JSON.so"
stack=ct1:NFCT,ip2str1:IP2STR,json1:JSON

[ct1]
event_mask=0x00000005
hash_enable=0

[json1]
sync=1
mode="tcp"
host="$BV"
port="5140"
device="$NAME"
EOF
systemctl restart ulogd2
```

**4. Zone e metriche.** Dal server BlueView, nella cartella `blueview`, copia lo script sul firewall:
```
scp tools/firewallo/blueview-zones* root@192.168.10.1:/tmp/
```
Poi sul firewall:
```
install -m 755 /tmp/blueview-zones /usr/local/sbin/
cp /tmp/blueview-zones.service /tmp/blueview-zones.timer /etc/systemd/system/
echo "ARGS=\"--web.listen-address=$FW:9100 --collector.textfile.directory=/var/lib/prometheus/node-exporter\"" > /etc/default/prometheus-node-exporter
systemctl daemon-reload && systemctl enable --now blueview-zones.timer && systemctl restart prometheus-node-exporter
```
node_exporter ascolta solo sull'indirizzo di gestione, non sulla WAN.

**5. Regole di firewallo**
```
echo "/usr/sbin/nft \"add rule ip filter fw2lan ip daddr $BV tcp dport { 514, 5140 } counter accept\"" >> /etc/firewallo/filter/fw2lan
echo "/usr/sbin/nft \"add rule ip filter lan2fw ip saddr $BV tcp dport 9100 counter accept\"" >> /etc/firewallo/filter/lan2fw
```
Poi caricale:
- **firewallo 27.1 e successivi** (c'è il comando `firewallo-ctl`):
  ```
  firewallo-ctl apply 120      # senza conferma entro 120 secondi tornano le regole di prima
  ```
  Apri una **seconda** sessione SSH verso il firewall. Se entri, le regole vanno bene: da lì
  `firewallo-ctl confirm && firewallo-ctl save`.
- **firewallo 24.9.1.x**: `nohup /etc/init.d/firewallo.nft restart >/dev/null 2>&1 &`

Nelle regole scrivi `/usr/sbin/nft` per intero: in firewallo 24.9.1.x la variabile `$NFT` lì è vuota.

**6. Controllo**
```
ss -tn | grep -E ':(514|5140) '                # due connessioni ESTAB verso 192.168.10.5
grep '^WANIF' /etc/firewallo/firewallo.conf    # le stesse interfacce di "wan_if" in firewalls.json
```

### 4.2 fw-firenze (BlueView oltre la VPN)

Gli stessi passi del punto 4.1, con quattro differenze:
1. Le variabili:
   ```
   BV=192.168.10.5
   FW=192.168.20.1        # indirizzo LAN: BlueView ci arriva attraverso la VPN
   NAME=fw-firenze
   ```
2. Lo script del passo 4 si copia su `root@192.168.20.1`.
3. Le regole del passo 5 vanno nei file della zona VPN:
   ```
   echo "/usr/sbin/nft \"add rule ip filter fw2vpns ip daddr $BV tcp dport { 514, 5140 } counter accept\"" >> /etc/firewallo/filter/fw2vpns
   echo "/usr/sbin/nft \"add rule ip filter vpns2fw ip saddr $BV tcp dport 9100 counter accept\"" >> /etc/firewallo/filter/vpns2fw
   ```
4. `wan_if` è `ppp0`: con PPPoE l'interfaccia WAN è quella del collegamento PPP.

I log possono partire dall'indirizzo del tunnel (10.99.0.2), invece che da 192.168.20.1: per questo in
`firewalls.json` quell'indirizzo è in `syslog_from`. Se ne arrivano da un indirizzo diverso ancora, BlueView li
mostra in **Gestione → Firewall in attesa** e li aggancia con un clic.

### 4.3 Il traffico della VPN su fw-perugia

Log, connessioni e metriche di Firenze attraversano anche `fw-perugia`, tra la VPN e la LAN. Se tra queste due
zone firewallo non lascia passare tutto, su `fw-perugia` aggiungi:
```
echo "/usr/sbin/nft \"add rule ip filter vpns2lan ip saddr 192.168.20.1 ip daddr 192.168.10.5 tcp dport { 514, 5140 } counter accept\"" >> /etc/firewallo/filter/vpns2lan
echo "/usr/sbin/nft \"add rule ip filter lan2vpns ip saddr 192.168.10.5 ip daddr 192.168.20.1 tcp dport 9100 counter accept\"" >> /etc/firewallo/filter/lan2vpns
```
Se i log partono dall'indirizzo del tunnel, nella prima regola metti `ip saddr { 192.168.20.1, 10.99.0.2 }`.
Poi carica le regole come al passo 5.

---

## 5. La pagina Gestione

In **Gestione** (solo per gli amministratori) si fa tutto quello che sopra si fa a mano in `firewalls.json`.

**Aggiungere un firewall:**
1. **Aggiungi firewall**: scegli il tipo e scrivi nome, cliente e sede. Una sede nuova si crea da **Nuova sede…**,
   con la sua città.
2. **Indirizzo di gestione**: per esempio `192.168.20.1`.
3. **Indirizzo di BlueView visto dal firewall**: `192.168.10.5`.
4. **Prova il collegamento**: BlueView legge le metriche del firewall e propone le interfacce WAN.
5. **Sul firewall**: i comandi già compilati con i tuoi indirizzi, da copiare con **Copia** e incollare sul
   firewall. Sono gli stessi passi del punto 4.
6. **Salva**. Il firewall compare subito, senza riavvii. Lo stato di log e metriche si aggiorna da solo.

Le credenziali (API, SNMP) di altri tipi di firewall non si scrivono nella pagina. Lì metti solo il **nome della
variabile**; il valore va a mano in `.env`.

**Altre cose che si fanno da Gestione:**
- **Modifica** ed **Elimina** un firewall. **Modifica sede** cambia nome, cliente o città della sede. **Rinomina**
  rinomina un cliente. I dati già raccolti restano.
- **Firewall in attesa**: log da indirizzi non ancora configurati. **Aggancia** li assegna a un firewall.
- **Applicazioni collegate**: le applicazioni che mostrano BlueView in una cornice (punto 7), da scollegare quando vuoi.

Prima di ogni modifica BlueView salva una copia di `firewalls.json` (tiene le ultime 30).

---

## 6. Controlli

Dopo un minuto, in BlueView:
- **Panoramica**: i due firewall, con CPU, RAM e traffico WAN.
- **Live**: le connessioni dei dispositivi delle due sedi.
- **Zone**: le catene di firewallo (`lan2wan`, `wan2fw`, `vpns2lan`…) con le regole e i loro contatori.
- **Globo** e **Attacchi**: i tentativi bloccati da internet, per paese.

| Sintomo | Cosa controllare |
|---|---|
| Allarme "non manda log" | sul firewall `systemctl status rsyslog`, la regola 514 (passo 5) e, per Firenze, il punto 4.3 |
| Firewall in **Gestione → Firewall in attesa** | i log arrivano da un indirizzo che non è in `host` o `syslog_from`: **Aggancia** |
| "metriche non arrivano" | node_exporter fermo, oppure la porta 9100 chiusa da BlueView verso il firewall |
| Live vuoto, log sì | ulogd2 fermo o porta 5140 chiusa: `ss -tn | grep 5140` sul firewall |
| Globo vuoto | nessun blocco da internet nel periodo scelto, oppure manca il database dei paesi |

Altri casi: [INSTALL-blueview.md](INSTALL-blueview.md), punto 9, e [INSTALL-firewallo.md](INSTALL-firewallo.md), punto 7.

---

## 7. BlueView dentro un'altra applicazione

Un'applicazione web, per esempio l'interfaccia di gestione di un firewall come [Firewebbo](https://github.com/un1x80/firewebbo) su `https://192.168.10.6:8443`,
può mostrare BlueView in una sua cornice. Si vede un solo firewall, in sola lettura, senza chiedere di nuovo la
password.

**Collegamento con un clic.** Se l'applicazione ha il pulsante **Collega**:
1. premilo;
2. si apre BlueView: entra come amministratore, scegli il firewall e premi **Consenti**.

Il collegamento vale subito. Lo vedi e lo togli in **Gestione → Applicazioni collegate**.

Se l'applicazione lo prevede, nella cornice compaiono anche i pulsanti **Blocca in …**, nel Live, nel Globo e
negli Attacchi. BlueView non scrive regole: manda la proposta all'applicazione, che la mostra e la applica solo
dopo la tua conferma.

Con Firewebbo, installazione e collegamento passo per passo, con lo stesso esempio: [guida completa di Firewebbo](https://github.com/un1x80/firewebbo/blob/main/docs/GUIDA-COMPLETA.md).

Collegamento a mano e protocollo per chi scrive l'applicazione: [INSTALL-blueview.md](INSTALL-blueview.md), punto 4.4.

---

## 8. Aggiornamenti, backup e ritorno indietro

**Aggiornare** all'ultima versione, nella cartella `blueview`:
```
tools/blueview update
```
Il comando prende la versione nuova da GitHub, scarica l'immagine già pronta e riavvia. Non c'è niente da
compilare, e `.env`, `firewalls.json` e i dati restano.

**Tornare a una versione precedente**, per esempio la 0.2.0:
```
tools/blueview update 0.2.0
```
`tools/blueview version` dice la versione in uso. Le novità di ogni versione sono nel [CHANGELOG](../CHANGELOG.md).

**Backup:**
- ogni notte BlueView copia il suo database (dispositivi, nomi, allarmi, consumi);
- da **Panoramica → Manutenzione automatica → Scarica backup** prendi un archivio con il database e
  `firewalls.json`. Conservalo su un'altra macchina;
- `.env` non è nel backup: copialo a parte, in un posto sicuro.

Il ripristino è in [INSTALL-blueview.md](INSTALL-blueview.md), punto 8.

---

## 9. Altri tipi di firewall: i driver aggiuntivi

Ogni tipo di firewall ha un **driver**. `firewallo` è compreso. Gli altri si consegnano come pacchetto
`blueview-driver-<tipo>-<versione>.tar.gz`, che si installa così, nella cartella `blueview`:
```
tar xzf blueview-driver-<tipo>-<versione>.tar.gz -C drivers.d/
tools/blueview drivers            # driver installati e versione di BlueView che richiedono
tools/blueview drivers sync
sudo docker compose up -d --force-recreate --remove-orphans
```
Poi il firewall si aggiunge da **Gestione**, scegliendo il nuovo tipo. Come prepararlo lo spiega la guida in
`drivers.d/<tipo>/docs/`. Le credenziali vanno in `.env`, con i nomi che indica la pagina.

Per togliere un driver: cancella la sua cartella in `drivers.d/` e ripeti gli ultimi due comandi.

---

## Riepilogo degli indirizzi dell'esempio

| Indirizzo | Cos'è | Dove compare |
|---|---|---|
| `192.168.10.5` | server BlueView | `.env`, `BV=` sui firewall, regole |
| `192.168.10.1` | fw-perugia, LAN | `host` in firewalls.json |
| `192.168.20.1` | fw-firenze, LAN | `host` e `syslog_from` |
| `10.99.0.1` / `10.99.0.2` | estremi della VPN | `syslog_from` di Firenze, regola del punto 4.3 |
| `203.0.113.10`, `198.51.100.20` | WAN delle due sedi | solo nel disegno: BlueView non le usa |
| `192.168.10.6` | server Firewebbo (facoltativo) | apre BlueView in una cornice, punto 7 |
| `192.168.10.50` | PC dell'amministratore | apre https://192.168.10.5 |
