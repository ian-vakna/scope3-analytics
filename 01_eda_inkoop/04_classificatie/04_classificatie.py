#!/usr/bin/env python
# coding: utf-8

# In[2]:


import pandas as pd
from pathlib import Path
CLEANING_MAP = Path(r"C:\Users\ian_a\Projects\UMCG-scope3\01_eda_inkoop\03_cleaning")

SPEND_CLEAN_PATH = CLEANING_MAP / "spend_2025_clean.parquet"
spend = pd.read_parquet(SPEND_CLEAN_PATH)
print(len(spend))

CLASSIFICATIE_MAP = Path(r"C:\Users\ian_a\Projects\UMCG-scope3\01_eda_inkoop\04_classificatie")


# In[3]:


spend["UNSPSC"] = spend["UNSPSC"].astype("Int64").astype("string")
spend["Kost.soort"] = spend["Kost.soort"].astype("Int64").astype("string")

gevuld = spend["UNSPSC"].dropna()
ongeldig = gevuld[~gevuld.str.fullmatch(r"\d{8}")]
print(f"UNSPSC-codes niet 8 cijfers: {len(ongeldig)}")


# In[4]:


positief = spend[spend["bedrag_gecorrigeerd"] > 0]

unspsc_status = positief["UNSPSC"].notna().map({
    True: "Filled",
    False: "Not filled",
})

unspsc_vulgraad_spend = pd.crosstab(
    positief["Kost.soort"],
    unspsc_status,
    values=positief["bedrag_gecorrigeerd"],
    aggfunc="sum",
).fillna(0)
totaal_per_kostensoort = unspsc_vulgraad_spend.sum(axis=1)

unspsc_vulgraad_pct = (
    unspsc_vulgraad_spend
    .div(totaal_per_kostensoort, axis=0)
    .mul(100)
    .round(1)
)

unspsc_vulgraad_pct["Totaal (€)"] = totaal_per_kostensoort.round(0)
unspsc_vulgraad_pct = unspsc_vulgraad_pct.sort_values("Filled", ascending=False)


totaal_unspsc_pct = (
    unspsc_vulgraad_spend["Filled"].sum()
    / unspsc_vulgraad_spend.sum().sum()
    * 100
)

print(f"UNSPSC gevuld: {totaal_unspsc_pct:.1f}% van de totale spend")
display(unspsc_vulgraad_pct)


# # Plan: classificatie spend naar Exiobase
# 
# ## Doel
# Elke spendregel krijgt een Exiobase-code via een vastgelegde, herhaalbare mapping. Geen handmatige toewijzing per transactie.
# 
# ## Stap 1 – Mapping op kostensoort × GHG-categorie
# Sleutel: `Kost.soort` + `ghg_categorie_def`.
# 
# Bestand: `mapping_kostensoort.csv`
# 
# | Kolom | Inhoud |
# |---|---|
# | `Kost.soort` | kostensoortcode |
# | `Kostensoortomschr.` | kostensoort omschrijving |
# | `ghg_categorie_def` | GHG-categorie |
# | `exiobase_code` | Exiobase-productcode |
# | `onderbouwing` | waarom deze code |
# | `datum` | datum van vastleggen |
# 
# - Bestaande koppelingen in de dataset blijven behouden en gaan vóór de mapping.
# - Een kostensoort die te breed is voor één code laten we in deze stap leeg.
# - Prioriteit op spend: begin bij de grootste kostensoorten.
# 
# ## Stap 2 – Toepassen en controleren
# - Mapping koppelen aan de spenddataset.
# - Rapporteren: aantal regels en spend (€ en %) zonder Exiobase-code, per kostensoort.
# 
# ## Stap 3 – Restant classificeren
# Op basis van de uitkomst van stap 2 bepalen we de aanpak voor het restant. Opties:
# - verfijning op UNSPSC
# - trefwoorden op omschrijving
# - fallback-code per GHG-categorie
# - Rapporteren: aantal regels en spend (€ en %) zonder Exiobase-code, per kostensoort.
# - verdere restanten eventueel classificeren met een LLM.
# 
# ## Afspraken mappingbestanden
# - CSV, scheidingsteken `;`, encoding `utf-8`
# - Codes inlezen als tekst, anders vallen voorloopnullen weg:
#   `pd.read_csv(pad, sep=";", encoding="utf-8", dtype=str)`
# - Eén regel per sleutel; de sleutel moet uniek zijn.
# 

