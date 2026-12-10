#!/usr/bin/env python
# coding: utf-8

# # Plan: opschonen spendbestand 2025
# 
# **Uitgangspunt:** opschonen voegt kolommen toe (bijv. `bedrag_excl_btw`, vlaggen); de oorspronkelijke kolommen blijven staan. Elke stap heeft een controle.
# **Output:** `01_clean/spend_2025_clean.parquet` (niet in git)
# 
# | # | Onderdeel | Waarom | Aanpak | Afhankelijk van | Prioriteit |
# |---|---|---|---|---|---|
# | C1 | **Inleesscript** | Basis voor herhaalbaarheid | kolomnamen strippen; `Boek.datum` → datum; `Ink.doc.` en `Tegenrek.` naar tekst/geheel getal; persoonsgegevens (`Budgethoudernaam`, `-emailadres`) verwijderen | – | hoog |
# | C2 | **Btw** | Kan alle bedragen tot 21% beïnvloeden; EXIOBASE rekent zonder btw | afhankelijk van SP09. Zijn de bedragen inclusief niet-aftrekbare btw, dan een btw-tarief per thema in de mappingtabel (bijv. geneesmiddelen 9%, hulpmiddelen 21%, zorgdiensten vrijgesteld) en `bedrag_excl_btw` berekenen | SP09 | **hoogst** |
# | C3 | **Storno's en correcties** (test 4) | Grote plus/min-paren vertekenen classificatie en hotspots | negatieven per leverancier × kostensoort bekijken; grote paren (o.a. MF okt. −€ 19,8 mln) verklaren; regel: rekenen op het netto bedrag per leverancier × kostensoort, en netto-negatieve combinaties vlaggen | – | hoog |
# | C4 | **Uitschieters** | Eén verkeerde regel werkt 1-op-1 door in de uitstoot | top-20 regels op bedrag beoordelen (o.a. MES € 11,5 mln in 1 regel); per regel: plausibel / corrigeren / navragen | – | hoog |
# | C5 | **Leveranciers samenvoegen** (test 5) | Nodig voor hotspots en leveranciersuitvraag (doel 2), niet voor het totaal | leveranciersnummers groeperen op btw-nummer → `leverancier_master.csv` | – | middel |
# 
# **Niet bij opschonen, maar bij de berekening:** inflatie- en valutacorrectie naar het basisjaar van EXIOBASE, en de lab-factoren (eenhedencheck).
# 
# ## Volgorde
# 
# 1. **C1** direct: alles bouwt erop voort.
# 2. **C4 en C3**: zelf uit te voeren, met de grootste kans op fouten van betekenis.
# 3. **C2** zodra SP09 beantwoord is. Tot die tijd: btw-tarief per thema alvast voorbereiden.
# 4. **C5**: nodig voor de leverancier hotspots.

# In[20]:


import sys
import pandas as pd
from pathlib import Path

# Zoek in de bovenliggende mappen naar paden.py en zet die map op het zoekpad
sys.path.insert(0, str(next(p for p in Path.cwd().parents if (p / "paden.py").exists())))
from paden import SPEND_AFGEBAKEND

df = pd.read_parquet(SPEND_AFGEBAKEND)
print(f"{len(df):,} regels, € {df['Wrd./versl.val.'].sum():,.0f}")   # verwacht: € 802,323,505
df.head()


# In[21]:


# 1. Bron-ID: rijnummer in het Excel-bronbestand (rij 1 = kopregel), voor herleidbaarheid
df["bron_rij"] = df.index + 2

# 2. Kolomnamen: harde spaties vervangen en spaties aan begin/eind weghalen (test 0)
df.columns = df.columns.str.replace("\xa0", " ").str.strip()

# 3. Boekdatum: tekst (dd.mm.jjjj) naar datum
df["Boek.datum"] = pd.to_datetime(df["Boek.datum"], format="%d.%m.%Y")

# 4. Codes als geheel getal (float door lege waarden) of als tekst
for kolom in ["Tegenrek.", "Artikel", "Pos", "UNSPSC"]:
    df[kolom] = df[kolom].astype("Int64")

# Inkooporder: gemengde typen → tekst zonder '.0'
df["Ink.doc."] = df["Ink.doc."].astype("string").str.replace(r"\.0$", "", regex=True)

# 5. Persoonsgegevens verwijderen (niet nodig voor de analyse)
df = df.drop(columns=["Budgethoudernaam", "Budgethouderemailadres"])

# Controles: aantal regels, totaalbedrag en datums ongewijzigd
assert len(df) == 865_284, f"Aantal regels: {len(df)}"
assert round(df["Wrd./versl.val."].sum() / 1_000_000, 1) == 802.3, "Totaalbedrag wijkt af"
assert df["Boek.datum"].notna().all(), "Niet alle boekdatums zijn omgezet"
assert df["Boek.datum"].dt.year.eq(2025).all(), "Er zijn boekdatums buiten 2025"

print(f"C1 OK: {len(df)} regels, € {df['Wrd./versl.val.'].sum() / 1_000_000:.1f} mln, {df.shape[1]} kolommen")


