# BlueView: full guide, from installation to daily use

This guide follows one example from start to finish:
1. installing the server;
2. two firewalls at two sites, one on the same network and one reached through a VPN;
3. checks, linking a web application, updates and backups.

Names and addresses are **made up**: replace them with yours. More detailed explanations and variants are in
[INSTALL-blueview.md](INSTALL-blueview.md) and [INSTALL-firewallo.md](INSTALL-firewallo.md).

*[Versione italiana](../GUIDA-COMPLETA.md)*

---

## 1. The example

The example customer (**Example Customer**) has two sites, linked by a WireGuard VPN:

| What | Name | Addresses |
|---|---|---|
| London site firewall | `fw-london` | WAN `203.0.113.10` (ens19), LAN `192.168.10.1/24` |
| Leeds site firewall | `fw-leeds` | WAN `198.51.100.20` (PPPoE, ppp0), LAN `192.168.20.1/24` |
| VPN between the sites | WireGuard | `10.99.0.1` (London) ↔ `10.99.0.2` (Leeds) |
| BlueView server | `blueview` | `192.168.10.5`, in the London LAN |
| Firewebbo server (optional, section 7) | `firewebbo` | `192.168.10.6`, port 8443 |
| Administrator's PC | | `192.168.10.50` |

```mermaid
flowchart LR
  INET((Internet))
  subgraph LO["London site · 192.168.10.0/24"]
    FWLO["fw-london<br/>WAN 203.0.113.10<br/>LAN 192.168.10.1"]
    BV["BlueView server<br/>192.168.10.5"]
    FWB["Firewebbo server<br/>192.168.10.6 (optional)"]
    PC["Administrator's PC<br/>192.168.10.50"]
  end
  subgraph LE["Leeds site · 192.168.20.0/24"]
    FWLE["fw-leeds<br/>WAN 198.51.100.20 (PPPoE)<br/>LAN 192.168.20.1"]
  end
  INET --- FWLO
  INET --- FWLE
  FWLO <-.->|"WireGuard VPN<br/>10.99.0.1 ↔ 10.99.0.2"| FWLE
  FWLO -->|"logs TCP 514<br/>connections TCP 5140"| BV
  BV -->|"metrics TCP 9100"| FWLO
  FWLE -.->|"logs 514 and connections 5140<br/>inside the VPN"| BV
  BV -.->|"metrics 9100<br/>inside the VPN"| FWLE
  PC -->|"HTTPS 443"| BV
  PC -.->|"HTTPS 8443"| FWB
```

**Who opens the connection:**
- The firewalls **send** logs (TCP 514) and connections (TCP 5140) to BlueView.
- BlueView **reads** metrics from the firewalls: CPU, RAM, interfaces (TCP 9100).
- The administrator opens BlueView in the browser (HTTPS 443).

So these are the ports to open:

| Where | Rule |
|---|---|
| BlueView server | inbound 514/tcp, 5140/tcp from the firewalls; 443/tcp (and 80/tcp) from the PCs |
| `fw-london` (BlueView is in its LAN) | chain `fw2lan`: to 192.168.10.5 ports 514 and 5140; chain `lan2fw`: from 192.168.10.5 port 9100 |
| `fw-leeds` (BlueView is beyond the VPN) | chain `fw2vpns`: to 192.168.10.5 ports 514 and 5140; chain `vpns2fw`: from 192.168.10.5 port 9100 |
| `fw-london`, for the VPN traffic | traffic between 192.168.10.5 and 192.168.20.1 also crosses London: 514, 5140 and 9100 must pass (see section 4.3) |

---

## 2. How BlueView works

Everything runs in Docker on the server:

```mermaid
flowchart LR
  FW["Firewall"]
  subgraph SRV["BlueView server · Docker"]
    V["Vector<br/>translates the logs with the driver"]
    L[("Loki<br/>logs, 30 days")]
    P[("Prometheus<br/>metrics, 90 days")]
    F["flowviz<br/>the dashboard"]
    S[("SQLite<br/>devices, alerts, usage")]
    C["Caddy<br/>HTTPS"]
  end
  B["Browser"]
  FW -->|"syslog TCP 514<br/>conntrack TCP 5140"| V
  V --> L
  V -->|"events"| F
  P -.->|"reads TCP 9100"| FW
  L --> F
  P --> F
  F --- S
  F --> C
  C -->|"HTTPS 443"| B
```

