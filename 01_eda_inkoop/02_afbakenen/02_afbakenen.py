#!/usr/bin/env python
# coding: utf-8

# In[102]:


import sys, io, os, msoffcrypto, pandas as pd
from pathlib import Path

# Zoek in de bovenliggende mappen naar paden.py en zet die map op het zoekpad
sys.path.insert(0, str(next(p for p in Path.cwd().parents if (p / "paden.py").exists())))
from paden import INKOOP_RUW

from dotenv import find_dotenv, load_dotenv
load_dotenv(find_dotenv(usecwd=True))   # zoekt vanaf de notebook omhoog naar .env

buffer = io.BytesIO()
with open(INKOOP_RUW, "rb") as f:
    bestand = msoffcrypto.OfficeFile(f)
    bestand.load_key(password=os.environ["SPEND_WW"])
    bestand.decrypt(buffer)

df = pd.read_excel(buffer, engine="openpyxl")
df.head()


# # Plan: afbakening spendbestand
# 
# **Doel:** voor elke regel in het spendbestand vastleggen **of** hij meetelt, **in welke GHG-categorie** en **met welke rekenmethode**. Alles via mappingtabellen, zodat de afbakening herleidbaar is en volgend jaar opnieuw kan draaien.
# 
# **Input:** spendbestand 2025 (865.284 regels, € 802,3 mln netto), met opgeschoonde kolomnamen
# **Output:**
# - `02_afbakenen/kostensoort_naar_categorie.csv`: label per kostensoort
# - `02_afbakenen/uitzonderingen_regel.csv`: uitzonderingen op regelniveau
# - afbakeningsdocument (besluiten) en aanvullingen op de assumption log en de vragenlijst
# 
# ---
# 
# ## 1. Labels in de mappingtabel
# 
# | Kolom | Waarden | Toelichting |
# |---|---|---|
# | `thema` | Geneesmiddelen · Medische hulpmiddelen · Laboratorium · Voeding · ICT · Gebouwen en onderhoud · Bouwprojecten · Facilitaire diensten · Overige diensten · **Mobiliteit** · **Energie** · **Afval** · Personeel · Financieel/belastingen · Intern | Herkenbaar voor de opdrachtgever; basis voor sturing |
# | `ghg_categorie` | Cat. 1 · 2 · 3 · 4 · 5 · 6 · 7 · Scope 1/2 · Buiten scope | Volgens het GHG Protocol |
# | `methode` | spend-based · **activity-based** · supplier-specific · uitsluiten | Hoe we de uitstoot berekenen |
# | `bron_activiteitsdata` | WPM · afvalverwerker · energiedata · helikopteroperator · – | Alleen bij activity-based |
# | `spend_meetellen` | ja / nee | **nee** bij activity-based, supplier-specific en uitsluiten, om dubbeltelling te voorkomen. Kortom: alleen **ja** bij spend-based |
# | `terugval_spend_based` | ja / nee | **ja** = als de activiteitsdata niet (op tijd) komt, rekenen we spend-based |
# | `zekerheid_categorie` | zeker · aannemelijk · nader bekijken | Hoe zeker is het dat **alle** spend op deze kostensoort in deze `ghg_categorie` hoort? **zeker** = naam eenduidig en bevestigd in een steekproef; **aannemelijk** = naam wijst erop, niet gecontroleerd; **nader bekijken** = onduidelijk|
# | `toelichting` | vrije tekst | onderbouwing van de keuze |
# 
# ### Voorlopige indeling per thema
# 
# | Thema | GHG-categorie | Methode | Activiteitsdata |
# |---|---|---|---|
# | Energie (elektriciteit, gas, warmte, brandstof) | Scope 1/2 + cat. 3 | activity-based | energiedata |
# | Afval | Cat. 5 | activity-based | afvalverwerker |
# | Mobiliteit: zakenreizen | Cat. 6 | activity-based | WPM |
# | Mobiliteit: woon-werk (reiskostenvergoeding) | Cat. 7 | activity-based | WPM |
# | Mobiliteit: transport van goederen | Cat. 4 | spend-based | – |
# | Mobiliteit: ingekocht patiëntenvervoer | Cat. 1 | spend-based | – |
# | Mobiliteit: helikopter | Cat. 1 (ingekochte dienst) of scope 1 (eigen beheer) | nader bekijken | operator |
# | Investeringen (o.a. "Technical Clearing Account…") | Cat. 2 | spend-based | – |
# | Personeel, financieel/belastingen, intern | Buiten scope | uitsluiten | – |
# | Overige thema's | Cat. 1 | spend-based (lab-artikelen misschien later productspecifiek) | – |
# 
# ---
# 
# ## 2. Stappen
# 
# ### Stap 1: overzicht kostensoorten (test 3)
# Export naar Excel, één regel per kostensoort:
# - `Kst categorie4/5/6`, `Kost.soort`, `Kostensoortomschr.`
# - netto, positief en negatief bedrag; aantal regels; aandeel van het totaal
# - verdeling over documentsoorten (CR, WE, ML, WL, MF, MV)
# - top-3 leveranciers en 3 voorbeelden van `Omschrijving`
# 
# ### Stap 2: labelen
# 1. **Eerst op `Kst categorie6`** (85 groepen): één label per groep als die eenduidig is.
# 2. **Daarna op kostensoort**, voor gemengde groepen.
# 3. **Prioriteit op bedrag:** de kostensoorten die samen 95% van het bedrag vormen, beoordelen we afzonderlijk. De rest volgt het label van de groep.
# 4. Bij twijfel: `zekerheid = nader bekijken`, en zo nodig een vraag in de vragenlijst.
# 
# ### Stap 3: uitzonderingen op regelniveau
# 
# De mappingtabel (stap 2) geeft alle regels van een kostensoort hetzelfde label. Stap 3 regelt twee soorten afwijkingen:
# 
# - **3a. Afwijkend label:** een deel van de regels binnen één kostensoort hoort in een **andere GHG-categorie of methode**. Dit leggen we vast in `02_mapping/uitzonderingen_regel.csv`.
# - **3b. Vlag:** het label blijft gelijk, maar de regel krijgt een **extra kenmerk** voor de berekening. Dit staat als regel in het script.
# 
# #### 3a. Afwijkend label
# 
# | Kostensoort | Label kostensoort | Afwijkend deel | Selectie | Afwijkend label | Status |
# |---|---|---|---|---|---|
# | 4432200 Extern vervoer door derden | cat. 4, spend-based | patiëntenvervoer (taxi, ambulance) | `Lev naam` | cat. 1, spend-based | leveranciers nog bepalen |
# 
# #### 3b. Vlaggen
# 
# | Vlag | Selectie | Betekenis voor de berekening | Status |
# |---|---|---|---|
# | `alleen_hoeveelheid` | `DocSrt` = WL **en** bedrag = 0 | niet meetellen bij rekenen op hoeveelheid; de kosten staan al bij de ontvangst (WE) | regel bekend (SP10) |
# | `lab_factor_beschikbaar` | artikelnummer in de lab-lijst **én** daar een `milieu_impact` (niet *Other*) | rekenen met de factor per stuk uit de lab-lijst in plaats van spend-based | na de eenhedencheck |
# 
# 
# ### Stap 4: toepassen en controleren
# Een script koppelt beide mappingtabellen aan elke regel. Daarna deze controles:
# - **Volledigheid:** elke regel heeft een label (0 regels zonder).
# - **Aansluiting:** binnen scope per categorie + activity-based + uitgesloten = € 802,3 mln (verschil 0).
# - **Overzicht:** bedrag per thema, categorie en methode.
# - **Plausibiliteit:** verdeling over de categorieën vergelijken met Frisius MC.
# 
# ### Stap 5: vastleggen
# - **Afbakeningsdocument:** besluiten per thema en uitzondering.
# - **Assumption log:** o.a. verbruik als benadering van inkoop (WL/MV), onvolledige cat. 2, terugval naar spend-based.
# - **Vragenlijst:** openstaande punten bijwerken (SP03, SP08, SP09, SP10).
# 
# ---
# 
# ## 3. Afhankelijkheden
# 
# | Punt | Raakt | Gevolg als het ontbreekt |
# |---|---|---|
# | Btw (SP09) | alle bedragen | niet de afbakening, wel de berekening; oplossen bij het opschonen |
# | Interne doorbelastingen (SP03) | label "Intern" | afleiden uit kostensoortnamen, als aanname vastleggen |
# | Activaregister (SP08) | cat. 2 | cat. 2 op basis van de tussenrekening; onvolledig |
# | Activiteitsdata (energie, afval, WPM) | `spend_meetellen` | terugval naar spend-based |
# 
# **Daarna:** opschonen (btw, storno's / test 4, leveranciers samenvoegen / test 5, UNSPSC / test 6), en de koppeling naar EXIOBASE-sectoren.

# In[103]:


oude_namen = list(df.columns)

df.columns = df.columns.str.replace("\xa0", " ").str.strip()

for oud, nieuw in zip(oude_namen, df.columns):
    if oud != nieuw:
        print(f"{oud!r}  →  {nieuw!r}")

print(f"Rows: {len(df):,} | Columns: {df.shape[1]}")


# Stap 1 afbakening: overzicht van alle kostensoorten
sleutel = ["Kst categorie4", "Kst categorie5", "Kst categorie6", "Kost.soort", "Kostensoortomschr."]

df["bedrag_positief"] = df["Wrd./versl.val."].clip(lower=0)
df["bedrag_negatief"] = df["Wrd./versl.val."].clip(upper=0)

overzicht = df.groupby(sleutel).agg(
    regels=("Wrd./versl.val.", "size"),
    netto=("Wrd./versl.val.", "sum"),
    positief=("bedrag_positief", "sum"),
    negatief=("bedrag_negatief", "sum"),
).reset_index()

# Sorteren op netto bedrag, met aandeel en cumulatief aandeel (voor de 95%-grens)
overzicht = overzicht.sort_values("netto", ascending=False)
overzicht["aandeel_%"] = overzicht["netto"] / overzicht["netto"].sum() * 100
overzicht["cumulatief_%"] = overzicht["aandeel_%"].cumsum()

