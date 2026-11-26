# Methode: spend-based scope 3-emissies van inkoop met EXIOBASE

*UMCG, berekening van scope 3-emissies uit inkoopdata*

## 1. Doel en afbakening

Dit document beschrijft hoe we de broeikasgasemissies van de inkoop van het UMCG schatten op basis van **inkoopbedragen** (de *spend-based* methode). We gebruiken daarvoor de milieu-uitgebreide input-outputdatabase **EXIOBASE 3** en het Python-pakket **pymrio**.

De methode dekt vooral de volgende categorieën van het GHG Protocol:

- **Categorie 1**: ingekochte goederen en diensten
- **Categorie 2**: kapitaalgoederen
- **Categorie 4 en 6**: upstream transport en zakenreizen, voor zover die als inkoop in de boekhouding staan

Energie (categorie 3), afval (categorie 5) en woon-werkverkeer (categorie 7) worden apart berekend en vallen buiten deze methode. Voor afval gebruiken we de gegevens van de afvalverwerker (hoeveelheden per afvalstroom en verwerkingswijze) in plaats van inkoopbedragen.

## 2. De methode in het kort

### 2.1 Input-outputanalyse

EXIOBASE beschrijft de wereldeconomie als een tabel van leveringen tussen 49 regio's en 200 productgroepen, met per productgroep de directe uitstoot. Met input-outputanalyse tellen we alle stappen in de toeleveringsketen bij elkaar op. Wie €1 aan plastic koopt, veroorzaakt ook uitstoot bij de olieproducent, de elektriciteitscentrale, de transporteur, enzovoort.

| Symbool | Betekenis | Eenheid |
|---|---|---|
| `Z` | Leveringen tussen (regio, product) | M.EUR |
| `x` | Totale productie per (regio, product) | M.EUR |
| `A = Z / x` | Benodigde input per € output | – |
| `L = (I − A)⁻¹` | Leontief-inverse: totale ketenproductie per € vraag | – |
| `S` | Directe uitstoot per € output | kg / M.EUR |
| `M = S · L` | **Ketenuitstoot per € (cradle-to-gate)** | kg / M.EUR |

### 2.2 Weging naar herkomst

Een product dat het UMCG koopt, komt deels uit Nederland en deels uit het buitenland. De emissiefactor per product weegt daarom de factoren per land naar de **inkoopmix van de Nederlandse zorgsector**, dat is de kolom *Health and social work services (85)* van NL in `Z`:

```
EF(product) = Σ_regio  M(regio, product) × aandeel_regio(product)
```

Het resultaat is een factor in **kg CO2e per euro (basisprijzen, prijsniveau van het EXIOBASE-jaar)**.

### 2.3 Berekening per inkoopregel

```
spend_gecorrigeerd = spend / (1 + btw) / inflatiefactor
uitstoot [kg CO2e] = spend_gecorrigeerd × EF(product)
```

## 3. Benodigdheden

**Software**

```bash
pip install pymrio openpyxl
```

**Data**

- EXIOBASE 3, **pxp-variant** (product × product), bijvoorbeeld `IOT_2022_pxp.zip`. Te downloaden via Zenodo (zie de bronnen). De pxp-variant is nodig omdat inkoop over producten gaat. Met `len(exio.get_sectors())` kun je het controleren: 200 betekent producten, 163 betekent bedrijfstakken.
- Inkoopexport van één boekjaar, met ten minste een **inkoopcategorie** en een **bedrag** per regel.
- CBS-prijsindex voor de inflatiecorrectie (StatLine).
- Voor afval (apart berekend): rapportage van de afvalverwerker met hoeveelheden per afvalstroom en verwerkingswijze.

## 4. Stappenplan

### Stap 1: Emissiefactoren bepalen (eenmalig per EXIOBASE-versie)

Draai `factors.py` (bijlage A). Het script:

1. laadt EXIOBASE en berekent `M`;
2. zoekt automatisch de broeikasgasrijen. Het gebruikt een GWP100-totaal als dat beschikbaar is, en telt anders CO2, CH4 en N2O op met IPCC AR6 GWP100 (1 / 29,8 / 273), zonder biogeen CO2;
3. schrijft `EF_zorg_NL.xlsx` met per product de factoren `EF_mix_zorg_NL` (gebruiken), `EF_mix_NL_totaal` en `EF_alleen_NL`.