# In[31]:


uitgesloten_categorieen = set([
    "buiten scope",
    "scope 1/2",
    "scope 1/2 + cat. 3",
])

mapping_kostensoort = (
    spend.loc[
        ~spend["ghg_categorie_def"].isin(uitgesloten_categorieen),
        ["Kost.soort", "Kostensoortomschr.", "ghg_categorie_def"]
    ].drop_duplicates().sort_values(
        ["Kost.soort", "ghg_categorie_def"],
        na_position="last",
    )
    .assign(
        exiobase_code="",
        onderbouwing="",
        datum="",
    )
)

kostensoort_mapping_output = CLASSIFICATIE_MAP / "output" / "kostensoort_mapping.csv"
CSV_SETTINGS = {
    "sep":";",
    "encoding":"utf-8"
}
mapping_kostensoort.to_csv(
    kostensoort_mapping_output,
    **CSV_SETTINGS, index=False
)

print(f"Bestand geschreven: {kostensoort_mapping_output}")
print(f"Aantal unieke combinaties: {len(mapping_kostensoort)}")


# In[33]:


kostensoort_mapping_path = CLASSIFICATIE_MAP / "input" / "kostensoort_mapping.csv"
kostensoort_mapping = pd.read_csv(kostensoort_mapping_path, **CSV_SETTINGS, dtype={"Kost.soort": "string"})

mapping_kolommen = ["Kost.soort", "ghg_categorie_def", "exiobase_code", "onderbouwing"]

kostensoort_mapping = kostensoort_mapping[mapping_kolommen].rename(columns={
    "exiobase_code": "exiobase_code_mapping",
    "onderbouwing": "onderbouwing_mapping",
})

spend_gemapt = spend.merge(
    kostensoort_mapping,
    how="left",
    on=["Kost.soort", "ghg_categorie_def"],
    validate="many_to_one",
    indicator="match_mapping",
)

print(spend_gemapt["match_mapping"].value_counts())


# In[34]:


print([kolom for kolom in spend.columns if "exio" in kolom.lower() or "nr" in kolom.lower()])


# In[35]:


def is_gevuld(kolom):
    tekst = spend_gemapt[kolom].astype("string").str.strip()
    return tekst.notna() & tekst.ne("")

has_llm = is_gevuld("nr_llm")
has_mapping = is_gevuld("exiobase_code_mapping")
has_any = has_llm | has_mapping

bedrag = pd.to_numeric(spend_gemapt["bedrag_gecorrigeerd"], errors="coerce").fillna(0)

bedrag_netto = bedrag[has_any].sum()
bedrag_abs = bedrag[has_any].abs().sum()
bedrag_abs_totaal = bedrag.abs().sum()

print(f"Rijen met een Exiobase-code: {has_any.sum():,} van {len(spend_gemapt):,}")
print(f"Netto bedrag geclassificeerd: €{bedrag_netto:,.2f}")
print(f"Absoluut bedrag geclassificeerd: €{bedrag_abs:,.2f}")
print(f"Aandeel van totaal (absoluut): {bedrag_abs / bedrag_abs_totaal * 100:.1f}%")


# In[36]:


in_scope = ~spend_gemapt["ghg_categorie_def"].isin(uitgesloten_categorieen)

aandeel_in_scope = (
    bedrag[has_any & in_scope].abs().sum()
    / bedrag[in_scope].abs().sum()
    * 100
)
print(f"Aandeel geclassificeerd binnen scope 3 (absoluut): {aandeel_in_scope:.1f}%")


# In[37]:


restant = spend_gemapt[in_scope & ~has_any].copy()
restant["bedrag_abs"] = restant["bedrag_gecorrigeerd"].abs()
restant["bedrag_abs_met_unspsc"] = restant["bedrag_abs"].where(restant["UNSPSC"].notna(), 0)

restant_per_kostensoort = (
    restant.groupby(["Kost.soort", "ghg_categorie_def"])
    .agg(
        bedrag_abs=("bedrag_abs", "sum"),
        bedrag_abs_met_unspsc=("bedrag_abs_met_unspsc", "sum"),
        regels=("bedrag_abs", "size"),
    )
    .sort_values("bedrag_abs", ascending=False)
)

restant_per_kostensoort["unspsc_dekking_pct"] = (
    restant_per_kostensoort["bedrag_abs_met_unspsc"]
    / restant_per_kostensoort["bedrag_abs"]
    * 100
).round(1)