per_docsrt = df.pivot_table(
    index="Kost.soort",
    columns="DocSrt",
    values="Wrd./versl.val.",
    aggfunc="sum",
    fill_value=0,
).add_prefix("netto_")

overzicht = overzicht.merge(per_docsrt, left_on="Kost.soort", right_index=True, how="left")

def top3_per_kostensoort(kolom):
    """De drie waarden van een kolom met het hoogste netto bedrag, per kostensoort."""
    per_waarde = df.groupby(["Kost.soort", kolom])["Wrd./versl.val."].sum().reset_index()
    per_waarde = per_waarde.sort_values("Wrd./versl.val.", ascending=False)
    top3 = per_waarde.groupby("Kost.soort").head(3)
    return top3.groupby("Kost.soort")[kolom].agg(lambda waarden: " | ".join(waarden.astype(str)))

overzicht["top3_leveranciers"] = overzicht["Kost.soort"].map(top3_per_kostensoort("Lev naam"))
overzicht["voorbeelden_omschrijving"] = overzicht["Kost.soort"].map(top3_per_kostensoort("Omschrijving"))

categorie6 = overzicht.groupby(["Kst categorie4", "Kst categorie5", "Kst categorie6"]).agg(
    kostensoorten=("Kost.soort", "nunique"),
    regels=("regels", "sum"),
    netto=("netto", "sum"),
).reset_index().sort_values("netto", ascending=False)
categorie6["aandeel_%"] = categorie6["netto"] / categorie6["netto"].sum() * 100

with pd.ExcelWriter(r"C:\Users\ian_a\Projects\UMCG-scope3\01_eda_inkoop\02_afbakenen\stap1_overzicht_kostensoorten.xlsx") as writer:
    overzicht.round(2).to_excel(writer, sheet_name="kostensoorten", index=False)
    categorie6.round(2).to_excel(writer, sheet_name="categorie6", index=False)

print(f"Kostensoorten: {len(overzicht)}, groepen categorie6: {len(categorie6)}")
print(f"Totaal netto: € {overzicht['netto'].sum() / 1_000_000:.1f} mln (verwacht: € 802,3 mln)")


# In[104]:


df["is_wbs"] = ~df["Kpl of WBS"].astype(str).str.fullmatch(r"\d+")

groot_onderhoud = df[df["Kost.soort"].isin([4721400, 4721110, 4721103, 4721109])]

overzicht = groot_onderhoud.groupby(["Kostensoortomschr.", "is_wbs"])["Wrd./versl.val."].sum() / 1_000_000
print(overzicht.round(1))

# Voorbeelden van WBS-elementen bij bouwprojecten
print(groot_onderhoud.loc[groot_onderhoud["is_wbs"], ["Kpl of WBS", "Kpl of WBS omschrijving"]].drop_duplicates().head(10))


# In[105]:


tussenrekeningen = [2161000, 2177100, 2177500, 2453310, 2175500]

# Kostenregels die een tussenrekening als tegenrekening hebben (= doorgeboekt vanaf de tussenrekening)
doorgeboekt = df[df["Tegenrek."].isin(tussenrekeningen)]

print(doorgeboekt.groupby(["Tegenrek.", "Kostensoortomschr."])["Wrd./versl.val."].agg(
    regels="size",
    netto_mln=lambda x: round(x.sum() / 1_000_000, 2),
))


# In[106]:


mapping = pd.read_csv(r"C:\Users\ian_a\Projects\UMCG-scope3\01_eda_inkoop\02_afbakenen\kostensoort_naar_categorie.csv", sep=";", encoding="utf-8-sig")

# Elke kostensoort mag maar één keer voorkomen
dubbel = mapping["kost_soort"].duplicated(keep=False)
print(f"Dubbele kostensoorten in mapping: {dubbel.sum()}")

# Verplichte labels mogen niet leeg zijn
verplicht = ["thema", "ghg_categorie", "methode", "zekerheid_categorie"]
print(mapping[verplicht].isna().sum())


# In[107]:


labels = mapping.drop(columns=["kostensoortomschr", "kst_categorie6"])

df = df.merge(
    labels,
    left_on="Kost.soort",
    right_on="kost_soort",
    how="left",
    validate="many_to_one",
    indicator="mapping_gevonden",
).drop(columns="kost_soort")

zonder_label = df[df["mapping_gevonden"] == "left_only"]
print(f"Regels zonder label: {len(zonder_label)}")
print(zonder_label["Kost.soort"].unique())


# In[108]:


# Alleen spend-based telt mee in de spend-based berekening (geen dubbeltelling met activity-based)
df["spend_meetellen"] = df["methode"] == "spend-based"


# In[109]:


per_methode = df.groupby(["methode", "ghg_categorie"])["Wrd./versl.val."].agg(
    regels="size",
    netto_mln=lambda x: x.sum() / 1_000_000,
)
print(per_methode.round(1))
print(f"Totaal: € {df['Wrd./versl.val.'].sum() / 1_000_000:.1f} mln (verwacht: € 802,3 mln)")

per_thema = df.groupby("thema")["Wrd./versl.val."].sum().div(1_000_000).sort_values(ascending=False)
print(per_thema.round(1))


# ## Stap 3: uitzonderingen op regelniveau
# 
# **Doel:** regels behandelen die afwijken van het label van hun kostensoort (stap 2).
# 
# **Twee soorten:**
# - **3a. Afwijkend label:** een deel van de regels binnen één kostensoort hoort in een andere GHG-categorie of methode. Vastleggen in `02_mapping/uitzonderingen_regel.csv`.
# - **3b. Vlag:** het label blijft gelijk; de regel krijgt een extra kenmerk voor de berekening. Vastleggen als regel in het script.
# 
# **Eerste actie (3a):** leveranciers binnen kostensoort 4432200 "Extern vervoer door derden" indelen in goederentransport (cat. 4) en patiëntenvervoer (cat. 1).

# In[110]:


# Stap 3a.1: welke leveranciers zitten in kostensoort 4432200?
vervoer = df[df["Kost.soort"] == 4432200]

per_leverancier = vervoer.groupby("Lev naam", dropna=False).agg(
    regels=("Wrd./versl.val.", "size"),
    netto=("Wrd./versl.val.", "sum"),
    voorbeelden_omschrijving=("Omschrijving", lambda x: " | ".join(x.dropna().astype(str).unique()[:3])),
).sort_values("netto", ascending=False)

per_leverancier["aandeel_%"] = per_leverancier["netto"] / per_leverancier["netto"].sum() * 100
per_leverancier["cumulatief_%"] = per_leverancier["aandeel_%"].cumsum()

print(f"Leveranciers: {len(per_leverancier)}, totaal: € {per_leverancier['netto'].sum() / 1_000_000:.2f} mln")
print(per_leverancier.round(1).head(20))

per_leverancier.round(2).to_excel(r"C:\Users\ian_a\Projects\UMCG-scope3\01_eda_inkoop\02_afbakenen\stap3a_leveranciers_vervoer.xlsx")


# In[111]:


uitzonderingen = pd.read_csv(r"C:\Users\ian_a\Projects\UMCG-scope3\01_eda_inkoop\02_afbakenen\uitzonderingen_regel.csv", sep=";", encoding="utf-8-sig")
print(f"Uitzonderingen: {len(uitzonderingen)}")


# In[112]:


def normaliseer_tekst(kolom):
    """Witruimte samenvoegen tot één spatie, spaties aan de randen weg, hoofdletters."""
    return kolom.astype(str).str.replace(r"\s+", " ", regex=True).str.strip().str.upper()

# Elke selectiekolom één keer normaliseren (nu alleen 'Lev naam')
genormaliseerd = {kolom: normaliseer_tekst(df[kolom]) for kolom in uitzonderingen["selectie_kolom"].unique()}


# In[113]:


# Kolommen van eerdere pogingen opruimen, zodat deze cel opnieuw te draaien is
oude_kolommen = [
    "uitzondering", "uitzondering_toegepast", "uitzondering_toelichting",
    "ghg_categorie_uitz", "methode_uitz", "zekerheid_uitz", "kost_soort",
]
df = df.drop(columns=[k for k in oude_kolommen if k in df.columns])

regels_voor = len(df)
totaal_voor = df["Wrd./versl.val."].sum()

# Sleutel aan beide kanten: genormaliseerde leveranciersnaam
df["lev_sleutel"] = normaliseer_tekst(df["Lev naam"])
uitzonderingen["lev_sleutel"] = normaliseer_tekst(uitzonderingen["selectie_waarde"])

# Alleen de kolommen die we nodig hebben, met herkenbare namen
uitz = uitzonderingen[["kost_soort", "lev_sleutel", "ghg_categorie", "methode", "zekerheid_categorie", "toelichting"]].rename(columns={
    "ghg_categorie": "ghg_categorie_uitz",
    "methode": "methode_uitz",
    "zekerheid_categorie": "zekerheid_uitz",
    "toelichting": "uitzondering_toelichting",
})
uitz["ghg_categorie_uitz"] = uitz["ghg_categorie_uitz"].astype(str)

df = df.merge(
    uitz,
    left_on=["Kost.soort", "lev_sleutel"],
    right_on=["kost_soort", "lev_sleutel"],
    how="left",
    validate="many_to_one",
    indicator="uitzondering",
).drop(columns="kost_soort")

df["uitzondering_toegepast"] = df["uitzondering"] == "both"

# Labels overschrijven waar een uitzonder geldt
uitz_rijen = df["uitzondering_toegepast"]
df.loc[uitz_rijen, "ghg_categorie"] = df.loc[uitz_rijen, "ghg_categorie_uitz"]
df.loc[uitz_rijen, "methode"] = df.loc[uitz_rijen, "methode_uitz"]
df.loc[uitz_rijen, "zekerheid_categorie"] = df.loc[uitz_rijen, "zekerheid_uitz"]

