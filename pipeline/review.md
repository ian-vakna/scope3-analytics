# Review notebooks → pipeline (10 december 2026)

Bekeken: `01_kolommen`, `02_afbakenen`, `03_cleaning`, `04_classificatie`.
Doel: vaststellen wat elke stap doet, waar de logica fout of fragiel is, en wat naar koppeltabellen of config moet.

## Afspraken en besluiten (10-12)
- De opvolger draait alles in de terminal (`python run.py --config config.json`). Er zit geen notebook in de pipeline.
- LLM-stappen zijn eenmalig. De pipeline leest alleen de bevroren koppeltabellen.
- Elke koppeltabel krijgt dezelfde herkomstkolommen (zie §4).
- **Volgorde voor de GHG-categorie:** uitzondering → regel-label → kostensoort. Elke kostensoort heeft een label, dus een leverancier op de vierde plek zou nooit aan de beurt komen. Daarom bepaalt de leverancier de categorie niet (H4). Voorbeeld: Siemens levert zowel cat. 1 als cat. 2; dat onderscheid komt uit de kostensoort.
- **Methode:** de methode komt van dezelfde bron als de categorie. Een regel-label krijgt de standaardmethode uit `categorie_naar_methode.csv` (H3). Regel-labels in cat. 6/7 zijn spend-based: personenvervoer op facturen zit niet in WPM (zoals besluit B10c). Cat. 9 is hier niet van toepassing, want patiënten zijn geen verkocht product. Uitsluiten is ook geen optie: betaald personenvervoer telt mee.
- **Volgorde voor de Exiobase-code (definitief):** leverancier → regel-label afbakening → regel-label classificatie (`llm_mapping`) → kostensoort → UNSPSC.
  - Een eerste versie zette UNSPSC vóór kostensoort. Daardoor ging € 62 mln van eenduidige kostensoorten naar grove UNSPSC-segmenten, bijvoorbeeld software (170) naar hardware (119). Dat is teruggedraaid.
  - Uitgangspunt: een kostensoort *met* code in `kostensoort_mapping.csv` is als eenduidig beoordeeld. UNSPSC verfijnt alleen kostensoorten zonder code.
  - Effect ten opzichte van de notebook: € 11,8 mln (1,2% van het absolute bedrag binnen scope 3) gaat van UNSPSC naar regel-labels. Dat is vooral 122 (instrumenten) → 96 (kunststof), dus de bekende vraag over labdisposables.
- **Regels zonder Exiobase-code:** in 2025 zijn er 0 binnen scope 3. Beleid voor volgende jaren (voorstel): geen terugvalcode, maar de uitstoot naar rato opschalen en de dekking rapporteren.

## Voortgang pipeline
| Stap | Module | Vergeleken met notebook |
|---|---|---|
| 1 | `inlezen.py` | 0 verschillen (bedrag, codes). `Kost.soort` en `Leveranciersnr` zonder voorloopnullen. Tekst in `Leveranciersnr` (47.055 regels, € 11.629 netto, o.a. "Corr boeking A/B") gaat naar `leveranciersnr_tekst`. |
| 2 | `opschonen.py` | 0 verschillen in bedrag, correcties en `alleen_hoeveelheid`. `storno_paar`: hetzelfde aantal (14.568); 554 regels anders gekozen door de vaste sortering. |
| 3 | `afbakenen.py` | `ghg_categorie_def`: 0 verschillen. `spend_meetellen`: 168 regels / € 20.504 anders (H3, bedoeld). `llm_labels_spend.csv` is omgezet naar `regel_labels.csv`. |
| 4 | `classificeren.py` | 100% van scope 3 heeft een code. Bron: kostensoort 90%, UNSPSC 5%, regel-labels 4%, leverancier < 1%. Verschil € 11,8 mln (zie besluit). |
| 5 | `leveranciers.py` | in aanbouw |

---

## 1. Wat elke notebook in de pipeline doet

| Notebook | Pipeline-logica (blijft) | Eenmalig / EDA (niet in pipeline) |
|---|---|---|
| 01_kolommen | inlezen versleutelde Excel, kolomnamen opschonen | profiel, documentsoorten, controles 1–5, lab-overlap |
| 02_afbakenen | `kostensoort_naar_categorie.csv` koppelen; `uitzonderingen_regel.csv` (op kostensoort + leveranciersnaam); `llm_labels_spend.csv` (kostensoort + lev_sleutel + omschrijving_norm); `leverancier_mapping.csv`; vlag `alleen_hoeveelheid`; `spend_meetellen` | stap 1-overzicht, LLM-run, maskeren, beoordelingsbestanden, keuzelijst |
| 03_cleaning | types, `bron_rij`, persoonsgegevens weg, `correcties_bedrag.csv`, vlaggen `storno_paar` en `netto_negatief`, `leverancier_master` (met `leverancier_master_uitzonderingen.csv`) | zoeken naar uitschieters en invoerfouten (Eylea, Zykadia, koolzuur) |
| 04_classificatie | `kostensoort_mapping.csv`, `unspsc_mapping.csv` (hiërarchisch), `llm_mapping.csv`, `exiobase_code_def` + `bron_exiobase` | sjablonen voor de mappings maken, LLM-run, controlebestand |

