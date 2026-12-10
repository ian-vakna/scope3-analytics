"""
Eenmalige controle: wat verandert er in de Exiobase-code ten opzichte van 04_classificatie?

Verschillen zijn verwacht, door twee bewuste wijzigingen:
- nieuwe volgorde: regel-labels gaan vóór UNSPSC en kostensoort (besluit 10-12)
- UNSPSC valt nu door naar class/family/segment als een commodity geen code heeft (H1)

Het script laat zien hoeveel bedrag er van bron en van code wisselt.

    python eenmalig/vergelijk_classificeren.py --oud "pad/naar/04_classificatie/output/spend_2025_geclassificeerd.parquet"
"""

import argparse

import pandas as pd

parser = argparse.ArgumentParser()
parser.add_argument("--nieuw", default="output/04_geclassificeerd.parquet")
parser.add_argument("--oud", required=True)
args = parser.parse_args()

UITGESLOTEN = ["buiten scope", "scope 1/2", "scope 1/2 + cat. 3"]

nieuw = pd.read_parquet(args.nieuw, columns=["bron_rij", "bedrag_gecorrigeerd", "ghg_categorie_def",
                                              "exiobase_code_def", "bron_exiobase"])
oud = pd.read_parquet(args.oud, columns=["bron_rij", "exiobase_code_def", "bron_exiobase"])
v = nieuw.merge(oud, on="bron_rij", suffixes=("", "_oud"), validate="one_to_one")
v = v[~v["ghg_categorie_def"].isin(UITGESLOTEN)]
v["bedrag_abs"] = v["bedrag_gecorrigeerd"].abs()
totaal = v["bedrag_abs"].sum()
print(f"Regels binnen scope 3: {len(v):,}, absoluut bedrag € {totaal:,.0f}")

code_oud = v["exiobase_code_def_oud"].astype("string").str.replace(r"\.0$", "", regex=True)
anders = v["exiobase_code_def"].fillna("geen") != code_oud.fillna("geen")
print(f"\nAndere Exiobase-code: {anders.sum():,} regels, "
      f"€ {v.loc[anders, 'bedrag_abs'].sum():,.0f} ({v.loc[anders, 'bedrag_abs'].sum() / totaal:.1%})")

# Van welke bron naar welke bron
print("\nBron oud → nieuw, alleen regels met een andere code (€ abs):")
overgang = (v[anders].assign(oud=v["bron_exiobase_oud"].fillna("geen code"),
                             nieuw=v["bron_exiobase"].fillna("geen code"))
            .groupby(["oud", "nieuw"])["bedrag_abs"].agg(regels="size", bedrag="sum")
            .sort_values("bedrag", ascending=False))
print(overgang.round(0).to_string())

# Grootste verschuivingen per code
print("\nGrootste verschuivingen per Exiobase-code (€ abs, nieuw − oud):")
per_code_nieuw = v.groupby(v["exiobase_code_def"].fillna("geen"))["bedrag_abs"].sum()
per_code_oud = v.groupby(code_oud.fillna("geen"))["bedrag_abs"].sum()
verschil = per_code_nieuw.sub(per_code_oud, fill_value=0)
print(verschil.reindex(verschil.abs().sort_values(ascending=False).index).head(10).round(0).to_string())