## 18-11-26

Stap 1 - kolommen begrijpen
1. Komen `verpakking_besteld` en `prijs_per_verpakking` rechtstreeks uit het bestelsysteem?
2. Is deze prijs incl. of excl. btw?
3. Hoe zijn `stuks_per_verpakking_final` (`imputed_1`, `imputation`), `stuks_totaal` en `prijs_per_stuk` afgeleid?
4. Waarom is de prijs bij 18,9% van de regels 0?
5. De milieu-impact is dit in kg CO2-equivalent? Er zijn drie kolommen voor milieu-impact, wat is het verschil?
6. We hebben een datadictionary opgemaakt op basis van een hele hoop aannames en onderzoekende data analyse, kunnen jullie dit valideren?

Stap 2 - afbakenen dataset
1. 1. Over welke periode gaan de regels (begin- en einddatum)? Kan er een datumkolom bij? De titel refereert naar 2024. Is deze data van het kalenderjaar 2024 of 2025?
2. Is een regel een bestelling, een levering of een factuur?
3. Op welk criterium is de extractie gemaakt (afdeling/kostenplaats, leverancier, grootboekrekening, productgroep)?
4. Wat betekent `is_included`, en waarom zit *Other* in de dataset?

**Vragen voor het ziekenhuis (inkoop/financiën):**

5. Welke andere inkoopdata is gebruikt voor de scope 3-berekening van 2025, en overlapt die met deze dataset?


**activa-register**
>Waarom we dit vragen: voor scope 3 telt een aankoop als kapitaalgoed als hij geactiveerd is. Daarom willen we kapitaalgoederen uit het activaregister halen en ze uitsluiten uit de inkoopdata, zodat niets dubbel wordt geteld.

- Activeringsgrens: vanaf welk bedrag per stuk (excl. btw) wordt een aankoop geactiveerd?
- Uitzonderingen: wijkt die grens af voor bepaalde soorten aankopen, zoals laboratoriumapparatuur, IT, of sets die samen boven de grens komen?
- Export 2025: kunnen we een lijst krijgen van alle activa die in 2025 zijn aangeschaft? Alleen de nieuwe aanschaffingen, geen afschrijvingen.
- Kolommen in die export: kunnen per actief deze gegevens erin? Omschrijving, leverancier, aanschafbedrag excl. btw, activeringsdatum, activacategorie, kostenplaats/afdeling en (indien beschikbaar) inkoop- of ordernummer.
- Herkenbaar in inkoop: kun je in het bestelsysteem of de crediteurenadministratie zien dat een aankoop geactiveerd is? Bijvoorbeeld aan een investeringsnummer, een aparte grootboekrekening of een ordernummer. Zo ja, waaraan?
- Lease en huur: worden geleasede of gehuurde apparaten geactiveerd?
- Contactpersoon en termijn: wie kan de export leveren, en kan dat vóór [datum]?

Stap 3 - valideren spend
- Wat is de spend voor lab-disposables geweest? Dan kunnen we onze spend-berekening valideren.

