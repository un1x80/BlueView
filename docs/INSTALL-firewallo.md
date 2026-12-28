# BlueView: preparare un firewall firewallo

*[English version](en/INSTALL-firewallo.md)*

Cosa serve sul firewall perché BlueView lo veda:

1. **log** — i log del kernel (le regole di firewallo, soprattutto i blocchi) vanno a BlueView via syslog (rsyslog, TCP 514);
2. **metriche** — CPU, RAM, disco e interfacce tramite `prometheus-node-exporter` (TCP 9100);
3. **regole** — firewallo deve lasciar uscire syslog e connessioni verso BlueView ed entrare le letture su 9100;
4. **connessioni** — ogni connessione permessa, con i byte, da conntrack tramite `ulogd2` (TCP 5140);
5. **zone** — lo script `blueview-zones` dice a BlueView quali reti stanno in quale zona di firewallo
   (lan, wan, dmz, vpns) e su quale interfaccia/VLAN, più i peer WireGuard.

I punti 4 e 5 servono per Live, Traffico e Zone con i byte veri di ogni connessione e la divisione per
catene (`lan2wan`, `wan2fw`, …). Con le connessioni da conntrack il log di ogni pacchetto "established"
(`ACCEPT state related-established`) in firewallo non serve più e conviene toglierlo.

firewallo non va modificato. Testato con firewallo 24.9.1.x in modalità nft su Debian 12 e con firewallo 27.1
(che ha il comando `firewallo-ctl`): dove cambia qualcosa è indicato.

Nei comandi:
- `BV` = IP del server BlueView (es. `192.168.10.5`)
- `FW` = IP di gestione del firewall, quello scritto in `host` in `firewalls.json` (es. `192.168.10.1`)

Poi aggiungi il firewall in `firewalls.json` sul server ([INSTALL-blueview.md](INSTALL-blueview.md), punto 5).

---

## 1. Invio dei log (rsyslog)

### 1.1 Installare rsyslog
Su Debian 12 di base c'è solo journald:
```
apt install rsyslog
```
Se il firewall non ha accesso a internet (capita: le sue regole bloccano il DNS), vedi il punto 4.

### 1.2 Configurare l'invio
Crea `/etc/rsyslog.d/90-blueview.conf`, sostituendo **tutte e tre** le occorrenze di `192.168.10.5` con `BV`:

```
# BlueView: invio log kernel (regole firewallo) a BlueView
# scarta i log dei pacchetti syslog verso BlueView (eviterebbe un loop)
if $syslogfacility-text == "kern" and ($msg contains "DST=192.168.10.5 " or $msg contains "SRC=192.168.10.5 ") and ($msg contains "DPT=514 " or $msg contains "SPT=514 ") then stop

kern.*  action(type="omfwd" target="192.168.10.5" port="514" protocol="tcp"
               template="RSYSLOG_SyslogProtocol23Format"
               queue.type="LinkedList" queue.size="100000"
               queue.saveOnShutdown="on" action.resumeRetryCount="-1")
```

Perché il filtro: firewallo scrive nel log **ogni pacchetto** delle connessioni già aperte
(`ACCEPT state related-established`), compresi quelli che rsyslog manda a BlueView. Senza il filtro ogni
riga inviata ne genererebbe un'altra, all'infinito.

La coda (`queue.*`) conserva fino a 100.000 righe se BlueView non è raggiungibile e le manda quando torna.

### 1.3 Avviare e provare
```
rsyslogd -N1                      # controlla la sintassi
systemctl restart rsyslog
logger -p kern.info "BLUEVIEW test"
ss -tn | grep ':514'              # deve esserci una connessione ESTAB verso BV
```
Se resta `SYN-SENT` la connessione è bloccata da firewallo: vedi il punto 3.

---

## 2. Metriche (node_exporter)

### 2.1 Installare
```
apt install --no-install-recommends prometheus-node-exporter
```
Senza internet: punto 4.

### 2.2 Ascoltare solo sull'IP di gestione
Per non esporre la porta 9100 sulle altre interfacce (WAN comprese):
```
echo 'ARGS="--web.listen-address=FW:9100"' > /etc/default/prometheus-node-exporter
systemctl restart prometheus-node-exporter
ss -tlnp | grep 9100              # deve mostrare FW:9100
```

