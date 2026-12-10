"""
Eenmalige controle: geeft stap 3 (afbakenen.py) dezelfde categorie als 02_afbakenen?

Verwacht:
- ghg_categorie_def: 0 verschillen (zelfde labels, zelfde volgorde)
- spend_meetellen: verschillen zijn bedoeld (bevinding H3). Regels met een regel-label
  volgen nu de methode van hun eigen categorie in plaats van die van de kostensoort.

    python eenmalig/vergelijk_afbakenen.py --oud "pad/naar/spend_2025_clean.parquet"
"""

import argparse

import pandas as pd

parser = argparse.ArgumentParser()
parser.add_argument("--nieuw", default="pipeline/output/03_afgebakend.parquet")
parser.add_argument("--oud", required=True)
args = parser.parse_args()

nieuw = pd.read_parquet(args.nieuw, columns=["bron_rij", "bedrag_gecorrigeerd", "ghg_categorie_def",
                                              "methode_def", "bron_categorie", "spend_meetellen"])
oud = pd.read_parquet(args.oud, columns=["bron_rij", "ghg_categorie_def", "spend_meetellen"])
v = nieuw.merge(oud, on="bron_rij", suffixes=("", "_oud"), validate="one_to_one")
print(f"Regels: {len(v):,}")

# 1. Categorie
cat_oud = v["ghg_categorie_def_oud"].astype("string").str.replace(r"\.0$", "", regex=True)
anders = v["ghg_categorie_def"] != cat_oud
print(f"\nghg_categorie_def: {anders.sum()} regels anders")
if anders.any():
    print(v[anders].groupby(["ghg_categorie_def_oud", "ghg_categorie_def", "bron_categorie"])
          ["bedrag_gecorrigeerd"].agg(regels="size", bedrag="sum").round(0).to_string())

# 2. Spend meetellen (verschil is bedoeld, H3)
meetellen_oud = v["spend_meetellen_oud"].fillna(False).astype(bool)
anders = v["spend_meetellen"] != meetellen_oud
print(f"\nspend_meetellen: {anders.sum()} regels anders, € {v.loc[anders, 'bedrag_gecorrigeerd'].sum():,.0f}")
if anders.any():
    print(v[anders].groupby(["ghg_categorie_def", "methode_def", "bron_categorie", "spend_meetellen"])
          ["bedrag_gecorrigeerd"].agg(regels="size", bedrag="sum").round(0).to_string())