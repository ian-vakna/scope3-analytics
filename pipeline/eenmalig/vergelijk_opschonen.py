"""
Eenmalige controle: geeft stap 2 (opschonen.py) dezelfde uitkomst als 03_cleaning?

Vergelijkt output/02_opgeschoond.parquet met spend_2025_clean.parquet, per regel op bron_rij.

    python eenmalig/vergelijk_opschonen.py --oud "pad/naar/spend_2025_clean.parquet"
"""

import argparse

import pandas as pd

parser = argparse.ArgumentParser()
parser.add_argument("--nieuw", default="pipeline/output/02_opgeschoond.parquet")
parser.add_argument("--oud", required=True)
args = parser.parse_args()

KOLOMMEN = ["bedrag_gecorrigeerd", "correctie_reden", "alleen_hoeveelheid", "storno_paar"]

nieuw = pd.read_parquet(args.nieuw, columns=["bron_rij"] + KOLOMMEN)
oud = pd.read_parquet(args.oud, columns=["bron_rij"] + KOLOMMEN)
vergelijk = nieuw.merge(oud, on="bron_rij", suffixes=("", "_oud"), validate="one_to_one")

print(f"Regels: {len(vergelijk):,}")

# Bedrag
verschil = (vergelijk["bedrag_gecorrigeerd"] - vergelijk["bedrag_gecorrigeerd_oud"]).abs()
print(f"bedrag_gecorrigeerd    regels anders: {(verschil > 0.005).sum()}")
print(f"  totaal nieuw € {vergelijk['bedrag_gecorrigeerd'].sum():,.2f} | "
      f"oud € {vergelijk['bedrag_gecorrigeerd_oud'].sum():,.2f}")

# Correctiereden
anders = vergelijk["correctie_reden"].fillna("") != vergelijk["correctie_reden_oud"].astype("string").fillna("")
print(f"correctie_reden        regels anders: {anders.sum()}")

# Vlaggen
for vlag in ["alleen_hoeveelheid", "storno_paar"]:
    oud_vlag = vergelijk[f"{vlag}_oud"].fillna(False).astype(bool)
    anders = vergelijk[vlag] != oud_vlag
    print(f"{vlag:22} nieuw {vergelijk[vlag].sum():,} | oud {oud_vlag.sum():,} | regels anders: {anders.sum()}")

# Bij storno-paren kan de keuze tussen regels met hetzelfde bedrag en dezelfde datum verschillen.
# Het aantal per groep blijft dan gelijk; alleen wélke regel gevlagd is, verschilt.