"""
Eenmalige controle: geeft stap 1 (inlezen.py) dezelfde basis als de notebooks?

Vergelijkt output/01_ingelezen.parquet met spend_2025_clean.parquet uit 03_cleaning,
per regel op bron_rij. Verwacht: 0 verschillen.

    python eenmalig/vergelijk_inlezen.py --oud "pad/naar/spend_2025_clean.parquet"
"""

import argparse

import pandas as pd

parser = argparse.ArgumentParser()
parser.add_argument("--nieuw", default="03_ink_etl_2/output/01_ingelezen.parquet")
parser.add_argument("--oud", required=True)
args = parser.parse_args()

CODES = ["Kost.soort", "Leveranciersnr", "UNSPSC", "Tegenrek."]
BEDRAG = "Wrd./versl.val."

nieuw = pd.read_parquet(args.nieuw)
oud = pd.read_parquet(args.oud, columns=["bron_rij", BEDRAG] + CODES)

print(f"Regels nieuw: {len(nieuw):,} | oud: {len(oud):,}")

vergelijk = nieuw.merge(oud, on="bron_rij", how="outer", suffixes=("", "_oud"), indicator=True)
print(f"Alleen in nieuw: {(vergelijk['_merge'] == 'left_only').sum()} | "
      f"alleen in oud: {(vergelijk['_merge'] == 'right_only').sum()}")

verschil_bedrag = (vergelijk[BEDRAG] - vergelijk[f"{BEDRAG}_oud"]).abs()
print(f"Regels met ander bedrag: {(verschil_bedrag > 0.005).sum()}")

# Oude codes stonden soms als getal; voor de vergelijking ook als tekst zonder '.0'
for kolom in CODES:
    oud_tekst = vergelijk[f"{kolom}_oud"].astype("string").str.replace(r"\.0$", "", regex=True)
    anders = vergelijk[kolom].fillna("") != oud_tekst.fillna("")
    print(f"{kolom:15} regels met andere code: {anders.sum()}")
    if anders.any():
        print(vergelijk.loc[anders, ["bron_rij", kolom, f"{kolom}_oud"]].head(5).to_string(index=False))

# Tekst die in Leveranciersnr stond in plaats van een nummer
if "leveranciersnr_tekst" in nieuw.columns:
    tekst = nieuw[nieuw["leveranciersnr_tekst"].notna()]
    print(f"\nLeveranciersnr met tekst: {len(tekst):,} regels, netto € {tekst[BEDRAG].sum():,.2f}")
    print(tekst.groupby("leveranciersnr_tekst")[BEDRAG].agg(regels="size", netto="sum")
          .sort_values("regels", ascending=False).head(15).round(2).to_string())