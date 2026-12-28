# What's new in BlueView

*[Versione italiana](CHANGELOG.md)*

The most important changes for whoever installs and uses BlueView, newest first.
To update: `tools/blueview update` (from 0.2.0; before: `docker compose up -d --build --force-recreate`).

## 0.2.1 (in preparation)

### Documentation
- **Full guide** (`docs/en/FULL-GUIDE.md`): one example from start to finish, with a customer, two sites linked by a VPN and made-up addresses, plus network and component diagrams.
- Installation guides tested on a new server: Docker and git on Debian 13; `firewalls.json` must be created before any `docker compose` command and made writable for the Management page.
- Firewalls with firewallo 27.1: the rules are loaded with `firewallo-ctl apply`, `confirm` and `save` (guides and steps of the Management page).

## 0.2.0 (2026-12-28)

### New
- **Updates without compiling**: flowviz comes as a ready-made image for each version (`ghcr.io/un1x80/blueview-flowviz`), `BLUEVIEW_VERSION` in `.env` pins the one in use and `tools/blueview update [version]` updates or goes back. **Upgrading from 0.1.0** is still done by hand once (see the guide, "Upgrading to a new version").
- **One-click linking** of an application that shows BlueView in a frame (`/pair`): the admin picks the firewall and allows it; BlueView creates the key and allows the application's address, without editing `.env` or `firewalls.json` and with no restart. In Management, "Linked applications" with Unlink (frames already open with that key are closed). The frame permission (`frame-ancestors`) is now set by flowviz instead of Caddy: **when upgrading**, recreate caddy too.
- **Management page** (admins only): customers, sites and firewalls as a tree and an "Add firewall" procedure (customer and site new ones too, connection test with the interfaces to pick as WAN, steps to do on the firewall already filled in, traffic lights for logs, metrics and configuration after saving). The firewall is active at once, with no restart. Logs from senders that are not configured appear in "Firewalls waiting" with the Link button, also from the Overview. Edit and Delete for firewalls, Edit site (name, customer, city) and Rename for customers. **When upgrading:** `firewalls.json` must be writable by flowviz (`sudo chgrp 65534 firewalls.json && chmod 664 firewalls.json`).
- Logo: an icon (a centre linked to several sites) next to the name, with a blue glow, also on the login page and as the browser tab icon.
- **BlueView inside another application**: an application (for example a firewall's web interface) can show a
  firewall's page in its own frame without asking for the password, with a signed single-use ticket. Inside the frame
  BlueView is read-only and shows only that firewall. New settings: `embed_key_env` in `firewalls.json`,
  `BLUEVIEW_FRAME_ORIGINS` in `.env`. If the application asks for it, BlueView proposes blocks to it (an IP, a
  connection, a device towards the internet) from Live and from an IP's card: the application writes the rule, after
  confirmation.
- **Service map** (Services page): who talks to whom, with grouped services, arrows as thick as the number of
  connections and blocked ones in red; click an arrow for ports and rules, a service for all its links. Shown
  for devices whose driver offers it.
- **Device names from traffic logs**: when the firewall puts the machine name in its logs, the device registry
  uses it (before, it learnt it only from DHCP leases).
- **Additional drivers in a folder**: every driver that is not built in lives entirely in `drivers.d/<driver>/`
  (log parser, module, services, Prometheus jobs, translations, guide, licence) with a `driver.json` giving
  its version and the BlueView it requires. New `tools/blueview` command to list, enable (`drivers sync`)
  and package (`drivers pack`) drivers. After upgrading: `tools/blueview drivers sync`.
- **Interface in English and Italian.** The default language is set with `BLUEVIEW_LANG` in `.env`
  (`en` or `it`); every user can switch with **IT · EN** at the top right or on the sign-in page.
  Alerts already stored are also shown in the chosen language.
- **English documentation**: `README.en.md` and the `docs/en/` folder.
- **Driver exception** in the licence ([LICENSE-EXCEPTION](LICENSE-EXCEPTION)): BlueView stays GPLv3, and drivers
  authorised by the copyright holder can be installed together with BlueView under their own licence.
- **Chain rules in the Zones page** (firewallo, read-only): for every zone-to-zone chain
  (`lan2wan`, `fw2wan`…) the rules explained in plain words, how many times each one fired, the rules
  never used, what happens to traffic that is not allowed, the blocks of the last 24 hours with the reason
  ("no rule allows it") and NAT. The chain matrix shows what is allowed and a ⚠ where something needs a
  look, for example the firewall itself being unable to use NTP towards the internet.
  Needs the updated `blueview-zones` script on the firewall (see `docs/en/INSTALL-firewallo.md`).
- **"Silent firewall" alert**: a firewall that has sent no logs for 15 minutes (high severity) or whose
  metrics have not arrived (medium). When the data returns, the alert updates itself with "back at …".
  The time is changed with `FW_SILENT_MIN` in `.env` or `silent_min` for a single firewall (`0` = never).
- **Automatic maintenance**, shown in the Overview:
  - the country database (DB-IP) updates itself every month;
  - nightly copy of BlueView's database (devices, names, alerts), 7 copies kept;
  - **Download backup** button for admins; restore guide in `docs/en/INSTALL-blueview.md`.
- **Dashboard time zone** with `BLUEVIEW_TZ` in `.env` (default Europe/Rome) and a clock in the header:
  dates and times are the same for everyone, whatever the time zone of the PC.

### Fixed
- Live: clicking a row of the host table opened the IP card instead of the device details.
- **Login security**: after logging in, the return to the starting page accepts only BlueView paths (an
  address starting with `/\` could previously lead to another site); Live (WebSocket) refuses connections
  opened by pages of other sites, like changes already did.
- Globe and Attacks no longer count as attacks the firewall's own outgoing packets that get blocked
  (for example the firewall's PPPoE IP showing up among the attackers).
- The firewall itself no longer shows up among the devices.
- firewallo: after a firewall reboot, connection byte counting, ulogd2 and node_exporter start again
  correctly (new steps in `docs/en/INSTALL-firewallo.md`, section 3a).

### Internal
- Development mode (`BLUEVIEW_DEV=1`, `docker-compose.dev.yml`): flowviz runs from the folder's files and restarts by itself when the code changes, without rebuilding the image.
- **API token**: a driver can read the configuration with a read-only token (`api_token_env` in
  `firewalls.json`, the token in `.env`). The Configuration page appears only on firewalls with API
  credentials and shows only the data the driver provides.
- **One demo per driver**: each driver can offer its own demo firewalls (simulated data), several at the same
  time. In `firewalls.json` a demo entry names its driver with `type`; the Status page of demos also has a
  simulated history.
- **snmp-exporter is part of the core**: a single service for every driver that uses SNMP, with the drivers'
  configurations loaded from `drivers.d/*/snmp.yml`. After upgrading: `tools/blueview drivers sync`.
- Automated tests: logs, filters, firewallo driver, alerts, maintenance, OIDC sign-in, chain rules
  and translations.
- Page split into several files (`index.html`, `app.css`, `js/live.js`, `js/app.js`).

## 0.1.0 — 14 December 2026: first published version

- One dashboard for several firewalls, with customers, sites and VPNs: Overview, Sites and VPN map, Globe,
  Live, Zones, Alerts, Devices, Traffic, Attacks, Status, Configuration.
- firewallo driver (Debian + nftables/iptables): kernel log via rsyslog, connections from conntrack,
  metrics with node_exporter, zones with the `blueview-zones` script.
- SSO sign-in with OpenID Connect and an emergency local account; admin and viewer roles.
- HTTPS with Caddy (internal CA or Let's Encrypt).
- Quick install with copy-and-paste commands only (`docs/QUICK-INSTALL.md`).