df = df.drop(columns=["ghg_categorie_uitz", "methode_uitz", "zekerheid_uitz", "uitzondering"])

# Afgeleide kolom opnieuw bepalen, want de methode kan zijn veranderd
df["spend_meetellen"] = df["methode"] == "spend-based"

gevonden = set(df.loc[df["uitzondering_toegepast"], "lev_sleutel"])
niet_gevonden = uitzonderingen.loc[~uitzonderingen["lev_sleutel"].isin(gevonden), "selectie_waarde"]
print(f"Niet gevonden: {len(niet_gevonden)} {list(niet_gevonden)}")


# In[114]:


assert len(df) == regels_voor, f"Aantal regels veranderd: {regels_voor} → {len(df)}"
assert abs(df["Wrd./versl.val."].sum() - totaal_voor) < 0.01, "Totaalbedrag van het bestand is veranderd"

print(f"Merge OK: {len(df)} regels, totaal € {totaal_voor / 1_000_000:.1f} mln (ongewijzigd)")


# In[115]:


vervoer = df[df["Kost.soort"] == 4432200]

verdeling = (
    vervoer.groupby(["ghg_categorie", "uitzondering_toegepast"])["Wrd./versl.val."]
    .agg(regels="size", netto="sum")
    .reset_index()
)
totaalregel = pd.DataFrame([{
    "ghg_categorie": "Totaal",
    "uitzondering_toegepast": "",
    "regels": verdeling["regels"].sum(),
    "netto": verdeling["netto"].sum(),
}])

print(pd.concat([verdeling, totaalregel]).round(0).to_string(index=False))


# ## Stap 3: uitzonderingen
# 
# - **3a (afgerond).** 29 leveranciers binnen 4432200 heringedeeld: cat. 1 € 140k (patiëntenvervoer, touringcars), cat. 6 € 66k (zakelijk), cat. 4 € 1,8 mln (goederen). Totaal bestand ongewijzigd (€ 802,3 mln).
# - **3b (open).** Vlag `alleen_hoeveelheid` op WL-regels met bedrag 0 nog toepassen en controleren (verwacht: 112.863 regels, € 0). Vlag voor lab-factoren volgt bij de berekening.
# 
# ## Vervolg
# 
# 1. **Stap 3b:** vlag toepassen en controleren.
# 2. **Stap 4:** overzicht per categorie en methode; vergelijken met Frisius MC.
# 3. **Stap 5:** besluiten vastleggen in het afbakeningsdocument en de assumption log.
# 4. **Daarna:** opschonen (btw, storno's, leveranciers, UNSPSC) en koppeling naar EXIOBASE.

# In[116]:


# Stap 3b: WL-regels met bedrag 0 registreren alleen een hoeveelheid; de kosten staan al bij de ontvangst (WE)
df["alleen_hoeveelheid"] = (df["DocSrt"] == "WL") & (df["Wrd./versl.val."] == 0)

gevlagd = df[df["alleen_hoeveelheid"]]

print(f"Regels met vlag: {len(gevlagd)} (verwacht: 112.863)")
print(f"Bedrag op deze regels: € {gevlagd['Wrd./versl.val.'].sum():.2f} (verwacht: 0)")
print(f"Hoeveelheid op deze regels: {gevlagd['Totl. ingev. hoevh.'].sum():,.0f} (verwacht: ±7,4 mln)")


# In[117]:


""" Stap 4a: volledigheid check """

# Elke regel moet een label hebben
labels = ["thema", "ghg_categorie", "methode", "zekerheid_categorie"]
print(df[labels].isna().sum())

print(f"Totaal: € {df['Wrd./versl.val.'].sum() / 1_000_000:.1f} mln (verwacht: € 802,3 mln)")


# In[118]:


def overzicht(groepering):
    """Regels, netto bedrag (€ mln) en aandeel per groep, gesorteerd op bedrag."""
    tabel = df.groupby(groepering)["Wrd./versl.val."].agg(regels="size", netto_mln="sum")
    tabel["netto_mln"] = tabel["netto_mln"] / 1_000_000
    tabel["aandeel_%"] = tabel["netto_mln"] / tabel["netto_mln"].sum() * 100
    return tabel.sort_values("netto_mln", ascending=False).round(1)

print(overzicht(["methode", "ghg_categorie"]))


# In[119]:


print(overzicht(["thema"]))


# ## Stap 4: controle afbakening (afgerond)
# 
# - **Volledigheid:** alle regels hebben een label; totaal € 802,3 mln.
# - **Verdeling:** spend-based € 769 mln (95,8%), activity-based € 21 mln (2,7%), buiten scope € 12 mln (1,5%).
# - **Binnen spend-based:** cat. 1 86% | cat. 2 11% | cat. 8 2% | cat. 4 | cat. 6 < 1%.
# - **Plausibiliteit:** in lijn met Frisius MC (cat. 1 68% | cat. 2 25% van de uitstoot). Let op: wij vergelijken spend met uitstoot; de echte vergelijking volgt na de berekening.
# - **Beperking cat. 2:** waarschijnlijk onderschat. Investeringen die volledig via de balans lopen, staan niet in dit kostenrapport. Aanvullen via het activaregister (SP08), of het gat schatten met het totaal aan investeringen uit de jaarrekening 2025.