- **Vector** receives the logs and, with the **driver** for that firewall type, brings them into a common format.
- **Loki** and **Prometheus** keep logs and metrics.
- **flowviz** is the dashboard: Overview, Live, Traffic, Globe, Zones, alerts, Management.
- **Caddy** serves it over HTTPS.
- The `firewallo` driver is included. Other firewall types are added with **additional drivers** (section 9).

---

## 3. The BlueView server (192.168.10.5)

You need a **Debian 13** server with 2 CPUs, 4 GB of RAM and 30 GB of disk (enough for a few firewalls), with
internet access for the downloads. All commands are run from your own account with `sudo`.

### 3.1 Docker, git and BlueView
```
sudo apt install -y docker.io docker-compose git
git clone https://github.com/un1x80/BlueView.git blueview && cd blueview
git checkout $(git tag -l 'v*' --sort=-v:refname | head -n 1)   # latest version
```
On Debian 12 the `docker-compose` package is too old: see [INSTALL-blueview.md](INSTALL-blueview.md), section 1.

### 3.2 Settings (`.env`)
```
cp .env.example .env && chmod 600 .env
sed -i 's|^BLUEVIEW_HOST=.*|BLUEVIEW_HOST=192.168.10.5|; s|^BLUEVIEW_URL=.*|BLUEVIEW_URL=https://192.168.10.5|; s|^BLUEVIEW_LANG=.*|BLUEVIEW_LANG=en|' .env
```
`.env` also holds:
- `BLUEVIEW_TLS=internal`: certificate from the internal CA. With a public name, put your email address and the
  certificate comes from Let's Encrypt.
- `BLUEVIEW_TZ` (time zone, e.g. `Europe/London`) and `BLUEVIEW_LANG` (`it` or `en`).
- Optional SSO login (`OIDC_*`): see [INSTALL-blueview.md](INSTALL-blueview.md), section 4.2.

`.env` contains passwords and keys: it stays with permissions 600 and **must never be copied into git**.

### 3.3 Country database
```
curl -fsSL "https://download.db-ip.com/free/dbip-country-lite-$(date +%Y-%m).mmdb.gz" | gunzip > geoip/dbip-country-lite.mmdb
```
Needed the first time: after that BlueView updates it by itself every month.

### 3.4 List of firewalls (`firewalls.json`)
Create it **before** any `docker compose` command. If it is missing, Docker creates an empty folder in its place.
```
cat > firewalls.json <<'EOF'
{
  "firewalls": [
    { "id": "fw-london", "name": "London site", "type": "firewallo",
      "tenant": "Example Customer", "site": "London", "city": "London",
      "host": "192.168.10.1", "wan_if": "ens19" },
    { "id": "fw-leeds", "name": "Leeds site", "type": "firewallo",
      "tenant": "Example Customer", "site": "Leeds", "city": "Leeds",
      "host": "192.168.20.1", "syslog_from": ["192.168.20.1", "10.99.0.2"], "wan_if": "ppp0" }
  ]
}
EOF
sudo chgrp 65534 firewalls.json && chmod 664 firewalls.json   # so the Management page can write it
```
| Field | Meaning |
|---|---|
| `id` | short, fixed name of the firewall (lowercase letters, digits, `-`) |
| `name` | name shown |
| `type` | firewall type, i.e. the driver (`firewallo` is included) |
| `tenant`, `site`, `city` | customer, site and city (the city is used for the map and the globe) |
| `host` | management address: BlueView reads the metrics from here |
| `syslog_from` | addresses the logs come from, if different from `host`. At Leeds the logs cross the VPN and may leave from the tunnel address `10.99.0.2` |
| `wan_if` | WAN interfaces, separated by spaces: the same as `WANIF` in `/etc/firewallo/firewallo.conf`; with PPPoE it is `ppp0` |