> Laat `BTW = 0` en `INFLATIE_FACTOR = 1` in dit script staan. De correcties gebeuren in stap 4, zodat ze niet dubbel worden toegepast.

### Stap 2: Inkoopdata voorbereiden

- Exporteer de inkoop van het boekjaar.
- Ga na of de bedragen **inclusief of exclusief btw** zijn. Het UMCG kan btw meestal niet terugvorderen, dus vaak zijn ze inclusief.

### Stap 3: Categoriseren (mapping)

Draai `prod_cat.py` (bijlage B). Dat levert:

- `exiobase_categorieen.csv`: alle 200 producten, met het inkoopaandeel van de NL-zorg (handig om te prioriteren)
- `mapping_template.csv`: het sjabloon om in te vullen

Vul per inkoopcategorie in:

| Kolom | Inhoud |
|---|---|
| `inkoopcategorie` | Exact zoals in de inkoopexport |
| `exiobase_product` | Exacte naam uit `exiobase_categorieen.csv`, leeg als niet van toepassing |
| `scope3_categorie` | `1`, `2`, `3`, `4`, `5`, `6`, `7`, `8` of `uitsluiten` |
| `btw` *(optioneel)* | Afwijkend btw-tarief, bijvoorbeeld `0.09` |
| `opmerking` | Onderbouwing en twijfelgevallen |

**Uitsluiten** (geen inkoop): salarissen en sociale lasten, belastingen en heffingen, rente, afschrijvingen, interne verrekeningen en subsidies.

**Apart berekenen** (scope 3-categorie invullen, `exiobase_product` leeg laten):

| Uitgave | Reden |
|---|---|
| Elektriciteit, stadswarmte, stoom | De opwekking is scope 2. De EXIOBASE-factor zou die dubbel tellen. Gebruik een well-to-tank-factor voor categorie 3. |
| Aardgas, brandstoffen | De verbranding is scope 1. Reken categorie 3 bij voorkeur met specifieke WTT-factoren. |
| Afvalverwerking (categorie 5) | Wordt direct berekend met de gegevens van de afvalverwerker. Rekenen op basis van gewicht en verwerkingswijze is nauwkeuriger dan spend-based. |
| Woon-werkverkeer | Niet uit de inkoop af te leiden. |

**Indicatieve koppeling voor zorginkoop:**

| Inkoop | EXIOBASE-product (indicatief) | Scope 3 |
|---|---|---|
| Geneesmiddelen | Chemicals nec | 1 |
| Medische hulpmiddelen en instrumenten | Medical, precision and optical instruments… | 1 (2 als geactiveerd) |
| Disposables, handschoenen, verpakking | Rubber and plastic products | 1 |
| Voeding | Food products (diverse) | 1 |
| ICT-hardware | Office machinery and computers | 1 of 2 |
| Bouw en verbouw | Construction work | 2 |
| Zakelijke vluchten | Air transport services | 6 |

Investeringen (op de balans) horen bij **categorie 2** en worden in het jaar van aanschaf volledig meegeteld. Exploitatiekosten horen bij **categorie 1**.

### Stap 4 en 5: Corrigeren, vermenigvuldigen en optellen

Draai `bereken_inkoop_co2.py` (bijlage C) met de inkoopexport, de ingevulde mapping en `EF_zorg_NL.xlsx`. Stel in:

- `BTW`: het btw-percentage in de bedragen (`0` als exclusief)
- `INFLATIE_FACTOR`: prijsindex van het inkoopjaar gedeeld door die van het EXIOBASE-jaar

De uitvoer `CO2_inkoop_<jaar>.xlsx` bevat:

| Tabblad | Inhoud |
|---|---|
| Samenvatting | Bedrag en tCO2e per status: berekend, uitgesloten, apart berekenen, niet gemapt |
| Per_scope3 | Uitstoot per scope 3-categorie |
| Per_product | Uitstoot per EXIOBASE-product (de hotspots) |
| Niet_gemapt | Inkoopcategorieën die nog in de mapping ontbreken |
| Per_regel | Alle regels met factor en uitstoot |
| Aannames | Gebruikte instellingen |