# ### C2: Btw – aanname voor nu
# 
# **Aanname:** we rekenen met de bedragen zoals ze in het bestand staan. Er wordt (nog) geen btw-correctie toegepast.
# 
# **Waarom:** het is nog niet bekend of niet-aftrekbare btw in de bedragen zit (SP09).
# 
# **Gevolg als de btw er wél in zit:** de uitstoot valt te hoog uit, vooral bij facturen zonder inkooporder (CR, ± € 377 mln). Dat is de voorzichtige kant: we overschatten, we onderschatten niet.
# 
# **Vervolg:** antwoord op SP09 en controle van 3 facturen. Zit de btw erin, dan corrigeren we in C2 met een kolom `bedrag_excl_btw`.

# In[22]:


# C3.1: hoeveel wordt er teruggeboekt, en waar?
negatief = df[df["Wrd./versl.val."] < 0]
print(f"Negatieve regels: {len(negatief)}, samen € {negatief['Wrd./versl.val.'].sum() / 1_000_000:.1f} mln")

print(negatief.groupby("DocSrt")["Wrd./versl.val."].agg(
    regels="size",
    bedrag_mln=lambda x: round(x.sum() / 1_000_000, 1),
))


# In[23]:


# De 15 grootste negatieve regels
kolommen = ["bron_rij", "Doc.nr.", "Boek.datum", "DocSrt", "Kost.soort", "Kostensoortomschr.", "Lev naam", "Wrd./versl.val."]
grootste = df.nsmallest(15, "Wrd./versl.val.")[kolommen].copy()
grootste["bedrag_abs"] = (-grootste["Wrd./versl.val."]).round(2)

# Positieve regels met precies hetzelfde bedrag en dezelfde kostensoort
positief = df.loc[df["Wrd./versl.val."] > 0, ["Kost.soort", "Wrd./versl.val.", "Boek.datum", "DocSrt", "Lev naam"]].copy()
positief["bedrag_abs"] = positief["Wrd./versl.val."].round(2)

tegenhanger = grootste.merge(
    positief[["Kost.soort", "bedrag_abs", "Boek.datum", "DocSrt", "Lev naam"]],
    on=["Kost.soort", "bedrag_abs"],
    how="left",
    suffixes=("", "_positief"),
)

print(tegenhanger[["Boek.datum", "DocSrt", "Kostensoortomschr.", "Lev naam", "Wrd./versl.val.",
                   "Boek.datum_positief", "DocSrt_positief", "Lev naam_positief"]].to_string(index=False))


# ### C3.3: Wat zijn de grote negatieve regels zonder tegenhanger?
# 
# **Waarom:** een negatieve regel zonder positieve tegenhanger is geen storno. Het kan een korting zijn of een correctie van een fout. Voor de uitstoot maakt dat uit: een korting verlaagt de prijs, niet de gekochte hoeveelheid. Aftrekken zou de uitstoot dan te laag maken. De omschrijving laat zien welk van de twee het is.
# 
# **Uitkomst:** Roche (Hemlibra, −€ 20,6 mln) = kortingen. Novartis (Zykadia, −€ 16,8 mln) = productregel, geen korting.

# In[24]:


# Grote negatieve regels zonder tegenhanger: wat staat er in de omschrijving?
zonder_tegenhanger = tegenhanger[tegenhanger["Boek.datum_positief"].isna()]

details = df.loc[df["bron_rij"].isin(zonder_tegenhanger["bron_rij"]),
                 ["Boek.datum", "DocSrt", "Lev naam", "Kostensoortomschr.", "Omschrijving", "Wrd./versl.val."]]
print(details.to_string(index=False))


# ### C3.4: Is de Zykadia-regel een correctie van een foute boeking?
# 
# **Waarom:** de Zykadia-regel is geen korting, maar wel uitzonderlijk groot, en het nummer in de omschrijving lijkt op het bedrag. Dat wijst op een invoerfout met een correctie. De bijbehorende foute boeking is niet gevonden op exact bedrag; mogelijk staat die op een andere kostensoort of heeft die een iets ander bedrag (de grootste positieve regel is € 18,3 mln). We kijken waar alle Zykadia-regels staan en wat de grootste positieve regels zijn.
# 
# **Doel:** vaststellen of fout en correctie elkaar opheffen (netto laten staan), of op verschillende kostensoorten staan (corrigeren).

# In[25]:


# Alle Zykadia-regels: waar staan ze en wat is het netto bedrag?
zykadia = df[df["Omschrijving"].str.contains("ZYKADIA", case=False, na=False)]
print(zykadia.groupby(["DocSrt", "Kostensoortomschr."])["Wrd./versl.val."].agg(regels="size", netto="sum").round(0))

# De grootste positieve regels in het hele bestand
kolommen = ["Boek.datum", "DocSrt", "Lev naam", "Kostensoortomschr.", "Omschrijving", "Wrd./versl.val."]
print(df.nlargest(5, "Wrd./versl.val.")[kolommen].to_string(index=False))


