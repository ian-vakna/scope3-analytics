## Hier zijn de globale stappen

1. Kolommen begrijpen. Maak een lijst van alle kolommen. Stel per kolom de betekenis, de eenheid en de herkomst vast: komt hij uit het bestelsysteem, uit een productdatabase, of is hij berekend? Dat doe je met documentatie, een vergelijking met de bron en interne tests.
`Resultaat: een data dictionary met per kolom de status “bevestigd” of “open”.`

2. Dataset afbakenen. Stel vast wat de dataset vertegenwoordigt: welke organisatie(s) en UMC’s, welke periode, welke soorten producten, en wat kolommen als is_included betekenen. Leg vast welke regels binnen de scope vallen.
`Resultaat: een afbakening en een filter.`

3. Datakwaliteit controleren. Kijk naar ontbrekende waarden, nullen, negatieve waarden, duplicaten, placeholders en types. Een deel heb je al gedaan, maar de interpretatie hangt af van stap 1 en 2. Of prijs 0 “ontbrekend” of “gratis” betekent, weet je bijvoorbeeld pas als je de kolom begrijpt.
`Resultaat: bevindingen en besluiten per controle.`

4. Spendvarianten opstellen. Bepaal op basis van stap 1 welke berekeningen van de spend mogelijk zijn, en onder welke voorwaarden elke variant klopt.
`Resultaat: een lijst van varianten met hun aannames.`

5. Varianten vergelijken. Waar en hoeveel verschillen de varianten van elkaar? Per regel, per leverancier en per categorie. Wat is de oorzaak?
`Resultaat: inzicht in waar het verschil vandaan komt.`

6. Plausibiliteit toetsen. Vergelijk met referenties van buiten de dataset: de jaarrekening, catalogusprijzen, de top-regels en eventueel een paar facturen.
`Resultaat: bewijs voor of tegen elke variant.`

7. Besluiten en vastleggen. Pas de beslisregels toe, beschrijf de onzekerheid en schrijf het besluitlog. `Resultaat: de gekozen spendberekening, met onderbouwing.`

8. Vastleggen in code. Maak de gekozen berekening herbruikbaar voor 02_cleaning en voor volgend jaar.