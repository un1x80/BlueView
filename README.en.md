# BlueView

**One dashboard for all the firewalls of a company and its sites.**

*[Versione italiana](README.md)*

BlueView collects the logs and metrics of your firewalls and shows them in real time on a single web page.
You can see who is using the network, how much traffic they generate and where it goes, what gets blocked
and which country it comes from, the state of sites and VPNs, and the alerts worth looking at.
It is built for whoever manages the network of a customer with several sites: one installation per
customer, with all of its firewalls, even from different vendors.

The interface is available in **English and Italian**: the installation default is set with
`BLUEVIEW_LANG` in `.env`, and every user can switch language at the top right of the page.

---

## What it does

| Page | What it shows |
|---|---|
| **Overview** | all firewalls at a glance: reachability, WAN bandwidth, CPU/RAM, open alerts, last log |
| **Sites and VPN map** | the customer's sites, the networks of each one and the VPN tunnels between them, with live status |
| **Globe** | which countries the blocked access attempts come from, live or over the last hours/days |
| **Live** | animated graph of the last minute: devices on the network, destinations, bytes and blocked connections |
| **Zones** | (firewallo) the zone-to-zone chains (`lan2wan`, `fw2wan`…): traffic of the last minute and **rules** in plain language, with counters, never-used rules, the blocks of the last 24 hours explained ("no rule allows UDP 123") and NAT |
| **Alerts** | events to review, with severity: new devices, contacts with known malicious IPs, scans, "who is using the bandwidth", firewalls that stop sending logs or metrics |
| **Devices** | every device recognised by its MAC, with name, vendor, IP history, traffic and destinations. New devices are to be identified ("Who is this?") |
| **Traffic** | top consumers, applications, countries and domains, in the chosen period |
| **Attacks** | blocks from the internet: most persistent IPs, ports and countries, with a detail card for every IP |
| **Status** | CPU, RAM, disk, uptime, interfaces, WAN bandwidth history |
| **Configuration** | automatic checks on the firewall configuration (where the firewall allows it) |

Also:
- **per-site and whole-customer views**, as well as per firewall;
- **port and protocol filter**, shared by Live, Traffic and Attacks;
- **TV mode**: full screen, pages rotate on their own and stop when a serious alert arrives;
- **replay**: watch the traffic of a past moment (up to 30 days) as if it were live;
- a firewall **simulator** (`tools/fwsim`), with data marked as simulated, to try BlueView without a real firewall.

## Supported firewalls

Each firewall vendor has a **driver**. Drivers are separate modules: you install only the ones you need.
This repository contains the firewallo driver; other drivers may be distributed separately, under their own
licence.