# ### C3.4: Zykadia (afgerond)
# 
# **Uitkomst:** ML +€ 16.843.649 (= het nummer in de omschrijving) en +€ 3.550; MF correctie −€ 16.840.051. Netto ±€ 7.150.
# **Conclusie:** invoerfout (referentienummer als bedrag) met correctie, op dezelfde kostensoort en leverancier. Heffen elkaar op: **netto laten staan**.
# 
# ### C3.5: Eylea (Brocacef, € 18,3 mln in één regel)
# 
# **Waarom:** zelfde vorm als Zykadia ("EYLEA INJECTIEVLOEISTO/17349605", bedrag in dezelfde orde), maar zonder correctie. Is het een invoerfout, dan staat er ±€ 18 mln te veel aan dure geneesmiddelen (±7% van alle geneesmiddelen).
# **Toets:** alle Eylea-regels bekijken (mediaan, hoeveelheid van de verdachte regel).
# **Vervolg bij fout:** het patroon breder zoeken (grote regels waarbij het nummer in de omschrijving ≈ het bedrag).

# In[26]:


eylea = df[df["Omschrijving"].str.contains("EYLEA", case=False, na=False)].copy()

print(f"{len(eylea)} regels, netto € {eylea['Wrd./versl.val.'].sum():,.0f}")
print(eylea["Wrd./versl.val."].describe().round(0))

# Kolommen met hoeveelheid of aantal, als die er zijn
hoeveelheid_kolommen = [k for k in df.columns if "hoev" in k.lower() or "aant" in k.lower()]
kolommen = ["Boek.datum", "DocSrt", "Lev naam", "Omschrijving", "Wrd./versl.val."] + hoeveelheid_kolommen
print(eylea.nlargest(10, "Wrd./versl.val.")[kolommen].to_string(index=False))


# ### C3.5: Eylea (afgerond, navragen)
# 
# **Uitkomst:** 1 regel (ML, 03-09-2025) met hoeveelheid 39.429 tegen gebruikelijk 144, bij gelijke stuksprijs € 463,25 → € 18.265.484. Overige 63 regels samen ± € 1,7 mln (± 3.700 stuks/jaar). Geen correctie in 2025.
# 
# **Conclusie:** invoerfout in de hoeveelheid. Gecorrigeerd naar één gebruikelijke bestelling (€ 66.708) via `correcties_bedrag.csv`; effect −€ 18,2 mln op cat. 1 (geneesmiddelen).
# 
# **Vervolg:** patroon breder gezocht met de hoeveelheid per artikel tegenover de mediaan (factor > 20, > € 100k).

# In[27]:


h = "Totl. ingev. hoevh."
mediaan = df[df[h] > 0].groupby("Omschrijving")[h].median().rename("mediaan_hoeveelheid")

kandidaten = df.join(mediaan, on="Omschrijving")
kandidaten["factor"] = kandidaten[h] / kandidaten["mediaan_hoeveelheid"]

verdacht = kandidaten[(kandidaten["factor"] > 20) & (kandidaten["Wrd./versl.val."] > 100_000)]
print(verdacht.sort_values("Wrd./versl.val.", ascending=False)
      [["Boek.datum", "Lev naam", "Omschrijving", h, "mediaan_hoeveelheid", "factor", "Wrd./versl.val."]]
      .to_string(index=False))


# **Breder zoeken (hoeveelheid > 20× mediaan per artikel, > € 100k):** 4 regels gevonden. Alleen Eylea is een fout. Somatuline, MIPS-uren en Cloud BaaS hebben een normale prijs per stuk en een verklaarbaar grote hoeveelheid (grote bestelling, uren of meerjarig contract in één factuur). Het patroon is eenmalig.
# 
# **Methodiek:** meerjarige vooruitbetalingen (bijv. Cloud BaaS 36 maanden, € 0,48 mln) tellen volledig mee in het jaar van boeking; geen verdeling over de jaren.

# In[28]:


print(df.loc[df["Wrd./versl.val."] > 18_000_000, "Ink.doc."])


# In[29]:


map_clean = Path(r"C:\Users\ian_a\Projects\UMCG-scope3\01_eda_inkoop\03_cleaning")
correcties = pd.read_csv(map_clean / "correcties_bedrag.csv", sep=";", encoding="utf-8-sig",
                         dtype={"ink_doc": str}, parse_dates=["boek_datum"])

df["bedrag_gecorrigeerd"] = df["Wrd./versl.val."]
df["correctie_reden"] = pd.NA

for _, c in correcties.iterrows():
    treffer = (
        (df["Ink.doc."] == c["ink_doc"])
        & (df["Omschrijving"] == c["omschrijving"])
        & (df["Boek.datum"] == c["boek_datum"])
        & ((df["Wrd./versl.val."] - c["bedrag_origineel"]).abs() < 0.01)
    )
    assert treffer.sum() == 1, f"Correctie {c['omschrijving']} vindt {treffer.sum()} regels i.p.v. 1"
    df.loc[treffer, "bedrag_gecorrigeerd"] = c["bedrag_gecorrigeerd"]
    df.loc[treffer, "correctie_reden"] = c["reden"]

verschil = df["bedrag_gecorrigeerd"].sum() - df["Wrd./versl.val."].sum()
print(f"{len(correcties)} correctie(s) toegepast, effect € {verschil:,.2f}")   # verwacht: -18,198,776.25