---

## 2. Bevindingen in de logica

### Hoog: beïnvloedt de uitkomst

**H1. UNSPSC-terugval wordt geblokkeerd door lege regels in de mapping** — *opgelost in `classificeren.py`*
Regels zonder code worden weggelaten voordat de lookup wordt gebouwd. In de data van 2025 zie je geen effect, omdat de LLM-mapping het restant al afdekte.

**H2. Volgorde van de Exiobase-bronnen** — *besloten, zie boven*

**H3. `methode` en `spend_meetellen` volgen het LLM-label niet** — *opgelost in `afbakenen.py`*

**H4. De categorie uit `leverancier_mapping` wordt nergens gebruikt** — *besloten: de leverancier bepaalt alleen de Exiobase-code*

**H5. De aansluitcontrole controleert niets** — *opgelost: elke module controleert het aantal regels en het bronbedrag; `inlezen.py` toetst tegen de config*

**H6. Tweede LLM-run (afbakening): er zijn meer kolommen verstuurd dan afgesproken** (02, cel 141) — *open*
De tweede run stuurde porties uit `llm_input`, inclusief `netto` (bedragen) en `omschrijving_norm` (niet gemaskeerd). Dat gaat in tegen de eigen vertrouwelijkheidstabel.
*Actie:* nagaan of de cel zo gedraaid is. Zo ja, vastleggen in het besluitlog. Voor toekomstige runs: alleen een expliciete kolomlijst versturen.

### Middel: fragiel of niet herhaalbaar
- M1. 04 werkt niet van boven naar beneden — *vervalt in script*
- M2. `bron_rij` wordt pas na de merges gezet — *opgelost (bij inlezen)*
- M3. Persoonsgegevens gaan pas in 03 weg — *opgelost (bij inlezen)*
- M4. Datatypes van de codes — *opgelost: alles als tekst bij inlezen; koppeltabellen met `dtype=str`, `keep_default_na=False`*
- M5. `"NAN"` als sleutel — *opgelost: leeg = `''`; `regel_labels.csv` eenmalig omgezet*
- M6. Afbakening vóór opschoning — *opgelost (nieuwe volgorde)*
- M7. Roche-voorwaarde — *opgelost: `controle_vaste_codes` in config*
- M8. `selectie_kolom` — *het script stopt als een andere kolom dan `Lev naam` wordt gebruikt*
- M9. `ghg_categorie_def` als tekst — *opgelost*
- M10. Controle op regels zonder leverancier — *volgt in `leveranciers.py`*

### Laag
- 01, controle 3: de titel zegt "WE en WL", maar de code test WE ↔ ML.
- 03: de correctiecel staat er twee keer in; de tweede versie is overgenomen.

---

## 3. Wat naar config en wat naar koppeltabellen

**config.json:** het jaar, paden, wachtwoordvariabele, CSV-instellingen, controlewaarden, kolommen, categorieën buiten scope, volgorde van de Exiobase-bronnen, vaste codes ter controle.

**Koppeltabellen:**
- `afbakening/`: `kostensoort_naar_categorie.csv`, `uitzonderingen_regel.csv`, `regel_labels.csv`, `categorie_naar_methode.csv`
- `opschoning/`: `correcties_bedrag.csv`, `leverancier_master_uitzonderingen.csv`
- `classificatie/`: `leverancier_mapping.csv`, `llm_mapping.csv`, `unspsc_mapping.csv`, `kostensoort_mapping.csv`
- `referentie/`: `exiobase_categorieen.csv`

**In de code, als benoemde regel:** `alleen_hoeveelheid` (B13), storno-paren, `netto_negatief`.

**Eenmalig (`eenmalig/`):** `maak_regel_labels.py`, `vergelijk_*.py`, de LLM-runs, sjablonen, EDA.

---

## 4. Standaard herkomstkolommen voor elke koppeltabel

| Kolom | Waarden |
|---|---|
| `methode_koppeling` | handmatig · regel · unspsc-hiërarchie · llm · llm, beoordeeld · terugval |
| `onderbouwing` | vrije tekst |
| `zekerheid` | zeker · aannemelijk · nader bekijken |
| `bron` | bijv. steekproef, besluit B3, modelnaam + promptversie |
| `datum` | jjjj-mm-dd |
| `beoordeeld_door` | initialen, of leeg |

Toegepast in `categorie_naar_methode.csv` en `regel_labels.csv`. De overige tabellen volgen nog.

---

## 5. Structuur

```
config.json
run.py
pipeline/
  inlezen.py  opschonen.py  afbakenen.py  classificeren.py  leveranciers.py
koppeltabellen/{afbakening,opschoning,classificatie,referentie}/
eenmalig/
output/   01_ingelezen … 05_leveranciers.parquet
```