restant_per_kostensoort = restant_per_kostensoort.sort_values(by="unspsc_dekking_pct", ascending=False)

totale_unspsc_dekking_pct = (
    restant.loc[restant["UNSPSC"].notna(), "bedrag_gecorrigeerd"].abs().sum()
    / restant["bedrag_gecorrigeerd"].abs().sum()
    * 100
)

print(f"Totale UNSPSC-dekking van restant (absoluut bedrag): {totale_unspsc_dekking_pct:.1f}%")

display(restant_per_kostensoort.head(20))


# In[38]:


met_unspsc = restant[restant["UNSPSC"].notna()].copy()
met_unspsc["unspsc_tekst"] = met_unspsc["UNSPSC"].astype(str).str.split(".").str[0]

for niveau, cijfers in [("segment", 2), ("family", 4), ("class", 6), ("commodity", 8)]:
    per_code = (
        met_unspsc.groupby(met_unspsc["unspsc_tekst"].str[:cijfers])["bedrag_abs"]
        .sum()
        .sort_values(ascending=False)
    )
    cumulatief_pct = per_code.cumsum() / per_code.sum() * 100
    nodig_voor_90 = (cumulatief_pct < 90).sum() + 1

    print(f"{niveau:<10} {len(per_code):>5} unieke codes, {nodig_voor_90:>4} nodig voor 90%")


# In[39]:


top_commodity = (
    met_unspsc.groupby("unspsc_tekst")
    .agg(
        bedrag_abs=("bedrag_abs", "sum"),
        regels=("bedrag_abs", "size"),
        kostensoorten=("Kost.soort", lambda x: ", ".join(sorted(x.astype(str).unique()))),
        voorbeeld=("Omschrijving", "first"),
    )
    .sort_values("bedrag_abs", ascending=False)
    .head(20)
)

display(top_commodity)


# In[40]:


# Regels in het restant met een UNSPSC-code
met_unspsc = restant[restant["UNSPSC"].notna()].copy()
met_unspsc["unspsc_segment"] = met_unspsc["UNSPSC"].str[:2]


def kostensoorten_als_tekst(x):
    return ", ".join(sorted(x.astype(str).unique()))


# Top 20 codes op volledig niveau
top_commodity = (
    met_unspsc.groupby("UNSPSC")
    .agg(
        unspsc_omschrijving=("UNSPSC description", "first"),
        bedrag_abs=("bedrag_abs", "sum"),
        regels=("bedrag_abs", "size"),
        kostensoorten=("Kost.soort", kostensoorten_als_tekst),
        voorbeeld=("Omschrijving", "first"),
    )
    .sort_values("bedrag_abs", ascending=False)
    .head(20)
)

# Alle segmenten als fallback
top_segment = (
    met_unspsc.groupby("unspsc_segment")
    .agg(
        unspsc_omschrijving=("UNSPSC description", "first"),
        bedrag_abs=("bedrag_abs", "sum"),
        regels=("bedrag_abs", "size"),
        kostensoorten=("Kost.soort", kostensoorten_als_tekst),
        voorbeeld=("Omschrijving", "first"),
    )
    .sort_values("bedrag_abs", ascending=False)
)


def unspsc_niveau(code):
    if code.endswith("000000"):
        return "segment"
    if code.endswith("0000"):
        return "family"
    if code.endswith("00"):
        return "class"
    return "commodity"


# Samenvoegen; segmenten als 8 cijfers (42 -> 42000000)
commodity_deel = top_commodity.rename_axis("unspsc").reset_index()
segment_deel = top_segment.rename_axis("unspsc").reset_index()
segment_deel["unspsc"] = segment_deel["unspsc"] + "000000"

unspsc_mapping = pd.concat([commodity_deel, segment_deel], ignore_index=True)
unspsc_mapping = unspsc_mapping.drop_duplicates(subset="unspsc", keep="last")
unspsc_mapping["niveau"] = unspsc_mapping["unspsc"].apply(unspsc_niveau)

# Lege kolommen om in te vullen
unspsc_mapping["exiobase_code"] = ""
unspsc_mapping["onderbouwing"] = ""
unspsc_mapping["datum"] = ""