| Firewall | Logs | Metrics | Configuration |
|---|---|---|---|
| [**firewallo**](https://github.com/un1x80/firewallo) (Debian + nftables/iptables) | kernel log via rsyslog | node_exporter | – |

BlueView **never changes the firewalls**: it only reads.

## How it works

```
  firewall ──syslog 514──►  Vector ──►  Loki         (logs, 30 days)
     │                        │
     │                        └──────►  flowviz ◄──── Caddy (HTTPS, 443) ◄──── browser
     │                                    ▲  │
     └──metrics (node_exporter, SNMP…)────┘  └── SQLite (devices, alerts, usage)
                     Prometheus (metrics, 90 days)
```

Everything runs in Docker on the BlueView server:
- **Vector** receives the syslog and, with the firewall's driver, turns it into a common format;
- **Loki** and **Prometheus** store logs and metrics;
- **flowviz** is the dashboard;
- **Caddy** publishes it over HTTPS.

## Requirements

- A Linux server (Debian 12/13 recommended) with **Docker** and **docker compose**, 2 CPUs, 2 GB RAM, 20 GB disk.
- The firewalls must be able to send syslog to the server (TCP/UDP 514) and the server must be able to read
  their metrics.
- Internet access on the server for installation and updates, and for the automatic updates of the malicious
  IP lists and of the country database.

## Installation

⚡ **[Quick install](docs/en/QUICK-INSTALL.md)**: BlueView server and one firewallo firewall, copy-and-paste commands only.

📖 **[Full guide](docs/en/FULL-GUIDE.md)**: one example from start to finish (a customer, two sites over a VPN, made-up addresses) with network and component diagrams, the Management page, linking a web application, updates, backups and additional drivers.

Detailed guides:
- 📘 [Installing the BlueView server](docs/en/INSTALL-blueview.md): HTTPS, SSO sign-in, first access, checks, common problems
- 🔥 [Preparing a firewallo firewall](docs/en/INSTALL-firewallo.md): rsyslog, node_exporter, rules

## Access and security

- **HTTPS** always: certificate from the internal CA (company network) or Let's Encrypt (public name).
- **SSO sign-in with OpenID Connect**: Authentik, Keycloak, Microsoft Entra ID or any OIDC provider.
  The role depends on the user's groups:
  - **admin**: can also rename devices, identify them and acknowledge alerts;
  - **viewer**: sees everything, read-only.
- **Emergency local account**, for the first setup and for when the SSO provider does not answer.
- Firewalls are read with read-only credentials. Passwords live only in `.env` on the server.

## Data kept

| Data | Where | How long |
|---|---|---|
| firewall logs | Loki | 30 days |
| metrics (CPU, RAM, interfaces) | Prometheus | 90 days |
| devices, alerts, hourly usage | SQLite | 90 days |

Every night BlueView makes a copy of its own database (devices, names, alerts) and keeps 7 of them; from
the Overview an admin can download a backup archive. Details and restore in
[INSTALL-blueview.md](docs/en/INSTALL-blueview.md#backup-and-restore).

Everything stays on the BlueView server: no data is sent elsewhere. The only external connections are the
download of the public malicious IP lists and of the country database, and the lookup links (AbuseIPDB,
VirusTotal, …), which open only if you click them.

## Development

Automated tests (unittest, they run in the flowviz image with temporary data, without touching the real data):
```
tools/blueview test          # builds the image from the files in this folder and runs the tests
```
Releasing a version: write what is new in `CHANGELOG.md` and `CHANGELOG.en.md` under "## X.Y.Z (in preparation)"
(the Italian one under "(in preparazione)"), commit, then `tools/blueview release X.Y.Z`. The script checks (branch,
saved files, tests, no private drivers), writes version and date, creates the tag and pushes it to GitHub; GitHub
Actions compiles the image `ghcr.io/un1x80/blueview-flowviz:X.Y.Z` and creates the release page. On the servers:
`tools/blueview update`.
They cover the firewall list, log normalisation, filters, the firewallo driver, alerts, silent firewalls,
the country database, backup, sign-in (full OIDC against a fake provider, roles, CSRF, local account),
chain rules and translations.

The page is `flowviz/static/index.html` with its style in `static/app.css` and its scripts in `static/js/`
(`live.js` = Live graph, `app.js` = all the other pages). Syntax check: `node --check static/js/*.js`.

### Translations

The code is written in Italian; every visible text goes through `_()` (in Python and in the page) and its
translation lives in `flowviz/lang/<language>.json`, keyed by the Italian text, with `{placeholders}`.
Texts stored in Italian (for example alert titles in the database) are translated when shown, by
recognising the same templates. Every text must have its English entry: the test `tests/test_i18n.py`
fails if one is missing or if the placeholders differ. A driver distributed separately can bring its
own dictionary, `flowviz/lang/<language>-<driver>.json`.

## Licence

BlueView is free software: you can redistribute it and/or modify it under the terms of the
**GNU General Public License version 3** (GPLv3) as published by the Free Software Foundation.
BlueView is distributed in the hope that it will be useful, but **without any warranty**. The full text is in
the [LICENSE](LICENSE) file.

**Driver exception.** As an additional permission (section 7 of the GPLv3), BlueView may be combined and
conveyed together with *Authorised Drivers* (written by, or authorised in writing by, the copyright holder)
even if they are under a different licence; BlueView itself stays GPLv3. Text in
[LICENSE-EXCEPTION](LICENSE-EXCEPTION).

Copyright (C) 2026 Matteo Fioriti

### Third-party components and data
- **DB-IP IP to Country Lite** — IP → country database, © [DB-IP.com](https://db-ip.com), licence
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- **Natural Earth** — country borders of the globe, public domain ([naturalearthdata.com](https://www.naturalearthdata.com)).
- **Wireshark manuf** — list of network card vendors, downloaded during the build ([wireshark.org](https://www.wireshark.org)).
- Public lists of malicious IPs (abuse.ch Feodo Tracker, Emerging Threats, FireHOL), downloaded at every start
  and every 6 hours.
- Container services: [Vector](https://vector.dev), [Grafana Loki](https://grafana.com/oss/loki/),
  [Prometheus](https://prometheus.io), [Caddy](https://caddyserver.com), each with its own licence.
