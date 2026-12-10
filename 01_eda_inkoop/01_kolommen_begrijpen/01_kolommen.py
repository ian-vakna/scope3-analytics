#!/usr/bin/env python
# coding: utf-8

# In[3]:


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


# In[11]:


# Kolomnamen vóór het opschonen bewaren, om te zien wat er verandert
oude_namen = list(df.columns)

df.columns = df.columns.str.replace("\xa0", " ").str.strip()

for oud, nieuw in zip(oude_namen, df.columns):
    if oud != nieuw:
        print(f"{oud!r}  →  {nieuw!r}")

print(f"Rows: {len(df):,} | Columns: {df.shape[1]}")

# Column names, data types, and completeness
kolom_overzicht = pd.DataFrame({
    "datatype": df.dtypes,
    "non_null": df.notna().sum(),
    "missing": df.isna().sum(),
    "missing_%": (df.isna().mean() * 100).round(1),
    "unique": df.nunique(),
})
display(kolom_overzicht)

# Descriptive statistics for numeric and non-numeric columns
display(df.describe(include="all").T)


# ## Herkomst van het spendbestand: waarschijnlijk SAP
# 
# ### Aanname
# Het spendbestand is een export uit **SAP**. Het is waarschijnlijk een rapport van werkelijke kosten per kostenplaats. Het bestand is daarna verrijkt met stamgegevens van artikelen en leveranciers.
# 
# **Status:** aannemelijk (nog niet bevestigd)
# 
# ### Waarom deze conclusie
# | Waarneming | Waarom dit op SAP wijst |
# |---|---|
# | Kolomnamen zoals `Wrd./versl.val.`, `Totl. ingev. hoevh.`, `GeboekEH`, `Tegenrek.`, `DocSrt`, `Kost.soort` | Dit zijn de afgekorte Nederlandse veldlabels uit SAP CO-rapporten |
# | `DocSrt` met waarden zoals `WL` (64%) | WL is in SAP de standaard documentsoort voor een goederenuitgifte bij een levering |
# | `Ink.doc.` begint met 45… (bijv. 4500148497) | 45… is de standaard nummerreeks voor inkooporders in SAP |
# | `Vest` is overal 1000 | 1000 is een veelgebruikte standaardcode voor een vestiging of bedrijfsnummer in SAP |
# | Kostensoort + tegenrekening + kostenplaats/WBS per regel | Typische opbouw van een rapport met CO-boekingen (Controlling) |
# | `GeboekEH` met `STU` | SAP-eenheidscode voor "stuk" in de Nederlandse taalinstelling |
# 
# **Kanttekeningen:**
# - `Doc.nr.` is alfanumeriek (bijv. A002IUQM00). SAP-documentnummers zijn normaal alleen cijfers. Dit kan een referentie- of extern nummer zijn.
# - `UNSPSC`, `AOC`, `Risicoklasse`, `Budgethouder` en de adres- en btw-velden staan niet in een standaard CO-rapport. Die zijn er dus later aan gekoppeld (door BI of een datawarehouse).
# 
# ### Gevolgen voor het GHG Protocol (scope 3)
# 1. **Een regel is een kostenboeking, geen inkoop.** De afbakening van wat wel en niet meetelt loopt via de hiërarchie van kostensoorten (`Kst categorie4-6`). Personeel, afschrijvingen, belastingen en interne verrekeningen tellen niet mee voor scope 3.
# 2. **Uitgifte uit voorraad (WL) is verbruik, geen inkoop.** Categorie 1 vraagt om wat in het verslagjaar is *ingekocht*. Het verschil tussen verbruik en inkoop is de voorraadmutatie. Verbruik kan een acceptabele benadering zijn, maar het moet als keuze worden vastgelegd. Daarnaast zijn uitgiften gewaardeerd tegen de voorraadprijs (vaak een voortschrijdend gemiddelde), niet tegen de werkelijke inkoopprijs.
# 3. **Interne verrekeningen kunnen leiden tot dubbeltelling.** Secundaire kostensoorten (interne doorbelastingen tussen kostenplaatsen) moeten eruit.
# 4. **Kapitaalgoederen (cat. 2) zitten hier waarschijnlijk niet in.** Investeringen lopen in SAP via de balans of activa, niet via kostensoorten. Het GHG Protocol telt kapitaalgoederen in het jaar van aanschaf, niet via afschrijving. Voor categorie 2 is dus een aparte bron nodig, zoals het activaregister.
# 5. **Energie, afval, reizen en transport toewijzen aan de juiste categorie.** Energie hoort bij scope 1/2 en categorie 3 (niet bij categorie 1). Afval valt onder categorie 5, zakenreizen onder 6 en transport onder 4. Idealiter berekenen we GHG vanuit afval en mobiliteit vanuit de data van de afvalverwerker(s) en de WPM-rapportage.
# 6. **Btw.** Een ziekenhuis is grotendeels vrijgesteld van btw. Betaalde btw is dan meestal niet aftrekbaar en kan in het geboekte bedrag zitten. Spend-factoren (EXIOBASE) gaan uit van bedragen zonder btw.
# 7. **Storno's en creditnota's** staan als negatieve regels in het bestand. De berekening moet uitgaan van netto bedragen.
# 8. **Herhaalbaarheid.** Een SAP-rapport is opnieuw te draaien met dezelfde variant en selectie. Leg die vast, dan kan de interne medewerker elk jaar dezelfde extractie maken.
# 
# ### Vragen aan de opdrachtgever (controle van de aanname)
# **Bron en extractie**
# 1. Uit welk systeem komt het bestand, en met welke transactie, query of rapport is het gemaakt (bijv. KSB1, een BW-query of een datawarehouse)?
# 2. Met welke selectie is het gedraaid: bedrijfsnummer, periode (boekdatum of boekperiode, inclusief speciale perioden 13-16?), welke kostenplaatsen en welke kostensoorten?
# 3. Bevat het bestand alleen primaire kostensoorten, of ook secundaire (interne doorbelastingen)?
# 4. Welke velden zijn er later aan gekoppeld (UNSPSC, AOC, Risicoklasse, Budgethouder, leveranciersadres), uit welke bron en op welke sleutel?
# 5. Wat is `Doc.nr.` precies?
# 
# **Betekenis van de boekingen**
# 6. Wat betekenen de 6 waarden van `DocSrt`, en de 2 waarden van `Doc.srt.status` ("Binnen/Buiten inkoop")?
# 7. Zijn WL-regels uitgiften uit het eigen magazijn? Tegen welke prijs zijn die gewaardeerd?
# 8. Zitten investeringen of activa in dit bestand? Het beste zou zijn als we deze direct vanuit een activaregister kunnen opnemen.
# 9. Zijn de bedragen inclusief of exclusief btw? Wordt niet-aftrekbare btw als kosten geboekt?