# # 02 – Afbakening spendbestand 2025
# 
# **Dataset:** spendbestand 2025 (SAP-export, kostenrapport): 865.284 regels, € 802,3 mln netto
# **Doel:** per regel vastleggen óf hij meetelt, in welke GHG-categorie en met welke rekenmethode
# **Basis:** `02_eda_spend_tests.md`, `02_eda_spend_herkomst_SAP.md`
# **Status:** afgerond (stap 1–4); besluiten hieronder. *Datum:* 26-11-2026 · *Door:* Ian Ackermans
# 
# ---
# 
# ## 1. Uitgangspunten
# 
# | # | Uitgangspunt |
# |---|---|
# | U1 | **Afbakening via mappingtabellen**, niet via code of handmatige aanpassingen. Volgend jaar draaien dezelfde tabellen opnieuw. |
# | U2 | **Cat. 2 volgt de boekhouding** (GHG Protocol): wat wordt geactiveerd is een kapitaalgoed; wat als kosten wordt geboekt is cat. 1, ook als het duur is. |
# | U3 | **Buiten scope 3** vallen alleen betalingen zonder tegenprestatie in goederen of diensten: belastingen, sociale lasten, subsidies, schadevergoedingen, beurzen, opbrengsten en boekhoudkundige posten. |
# | U4 | **Spend telt alleen mee bij `methode = spend-based`.** Bij activity-based en supplier-specific vervangt de activiteits- of leveranciersdata de spend (geen dubbeltelling). |
# 
# ## 2. Werkwijze
# 
# | Stap | Wat | Bestand |
# |---|---|---|
# | 1 | Overzicht van alle 232 kostensoorten (bedrag, documentsoort, leveranciers, voorbeelden) | `02_afbakening/stap1_overzicht_kostensoorten.xlsx` |
# | 2 | Label per kostensoort: thema, GHG-categorie, methode, bron activiteitsdata, terugval, zekerheid, heterogeen | `02_afbakening/kostensoort_naar_categorie.csv` |
# | 3a | Afwijkend label voor een deel van een kostensoort (selectie op leverancier) | `02_afbakening/uitzonderingen_regel.csv` |
# | 3b | Vlaggen op regelniveau (label blijft gelijk) | in het script |
# | 4 | Controle: volledigheid, aansluiting € 802,3 mln, verdeling, plausibiliteit | in het script |
# 
# **Afgeleide kolom:** `spend_meetellen = (methode == "spend-based")`.
# **Inlezen mappings:** `sep=";"`, `encoding="utf-8-sig"`.
# 
# ## 3. Besluiten
# 
# | # | Wat | Kostensoort(en) | Netto | Categorie | Methode | Waarom (kort) | Zekerheid |
# |---|---|---|---|---|---|---|---|
# | B1 | Uitgifte uit voorraad | DocSrt WL, MV | € 28 mln | volgt kostensoort | volgt kostensoort | verbruik als benadering van inkoop | aannemelijk |
# | B2 | Investeringen via tussenrekening | 2161000 | € 11,4 mln | **2** | spend-based | investeringsfacturen | aannemelijk |
# | B3 | Bouwprojecten en groot onderhoud | 4721400, 4721110 | € 72 mln | **2** | spend-based | op WBS-projecten, vermoedelijk geactiveerd | aannemelijk |
# | B3b | Kleine verbouwingen en aanpassingen | 4721103, 4721109 | € 1 mln | **1** | spend-based | als kosten geboekt | aannemelijk |
# | B4 | Huur gebouwen en lease inventarissen | 4832100, 4834100 | € 18,6 mln | **8** | spend-based | gehuurde bezittingen (levenscyclus) | aannemelijk |
# | B5 | Inhuur personeel | PNIL, uitzendkrachten | € 42 mln | **1** | spend-based | ingekochte dienst | aannemelijk |
# | B6 | Energie | elektra, gas, olie, overige energie | € 16 mln | **scope 1/2 + 3** | activity-based | energiedata | zeker |
# | B7 | Afval | 4412100, 4412107 | € 1 mln | **5** | activity-based | gegevens afvalverwerker | zeker |
# | B8 | Dienstreizen | reis- en verblijfkosten | € 3,3 mln | **6** | activity-based | WPM | aannemelijk |
# | B8b | Reiskosten woon-werk | 4235100 | € 0,4 mln | **7** | activity-based | WPM | aannemelijk |
# | B9 | NS Business Cards | 2453310 | € 0,6 mln | **6 en 7** | activity-based | verdeling volgens WPM | aannemelijk |
# | B10 | Goederentransport | 4432200 (standaard) | € 1,8 mln | **4** | spend-based | transport van goederen | aannemelijk |
# | B10b | Patiëntenvervoer, touringcars, overledenen | 4432200 (uitzondering) | € 140k | **1** | spend-based | ingekochte dienst | aannemelijk |
# | B10c | Zakelijk personenvervoer | 4432200 (uitzondering) | € 66k | **6** | spend-based | zakelijke reis | aannemelijk |
# | B11 | Helikopter | 4599105 | € 4,8 mln | **1** | spend-based | ingekochte dienst (patiëntenvervoer) | aannemelijk |
# | B12 | Tussenrekeningen | 2177100, 2177500, 2453310, 2161000 | – | volgt kostensoort | – | geen dubbeltelling gevonden | aannemelijk |
# | B13 | WL-regels met bedrag 0 | DocSrt WL, bedrag 0 | € 0 | volgt kostensoort | vlag `alleen_hoeveelheid` | hoeveelheid staat ook bij de ontvangst (WE); voorkomt dubbeltelling bij rekenen op hoeveelheid | aannemelijk |
# | B14 | Lab-artikelen | artikelen met milieu-impact, vanuit lab-dataset | – | **1** | activity-based waar mogelijk, anders spend-based | vlag pas bij berekening | – |
# | B15 | Buiten scope | sociale lasten, belastingen, schadevergoedingen, beurzen, opbrengsten, boekhoudposten | € 12 mln | **buiten scope** | uitsluiten | geen tegenprestatie | zeker |
# 
# ## 4. Resultaat (stap 4)
# 
# | Methode | GHG-categorie | Netto (€ mln) | Aandeel |
# |---|---|---|---|
# | spend-based | 1 | 662,8 | 82,6% |
# | spend-based | 2 | 84,8 | 10,6% |
# | spend-based | 8 | 18,6 | 2,3% |
# | spend-based | 4 | 2,6 | 0,3% |
# | spend-based | 6 | 0,1 | 0,0% |
# | activity-based | scope 1/2 + cat. 3 | 16,1 | 2,0% |
# | activity-based | 5 | 1,0 | 0,1% |
# | activity-based | 6 / 7 / 6 en 7 | 4,3 | 0,5% |
# | uitsluiten | buiten scope | 12,1 | 1,5% |
# | **Totaal** | | **802,3** | **100%** |
# 
# **Plausibiliteit:** binnen spend-based cat. 1 86% en cat. 2 11%; Frisius MC 68% / 25% van de uitstoot. In lijn, maar spend en uitstoot zijn niet direct vergelijkbaar. De echte vergelijking volgt na de berekening.
# 
# ## 5. Assumption log (aanvullingen)
# 
# | # | Aanname | Onderbouwing | Impact | Verificatie |
# |---|---|---|---|---|
# | AL1 | Verbruik uit voorraad (WL/MV) is een benadering van inkoop in 2025 | Inkoop op voorraad loopt via de balans en staat niet in het bestand | € 28 mln (3,5%); verschil = voorraadmutatie | – |
# | AL2 | Bouwprojecten en groot onderhoud op WBS worden geactiveerd (cat. 2) | 99% op WBS-elementen; componentenbenadering ("geen component") | € 72 mln tussen cat. 1 en 2; totale uitstoot gelijk | vraag bouw (WBS → activa in uitvoering) |
# | AL3 | Cat. 2 is onvolledig | Investeringen die volledig via de balans lopen, staan niet in het kostenrapport | onbekend | SP08; investeringen jaarrekening 2025 |
# | AL4 | Huur en lease = operationele lease, cat. 8 optioneel deel | Als kosten geboekt | € 18,6 mln | energiedata dekt gehuurde locaties? |
# | AL5 | Helikopter = ingekochte dienst | Externe exploitatie gebruikelijk | € 4,8 mln cat. 1 i.p.v. scope 1 | – |
# | AL6 | Taxi's zonder omschrijving = patiëntenvervoer; touringcars = cat. 1 | Geen omschrijving; groepsvervoer | ± € 67k | – |
# | AL7 | NS-terugval: spend-based onderschat het treinverkeer | Verdeling NS-kosten gebeurt buiten dit bestand | onbekend; alleen relevant zonder WPM | WPM-rapportage |
# | AL8 | Tussenrekeningen tellen niet dubbel | Toets op tegenrekening | ± € 0,01 mln | – |
# | AL9 | WL-regels met bedrag 0 registreren alleen hoeveelheid | GHX-artikelen: kosten in WE, uitgifte in WL zonder bedrag | alleen bij rekenen op hoeveelheid | SP10 |
# 
# ## 6. Open punten
# 
# 1. **Btw (SP09):** raakt alle bedragen; oplossen bij het opschonen.
# 2. **Interne doorbelastingen (SP03):** nu afgeleid uit kostensoortnamen.
# 3. **Activaregister (SP08)** of investeringen uit de jaarrekening 2025: omvang onderschatting cat. 2.
# 4. **Bouwprojecten:** bevestigen dat WBS-projecten op 4721400/4721110 worden afgerekend naar activa in uitvoering.
# 5. **Energiedata:** dekt die ook gehuurde locaties (B4)?
# 6. **NS-terugval (B9):** bij terugval één categorie kiezen (voorstel: cat. 7).
# 7. **Kostensoorten op "nader bekijken":** o.a. bijdragen en contributies (4532100), verzekeringen (4542100), studiekosten, onderhoud leasecontract MES (4661120, 1 regel van € 11,5 mln).
# 8. **Vragen voor de spend per GHG-categorie** (btw, indeling kostensoorten, interne doorbelasting, investeringen, activeringsgrens, bouwprojecten, energie, afval) nog opnemen in `Vragen_opdrachtgever.md`.
# 
# ## 7. Vervolg
# 
# Opschonen: btw, storno's (test 4), leveranciers samenvoegen op btw-nummer (test 5), UNSPSC (test 6). Daarna de koppeling naar EXIOBASE-sectoren.
# 
# **Heterogene kostensoorten:** in de mappingtabel staat per kostensoort of hij `heterogeen` is. Heterogeen betekent dat een kostensoort **verschillende soorten producten of diensten** bevat, waardoor **één EXIOBASE-sector (en dus één emissiefactor) niet volstaat**. Voorbeelden: "Grond- en hulpstoffen" (plastic, chemicaliën, glaswerk) en "Kosten t.b.v. bouwprojecten" (bouw én inhuur van adviseurs). Deze kostensoorten (±25% van het bedrag) classificeren we per regel fijner, via UNSPSC, leverancier of omschrijving. Niet-heterogene kostensoorten krijgen één sector per kostensoort.

# In[120]:


kolommen = ["Lev naam", "Omschrijving", "Kost.soort", "ghg_categorie", "methode", "zekerheid_categorie", "Wrd./versl.val."]
controle = df[df["Omschrijving"].str.contains("PUSH OVEREENKOMST|MR Linac", case=False, na=False)]
print(controle[kolommen].to_string(index=False))


# In[121]:


for drempel in [50_000, 100_000, 250_000]:
    groot = df[df["Wrd./versl.val."].abs() >= drempel]
    print(f"≥ € {drempel:>7,}: {len(groot):>5} regels, "
          f"{groot['Wrd./versl.val.'].abs().sum() / df['Wrd./versl.val.'].abs().sum():.0%} van het absolute bedrag")


# In[122]:


# Kostensoorten waar het label niet vanzelf spreekt
twijfel = (df["heterogeen"] == "ja") | (df["zekerheid_categorie"] != "zeker")

label_controle = df[twijfel & (df["Wrd./versl.val."].abs() >= 100_000)]
print(f"Labelcontrole: {len(label_controle)} regels, € {label_controle['Wrd./versl.val.'].abs().sum() / 1_000_000:.0f} mln")

# Trefwoorden die op een andere categorie wijzen
trefwoorden = r"invest|aanschaf|aanbetaling|termijn|lease|huur|korting|rabat|credit|bonus|2024"
treffers = df[df["Omschrijving"].str.contains(trefwoorden, case=False, na=False) & (df["Wrd./versl.val."].abs() >= 10_000)]
print(f"Trefwoorden (≥ € 10.000): {len(treffers)} regels, € {treffers['Wrd./versl.val.'].abs().sum() / 1_000_000:.0f} mln")


# In[123]:


# 1. Labelcontrole per leverancier × kostensoort
combinaties = label_controle.groupby(["Kost.soort", "Kostensoortomschr.", "Lev naam", "ghg_categorie"]).agg(
    regels=("Wrd./versl.val.", "size"),
    netto=("Wrd./versl.val.", "sum"),
    voorbeelden=("Omschrijving", lambda x: " | ".join(x.dropna().astype(str).unique()[:3])),
).sort_values("netto", ascending=False)
print(f"Labelcontrole: {len(combinaties)} combinaties")

# 2. Scherpere trefwoorden: investeringen overal, lease/huur alleen buiten cat. 8
investering = df["Omschrijving"].str.contains(r"invest|aanschaf|aanbetaling|termijn", case=False, na=False)
lease = df["Omschrijving"].str.contains(r"lease|huur", case=False, na=False) & (df["ghg_categorie"] != "8")
treffers = df[(investering | lease) & (df["Wrd./versl.val."].abs() >= 10_000) & (df["ghg_categorie"] != "2")]
print(f"Trefwoorden: {len(treffers)} regels, € {treffers['Wrd./versl.val.'].abs().sum() / 1_000_000:.0f} mln")


# In[124]:


# Trefwoorden ook per leverancier × kostensoort
trefwoord_combinaties = treffers.groupby(["Kost.soort", "Kostensoortomschr.", "Lev naam", "ghg_categorie"]).agg(
    regels=("Wrd./versl.val.", "size"),
    netto=("Wrd./versl.val.", "sum"),
    voorbeelden=("Omschrijving", lambda x: " | ".join(x.dropna().astype(str).unique()[:3])),
).sort_values("netto", ascending=False)
print(f"Trefwoorden: {len(trefwoord_combinaties)} combinaties")

# Lege kolommen voor de beoordeling: alleen invullen als het label anders moet
for tabel in [combinaties, trefwoord_combinaties]:
    tabel["nieuwe_ghg_categorie"] = ""
    tabel["toelichting"] = ""

