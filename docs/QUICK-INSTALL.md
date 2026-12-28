# BlueView: installazione rapida

Server BlueView + un firewall firewallo, con comandi da copiare e incollare.
Un esempio completo con i diagrammi: [GUIDA-COMPLETA.md](GUIDA-COMPLETA.md). Spiegazioni, varianti e problemi: [INSTALL-blueview.md](INSTALL-blueview.md) e [INSTALL-firewallo.md](INSTALL-firewallo.md).

*[English version](en/QUICK-INSTALL.md)*

Serve: un server Debian 13 (con Debian 12 vedi la nota su Docker in [INSTALL-blueview.md](INSTALL-blueview.md), punto 1), un firewallo (Debian 12, modalità nft) con internet
per `apt`, e accesso root a entrambi.

---

## A. Server BlueView

```
sudo apt install -y docker.io docker-compose git
git clone https://github.com/un1x80/BlueView.git blueview && cd blueview
git checkout $(git tag -l 'v*' --sort=-v:refname | head -n 1)   # ultima versione

# impostazioni: indirizzo = primo IP del server, certificato della CA interna
cp .env.example .env && chmod 600 .env
BV=$(hostname -I | awk '{print $1}')
sed -i "s|^BLUEVIEW_HOST=.*|BLUEVIEW_HOST=$BV|; s|^BLUEVIEW_URL=.*|BLUEVIEW_URL=https://$BV|" .env

# database IP -> paese (la prima volta; poi BlueView lo aggiorna da solo ogni mese)
curl -fsSL "https://download.db-ip.com/free/dbip-country-lite-$(date +%Y-%m).mmdb.gz" | gunzip > geoip/dbip-country-lite.mmdb

# elenco dei firewall: sostituisci IP di gestione del firewall, nome e interfacce WAN
# (le stesse di WANIF in /etc/firewallo/firewallo.conf; con PPPoE aggiungi ppp0)
cat > firewalls.json <<'EOF'
{
  "firewalls": [
    { "id": "fw-sede", "name": "Firewall sede", "type": "firewallo", "tenant": "Cliente", "site": "Sede",
      "host": "192.168.10.1", "wan_if": "ens19", "city": "Perugia" }
  ]
}
EOF
sudo chgrp 65534 firewalls.json && chmod 664 firewalls.json   # la pagina Gestione lo può scrivere

# password dell'account admin (almeno 10 caratteri): in .env va solo l'hash
sudo docker compose pull flowviz     # immagine già pronta, niente da compilare
read -rsp "Password admin: " PW; echo
H=$(printf %s "$PW" | sudo docker compose run --rm -T flowviz python -c "import sys,auth;print(auth.hash_password(sys.stdin.read()))")
sed -i "s|^LOCAL_ADMIN_PASSWORD_HASH=.*|LOCAL_ADMIN_PASSWORD_HASH=$H|" .env; unset PW H

# avvio
sudo docker compose up -d
echo "Apri https://$BV  utente: admin"
```

Il browser avviserà che il certificato non è attendibile (CA interna): per una prova accetta l'avviso.

---

## B. Firewall firewallo

Sul firewall, come root. Imposta prima le tre variabili:

```
BV=192.168.10.5          # IP del server BlueView
FW=192.168.10.1           # IP di gestione del firewall (lato LAN, verso BlueView)
NAME=fw-sede             # nome breve del firewall
```

**1. Pacchetti**
```
apt install -y --no-install-recommends rsyslog prometheus-node-exporter ulogd2 ulogd2-json conntrack
```

**2. Log del kernel a BlueView** (con il filtro che evita il loop sui log dell'invio stesso)
```
cat > /etc/rsyslog.d/90-blueview.conf <<EOF
if \$syslogfacility-text == "kern" and (\$msg contains "DST=$BV " or \$msg contains "SRC=$BV ") and (\$msg contains "DPT=514 " or \$msg contains "SPT=514 ") then stop
kern.*  action(type="omfwd" target="$BV" port="514" protocol="tcp" template="RSYSLOG_SyslogProtocol23Format"
               queue.type="LinkedList" queue.size="100000" queue.saveOnShutdown="on" action.resumeRetryCount="-1")
EOF
rsyslogd -N1 && systemctl restart rsyslog
```

**3. Connessioni da conntrack (ulogd2)**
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

**4. Zone e metriche (script blueview-zones + node_exporter)**

Dal server BlueView, nella cartella `blueview`, copia lo script sul firewall:
```
scp tools/firewallo/blueview-zones* root@192.168.10.1:/tmp/      # IP del firewall
```
Poi sul firewall:
```
install -m 755 /tmp/blueview-zones /usr/local/sbin/
cp /tmp/blueview-zones.service /tmp/blueview-zones.timer /etc/systemd/system/
echo "ARGS=\"--web.listen-address=$FW:9100 --collector.textfile.directory=/var/lib/prometheus/node-exporter\"" > /etc/default/prometheus-node-exporter
systemctl daemon-reload && systemctl enable --now blueview-zones.timer && systemctl restart prometheus-node-exporter
```

**5. Regole di firewallo** (BlueView sulla LAN; se è in DMZ o VPN usa `fw2dmz`/`dmz2fw` o `fw2vpns`/`vpns2fw`)
```
echo "/usr/sbin/nft \"add rule ip filter fw2lan ip daddr $BV tcp dport { 514, 5140 } counter accept\"" >> /etc/firewallo/filter/fw2lan
echo "/usr/sbin/nft \"add rule ip filter lan2fw ip saddr $BV tcp dport 9100 counter accept\"" >> /etc/firewallo/filter/lan2fw
# firewallo 27.1 e successivi: carica con ritorno automatico se non confermi entro 120 s
command -v firewallo-ctl >/dev/null && firewallo-ctl apply 120
# firewallo 24.9.1.x: riavvio
command -v firewallo-ctl >/dev/null || nohup /etc/init.d/firewallo.nft restart >/dev/null 2>&1 &
```
Con firewallo 27.1 apri una **seconda** sessione SSH verso il firewall: se entri, da lì
`firewallo-ctl confirm && firewallo-ctl save` (tiene le regole, anche al riavvio).
(`/usr/sbin/nft` e non `$NFT`: in firewallo 24.9.1.x `$NFT` nelle regole esplicite è vuoto.)

**6. Controllo**
```
ss -tn | grep -E ':(514|5140) '                # due connessioni ESTAB verso BlueView
grep '^WANIF' /etc/firewallo/firewallo.conf    # devono essere le stesse di "wan_if" in firewalls.json
```

---

## C. Controllo in BlueView

Dopo un minuto il firewall è in **Panoramica** con CPU e RAM (metriche), e il traffico compare in **Live**
(connessioni). Se non compare, controlla la tabella "Problemi comuni" in [INSTALL-firewallo.md](INSTALL-firewallo.md).

Dopo ogni modifica di `firewalls.json` (dati corretti, oppure un firewall in più con un altro `id`, preparato
con il passo B): `sudo docker compose up -d --force-recreate flowviz`.

Aggiornare BlueView a una versione nuova: `tools/blueview update` (per tornare indietro: `tools/blueview update <versione>`).

Prossimi passi facoltativi: certificato senza avvisi e login SSO ([INSTALL-blueview.md](INSTALL-blueview.md), punti 4 e 6).