# In[12]:


import pandas as pd

# Boek.datum is tekst in de vorm dd.mm.jjjj; omzetten naar een echte datum
df["boekdatum"] = pd.to_datetime(df["Boek.datum"], format="%d.%m.%Y", errors="coerce")

# Regels die niet om te zetten zijn (verwacht: 0)
niet_omgezet = df["boekdatum"].isna().sum()
print(f"Niet om te zetten naar datum: {niet_omgezet} regels")

print(f"Eerste boekdatum: {df['boekdatum'].min():%d-%m-%Y}")
print(f"Laatste boekdatum: {df['boekdatum'].max():%d-%m-%Y}")


# In[14]:


buiten_2025 = df[df["boekdatum"].dt.year != 2025]

print(f"Regels buiten 2025: {len(buiten_2025)}")
print(f"Bedrag buiten 2025: € {buiten_2025['Wrd./versl.val.'].sum():,.2f}")


# In[15]:


df["boekmaand"] = df["boekdatum"].dt.to_period("M")

per_maand = df.groupby("boekmaand").agg(
    regels=("Doc.nr.", "size"),
    bedrag=("Wrd./versl.val.", "sum"),
    boekdagen=("boekdatum", "nunique"),
)
print(per_maand)


# ### Conclusies
# 
# 1. De periode is kalenderjaar 2025. Er hoeft niet op datum gefilterd te worden. Vraag SP02 is daarmee deels beantwoord (periode); de rest van de selectie is nog open.
# 2. De extractie lijkt compleet per maand. Er zijn geen lege of dunne maanden.
# 3. De 301 unieke boekdatums zijn verklaard. Meer dan ±21 boekdagen per maand betekent dat er ook in het weekend wordt geboekt. Dat past bij geautomatiseerde boekingen, zoals uitgiften uit het magazijn (WL).
# 4. December is veruit de grootste maand.

# ## Test 2: Documentsoort × lege waarden
# 
# ### Wat
# Per documentsoort (`DocSrt`) bekijken we:
# 1. **Omvang:** aantal regels en bedrag (totaal en aandeel), en het bedrag per maand.
# 2. **Lege waarden:** welk deel van de regels mist een artikel, een hoeveelheid, een leverancier of een inkooporder. Dit doen we zowel in regels als in bedrag.
# 
# ### Waarom
# De lege waarden in het bestand vallen in vaste blokken: ±11% zonder artikel, ±14% zonder hoeveelheid, 5,4% zonder leverancier en 78% zonder inkooporder. Dat wijst erop dat het bestand **verschillende soorten boekingen** bevat. Elke soort vraagt een andere aanpak voor scope 3:
# 
# | Als een regel… | dan… |
# |---|---|
# | een uitgifte uit voorraad is (WL?) | is het verbruik, gewaardeerd tegen de voorraadprijs (zie herkomstnotitie, gevolg 2) |
# | een factuur is | is het inkoop tegen de werkelijke prijs |
# | een memoriaalboeking is | kan het een correctie of interne verrekening zijn: mogelijk uitsluiten |
# | een artikel en UNSPSC heeft | kunnen we classificeren via het artikel |
# | alleen een omschrijving of kostensoort heeft | moeten we classificeren via tekst of kostensoort |
# | een hoeveelheid heeft | is een berekening op basis van activiteit mogelijk |
# 
# Met de test stellen we per regeltype vast **welke informatie beschikbaar is**. Daaruit volgt welke classificatie- en rekenmethode mogelijk is.
# 
# ### Verwachting (hypothese)
# - WL: veel regels, met artikel en hoeveelheid, zonder inkooporder.
# - Facturen: wel een inkooporder of leverancier, vaker zonder artikel.
# - Regels zonder leverancier (5,4%): memoriaal- of interne boekingen.
# 
# ### Gevolg
# De uitkomst levert een eerste **indeling in regeltypes**. Daarop bouwen test 3 (afbakening via kostensoort) en de keuze voor de GHG-categorie per regel voort. De betekenis van de documentsoorten blijft een vraag aan de opdrachtgever (SP06).

# In[16]:


# Per regel: ontbreekt het artikel, de hoeveelheid, de leverancier of de inkooporder?
ontbreekt = pd.DataFrame({
    "geen_artikel": df["Artikel"].isna(),
    "geen_hoeveelheid": df["Totl. ingev. hoevh."].isna(),
    "geen_leverancier": df["Lev naam"].isna(),
    "geen_inkooporder": df["Ink.doc."].isna(),
})

# Aandeel regels per documentsoort waarbij de waarde ontbreekt (in %)
pct_regels = ontbreekt.groupby(df["DocSrt"]).mean() * 100
pct_regels["regels"] = df.groupby("DocSrt").size()

print(pct_regels.round(1))


# In[17]:


bedrag_abs = df["Wrd./versl.val."].abs()
totaal_per_docsrt = bedrag_abs.groupby(df["DocSrt"]).sum()

