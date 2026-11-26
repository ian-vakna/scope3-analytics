# Stappenplan: categorie 'Other' categoriseren naar EXIOBASE

**Project:** Scope 3 informatievoorziening Frisius MC
**Doel:** alle inkoopregels in de categorie 'Other' herleidbaar en herhaalbaar toewijzen aan een EXIOBASE-productcategorie, voor spend-based berekening (GHG Protocol cat. 1 en 2).
**Kernprincipe:** de **mappingtabel is de bron van waarheid**. Regels en een LLM doen alleen *voorstellen*. Wat is goedgekeurd, ligt vast in de tabel en wordt volgend jaar hergebruikt.

---

## Stap 0 – Benodigde input

| Veld | Verplicht | Toelichting |
|---|---|---|
| Omschrijving (factuur-/artikelregel) | Ja | Vrije tekst |
| Leverancier (naam + KvK/crediteurnr.) | Ja | Sterkste voorspeller van de sector |
| Bedrag excl. btw (EUR) | Ja | |
| Grootboekrekening / kostensoort | Ja | |
| Kostenplaats / afdeling | Gewenst | Bijv. lab, OK, facilitair |
| Inkoopcode / UNSPSC / GMDN | Indien aanwezig | |
| Geactiveerd (ja/nee) | Gewenst | Voor de splitsing cat. 1 / cat. 2 |
| Factuurdatum | Ja | Rapportagejaar en deflatie |

Lever de export als `.xlsx` of `.csv`. Bewaar de ruwe export ongewijzigd, met de datum in de bestandsnaam (bijv. `other_export_2025_2026-11-18.xlsx`).

---

## Stap 1 – Voorbereiden en opschonen

1. **Tekst normaliseren:** kleine letters, dubbele spaties weg, veelvoorkomende afkortingen uitschrijven (bijv. `st.` → `stuks`, `ds` → `doos`). Leg de afkortingenlijst vast in een apart tabblad.
2. **Sleutel maken:** `sleutel = genormaliseerde omschrijving + leverancier`.
3. **Ontdubbelen:** groepeer op sleutel en tel de spend op. Je classificeert unieke sleutels, niet elke factuurregel.
4. **Sorteren op spend (Pareto):** markeer de sleutels die samen 80% van de spend in 'Other' vormen. Die worden **altijd** met de hand beoordeeld.

---

## Stap 2 – Uitsluiten en afbakenen (vóór het classificeren)

Haal eerst de posten eruit die niet in cat. 1 thuishoren, of die al elders worden geteld:

| Type post | Actie |
|---|---|
| Belastingen, heffingen, boetes | Uitsluiten (geen emissie-relevante inkoop) |
| Personeelskosten, salarissen, vergoedingen | Uitsluiten |
| Afschrijvingen, interne verrekeningen, subsidies | Uitsluiten |
| Energie (gas, elektriciteit, warmte) | Naar scope 1/2 of cat. 3, niet hier |
| Reizen, hotels voor dienstreizen | Naar cat. 6 |
| Afvalverwerking | Naar cat. 5 |
| Geactiveerde goederen | Naar cat. 2 (kapitaalgoederen) |
| Transport dat apart is ingekocht | Naar cat. 4 |

Leg elke uitsluiting vast met een reden (kolom `uitsluitingsreden`). Zo voorkom je dubbeltelling en kun je het verantwoorden.

---

## Stap 3 – Vaste regels (in vaste volgorde)

Pas de regels toe in deze volgorde. De eerste regel die raakt, wint.

1. **Leverancier → EXIOBASE**
   Tabblad `map_leverancier`. Gebruik dit alleen voor leveranciers die (vrijwel) één soort product leveren.
   *Voorbeeld:* Illumina → *Chemicals nec*; cateraar → *Hotel and restaurant services*.
2. **Grootboekrekening → EXIOBASE**
   Tabblad `map_grootboek`. Gebruik dit alleen voor eenduidige kostensoorten.
3. **Trefwoordregels (regex)**
   Tabblad `map_trefwoord`, met per regel: patroon, EXIOBASE-code, prioriteit, voorbeeld en auteur.
   *Voorbeelden:*
   - `reagens|kit|buffer|assay` → *Chemicals nec*
   - `handschoen|spuit|naald|slang` → *Rubber and plastic products*
   - `licentie|saas|software|abonnement` → *Computer and related services*
   - `onderhoud|service ?contract|reparatie` → afhankelijk van het object (dienst!), controleren

Een regel die raakt krijgt `methode = leverancier | grootboek | trefwoord`.

---

## Stap 4 – Overige regels classificeren met een LLM

Voor de sleutels die na stap 3 nog niet zijn ingedeeld:

1. **Gesloten keuzelijst:** maximaal ±30 ziekenhuisrelevante EXIOBASE-producten, met CPA-code en een korte uitleg per categorie (tabblad `exiobase_lijst`). Bijvoorbeeld:
   - Chemicals nec (incl. farmaceutica, reagentia)
   - Medical, precision and optical instruments
   - Rubber and plastic products
   - Paper and paper products
   - Textiles / Wearing apparel
   - Food products nec
   - Office machinery and computers
   - Radio, television and communication equipment
   - Electrical machinery and apparatus nec
   - Machinery and equipment nec
   - Furniture; other manufactured goods nec
   - Construction work
   - Computer and related services
   - Research and development services
   - Other business services
   - Renting of machinery and equipment
   - Health and social work services
   - Hotel and restaurant services
   - Post and telecommunication services
   - Insurance / Financial intermediation services
   - Education services