# ### C3.5: Eylea, correctie toegepast
# 
# **Regel:** `Ink.doc.` AP01020924. Brocacef, "EYLEA INJECTIEVLOEISTO/17349605", 03-09-2025 (ML).
# 
# **Fout:** hoeveelheid 39.429 in plaats van de gebruikelijke 144, bij gelijke stuksprijs € 463,25. Daardoor € 18.265.484,25.
# 
# **Correctie:** `bedrag_gecorrigeerd` = € 66.708,00, één gebruikelijke bestelling. Effect: −€ 18.198.776,25 op cat. 1 (geneesmiddelen).
# 
# **Vastgelegd in:** `correcties_bedrag.csv`. Het bronbestand is niet aangepast, `Wrd./versl.val.` blijft staan voor de reconciliatie.
# 
# **Status:** navragen bij Inkoop/Financiën of de factuur is betaald of in 2026 is gecorrigeerd.

# In[30]:


""" C3: storno-paren vlaggen (zelfde leverancier, kostensoort en bedrag, tegengesteld teken) """
import numpy as np

bedrag = "bedrag_gecorrigeerd"
groep = ["Lev naam", "Kost.soort", "abs_bedrag"]

df["abs_bedrag"] = df[bedrag].abs().round(2)
df["teken"] = np.sign(df[bedrag])

# Per groep: hoeveel plus- en minregels zijn er? Het kleinste aantal is het aantal paren.
aantal_plus = df[df["teken"] > 0].groupby(groep).size()
aantal_min = df[df["teken"] < 0].groupby(groep).size()
paren = pd.concat([aantal_plus, aantal_min], axis=1).fillna(0).min(axis=1).rename("aantal_paren")

# Nummer de plus- en minregels binnen een groep (op datum) en vlag er zoveel als er paren zijn
df["volgnr"] = df.sort_values("Boek.datum").groupby(groep + ["teken"]).cumcount()
df = df.drop(columns="aantal_paren", errors="ignore").join(paren, on=groep)
df["storno_paar"] = (df["teken"] != 0) & (df["volgnr"] < df["aantal_paren"].fillna(0))
df = df.drop(columns=["volgnr", "aantal_paren"])

# Controle: gevlagde paren heffen elkaar op
print(f"{df['storno_paar'].sum()} regels gevlagd als storno-paar, "
      f"som € {df.loc[df['storno_paar'], bedrag].sum():,.2f}")   # verwacht: ± 0
assert abs(df.loc[df["storno_paar"], bedrag].sum()) < 1


# ## C4: Uitschieters
# 
# **Doel:** de grootste afzonderlijke regels controleren. Eén verkeerde regel werkt 1-op-1 door in de uitstoot.
# 
# | Stap | Wat | Uitkomst |
# |---|---|---|
# | C4.1 | Top-20 regels op absoluut `bedrag_gecorrigeerd`, met context: categorie, bron van het label, hoeveelheid, aandeel in totaal en of er een tegenboeking is | overzicht |
# | C4.2 | Per regel beoordelen: **plausibel** / **corrigeren** / **navragen** / **anders afbakenen** | `uitschieters_beoordeling.csv` |
# | C4.3 | Verwerken: bedragcorrecties in `correcties_bedrag.csv` | gecorrigeerde dataset |
# 
# **Al bekend:** Eylea (gecorrigeerd), Zykadia (netto ± € 7k, laten staan), Siemens PUSH € 11,5 mln (afbakening).

# In[31]:


""" C4.1: Top-20 regels op absoluut bedrag """

bedrag = "bedrag_gecorrigeerd"
totaal = df[bedrag].sum()

kandidaten = df[~df["storno_paar"]]
top = kandidaten.loc[kandidaten[bedrag].abs().sort_values(ascending=False).index[:20]].copy()

# Aandeel van de regel in het totaal en binnen de eigen leverancier
top["aandeel_totaal_%"] = (top[bedrag] / totaal * 100).round(2)
totaal_per_leverancier = df.groupby("Lev naam")[bedrag].sum()
top["aandeel_leverancier_%"] = (top[bedrag] / top["Lev naam"].map(totaal_per_leverancier) * 100).round(0)

# Is er een tegenboeking: zelfde leverancier en kostensoort, bedrag binnen 1% van het tegengestelde?
def heeft_tegenboeking(regel):
    zelfde = df[(df["Lev naam"] == regel["Lev naam"]) & (df["Kost.soort"] == regel["Kost.soort"])]
    return ((zelfde[bedrag] + regel[bedrag]).abs() < abs(regel[bedrag]) * 0.01).any()

top["tegenboeking"] = top.apply(heeft_tegenboeking, axis=1)

kolommen = ["Boek.datum", "DocSrt", "Ink.doc.", "Lev naam", "Kostensoortomschr.", "Omschrijving",
            "Totl. ingev. hoevh.", bedrag, "aandeel_totaal_%", "aandeel_leverancier_%", "tegenboeking",
            "ghg_categorie_def", "bron_label"]
print(top[kolommen].to_string(index=False))


# In[33]:


""" C4: Siemens PUSH, wat zit er in dezelfde kostensoort? """

siemens = df[df["Omschrijving"].str.contains("PUSH OVEREENKOMST", case=False, na=False)]
ks_siemens = siemens["Kost.soort"].iloc[0]
print(f"Kostensoort {ks_siemens}: {siemens['Kostensoortomschr.'].iloc[0]}\n")

ghg_siemens = siemens["ghg_categorie_def"].iloc[0]
print(f"GHG-cat. siemens PUSH: {ghg_siemens}")