pct_bedrag = pd.DataFrame()
for kolom in ontbreekt.columns:
    # Bedrag alleen meetellen op regels waar de waarde ontbreekt
    bedrag_bij_leeg = bedrag_abs.where(ontbreekt[kolom], 0)
    pct_bedrag[kolom] = bedrag_bij_leeg.groupby(df["DocSrt"]).sum() / totaal_per_docsrt * 100

print(pct_bedrag.round(1))


# **Algemeen:** de lege waarden hangen sterk samen met de documentsoort. Het bestand bevat dus verschillende soorten boekingen. Regels zonder leverancier zijn in bedrag verwaarloosbaar (0%).
# 
# **Bevindingen per documentsoort (hypotheses; betekenis bevestigen via SP06)**
# 
# | DocSrt | Patroon | Hypothese | Gevolg |
# |---|---|---|---|
# | **CR** | leverancier altijd gevuld; geen artikel, geen inkooporder | crediteurenfactuur zonder inkooporder (diensten, huur, energie, honoraria). **Geen** memoriaal, omdat er altijd een leverancier is | Wel meenemen. Classificeren via kostensoort, leverancier en omschrijving. Waarschijnlijk ook bron voor cat. 3, 5 en 6 |
# | **MF** | gemengd: ±⅓ van de regels (17% van het bedrag) zonder artikel en inkooporder | twee subgroepen: met en zonder inkooporder | Splitsen en apart beoordelen |
# | **ML** | alles gevuld, inclusief inkooporder | factuur bij een inkooporder, of alleen het prijsverschil daarop | **Risico op dubbeltelling met WE** op dezelfde orderregel: testen |
# | **MV** | artikel, hoeveelheid en leverancier gevuld; nooit een inkooporder | verbruik zonder inkooporder, mogelijk consignatievoorraad (bijv. implantaten) | Steekproef |
# | **WE** | alles gevuld, inclusief inkooporder | goederenontvangst op een inkooporder, met de kosten op een kostenplaats | Meenemen; zie de dubbeltellingstest met ML |
# | **WL** | artikel en hoeveelheid gevuld; vrijwel nooit een inkooporder; 92% van de regels heeft toch een leverancier | uitgifte uit het magazijn (verbruik tegen voorraadprijs). De leverancier komt waarschijnlijk uit de artikelstamgegevens (vgl. SP04) | Meenemen als verbruik, een proxy van inkoop, geen directe inkoop (keuze vastleggen) |

# # Vervolg op documentsoorten
# 
# **Basis:** bevindingen hierboven.
# **Doel:** de hypotheses per documentsoort toetsen, zodat we per regeltype kunnen bepalen of het meetelt, hoe we classificeren en welke rekenmethode past.
# 
# | # | Stap | Waarom | Betreft | Status |
# |---|---|---|---|---|
# | V1 | **Omvang per `DocSrt` vastleggen:** netto en absoluut bedrag, aandeel, en bedrag per maand | Bepaalt waar we de meeste tijd in steken. Verklaart ook de piek in december (test 1) | alle | open |
# | V2 | **Steekproef per `DocSrt`:** de 10 grootste en 10 willekeurige regels (vaste seed), met bedrag, kostensoort, leverancier, omschrijvingen, inkooporder en tegenrekening. Visueel beoordelen in Excel | Snel zicht op wat er per documentsoort is gekocht; toetst de hypotheses (CR = factuur zonder inkooporder, MV = consignatie?) | alle, vooral CR en MV | export loopt |
# | V3 | **Dubbeltellingstest WE ↔ ML:** komen dezelfde `Ink.doc.` + `Pos` in beide voor? Hoe verhouden de bedragen zich (volledig bedrag of alleen prijsverschil)? | Als ML de volledige factuur is naast de kosten bij ontvangst (WE), dan telt dezelfde inkoop twee keer | WE, ML | open |
# | V4 | **MF splitsen** in met en zonder inkooporder, en beide helften apart profileren (lege waarden, kostensoorten, leveranciers) | MF bestaat uit twee groepen die mogelijk een andere aanpak vragen | MF | open |
# | V5 | **Leverancier bij WL:** vergelijken met de leverancier bij WE voor hetzelfde `Artikel` | Toetst of de leverancier bij WL uit de artikelstamgegevens komt (vgl. SP04), en dus bruikbaar is voor leveranciersanalyse | WL | open |
# 
# **Na V1-V5:** per documentsoort een besluit vastleggen in het besluitlog (meenemen / uitsluiten / splitsen, classificatieroute, rekenmethode).
# 
# **Vragen aan de opdrachtgever:** de betekenis van de documentsoorten staat al als **SP06** in `Vragen_opdrachtgever.md`. Nieuwe vragen die uit V1–V5 volgen, voegen we daar toe.

# In[18]:


bedrag = df["Wrd./versl.val."]

omvang = pd.DataFrame({
    "regels": df.groupby("DocSrt").size(),
    "positief_mln": bedrag.where(bedrag > 0, 0).groupby(df["DocSrt"]).sum() / 1_000_000,
    "negatief_mln": bedrag.where(bedrag < 0, 0).groupby(df["DocSrt"]).sum() / 1_000_000,
})
omvang["netto_mln"] = omvang["positief_mln"] + omvang["negatief_mln"]
omvang["aandeel_netto_%"] = omvang["netto_mln"] / omvang["netto_mln"].sum() * 100

# Sorteren op netto bedrag en een totaalregel toevoegen
omvang = omvang.sort_values("netto_mln", ascending=False)
omvang.loc["Totaal"] = omvang.sum()

print(omvang.round(1))


# In[20]:


df["boekdatum"] = pd.to_datetime(df["Boek.datum"], format="%d.%m.%Y")
df["boekmaand"] = df["boekdatum"].dt.to_period("M")

per_maand = df.pivot_table(
    index="DocSrt",
    columns="boekmaand",
    values="Wrd./versl.val.",
    aggfunc="sum",
)
print((per_maand / 1_000_000).round(1))