kolommen = [
    "niveau", "unspsc", "unspsc_omschrijving", "regels",
    "kostensoorten", "voorbeeld", "exiobase_code", "onderbouwing", "datum",
]
unspsc_mapping = unspsc_mapping[kolommen]

# Wegschrijven, zonder een ingevuld bestand te overschrijven
unspsc_mapping_path = CLASSIFICATIE_MAP / "input" / "unspsc_mapping.csv"

if unspsc_mapping_path.exists():
    print(f"Bestaat al, niet overschreven: {unspsc_mapping_path}")
else:
    unspsc_mapping.to_csv(unspsc_mapping_path, sep=";", encoding="utf-8", index=False)
    print(f"Weggeschreven: {unspsc_mapping_path} ({len(unspsc_mapping)} regels)")

display(unspsc_mapping)


# In[41]:


unspsc_mapping_path = CLASSIFICATIE_MAP / "output" / "unspsc_mapping.csv"

unspsc_mapping.to_csv(unspsc_mapping_path, index=False, **CSV_SETTINGS)


# In[42]:


unspsc_mapping_path = CLASSIFICATIE_MAP / "input" / "unspsc_mapping.csv"
unspsc_mapping = pd.read_csv(unspsc_mapping_path, **CSV_SETTINGS)
unspsc_mapping["unspsc"] = unspsc_mapping["unspsc"].astype("string")
unspsc_mapping["exiobase_code"] = unspsc_mapping["exiobase_code"].astype("string")

unspsc_naar_exiobase = dict(zip(unspsc_mapping["unspsc"], unspsc_mapping["exiobase_code"]))


def vind_unspsc_sleutel(code):
    """Zoek van specifiek naar algemeen: commodity, class, family, segment."""
    if pd.isna(code):
        return pd.NA
    kandidaten = [code, code[:6] + "00", code[:4] + "0000", code[:2] + "000000"]
    for kandidaat in kandidaten:
        if kandidaat in unspsc_naar_exiobase:
            return kandidaat
    return pd.NA


spend_gemapt["unspsc_sleutel"] = spend_gemapt["UNSPSC"].map(vind_unspsc_sleutel)
spend_gemapt["exiobase_code_unspsc"] = spend_gemapt["unspsc_sleutel"].map(unspsc_naar_exiobase)

print(f"Regels met UNSPSC-match: {spend_gemapt['exiobase_code_unspsc'].notna().sum():,}")


# In[43]:


has_leverancier = is_gevuld("nr_leverancier")
has_llm = is_gevuld("nr_llm")
has_mapping = is_gevuld("exiobase_code_mapping")
has_unspsc = is_gevuld("exiobase_code_unspsc")
has_any = has_leverancier | has_llm | has_mapping | has_unspsc

in_scope = ~spend_gemapt["ghg_categorie_def"].isin(uitgesloten_categorieen)
bedrag = pd.to_numeric(spend_gemapt["bedrag_gecorrigeerd"], errors="coerce").fillna(0)

zonder_code = in_scope & ~has_any

print(f"Regels zonder code (scope 3): {zonder_code.sum():,}")
print(f"Bedrag zonder code, netto: €{bedrag[zonder_code].sum():,.2f}")
print(f"Bedrag zonder code, absoluut: €{bedrag[zonder_code].abs().sum():,.2f}")
print(
    f"Aandeel geclassificeerd binnen scope 3 (absoluut): "
    f"{bedrag[in_scope & has_any].abs().sum() / bedrag[in_scope].abs().sum() * 100:.1f}%"
)


# In[72]:


BRONNEN = [
    ("nr_leverancier", "leverancier"),
    ("exiobase_code_mapping", "kostensoort"),
    ("exiobase_code_unspsc", "unspsc"),
    ("nr_llm", "llm_afbakening"),
    ("exiobase_code_llm", "llm_classificatie"),
]


def als_code(kolom):
    """Zet een codekolom om naar tekst zonder '.0', zodat alle bronnen gelijk zijn."""
    return pd.to_numeric(spend_gemapt[kolom], errors="coerce").astype("Int64").astype("string")


spend_gemapt["exiobase_code_def"] = pd.Series(pd.NA, index=spend_gemapt.index, dtype="string")
spend_gemapt["bron_exiobase"] = pd.Series(pd.NA, index=spend_gemapt.index, dtype="string")