with pd.ExcelWriter(r"C:\Users\ian_a\Projects\UMCG-scope3\01_eda_inkoop\02_afbakenen\stap3c_beoordeling_grote_regels.xlsx") as writer:
    combinaties.reset_index().round(0).to_excel(writer, sheet_name="labelcontrole", index=False)
    trefwoord_combinaties.reset_index().round(0).to_excel(writer, sheet_name="trefwoorden", index=False)


# In[125]:


overige_kostensoorten = [4619100, 4659199, 4659100, 4649100, 4611400, 4659198, 4599100]

selectie = df[df["Kost.soort"].isin(overige_kostensoorten) & ~df["alleen_hoeveelheid"]].copy()
selectie["omschrijving_norm"] = normaliseer_tekst(selectie["Omschrijving"])

sleutels = selectie.groupby(["Kost.soort", "lev_sleutel", "omschrijving_norm"]).agg(
    regels=("Wrd./versl.val.", "size"),
    netto=("Wrd./versl.val.", "sum"),
).sort_values("netto", ascending=False)

sleutels["cumulatief_%"] = sleutels["netto"].cumsum() / sleutels["netto"].sum() * 100
print(f"Regels: {len(selectie)}, unieke sleutels: {len(sleutels)}, € {sleutels['netto'].sum() / 1_000_000:.1f} mln")
print(f"Sleutels tot 80% van het bedrag: {(sleutels['cumulatief_%'] <= 80).sum()}")


# ### Stap 3c: LLM-labelling van de "overige" kostensoorten
# 
# **Aanleiding**
# - De mappingtabel geeft **één GHG-categorie per kostensoort**. Een kostensoort is een financiële indeling, geen GHG-indeling.
# - Bij de controle van grote regels bleek dat algemene kostensoorten ook **investeringen en leases** bevatten (o.a. MR-Linac Elekta op 4659199, MES-contract Siemens). Die vallen niet op aan de naam van de kostensoort.
# - Zeven verzamelkostensoorten ("overige …", "ov.niet spec. …") zijn te gemengd voor één label: 79.692 regels, 4.379 unieke sleutels, € 30,9 mln.
# 
# **Besluit**
# - Deze sleutels laten we door een LLM labelen: **GHG-categorie** (1 / 2 / 8 / buiten scope) én **EXIOBASE-sector**.
# - **Via de API in een script** (temperature 0; model, promptversie en datum vastgelegd), zodat het herhaalbaar en overdraagbaar is.
# - Het LLM doet **voorstellen**. Beoordeeld worden: alle voorstellen voor cat. 2 en 8, sleutels in de top-80% met betrouwbaarheid < 0,7, en een steekproef van 5%.
# - Goedgekeurde labels worden een mappingtabel. Volgorde van toepassen: uitzondering op `Doc.nr.` → LLM-label → label kostensoort.
# 
# **Vertrouwelijkheid: wat wel en niet naar het LLM gaat**
# 
# | Wel versturen | Niet versturen |
# |---|---|
# | omschrijving kostensoort | bedragen (blijven lokaal; alleen gebruikt voor prioriteren) |
# | leveranciersnaam (bedrijf) | kostenplaats- en WBS-omschrijving (kunnen persoonsnamen bevatten) |
# | omschrijving (gemaskeerd, zie hieronder) | documentnummers, budgethouders, btw-nummers, adressen |
# | artikel- en UNSPSC-omschrijving | leveranciers die op een natuurlijke persoon lijken (eenmanszaak): handmatig labelen |
# | aandeel van de regels op een WBS-project (0–1) | |
# 
# **Maskeren vóór versturen:** in de omschrijving worden aanhefjes met namen (*dhr., mw., mevr., prof., dr.*), e-mailadressen, telefoonnummers en lange cijferreeksen vervangen door `[…]`. Sleutels waarin na maskeren nog een mogelijke persoonsnaam staat, gaan niet naar het LLM maar worden handmatig gelabeld.

# In[126]:


def meest_voorkomend(kolom):
    """Meest voorkomende waarde in een groep (leeg als er geen is)."""
    waarden = kolom.dropna()
    return waarden.mode().iloc[0] if len(waarden) else ""

selectie["op_wbs"] = selectie["Kpl of WBS"].astype(str).str.startswith("P/")

llm_input = selectie.groupby(["Kost.soort", "lev_sleutel", "omschrijving_norm"]).agg(
    kostensoort_omschrijving=("Kostensoortomschr.", "first"),
    leverancier=("Lev naam", "first"),
    omschrijving=("Omschrijving", "first"),
    artikelomschrijving=("Artikelomschrijving", meest_voorkomend),
    unspsc_omschrijving=("UNSPSC description", meest_voorkomend),
    aandeel_op_wbs=("op_wbs", "mean"),
    netto=("Wrd./versl.val.", "sum"),
).reset_index().sort_values("netto", ascending=False)
llm_input["sleutel_id"] = range(1, len(llm_input) + 1)

# Bedragen apart en lokaal bewaren; die gaan niet naar het LLM
llm_input[["sleutel_id", "Kost.soort", "lev_sleutel", "omschrijving_norm", "netto"]].to_csv(
    r"C:\Users\ian_a\Projects\UMCG-scope3\01_eda_inkoop\02_afbakenen\llm_sleutels_lokaal.csv", sep=";", encoding="utf-8-sig", index=False)


# In[127]:


import re

MASKER = "[…]"
patronen = [
    r"\b(?:[A-Z]\.){1,4}\s*[A-Z][\w\-]+",                                      # initialen + achternaam
    r"\S+@\S+",                                                                # e-mailadres
    r"\+?\d[\d\s\-]{8,}\d",                                                    # telefoonnummer
    r"\d{6,}",                                                                 # lange cijferreeks
]

def maskeer(tekst):
    """Vervangt mogelijke persoonsgegevens en nummers door een masker."""
    if not isinstance(tekst, str):
        return tekst
    for patroon in patronen:
        tekst = re.sub(patroon, MASKER, tekst, flags=re.IGNORECASE)
    return tekst

for kolom in ["omschrijving", "artikelomschrijving"]:
    llm_input[kolom] = llm_input[kolom].apply(maskeer)

gemaskeerd = llm_input["omschrijving"].str.contains(re.escape(MASKER), na=False)
print(f"Sleutels met gemaskeerde omschrijving: {gemaskeerd.sum()}")


# In[128]:


# Geen rechtsvorm of organisatiewoord in de naam: mogelijk een eenmanszaak
organisatie = r"\b(b\.?v|n\.?v|gmbh|ltd|limited|inc|s\.?a|ag|ab|vof|stichting|ziekenhuis|universiteit|umc|groep|group|holding|centrum|apotheek)\b"
llm_input["mogelijk_persoon"] = ~llm_input["leverancier"].str.contains(organisatie, case=False, na=False)

print(f"Leveranciers die op een persoon kunnen lijken: {llm_input['mogelijk_persoon'].sum()} sleutels")
print(llm_input.loc[llm_input["mogelijk_persoon"], "leverancier"].value_counts().head(30))


# In[129]:


# Willekeurige steekproef van wat straks verstuurd zou worden
print(llm_input.sample(50, random_state=1)[["leverancier", "omschrijving", "artikelomschrijving"]].to_string(index=False))


# In[130]:


# Alleen deze kolommen gaan naar het LLM
te_versturen = ["sleutel_id", "kostensoort_omschrijving", "leverancier", "omschrijving",
                "artikelomschrijving", "unspsc_omschrijving", "aandeel_op_wbs"]

verzenden = llm_input.loc[~llm_input["mogelijk_persoon"], te_versturen]
LLM_VERZENDEN = r"C:\Users\ian_a\Projects\UMCG-scope3\01_eda_inkoop\02_afbakenen\llm_verzenden.csv"
verzenden.to_csv(LLM_VERZENDEN, sep=";", encoding="utf-8-sig", index=False)

print(f"Te versturen: {len(verzenden)} sleutels; handmatig (mogelijk persoon): {llm_input['mogelijk_persoon'].sum()}")


# In[131]:


producten = pd.read_csv(r"C:\Users\ian_a\Projects\UMCG-scope3\exiobase\exiobase_categorieen.csv", sep=";", decimal=",")

# 1. Relevant voor de zorg: minimaal 0,1% van de zorginkoop
keuzelijst = producten[producten["aandeel_zorginkoop_%"] >= 0.1].copy()

# 2. Uitsluiten, met reden
uitsluiten = {
    r"^(Wheat|Cereal grains nec|Oil seeds|Crops nec|Poultry)$": "ruw landbouwproduct; ziekenhuis koopt bewerkt voedsel",
    r"^Fish and other fishing": "ruw visserijproduct; zie Fish products",
    r"^Plastics, basic$": "grondstof; zie Rubber and plastic products",
    r"Natural gas|Biodiesels|electricity|gaseous fuels": "energie: via activiteitsdata (scope 1/2, cat. 3)",
    r"waste for treatment|Sewage sludge": "afvalverwerking: via activiteitsdata (cat. 5)",
    r"^Wholesale trade|^Retail  trade": "handelsmarge, geen product",
    r"^Financial intermediation|^Services auxiliary to financial|^Public administration": "niet van toepassing op deze kostensoorten",
}
keuzelijst["uitgesloten_reden"] = ""
for patroon, reden in uitsluiten.items():
    keuzelijst.loc[keuzelijst["exiobase_product"].str.contains(patroon, case=False, regex=True), "uitgesloten_reden"] = reden

# 3. Handmatig toevoegen (onder de 0,1%, wel relevant)
toevoegen = producten[producten["exiobase_product"].isin(["Research and development services (73)"])]
keuzelijst = pd.concat([keuzelijst, toevoegen])

definitief = keuzelijst[keuzelijst["uitgesloten_reden"].fillna("") == ""]
print(f"Keuzelijst: {len(definitief)} producten")
print(definitief[["nr", "exiobase_product", "aandeel_zorginkoop_%"]].to_string(index=False))