in_kostensoort = df[(df["Kost.soort"] == ks_siemens) & ~df["storno_paar"]]

# Per leverancier: aantal regels en netto bedrag
print(in_kostensoort.groupby("Lev naam")["bedrag_gecorrigeerd"]
      .agg(regels="size", netto="sum").sort_values("netto", ascending=False).round(0))

# De omschrijvingen, om te zien of het allemaal lease/MES is
print(in_kostensoort.groupby("Omschrijving")["bedrag_gecorrigeerd"]
      .sum().sort_values(ascending=False).head(20).round(0))


# In[35]:


hemlibra = df[df["Omschrijving"].str.contains("HEMLIBRA", case=False, na=False)]
b = "bedrag_gecorrigeerd"
print(f"Hemlibra: bruto € {hemlibra.loc[hemlibra[b] > 0, b].sum():,.0f}, "
      f"kortingen € {hemlibra.loc[hemlibra[b] < 0, b].sum():,.0f}, "
      f"netto € {hemlibra[b].sum():,.0f}")


# > De kortingen verlagen alleen de prijs. Geen correctie nodig.

# ### C3.6: Netto-negatieve combinaties
# 
# **Waarom:** spend-based uitstoot = bedrag × emissiefactor. Een negatief netto bedrag per leverancier × kostensoort geeft een negatieve uitstoot. Dat verlaagt het totaal en vertekent de hotspots.
# 
# **Oorzaken:** timing (korting of creditnota over een vorig jaar), korting op een andere kostensoort dan de inkoop, of een terugbetaling of verrekening zonder inkoop.
# 
# **Toets:** netto `bedrag_gecorrigeerd` per leverancier × kostensoort (storno-paren meegeteld); combinaties < 0 vlaggen; omvang in € en aantal.
# 
# **Besluitregel:**
# - klein in totaal → laten staan, noemen in de assumption log
# - groot, door timing of een andere kostensoort → op 0 zetten of verrekenen met de kostensoort van de inkoop
# - terugbetaling of verrekening → buiten scope via de uitzonderingen
# 
# **Bekend:** Hemlibra (Roche), kortingen deels over Q4 2024 en deels op "Geneesmiddelen gereed product".

# In[36]:


""" C3.6: netto-negatieve combinaties leverancier × kostensoort """

bedrag = "bedrag_gecorrigeerd"
combinatie = ["Lev naam", "Kost.soort"]

# Netto per combinatie (storno-paren tellen mee: die heffen elkaar op)
netto = (df.groupby(combinatie)
           .agg(kostensoort_omschr=("Kostensoortomschr.", "first"),
                categorie=("ghg_categorie_def", "first"),
                regels=(bedrag, "size"),
                netto=(bedrag, "sum"))
           .reset_index())

negatief = netto[netto["netto"] < 0].sort_values("netto")

# Heeft dezelfde leverancier ergens anders een positief bedrag? Dan is het mogelijk een korting op een andere kostensoort.
netto_leverancier = netto.groupby("Lev naam")["netto"].sum()
negatief["netto_leverancier_totaal"] = negatief["Lev naam"].map(netto_leverancier)

# Vlag op regelniveau
sleutels_negatief = set(zip(negatief["Lev naam"], negatief["Kost.soort"]))
df["netto_negatief"] = [s in sleutels_negatief for s in zip(df["Lev naam"], df["Kost.soort"])]

# Overzicht
print(f"{len(negatief)} netto-negatieve combinaties, samen € {negatief['netto'].sum():,.0f} "
      f"({negatief['netto'].sum() / df[bedrag].sum():.2%} van het totaal)")
print(f"{df['netto_negatief'].sum()} regels gevlagd\n")
print(negatief.head(20).round(0).to_string(index=False))


# In[37]:


in_scope = negatief[(negatief["categorie"] != "buiten scope") & (negatief["Lev naam"] != "ROCHE NEDERLAND BV")]
print(f"Overig netto-negatief binnen scope: {len(in_scope)} combinaties, € {in_scope['netto'].sum():,.0f}")


# ### C3.6: Netto-negatieve combinaties (afgerond)
# 
# **Uitkomst:** 344 combinaties, samen −€ 22,0 mln (−2,8%). Roche: −€ 19,6 mln (Hemlibra-kortingen op 4621105 en 4621101); overige 342 combinaties −€ 2,4 mln, verspreid (vooral kortingen van leveranciers die per saldo positief zijn).
# 
# **Besluit:**
# - Roche: niet corrigeren. Leverancier per saldo positief (+€ 7,3 mln). Voorwaarde: 4621105 en 4621101 krijgen hetzelfde EXIOBASE-nummer als de overige Roche-inkoop (90), zodat de kortingen in de berekening worden verrekend. Kortingen over Q4 2024 (−€ 6,4 mln): boekjaarprincipe.
# - Overig: laten staan. 342 combinaties, −€ 2,4 mln, waarvan binnen scope 166 combinaties −€ 1,8 mln (0,23% van de spend); vooral kortingen van leveranciers die per saldo positief zijn.
# 
# **Vlag:** `netto_negatief` op regelniveau (4.819 regels), voor de hotspotanalyse.

# In[40]:


