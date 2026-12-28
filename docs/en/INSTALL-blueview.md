# BlueView: installing the server

BlueView is the dashboard: it receives the logs and metrics of the firewalls and shows them on a single web page.
It runs in Docker on any Linux machine (Debian 12/13 recommended) that the firewalls can reach.

*[Versione italiana](../INSTALL-blueview.md)*

To prepare the firewalls see:
- firewallo: [INSTALL-firewallo.md](INSTALL-firewallo.md)

---

## 1. Requirements

| | |
|---|---|
| System | Linux x86_64 with Docker Engine and the `docker compose` plugin |
| Resources | 2 CPUs, 2 GB RAM, 20 GB disk (Loki grows with the number of firewalls and the traffic) |
| Internet | for the first installation and BlueView updates (Docker images, including the ready-made flowviz one from ghcr.io) and then for the automatic updates: malicious IP lists (every 6 hours) and country database (every month) |

Ports used on the BlueView server:

| Port | Direction | What for |
|---|---|---|
| 443 TCP | browser → BlueView | web dashboard (HTTPS) |
| 80 TCP | browser → BlueView | redirect to HTTPS; with Let's Encrypt also the certificate check |
| 514 TCP and UDP | firewall → BlueView | syslog (firewall logs) |
| 5140 TCP | firewallo → BlueView | connections from conntrack (ulogd2, JSON) |
| 9100 TCP | BlueView → firewallo | system metrics (node_exporter) |

Port 8080 (flowviz) can only be reached from the server itself; 8081 (logs from Vector) only from Docker's internal network.

If the server has a local firewall, open incoming 443/tcp, 80/tcp, 514/tcp, 514/udp and 5140/tcp.

Installing Docker on Debian:
```
sudo apt install -y docker.io docker-compose git      # Debian 13 (tested)
```
On **Debian 12** the `docker-compose` package is the old version, without the `docker compose` command: use the
official `docker-ce` + `docker-compose-plugin` packages from download.docker.com, plus `apt install git`.
(or the official `docker-ce` + `docker-compose-plugin` packages from download.docker.com)

---

## 2. What is in the folder

Download BlueView into the folder you prefer:
```
git clone https://github.com/un1x80/BlueView.git blueview
cd blueview
git checkout $(git tag -l 'v*' --sort=-v:refname | head -n 1)      # the latest published version
```
The `main` branch is the development one: installations always use a version (tag `vX.Y.Z`, listed on the
*Releases* page on GitHub). flowviz is not compiled: each version has its ready-made image.

```
blueview/
  docker-compose.yml        services: caddy, vector, loki, prometheus, snmp-exporter, flowviz (ready-made image)
  firewalls.example.json    example to copy to firewalls.json (LIST OF FIREWALLS, to fill in)
  .env.example              example to copy to .env (address, sign-in, credentials)
  vector/
    vector.yaml             syslog reception, shared by all
    driver-firewallo.yaml   parser of the firewallo logs
  flowviz/
    drivers/firewallo.py    firewallo driver for the dashboard
    lang/                   interface translations (en.json)
    VERSION                 BlueView version
  geoip/
    dbip-country-lite.mmdb  IP -> country database
    iso2_iso3.csv
  caddy/Caddyfile           HTTPS in front of the dashboard
  loki/ prometheus/         service configurations
  drivers.d/                additional drivers, one folder each (see below)
  tools/blueview            service commands: version, update, drivers (list, sync, package), tests
  tools/fwsim/              firewallo simulator for testing (section 6)
  docs/                     this documentation (docs/en = English)
```