### Stap 6: Controleren

- **Dekking**: het aandeel "niet gemapt" moet klein zijn, streef naar minder dan 10% van het bedrag.
- **Hotspots**: controleer de mapping van de tien grootste posten in *Per_product* extra.
- **Plausibiliteit**: vergelijk met studies naar de klimaatimpact van de Nederlandse zorg, zoals die van het RIVM.

### Stap 7: Documenteren en verbeteren

- Leg vast: EXIOBASE-versie en -jaar, de pxp-variant, de gebruikte GHG-rij of GWP-waarden, de btw- en inflatiecorrectie en de mapping.
- Vervang de spend-based aanpak voor de grootste posten geleidelijk door leveranciersspecifieke data of door factoren op basis van gewicht en hoeveelheid.

## 5. Aannames en beperkingen

- **Gemiddelden per productgroep.** Een duurzame en een gewone leverancier krijgen dezelfde factor. De methode laat dus geen verbetering zien door leverancierskeuze.
- **Beperkt detail.** Geneesmiddelen vallen samen met andere chemie onder *Chemicals nec*.
- **Basisprijzen.** Handels- en transportmarges zitten in de inkoopprijs maar niet in de basisprijs. Dat geeft een lichte overschatting voor de goederenfactor en een onderschatting van de handelsdiensten. In deze methode worden de marges niet apart toegerekend.
- **Prijsniveau.** De factoren zijn in euro's van het EXIOBASE-jaar. Zonder inflatiecorrectie overschat je de uitstoot.
- **Nowcasts.** De meest recente EXIOBASE-jaren zijn deels geëxtrapoleerd.
- **Afbakening.** De factoren zijn cradle-to-gate. Gebruik en afvalfase van producten vallen erbuiten.

## 6. Bronnen

- EXIOBASE 3 op Zenodo: <https://zenodo.org/records/4277368> (algemeen record) en <https://zenodo.org/records/18937492> (versie 3.10.1)
- Stadler, K. et al. (2018). *EXIOBASE 3: Developing a Time Series of Detailed Environmentally Extended Multi-Regional Input-Output Tables.* Journal of Industrial Ecology, 22(3).
- pymrio-documentatie: <https://pymrio.readthedocs.io/en/latest/>
  - Mathematical background: <https://pymrio.readthedocs.io/en/latest/math.html>
  - Terminology: <https://pymrio.readthedocs.io/en/latest/terminology.html>
  - Working with EXIOBASE: <https://pymrio.readthedocs.io/en/latest/notebooks/working_with_exiobase.html>
- Miller, R.E. & Blair, P.D. *Input-Output Analysis: Foundations and Extensions.* Cambridge University Press.
- GHG Protocol: *Corporate Value Chain (Scope 3) Standard* en *Technical Guidance for Calculating Scope 3 Emissions*, <https://ghgprotocol.org>
- IPCC AR6 WG1 (2021), hoofdstuk 7: GWP100-waarden.

---

## Bijlage A: `factors.py`

