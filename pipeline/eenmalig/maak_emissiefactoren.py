"""
Eenmalig (per EXIOBASE-versie): zet EF_zorg_NL.xlsx (uitvoer van factors.py) om naar de koppeltabel
koppeltabellen/referentie/emissiefactoren_exiobase.csv, met de Exiobase-code (nr) als sleutel.

Welke factor per product:
    1. EF_mix_zorg_NL    gewogen naar de herkomst van wat de NL-zorgsector inkoopt (aanbevolen)
    2. EF_mix_NL_totaal  alleen als de zorgsector dit product niet inkoopt
    3. EF_alleen_NL      als ook 2 ontbreekt
De kolom 'variant' laat per product zien welke is gebruikt.

    python eenmalig/maak_emissiefactoren.py --ef "...\\temp\\exiobase\\EF_zorg_NL.xlsx" --categorieen "...\\temp\\exiobase\\exiobase_categorieen.csv"
"""

import argparse
from datetime import date
from pathlib import Path

import pandas as pd

parser = argparse.ArgumentParser()
parser.add_argument("--ef", required=True, help="EF_zorg_NL.xlsx")
parser.add_argument("--categorieen", required=True, help="exiobase_categorieen.csv (zelfde EXIOBASE-zip)")
parser.add_argument("--nieuw", default="koppeltabellen/referentie/emissiefactoren_exiobase.csv")
args = parser.parse_args()

ef = pd.read_excel(args.ef, sheet_name="Emissiefactoren").set_index("product")
aannames = pd.read_excel(args.ef, sheet_name="Aannames").set_index("instelling")["waarde"]
rijen = pd.read_excel(args.ef, sheet_name="Gebruikte_rijen")

categorieen = pd.read_csv(args.categorieen, sep=";", decimal=",", encoding="utf-8-sig", dtype=str)
categorieen = categorieen[["nr", "exiobase_product"]].rename(columns={"nr": "exiobase_code"})

# Elk product uit de categorielijst moet in het EF-bestand staan (zelfde EXIOBASE-zip)
ontbreekt = set(categorieen["exiobase_product"]) - set(ef.index)
if ontbreekt:
    raise ValueError(f"Producten niet in EF-bestand (andere EXIOBASE-versie?): {sorted(ontbreekt)[:5]}")

tabel = categorieen.join(ef, on="exiobase_product")

# Factor kiezen: zorgmix, anders NL-totaalmix, anders alleen NL
tabel["ef_kg_co2e_per_eur"] = tabel["EF_mix_zorg_NL"]
tabel["variant"] = "mix_zorg_NL"
for kolom, variant in [("EF_mix_NL_totaal", "mix_NL_totaal"), ("EF_alleen_NL", "alleen_NL")]:
    leeg = tabel["ef_kg_co2e_per_eur"].isna() & tabel[kolom].notna()
    tabel.loc[leeg, "ef_kg_co2e_per_eur"] = tabel.loc[leeg, kolom]
    tabel.loc[leeg, "variant"] = variant

# Herkomst
gassen = ", ".join(sorted(rijen["rij"].str.split(" - ").str[0].unique()))
tabel["methode_koppeling"] = "berekend"
tabel["onderbouwing"] = ("Ketenuitstoot per euro (M = S·L), gewogen naar herkomstregio; "
                         "basisprijzen, prijsniveau van het EXIOBASE-jaar; cradle-to-gate")
tabel["zekerheid"] = "aannemelijk"
tabel["bron"] = (f"EXIOBASE {aannames.get('bestand', '?')}, pymrio {aannames.get('pymrio-versie', '?')}, "
                 f"gassen {gassen} (GWP100 AR6, zonder biogeen CO2)")
tabel["datum"] = date.today().isoformat()
tabel["beoordeeld_door"] = ""

tabel = tabel.rename(columns={
    "EF_mix_zorg_NL": "ef_mix_zorg_NL",
    "EF_mix_NL_totaal": "ef_mix_NL_totaal",
    "EF_alleen_NL": "ef_alleen_NL",
    "inkoop_zorg_NL_MEUR": "inkoop_zorg_NL_meur",
})
kolommen = ["exiobase_code", "exiobase_product", "ef_kg_co2e_per_eur", "variant",
            "ef_mix_zorg_NL", "ef_mix_NL_totaal", "ef_alleen_NL", "inkoop_zorg_NL_meur",
            "methode_koppeling", "onderbouwing", "zekerheid", "bron", "datum", "beoordeeld_door"]

Path(args.nieuw).parent.mkdir(parents=True, exist_ok=True)
tabel[kolommen].to_csv(args.nieuw, sep=";", encoding="utf-8-sig", index=False)

print(f"Weggeschreven: {args.nieuw} ({len(tabel)} producten)")
print(tabel["variant"].value_counts().to_string())
print(f"Gebruikte gassen: {gassen}")