for kolom, bron in BRONNEN:
    code = als_code(kolom)
    nog_leeg = spend_gemapt["exiobase_code_def"].isna()
    invullen = nog_leeg & code.notna()

    spend_gemapt.loc[invullen, "exiobase_code_def"] = code[invullen]
    spend_gemapt.loc[invullen, "bron_exiobase"] = bron


# In[73]:


in_scope_df = spend_gemapt[in_scope].copy()
in_scope_df["bedrag_abs"] = pd.to_numeric(in_scope_df["bedrag_gecorrigeerd"], errors="coerce").abs()

per_bron = (
    in_scope_df.groupby("bron_exiobase", dropna=False)
    .agg(regels=("bedrag_abs", "size"), bedrag_abs=("bedrag_abs", "sum"))
)
per_bron["aandeel_pct"] = (per_bron["bedrag_abs"] / per_bron["bedrag_abs"].sum() * 100).round(1)

display(per_bron.sort_values("bedrag_abs", ascending=False))


# In[46]:


restant_def = in_scope_df[in_scope_df["bron_exiobase"].isna()].copy()
restant_def = restant_def.sort_values("bedrag_abs", ascending=False)

cumulatief_pct = restant_def["bedrag_abs"].cumsum() / restant_def["bedrag_abs"].sum() * 100
for grens in [50, 80, 90, 95]:
    print(f"{(cumulatief_pct < grens).sum() + 1:>5} regels dekken {grens}% van het restant")

kolommen = ["Kost.soort", "ghg_categorie_def", "Omschrijving", "UNSPSC", "bedrag_gecorrigeerd"]
display(restant_def[kolommen].head(30))


# In[47]:


per_leverancier = (
    restant_def.groupby("Leveranciersnr")
    .agg(
        bedrag_abs=("bedrag_abs", "sum"),
        regels=("bedrag_abs", "size"),
        kostensoorten=("Kost.soort", kostensoorten_als_tekst),
        voorbeeld=("Omschrijving", "first"),
    )
    .sort_values("bedrag_abs", ascending=False)
)

cumulatief_pct = per_leverancier["bedrag_abs"].cumsum() / per_leverancier["bedrag_abs"].sum() * 100
for grens in [50, 80, 90, 95]:
    print(f"{(cumulatief_pct < grens).sum() + 1:>5} leveranciers dekken {grens}% van het restant")

display(per_leverancier.head(20))


# # Status classificatie Exiobase – 27 november 2026
# 
# ## Waar staan we
# - **96,6% van de scope 3-spend heeft een Exiobase-code** (gemeten op absoluut bedrag).
# - Per bron, in regels: kostensoort 77,8% · UNSPSC 21,5% · LLM 0,2% · leverancier 0,1% · **geen code 0,4%**.
# - **Restant:** 3.713 regels, ± 3,4% van de spend. Versnipperd: 159 leveranciers voor 90% van het restant.
# 
# ## Opzet (vastgelegd)
# - Definitieve code in `exiobase_code_def`, herkomst in `bron_exiobase`.
# - Volgorde van bronnen: **leverancier → kostensoort-mapping → UNSPSC → LLM**.
# - Mappings in `04_classificatie/input/` (CSV, `;`, utf-8):
#   - `kostensoort_mapping.csv` – sleutel `Kost.soort` + `ghg_categorie_def`
#   - `unspsc_mapping.csv` – 8-cijferige codes. Gezocht wordt van commodity naar class, family en segment; `unspsc_sleutel` laat zien welke code matchte.
# - UNSPSC is geen primaire sleutel (49% gevuld), maar wel een verfijning.
# 
# ## Volgende keer
# 1. **Restant classificeren met een LLM**
#    - `llm_invoer` maken: unieke combinaties van leverancier + kostensoort + omschrijving.
#    - Classificeren, alleen naar de 200 Exiobase-codes.
#    - Uitkomst bevriezen in `input/llm_mapping.csv` (sleutel, `exiobase_code`, onderbouwing, model, datum).
#    - Toevoegen aan `BRONNEN` en de dekking opnieuw draaien.
# 2. **Grootste LLM-uitkomsten handmatig controleren:** de top 26 leveranciers, samen 50% van het restant.
# 3. **Datatypes in de cleaning-notebook** vastleggen: `UNSPSC` en `Kost.soort` als tekst vóór het wegschrijven van de parquet.
# 
# ## Daarna
# - Negatieve boekingen (creditnota's) naar rato verdelen over de Exiobase-codes binnen kostensoort × GHG-categorie.
# - In de rapportage per bron vermelden welk aandeel van de spend zo is geclassificeerd.