```python
"""
Spend-based emissiefactoren (kg CO2e per EUR) uit EXIOBASE 3
==============================================================

Wat doet dit script?
  1. Laadt de EXIOBASE-zip in.
  2. Zoekt zelf de broeikasgasrijen op (GWP100-totaal, of anders CO2/CH4/N2O los).
  3. Rekent voor elk product uit hoeveel kg CO2e er in de HELE keten vrijkomt
     per euro (cradle-to-gate).
  4. Schrijft één Excel-bestand met:
       - Emissiefactoren : één rij per product, met drie varianten (zie onder)
       - Per_regio       : factor per product x land van herkomst
       - Gebruikte_rijen : welke emissierijen zijn meegeteld (ter controle)
       - Aannames        : alle instellingen hieronder

De drie varianten in het tabblad "Emissiefactoren":
  EF_mix_zorg_NL   -> AANBEVOLEN. Gewogen naar waar de Nederlandse zorgsector
                      dit product vandaan haalt (NL + import).
  EF_mix_NL_totaal -> Gewogen naar de herkomstmix van alle Nederlandse finale vraag.
  EF_alleen_NL     -> Alleen als het product in Nederland gemaakt is.

Gebruik:  pas het blok INSTELLINGEN aan en draai:  python factors.py
Nodig:    pip install pymrio openpyxl
"""

import re
import pandas as pd
import pymrio

# =============================================================================
# INSTELLINGEN  (alleen dit blok hoef je aan te passen)
# =============================================================================
EXIOBASE_ZIP = r"C:\data\IOT_2022_pxp.zip"
OUTPUT_XLSX = r"EF_zorg_NL.xlsx"

LAND = "NL"                       # regiocode in EXIOBASE
KOPER_ZOEKWOORD = "Health"        # sector(en) waarvan we de inkoopmix gebruiken

# Optioneel: forceer een specifieke emissierij (exacte naam), anders automatisch.
GHG_RIJ = None

# GWP100-waarden (IPCC AR6), alleen gebruikt als er geen kant-en-klaar
# GWP100-totaal in de dataset zit.
GWP = {"CO2": 1.0, "CH4": 29.8, "N2O": 273.0}
BIOGEEN_CO2_MEETELLEN = False     # GHG Protocol: biogeen CO2 apart rapporteren

# Omrekening van EXIOBASE-euro's (basisprijzen, jaar van de zip) naar jouw
# inkoopeuro's. EF_inkoop = EF / (1 + BTW) / INFLATIE_FACTOR
BTW = 0.0                         # bijv. 0.21 als je spend INCLUSIEF 21% btw is
INFLATIE_FACTOR = 1.0             # prijsniveau inkoopjaar / prijsniveau EXIOBASE-jaar
                                  # (bijv. CBS PPI/CPI 2025 / 2022)
# =============================================================================


def rijnaam(r):
    return " - ".join(map(str, r)) if isinstance(r, tuple) else str(r)


def naar_kg(eenheid):
    e = str(eenheid).lower().replace(" ", "")
    if e.startswith("gg"):
        return 1e6
    if e.startswith("mt") or e.startswith("mega"):
        return 1e9
    if e.startswith("t") and not e.startswith("tj"):
        return 1e3
    if e.startswith("kg"):
        return 1.0
    raise ValueError(f"Onbekende massa-eenheid: {eenheid!r}")


def eenheid_van(ext, r):
    u = ext.unit.loc[r]
    return u.iloc[0] if hasattr(u, "iloc") else u


def zoek_ghg(exio):
    """Geeft (M_ghg in kg CO2e per M.EUR, tabel met gebruikte rijen)."""
    exts = {n: getattr(exio, n) for n in exio.get_extensions()}

    # 1. Handmatig opgegeven rij
    if GHG_RIJ is not None:
        for n, ext in exts.items():
            for r in ext.M.index:
                if rijnaam(r) == GHG_RIJ or r == GHG_RIJ:
                    f = naar_kg(eenheid_van(ext, r))
                    log = pd.DataFrame([[n, rijnaam(r), eenheid_van(ext, r), 1.0]],
                                       columns=["extensie", "rij", "eenheid", "factor"])
                    return ext.M.loc[r] * f, log
        raise ValueError(f"GHG_RIJ {GHG_RIJ!r} niet gevonden")

    # 2. Kant-en-klaar GWP100-totaal
    kandidaten = [(n, r) for n, ext in exts.items() for r in ext.M.index
                  if "GWP100" in rijnaam(r)]
    if kandidaten:
        print("Gevonden GWP100-rijen:")
        for n, r in kandidaten:
            print(f"   [{n}] {rijnaam(r)}")
        # voorkeur voor de meest recente IPCC-versie
        for pref in ("AR6", "AR5", "2021", "2013", "2010", ""):
            keuze = [k for k in kandidaten if pref in rijnaam(k[1])]
            if keuze:
                n, r = keuze[0]
                break
        ext = exts[n]
        print(f"-> Gekozen: [{n}] {rijnaam(r)}  (wijzig via GHG_RIJ)")
        log = pd.DataFrame([[n, rijnaam(r), eenheid_van(ext, r), 1.0]],
                           columns=["extensie", "rij", "eenheid", "factor"])
        return ext.M.loc[r] * naar_kg(eenheid_van(ext, r)), log

    # 3. Losse gassen optellen met GWP-factoren
    beste = None
    for n, ext in exts.items():
        rijen = []
        for r in ext.M.index:
            naam = rijnaam(r)
            m = re.match(r"^\s*(CO2|CH4|N2O)\b", naam)
            if not m:
                continue
            if "water" in naam.lower() or "soil" in naam.lower():
                continue
            if m.group(1) == "CO2" and "biogenic" in naam.lower() and not BIOGEEN_CO2_MEETELLEN:
                continue
            rijen.append((r, GWP[m.group(1)]))
        if rijen and (beste is None or len(rijen) > len(beste[1])):
            beste = (n, rijen)

    if beste is None:
        raise RuntimeError("Geen broeikasgasrijen gevonden. Stuur de uitvoer van "
                           "list(exio.get_extensions()) en de rijnamen door.")

    n, rijen = beste
    ext = exts[n]
    M_ghg, log = 0, []
    for r, gwp in rijen:
        u = eenheid_van(ext, r)
        M_ghg = M_ghg + ext.M.loc[r] * gwp * naar_kg(u)
        log.append([n, rijnaam(r), u, gwp])
    log = pd.DataFrame(log, columns=["extensie", "rij", "eenheid", "factor"])
    print(f"Geen GWP100-totaal gevonden; {len(rijen)} losse gasrijen uit '{n}' opgeteld.")
    return M_ghg, log


def gewogen(M_per_eur, gewicht):
    """Gewogen gemiddelde per product over de herkomstregio's."""
    g = gewicht.reindex(M_per_eur.index).fillna(0)
    som = g.groupby(level=1).sum()
    return (M_per_eur * g).groupby(level=1).sum() / som.where(som > 0)


def main():
    print("EXIOBASE inladen (kan enkele minuten duren)...")
    exio = pymrio.parse_exiobase3(path=EXIOBASE_ZIP)
    print("Berekenen van de Leontief-inverse en multipliers...")
    exio.calc_all()

    M_ghg, log = zoek_ghg(exio)
    M_per_eur = M_ghg / 1e6                       # kg CO2e per M.EUR -> per EUR

    # Inkoop door de zorgsector in NL (kolom(men) van Z)
    zorg_kolommen = [c for c in exio.Z.columns
                     if c[0] == LAND and KOPER_ZOEKWOORD.lower() in str(c[1]).lower()]
    if not zorg_kolommen:
        raise ValueError(f"Geen sector met '{KOPER_ZOEKWOORD}' gevonden voor {LAND}")
    print("Inkoopmix van:", [c[1] for c in zorg_kolommen])
    inkoop_zorg = exio.Z[zorg_kolommen].sum(axis=1)

    # Alle Nederlandse finale vraag (huishoudens, overheid, investeringen)
    fv_nl = exio.Y.loc[:, exio.Y.columns.get_level_values(0) == LAND].sum(axis=1)

    regio_lvl = M_per_eur.index.get_level_values(0)
    ef_nl = M_per_eur[regio_lvl == LAND].droplevel(0)

    volume_zorg = inkoop_zorg.groupby(level=1).sum()
    import_zorg = inkoop_zorg[inkoop_zorg.index.get_level_values(0) != LAND].groupby(level=1).sum()

    correctie = 1 / (1 + BTW) / INFLATIE_FACTOR
    tabel = pd.DataFrame({
        "EF_mix_zorg_NL": gewogen(M_per_eur, inkoop_zorg),
        "EF_mix_NL_totaal": gewogen(M_per_eur, fv_nl),
        "EF_alleen_NL": ef_nl,
    })
    tabel["EF_inkoop_zorg (na btw/inflatie)"] = tabel["EF_mix_zorg_NL"] * correctie
    tabel["inkoop_zorg_NL_MEUR"] = volume_zorg
    tabel["aandeel_import_zorg"] = (import_zorg / volume_zorg.where(volume_zorg > 0)).fillna(0)
    tabel.index.name = "product"
    tabel = tabel.sort_values("inkoop_zorg_NL_MEUR", ascending=False)

    per_regio = M_per_eur.unstack(level=0)
    per_regio.index.name = "product"

    aannames = pd.DataFrame({
        "instelling": ["bestand", "pymrio-versie", "land", "inkoopmix van sector(en)",
                       "eenheid", "prijsbasis", "btw-correctie", "inflatiefactor",
                       "biogeen CO2 meegeteld", "afbakening"],
        "waarde": [EXIOBASE_ZIP, pymrio.__version__, LAND,
                   "; ".join(c[1] for c in zorg_kolommen),
                   "kg CO2e per EUR",
                   "basisprijzen, prijsniveau van het EXIOBASE-jaar",
                   BTW, INFLATIE_FACTOR, BIOGEEN_CO2_MEETELLEN,
                   "cradle-to-gate (hele toeleveringsketen), excl. handels-/transportmarges"],
    })

    with pd.ExcelWriter(OUTPUT_XLSX) as xl:
        tabel.to_excel(xl, sheet_name="Emissiefactoren")
        per_regio.to_excel(xl, sheet_name="Per_regio")
        log.to_excel(xl, sheet_name="Gebruikte_rijen", index=False)
        aannames.to_excel(xl, sheet_name="Aannames", index=False)

    print(f"\nKlaar: {OUTPUT_XLSX}")
    print(tabel.head(15).round(3).to_string())


if __name__ == "__main__":
    main()
```