---

## 3. Regole firewallo

Il traffico del firewall stesso passa dalle catene `fw2<zona>` (in uscita) e `<zona>2fw` (in ingresso).
Se BlueView è sulla LAN servono:

| File | Regola | Perché |
|---|---|---|
| `/etc/firewallo/filter/fw2lan` | TCP 514 e 5140 verso BV | invio dei log e delle connessioni |
| `/etc/firewallo/filter/lan2fw` | TCP 9100 da BV | lettura delle metriche |

Se BlueView sta in DMZ o dietro una VPN usa i file corrispondenti (`fw2dmz`/`dmz2fw`, `fw2vpns`/`vpns2fw`).

Aggiungi in fondo ai due file, sotto `#EXPLICIT RULES`:

**fw2lan**
```
# BlueView: invio dei log (514) e delle connessioni conntrack (5140)
/usr/sbin/nft "add rule ip filter fw2lan ip daddr BV tcp dport { 514, 5140 } counter accept"
```

**lan2fw**
```
# BlueView: lettura metriche node_exporter
/usr/sbin/nft "add rule ip filter lan2fw ip saddr BV tcp dport 9100 counter accept"
```

> **Usa il percorso completo `/usr/sbin/nft`, non `$NFT`.** In firewallo 24.9.1.x le regole esplicite
> vengono eseguite prima che `firewallo.conf` sia letto, quindi `$NFT` è vuoto e la regola viene scartata
> (nel `status.log` compare `add rule …: command not found`).
>
> Non mettere `log prefix` su queste due regole: genererebbero log inutili ad ogni invio.

In alternativa più semplice, ma meno stretta (apre la porta verso/da tutta la zona):
`TCPPORT="514 5140"` in `fw2lan` e `TCPPORT="22 9100"` in `lan2fw`.

**Modalità iptables:** le stesse regole si scrivono
```
/usr/sbin/iptables -t filter -A fw2lan -p tcp -d BV -m multiport --dports 514,5140 -j ACCEPT
/usr/sbin/iptables -t filter -A lan2fw -p tcp -s BV --dport 9100 -j ACCEPT
```

