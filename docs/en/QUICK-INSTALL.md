# BlueView: quick install

BlueView server + one firewallo firewall, with copy-and-paste commands.
A complete example with diagrams: [FULL-GUIDE.md](FULL-GUIDE.md). Explanations, variants and problems: [INSTALL-blueview.md](INSTALL-blueview.md) and [INSTALL-firewallo.md](INSTALL-firewallo.md).

*[Versione italiana](../QUICK-INSTALL.md)*

You need: a Debian 13 server (with Debian 12 see the Docker note in [INSTALL-blueview.md](INSTALL-blueview.md), section 1), a firewallo (Debian 12, nft mode) with internet
access for `apt`, and root access to both.

---

## A. BlueView server

```
sudo apt install -y docker.io docker-compose git
git clone https://github.com/un1x80/BlueView.git blueview && cd blueview
git checkout $(git tag -l 'v*' --sort=-v:refname | head -n 1)   # latest version

# settings: address = first IP of the server, certificate from the internal CA, interface in English
cp .env.example .env && chmod 600 .env
BV=$(hostname -I | awk '{print $1}')
sed -i "s|^BLUEVIEW_HOST=.*|BLUEVIEW_HOST=$BV|; s|^BLUEVIEW_URL=.*|BLUEVIEW_URL=https://$BV|; s|^BLUEVIEW_LANG=.*|BLUEVIEW_LANG=en|" .env
# time zone of the dashboard (IANA name), e.g. Europe/London
sed -i "s|^BLUEVIEW_TZ=.*|BLUEVIEW_TZ=Europe/London|" .env

# IP -> country database (the first time; then BlueView updates it by itself every month)
curl -fsSL "https://download.db-ip.com/free/dbip-country-lite-$(date +%Y-%m).mmdb.gz" | gunzip > geoip/dbip-country-lite.mmdb

# list of firewalls: replace the firewall's management IP, name and WAN interfaces
# (the same as WANIF in /etc/firewallo/firewallo.conf; with PPPoE add ppp0)
cat > firewalls.json <<'EOF'
{
  "firewalls": [
    { "id": "fw-site", "name": "Site firewall", "type": "firewallo", "tenant": "Customer", "site": "Main site",
      "host": "192.168.10.1", "wan_if": "ens19", "city": "London" }
  ]
}
EOF
sudo chgrp 65534 firewalls.json && chmod 664 firewalls.json   # so the Management page can write it

# password of the admin account (at least 10 characters): only its hash goes into .env
sudo docker compose pull flowviz     # ready-made image, nothing to compile
read -rsp "Admin password: " PW; echo
H=$(printf %s "$PW" | sudo docker compose run --rm -T flowviz python -c "import sys,auth;print(auth.hash_password(sys.stdin.read()))")
sed -i "s|^LOCAL_ADMIN_PASSWORD_HASH=.*|LOCAL_ADMIN_PASSWORD_HASH=$H|" .env; unset PW H

# start
sudo docker compose up -d
echo "Open https://$BV  user: admin"
```

The browser will warn that the certificate is not trusted (internal CA): for a test, accept the warning.

---

## B. firewallo firewall

On the firewall, as root. Set the three variables first:

```
BV=192.168.10.5          # IP of the BlueView server
FW=192.168.10.1           # management IP of the firewall (LAN side, towards BlueView)
NAME=fw-site             # short name of the firewall
```

**1. Packages**
```
apt install -y --no-install-recommends rsyslog prometheus-node-exporter ulogd2 ulogd2-json conntrack
```

**2. Kernel log to BlueView** (with the filter that avoids a loop on the logs of the sending itself)
```
cat > /etc/rsyslog.d/90-blueview.conf <<EOF
if \$syslogfacility-text == "kern" and (\$msg contains "DST=$BV " or \$msg contains "SRC=$BV ") and (\$msg contains "DPT=514 " or \$msg contains "SPT=514 ") then stop
kern.*  action(type="omfwd" target="$BV" port="514" protocol="tcp" template="RSYSLOG_SyslogProtocol23Format"
               queue.type="LinkedList" queue.size="100000" queue.saveOnShutdown="on" action.resumeRetryCount="-1")
EOF
rsyslogd -N1 && systemctl restart rsyslog
```

**3. Connections from conntrack (ulogd2)**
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

**4. Zones and metrics (blueview-zones script + node_exporter)**

From the BlueView server, in the `blueview` folder, copy the script to the firewall:
```
scp tools/firewallo/blueview-zones* root@192.168.10.1:/tmp/      # IP of the firewall
```
Then on the firewall:
```
install -m 755 /tmp/blueview-zones /usr/local/sbin/
cp /tmp/blueview-zones.service /tmp/blueview-zones.timer /etc/systemd/system/
echo "ARGS=\"--web.listen-address=$FW:9100 --collector.textfile.directory=/var/lib/prometheus/node-exporter\"" > /etc/default/prometheus-node-exporter
systemctl daemon-reload && systemctl enable --now blueview-zones.timer && systemctl restart prometheus-node-exporter
```

**5. firewallo rules** (BlueView on the LAN; if it is in the DMZ or VPN use `fw2dmz`/`dmz2fw` or `fw2vpns`/`vpns2fw`)
```
echo "/usr/sbin/nft \"add rule ip filter fw2lan ip daddr $BV tcp dport { 514, 5140 } counter accept\"" >> /etc/firewallo/filter/fw2lan
echo "/usr/sbin/nft \"add rule ip filter lan2fw ip saddr $BV tcp dport 9100 counter accept\"" >> /etc/firewallo/filter/lan2fw
# firewallo 27.1 and later: loads them, back to the previous rules if not confirmed within 120 s
command -v firewallo-ctl >/dev/null && firewallo-ctl apply 120
# firewallo 24.9.1.x: restart
command -v firewallo-ctl >/dev/null || nohup /etc/init.d/firewallo.nft restart >/dev/null 2>&1 &
```
With firewallo 27.1 open a **second** SSH session to the firewall: if you get in, from there run
`firewallo-ctl confirm && firewallo-ctl save` (keeps the rules, also at boot).
(`/usr/sbin/nft` and not `$NFT`: in firewallo 24.9.1.x `$NFT` is empty in explicit rules.)

**6. Check**
```
ss -tn | grep -E ':(514|5140) '                # two ESTAB connections towards BlueView
grep '^WANIF' /etc/firewallo/firewallo.conf    # must be the same as "wan_if" in firewalls.json
```

---

## C. Check in BlueView

After a minute the firewall is in the **Overview** with CPU and RAM (metrics), and the traffic shows up in **Live**
(connections). If it does not, see the "Common problems" table in [INSTALL-firewallo.md](INSTALL-firewallo.md).

After every change to `firewalls.json` (corrected data, or one more firewall with another `id`, prepared
with step B): `sudo docker compose up -d --force-recreate flowviz`.

Updating BlueView to a new version: `tools/blueview update` (to go back: `tools/blueview update <version>`).

Optional next steps: a certificate without warnings and SSO sign-in ([INSTALL-blueview.md](INSTALL-blueview.md), sections 4 and 6).