## Bijlage B: `prod_cat.py`

```python
"""
Schrijft alle productcategorieën uit EXIOBASE naar CSV, als hulpmiddel om je
inkoopdata te koppelen (mappen) aan EXIOBASE.

Uitvoer:
  exiobase_categorieen.csv  - alle producten, met hoeveel de NL-zorg ervan inkoopt
  exiobase_regio's.csv      - alle landen/regio's
  mapping_template.csv      - leeg sjabloon: jouw inkoopcategorie -> EXIOBASE-product

De CSV's gebruiken ';' als scheidingsteken, zodat ze in Nederlandse Excel
direct goed openen.

Gebruik:  python prod_cat.py
"""

import re
import pandas as pd
import pymrio

# ======================= INSTELLINGEN =======================
EXIOBASE_ZIP = r"C:\data\IOT_2022_pxp.zip"
LAND = "NL"
KOPER_ZOEKWOORD = "Health"
# ============================================================


def main():
    print("EXIOBASE inladen (kan een paar minuten duren)...")
    exio = pymrio.parse_exiobase3(path=EXIOBASE_ZIP)

    producten = list(exio.get_sectors())
    regios = list(exio.get_regions())

    # Hoeveel koopt de Nederlandse zorg van elk product? (helpt bij prioriteren)
    zorg_kol = [c for c in exio.Z.columns
                if c[0] == LAND and KOPER_ZOEKWOORD.lower() in str(c[1]).lower()]
    inkoop = exio.Z[zorg_kol].sum(axis=1).groupby(level=1).sum() if zorg_kol else None

    rijen = []
    for nr, p in enumerate(producten, start=1):
        code = re.search(r"\(([^()]*)\)\s*$", p)       # bijv. "(25)" achter de naam
        rij = {
            "nr": nr,
            "exiobase_product": p,
            "code": code.group(1) if code else "",
        }
        if inkoop is not None:
            rij["inkoop_zorg_NL_MEUR"] = round(float(inkoop.get(p, 0)), 2)
        rijen.append(rij)

    df = pd.DataFrame(rijen)
    if inkoop is not None:
        totaal = df["inkoop_zorg_NL_MEUR"].sum()
        df["aandeel_zorginkoop_%"] = (100 * df["inkoop_zorg_NL_MEUR"] / totaal).round(2)

    df.to_csv("exiobase_categorieen.csv", sep=";", decimal=",",
              index=False, encoding="utf-8-sig")
    pd.DataFrame({"regio": regios}).to_csv("exiobase_regio's.csv", sep=";",
                                           index=False, encoding="utf-8-sig")
    pd.DataFrame(columns=["inkoopcategorie", "exiobase_product", "opmerking"]).to_csv(
        "mapping_template.csv", sep=";", index=False, encoding="utf-8-sig")

    print(f"{len(producten)} producten en {len(regios)} regio's weggeschreven.")
    if zorg_kol:
        print("Inkoopvolume gebaseerd op:", [c[1] for c in zorg_kol])
        print("\nTop 15 producten die de NL-zorg inkoopt:")
        print(df.sort_values("inkoop_zorg_NL_MEUR", ascending=False)
                .head(15)[["exiobase_product", "inkoop_zorg_NL_MEUR",
                           "aandeel_zorginkoop_%"]].to_string(index=False))


if __name__ == "__main__":
    main()
```

