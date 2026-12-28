# Eccezione per i driver di BlueView: traduzione italiana

*Traduzione di cortesia. Il testo valido è quello inglese nel file [LICENSE-EXCEPTION](LICENSE-EXCEPTION).*

**Versione 1.0** — Copyright (C) 2026 Matteo Fioriti

Questo è un permesso aggiuntivo ai sensi della sezione 7 della GNU General Public License, versione 3
("GPLv3"). Si applica a BlueView, distribuito con la GPLv3 (vedi il file LICENSE), ed è concesso dal
titolare del copyright di BlueView.

## 0. Definizioni

**"BlueView"**: l'opera distribuita con la GPLv3 dal titolare del copyright indicato sopra, comprese le
versioni successive che riportano questa eccezione.

**"Interfaccia dei driver"**: i modi con cui BlueView carica e usa il supporto a un tipo di firewall: i
moduli Python forniti da un driver, ovunque BlueView li carichi; le funzioni, classi, costanti e dati dei
moduli Python di BlueView che tali moduli usano per nome; i file di configurazione di Vector per i driver;
i file di lingua dei driver; e i file di configurazione aggiuntivi di Docker Compose, Prometheus e degli
exporter forniti da un driver.

**"Driver"**: un'opera che aggiunge a BlueView il supporto a uno o più tipi di firewall, che interagisce
con BlueView solo tramite l'interfaccia dei driver, e che non contiene parti di BlueView oltre ai nomi,
alle strutture dati e alle convenzioni di chiamata necessari per usare l'interfaccia dei driver.

**"Driver autorizzato"**: un driver il cui titolare del copyright è il titolare del copyright di BlueView,
oppure che il titolare del copyright di BlueView ha autorizzato per iscritto a valersi di questa eccezione.

## 1. Permesso aggiuntivo

È consentito combinare BlueView con uno o più driver autorizzati e distribuire la combinazione risultante,
senza che i driver autorizzati diventino soggetti alla GPLv3, a condizione che:

- a) BlueView stesso, e ogni sua modifica, restino sotto la GPLv3 (con o senza questa eccezione) e che per
  essi si rispetti la GPLv3;
- b) ogni driver autorizzato sia distribuito alle condizioni stabilite dal suo titolare del copyright.

## 2. Cosa questa eccezione non fa

Questa eccezione non cambia la licenza di BlueView: ogni opera basata su BlueView diversa da un driver
autorizzato resta soggetta alla GPLv3. Non concede alcun permesso ai driver che non sono driver autorizzati.

## 3. Rimozione dell'eccezione

Come consentito dalla sezione 7 della GPLv3, chi modifica BlueView può estendere questa eccezione alla
propria versione, ma non è obbligato a farlo. Se non vuole farlo, deve cancellare questa dichiarazione di
eccezione dalla propria versione.
