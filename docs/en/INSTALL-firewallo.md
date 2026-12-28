# BlueView: preparing a firewallo firewall

*[Versione italiana](../INSTALL-firewallo.md)*

What the firewall needs so that BlueView can see it:

1. **logs** — the kernel logs (the firewallo rules, above all the blocks) go to BlueView via syslog (rsyslog, TCP 514);
2. **metrics** — CPU, RAM, disk and interfaces through `prometheus-node-exporter` (TCP 9100);
3. **rules** — firewallo must let syslog and connections out towards BlueView, and let the reads on 9100 in;
4. **connections** — every allowed connection, with its bytes, from conntrack through `ulogd2` (TCP 5140);
5. **zones** — the `blueview-zones` script tells BlueView which networks are in which firewallo zone
   (lan, wan, dmz, vpns) and on which interface/VLAN, plus the WireGuard peers.

Steps 4 and 5 are needed for Live, Traffic and Zones with the real bytes of every connection and the split by
chain (`lan2wan`, `wan2fw`, …). With the connections from conntrack, logging every "established" packet
(`ACCEPT state related-established`) in firewallo is no longer needed and is better removed.

firewallo itself does not need to be changed. Tested with firewallo 24.9.1.x in nft mode on Debian 12 and with
firewallo 27.1 (which has the `firewallo-ctl` command): where something differs, it is said.

In the commands:
- `BV` = IP of the BlueView server (e.g. `192.168.10.5`)
- `FW` = management IP of the firewall, the one written in `host` in `firewalls.json` (e.g. `192.168.10.1`)

Then add the firewall to `firewalls.json` on the server ([INSTALL-blueview.md](INSTALL-blueview.md), section 5).

---

## 1. Sending the logs (rsyslog)

### 1.1 Installing rsyslog
A basic Debian 12 has only journald:
```
apt install rsyslog
```
If the firewall has no internet access (it happens: its own rules block DNS), see section 4.

### 1.2 Configuring the sending
Create `/etc/rsyslog.d/90-blueview.conf`, replacing **all three** occurrences of `192.168.10.5` with `BV`:

```
# BlueView: send the kernel log (firewallo rules) to BlueView
# drop the logs of the syslog packets towards BlueView (avoids a loop)
if $syslogfacility-text == "kern" and ($msg contains "DST=192.168.10.5 " or $msg contains "SRC=192.168.10.5 ") and ($msg contains "DPT=514 " or $msg contains "SPT=514 ") then stop

kern.*  action(type="omfwd" target="192.168.10.5" port="514" protocol="tcp"
               template="RSYSLOG_SyslogProtocol23Format"
               queue.type="LinkedList" queue.size="100000"
               queue.saveOnShutdown="on" action.resumeRetryCount="-1")
```

Why the filter: firewallo logs **every packet** of connections already open
(`ACCEPT state related-established`), including those rsyslog sends to BlueView. Without the filter every
line sent would generate another one, forever.

The queue (`queue.*`) keeps up to 100,000 lines if BlueView cannot be reached and sends them when it returns.

### 1.3 Starting and testing
```
rsyslogd -N1                      # checks the syntax
systemctl restart rsyslog
logger -p kern.info "BLUEVIEW test"
ss -tn | grep ':514'              # there must be an ESTAB connection towards BV
```
If it stays in `SYN-SENT` the connection is blocked by firewallo: see section 3.

---

## 2. Metrics (node_exporter)

### 2.1 Installing
```
apt install --no-install-recommends prometheus-node-exporter
```
Without internet: section 4.

### 2.2 Listening only on the management IP
So as not to expose port 9100 on the other interfaces (WAN included):
```
echo 'ARGS="--web.listen-address=FW:9100"' > /etc/default/prometheus-node-exporter
systemctl restart prometheus-node-exporter
ss -tlnp | grep 9100              # must show FW:9100
```

---

## 3. firewallo rules

The firewall's own traffic goes through the `fw2<zone>` chains (outgoing) and `<zone>2fw` (incoming).
If BlueView is on the LAN you need:

| File | Rule | Why |
|---|---|---|
| `/etc/firewallo/filter/fw2lan` | TCP 514 and 5140 to BV | sending logs and connections |
| `/etc/firewallo/filter/lan2fw` | TCP 9100 from BV | reading the metrics |

If BlueView is in the DMZ or behind a VPN use the matching files (`fw2dmz`/`dmz2fw`, `fw2vpns`/`vpns2fw`).

Add at the end of the two files, below `#EXPLICIT RULES`:

**fw2lan**
```
# BlueView: sending logs (514) and conntrack connections (5140)
/usr/sbin/nft "add rule ip filter fw2lan ip daddr BV tcp dport { 514, 5140 } counter accept"
```

**lan2fw**
```
# BlueView: reading the node_exporter metrics
/usr/sbin/nft "add rule ip filter lan2fw ip saddr BV tcp dport 9100 counter accept"
```