""" C4: invoerfouten in hoeveelheid of prijs (t.o.v. de mediaan van hetzelfde artikel) """

h = "Totl. ingev. hoevh."
bedrag = "bedrag_gecorrigeerd"

regels = df[(df[h] > 0) & (df[bedrag] > 0)].copy()
regels["prijs_per_stuk"] = regels[bedrag] / regels[h]

mediaan = regels.groupby(["Lev naam", "Omschrijving"])[[h, "prijs_per_stuk"]].median().add_prefix("mediaan_")
regels = regels.drop(columns=mediaan.columns, errors="ignore").join(mediaan, on=["Lev naam", "Omschrijving"])
regels["factor_hoeveelheid"] = regels[h] / regels[f"mediaan_{h}"]
regels["factor_prijs"] = regels["prijs_per_stuk"] / regels["mediaan_prijs_per_stuk"]

verdacht = regels[
    ((regels["factor_hoeveelheid"] > 20) & (regels[bedrag] > 100_000))
    | ((regels["factor_prijs"] > 5) & (regels[bedrag] > 50_000) & (regels[h] > 1))
]
print(verdacht.sort_values(bedrag, ascending=False)
      [["Boek.datum", "Lev naam", "Omschrijving", h, "factor_hoeveelheid", "prijs_per_stuk", "factor_prijs", bedrag]]
      .round(2).to_string(index=False))


# In[41]:


koolzuur = df[df["Omschrijving"].str.contains("KOOLZUUR", case=False, na=False)].copy()
koolzuur["prijs_per_stuk"] = koolzuur[bedrag] / koolzuur[h]
print(koolzuur.sort_values("Boek.datum")
      [["Boek.datum", "DocSrt", "Lev naam", "Omschrijving", h, "prijs_per_stuk", bedrag]].to_string(index=False))


# ### C4: Invoerfouten in hoeveelheid of prijs (afgerond)
# 
# **Toets:** per leverancier + omschrijving: hoeveelheid > 20× de mediaan (> € 100k) of prijs per stuk > 5× de mediaan (> € 50k, hoeveelheid > 1).
# 
# **Uitkomst:** 4 regels.
# - Cloud BaaS (36 maanden), Somatuline en MIPS-uren: plausibel. Normale prijs per stuk, verklaarbaar grote hoeveelheid.
# - SOL koolzuur (ML 29-12-2025, € 109.481): prijs ± 100× te hoog ingevoerd, op 31-12-2025 gecorrigeerd met MF −€ 108.256. Netto € 1.226, in lijn met gewone leveringen (± € 0,26/kg plus toeslag). Geen eigen correctie nodig.
# 
# **Eylea** komt niet meer naar boven, omdat `bedrag_gecorrigeerd` al is aangepast (C3.5).
# 
# **Conclusie:** buiten Eylea geen ongecorrigeerde invoerfouten van betekenis gevonden.

# In[42]:


""" C3.5: is de Eylea-fout ergens in 2025 gecorrigeerd? """

b = "Wrd./versl.val."
kolommen = ["Boek.datum", "DocSrt", "Ink.doc.", "Lev naam", "Kostensoortomschr.", "Omschrijving", "Totl. ingev. hoevh.", b]

# 1. Zelfde inkoopdocument
print("Zelfde Ink.doc.:")
print(df[df["Ink.doc."] == "AP01020924"][kolommen].to_string(index=False))

# 2. Een bedrag in de orde van −€ 18 mln, bij welke leverancier dan ook
print("\nBedragen tussen −€ 19 en −€ 17 mln:")
print(df[df[b].between(-19_000_000, -17_000_000)][kolommen].to_string(index=False))

# 3. Grote negatieve regels bij Brocacef na 3 september
print("\nBrocacef, negatief > € 100k, vanaf 03-09-2025:")
print(df[(df["Lev naam"].str.contains("BROCACEF", case=False, na=False))
         & (df[b] < -100_000)
         & (df["Boek.datum"] >= "2025-09-03")][kolommen].to_string(index=False))


# ### C3.5: Eylea (bijgewerkt)
# 
# **Extra bevinding:** in hetzelfde inkoopdocument (AP01020924) staat een tweede Eylea-regel van 26 stuks (€ 12.044,50, ook € 463,25/stuk). Dat is de werkelijke levering. In 2025 is geen tegenboeking gevonden (geen bedrag van ± −€ 18 mln; Brocacef-creditnota's niet gerelateerd).
# 
# **Correctie aangepast:** foutieve regel naar € 0 (was: € 66.708). Effect −€ 18.265.484 op cat. 1.
# 
# **Status:** navragen bij Inkoop/Financiën; mogelijk volgt een correctie in 2026.

# In[ ]:


""" C3.5: bedragcorrecties toepassen """

pad_correcties = map_clean / "correcties_bedrag.csv"   # pas aan naar de map waar het bestand staat

correcties = pd.read_csv(pad_correcties, sep=";", encoding="utf-8-sig",
                         dtype={"ink_doc": str}, parse_dates=["boek_datum"])

df["bedrag_gecorrigeerd"] = df["Wrd./versl.val."]
df["correctie_reden"] = pd.NA