You can also leave this file empty (`{ "firewalls": [] }`) and add the firewalls from the **Management** page
(section 5).

### 3.5 Administrator password and start
```
sudo docker compose pull flowviz     # ready-made image, nothing to compile
read -rsp "Admin password: " PW; echo
H=$(printf %s "$PW" | sudo docker compose run --rm -T flowviz python -c "import sys,auth;print(auth.hash_password(sys.stdin.read()))")
sed -i "s|^LOCAL_ADMIN_PASSWORD_HASH=.*|LOCAL_ADMIN_PASSWORD_HASH=$H|" .env; unset PW H
sudo docker compose up -d
```
The password must have at least 10 characters. Only its hash goes into `.env`, not the password.

From the PC open **https://192.168.10.5** and log in as `admin`. With `BLUEVIEW_TLS=internal` the browser reports
the certificate as unknown. To remove the warning, install Caddy's CA on the PCs:
```
sudo docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt ./blueview-ca.crt
```

---

## 4. Preparing the firewalls

These are **firewallo** firewalls (Debian with nftables). The commands are run on the firewall, as root. For
another firewall type, follow its driver's guide.

### 4.1 fw-london (BlueView in its LAN)

Set the variables:
```
BV=192.168.10.5        # BlueView server
FW=192.168.10.1        # the firewall's management address, towards BlueView
NAME=fw-london         # as "id" in firewalls.json
```

**1. Packages**
```
apt install -y --no-install-recommends rsyslog prometheus-node-exporter ulogd2 ulogd2-json conntrack
```

**2. Kernel logs to BlueView.** The first line drops the logs of the sending itself, which would otherwise go round in a loop.
```
cat > /etc/rsyslog.d/90-blueview.conf <<EOF
if \$syslogfacility-text == "kern" and (\$msg contains "DST=$BV " or \$msg contains "SRC=$BV ") and (\$msg contains "DPT=514 " or \$msg contains "SPT=514 ") then stop
kern.*  action(type="omfwd" target="$BV" port="514" protocol="tcp" template="RSYSLOG_SyslogProtocol23Format"
               queue.type="LinkedList" queue.size="100000" queue.saveOnShutdown="on" action.resumeRetryCount="-1")
EOF
rsyslogd -N1 && systemctl restart rsyslog
```

**3. Connections with their bytes (conntrack and ulogd2)**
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

**4. Zones and metrics.** From the BlueView server, in the `blueview` folder, copy the script to the firewall:
```
scp tools/firewallo/blueview-zones* root@192.168.10.1:/tmp/
```
Then on the firewall:
```
install -m 755 /tmp/blueview-zones /usr/local/sbin/
cp /tmp/blueview-zones.service /tmp/blueview-zones.timer /etc/systemd/system/
echo "ARGS=\"--web.listen-address=$FW:9100 --collector.textfile.directory=/var/lib/prometheus/node-exporter\"" > /etc/default/prometheus-node-exporter
systemctl daemon-reload && systemctl enable --now blueview-zones.timer && systemctl restart prometheus-node-exporter
```
node_exporter listens only on the management address, not on the WAN.

**5. firewallo rules**
```
echo "/usr/sbin/nft \"add rule ip filter fw2lan ip daddr $BV tcp dport { 514, 5140 } counter accept\"" >> /etc/firewallo/filter/fw2lan
echo "/usr/sbin/nft \"add rule ip filter lan2fw ip saddr $BV tcp dport 9100 counter accept\"" >> /etc/firewallo/filter/lan2fw
```
Then load them:
- **firewallo 27.1 and later** (the `firewallo-ctl` command exists):
  ```
  firewallo-ctl apply 120      # without a confirm within 120 seconds the previous rules come back
  ```
  Open a **second** SSH session to the firewall. If you get in, the rules are fine: from there run
  `firewallo-ctl confirm && firewallo-ctl save`.
- **firewallo 24.9.1.x**: `nohup /etc/init.d/firewallo.nft restart >/dev/null 2>&1 &`