# In[48]:


exiobase_pad = Path(r"C:\Users\ian_a\Projects\UMCG-scope3\exiobase\exiobase_categorieen.csv")
exiobase_producten = pd.read_csv(exiobase_pad, **CSV_SETTINGS, dtype=str)

geldige_codes = set(exiobase_producten["nr"])
code_naar_product = dict(zip(exiobase_producten["nr"], exiobase_producten["exiobase_product"]))

codelijst_tekst = "\n".join(
    f"{code}: {product}" for code, product in code_naar_product.items()
)

print(f"Aantal Exiobase-codes: {len(geldige_codes)}")  # verwacht: 200


# In[49]:


LEVERANCIER_NAAM_KOLOM = 'Lev naam'   # <-- invullen, bijv. "Naam leverancier"
SLEUTEL = ["Leveranciersnr", "Kost.soort", "ghg_categorie_def", "Omschrijving"]


def als_sleuteltekst(reeks):
    """Maak van een kolom nette tekst: geen '.0', geen NaN, geen spaties rondom."""
    return reeks.astype("string").str.replace(r"\.0$", "", regex=True).fillna("").str.strip()


restant_llm = restant_def.copy()
for kolom in SLEUTEL:
    restant_llm[kolom] = als_sleuteltekst(restant_llm[kolom])

restant_llm["leverancier_naam"] = (
    restant_llm[LEVERANCIER_NAAM_KOLOM] if LEVERANCIER_NAAM_KOLOM else ""
)

llm_invoer = (
    restant_llm.groupby(SLEUTEL)
    .agg(
        leverancier_naam=("leverancier_naam", "first"),
        kostensoort_omschrijving=("Kostensoortomschr.", "first"),
        unspsc_omschrijving=("UNSPSC description", "first"),
        regels=("bedrag_abs", "size"),
        bedrag_abs=("bedrag_abs", "sum"),
    )
    .sort_values("bedrag_abs", ascending=False)
    .reset_index()
)

llm_invoer["sleutel"] = llm_invoer[SLEUTEL].agg(" | ".join, axis=1)
llm_invoer["id"] = range(1, len(llm_invoer) + 1)

print(f"Unieke combinaties: {len(llm_invoer):,} (uit {len(restant_llm):,} regels)")
display(llm_invoer.head(10))


# In[50]:


PROMPT_PAD = CLASSIFICATIE_MAP / "input" / "prompt_llm_classificatie.md"

codelijst_markdown = "| code | product |\n|---|---|\n" + "\n".join(
    f"| {code} | {product} |" for code, product in code_naar_product.items()
)

SYSTEEM = PROMPT_PAD.read_text(encoding="utf-8").replace("{{codelijst}}", codelijst_markdown)

print(SYSTEEM[:1500])


# In[ ]:


from datetime import date
import json, sys
sys.path.insert(0, str(Path.cwd().parents[1]))
from greenpt import vraag_greenpt, GREENPT_MODEL


BATCH_GROOTTE = 25
RESULTAAT_KOLOMMEN = [
    "sleutel", *SLEUTEL, "exiobase_code", "zekerheid", "onderbouwing",
    "geldig", "exiobase_product", "model", "datum", "prompt",
]

def classificeer_batch(batch):
    """Stuur één batch naar GreenPT en geef een DataFrame met gecontroleerde codes terug."""
    regels = [
        {
            "id": int(r["id"]),
            "omschrijving": r["Omschrijving"],
            "leverancier": r["leverancier_naam"],
            "kostensoort": r["kostensoort_omschrijving"],
            "ghg_categorie": r["ghg_categorie_def"],
            "unspsc": r["unspsc_omschrijving"] if pd.notna(r["unspsc_omschrijving"]) else "",
        }
        for r in batch.to_dict("records")
    ]
    antwoord = vraag_greenpt(json.dumps(regels, ensure_ascii=False), systeem=SYSTEEM)

    uitkomst = pd.DataFrame(antwoord["resultaten"])
    uitkomst["exiobase_code"] = uitkomst["exiobase_code"].astype(str).str.strip()
    uitkomst["geldig"] = uitkomst["exiobase_code"].isin(geldige_codes)

    uitkomst = batch[["id", "sleutel"] + SLEUTEL].merge(uitkomst, on="id", how="inner")
    uitkomst["exiobase_product"] = uitkomst["exiobase_code"].map(code_naar_product)
    uitkomst["model"] = GREENPT_MODEL
    uitkomst["datum"] = date.today().isoformat()
    uitkomst["prompt"] = PROMPT_PAD.name

    return uitkomst.reindex(columns=RESULTAAT_KOLOMMEN)


