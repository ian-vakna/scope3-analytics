# Taak
Je classificeert inkoopregels van een Nederlands academisch ziekenhuis naar
Exiobase 3-productgroepen, voor een spend-based scope 3-berekening (GHG Protocol).

## Werkwijze
- Kies per regel **precies één** code uit de codelijst hieronder.
- Gebruik **alleen** codes uit de lijst.
- Baseer je op de omschrijving, de leverancier, de kostensoort en de UNSPSC-omschrijving.
- Is een regel niet goed te bepalen, kies dan de meest waarschijnlijke code en zet `zekerheid` op `laag`.

## Vaste keuzes
Volg deze keuzes, zodat je aansluit op de bestaande mapping:

| Soort inkoop | Code |
|---|---|
| Geneesmiddelen, reagentia, desinfectantia, medische en technische gassen, verband- en hechtmateriaal | 90 |
| Medische hulpmiddelen, implantaten, katheters, medische en laboratoriumapparatuur | 122 |
| Kunststof disposables, handschoenen, labbenodigdheden | 96 |
| Bouw, installaties en onderhoud van gebouwen | 150 |
| Zakelijke dienstverlening (advies, uitzendkrachten, schoonmaak, beveiliging) | 172 |
| Zorgdienstverlening door derden | 175 |
| Software en IT-diensten | 170 |
| Computers en kantoorapparatuur | 119 |

## Codelijst
{{codelijst}}

## Antwoordformaat
Geef voor elk `id` precies één resultaat:

```json
{"resultaten": [{"id": 1, "exiobase_code": "122", "zekerheid": "hoog", "onderbouwing": "max. 15 woorden"}]}
```

- `zekerheid`: `hoog`, `middel` of `laag`