Write `/usr/sbin/nft` in full in the rules: in firewallo 24.9.1.x the `$NFT` variable is empty there.

**6. Check**
```
ss -tn | grep -E ':(514|5140) '                # two ESTAB connections to 192.168.10.5
grep '^WANIF' /etc/firewallo/firewallo.conf    # the same interfaces as "wan_if" in firewalls.json
```

### 4.2 fw-leeds (BlueView beyond the VPN)

The same steps as section 4.1, with four differences:
1. The variables:
   ```
   BV=192.168.10.5
   FW=192.168.20.1        # LAN address: BlueView reaches it through the VPN
   NAME=fw-leeds
   ```
2. The script of step 4 is copied to `root@192.168.20.1`.
3. The rules of step 5 go into the files of the VPN zone:
   ```
   echo "/usr/sbin/nft \"add rule ip filter fw2vpns ip daddr $BV tcp dport { 514, 5140 } counter accept\"" >> /etc/firewallo/filter/fw2vpns
   echo "/usr/sbin/nft \"add rule ip filter vpns2fw ip saddr $BV tcp dport 9100 counter accept\"" >> /etc/firewallo/filter/vpns2fw
   ```
4. `wan_if` is `ppp0`: with PPPoE the WAN interface is the PPP link.

The logs may leave from the tunnel address (10.99.0.2) instead of 192.168.20.1: that is why that address is in
`syslog_from` in `firewalls.json`. If they come from yet another address, BlueView shows them in
**Management → Firewalls waiting** and links them with one click.

### 4.3 VPN traffic on fw-london

Leeds' logs, connections and metrics also cross `fw-london`, between the VPN and the LAN. If firewallo does not let
everything through between these two zones, add on `fw-london`:
```
echo "/usr/sbin/nft \"add rule ip filter vpns2lan ip saddr 192.168.20.1 ip daddr 192.168.10.5 tcp dport { 514, 5140 } counter accept\"" >> /etc/firewallo/filter/vpns2lan
echo "/usr/sbin/nft \"add rule ip filter lan2vpns ip saddr 192.168.10.5 ip daddr 192.168.20.1 tcp dport 9100 counter accept\"" >> /etc/firewallo/filter/lan2vpns
```
If the logs leave from the tunnel address, use `ip saddr { 192.168.20.1, 10.99.0.2 }` in the first rule.
Then load the rules as in step 5.

---

## 5. The Management page

In **Management** (administrators only) you can do everything that is done by hand in `firewalls.json` above.

**Adding a firewall:**
1. **Add firewall**: choose the type and write name, customer and site. A new site is created from **New site…**,
   with its city.
2. **Management address**: for example `192.168.20.1`.
3. **BlueView's address as seen by the firewall**: `192.168.10.5`.
4. **Test the connection**: BlueView reads the firewall's metrics and suggests the WAN interfaces.
5. **On the firewall**: the commands already filled in with your addresses, to copy with **Copy** and paste on the
   firewall. They are the same steps as section 4.
6. **Save**. The firewall appears at once, without restarts. The status of logs and metrics updates by itself.

The credentials (API, SNMP) of other firewall types are not written in the page. There you put only the **name of
the variable**; the value goes into `.env` by hand.

**Other things you can do from Management:**
- **Edit** and **Delete** a firewall. **Edit site** changes the site's name, customer or city. **Rename** renames a
  customer. The data already collected stays.
- **Firewalls waiting**: logs from addresses not configured yet. **Link** assigns them to a firewall.
- **Linked applications**: the applications that show BlueView in a frame (section 7), to unlink whenever you want.

Before every change BlueView saves a copy of `firewalls.json` (it keeps the last 30).

---

## 6. Checks

After a minute, in BlueView:
- **Overview**: the two firewalls, with CPU, RAM and WAN traffic.
- **Live**: the connections of the devices at both sites.
- **Zones**: the firewallo chains (`lan2wan`, `wan2fw`, `vpns2lan`…) with their rules and counters.
- **Globe** and **Attacks**: the attempts blocked from the internet, by country.