# In[21]:


kolommen_steekproef = [
    "Doc.nr.", "Boek.datum", "DocSrt", "Doc.srt.status",
    "Wrd./versl.val.", "Totl. ingev. hoevh.", "GeboekEH",
    "Kost.soort", "Kostensoortomschr.", "Tegenrek.",
    "Kpl of WBS omschrijving", "Lev naam",
    "Omschrijving", "Artikelomschrijving", "Ink.doc.", "Pos",
]

with pd.ExcelWriter("steekproef_docsrt.xlsx") as writer:
    for docsrt, groep in df.groupby("DocSrt"):
        grootste = groep.nlargest(10, "Wrd./versl.val.")
        meest_negatief = groep.nsmallest(5, "Wrd./versl.val.")
        willekeurig = groep.sample(10, random_state=42)  # vaste seed: herhaalbaar

        steekproef = pd.concat([grootste, meest_negatief, willekeurig])
        steekproef[kolommen_steekproef].to_excel(writer, sheet_name=docsrt, index=False)


# In[22]:


tegenrek = (
    df.groupby(["DocSrt", "Tegenrek."], dropna=False)["Wrd./versl.val."]
    .agg(regels="size", bedrag="sum")
    .reset_index()
)

for docsrt, groep in tegenrek.groupby("DocSrt"):
    groep = groep.sort_values("bedrag", ascending=False)
    groep["aandeel_%"] = (groep["bedrag"] / groep["bedrag"].sum() * 100).round(1)
    print(f"\n{docsrt}")
    print(groep.head(5).to_string(index=False))


# ## Wat zijn de documentsoorten? (conclusie na steekproef en tegenrekeningen)
# 
# **Sleutel voor het lezen van `Tegenrek.`:**
# - **kleine nummers** (bijv. 7957, 2373): **crediteurnummers**. Ze hebben hetzelfde formaat als `Leveranciersnr`, en elke leverancier heeft een eigen nummer.
# - **1511600**: **ontvangen goederen/diensten, nog niet gefactureerd** (in SAP: GR/IR-rekening).
# - **3111100 t/m 3111400**: **voorraadrekeningen** (vier magazijnen of voorraadsoorten).
# 
# | DocSrt | Netto (€ mln) | Tegenrekening | Inhoud (kostensoorten) | Conclusie: wat is het? | Zekerheid | Gevolg voor GHG |
# |---|---|---|---|---|---|---|
# | **CR** | 376,7 (47%) | crediteurnummers, sterk gespreid (top 5 = 20%) | huur, software, bouwprojecten, dure geneesmiddelen, uitzendkrachten, vervoer, helikopter, cursussen, studiekosten | **Crediteurenfactuur zonder inkooporder**: de kosten worden direct bij de factuur geboekt | aannemelijk | Meenemen. Classificeren op kostensoort + leverancier. Hier zitten ook posten die **niet** in scope 3 horen (bijv. studiekostenvergoeding) of in een andere categorie (bouw → cat. 2?, vervoer → cat. 4) |
# | **MF** | 16,1 (2%) (+51,5 / −35,4) | crediteurnummers | **"Technical Clearing Account for Integrated Asset Acquisition"**, vrachten en emballage, geneesmiddelen, afval, onderzoek | **Diverse facturen**, inclusief **facturen voor investeringen** die via een technische tussenrekening naar de activa worden doorgeboekt | aannemelijk | De tussenrekening voor investeringen is geen kostenpost: uitsluiten uit cat. 1 (cat. 2 via het activaregister, SP08). Verklaart waarschijnlijk de grote plus- en minboekingen (okt. −19,8). Rest classificeren zoals CR |
# | **ML** | 287,3 (36%) | **1511600 (100%)** | vooral **dure geneesmiddelen**, ook software, onderhoudscontracten, bouw | **Ontvangst op inkooporder** (zelfde boekingswijze als WE): kosten bij ontvangst of acceptatie, tegen de nog-te-factureren-rekening. Waarschijnlijk een aparte stroom, bijv. apotheek of diensten | aannemelijk | Meenemen. Geen factuur, dus geen dubbeltelling met WE door de boekingswijze. Overlap op orderregel wel kort controleren (V3) |
# | **WE** | 94,2 (12%) | **1511600 (100%)** | computers, laboratorium, implantaten, onderzoek, bouw, onderhoud | **Goederenontvangst op inkooporder**, direct op een kostenplaats (geen voorraad) | aannemelijk | Meenemen. Classificeren via artikel/UNSPSC + kostensoort |
# | **WL** | 27,3 (3%) | **voorraadrekeningen 3111x00** | verbruiksartikelen (handschoenen, hechtmateriaal, linnengoed, koffie) | **Uitgifte uit het magazijn** naar een kostenplaats (verbruik tegen voorraadprijs) | aannemelijk (sterk) | Meenemen als benadering van inkoop (keuze vastleggen; effect klein). **110.138 regels zonder tegenrekening hebben bedrag 0**: geen invloed op spend, wel opvallend |
# | **MV** | 0,8 (0,1%) | **voorraadrekeningen 3111x00** | vooral **voorraadverschillen**, verder voeding en dranken | **Voorraadcorrecties** (verschillen bij inventarisatie) en enkele mutaties | aannemelijk | Verwaarloosbaar. Bij voorkeur samen met WL behandelen als verbruik, of uitsluiten. Keuze vastleggen |
# 
# **Wat dit betekent voor het geheel**
# - **Inkoop op voorraad staat niet in dit bestand**: die loopt via de balans. Dit bestand toont alleen het verbruik (WL/MV). Er is dus geen dubbeltelling tussen inkoop op voorraad en uitgifte.
# - **Inkoop op inkooporder** wordt geboekt bij ontvangst (WE/ML), niet bij de factuur. De factuur verrekent alleen de nog-te-factureren-rekening.
# - **Inkoop zonder inkooporder** wordt geboekt bij de factuur (CR, deels MF).
# 
# **Nog te controleren**
# 1. Is `Tegenrek.` bij CR en MF gelijk aan `Leveranciersnr`? (bevestigt "tegenrekening = crediteur")
# 2. Telt de "Technical Clearing Account" in MF op tot ±0? Welke bedragen blijven over?
# 3. V3 in verkorte vorm: komen dezelfde `Ink.doc.` + `Pos` voor in zowel WE als ML?
# 4. Wat zijn de 110.138 WL-regels met bedrag 0 (hoeveelheid zonder waarde)?
# 5. Is er mogelijke overlap tussen deze SAP dataset en de lab inkoop?