> **Use the full path `/usr/sbin/nft`, not `$NFT`.** In firewallo 24.9.1.x the explicit rules are
> run before `firewallo.conf` is read, so `$NFT` is empty and the rule is dropped
> (`status.log` shows `add rule …: command not found`).
>
> Do not put a `log prefix` on these two rules: they would generate useless logs on every send.

A simpler but looser alternative (opens the port to/from the whole zone):
`TCPPORT="514 5140"` in `fw2lan` and `TCPPORT="22 9100"` in `lan2fw`.

**iptables mode:** the same rules are written
```
/usr/sbin/iptables -t filter -A fw2lan -p tcp -d BV -m multiport --dports 514,5140 -j ACCEPT
/usr/sbin/iptables -t filter -A lan2fw -p tcp -s BV --dport 9100 -j ACCEPT
```

Restart firewallo:
```
# firewallo 24.9.1.x (no firewallo-ctl command):
/etc/init.d/firewallo.nft restart        # or "restart" from the firewallo menu
nft list chain ip filter fw2lan          # the rule must show up
nft list chain ip filter lan2fw
```
If you run the restart from an SSH session, the session may drop for a moment: to be safe use
`nohup /etc/init.d/firewallo.nft restart >/dev/null 2>&1 &`.

**firewallo 27.1 and later** (the `firewallo-ctl` command exists) instead of the restart above:
```
firewallo-ctl list fw2lan                # the added rules must appear
firewallo-ctl apply 120                  # loads them; without a confirm within 120 s the previous rules come back
```
Open a **second** SSH session to the firewall: if you get in, the rules are fine, and from there
```
firewallo-ctl confirm && firewallo-ctl save     # keeps the rules, also at boot
```

Test from the BlueView server:
```
curl -s http://FW:9100/metrics | head -3
```

---

## 3a. Connections from conntrack (ulogd2)

The kernel already keeps the connection table (conntrack). You need:
- to tell it to count the bytes and packets of every connection;
- `ulogd2`, which receives the "connection opened" and "connection closed (with bytes)" events and sends them
  to BlueView as JSON.

Packages: `apt install --no-install-recommends ulogd2 ulogd2-json conntrack` (without internet: section 4).

`/etc/sysctl.d/90-blueview.conf`:
```
# BlueView: conntrack counts bytes and packets and marks the start/end of every connection
net.netfilter.nf_conntrack_acct=1
net.netfilter.nf_conntrack_timestamp=1
```
then `sysctl -p /etc/sysctl.d/90-blueview.conf`.

At boot the sysctl is applied before the conntrack module is loaded (and stays at 0), and ulogd2 and
node_exporter start before the network (they cannot reach BV or cannot find the FW IP, and stop for good).
To avoid this:
```
echo nf_conntrack > /etc/modules-load.d/blueview.conf
for s in ulogd2 prometheus-node-exporter; do mkdir -p /etc/systemd/system/$s.service.d
printf '[Unit]\nWants=network-online.target\nAfter=network-online.target\nStartLimitIntervalSec=0\n[Service]\nRestart=always\nRestartSec=15\n' > /etc/systemd/system/$s.service.d/blueview.conf; done
systemctl daemon-reload
```
This way they wait for the network and, if BlueView does not answer, retry every 15 seconds.

