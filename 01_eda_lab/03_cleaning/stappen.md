# Stap 3 – Cleaning: spend

**Doel:** uitschieters en datagaten in de spend vinden, nagaan of ze kloppen, en dat voorleggen aan de opdrachtgever. Pas daarna wordt er gecorrigeerd.

**Spelregels**
- Het bronbestand blijft ongewijzigd. Correcties volgen later via een correctietabel (stap 3c/3d).
- Spend per regel = `prijs_per_verpakking` (regeltotaal, zie spendnotitie).
- Unieke sleutel per regel: `bron_id` (= `Unnamed: 0`).

## 3a. Signalen per regel

Elke regel wordt getoetst op vijf signalen. Een regel kan meerdere signalen hebben.

| Signaal | Betekenis | Waarom |
|---|---|---|
| **S1** top-spend | de 25 duurste regels | hier maakt een fout het meeste verschil |
| **S2** afwijkend van artikel | prijs per eenheid > 10× hoger of lager dan de mediaan van hetzelfde artikel (min. 3 regels) | wijst op een invoer- of eenheidsfout |
| **S3** afwijkend in soort product | prijs per eenheid extreem binnen het `soort_product` (robuuste z-score > 4 op log-prijs) | vangt fouten bij artikelen die maar één keer voorkomen |
| **S4** extreem aantal | meer dan 10.000 besteleenheden op één regel | wijst op een fout in het aantal |
| **S5** prijs € 0 | geen bedrag op de regel | datagat: gratis of ontbrekend? |

Per regel wordt ook een **geschatte spend** berekend (mediaan prijs per eenheid van het artikel × aantal), om te vergelijken met een normaal bedrag.

**Uitkomst:** overzicht van het aantal regels en de spend per signaal, en de top-10 regels op spend.

## 3b. Uitschieterslijst voor de opdrachtgever

Alle regels met S1–S4 gaan in één Excelbestand (`03_output/03_uitschieters_voor_opdrachtgever.xlsx`), gesorteerd op spend. Per regel vullen we in:

- **hypothese:** wat is er waarschijnlijk misgegaan (bijv. verkeerde komma, artikelnummer in het prijsveld);
- **verwachte prijs per eenheid**, met **bron** (catalogus, webshop, factuur);
- **vraag aan de opdrachtgever.**

De opdrachtgever vult aan: antwoord, besluit en eventueel het juiste bedrag.

S5 (prijs € 0) gaat als één algemene vraag mee: is € 0 gratis (monsters, contract) of ontbreekt de prijs?

**Aandachtspunten**
- *Sonicatie container 1.1l steri* (Beldico): € 80,3 mln voor één regel. Fysiek onmogelijk; factuur of orderbevestiging opvragen.
- *Gedroogde buizen flowcytometrie* (Beckman): ± € 105k per verpakking. Controleren.

**Vervolg (later uit te werken)**