2. **Input per sleutel:** omschrijving, leverancier, grootboekrekening en kostenplaats.
3. **Voorbeelden meegeven (few-shot):** 20–40 al goedgekeurde mappings uit 2025 of uit stap 3.
4. **Verplichte uitvoer (JSON/kolommen):** `exiobase_code_1`, `exiobase_code_2`, `betrouwbaarheid (0–1)`, `goed_of_dienst`, `korte_reden`.
5. **Reproduceerbaarheid:** temperature 0. Leg `model`, `modelversie`, `promptversie` en `datum` per regel vast. Bewaar de prompt als bestand (bijv. `prompt_v1.md`).
6. *(Optioneel, bij >5.000 sleutels)* Zoek eerst met een meertalig embeddingmodel de top-5 kandidaten en laat het LLM daaruit kiezen.

`methode = LLM`, `status = voorstel`.

---

## Stap 5 – Review en kwaliteitscontrole

**Altijd handmatig beoordelen:**

- de sleutels in de top-80% spend (uit stap 1);
- betrouwbaarheid < 0,7;
- sleutels waar keuze 1 en keuze 2 in sterk verschillende sectoren liggen (bijv. goederen versus diensten);
- twijfel tussen verbruiksartikel en kapitaalgoed.

**Steekproef:** neem een willekeurige steekproef van 5–10% van de overige LLM-voorstellen en noteer hoe vaak je het eens bent. Neem dat percentage op in de onzekerheidsparagraaf van het rapport.

**Veelgemaakte fouten om op te letten:**

- Onderhoud/reparatie/huur van apparatuur = **dienst**, niet het apparaat zelf.
- Een "container" kan een verbruiksartikel zijn, maar ook huur van een afvalcontainer (dienst, of cat. 5).
- Licenties en abonnementen = diensten (*Computer and related services*).
- Medische reagentia = *Chemicals nec*, niet *Medical instruments*.

Na de review: `status = goedgekeurd`, met `reviewer` en `reviewdatum` ingevuld.

---

## Stap 6 – Terugkoppelen naar de regels

Elke handmatige correctie levert iets op:

- Komt de correctie meer dan 3 keer voor bij dezelfde leverancier? → nieuwe regel in `map_leverancier`.
- Is er een herkenbaar woordpatroon? → nieuwe regel in `map_trefwoord`.
- Anders → toevoegen aan de few-shot voorbeelden.

Zo hoeft er elk jaar minder via het LLM.

---

## Stap 7 – Regio en berekening

1. **Regio per sleutel/leverancier:** neem het land van productie als dat bekend is (bijv. US voor Illumina). Anders de standaardkeuze uit de rest van de inventarisatie (NL/RoW). Leg de keuze vast in de kolom `regio` + `regio_bron`.
2. **Berekening:** spend excl. btw → deflatie naar het EXIOBASE-prijsjaar → correctie van aankoopprijs naar basisprijs → × GWP100-multiplier (kg CO₂e/EUR) voor sector × regio.
3. Gebruik **dezelfde EXIOBASE-versie, deflator en margecorrectie** als in de rest van de scope 3-berekening.

---

## Stap 8 – Vastleggen (mappingtabel)

Minimale kolommen in de tabel `mapping_other`:

| Kolom | Inhoud |
|---|---|
| sleutel | omschrijving + leverancier (genormaliseerd) |
| spend_eur | totaal in het rapportagejaar |
| ghg_categorie | 1 / 2 / uitgesloten / elders (3, 4, 5, 6) |
| exiobase_code | definitieve categorie |
| regio | landcode EXIOBASE |
| methode | leverancier / grootboek / trefwoord / LLM / handmatig |
| betrouwbaarheid | 0–1 (LLM) of 1 (regel/handmatig) |
| status | voorstel / goedgekeurd / uitgesloten |
| uitsluitingsreden | indien van toepassing |
| reviewer, reviewdatum | |
| toelichting | korte motivering |
| modelversie, promptversie | bij LLM |

**Volgend jaar:** (1) bestaande `mapping_other` toepassen op de nieuwe export → (2) regels uit stap 3 draaien → (3) alleen nieuwe sleutels door stap 4 → (4) review.

---

## Opleverchecklist

- [ ] Ruwe export gearchiveerd, met datum
- [ ] Uitsluitingen vastgelegd, met reden
- [ ] 100% van de spend heeft status *goedgekeurd* of *uitgesloten*
- [ ] Top-80% spend handmatig gecontroleerd
- [ ] Steekproefresultaat (% overeenstemming) genoteerd
- [ ] Regeltabellen, prompt en modelversie opgeslagen
- [ ] Totaal spend 'Other' vóór en na sluit aan (geen regels kwijt)
- [ ] Resultaat per EXIOBASE-categorie (spend en tCO₂e) gerapporteerd