for _, c in correcties.iterrows():
    treffer = (
        df["Ink.doc."].eq(c["ink_doc"]).fillna(False)
        & df["Omschrijving"].eq(c["omschrijving"]).fillna(False)
        & (df["Boek.datum"] == c["boek_datum"])
        & ((df["Wrd./versl.val."] - c["bedrag_origineel"]).abs() < 0.01)
    )
    assert treffer.sum() == 1, f"Correctie {c['omschrijving']} vindt {treffer.sum()} regels i.p.v. 1"
    df.loc[treffer, "bedrag_gecorrigeerd"] = c["bedrag_gecorrigeerd"]
    df.loc[treffer, "correctie_reden"] = c["reden"]

effect = df["bedrag_gecorrigeerd"].sum() - df["Wrd./versl.val."].sum()
print(f"{len(correcties)} correctie(s) toegepast, effect € {effect:,.2f}")  
print(f"Totaal gecorrigeerd: € {df['bedrag_gecorrigeerd'].sum():,.2f}")     


# ## C5: Leveranciers samenvoegen
# 
# **Doel:** één leverancier per bedrijf, voor de hotspots en de leveranciersuitvraag van CO2-gegevens. Geen invloed op het totaal of de categorieën.
# 
# | Stap | Wat | Uitkomst |
# |---|---|---|
# | C5.1 | Inventarisatie: welke kenmerken zijn er (leveranciersnummer, naam, btw-nummer), hoe vol zijn ze, hoeveel unieke waarden | overzicht |
# | C5.2 | Groeperen: eerst op btw-nummer; zonder btw-nummer op genormaliseerde naam (zonder B.V., N.V. e.d.) | voorstel per groep |
# | C5.3 | Controleren: groepen met meerdere namen, gesorteerd op bedrag, nalopen; handmatige keuzes vastleggen | beoordeelde groepen |
# | C5.4 | Vastleggen en koppelen: `leverancier_master.csv` (leveranciersnr → master_id, master_naam, bron) en kolom `leverancier_master` in `df` | herbruikbare mapping |
# 
# **Let op:** declaraties en vergoedingen aan personen samenvoegen tot één groep "personen", zodat er geen namen in de hotspotanalyse komen.

# In[45]:


""" C5.1: welke leverancierskenmerken zijn er? """

bedrag = "bedrag_gecorrigeerd"

# Kolommen die op leverancier, btw of KvK lijken
kandidaten = [k for k in df.columns if any(w in k.lower() for w in ["lev", "btw", "vat", "kvk", "crediteur"])]
print("Kolommen:", kandidaten, "\n")

for k in kandidaten:
    gevuld = df[k].notna() & (df[k].astype(str).str.strip() != "")
    print(f"{k:30} gevuld {gevuld.mean():6.1%} | uniek {df[k].nunique():6,} | bedrag gevuld {df.loc[gevuld, bedrag].sum() / df[bedrag].sum():6.1%}")


# In[47]:


""" C5.2: leveranciers groeperen op btw-nummer, anders op genormaliseerde naam """

bedrag = "bedrag_gecorrigeerd"

# Eén regel per leveranciersnummer
lev = (df[df["Leveranciersnr"].notna()]
       .groupby("Leveranciersnr")
       .agg(naam=("Lev naam", "first"),
            btw=("BTW ID nr", "first"),
            aantal_btw=("BTW ID nr", "nunique"),
            bedrag=(bedrag, "sum"),
            regels=(bedrag, "size"))
       .reset_index())
print(f"Leveranciersnummers met meer dan één btw-nummer: {(lev['aantal_btw'] > 1).sum()}")

# Btw-nummer opschonen en controleren op een geldig formaat (2 letters + 8 tot 12 tekens)
lev["btw_norm"] = lev["btw"].astype("string").str.upper().str.replace(r"[\s\.\-]", "", regex=True)
lev["btw_geldig"] = lev["btw_norm"].str.fullmatch(r"[A-Z]{2}[0-9A-Z]{8,12}").fillna(False)

def normaliseer_tekst(kolom):
    """Witruimte samenvoegen tot één spatie, spaties aan de randen weg, hoofdletters."""
    return kolom.astype(str).str.replace(r"\s+", " ", regex=True).str.strip().str.upper()

# Naam zonder rechtsvorm en leestekens
rechtsvormen = r"\b(B\.?V\.?|N\.?V\.?|V\.?O\.?F\.?|GMBH|LTD|LLC|S\.?A\.?|AG|INC|CO)\b"
lev["naam_norm"] = (normaliseer_tekst(lev["naam"])
                    .str.replace(rechtsvormen, "", regex=True)
                    .str.replace(r"[^\w\s]", " ", regex=True)
                    .str.replace(r"\s+", " ", regex=True).str.strip())

# Groepssleutel: btw-nummer als dat geldig is, anders de naam
lev["master_sleutel"] = np.where(lev["btw_geldig"], "BTW:" + lev["btw_norm"], "NAAM:" + lev["naam_norm"])

# Overzicht per groep
groepen = (lev.groupby("master_sleutel")
              .agg(nummers=("Leveranciersnr", "size"),
                   namen=("naam_norm", "nunique"),
                   voorbeeldnamen=("naam", lambda s: " | ".join(s.drop_duplicates().head(4))),
                   bedrag=("bedrag", "sum"))
              .sort_values("bedrag", ascending=False))