# In[23]:


""" Controle 1: is de tegenrekening bij CR en MF het crediteurnummer? """

facturen = df[df["DocSrt"].isin(["CR", "MF"])].copy()

# Beide kolommen naar tekst in hetzelfde formaat (geen decimalen, geen voorloopnullen)
facturen["tegenrek_tekst"] = facturen["Tegenrek."].astype("Int64").astype(str)
facturen["levnr_tekst"] = facturen["Leveranciersnr"].str.strip().str.lstrip("0")

facturen["tegenrek_is_crediteur"] = facturen["tegenrek_tekst"] == facturen["levnr_tekst"]

# Aandeel regels waarbij de tegenrekening gelijk is aan het crediteurnummer (in %)
print(facturen.groupby("DocSrt")["tegenrek_is_crediteur"].mean().mul(100).round(1))


# **Conclusies**
# - **CR = crediteurenfactuur zonder inkooporder: bevestigd** (interne test). De kosten worden direct bij de factuur geboekt. De 0,2% afwijkende regels hebben een kostensoort als tegenrekening (herboekingen) en kleine, negatieve bedragen. Geen gevolg voor de aanpak.
# - **MF is gemengd:** twee derde is factuur (crediteur als tegenrekening), een derde heeft een andere tegenrekening. Voor scope 3 is alleen van belang welk deel echte inkoop is en welk deel een technische doorboeking. Dat beantwoordt controle 2. De afwijkende tegenrekeningen pluizen we niet verder uit.
# - **Gevolg:** de tegenrekening is een betrouwbare indicator voor het soort boeking (crediteur = factuur, 1511600 = ontvangst, 3111x00 = voorraad). Dat kunnen we later gebruiken als regel in de pijplijn.

# In[25]:


""" Controle 2: de tussenrekening voor investeringen """

is_clearing = df["Kostensoortomschr."].str.contains("Technical Clearing", na=False)
clearing = df[is_clearing]

bedrag = clearing["Wrd./versl.val."]
overzicht = pd.DataFrame({
    "regels": clearing.groupby("DocSrt").size(),
    "positief_mln": bedrag.where(bedrag > 0, 0).groupby(clearing["DocSrt"]).sum() / 1_000_000,
    "negatief_mln": bedrag.where(bedrag < 0, 0).groupby(clearing["DocSrt"]).sum() / 1_000_000,
    "netto_mln": bedrag.groupby(clearing["DocSrt"]).sum() / 1_000_000,
})
print(overzicht.round(2))


# **Conclusies**
# - **De tussenrekening heft zichzelf niet op.** Er blijft € 11,4 mln netto over. Waarschijnlijk staat alleen de factuurkant in dit bestand. De doorboeking naar de activa loopt via de balans en heeft geen kostenplaats, dus die valt buiten een kostenrapport.
# - **Dit zijn investeringen, geen ingekochte goederen.** Opnemen in cat. 1 zou investeringen verkeerd tellen. **Besluit (voorstel): kostensoort "Technical Clearing Account…" uitsluiten uit cat. 1 en onderbrengen in cat. 2.**
# - **Categorie 2 halen we idealiter uit het activaregister.** Dat hebben we niet (SP08), dus voor nu baseren we cat. 2 op deze kostensoort.
# - **Beperking (opnemen in de assumption log):** cat. 2 is hiermee waarschijnlijk **onvolledig**. Alleen investeringen die via deze tussenrekening in het kostenrapport terechtkomen, worden meegeteld. Investeringen die volledig via de balans lopen (bijv. bouw in uitvoering op een WBS-element), ontbreken mogelijk.
# - **MF bestaat netto grotendeels uit deze tussenrekening:** € 11,4 van € 16,1 mln. Wat overblijft (± € 4,7 mln netto) bestaat uit grote plus- en minboekingen: +38,4 / −33,8.
# - **De −€ 19,8 mln in oktober komt níet van deze tussenrekening** (die heeft in totaal maar −1,7 negatief). Dit nemen we mee naar test 4 (storno's).

# In[ ]:


""" Controle 3: overlap tussen WE en WL """

heeft_order = df["Ink.doc."].notna()

ink_doc = df.loc[heeft_order, "Ink.doc."].astype(str).str.replace(r"\.0$", "", regex=True)
pos = df.loc[heeft_order, "Pos"].astype("Int64").astype(str)

df.loc[heeft_order, "orderregel"] = ink_doc + "-" + pos

orderregels_we = set(df.loc[df["DocSrt"] == "WE", "orderregel"].dropna())
orderregels_ml = set(df.loc[df["DocSrt"] == "ML", "orderregel"].dropna())
overlap = orderregels_we & orderregels_ml

print(f"Orderregels in WE: {len(orderregels_we)}")
print(f"Orderregels in ML: {len(orderregels_ml)}")
print(f"In beide: {len(overlap)}")

# Bedrag op de overlappende orderregels, per documentsoort (in € mln)
in_overlap = df[df["orderregel"].isin(overlap)]
print((in_overlap.groupby("DocSrt")["Wrd./versl.val."].sum() / 1_000_000).round(2))