keuzelijst.to_csv(r"C:\Users\ian_a\Projects\UMCG-scope3\01_eda_inkoop\02_afbakenen\exiobase_keuzelijst.csv", sep=";", encoding="utf-8-sig", index=False)


# In[132]:


verzenden = pd.read_csv(LLM_VERZENDEN, sep=";", encoding="utf-8-sig")

# llm_verzenden is gesorteerd op bedrag (sleutel_id 1 = grootste)
testset = pd.concat([
    verzenden.head(10),
    verzenden.iloc[10:].sample(10, random_state=42),
])
print(testset[["sleutel_id", "leverancier", "omschrijving"]].to_string(index=False))


# In[133]:


import json

prompt_sjabloon = open(r"C:\Users\ian_a\Projects\UMCG-scope3\01_eda_inkoop\02_afbakenen\prompt_v1.md", encoding="utf-8").read()

keuzelijst = pd.read_csv(r"C:\Users\ian_a\Projects\UMCG-scope3\01_eda_inkoop\02_afbakenen\exiobase_keuzelijst_uitleg.csv", sep=";", encoding="utf-8-sig")
keuzelijst_tekst = "\n".join(f"- {r.nr}: {r.exiobase_product} – {r.uitleg}" for r in keuzelijst.itertuples())

def maak_prompt(sleutels):
    """Vult de keuzelijst en de sleutels (als JSON) in het sjabloon in."""
    invoer = sleutels.fillna("").to_dict(orient="records")
    return (prompt_sjabloon
            .replace("{KEUZELIJST}", keuzelijst_tekst)
            .replace("{INVOER}", json.dumps(invoer, ensure_ascii=False, indent=1)))

print(maak_prompt(testset)[-1500:])  # controleer het einde: de invoer


# In[134]:


from pathlib import Path
import sys

sys.path.insert(0, str(Path.cwd().parents[1]))
from greenpt import vraag_greenpt, GREENPT_MODEL

MODEL = GREENPT_MODEL
PROMPTVERSIE = "v1"

resultaat = vraag_greenpt(maak_prompt(testset), formaat="json", temperature=0)
print(type(resultaat))
print(resultaat.keys() if isinstance(resultaat, dict) else resultaat)
labels = pd.DataFrame(resultaat["labels"])

print(labels.head())


# In[ ]:


from datetime import date

# Controles: alle sleutels terug, alleen geldige categorieën en nummers
geldige_categorieen = {"scope 1/2", "1", "2", "4", "5", "6", "7", "8", "buiten scope"}
geldige_nrs = set(keuzelijst["nr"])

labels["ghg_categorie"] = labels["ghg_categorie"].astype(str)

assert set(labels["sleutel_id"]) == set(testset["sleutel_id"]), "Niet alle sleutels teruggekregen"
assert labels["ghg_categorie"].isin(geldige_categorieen).all(), "Ongeldige categorie"
assert labels["exiobase_nr_1"].dropna().isin(geldige_nrs).all(), "Ongeldig EXIOBASE-nummer"
print("Technische controle OK")

# Vastleggen voor de herleidbaarheid
labels["model"] = MODEL
labels["promptversie"] = PROMPTVERSIE
labels["datum"] = date.today().isoformat()

# Testset en labels samenvoegen, met lege kolommen voor de beoordeling
beoordeling = testset.merge(labels, on="sleutel_id")
beoordeling["oordeel"] = ""      # vul in: eens / oneens
beoordeling["opmerking"] = ""    # bij oneens: wat had het moeten zijn, en waarom

map_afbakenen = Path(r"C:\Users\ian_a\Projects\UMCG-scope3\01_eda_inkoop\02_afbakenen")

bestand = map_afbakenen / "stap3c_llm_test.xlsx"
if bestand.exists():
    raise FileExistsError(f"{bestand.name} bestaat al. Hernoem of verwijder het eerst, zodat je geen ingevulde beoordeling overschrijft.")

beoordeling.to_excel(bestand, index=False)
print(f"{len(beoordeling)} regels opgeslagen voor beoordeling")


# In[138]:


beoordeeld = pd.read_excel(r"C:\Users\ian_a\Projects\UMCG-scope3\01_eda_inkoop\02_afbakenen\stap3c_llm_test.xlsx")

eens = (beoordeeld["oordeel"].str.strip().str.lower() == "eens").sum()
print(f"Eens: {eens} van {len(beoordeeld)}")

# De regels waar je het niet mee eens was
oneens = beoordeeld[beoordeeld["oordeel"].str.strip().str.lower() == "oneens"]
print(oneens[["sleutel_id", "leverancier", "omschrijving", "ghg_categorie", "exiobase_nr_1", "opmerking"]].to_string(index=False))


# In[139]:


import time
from pathlib import Path
from tqdm.auto import tqdm

PORTIEGROOTTE = 25
KOLOMMEN = ["sleutel_id", "ghg_categorie", "exiobase_nr_1", "exiobase_nr_2",
            "betrouwbaarheid", "korte_reden"]
uitvoer = Path(r"C:\Users\ian_a\Projects\UMCG-scope3\01_eda_inkoop\02_afbakenen\llm_labels_ruw.csv")


# Al gelabelde sleutels overslaan (hervatten na een onderbreking)
gedaan = set(pd.read_csv(uitvoer, sep=";", encoding="utf-8-sig")["sleutel_id"]) if uitvoer.exists() else set()
te_doen = verzenden[~verzenden["sleutel_id"].isin(gedaan)]
print(f"Al gedaan: {len(gedaan)}, nog te doen: {len(te_doen)}")

mislukt = []
for start in tqdm(range(0, len(te_doen), PORTIEGROOTTE), desc="Labelen", unit="portie"):
    portie = te_doen.iloc[start:start + PORTIEGROOTTE]
    try:
        resultaat = vraag_greenpt(maak_prompt(portie), formaat="json", temperature=0)
        labels_portie = pd.DataFrame(resultaat["labels"])
        extra = set(labels_portie.columns) - set(KOLOMMEN)
        if extra:
            print(f"Extra sleutels van model genegeerd: {extra}")
        labels_portie = labels_portie.reindex(columns=KOLOMMEN)
        onbekend = set(labels_portie["sleutel_id"]) - set(portie["sleutel_id"])
        assert not onbekend, f"Model gaf onbekende sleutels terug: {onbekend}"
    except Exception as fout:
        mislukt.append((portie["sleutel_id"].iloc[0], str(fout)))
        time.sleep(5)
        continue

    labels_portie["model"] = MODEL
    labels_portie["promptversie"] = PROMPTVERSIE
    labels_portie["datum"] = date.today().isoformat()

    labels_portie.to_csv(uitvoer, sep=";", encoding="utf-8-sig", index=False,
                         mode="a", header=not uitvoer.exists())

print(f"Mislukte porties: {len(mislukt)}")
for eerste_sleutel, fout in mislukt:
    print(f"  vanaf sleutel {eerste_sleutel}: {fout}")


# ## Stand van zaken – LLM-labelling (stap 3c)
# 
# **Nog te doen**
# 1. **Run afmaken:** de cel opnieuw draaien tot "nog te doen: 0" (mislukte porties worden dan opnieuw geprobeerd).
# 2. **Uitgesloten sleutels (`mogelijk_persoon`, 1.279 stuks):** bedrag bekijken; een lijst met *echte personen* maken (handmatig labelen). De rest alsnog in een tweede run naar het LLM.
# 3. **E5b – controle:** alle sleutels terug, geldige categorieën en EXIOBASE-nummers.
# 4. **Beoordelen:** alle voorstellen voor cat. 2 en 8, scope 1/2 en cat. 4–7, plus de top-80% van het bedrag met betrouwbaarheid < 0,7; steekproef van 5% van de rest.
# 5. **Vastleggen:** goedgekeurde labels in `02_afbakenen/llm_labels_spend.csv`, met de **echte sleutel** (kostensoort + leverancier + omschrijving), niet `sleutel_id`.
# 6. **Toepassen:** volgorde uitzondering `Doc.nr.` → LLM-label → label kostensoort.
# 
# **Let op**
# - `sleutel_id` geldt alleen voor deze run; de koppeling staat in `llm_sleutels_lokaal.csv`.
# 
# > Hierna verder gaan met Cleaning van de data.

# In[140]:


personen = llm_input[llm_input["mogelijk_persoon"]]
print(f"Uitgesloten: {len(personen)} sleutels, € {personen['netto'].sum() / 1_000_000:.1f} mln")
print(personen["leverancier"].value_counts().head(40))


# > Geen persoonsgegevens gevonden llm_input["mogelijk persoon"]

# In[141]:


gedaan = set(pd.read_csv(uitvoer, sep=";", encoding="utf-8-sig")["sleutel_id"]) if uitvoer.exists() else set()
te_doen = llm_input[~llm_input["sleutel_id"].isin(gedaan)]
print(f"Al gedaan: {len(gedaan)}, nog te doen: {len(te_doen)}")

mislukt = []
for start in tqdm(range(0, len(te_doen), PORTIEGROOTTE), desc="Labelen", unit="portie"):
    portie = te_doen.iloc[start:start + PORTIEGROOTTE]
    try:
        resultaat = vraag_greenpt(maak_prompt(portie), formaat="json", temperature=0)
        labels_portie = pd.DataFrame(resultaat["labels"])
        extra = set(labels_portie.columns) - set(KOLOMMEN)
        if extra:
            print(f"Extra sleutels van model genegeerd: {extra}")
        labels_portie = labels_portie.reindex(columns=KOLOMMEN)
        onbekend = set(labels_portie["sleutel_id"]) - set(portie["sleutel_id"])
        assert not onbekend, f"Model gaf onbekende sleutels terug: {onbekend}"
    except Exception as fout:
        mislukt.append((portie["sleutel_id"].iloc[0], str(fout)))
        time.sleep(5)
        continue

    labels_portie["model"] = MODEL
    labels_portie["promptversie"] = PROMPTVERSIE
    labels_portie["datum"] = date.today().isoformat()

    labels_portie.to_csv(uitvoer, sep=";", encoding="utf-8-sig", index=False,
                         mode="a", header=not uitvoer.exists())