print(f"{len(lev):,} leveranciersnummers → {len(groepen):,} groepen "
      f"({lev['btw_geldig'].mean():.1%} met geldig btw-nummer)\n")

print("Btw-nummers met veel verschillende namen (mogelijk plaatsvervanger of concern):")
print(groepen[groepen["namen"] > 5].head(15).round(0).to_string())

print("\nGrootste groepen met meer dan één naam:")
print(groepen[groepen["namen"] > 1].head(20).round(0).to_string())


# In[48]:


print(lev.loc[lev["naam"].str.contains("RICOH|LEVIY", case=False, na=False), ["Leveranciersnr", "naam", "btw_norm"]])


# In[50]:


from pathlib import Path
cleaning_pad = Path(r"C:\Users\ian_a\Projects\UMCG-scope3\01_eda_inkoop\03_cleaning")

uitz = pd.read_csv(cleaning_pad / "leverancier_master_uitzonderingen.csv", sep=";", encoding="utf-8-sig", dtype=str)

negeer_btw = set(uitz.loc[uitz["soort"] == "negeer_btw", "waarde"])
apart = set(uitz.loc[uitz["soort"] == "apart", "waarde"])
koppel = uitz.loc[uitz["soort"] == "koppel"].set_index("waarde")["doel"]

nr = lev["Leveranciersnr"].astype(str)
lev["btw_bruikbaar"] = lev["btw_geldig"] & ~lev["btw_norm"].isin(negeer_btw) & ~nr.isin(apart)
lev["master_sleutel"] = np.where(lev["btw_bruikbaar"], "BTW:" + lev["btw_norm"], "NAAM:" + lev["naam_norm"])

# Handmatige koppelingen gaan voor
lev.loc[nr.isin(koppel.index), "master_sleutel"] = nr.map(koppel)
print(lev.loc[lev["Leveranciersnr"].astype(str).isin(["1765", "1813", "6357"]), ["Leveranciersnr", "naam", "master_sleutel"]])


# In[54]:


""" C5.4: leverancier_master vastleggen en koppelen """

# 1. Naam per groep: de naam van het leveranciersnummer met het hoogste bedrag
hoofdnaam = (lev.sort_values("bedrag", ascending=False)
                .drop_duplicates("master_sleutel")
                .set_index("master_sleutel")["naam"])
lev["master_naam"] = lev["master_sleutel"].map(hoofdnaam)

# 2. Opslaan
master = lev[["Leveranciersnr", "naam", "btw_norm", "master_sleutel", "master_naam"]]
master.to_csv(cleaning_pad / "leverancier_master.csv", sep=";", encoding="utf-8-sig", index=False)

# 3. Koppelen aan df
df = (df.drop(columns=["master_sleutel", "master_naam"], errors="ignore")
        .merge(master[["Leveranciersnr", "master_sleutel", "master_naam"]],
               on="Leveranciersnr", how="left", validate="many_to_one"))

# Controle: alle regels met een bedrag hebben een groep
zonder = df["master_sleutel"].isna() & (df["bedrag_gecorrigeerd"] != 0)

# Regels zonder leveranciersnummer (voorraad- en prijsverschillen, kleine correcties): eigen groep
df["master_sleutel"] = df["master_sleutel"].fillna("ONBEKEND")
df["master_naam"] = df["master_naam"].fillna("Onbekend (geen leveranciersnummer)")

onbekend = df["master_sleutel"] == "ONBEKEND"
print(f"Onbekend: {onbekend.sum():,} regels, netto € {df.loc[onbekend, 'bedrag_gecorrigeerd'].sum():,.0f}")
assert df.loc[onbekend, "bedrag_gecorrigeerd"].abs().sum() < 100_000, "Onverwacht veel bedrag zonder leveranciersnummer"

# Overzicht: grootste leveranciers binnen scope
binnen_scope = df[~df["ghg_categorie_def"].isin(["buiten scope", "scope 1/2", "scope 1/2 + cat. 3"])]
print(binnen_scope.groupby("master_naam")["bedrag_gecorrigeerd"].sum()
      .sort_values(ascending=False).head(20).round(0))


# In[55]:


# in paden.py
SPEND_CLEAN = cleaning_pad / "spend_2025_clean.parquet"

# Kolommen met gemengde types (bijv. int en str) als tekst, anders weigert parquet
gemengd = [k for k in df.columns
           if df[k].dtype == "object" and df[k].dropna().map(type).nunique() > 1]
for k in gemengd:
    df[k] = df[k].astype("string")

SPEND_CLEAN.parent.mkdir(parents=True, exist_ok=True)
df.to_parquet(SPEND_CLEAN, index=False)

# Controle: opnieuw inlezen en totalen vergelijken
terug = pd.read_parquet(SPEND_CLEAN)
assert len(terug) == len(df), "Aantal regels wijkt af"
assert abs(terug["bedrag_gecorrigeerd"].sum() - df["bedrag_gecorrigeerd"].sum()) < 0.01, "Totaal wijkt af"
print(f"Opgeslagen: {SPEND_CLEAN}")
print(f"{len(terug):,} regels | bron € {terug['Wrd./versl.val.'].sum():,.0f} | gecorrigeerd € {terug['bedrag_gecorrigeerd'].sum():,.0f}")

