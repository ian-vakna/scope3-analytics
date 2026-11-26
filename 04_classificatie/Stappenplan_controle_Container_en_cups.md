# Stappenplan: controle categorie 'Container en cups'

**Project:** Scope 3 informatievoorziening Frisius MC
**Doel:** vaststellen wat er **daadwerkelijk** onder de categorie 'Container en cups' valt. Daarmee kunnen we bepalen of de huidige EXIOBASE-toewijzing klopt, of de categorie gesplitst moet worden, en of (een deel) activity-based kan worden berekend.
**Aanleiding:** "container" en "cup" zijn breed. De categorie kan bestaan uit lab- en patiëntverbruiksartikelen (plastic), cateringbekers (papier/plastic) en zelfs huur of ledigen van afvalcontainers (dienst/afval). Die hebben heel verschillende emissiefactoren en GHG-categorieën.

---

## Stap 1 – Data ophalen

Haal alle regels uit de categorie op, met:

- omschrijving, artikelnummer, leverancier
- bedrag excl. btw, **aantal en eenheid** (stuks/doos/verpakkingseenheid)
- grootboekrekening, kostenplaats/afdeling
- de huidige EXIOBASE-toewijzing en emissie (uit de 2025-berekening)

Controleer of het **totaal** aansluit op het bedrag in de 2025-inventarisatie. Noteer eventuele verschillen.

---

## Stap 2 – Eerste profiel (snelle scan)

Maak drie draaitabellen op spend:

1. **per leverancier** (top-20)
2. **per grootboekrekening**
3. **per kostenplaats/afdeling** (lab, OK, verpleegafdeling, facilitair/catering, logistiek)

Kijk daarna naar de top-50 omschrijvingen op spend. Dit geeft meestal al in een uur zicht op de belangrijkste subgroepen.

---

## Stap 3 – Subgroepen indelen

Deel elke regel in bij één van de subgroepen hieronder (trefwoorden als hulp, daarna handmatig controleren):

| # | Subgroep | Voorbeelden / trefwoorden | Verwachte GHG-cat. | Verwachte EXIOBASE |
|---|---|---|---|---|
| A | Lab-containers en buizen | monsterbuis, urinecontainer, potje, falcon, cryo, petrischaal | 1 | Rubber and plastic products |
| B | Patiëntzorg-cups en bakjes | medicijnbekertje, sputumpot, nierbekken, braakschaal | 1 | Rubber and plastic products / Paper products (afh. van materiaal) |
| C | Naaldcontainers / specifieke afvalcontainers (product) | naaldenbeker, sharps, ziekenhuisafvalvat (SZA/SMH-vat) | 1 | Rubber and plastic products |
| D | Catering en drinkbekers | koffiebeker, drinkbeker, soepkom, deksel | 1 | Paper and paper products / Rubber and plastic products |
| E | Opslag en logistiek | opbergbak, transportbox, krat, rolcontainer | 1 of 2 (bij activering) | Rubber and plastic products / Fabricated metal products / Furniture |
| F | **Diensten rond containers** | huur afvalcontainer, ledigen, wisselen, zeecontainer huur | **5 (afval) of 1 (dienst)** | Sewage/refuse services, Renting services, niet als product |
| G | Overig / onduidelijk | | n.t.b. | n.t.b. |

**Leg per regel vast:** subgroep, materiaal (PP/PS/PET/papier/karton/metaal/onbekend), steriel ja/nee, en of het een product of een dienst is.

---

## Stap 4 – Toetsvragen per subgroep

1. **Dienst of product?** Staat er huur, ledigen, wissel, service of contract in de omschrijving? Dan hoort het niet als plastic product in cat. 1. Controleer ook of het **al in cat. 5 (afval)** zit via leveranciersdata. Zo ja, dan is het dubbeltelling.
2. **Kapitaalgoed?** Zijn rolcontainers, kasten of grote bakken geactiveerd (bijv. > €450)? Dan horen ze in cat. 2.
3. **Materiaal:** papier versus plastic verandert de EXIOBASE-sector en de factor.
4. **Hoort het in een andere categorie?** Bijv. lab-containers die onder *medische disposables* (ZINN/AOC) vallen, of cups die al in catering zitten. Dan is het dubbeltelling of een inconsistente indeling.
5. **Ontbreekt er iets?** Zoek in andere categorieën (bijv. 'Other', 'Disposables') op dezelfde trefwoorden. Zijn containers/cups elders ingedeeld, noteer dat dan voor een consistente afbakening.

---

## Stap 5 – Mogelijkheid activity-based beoordelen

Per subgroep A–E:

- Zijn **aantallen** beschikbaar (stuks/verpakkingseenheden)?
- Is het **gewicht per stuk** bekend of te achterhalen (productspecificatie leverancier, of meten/schatten)?
- Is er een geschikte factor: **ZINN-database/AOC**, een LCA-studie (NFU disposables-rapport), of een materiaalfactor (kg CO₂e/kg PP, PS, papier)?

Ja op alle drie → kandidaat voor activity-based: `aantal × gewicht × materiaalfactor`, zoals in onderdeel 3 van het addendum 2025. Zo niet, dan spend-based met de gecorrigeerde EXIOBASE-sector.

---

## Stap 6 – Vergelijking huidige versus gecorrigeerde berekening

Maak per subgroep een overzicht:

| Subgroep | Spend (EUR) | % van categorie | Huidige EXIOBASE | Huidige tCO₂e | Voorgestelde cat./EXIOBASE/methode | Nieuwe tCO₂e | Verschil |
|---|---|---|---|---|---|---|---|

Dit maakt zichtbaar hoeveel de herindeling uitmaakt en of het de moeite waard is om verder te verfijnen.

---

## Stap 7 – Conclusie en vastleggen

1. **Besluit per subgroep:** houden, herindelen (andere EXIOBASE-sector), verplaatsen (cat. 2 / cat. 5 / andere productgroep) of overstappen op activity-based.
2. **Mappingtabel bijwerken:** leg per leverancier/omschrijving de subgroep, de EXIOBASE-code, de methode, de reviewer en de datum vast (zelfde structuur als `mapping_other`).
3. **Trefwoordregels toevoegen** voor de subgroepen, zodat het volgend jaar automatisch gaat.
4. **Documenteren** in het methodedocument: wat er onder de categorie valt, welke correcties zijn gedaan en waarom.
5. **Vragen voor inkoop/afdelingen** noteren, bijv. "zijn rolcontainers geactiveerd?" of "levert de afvalverwerker de containerhuur apart aan?".

---

## Opleverchecklist

- [ ] Totaal spend sluit aan op de 2025-inventarisatie
- [ ] 100% van de spend ingedeeld in subgroep A–G (G < 5% van de spend)
- [ ] Diensten (F) gescheiden van producten, en gecontroleerd op dubbeltelling met cat. 5
- [ ] Kapitaalgoederen gecontroleerd en zo nodig naar cat. 2
- [ ] Materiaal vastgelegd voor de top-80% spend
- [ ] Per subgroep besluit: spend-based (sector) of activity-based (aantallen + factor)
- [ ] Vergelijkingstabel huidig versus gecorrigeerd opgesteld
- [ ] Mappingtabel en trefwoordregels bijgewerkt