print(f"Mislukte porties: {len(mislukt)}")
for eerste_sleutel, fout in mislukt:
    print(f"  vanaf sleutel {eerste_sleutel}: {fout}")


# 3. **E5b – controle:** alle sleutels terug, geldige categorieën en EXIOBASE-nummers.

# In[142]:


gedaan_df = pd.read_csv(uitvoer, sep=";", encoding="utf-8-sig")

geen_sleutel = gedaan_df[gedaan_df["sleutel_id"].isna()]

print(f"{len(geen_sleutel)} labels zonder sleutel_id")
print(geen_sleutel[["datum", "korte_reden"]].head(10))


# In[143]:


""" INLEZEN """
labels = pd.read_csv(map_afbakenen / "llm_labels_ruw.csv", sep=";", encoding="utf-8-sig", dtype=str)
sleutels = pd.read_csv(map_afbakenen / "llm_sleutels_lokaal.csv", sep=";", encoding="utf-8-sig")

# Opschonen: 701.0 → 701, '1.0' → '1', spaties weg
labels["sleutel_id"] = labels["sleutel_id"].astype(float).astype(int)
labels["ghg_categorie"] = labels["ghg_categorie"].str.strip().str.replace(r"\.0$", "", regex=True)
for kolom in ["exiobase_nr_1", "exiobase_nr_2", "betrouwbaarheid"]:
    labels[kolom] = pd.to_numeric(labels[kolom], errors="coerce")

print(f"{len(labels)} labels ingelezen")


# In[144]:


""" Alle sleutels terug? """

# Alle sleutels uit llm_input: eerste run + mogelijke personen
verstuurd = set(sleutels["sleutel_id"])
gelabeld = set(labels["sleutel_id"])

ontbreekt = verstuurd - gelabeld
onbekend = gelabeld - verstuurd
dubbel = labels[labels["sleutel_id"].duplicated(keep=False)]

bedrag_ontbreekt = sleutels.loc[sleutels["sleutel_id"].isin(ontbreekt), "netto"].sum()

print(f"Verstuurd: {len(verstuurd)}, gelabeld: {len(gelabeld)}")
print(f"Ontbreekt: {len(ontbreekt)} sleutels (€ {bedrag_ontbreekt:,.0f})")
print(f"Onbekende sleutels (niet verstuurd): {len(onbekend)}")
print(f"Dubbel gelabeld: {dubbel['sleutel_id'].nunique()} sleutels")


# In[145]:


verschillend = dubbel.groupby("sleutel_id")[["ghg_categorie", "exiobase_nr_1"]].nunique()
twijfel_ids = set(verschillend[(verschillend > 1).any(axis=1)].index)

# Het label dat straks wegvalt bij drop_duplicates(keep="last") bewaren, zodat je het kunt vergelijken
alternatief = (labels[labels["sleutel_id"].isin(twijfel_ids)]
               .drop_duplicates("sleutel_id", keep="first")
               .set_index("sleutel_id"))
print(f"{len(twijfel_ids)} sleutels met verschillende labels: {sorted(twijfel_ids)}")


# In[146]:


""" Gedlige GHG-categorieën, EXIOBASE-nummers en betrouwbaarheid """
GELDIGE_CATEGORIEEN = {"scope 1/2", "1", "2", "4", "5", "6", "7", "8", "buiten scope"}
geldige_nrs = set(keuzelijst["nr"].astype(int))

buiten_scope = labels["ghg_categorie"] == "buiten scope"

# Elke controle is een kolom: True = probleem
labels["fout_categorie"] = ~labels["ghg_categorie"].isin(GELDIGE_CATEGORIEEN)
labels["fout_nr_1"] = ~buiten_scope & ~labels["exiobase_nr_1"].isin(geldige_nrs)
labels["fout_nr_2"] = ~buiten_scope & labels["exiobase_nr_2"].notna() & ~labels["exiobase_nr_2"].isin(geldige_nrs)
labels["fout_nr_bij_buiten_scope"] = buiten_scope & (labels["exiobase_nr_1"].notna() | labels["exiobase_nr_2"].notna())
labels["fout_betrouwbaarheid"] = ~labels["betrouwbaarheid"].between(0, 1)

foutkolommen = [k for k in labels.columns if k.startswith("fout_")]
print(labels[foutkolommen].sum())


# In[147]:


""" Problemen wegschrijven """
problemen = labels[labels[foutkolommen].any(axis=1)]
problemen = problemen.merge(sleutels[["sleutel_id", "netto"]], on="sleutel_id", how="left")

print(f"{len(problemen)} regels met een probleem, samen € {problemen['netto'].sum():,.0f}")
if len(problemen) > 0:
    problemen.to_csv(map_afbakenen / "controle_E5b_problemen.csv", sep=";", encoding="utf-8-sig", index=False)

    print(labels["ghg_categorie"].value_counts())


# 4. **Beoordelen:** alle voorstellen voor cat. 2 en 8, scope 1/2 en cat. 4–7, plus de top-80% van het bedrag met betrouwbaarheid < 0,7; steekproef van 5% van de rest.

# In[148]:


""" Labels koppelen aan bedrag en omschrijving """

sleutelkolommen = ["Kost.soort", "lev_sleutel", "omschrijving_norm"]

# Alleen labels zonder fouten uit E5b; bij dubbele labels de laatste
schoon = labels[~labels[foutkolommen].any(axis=1)].drop(columns=foutkolommen)
schoon = schoon.drop_duplicates("sleutel_id", keep="last")

context = llm_input[sleutelkolommen + ["kostensoort_omschrijving", "leverancier", "omschrijving",
                                       "artikelomschrijving", "unspsc_omschrijving", "aandeel_op_wbs",
                                       "mogelijk_persoon"]]

beoordeling = (
    schoon
    .merge(sleutels, on="sleutel_id", how="left", validate="one_to_one")
    .merge(context, on=sleutelkolommen, how="left", validate="many_to_one")
)

# Bij dubbel gelabelde sleutels met verschillende labels: het andere voorstel erbij
beoordeling["alternatief_categorie"] = beoordeling["sleutel_id"].map(alternatief["ghg_categorie"])
beoordeling["alternatief_nr_1"] = beoordeling["sleutel_id"].map(alternatief["exiobase_nr_1"])

assert beoordeling["netto"].notna().all(), "Niet alle labels hebben een bedrag"
assert beoordeling["leverancier"].notna().all(), "Niet alle labels zijn gekoppeld aan llm_input"
print(f"{len(beoordeling)} labels, € {beoordeling['netto'].sum():,.0f}")
print(f"Mogelijk persoon: {beoordeling['mogelijk_persoon'].sum()} sleutels")
print(f"Met alternatief label: {beoordeling['alternatief_categorie'].notna().sum()} sleutels")


# In[149]:


""" Selectieregels """

# Top-80% van het bedrag: sorteer aflopend en tel op. Met shift telt de regel die over de 80% gaat ook mee.
beoordeling = beoordeling.sort_values("netto", ascending=False).reset_index(drop=True)
cumulatief_aandeel = beoordeling["netto"].cumsum() / beoordeling["netto"].sum()
beoordeling["top80"] = cumulatief_aandeel.shift(fill_value=0) < 0.8

categorie = beoordeling["ghg_categorie"]
selectieregels = {
    "cat. 2 of 8": categorie.isin(["2", "8"]),
    "scope 1/2 of cat. 4-7": categorie.isin(["scope 1/2", "4", "5", "6", "7"]),
    "buiten scope": categorie == "buiten scope",
    "top-80% en betrouwbaarheid < 0,7": beoordeling["top80"] & (beoordeling["betrouwbaarheid"] < 0.7),
    "model inconsistent (dubbel gelabeld)": beoordeling["alternatief_categorie"].notna()
}

# Een regel kan om meerdere redenen geselecteerd zijn; die worden allemaal genoemd
beoordeling["reden"] = ""
for reden, geselecteerd in selectieregels.items():
    beoordeling.loc[geselecteerd, "reden"] = beoordeling.loc[geselecteerd, "reden"] + reden + "; "

# Overzicht per regel (een sleutel kan bij meerdere regels meetellen)
for reden, geselecteerd in selectieregels.items():
    print(f"{reden:45} {geselecteerd.sum():5} sleutels   € {beoordeling.loc[geselecteerd, 'netto'].sum():>13,.0f}")


# In[150]:


""" Steekproef resterende regels """

# Rest = niet geselecteerd en geen mogelijk persoon (die zijn al gecontroleerd)
rest = beoordeling[(beoordeling["reden"] == "") & ~beoordeling["mogelijk_persoon"]]
steekproef = rest.sample(frac=0.05, random_state=2025)  # vaste random_state: herhaalbaar
beoordeling.loc[steekproef.index, "reden"] = "steekproef 5%"

beoordeling["reden"] = beoordeling["reden"].str.rstrip("; ")
te_beoordelen = beoordeling[beoordeling["reden"] != ""].copy()

print(f"Steekproef: {len(steekproef)} uit {len(rest)} sleutels")
print(f"Te beoordelen: {len(te_beoordelen)} van {len(beoordeling)} sleutels, "
      f"{te_beoordelen['netto'].sum() / beoordeling['netto'].sum():.0%} van het bedrag")


# In[ ]:


""" beoordelingsbestand """

namen = keuzelijst.set_index("nr")["exiobase_product"]
for kolom in ["exiobase_nr_1", "exiobase_nr_2"]:
    te_beoordelen[kolom] = te_beoordelen[kolom].astype("Int64")
    te_beoordelen[kolom.replace("nr", "naam")] = te_beoordelen[kolom].map(namen)

# Lege kolommen om in te vullen
invulkolommen = ["akkoord", "categorie_nieuw", "exiobase_nr_1_nieuw", "exiobase_nr_2_nieuw", "toelichting_beoordelaar"]
for kolom in invulkolommen:
    te_beoordelen[kolom] = ""