# **Conclusies**
# - **WE en ML zijn gescheiden stromen.** Een orderregel wordt via WE óf via ML ontvangen, vrijwel nooit via beide.
# - **Geen dubbeltelling van betekenis:** de overlap is 0,04% van de orderregels in ML en € 0,16 mln. Dat is verwaarloosbaar ten opzichte van € 381 mln in WE + ML. Niet verder uitzoeken.
# - **Bevestigt de eerdere hypothese:** ML is een ontvangstboeking (net als WE), geen factuur bij een WE-ontvangst.
# - **Open:** waarom er twee aparte ontvangststromen zijn, is nog onbekend. ML bevat vooral dure geneesmiddelen, software en onderhoud. Voor de berekening maakt het niet uit; voor het begrip van de bron wel. Dit hoort bij vraag SP06 (betekenis van de documentsoorten).

# In[29]:


""" Controle 4: WL-regels met bedrag 0 """
wl_nul = df[(df["DocSrt"] == "WL") & (df["Wrd./versl.val."] == 0)]

print(f"WL-regels met bedrag 0: {len(wl_nul)}")
print(f"Waarvan zonder tegenrekening: {wl_nul['Tegenrek.'].isna().sum()}")
print(f"Totale hoeveelheid: {wl_nul['Totl. ingev. hoevh.'].sum():,.0f}")

# Welke kostensoorten en artikelen komen het meest voor?
print(wl_nul["Kostensoortomschr."].value_counts().head(10))
print(wl_nul["Artikelomschrijving"].value_counts().head(10))


# In[30]:


wl = df[df["DocSrt"] == "WL"]
documenten_met_bedrag = set(wl.loc[wl["Wrd./versl.val."] != 0, "Doc.nr."])

wl_nul_in_gemengd_doc = wl_nul["Doc.nr."].isin(documenten_met_bedrag)
print(f"Nulregels in een document dat ook regels met bedrag heeft: {wl_nul_in_gemengd_doc.mean():.0%}")


# In[32]:


is_ghx = df["Artikelomschrijving"].str.startswith("GHX", na=False)

# Staat het echte product in de regeltekst?
print(df.loc[is_ghx & (df["DocSrt"] == "WL"), "Omschrijving"].value_counts().head(10))

# Komen GHX-artikelen ook voor in andere documentsoorten, en met welk bedrag (€ mln)?
ghx_per_docsrt = df[is_ghx].groupby("DocSrt")["Wrd./versl.val."].agg(["size", "sum"])
ghx_per_docsrt["sum"] /= 1_000_000
print(ghx_per_docsrt.round(2))


# **Conclusies**
# - **WL-regels met bedrag 0 registreren een hoeveelheid, niet de kosten.** De kosten zijn al geboekt via de ontvangst op de inkooporder (WE). Voor GHX-artikelen is dat aannemelijk (sterk); voor de dummy-lab- en implantaatartikelen nog niet getoetst, maar het patroon is gelijk.
# - **Voor de spend:** geen gevolg (bedrag 0).
# - **Voor rekenen op basis van hoeveelheid:** **WL-regels met bedrag 0 niet meetellen.** Anders telt de hoeveelheid dubbel (WE + WL). Regels behouden in de data, met een vlag (bijv. `alleen_hoeveelheid = True`).
# - **Voor classificatie:** bij verzamelartikelen (GHX, DUMMY) zegt het artikel en de UNSPSC weinig. **`Omschrijving` is daar de bron voor classificatie.**

# ## Controle 5: overlap lab-lijst ↔ spend 2025
# 
# **Context:** de lab-lijst heeft geen datum. **De periode is onbekend** (2024 of 2025). De bestandsnaam (`…UMCG2024`) wijst op 2024, maar dat is niet geverifieerd (vraag LD03). We vergelijken op twee niveaus: artikel en transactie. Niveau 3 moet uitwijzen of de lab-lijst over dezelfde periode gaat als de spend.
# 
# ### Niveau 2: artikel (`artikelnummer` ↔ `Artikelnr.lev.`)
# 
# | # | Vraag | Waarom |
# |---|---|---|
# | 2a | Welk deel van de lab-artikelen komt terug in de spend 2025? | Laat zien hoe goed de artikelnummers aansluiten |
# | 2b | Hoeveel spend 2025 (€, regels) zit op die artikelen, en in welke documentsoorten? | Omvang van het deel waar lab-lijst en spend elkaar raken |
# | 2c | Zijn de matches echt hetzelfde product (leverancier en omschrijving vergelijkbaar)? | Sluit valse matches uit, bijv. korte artikelnummers die bij meerdere leveranciers voorkomen |
# 
# ### Niveau 3: transactie (artikel + hoeveelheid + bedrag)
# 
# | # | Vraag | Waarom |
# |---|---|---|
# | 3a | Welk deel van de gematchte artikelen heeft ook een regel met dezelfde hoeveelheid en hetzelfde bedrag? | Veel exacte matches betekent dezelfde bestellingen, dus dezelfde periode |
# | 3b | Hoe verhoudt de prijs per stuk in de lab-lijst zich tot die in de spend 2025? | Gelijke prijzen passen bij dezelfde contractperiode; een systematisch verschil wijst op een andere periode |
# 
# **Besluit na niveau 3:**
# - **dezelfde periode (2025):** de lab-lijst en de spend bevatten deels dezelfde inkoop. De lab-impact **vervangt** de spend-based berekening voor die regels; niet optellen (dubbeltelling).
# - **andere periode:** de lab-lijst alleen gebruiken als **bibliotheek van factoren per artikel**, toegepast op de hoeveelheden van 2025.
# - **geen duidelijk beeld:** de periode blijft open (LD03). In het rapport opnemen als aanname, met de keuze die het minste risico op dubbeltelling geeft.
# 
# **Buiten beschouwing:** WL-regels met bedrag 0 (controle 4). Die registreren alleen een hoeveelheid; de kosten staan al in WE.

# In[35]:


lab = pd.read_excel(r"C:\Users\ian_a\Projects\UMCG-scope3\00_raw\Output_LabDisposables_final_060826_UMCG2024.xlsx")

def normaliseer_artikelnr(kolom):
    """Tekst, hoofdletters, alleen letters en cijfers, zonder voorloopnullen."""
    sleutel = (
        kolom.astype(str)
        .str.upper()
        .str.replace(r"\.0$", "", regex=True)        # getal ingelezen als float
        .str.replace(r"[^A-Z0-9]", "", regex=True)   # spaties, punten, streepjes weg
        .str.lstrip("0")
    )
    # Lege waarden mogen niet matchen
    return sleutel.where(kolom.notna() & (sleutel != ""))

lab["artnr_sleutel"] = normaliseer_artikelnr(lab["artikelnummer"])
df["artnr_sleutel"] = normaliseer_artikelnr(df["Artikelnr.lev."])


# In[36]:


alleen_hoeveelheid = (df["DocSrt"] == "WL") & (df["Wrd./versl.val."] == 0)
spend = df[~alleen_hoeveelheid]

print(f"Regels in spend voor vergelijking: {len(spend)}")


# In[37]:


artikelen_lab = set(lab["artnr_sleutel"].dropna())
artikelen_spend = set(spend["artnr_sleutel"].dropna())
gevonden = artikelen_lab & artikelen_spend

# 2a: welk deel van de lab-artikelen komt terug in de spend?
print(f"Artikelen in lab-lijst: {len(artikelen_lab)}")
print(f"Teruggevonden in spend 2025: {len(gevonden)} ({len(gevonden) / len(artikelen_lab):.0%})")

# 2a, gewogen: welk deel van de lab-bestelwaarde valt op die artikelen?
lab["bestelwaarde"] = lab["verpakking_besteld"] * lab["prijs_per_verpakking"]
lab_gevonden = lab["artnr_sleutel"].isin(gevonden)
print(f"Lab-bestelwaarde op teruggevonden artikelen: {lab.loc[lab_gevonden, 'bestelwaarde'].sum() / lab['bestelwaarde'].sum():.0%}")

# 2b: hoeveel spend 2025 zit op die artikelen, per documentsoort?
spend_gevonden = spend[spend["artnr_sleutel"].isin(gevonden)]
overlap = spend_gevonden.groupby("DocSrt")["Wrd./versl.val."].agg(regels="size", bedrag="sum")
overlap["bedrag_mln"] = (overlap["bedrag"] / 1_000_000).round(2)
print(overlap[["regels", "bedrag_mln"]])
print(f"Totaal: € {spend_gevonden['Wrd./versl.val.'].sum() / 1_000_000:.1f} mln")


# In[38]:


# Lab: alleen teruggevonden artikelen, met een eigen regelnummer
lab_regels = lab.loc[lab["artnr_sleutel"].isin(gevonden)].reset_index(names="lab_rij")
lab_regels["bedrag_lab"] = (lab_regels["verpakking_besteld"] * lab_regels["prijs_per_verpakking"]).round(2)
lab_regels = lab_regels[["lab_rij", "artnr_sleutel", "verpakking_besteld", "bedrag_lab"]]

# Spend: unieke combinaties van artikel, hoeveelheid en bedrag
spend_regels = spend_gevonden[["artnr_sleutel", "Totl. ingev. hoevh.", "Wrd./versl.val."]].copy()
spend_regels.columns = ["artnr_sleutel", "hoeveelheid", "bedrag_spend"]
spend_regels = spend_regels.drop_duplicates()


# In[39]:


koppeling = lab_regels.merge(
    spend_regels,
    left_on=["artnr_sleutel", "verpakking_besteld"],
    right_on=["artnr_sleutel", "hoeveelheid"],
    how="inner",
)

# Bedrag gelijk binnen 1%
verschil = (koppeling["bedrag_lab"] - koppeling["bedrag_spend"]).abs()
koppeling["bedrag_gelijk"] = verschil <= 0.01 * koppeling["bedrag_spend"].abs()

# Lab-regels met een prijs: de nul-prijsregels (18,9%) kunnen nooit op bedrag matchen
lab_met_prijs = lab_regels[lab_regels["bedrag_lab"] > 0]

match_aantal = koppeling["lab_rij"].nunique()
match_bedrag = koppeling.loc[koppeling["bedrag_gelijk"], "lab_rij"].nunique()

print(f"Lab-regels (teruggevonden artikelen): {len(lab_regels)}, waarvan met prijs: {len(lab_met_prijs)}")
print(f"Zelfde artikel + aantal: {match_aantal} ({match_aantal / len(lab_regels):.0%})")
print(f"Zelfde artikel + aantal + bedrag: {match_bedrag} ({match_bedrag / len(lab_met_prijs):.0%} van de regels met prijs)")


# In[40]:


# Spend: prijs per eenheid uit ontvangsten op inkooporder
inkoop = spend_gevonden[
    spend_gevonden["DocSrt"].isin(["WE", "ML"])
    & (spend_gevonden["Totl. ingev. hoevh."] > 0)
    & (spend_gevonden["Wrd./versl.val."] > 0)
].copy()
inkoop["prijs_per_eenheid"] = inkoop["Wrd./versl.val."] / inkoop["Totl. ingev. hoevh."]
prijs_spend = inkoop.groupby("artnr_sleutel")["prijs_per_eenheid"].median()

# Lab: prijs per verpakking, zonder nul-prijzen
prijs_lab = lab[lab["prijs_per_verpakking"] > 0].groupby("artnr_sleutel")["prijs_per_verpakking"].median()

# Artikelen met een prijs aan beide kanten
prijzen = pd.concat({"lab": prijs_lab, "spend": prijs_spend}, axis=1).dropna()
prijzen["verhouding"] = prijzen["spend"] / prijzen["lab"]
print(f"Artikelen met prijs aan beide kanten: {len(prijzen)}")