## Bijlage C: `bereken_inkoop_co2.py`

```python
"""
Spend-based CO2e-berekening van inkoopdata (scope 3)
====================================================

Combineert drie bestanden:
  1. je inkoopexport            (bedrag per inkoopcategorie / regel)
  2. je mapping                 (inkoopcategorie -> EXIOBASE-product + scope 3-categorie)
  3. de emissiefactoren         (uitvoer van factors.py)

en schrijft een Excel met de uitstoot per regel, per scope 3-categorie,
per EXIOBASE-product, plus een lijst van niet-gemapte categorieën.

Gebruik:  pas INSTELLINGEN aan en draai:  python bereken_inkoop_co2.py
"""

from pathlib import Path
import pandas as pd

# =============================================================================
# INSTELLINGEN
# =============================================================================
INKOOP_BESTAND = r"inkoop_2025.xlsx"     # .xlsx of .csv (';'-gescheiden)
KOLOM_CATEGORIE = "inkoopcategorie"      # kolomnaam in je inkoopexport
KOLOM_BEDRAG = "bedrag"                  # kolomnaam in je inkoopexport (EUR)

MAPPING_BESTAND = r"mapping.csv"         # inkoopcategorie;exiobase_product;scope3_categorie;opmerking
EF_BESTAND = r"EF_zorg_NL.xlsx"          # uitvoer van factors.py
EF_KOLOM = "EF_mix_zorg_NL"              # welke factor je gebruikt

OUTPUT_XLSX = r"CO2_inkoop_2025.xlsx"

# Correcties op de inkoopbedragen (doe ze HIER, niet ook al in het EF-script)
BTW = 0.21               # btw-percentage in je bedragen; 0 als bedragen excl. btw zijn.
                         # Een kolom 'btw' in de mapping overschrijft dit per categorie.
INFLATIE_FACTOR = 1.0    # prijsindex inkoopjaar / prijsindex EXIOBASE-jaar (CBS)
# =============================================================================


def lees(pad):
    pad = Path(pad)
    if pad.suffix.lower() in (".xlsx", ".xls"):
        return pd.read_excel(pad)
    return pd.read_csv(pad, sep=";", decimal=",", encoding="utf-8-sig")


def main():
    inkoop = lees(INKOOP_BESTAND)
    mapping = lees(MAPPING_BESTAND)
    ef = pd.read_excel(EF_BESTAND, sheet_name="Emissiefactoren", index_col=0)[EF_KOLOM]

    for kol in (KOLOM_CATEGORIE, KOLOM_BEDRAG):
        if kol not in inkoop.columns:
            raise KeyError(f"Kolom '{kol}' niet in inkoopbestand. Gevonden: {list(inkoop.columns)}")

    # Normaliseer
    inkoop = inkoop.rename(columns={KOLOM_CATEGORIE: "inkoopcategorie", KOLOM_BEDRAG: "bedrag"})
    inkoop["bedrag"] = pd.to_numeric(inkoop["bedrag"], errors="coerce").fillna(0)
    mapping["inkoopcategorie"] = mapping["inkoopcategorie"].astype(str).str.strip()
    inkoop["inkoopcategorie"] = inkoop["inkoopcategorie"].astype(str).str.strip()
    mapping["scope3_categorie"] = mapping["scope3_categorie"].astype(str).str.strip()

    dubbel = mapping["inkoopcategorie"].duplicated()
    if dubbel.any():
        raise ValueError("Dubbele inkoopcategorieën in mapping: "
                         + ", ".join(mapping.loc[dubbel, "inkoopcategorie"]))

    # Controleer of alle EXIOBASE-namen bestaan
    gemapt = mapping["exiobase_product"].notna() & (mapping["exiobase_product"].astype(str).str.strip() != "")
    onbekend = set(mapping.loc[gemapt, "exiobase_product"]) - set(ef.index)
    if onbekend:
        raise ValueError("Deze EXIOBASE-producten bestaan niet in het EF-bestand "
                         "(controleer de exacte spelling):\n  " + "\n  ".join(sorted(onbekend)))

    df = inkoop.merge(mapping, on="inkoopcategorie", how="left")

    # Status per regel
    def status(r):
        if pd.isna(r.get("scope3_categorie")) or r["scope3_categorie"] in ("", "nan"):
            return "niet gemapt"
        if r["scope3_categorie"].lower() == "uitsluiten":
            return "uitgesloten"
        if pd.isna(r.get("exiobase_product")) or str(r["exiobase_product"]).strip() == "":
            return "apart berekenen"          # bijv. energie (cat. 3), afval (cat. 5), woon-werk (cat. 7)
        return "berekend"
    df["status"] = df.apply(status, axis=1)

    btw = df["btw"].fillna(BTW) if "btw" in df.columns else BTW
    df["bedrag_gecorrigeerd"] = df["bedrag"] / (1 + btw) / INFLATIE_FACTOR
    df["EF_kgCO2e_per_EUR"] = df["exiobase_product"].map(ef)
    df["kgCO2e"] = 0.0
    m = df["status"] == "berekend"
    df.loc[m, "kgCO2e"] = df.loc[m, "bedrag_gecorrigeerd"] * df.loc[m, "EF_kgCO2e_per_EUR"]
    df["tCO2e"] = df["kgCO2e"] / 1000

    b = df[m]
    per_scope3 = (b.groupby("scope3_categorie")
                   .agg(bedrag_EUR=("bedrag", "sum"), tCO2e=("tCO2e", "sum"))
                   .sort_values("tCO2e", ascending=False))
    per_scope3["aandeel_%"] = 100 * per_scope3["tCO2e"] / per_scope3["tCO2e"].sum()

    per_product = (b.groupby(["scope3_categorie", "exiobase_product"])
                    .agg(bedrag_EUR=("bedrag", "sum"), EF=("EF_kgCO2e_per_EUR", "first"),
                         tCO2e=("tCO2e", "sum"))
                    .sort_values("tCO2e", ascending=False))

    niet_gemapt = (df[df["status"] == "niet gemapt"]
                   .groupby("inkoopcategorie")["bedrag"].sum()
                   .sort_values(ascending=False).reset_index())

    totaal = df["bedrag"].sum()
    samenvatting = df.groupby("status").agg(bedrag_EUR=("bedrag", "sum"), tCO2e=("tCO2e", "sum"))
    samenvatting["aandeel_bedrag_%"] = 100 * samenvatting["bedrag_EUR"] / totaal
    samenvatting.loc["TOTAAL"] = [totaal, df["tCO2e"].sum(), 100.0]

    aannames = pd.DataFrame({
        "instelling": ["inkoopbestand", "mapping", "emissiefactoren", "gebruikte EF-kolom",
                       "btw (standaard)", "inflatiefactor"],
        "waarde": [INKOOP_BESTAND, MAPPING_BESTAND, EF_BESTAND, EF_KOLOM, BTW, INFLATIE_FACTOR],
    })

    with pd.ExcelWriter(OUTPUT_XLSX) as xl:
        samenvatting.to_excel(xl, sheet_name="Samenvatting")
        per_scope3.to_excel(xl, sheet_name="Per_scope3")
        per_product.to_excel(xl, sheet_name="Per_product")
        niet_gemapt.to_excel(xl, sheet_name="Niet_gemapt", index=False)
        df.to_excel(xl, sheet_name="Per_regel", index=False)
        aannames.to_excel(xl, sheet_name="Aannames", index=False)

    print(samenvatting.round(1).to_string())
    print("\nPer scope 3-categorie:")
    print(per_scope3.round(1).to_string())
    print(f"\nKlaar: {OUTPUT_XLSX}")


if __name__ == "__main__":
    main()
```