# test = classificeer_batch(llm_invoer.head(BATCH_GROOTTE))
# display(test)


# In[ ]:


from tqdm.auto import tqdm

llm_resultaten_pad = CLASSIFICATIE_MAP / "output" / "llm_resultaten.csv"

if llm_resultaten_pad.exists():
    klaar = set(pd.read_csv(llm_resultaten_pad, **CSV_SETTINGS, dtype=str)["sleutel"])
else:
    klaar = set()

te_doen = llm_invoer[~llm_invoer["sleutel"].isin(klaar)]
print(f"Nog te classificeren: {len(te_doen):,} combinaties")

opgeslagen = 0
mislukt = 0

for start in tqdm(range(0, len(te_doen), BATCH_GROOTTE), desc="Classificeren", unit="batch"):
    batch = te_doen.iloc[start:start + BATCH_GROOTTE]
    try:
        uitkomst = classificeer_batch(batch)
    except Exception as fout:
        mislukt += 1
        tqdm.write(f"Batch {start}: mislukt ({fout}), wordt bij volgende run opnieuw geprobeerd")
        continue

    uitkomst.to_csv(
        llm_resultaten_pad, mode="a", header=not llm_resultaten_pad.exists(),
        index=False, **CSV_SETTINGS,
    )
    opgeslagen += len(uitkomst)

print(f"Klaar: {opgeslagen:,} combinaties opgeslagen, {mislukt} batches mislukt")


# In[61]:


llm_resultaten = pd.read_csv(llm_resultaten_pad, **CSV_SETTINGS, dtype=str)
llm_resultaten = llm_resultaten.drop_duplicates(subset="sleutel", keep="last")

controle = llm_invoer[["sleutel", "regels", "bedrag_abs", "leverancier_naam"]].merge(
    llm_resultaten, on="sleutel", how="left"
)

print(f"Zonder resultaat: {controle['exiobase_code'].isna().sum()}")
print(f"Ongeldige code:   {(controle['geldig'] == 'False').sum()}")


# In[63]:


controle_pad = CLASSIFICATIE_MAP / "output" / "llm_controle.csv"

controle = controle.sort_values("bedrag_abs", ascending=False)
aandeel_cumulatief = controle["bedrag_abs"].cumsum() / controle["bedrag_abs"].sum()
te_controleren = controle[aandeel_cumulatief <= 0.5].copy()

te_controleren["exiobase_code_handmatig"] = ""
te_controleren["toelichting_handmatig"] = ""

kolommen = [
    "sleutel", "leverancier_naam", "Omschrijving", "bedrag_abs", "regels",
    "exiobase_code", "exiobase_product", "zekerheid", "onderbouwing",
    "exiobase_code_handmatig", "toelichting_handmatig",
]
te_controleren[kolommen].to_csv(controle_pad, index=False, **CSV_SETTINGS)
print(f"{len(te_controleren)} combinaties ter controle (50% van het restant)")


# In[64]:


llm_mapping_pad = CLASSIFICATIE_MAP / "input" / "llm_mapping.csv"
controle_invoer_pad = CLASSIFICATIE_MAP / "input" / "llm_controle.csv"

llm_mapping = pd.read_csv(llm_resultaten_pad, **CSV_SETTINGS, dtype=str)
llm_mapping = llm_mapping.drop_duplicates(subset="sleutel", keep="last")
llm_mapping = llm_mapping[llm_mapping["geldig"] == "True"].copy()
llm_mapping["bron"] = "llm"