# In[42]:


grenzen = [0, 0.5, 0.95, 0.99, 1.01, 1.10, 2, float("inf")]
labels = [
    "< 0,5 (andere eenheid?)",
    "0,5-0,95 (spend goedkoper)",
    "0,95-0,99 (spend iets goedkoper)",
    "0,99-1,01 (gelijk)",
    "1,01-1,10 (spend iets duurder)",
    "1,10-2 (spend duurder)",
    "> 2 (andere eenheid?)",
]
prijzen["klasse"] = pd.cut(prijzen["verhouding"], bins=grenzen, labels=labels)

print(prijzen["klasse"].value_counts(normalize=True, sort=False).mul(100).round(1))
print(f"Mediaan verhouding: {prijzen['verhouding'].median():.3f}")


# **Conclusies**
# - **De lab-lijst bevat waarschijnlijk niet dezelfde transacties als de spend 2025.** De sterkste aanwijzing: maar 6% van de lab-regels met prijs heeft een spend-regel met hetzelfde artikel, aantal én bedrag (3a).
# - **Aanwijzing voor een eerdere periode:** ±31% van de artikelen is in de spend 1–10% duurder, wat past bij prijsindexatie. Over alle artikelen is ±37% duurder, ±8% gelijk en ±54% goedkoper. Dat is geen eenduidig beeld van indexatie. **De periode blijft open** (LD03); de bestandsnaam (`…UMCG2024`).
# - **Grote prijsverschillen** (±⅓ van de artikelen met verhouding < 0,5) wijzen mogelijk op een **verschil in eenheden** (spend per stuk, lab per verpakking). Nog niet getoetst.
# - **Besluit (voorstel):** vanwege 3a de lab-impact **niet optellen** bij de spend 2025. De lab-lijst alleen gebruiken als **bibliotheek van factoren per artikel** op de hoeveelheden van 2025, nadat de eenheden per artikel zijn afgestemd.

# ## Afbakening spendbestand: overwegingen
# 
# ### A1. Wat is een regel? Het boekmoment verschilt per documentsoort
# 
# | Regeltype | DocSrt | Netto | Boekmoment |
# |---|---|---|---|
# | Factuur zonder inkooporder | CR (+ deel MF) | € 377 mln (47%) | bij de factuur |
# | Ontvangst op inkooporder | WE, ML | € 381 mln (48%) | bij ontvangst |
# | Verbruik uit voorraad | WL, MV | € 28 mln (3,5%) | bij uitgifte, tegen voorraadprijs |
# | Gemengd / correcties | MF | € 16 mln (2%) | wisselend |
# 
# - **Geen dubbeltelling** tussen WE en ML (controle 3), en ook niet tussen inkoop op voorraad en uitgifte: inkoop op voorraad loopt via de balans en staat niet in dit bestand.
# - **Keuze vastleggen:** voor voorraadartikelen gebruiken we verbruik als benadering van inkoop. Het effect is klein (3,5%).
# 
# ### A2. Wat valt binnen scope 3? Uitsluiten of herindelen
# 
# | Onderdeel | Omvang | Overweging |
# |---|---|---|
# | "Technical Clearing Account…" | € 11,4 mln | uit cat. 1 → cat. 2 (onvolledig zonder activaregister) |
# | WL-regels met bedrag 0 | € 0 / 7,4 mln eenheden | geen effect op spend; **niet meetellen** bij rekenen op basis van hoeveelheid (SP10) |
# | Personeelsgerelateerde kosten (studiekosten, ontspanning personeel, e.d.) | onbekend | geen ingekochte goederen of diensten: uitsluiten → **test 3** |
# | Interne doorbelastingen (secundaire kostensoorten) | onbekend | uitsluiten (SP03) → **test 3** |
# | Energie | onbekend | niet in cat. 1: scope 1/2 + cat. 3 |
# | Afval, reizen, vervoer | onbekend | cat. 5, 6, 4. Bij voorkeur berekenen met activiteitsdata (afvalverwerker, WPM), en dan de spend op die kostensoorten **uitsluiten** om dubbeltelling te voorkomen |
# | "Kosten t.b.v. bouwprojecten" | onbekend | onderhoud (cat. 1) of investering (cat. 2)? |
# 
# ### A3. Overlap met andere bronnen
# 
# - **Lab-lijst:** bevat waarschijnlijk **niet dezelfde transacties** (6% exacte matches). Lab-impact dus niet optellen. Wel bruikbaar als bibliotheek van factoren voor ±€ 29 mln spend, mits de eenheden per artikel worden afgestemd. De periode van de lab-lijst blijft open (LD03).
# - **Afval, WPM en energie:** zodra we die data gebruiken, de bijbehorende spend uitsluiten (zie A4).
# 
# ### A4. Bedragen
# 
# - **Btw (SP09):** dit raakt alle regels. EXIOBASE rekent zonder btw. Dit punt moet beantwoord zijn vóór de berekening.
# - **Negatieve bedragen (€ 101 mln):** we rekenen netto. De −€ 19,8 mln in MF in oktober is nog niet verklaard → **test 4**.
# - **Aansluiting:** € 802,3 mln netto vergelijken met de jaarrekening (materiële en overige bedrijfskosten).
# 
# ### Classificatieroute per regeltype (gevolg van A3)
# 
# - **CR en MF-facturen:** via kostensoort + leverancier.
# - **WE, ML en WL:** via artikel / UNSPSC + kostensoort.
# - **Verzamel- en dummyartikelen (GHX, DUMMY):** via `Omschrijving`.

# In[43]:


vervoer = df[df["Kostensoortomschr."].isin(["Extern vervoer door derden", "Kosten Helicopter"])]

print(vervoer.groupby(["Kost.soort", "Kostensoortomschr."])["Wrd./versl.val."].agg(
    regels="size",
    netto_mln=lambda x: round(x.sum() / 1_000_000, 2),
))

