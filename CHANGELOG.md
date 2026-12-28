# Novità di BlueView

*[English version](CHANGELOG.en.md)*

Le modifiche più importanti per chi installa e usa BlueView, dalla più recente.
Per aggiornare: `tools/blueview update` (dalla 0.2.0; prima: `docker compose up -d --build --force-recreate`).

## 0.2.1 (in preparazione)

### Documentazione
- **Guida completa** (`docs/GUIDA-COMPLETA.md`): un esempio dall'inizio alla fine, con un cliente, due sedi collegate in VPN e indirizzi inventati, e i diagrammi della rete e dei componenti.
- Guide di installazione provate su un server nuovo: Docker e git su Debian 13; `firewalls.json` va creato prima di qualunque comando `docker compose` e reso scrivibile per la pagina Gestione.
- Firewall con firewallo 27.1: le regole si caricano con `firewallo-ctl apply`, `confirm` e `save` (guide e passi della pagina Gestione).

## 0.2.0 (2026-12-28)

### Nuovo
- **Aggiornamenti senza compilare**: flowviz arriva come immagine già pronta per ogni versione (`ghcr.io/un1x80/blueview-flowviz`), `BLUEVIEW_VERSION` in `.env` fissa quella in uso e `tools/blueview update [versione]` aggiorna o torna indietro. **Aggiornando dalla 0.1.0** si fa ancora una volta a mano (vedi la guida, "Aggiornare a una versione nuova").
- **Collegamento con un clic** di un'applicazione che mostra BlueView in una cornice (`/pair`): l'admin sceglie il firewall e consente; BlueView crea la chiave e ammette l'indirizzo dell'applicazione, senza modificare `.env` o `firewalls.json` e senza riavvii. In Gestione, "Applicazioni collegate" con Scollega (le cornici già aperte con quella chiave si chiudono). Il permesso per la cornice (`frame-ancestors`) ora lo dà flowviz invece di Caddy: **aggiornando** va ricreato anche caddy.
- **Pagina Gestione** (solo admin): clienti, sedi e firewall ad albero e procedura "Aggiungi firewall" (cliente e sede anche nuovi, prova del collegamento con le interfacce da scegliere come WAN, passi da fare sul firewall già compilati, semafori di log, metriche e configurazione dopo il salvataggio). Il firewall è attivo subito, senza riavvii. I log da mittenti non configurati compaiono in "Firewall in attesa" con il pulsante Aggancia, anche dalla Panoramica. Modifica ed Elimina dei firewall, Modifica sede (nome, cliente, città) e Rinomina del cliente. **Aggiornando:** `firewalls.json` deve essere scrivibile da flowviz (`sudo chgrp 65534 firewalls.json && chmod 664 firewalls.json`).
- Logo: icona (un centro collegato a più sedi) accanto al nome, con un bagliore blu, anche nella pagina di accesso e come icona della scheda del browser.
- **BlueView dentro un'altra applicazione**: un'applicazione (per esempio l'interfaccia web di un firewall) può
  mostrare la pagina di un firewall in una sua cornice senza chiedere la password, con un biglietto firmato che vale
  una volta sola. Dentro la cornice BlueView è in sola lettura e mostra solo quel firewall. Nuove impostazioni:
  `embed_key_env` in `firewalls.json`, `BLUEVIEW_FRAME_ORIGINS` in `.env`. Se l'applicazione lo chiede, BlueView le
  propone blocchi (un IP, una connessione, un dispositivo verso internet) dal Live e dalla scheda di un IP: la regola
  la scrive l'applicazione, dopo la conferma.
- **Mappa dei servizi** (pagina Servizi): chi parla con chi, con i servizi raggruppati, le frecce spesse quanto
  il numero di connessioni e in rosso quelle bloccate; clic su una freccia per porte e regole, su un servizio per
  tutti i suoi collegamenti. Compare per i dispositivi il cui driver la offre.
- **Nomi dei dispositivi dai log di traffico**: se il firewall mette nei log il nome della macchina, il registro
  dei dispositivi lo usa (prima lo imparava solo dai lease DHCP).
- **Driver aggiuntivi in una cartella**: ogni driver che non è di serie sta tutto in `drivers.d/<driver>/`
  (parser dei log, modulo, servizi, job di Prometheus, traduzioni, guida, licenza) con `driver.json` che
  dice versione e BlueView richiesta. Nuovo comando `tools/blueview` per elencare, attivare (`drivers sync`)
  e impacchettare (`drivers pack`) i driver. Dopo l'aggiornamento: `tools/blueview drivers sync`.
- **Interfaccia in italiano e in inglese.** La lingua predefinita si sceglie con `BLUEVIEW_LANG` in `.env`
  (`it` o `en`); ogni utente può cambiarla con **IT · EN** in alto a destra o nella pagina di login.
  Anche gli allarmi già salvati compaiono nella lingua scelta.
- **Documentazione in inglese**: `README.en.md` e la cartella `docs/en/`.
- **Eccezione per i driver** nella licenza ([LICENSE-EXCEPTION](LICENSE-EXCEPTION)): BlueView resta GPLv3, e i driver
  autorizzati dal titolare del copyright possono essere installati insieme a BlueView con una licenza propria.
- **Regole delle catene nella pagina Zone** (firewallo, sola lettura): per ogni catena da zona a zona
  (`lan2wan`, `fw2wan`…) le regole spiegate a parole, quante volte è scattata ciascuna, le regole mai
  usate, come finisce il traffico non permesso, i blocchi delle ultime 24 ore con il motivo ("nessuna
  regola lo permette") e il NAT. Nella matrice delle catene compaiono i permessi e un ⚠ dove c'è
  qualcosa da guardare, per esempio il firewall che non riesce a usare NTP verso internet.
  Richiede la versione aggiornata dello script `blueview-zones` sul firewall (vedi `docs/INSTALL-firewallo.md`).
- **Allarme "firewall muto"**: un firewall che non manda log da 15 minuti (gravità alta) o le cui metriche
  non arrivano (media). Quando i dati tornano, l'allarme si aggiorna da solo con "ripresi alle …".
  Il tempo si cambia con `FW_SILENT_MIN` in `.env` o `silent_min` per un singolo firewall (`0` = mai).
- **Manutenzione automatica**, visibile in Panoramica:
  - il database dei paesi (DB-IP) si aggiorna da solo ogni mese;
  - copia notturna del database di BlueView (dispositivi, nomi, allarmi), 7 copie;
  - pulsante **Scarica backup** per gli admin; guida al ripristino in `docs/INSTALL-blueview.md`.
- **Fuso orario della dashboard** con `BLUEVIEW_TZ` in `.env` (default Europe/Rome) e orologio
  nell'intestazione: date e ore sono le stesse per tutti, qualunque sia il fuso del PC.

### Corretto
- Live: cliccando una riga della tabella degli host si apriva la scheda dell'IP invece del dettaglio del dispositivo.
- **Sicurezza del login**: dopo l'accesso il ritorno alla pagina di partenza accetta solo percorsi di BlueView
  (prima un indirizzo che inizia con `/\` poteva portare a un altro sito); il Live (WebSocket) rifiuta le
  connessioni aperte da pagine di altri siti, come già le modifiche.
- Globo e Attacchi non contano più come attacchi i pacchetti del firewall stesso bloccati in uscita
  (per esempio l'IP PPPoE del firewall che compariva tra gli attaccanti).
- Il firewall stesso non compare più tra i dispositivi.
- firewallo: dopo un riavvio del firewall, conteggio dei byte delle connessioni, ulogd2 e node_exporter
  ripartono correttamente (nuovi passi in `docs/INSTALL-firewallo.md`, punto 3bis).

### Interno
- Modo sviluppo (`BLUEVIEW_DEV=1`, `docker-compose.dev.yml`): flowviz gira dai file della cartella e si riavvia da solo quando cambia il codice, senza ricostruire l'immagine.
- **Token API**: un driver può leggere la configurazione con un token in sola lettura (`api_token_env` in
  `firewalls.json`, il token in `.env`). La pagina Configurazione compare solo sui firewall con credenziali
  API e mostra solo i dati che il driver fornisce.
- **Una demo per driver**: ogni driver può offrire i suoi firewall dimostrativi (dati simulati), anche più di
  uno insieme. In `firewalls.json` una voce demo indica il driver con `type`; la pagina Stato delle demo ha
  anche lo storico simulato.
- **snmp-exporter fa parte del core**: un solo servizio per tutti i driver che usano SNMP, con le configurazioni
  dei driver caricate da `drivers.d/*/snmp.yml`. Dopo l'aggiornamento: `tools/blueview drivers sync`.
- Test automatici: log, filtri, driver firewallo, allarmi, manutenzione, login OIDC, regole delle
  catene e traduzioni.
- Pagina divisa in più file (`index.html`, `app.css`, `js/live.js`, `js/app.js`).

## 0.1.0 — 14 dicembre 2026: prima versione pubblicata

- Dashboard unica per più firewall, con clienti, sedi e VPN: Panoramica, Mappa sedi e VPN, Globo, Live,
  Zone, Allarmi, Dispositivi, Traffico, Attacchi, Stato, Configurazione.
- Driver firewallo (Debian + nftables/iptables): log del kernel via rsyslog, connessioni da conntrack,
  metriche con node_exporter, zone con lo script `blueview-zones`.
- Login SSO con OpenID Connect e account locale di emergenza; ruoli admin e viewer.
- HTTPS con Caddy (CA interna o Let's Encrypt).
- Installazione rapida con soli comandi da copiare (`docs/QUICK-INSTALL.md`).
