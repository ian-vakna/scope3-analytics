"""
Eenmalige controle: geeft stap 5 (leveranciers.py) dezelfde groepen en vlag als 03_cleaning?

Vergelijkt per regel master_naam en netto_negatief. Verwacht: 0 verschillen.
De master_sleutel zelf kan anders zijn bij leveranciers zonder naam ('NAAM:' in plaats van 'NAAM:NAN').

    python eenmalig/vergelijk_leveranciers.py --oud "pad/naar/spend_2025_clean.parquet"
"""

import argparse

import pandas as pd

parser = argparse.ArgumentParser()
parser.add_argument("--nieuw", default="output/05_leveranciers.parquet")
parser.add_argument("--oud", required=True)
args = parser.parse_args()

KOLOMMEN = ["bron_rij", "master_naam", "netto_negatief"]
nieuw = pd.read_parquet(args.nieuw, columns=KOLOMMEN + ["bedrag_gecorrigeerd", "Lev naam"])
oud = pd.read_parquet(args.oud, columns=KOLOMMEN)
v = nieuw.merge(oud, on="bron_rij", suffixes=("", "_oud"), validate="one_to_one")
print(f"Regels: {len(v):,}")

anders = v["master_naam"].fillna("") != v["master_naam_oud"].astype("string").fillna("")
print(f"master_naam    regels anders: {anders.sum():,}, € {v.loc[anders, 'bedrag_gecorrigeerd'].abs().sum():,.0f} absoluut")
if anders.any():
    print(v[anders].groupby(["Lev naam", "master_naam", "master_naam_oud"], dropna=False)
          .size().sort_values(ascending=False).head(10).to_string())

oud_vlag = v["netto_negatief_oud"].fillna(False).astype(bool)
anders = v["netto_negatief"] != oud_vlag
print(f"netto_negatief nieuw {v['netto_negatief'].sum():,} | oud {oud_vlag.sum():,} | regels anders: {anders.sum():,}")