`/etc/ulogd.conf` (replaces Debian's: keep a copy of it):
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
device="FIREWALL-NAME"
```
Then `systemctl restart ulogd2` and check with `ss -tn | grep 5140`: there must be an ESTAB connection
towards BV:5140.

In BlueView every closed connection is stored in Loki (one line per connection, with bytes, packets,
duration, country and firewallo chain); openings and closings feed the Live view.

## 3b. Zones (blueview-zones script)

The script is in BlueView's `tools/firewallo/` folder. It reads `LANIF`, `WANIF`, `DMZIF`, `VPNIF` from
`/etc/firewallo/firewallo.conf`, the interface addresses and the loaded nft rules (`nft list ruleset`),
and every minute writes a file for node_exporter's textfile collector: networks with zone and interface,
IP→MAC neighbours, WireGuard peers and **every rule with its counter** (the Zones page needs them to show the
rules of every chain). It changes nothing.

**Updating the script** on a firewall already prepared (for example to get the rules in the Zones page):
repeat only step 1 for the `blueview-zones` file; the timer uses it from the next minute.

1. Copy from the BlueView server to the firewall `tools/firewallo/blueview-zones` into `/usr/local/sbin/`
   (mode 755) and `blueview-zones.service` + `blueview-zones.timer` into `/etc/systemd/system/`.
2. Add the textfile collector to node_exporter, in `/etc/default/prometheus-node-exporter`:
   ```
   ARGS="--web.listen-address=FW:9100 --collector.textfile.directory=/var/lib/prometheus/node-exporter"
   ```
3. Enable: `systemctl daemon-reload`, `systemctl enable --now blueview-zones.timer`,
   `systemctl restart prometheus-node-exporter`.
4. Check: `cat /var/lib/prometheus/node-exporter/blueview.prom` shows the networks with their zone
   and, with `grep -c blueview_rule /var/lib/prometheus/node-exporter/blueview.prom`, how many rules it publishes.

An interface that is in none of the `firewallo.conf` variables shows up as zone "other":
check for typos (e.g. `g0` instead of `wg0` in `VPNIF`).

---

## 4. Firewall without internet: offline installation

Download the packages on a machine with internet access and copy them to the firewall.
For Debian 12 (bookworm):

```
# on the machine with internet access
curl -fLO "http://deb.debian.org/debian/pool/main/p/prometheus-node-exporter/prometheus-node-exporter_1.5.0-1+b6_amd64.deb"
scp prometheus-node-exporter_1.5.0-1+b6_amd64.deb root@FW:/tmp/

# on the firewall
dpkg -i /tmp/prometheus-node-exporter_1.5.0-1+b6_amd64.deb
```
Versions change with Debian updates: the right one is on
https://packages.debian.org/bookworm/prometheus-node-exporter (the same goes for `rsyslog`
and its dependencies, if they are missing).

For the connections you need `ulogd2`, `ulogd2-json`, `libnetfilter-acct1` and `conntrack` (the other libraries
are usually already there). Download them in the right version, on a machine with docker, with
`docker run --rm -v $PWD:/out debian:bookworm bash -c 'apt-get update -qq && cd /out && apt-get download ulogd2 ulogd2-json libnetfilter-acct1 conntrack'`
and install them on the firewall with `dpkg -i`.

---

## 5. WAN interfaces and PPPoE

In `firewalls.json` the `wan_if` field must list the same interfaces as `WANIF` in
`/etc/firewallo/firewallo.conf`. With a PPPoE connection add the `ppp0` interface
(both in `WANIF` and in `wan_if`) and remember MSS clamping in `/etc/firewallo/mangle/firewallo.mangle`:
```
/usr/sbin/nft "add rule ip mangle POSTROUTING oifname \"ppp0\" tcp flags syn tcp option maxseg size set rt mtu"
/usr/sbin/nft "add rule ip mangle PREROUTING iifname \"ppp0\" tcp flags & (syn|ack) == syn|ack tcp option maxseg size set 1452"
```
In rules involving `ppp0` use `iifname`/`oifname` and not `iif`/`oif`: if ppp0 does not exist yet
when firewallo starts, `iif`/`oif` make the rule fail.

---

## 6. What BlueView sees of a firewallo

| Page | Data | From |
|---|---|---|
| Live, Traffic, Devices | connections, bytes, device MACs | conntrack via ulogd2 (section 3a); without it, from the `ACCEPT …` logs summarised every 5 s |
| Zones | firewallo chains (`lan2wan`…) with traffic and **rules** (what they allow, counters, blocks explained, NAT), interfaces/VLANs per zone, WireGuard peers | blueview-zones script (section 3b) |
| Attacks, Globe, Alerts | blocks, source IPs and countries | `… DROP …` / `REJECT` logs |
| Status | CPU, RAM, disk, uptime, interfaces, WAN bandwidth | node_exporter |
| Configuration | — | not available for firewallo (no API) |

Not available on firewallo, because the firewall does not produce them: DHCP names of the devices, web
domains visited, applications, IPS.

Blocks towards multicast and broadcast addresses (mDNS, SSDP, NetBIOS…) are discarded: they are network
noise, not attacks.

---

## 7. Common problems

| Symptom | Check |
|---|---|
| `ss` shows `SYN-SENT` towards BV:514 | the rule in `fw2lan` is missing. In the log: `journalctl -k \| grep 'DPT=514'` shows `OUTPUT_DROP` |
| BlueView cannot read the metrics | `journalctl -k \| grep 'DPT=9100'` shows `INPUT_DROP`: the rule in `lan2fw` is missing |
| Explicit rule missing after a restart | `/etc/firewallo/status.log` contains `command not found`: use `/usr/sbin/nft` instead of `$NFT` |
| The firewall shows up in "Logs from firewalls not configured" | the sender IP does not match `host`/`syslog_from` in `firewalls.json` |
| No connections in Live/Traffic | `ss -tn \| grep 5140` on the firewall: if missing, the 5140 rule in `fw2lan` or ulogd2 stopped (`journalctl -u ulogd2`) |
| Everything stopped after a firewall reboot | `systemctl is-active ulogd2 prometheus-node-exporter` says `failed` and `sysctl net.netfilter.nf_conntrack_acct` = 0: the "at boot" steps of section 3a are missing |
| Zones page empty or zone "other" | `cat /var/lib/prometheus/node-exporter/blueview.prom`; node_exporter started with `--collector.textfile.directory` |
| High CPU on the firewall | on a firewall with a lot of traffic, logging every "established" packet is heavy: consider removing it from firewallo |