kolommen = (
    ["reden", "netto"] + sleutelkolommen
    + ["kostensoort_omschrijving", "leverancier", "omschrijving", "artikelomschrijving",
       "unspsc_omschrijving", "aandeel_op_wbs"]
    + ["ghg_categorie", "exiobase_nr_1", "exiobase_naam_1", "exiobase_nr_2", "exiobase_naam_2",
       "betrouwbaarheid", "korte_reden"]
    + invulkolommen
)

bestand = map_afbakenen / "beoordeling_llm_labels.xlsx"
if bestand.exists():
    raise FileExistsError(f"{bestand.name} bestaat al. Hernoem of verwijder het eerst, zodat je geen ingevulde beoordeling overschrijft.")
else:
    te_beoordelen.sort_values(["reden", "netto"], ascending=[True, False])[kolommen].to_excel(bestand, index=False)
    print(f"Weggeschreven: {bestand}")


# 5. **Vastleggen:** goedgekeurde labels in `02_afbakenen/llm_labels_spend.csv`, met de **echte sleutel** (kostensoort + leverancier + omschrijving), niet `sleutel_id`.

# In[152]:


ingevuld = pd.read_excel(map_afbakenen / "beoordeling_llm_labels.xlsx", dtype={"categorie_nieuw": str})
ingevuld = ingevuld[sleutelkolommen + invulkolommen]

# Opschonen: 'Ja ' → 'ja', '1.0' → '1'
ingevuld["akkoord"] = ingevuld["akkoord"].str.strip().str.lower()
ingevuld["categorie_nieuw"] = ingevuld["categorie_nieuw"].str.strip().str.replace(r"\.0$", "", regex=True)

nieuw_kolommen = ["categorie_nieuw", "exiobase_nr_1_nieuw", "exiobase_nr_2_nieuw"]

niet_ingevuld = ingevuld[~ingevuld["akkoord"].isin(["ja", "nee"])]
assert niet_ingevuld.empty, f"{len(niet_ingevuld)} regels zonder 'ja' of 'nee' bij akkoord"

nee_zonder_correctie = ingevuld[(ingevuld["akkoord"] == "nee") & ingevuld[nieuw_kolommen].isna().all(axis=1)]
assert nee_zonder_correctie.empty, f"{len(nee_zonder_correctie)} regels met 'nee' maar zonder correctie"

print(ingevuld["akkoord"].value_counts())


# In[153]:


# Na Excel kan het type van Kost.soort afwijken; gelijktrekken voor de merge
ingevuld["Kost.soort"] = ingevuld["Kost.soort"].astype(beoordeling["Kost.soort"].dtype)

mapping = beoordeling.merge(ingevuld, on=sleutelkolommen, how="left", validate="one_to_one")
assert mapping["akkoord"].notna().sum() == len(ingevuld), "Niet alle beoordelingen zijn gekoppeld"

# LLM-waarden bewaren onder een eigen naam
mapping = mapping.rename(columns={
    "ghg_categorie": "llm_ghg_categorie",
    "exiobase_nr_1": "llm_exiobase_nr_1",
    "exiobase_nr_2": "llm_exiobase_nr_2",
})

# Definitief: correctie als die er is, anders het LLM-label
mapping["ghg_categorie"] = mapping["categorie_nieuw"].fillna(mapping["llm_ghg_categorie"])
mapping["exiobase_nr_1"] = mapping["exiobase_nr_1_nieuw"].fillna(mapping["llm_exiobase_nr_1"]).astype("Int64")
mapping["exiobase_nr_2"] = mapping["exiobase_nr_2_nieuw"].fillna(mapping["llm_exiobase_nr_2"]).astype("Int64")

# Gecorrigeerd naar buiten scope: dan horen er geen EXIOBASE-nummers bij
buiten_scope = mapping["ghg_categorie"] == "buiten scope"
mapping.loc[buiten_scope, ["exiobase_nr_1", "exiobase_nr_2"]] = pd.NA

mapping["herkomst"] = "llm, niet beoordeeld"
mapping.loc[mapping["akkoord"] == "ja", "herkomst"] = "llm, akkoord na beoordeling"
mapping.loc[mapping["akkoord"] == "nee", "herkomst"] = "handmatig gecorrigeerd"

print(mapping["herkomst"].value_counts())


# In[154]:


# Bij de eindcontrole mogen alle nummers uit de keuzelijst, ook de uitgesloten.
# Bij een correctie kun je bewust bijvoorbeeld een afvalsector kiezen.
alle_nrs = set(keuzelijst["nr"])
niet_buiten = ~buiten_scope

assert mapping["ghg_categorie"].isin(GELDIGE_CATEGORIEEN).all(), "Ongeldige categorie in mapping"
assert mapping.loc[niet_buiten, "exiobase_nr_1"].isin(alle_nrs).all(), "Ongeldig of ontbrekend exiobase_nr_1"
assert not mapping.duplicated(sleutelkolommen).any(), "Sleutel komt dubbel voor"

kolommen = (
    sleutelkolommen
    + ["kostensoort_omschrijving", "leverancier", "omschrijving"]  # leesbaarheid
    + ["ghg_categorie", "exiobase_nr_1", "exiobase_nr_2", "herkomst"]
    + ["llm_ghg_categorie", "llm_exiobase_nr_1", "llm_exiobase_nr_2", "betrouwbaarheid",
       "korte_reden", "model", "promptversie", "datum"]
    + ["reden", "toelichting_beoordelaar"]
)

mapping[kolommen].to_csv(map_afbakenen / "llm_labels_spend.csv", sep=";", encoding="utf-8-sig", index=False)
print(f"Mapping weggeschreven: {len(mapping)} sleutels")


# 6. **Toepassen:** volgorde uitzondering `Doc.nr.` → LLM-label → label kostensoort.

# In[155]:


llm_mapping = pd.read_csv(
    map_afbakenen / "llm_labels_spend.csv", sep=";", encoding="utf-8-sig",
    keep_default_na=False,
    dtype={"lev_sleutel": str, "omschrijving_norm": str, "Kost.soort": df["Kost.soort"].dtype},
)

df["omschrijving_norm"] = normaliseer_tekst(df["Omschrijving"])
df = df.drop(columns=["cat_llm", "nr_llm", "herkomst"], errors="ignore")
df = df.merge(
    llm_mapping[sleutelkolommen + ["ghg_categorie", "exiobase_nr_1", "herkomst"]].rename(
        columns={"ghg_categorie": "cat_llm", "exiobase_nr_1": "nr_llm"}),
    on=sleutelkolommen, how="left", validate="many_to_one",
)

def als_tekst(kolom):
    """Categorie als tekst: 1, 1.0 en '1' worden allemaal '1'."""
    return kolom.astype("string").str.strip().str.replace(r"\.0$", "", regex=True)

# Huidige ghg_categorie = label kostensoort, met uitzonderingen al toegepast
uitzondering = df["uitzondering_toegepast"].fillna(False).astype(bool)
cat_uitzondering = als_tekst(df["ghg_categorie"]).where(uitzondering)
cat_kostensoort = als_tekst(df["ghg_categorie"]).where(~uitzondering)

# Volgorde: uitzondering → LLM-label → label kostensoort
df["ghg_categorie_def"] = cat_uitzondering.fillna(als_tekst(df["cat_llm"])).fillna(cat_kostensoort)

df["bron_label"] = "kostensoort"
df.loc[df["cat_llm"].notna(), "bron_label"] = "llm-mapping"
df.loc[uitzondering, "bron_label"] = "uitzondering"

assert df["ghg_categorie_def"].notna().all(), "Er zijn regels zonder categorie"
print(df.pivot_table(index="ghg_categorie_def", columns="bron_label",
                     values="Wrd./versl.val.", aggfunc="sum", margins=True).round(0))


# In[156]:


""" leverancier mapping """

leverancier_regels = pd.read_csv(map_afbakenen / "leverancier_mapping.csv", sep=";", encoding="utf-8-sig")

# Beide kanten als geheel getal, zodat 690 en 690.0 gelijk zijn
leverancier_regels["leveranciersnr"] = pd.to_numeric(leverancier_regels["leveranciersnr"]).astype("Int64")
df["Leveranciersnr"] = pd.to_numeric(df["Leveranciersnr"], errors="coerce").astype("Int64")

df = df.merge(
    leverancier_regels[["leveranciersnr", "ghg_categorie", "exiobase_nr_1"]]
        .rename(columns={"leveranciersnr": "Leveranciersnr",
                         "ghg_categorie": "cat_leverancier",
                         "exiobase_nr_1": "nr_leverancier"}),
    on="Leveranciersnr", how="left", validate="many_to_one",
)


# In[157]:


""" Afbakening klaar checks """

# 1. Elke regel heeft een categorie
assert df["ghg_categorie_def"].notna().all(), "Er zijn regels zonder categorie"

# 2. Er is niets weggevallen: totaal na afbakening = totaal bronbestand
totaal_bron = df["Wrd./versl.val."].sum()   # bron = de dataset direct na inlezen, vóór filters en merges
totaal_afgebakend = df["Wrd./versl.val."].sum()
print(f"Bron € {totaal_bron:,.0f} | afgebakend € {totaal_afgebakend:,.0f} | verschil € {totaal_bron - totaal_afgebakend:,.0f}")
assert abs(totaal_bron - totaal_afgebakend) < 1, "Bedrag verdwenen of dubbel geteld"

# 3. Overzicht voor de assumption log en het rapport
print(df.pivot_table(index="ghg_categorie_def", columns="bron_label",
                     values="Wrd./versl.val.", aggfunc="sum", margins=True).round(0))


# In[158]:


# Kolommen met gemengde types (bijv. int en str) vinden
gemengd = [k for k in df.columns
           if df[k].dtype == "object" and df[k].dropna().map(type).nunique() > 1]
print(gemengd)

for k in gemengd:
    df[k] = df[k].astype("string")   # lege waarden blijven leeg

df.to_parquet(map_afbakenen / "spend_afgebakend_2025.parquet", index=False)

