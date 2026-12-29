# BlueView: quickstart del server

Serve Docker con il plugin `docker compose`, più `wget` e `curl`.

Per aggiornare: rilancia il blocco 1 dalla cartella che contiene `blueview`, cambia `BLUEVIEW_VERSION` in `.env`, poi `sudo docker compose pull && sudo docker compose up -d --force-recreate`. `.env`, `firewalls.json` e il database dei paesi non vengono sovrascritti.

## 1. Scarica

```bash
mkdir -p blueview && cd blueview
R=https://raw.githubusercontent.com/un1x80/BlueView/main

mkdir -p caddy drivers.d geoip loki prometheus vector

wget -qO compose.yaml                "$R/docker-compose.yml"
wget -qO caddy/Caddyfile             "$R/caddy/Caddyfile"
wget -qO prometheus/prometheus.yml   "$R/prometheus/prometheus.yml"
wget -qO loki/loki.yml               "$R/loki/loki.yml"
wget -qO vector/vector.yaml          "$R/vector/vector.yaml"
wget -qO vector/driver-firewallo.yaml "$R/vector/driver-firewallo.yaml"
wget -qO geoip/iso2_iso3.csv         "$R/geoip/iso2_iso3.csv"

# solo se non esistono già
[ -s geoip/dbip-country-lite.mmdb ] || curl -fsSL "https://download.db-ip.com/free/dbip-country-lite-$(date +%Y-%m).mmdb.gz" | gunzip > geoip/dbip-country-lite.mmdb
[ -s firewalls.json ] || wget -qO firewalls.json "$R/firewalls.example.json"
[ -s .env ] || wget -qO .env "$R/.env.example"

chmod 600 .env
sudo chgrp 65534 firewalls.json && sudo chmod 664 firewalls.json   # la pagina Gestione lo può scrivere
```

## 2. Configura

```bash
# indirizzo: primo IP del server (oppure scrivi il nome DNS)
BV=$(hostname -I | awk '{print $1}')
sed -i "s|^BLUEVIEW_HOST=.*|BLUEVIEW_HOST=$BV|; s|^BLUEVIEW_URL=.*|BLUEVIEW_URL=https://$BV|" .env

# password di admin (almeno 10 caratteri): copia la riga stampata in .env, al posto di quella vuota
sudo docker compose run --rm --no-deps flowviz python /app/auth.py hash
```

In `firewalls.json` sostituisci i firewall di esempio con i tuoi.

## 3. Avvia

```bash
sudo docker compose up -d
```

Apri `https://<indirizzo del server>` ed entra con `admin`. L'avviso sul certificato è normale: lo firma la CA interna.