Carica le regole. **firewallo 27.1 e successivi** (c'è il comando `firewallo-ctl`):
```
firewallo-ctl list fw2lan                # le regole aggiunte devono comparire
firewallo-ctl apply 120                  # carica; senza conferma entro 120 s tornano le regole di prima
```
Apri una **seconda** sessione SSH verso il firewall: se entri, le regole vanno bene, e da lì
```
firewallo-ctl confirm && firewallo-ctl save     # tiene le regole, anche al riavvio
```
**firewallo 24.9.1.x** (non c'è `firewallo-ctl`):
```
/etc/init.d/firewallo.nft restart        # oppure "restart" dal menu di firewallo
nft list chain ip filter fw2lan          # la regola deve comparire
nft list chain ip filter lan2fw
```
Se il riavvio lo lanci da una sessione SSH, la sessione può cadere per un attimo: per sicurezza
`nohup /etc/init.d/firewallo.nft restart >/dev/null 2>&1 &`.

Prova dal server BlueView:
```
curl -s http://FW:9100/metrics | head -3
```

---

## 3bis. Connessioni da conntrack (ulogd2)

Il kernel tiene già la tabella delle connessioni (conntrack). Serve:
- dirgli di contare byte e pacchetti di ogni connessione;
- `ulogd2`, che riceve gli eventi "connessione aperta" e "connessione chiusa (con i byte)" e li manda a
  BlueView in JSON.

Pacchetti: `apt install --no-install-recommends ulogd2 ulogd2-json conntrack` (senza internet: punto 4).

`/etc/sysctl.d/90-blueview.conf`:
```
# BlueView: conntrack conta byte e pacchetti e segna inizio/fine di ogni connessione
net.netfilter.nf_conntrack_acct=1
net.netfilter.nf_conntrack_timestamp=1
```
e poi `sysctl -p /etc/sysctl.d/90-blueview.conf`.

Al riavvio la sysctl viene applicata prima che il modulo conntrack sia caricato (e resta a 0), e ulogd2 e
node_exporter partono prima della rete (non raggiungono BV o non trovano l'IP FW e si fermano per sempre).
Per evitarlo:
```
echo nf_conntrack > /etc/modules-load.d/blueview.conf
for s in ulogd2 prometheus-node-exporter; do mkdir -p /etc/systemd/system/$s.service.d
printf '[Unit]\nWants=network-online.target\nAfter=network-online.target\nStartLimitIntervalSec=0\n[Service]\nRestart=always\nRestartSec=15\n' > /etc/systemd/system/$s.service.d/blueview.conf; done
systemctl daemon-reload
```
Così aspettano la rete e, se BlueView non risponde, riprovano ogni 15 secondi.

`/etc/ulogd.conf` (sostituisce quello di Debian: tienine una copia):
```
[global]
logfile="syslog"
loglevel=3
plugin="/usr/lib/x86_64-linux-gnu/ulogd/ulogd_inpflow_NFCT.so"
plugin="/usr/lib/x86_64-linux-gnu/ulogd/ulogd_filter_IP2STR.so"
plugin="/usr/lib/x86_64-linux-gnu/ulogd/ulogd_output_JSON.so"
stack=ct1:NFCT,ip2str1:IP2STR,json1:JSON

[ct1]
# 1 = NEW, 4 = DESTROY
event_mask=0x00000005
hash_enable=0

[json1]
sync=1
mode="tcp"
host="BV"
port="5140"
device="NOME-DEL-FIREWALL"
```
Poi `systemctl restart ulogd2` e controlla con `ss -tn | grep 5140`: deve esserci una connessione
ESTAB verso BV:5140.

In BlueView ogni connessione chiusa viene salvata in Loki (una riga per connessione, con byte, pacchetti,
durata, paese e catena di firewallo); aperture e chiusure alimentano il Live.

## 3ter. Zone (script blueview-zones)

Lo script è nella cartella `tools/firewallo/` di BlueView. Legge `LANIF`, `WANIF`, `DMZIF`, `VPNIF` da
`/etc/firewallo/firewallo.conf`, gli indirizzi delle interfacce e le regole nft caricate (`nft list ruleset`),
e ogni minuto scrive un file per il collector textfile di node_exporter: reti con zona e interfaccia, vicini
IP→MAC, peer WireGuard e **ogni regola con il suo contatore** (servono alla pagina Zone per mostrare le regole
di ogni catena). Non modifica niente.

**Aggiornare lo script** su un firewall già preparato (per esempio per avere le regole nella pagina Zone):
ripeti solo il passo 1 per il file `blueview-zones`; il timer lo usa dal minuto successivo.

1. Copia dal server BlueView al firewall `tools/firewallo/blueview-zones` in `/usr/local/sbin/`
   (permessi 755) e `blueview-zones.service` + `blueview-zones.timer` in `/etc/systemd/system/`.
2. Aggiungi il collector textfile a node_exporter, in `/etc/default/prometheus-node-exporter`:
   ```
   ARGS="--web.listen-address=FW:9100 --collector.textfile.directory=/var/lib/prometheus/node-exporter"
   ```
3. Attiva: `systemctl daemon-reload`, `systemctl enable --now blueview-zones.timer`,
   `systemctl restart prometheus-node-exporter`.
4. Controlla: `cat /var/lib/prometheus/node-exporter/blueview.prom` mostra le reti con la loro zona
   e, con `grep -c blueview_rule /var/lib/prometheus/node-exporter/blueview.prom`, quante regole pubblica.

Un'interfaccia che non è in nessuna variabile di `firewallo.conf` compare come zona "altro":
controlla di non avere errori di battitura (es. `g0` invece di `wg0` in `VPNIF`).

---

## 4. Firewall senza internet: installazione offline

Scarica i pacchetti da una macchina con internet e copiali sul firewall.
Per Debian 12 (bookworm):

```
# sulla macchina con internet
curl -fLO "http://deb.debian.org/debian/pool/main/p/prometheus-node-exporter/prometheus-node-exporter_1.5.0-1+b6_amd64.deb"
scp prometheus-node-exporter_1.5.0-1+b6_amd64.deb root@FW:/tmp/

# sul firewall
dpkg -i /tmp/prometheus-node-exporter_1.5.0-1+b6_amd64.deb
```
Le versioni cambiano con gli aggiornamenti di Debian: quella giusta si trova su
https://packages.debian.org/bookworm/prometheus-node-exporter (stesso discorso per `rsyslog`
e le sue dipendenze, se mancano).

Per le connessioni servono `ulogd2`, `ulogd2-json`, `libnetfilter-acct1` e `conntrack` (le altre librerie
di solito ci sono già). Si scaricano nella versione giusta, su una macchina con docker, con
`docker run --rm -v $PWD:/out debian:bookworm bash -c 'apt-get update -qq && cd /out && apt-get download ulogd2 ulogd2-json libnetfilter-acct1 conntrack'`
e si installano sul firewall con `dpkg -i`.

---

## 5. Interfacce WAN e PPPoE

In `firewalls.json` il campo `wan_if` deve elencare le stesse interfacce di `WANIF` in
`/etc/firewallo/firewallo.conf`. Con una connessione PPPoE aggiungi l'interfaccia `ppp0`
(sia in `WANIF` sia in `wan_if`) e ricorda l'MSS clamping in `/etc/firewallo/mangle/firewallo.mangle`:
```
/usr/sbin/nft "add rule ip mangle POSTROUTING oifname \"ppp0\" tcp flags syn tcp option maxseg size set rt mtu"
/usr/sbin/nft "add rule ip mangle PREROUTING iifname \"ppp0\" tcp flags & (syn|ack) == syn|ack tcp option maxseg size set 1452"
```
Nelle regole che riguardano `ppp0` usa `iifname`/`oifname` e non `iif`/`oif`: se ppp0 non esiste ancora
quando firewallo parte, `iif`/`oif` fanno fallire la regola.

---

## 6. Cosa vede BlueView di un firewallo

| Pagina | Dati | Da dove |
|---|---|---|
| Live, Traffico, Dispositivi | connessioni, byte, MAC dei dispositivi | conntrack via ulogd2 (punto 3bis); senza, dai log `ACCEPT …` riassunti ogni 5 s |
| Zone | catene di firewallo (`lan2wan`…) con traffico e **regole** (cosa permettono, contatori, blocchi spiegati, NAT), interfacce/VLAN per zona, peer WireGuard | script blueview-zones (punto 3ter) |
| Attacchi, Globo, Allarmi | blocchi, IP e paesi di provenienza | log `… DROP …` / `REJECT` |
| Stato | CPU, RAM, disco, uptime, interfacce, banda WAN | node_exporter |
| Configurazione | — | non disponibile per firewallo (niente API) |

Non disponibili su firewallo, perché il firewall non li produce: nomi DHCP dei dispositivi, domini web
visitati, applicazioni, IPS.

I blocchi verso indirizzi multicast e broadcast (mDNS, SSDP, NetBIOS…) vengono scartati: sono rumore
di rete, non attacchi.

---

## 7. Problemi comuni

| Sintomo | Controllo |
|---|---|
| `ss` mostra `SYN-SENT` verso BV:514 | manca la regola in `fw2lan`. Nel log: `journalctl -k \| grep 'DPT=514'` mostra `OUTPUT_DROP` |
| BlueView non legge le metriche | `journalctl -k \| grep 'DPT=9100'` mostra `INPUT_DROP`: manca la regola in `lan2fw` |
| Regola esplicita assente dopo il riavvio | in `/etc/firewallo/status.log` c'è `command not found`: usa `/usr/sbin/nft` invece di `$NFT` |
| Il firewall compare in "Log da firewall non configurati" | l'IP mittente non corrisponde a `host`/`syslog_from` in `firewalls.json` |
| Niente connessioni in Live/Traffico | `ss -tn \| grep 5140` sul firewall: se manca, regola 5140 in `fw2lan` o ulogd2 fermo (`journalctl -u ulogd2`) |
| Tutto fermo dopo un riavvio del firewall | `systemctl is-active ulogd2 prometheus-node-exporter` dice `failed` e `sysctl net.netfilter.nf_conntrack_acct` = 0: mancano i passi "al riavvio" del punto 3bis |
| Pagina Zone vuota o zona "altro" | `cat /var/lib/prometheus/node-exporter/blueview.prom`; node_exporter avviato con `--collector.textfile.directory` |
| CPU del firewall alta | su un firewall con molto traffico il log di ogni pacchetto "established" pesa: valutare di toglierlo da firewallo |