| Symptom | What to check |
|---|---|
| Alert "not sending logs" | on the firewall `systemctl status rsyslog`, the 514 rule (step 5) and, for Leeds, section 4.3 |
| Firewall in **Management → Firewalls waiting** | the logs come from an address that is not in `host` or `syslog_from`: **Link** |
| "metrics not arriving" | node_exporter stopped, or port 9100 closed from BlueView to the firewall |
| Live empty, logs fine | ulogd2 stopped or port 5140 closed: `ss -tn | grep 5140` on the firewall |
| Globe empty | no blocks from the internet in the chosen period, or the country database is missing |

More cases: [INSTALL-blueview.md](INSTALL-blueview.md), section 9, and [INSTALL-firewallo.md](INSTALL-firewallo.md), section 7.

---

## 7. BlueView inside another application

A web application, for example a firewall management interface such as [Firewebbo](https://github.com/un1x80/firewebbo) at `https://192.168.10.6:8443`, can show
BlueView in one of its frames. It shows one firewall only, read-only, without asking for the password again.

**One-click linking.** If the application has a **Link** button:
1. press it;
2. BlueView opens: log in as administrator, choose the firewall and press **Allow**.

The link works at once. You see and remove it in **Management → Linked applications**.

If the application supports it, the frame also shows **Block in …** buttons, in Live, Globe and Attacks. BlueView
does not write rules: it sends the proposal to the application, which shows it and applies it only after you confirm.

With Firewebbo, installation and linking step by step, with the same example: [Firewebbo full guide](https://github.com/un1x80/firewebbo/blob/main/docs/FULL-GUIDE.md).

Manual linking and the protocol for application authors: [INSTALL-blueview.md](INSTALL-blueview.md), section 4.4.

---

## 8. Updates, backups and going back

**Update** to the latest version, in the `blueview` folder:
```
tools/blueview update
```
The command gets the new version from GitHub, downloads the ready-made image and restarts. There is nothing to
compile, and `.env`, `firewalls.json` and the data stay.

**Go back to an earlier version**, for example 0.2.0:
```
tools/blueview update 0.2.0
```
`tools/blueview version` tells the version in use. What changed in each version is in the [CHANGELOG](../../CHANGELOG.en.md).

**Backups:**
- every night BlueView copies its database (devices, names, alerts, usage);
- from **Overview → Automatic maintenance → Download backup** you get an archive with the database and
  `firewalls.json`. Keep it on another machine;
- `.env` is not in the backup: copy it separately, to a safe place.

Restoring is described in [INSTALL-blueview.md](INSTALL-blueview.md), section 8.

---

## 9. Other firewall types: additional drivers

Each firewall type has a **driver**. `firewallo` is included. The others are delivered as a package
`blueview-driver-<type>-<version>.tar.gz`, installed like this, in the `blueview` folder:
```
tar xzf blueview-driver-<type>-<version>.tar.gz -C drivers.d/
tools/blueview drivers            # installed drivers and the BlueView version they need
tools/blueview drivers sync
sudo docker compose up -d --force-recreate --remove-orphans
```
Then add the firewall from **Management**, choosing the new type. How to prepare it is explained by the guide in
`drivers.d/<type>/docs/`. The credentials go into `.env`, with the names the page shows.

To remove a driver: delete its folder in `drivers.d/` and repeat the last two commands.

---

## Summary of the example's addresses

| Address | What it is | Where it appears |
|---|---|---|
| `192.168.10.5` | BlueView server | `.env`, `BV=` on the firewalls, rules |
| `192.168.10.1` | fw-london, LAN | `host` in firewalls.json |
| `192.168.20.1` | fw-leeds, LAN | `host` and `syslog_from` |
| `10.99.0.1` / `10.99.0.2` | VPN endpoints | Leeds' `syslog_from`, rule of section 4.3 |
| `203.0.113.10`, `198.51.100.20` | WAN of the two sites | only in the drawing: BlueView does not use them |
| `192.168.10.6` | Firewebbo server (optional) | opens BlueView in a frame, section 7 |
| `192.168.10.50` | administrator's PC | opens https://192.168.10.5 |