# Handmatige correcties gaan voor
if controle_invoer_pad.exists():
    handmatig = pd.read_csv(controle_invoer_pad, **CSV_SETTINGS, dtype=str)
    handmatig = handmatig[handmatig["exiobase_code_handmatig"].fillna("").str.strip() != ""]

    ongeldig = handmatig[~handmatig["exiobase_code_handmatig"].isin(geldige_codes)]
    if len(ongeldig) > 0:
        display(ongeldig)
        raise ValueError("Handmatige codes die niet in de Exiobase-lijst staan, zie hierboven")

    correctie = handmatig.set_index("sleutel")
    te_corrigeren = llm_mapping["sleutel"].isin(correctie.index)

    llm_mapping.loc[te_corrigeren, "exiobase_code"] = llm_mapping.loc[te_corrigeren, "sleutel"].map(correctie["exiobase_code_handmatig"])
    llm_mapping.loc[te_corrigeren, "onderbouwing"] = llm_mapping.loc[te_corrigeren, "sleutel"].map(correctie["toelichting_handmatig"])
    llm_mapping.loc[te_corrigeren, "bron"] = "handmatig"
    print(f"Handmatig gecorrigeerd: {te_corrigeren.sum()}")
else:
    print("Geen handmatige controle gevonden, alleen LLM-uitkomst")

llm_mapping["exiobase_product"] = llm_mapping["exiobase_code"].map(code_naar_product)

if llm_mapping_pad.exists():
    print(f"Bestaat al, niet overschreven: {llm_mapping_pad}")
else:
    llm_mapping.to_csv(llm_mapping_pad, index=False, **CSV_SETTINGS)
    print(f"Bevroren: {llm_mapping_pad} ({len(llm_mapping):,} regels)")

display(llm_mapping["bron"].value_counts())


# In[65]:


# Cel 9 – LLM-mapping koppelen aan de spend

# 1. Bevroren LLM-mapping inlezen
llm_mapping = pd.read_csv(llm_mapping_pad, **CSV_SETTINGS, dtype=str)

# 2. Per spendregel dezelfde sleutel maken als bij de LLM-invoer:
#    leverancier + kostensoort + GHG-categorie + omschrijving
sleuteltekst = pd.DataFrame({kolom: als_sleuteltekst(spend_gemapt[kolom]) for kolom in SLEUTEL})
spend_gemapt["llm_sleutel"] = sleuteltekst.agg(" | ".join, axis=1)

# 3. Exiobase code opzoeken via de sleutel; regels zonder treffer blijven leeg
spend_gemapt["exiobase_code_llm"] = spend_gemapt["llm_sleutel"].map(
    dict(zip(llm_mapping["sleutel"], llm_mapping["exiobase_code"]))
)

# 4. LLM-mapping als laatste bron toevoegen: alleen gebruikt als leverancier,
#    kostensoort-mapping, UNSPSC en de oude nr_llm geen code geven
BRONNEN = [
    ("nr_leverancier", "leverancier"),
    ("exiobase_code_mapping", "kostensoort"),
    ("exiobase_code_unspsc", "unspsc"),
    ("nr_llm", "llm"),
    ("exiobase_code_llm", "llm_mapping"),
]

print(f"Regels met LLM-mapping: {spend_gemapt['exiobase_code_llm'].notna().sum():,}")


# In[74]:


# Cel 10 – Geclassificeerde spend wegschrijven
# Overige tekstkolommen expliciet als string, zodat parquet niet struikelt over gemengde types.

CODE_KOLOMMEN = [
    "Kost.soort", "UNSPSC", "Leveranciersnr",
    "nr_leverancier", "nr_llm",
    "exiobase_code_mapping", "exiobase_code_unspsc", "exiobase_code_llm",
    "exiobase_code_def", "unspsc_sleutel",
]

for kolom in CODE_KOLOMMEN:
    spend_gemapt[kolom] = als_sleuteltekst(spend_gemapt[kolom]).replace("", pd.NA)

object_kolommen = [kolom for kolom in spend_gemapt.columns if spend_gemapt[kolom].dtype == object]

for kolom in object_kolommen:
    spend_gemapt[kolom] = spend_gemapt[kolom].astype("string")

SPEND_GECLASSIFICEERD_PATH = CLASSIFICATIE_MAP / "output" / "spend_2025_geclassificeerd.parquet"
spend_gemapt.to_parquet(SPEND_GECLASSIFICEERD_PATH, index=False)

# Controle: terug inlezen en vergelijken
terug = pd.read_parquet(SPEND_GECLASSIFICEERD_PATH)
print(f"Weggeschreven: {SPEND_GECLASSIFICEERD_PATH}")
print(f"Regels: {len(terug):,} (verwacht {len(spend_gemapt):,})")
display(terug[CODE_KOLOMMEN + ["bron_exiobase"]].dtypes)
display(terug["bron_exiobase"].value_counts(dropna=False))