**Drivers.** Each kind of firewall has a driver. The firewallo driver is **built in**: `vector/driver-firewallo.yaml`
and `flowviz/drivers/firewallo.py`. The other drivers are **additional**: one folder each in
`drivers.d/<driver>/`, with everything they need (log parser, dashboard module, any extra services,
Prometheus jobs, translations, guide and licence). They are installed like this:
```
tar xzf blueview-driver-<name>-<version>.tar.gz -C drivers.d/
tools/blueview drivers sync          # adds the driver's services to COMPOSE_FILE in .env
docker compose up -d --force-recreate --remove-orphans
tools/blueview drivers               # list of installed drivers, with version
```
If a driver is missing, logs of that type are ignored and in the Overview the firewall shows up as
"driver not installed"; if it requires a newer BlueView, the reason is shown. Drivers distributed
separately have their own instructions and their own licence (see `drivers.d/README.md` and `LICENSE-EXCEPTION`).

---

## 3. Country database (GeoIP)

The Globe and the Attacks page use it to know which country an IP comes from.
BlueView uses **DB-IP IP to Country Lite** (free, CC BY 4.0 licence, https://db-ip.com).

**It updates itself**: DB-IP publishes a new version every month and flowviz downloads it, checks it and
replaces the file in `geoip/` (Vector reloads it without a restart). The installed version and the outcome
of the last update are in the **Overview**, "Automatic maintenance" box.

On the first start it is better to download it by hand, so that Vector starts straight away (without the file
it does not start until flowviz has downloaded it). This is also needed on a server without internet access,
where it has to be updated by hand:

```
cd blueview/geoip
curl -fsSL -o c.mmdb.gz "https://download.db-ip.com/free/dbip-country-lite-$(date +%Y-%m).mmdb.gz"
gunzip -f c.mmdb.gz && mv c.mmdb dbip-country-lite.mmdb
cd ..
```

---

## 4. The `.env` file: access and credentials

It holds the access settings and the credentials, and is read by Docker Compose. Protect it:
```
chmod 600 .env
```

### 4.1 Address, HTTPS, language and time zone
```
BLUEVIEW_HOST=blueview.example.com      # name (or IP) used to open BlueView
BLUEVIEW_URL=https://blueview.example.com
BLUEVIEW_TLS=internal                   # or your email address for Let's Encrypt
BLUEVIEW_TZ=Europe/London               # time zone of the dashboard, IANA name (default Europe/Rome)
BLUEVIEW_LANG=en                        # default language: en or it (every user can switch at the top right)
```
- **`internal`**: for an internal network. Caddy creates its own CA and signs the certificate. Browsers
  report it as unknown until you install it as trusted on the PCs that use BlueView. The CA certificate
  can be extracted like this:
  ```
  docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt ./blueview-ca.crt
  ```
- **email (Let's Encrypt)**: automatic public certificate. You need a public DNS name pointing to the server
  and ports 80 and 443 reachable from the internet.
- **`BLUEVIEW_TZ`**: dates and the clock of the dashboard are shown in this time zone, whatever the time zone
  of the PC.
- **`BLUEVIEW_LANG`**: language of the sign-in page and of the dashboard for whoever has not chosen one.
  The choice of each user is kept in their browser.

### 4.2 Sign-in
Whoever opens BlueView has to sign in. There are two roles:

| Role | Can |
|---|---|
| **admin** | everything: rename devices, mark them as known or suspicious, acknowledge alerts, import leases |
| **viewer** | see everything, without changing anything |

There are two ways to sign in, which can be enabled together.

**Emergency local account** (always admin). It is for the first setup and for when the SSO provider
cannot be reached.
```
docker compose run --rm flowviz python /app/auth.py hash     # asks for the password and prints the line to copy
```
```
LOCAL_ADMIN_USER=admin
LOCAL_ADMIN_PASSWORD_HASH=scrypt:32768:8:1:...
```
After 5 wrong passwords from the same IP, local sign-in is locked for 5 minutes.

**SSO sign-in with OpenID Connect**: works with any OIDC provider (Authentik, Keycloak, Microsoft
Entra ID, ...). The role depends on the user's **groups** in the provider. Whoever is in none of the
groups listed cannot get in.
```
OIDC_NAME=Authentik                          # text of the "Sign in with ..." button
OIDC_ISSUER=https://auth.example.com/application/o/blueview/
OIDC_CLIENT_ID=...
OIDC_CLIENT_SECRET=...
OIDC_ADMIN_GROUPS=blueview-admins            # several groups separated by commas
OIDC_VIEWER_GROUPS=blueview-viewers          # "*" = any user who manages to authenticate
#OIDC_GROUPS_CLAIM=groups                    # name of the claim with the groups, if the provider uses another one
#OIDC_SCOPES=openid email profile
#OIDC_CA_FILE=/data/idp-ca.crt               # if the provider has a certificate from a private CA
```
Other settings: `SESSION_HOURS` (how long a sign-in lasts, default 12 hours).

**Configuring Authentik**
1. *Applications → Providers → Create → OAuth2/OpenID Provider*
   - Client type: **Confidential**
   - Redirect URIs: `https://blueview.example.com/auth/callback` (that is `BLUEVIEW_URL` + `/auth/callback`)
   - Signing Key: any key (e.g. "authentik Self-signed Certificate")
   - Scopes: keep `openid`, `email`, `profile` (the user's group arrives in the `groups` claim of the `profile` scope)
2. *Applications → Applications → Create*: name "BlueView", slug `blueview`, provider the one just created.
   The issuer will be `https://<authentik>/application/o/blueview/`.
3. Copy the provider's **Client ID** and **Client Secret** into `.env`.
4. *Directory → Groups*: create `blueview-admins` and `blueview-viewers` and put the users in them.

With other providers the steps are equivalent: a "confidential" OIDC client with the return address
`BLUEVIEW_URL/auth/callback`, and the groups in the token (in Keycloak you need a "Group Membership" mapper
named `groups` with "Full group path" turned off).

### 4.3 Firewall credentials
firewallo needs none: firewallo does not use passwords.
Drivers that read firewalls through an API or SNMP use read-only credentials, always in `.env`; in
`firewalls.json` you give only the **names** of the variables (`api_user_env`, `api_pass_env`).

After every change to `.env`:
```
docker compose up -d --force-recreate flowviz caddy
```

### 4.4 BlueView inside another application (frame)
Another application, for example a firewall's web interface, can show the page of **one** BlueView firewall in its
own frame (iframe) without asking for the password. Inside the frame BlueView is **read-only** and shows **only that
firewall**: no other firewalls, customers or overview, even by changing the address. BlueView must use HTTPS.

**One-click linking (recommended).** If the application supports it (for example a "Link" button in the firewall's web interface), that is all it
takes: the browser opens `https://<BlueView>/pair?...`, a BlueView admin picks the firewall and presses **Allow**.
BlueView creates the key (in `/data/pairings.json`, mode 600), allows the application's address and hands the key to
the application through the browser. It works at once, with no restart and without touching `.env` or
`firewalls.json`. Linked applications are listed, and can be unlinked, in **Management → Linked applications**;
unlinking also stops the frames already open with that key.

Protocol for whoever writes the application: `GET /pair?v=1&app=<name>&origin=<scheme://host[:port]>&back=<return
address, same origin>&state=<16-128 characters A-Z a-z 0-9 _ ->[&host=<firewall IP>&name=<name>]`. With Allow the
browser goes back to `back#v=1&state=..&id=<firewall id in BlueView>&key=<key>`, with Cancel to
`back#v=1&state=..&error=denied` (in the fragment: it does not reach any server). The application checks `state`,
removes the fragment from the address bar at once (`history.replaceState`) and stores the key; then it uses the
tickets as below, with `kid` = `id`. Requests with invalid parameters are not sent back. The consent page, like the
login, cannot be put in a frame.

**Linking by hand** (alternative):

1. A key for the firewall (at least 32 characters, usually generated by the other application), in `.env`:
   ```
   FW_LONDON_EMBED=<key>
   BLUEVIEW_FRAME_ORIGINS=https://fw-web.example.com
   ```
   `BLUEVIEW_FRAME_ORIGINS` = addresses of the applications allowed to show BlueView in a frame, separated by spaces
   (without it, nobody can).
2. In `firewalls.json`, in the firewall's entry: `"embed_key_env": "FW_LONDON_EMBED"`.
3. The application opens the frame at `https://<BlueView>/embed?t=<ticket>`. The ticket is a JWT signed HS256 with
   the key, new at every opening:
   - header `kid` = firewall id;
   - claims `fw` = firewall id, `iat`, `exp` (at most 5 minutes after `iat`; 60 seconds recommended), `jti` = random
     value (each ticket works only once);
   - optional: `u` = application user, `app` = application name (shown at the top and in the log), `lang` = `it` or `en`.

**Block proposals.** If the ticket also contains `origin` (the application's address, one of those in
`BLUEVIEW_FRAME_ORIGINS`) and `actions: ["block"]`, the frame shows "Block in …" buttons: in Live (next to a device's
destinations, and "Isolate device from the internet") and in an IP's card (Globe, Attacks). BlueView changes nothing:
it sends the page that contains it, only to that origin, the message
```
{ "type": "blueview:block", "v": 1, "fw": "<id>", "what": "ip" | "connection" | "host",
  "remote": "<external IP>", "remote_name": "", "country": "<ISO3>", "host": "<internal IP>", "host_name": "",
  "port": "<port>", "proto": "tcp" | "udp", "chain": "<e.g. lan2wan>", "chains": "<chains seen, e.g. wan2fw,wan2lan>",
  "dir": "in" | "out" | "lan" }
```
(fields that do not apply are missing). The application must accept it only if `event.origin` is BlueView and
`event.source` is its frame, check every field again, and write the rule only after the user viewing it confirms.

The browser keeps the frame session apart from the normal one (partitioned cookie). Chrome, Edge and Firefox accept
it; Safari and some corporate browsers may block cookies inside frames of other sites: in that case open the
application with the same host name as BlueView. To revoke access, change or remove the key in `.env`.

---

## 5. The `firewalls.json` file: the list of firewalls

The file is not in the distribution (it contains real IPs and locations): create it from the example (section 6)
```
cp firewalls.example.json firewalls.json
```
One element per firewall. Example with a firewallo:

```json
{
  "firewalls": [
    {
      "id": "fw-london",
      "name": "London office",
      "type": "firewallo",
      "tenant": "Example Customer",
      "site": "London",
      "host": "192.168.10.1",
      "syslog_from": ["192.168.10.1"],
      "wan_if": "ppp0 ens19 ens22",
      "lat": 51.507, "lon": -0.128
    }
  ]
}
```

| Field | Required | Meaning |
|---|---|---|
| `id` | yes | short identifier: letters, digits, `-` and `_` (max 32). It appears in the dashboard addresses |
| `name` | no | name shown (default: `id`) |
| `type` | no | firewall driver: name of the file in `flowviz/drivers/` (default `firewallo`) |
| `tenant` | no | customer it belongs to: groups the firewalls in the menu and in the "whole customer" views |
| `site` | no | site: several firewalls with the same site can be seen together |
| `host` | yes | management IP of the firewall: BlueView reads the metrics there (node_exporter :9100 for firewallo) |
| `syslog_from` | no | IPs the syslog comes from, if different from `host` (list) |
| `wan_if` | recommended | **firewallo:** WAN interfaces separated by spaces, like `WANIF` in firewallo.conf (e.g. `"ppp0 ens19"`). They are needed for the WAN bandwidth and so as not to mistake the upstream router for a device of the network |
| `lat`, `lon` | no | coordinates of the site, for the Globe |
| `city` | no | name of an Italian city, as an alternative to `lat`/`lon` (e.g. `"Perugia"`); for sites outside Italy use `lat`/`lon` |
| `silent_min` | no | minutes without logs or metrics before the "silent firewall" alert (default 15, or `FW_SILENT_MIN` in `.env`; `0` = never). Useful for a firewall that really has no traffic at night |

After every change to `firewalls.json`:
```
docker compose up -d --force-recreate flowviz
```

**From the Management page** (top menu, admins only) you add firewalls without touching the file: you choose
customer and site (new ones too), the type and the addresses, test the connection (for firewallo: metrics
reachable and interfaces, to pick the WAN ones from), copy the steps to do on the firewall, already filled in, and
after saving some traffic lights tell you whether logs, metrics and configuration are arriving. The firewall is
active at once, with no restart. Log senders that are not configured appear in "Firewalls waiting" with the **Link**
button. In the same tree: **Edit** and **Delete** on each firewall (the type cannot be changed; once deleted, if its
logs keep arriving it goes back to the waiting firewalls), **Edit site** (name, customer, city) and **Rename** for the
customer. Data already collected stays. BlueView writes `firewalls.json` in place (backup copy in `/data/backup`, the last 30): the file must be
writable by group `65534` (flowviz's user in the container):
```
sudo chgrp 65534 firewalls.json && chmod 664 firewalls.json
```
Passwords do not go through the page: only the variable names go in the file, the values are written in `.env`.
If you edit the file by hand with an editor that replaces it (vim, some graphical editors), recreate flowviz.

---

## 6. First start and first sign-in

From the BlueView folder, in order:

**1. Settings**
```
cp .env.example .env
chmod 600 .env
```
`BLUEVIEW_VERSION` in `.env` is already the version of the downloaded files: do not change it by hand,
`tools/blueview update` does. In `.env` fill in at least `BLUEVIEW_HOST`, `BLUEVIEW_URL` and `BLUEVIEW_TLS`, and for an English interface
`BLUEVIEW_LANG=en` (section 4.1).

**2. List of firewalls**
```
cp firewalls.example.json firewalls.json
sudo chgrp 65534 firewalls.json && chmod 664 firewalls.json     # so the Management page can write it
```
Create it before any `docker compose` command: if it is missing, Docker creates an empty folder in its place.
Edit it with your firewalls (section 5).

*Testing without a real firewall:* `tools/fwsim/fwsim.py` simulates a firewallo (conntrack events, block
logs and a `/metrics` page) and sends everything to BlueView. **The data is simulated.** Run it on another machine
(it only needs Python 3), with low values for a test:
```
python3 fwsim.py --bv <BlueView-IP> --rate 50 --gbps 0.05 --drops 5 --vlans 4 --hosts 10 --wg-peers 20
```
and in `firewalls.json` add a firewall that represents it (IP of the simulator machine):
```json
{ "id": "fwsim", "name": "Simulator (simulated data)", "type": "firewallo", "tenant": "Test",
  "host": "<simulator-IP>", "metrics_port": 9101, "wan_if": "ppp0" }
```

**3. Country database** (section 3), if `dbip-country-lite.mmdb` is missing from the `geoip/` folder.

**4. Password of the local account**
```
docker compose pull flowviz           # ready-made image: nothing to compile
docker compose run --rm flowviz python /app/auth.py hash
```
Enter a password of at least 10 characters. The command prints a line
`LOCAL_ADMIN_PASSWORD_HASH=scrypt:...`: copy it into `.env` in place of the empty one. Keep the password
somewhere safe (e.g. a password manager): it is the emergency access.

**5. Start**
```
docker compose up -d
docker compose ps                     # all services "running"
docker compose logs flowviz | grep login     # must say: "login: account locale admin"
```

**6. First sign-in**
1. Open **https://BLUEVIEW_HOST** (`http://` redirects to `https://` by itself).
2. With `BLUEVIEW_TLS=internal` the browser warns that the certificate is not trusted. To get rid of the
   warning, install Caddy's CA on the PCs that use BlueView:
   ```
   docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt ./blueview-ca.crt
   ```
   - Windows: double-click the file → *Install certificate* → *Local machine* →
     *Trusted Root Certification Authorities*
   - macOS: double-click → *System keychain* → on the certificate *Always trust*
   - Linux (Debian/Ubuntu): copy it to `/usr/local/share/ca-certificates/` and run `update-ca-certificates`
   - Firefox uses its own store: *Settings → Privacy & Security → Certificates → View Certificates →
     Authorities → Import*

   For a first test you can also accept the browser's warning.
3. Open **Local account**, sign in with `admin` and the password from step 4.
   At the top right you see the name, the role, **Sign out** and the IT/EN language switch.
4. In the **Overview** check that the firewalls send logs and metrics (section 7).

**7. SSO sign-in (recommended)**
1. Configure the provider (e.g. Authentik) and the `OIDC_*` lines in `.env` (section 4.2).
2. `docker compose up -d --force-recreate flowviz`
3. Sign out and back in with **Sign in with …**, trying:
   - a user of the viewer group: must see everything, but without the editing commands (rename, "seen"…);
   - a user of the admin group: must also see the editing commands.

Keep the local account enabled afterwards too, but use it only if SSO does not work. To disable it,
empty `LOCAL_ADMIN_USER` and recreate flowviz: without a working alternative, though, nobody will be able
to get in any more.

**Upgrading to a new version.** flowviz is no longer compiled on the server: each version has its ready-made
image (`ghcr.io/un1x80/blueview-flowviz:<version>`), and `BLUEVIEW_VERSION` in `.env` says which one to use.
If the BlueView folder is a git clone:
```
tools/blueview update            # the latest version (or: tools/blueview update 0.2.0)
```
It fetches the files of that version (`.env`, `firewalls.json`, `geoip/` and `drivers.d/` stay), writes
`BLUEVIEW_VERSION`, pulls the image and restarts. To go back: `tools/blueview update <previous version>` (the
command prints it at the end). If you copied the files by hand: replace them keeping the ones above, put the
version in `BLUEVIEW_VERSION`, then `tools/blueview drivers sync` and
`docker compose pull && docker compose up -d --force-recreate --remove-orphans`.

**From 0.1.0 to 0.2.0** (once only: `tools/blueview update` does not exist yet in 0.1.0):
```
git fetch --tags && git checkout v0.2.0
echo BLUEVIEW_VERSION=0.2.0 >> .env
sudo chgrp 65534 firewalls.json && chmod 664 firewalls.json     # the Management page writes it
tools/blueview drivers sync
sudo docker compose pull && sudo docker compose up -d --force-recreate --remove-orphans
```
From 0.2.0 on, `tools/blueview update` is enough. `tools/blueview version` tells the version in use; what is new
is in `CHANGELOG.en.md` and on the *Releases* page on GitHub.

---

## 7. Checks

1. **Logs are arriving.** In the **Overview**, the firewall's card shows "Last log: now" or a few seconds ago.
   If the firewall sends logs but is not in `firewalls.json` (or the IP does not match), it shows up in the
   **"Logs from firewalls not configured"** box with the sender IP: copy it into `host` / `syslog_from`.
2. **Metrics are arriving.** The card shows CPU and RAM, and the firewall's **Status** page shows
   "node_exporter ● reachable". From the server:
   ```
   curl -s http://FIREWALL-IP:9100/metrics | head -3
   ```
3. **Service logs**, if something is wrong:
   ```
   docker compose logs --tail 50 vector
   docker compose logs --tail 50 flowviz
   ```
   (the service logs are in Italian whatever the interface language)

---

## 8. Data and retention

| Where | What | How long |
|---|---|---|
| Loki (volume `loki-data`) | raw firewall logs | 30 days (`loki/loki.yml`, `retention_period`) |
| Prometheus (volume `prometheus-data`) | metrics (CPU, RAM, interfaces) | 90 days (`docker-compose.yml`, `--storage.tsdb.retention.time`) |
| flowviz (volume `flowviz-data`, SQLite) | devices, names, alerts, hourly usage | 90 days |

### Backup and restore

**Automatic.** Every night at 3 flowviz copies its own database (`devices.db`: devices, names given by
hand, "known/suspicious" status, alerts, usage) to `backup/` inside the `flowviz-data` volume, and keeps
the last 7 copies. The time and the number of copies are changed in `.env` with `BACKUP_HOUR` and `BACKUP_KEEP`.

**To download.** In **Overview → Automatic maintenance**, the **Download backup** button (admin only)
gives an archive with `devices.db` and `firewalls.json`. The copies stay on the same disk as the server: to
protect yourself from a disk failure, download the archive every now and then and keep it elsewhere.

The backup does **not** contain:
- `.env` (passwords and credentials): copy it separately, to a safe place;
- the history of logs (Loki) and metrics (Prometheus): it builds up again over time. To keep it,
  also copy the `loki-data` and `prometheus-data` volumes with the services stopped (`docker compose stop`).

**Restore** from a downloaded archive, also on a new server installed as in sections 2–5 (with its own
`.env`). In the BlueView folder:
```
tar xzf blueview-backup-*.tar.gz
cp blueview-backup/firewalls.json firewalls.json
docker compose stop flowviz
docker compose run --rm --no-deps -u 0 -v "$PWD/blueview-backup:/restore:ro" flowviz \
  sh -c 'cp /restore/devices.db /data/devices.db && rm -f /data/devices.db-wal /data/devices.db-shm && chown nobody /data/devices.db'
docker compose up -d flowviz
```
From a nightly copy (same server): `YYYYMMDD` is the date of the copy, the first command lists them.
```
docker compose run --rm --no-deps flowviz ls /data/backup
docker compose stop flowviz
docker compose run --rm --no-deps flowviz \
  sh -c 'cp /data/backup/devices-YYYYMMDD.db /data/devices.db && rm -f /data/devices.db-wal /data/devices.db-shm'
docker compose up -d flowviz
```

---

## 9. Common problems

| Symptom | Likely cause |
|---|---|
| "has sent no logs" / "metrics have not arrived" alert | the firewall is off or unreachable, or rsyslog/ulogd2/node_exporter have stopped (see the firewallo guide). The alert updates itself with "back at …" when the data returns |
| "no recent logs" | firewall not sending (see the firewallo guide), port 514 closed on the server, or sender IP different from `host`/`syslog_from` |
| "node_exporter not responding" | node_exporter stopped on the firewall, or port 9100 not open from the firewall towards BlueView |
| "… driver not installed" | the `drivers.d/<type>/` folder is missing (or, for firewallo, its built-in files); or the driver requires a newer BlueView (`tools/blueview drivers`) |
| Empty globe | no blocks from the internet in the chosen period, or the GeoIP database is missing (status in Overview → Automatic maintenance) |
| The browser complains about the certificate | with `BLUEVIEW_TLS=internal` this is normal until Caddy's CA is installed on the PC (section 4.1) |
| "Sign-in failed" with SSO | details in `docker compose logs flowviz`: usually a Redirect URI different from `BLUEVIEW_URL/auth/callback`, a wrong client secret, or the issuer written differently from how the provider publishes it (watch the trailing `/`) |
| "access not authorised" | the user is authenticated but is in none of the groups of `OIDC_ADMIN_GROUPS` / `OIDC_VIEWER_GROUPS`; the flowviz logs list the groups received |
| Live and Traffic empty | no device is browsing through the firewall |
| Some old alerts still in Italian | alerts are stored as written; the known ones are translated when shown, any text that is not recognised is shown as it is |
