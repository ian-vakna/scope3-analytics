"""
Draait de hele scope 3-pipeline voor één jaar.

    python run.py --config config.json

Stappen:
    1. inlezen         spendbestand ontsleutelen, kolommen en types opschonen, controle op aantal en totaal
    2. opschonen       bedragcorrecties, vlaggen alleen_hoeveelheid en storno_paar
    3. afbakenen       GHG-categorie en methode per regel
    4. classificeren   Exiobase-code per regel
    5. berekenen       spend-based uitstoot per regel, overzichten in resultaten_<jaar>.xlsx
    6. leveranciers    leveranciers samenvoegen, vlag netto_negatief (voor sturing, niet voor de rapportage)

Elke stap schrijft zijn uitkomst naar de outputmap (01_ingelezen.parquet … 06_leveranciers.parquet),
zodat je een stap los kunt nalopen of opnieuw draaien met: python -m pipeline.<stap> --config config.json

Stap 1 t/m 5 zijn nodig voor de rapportage: bij een fout stopt de run.
Stap 6 is voor sturing: bij een fout meldt de run dat, maar de uitkomst van stap 1 t/m 5 staat er al.
"""

import argparse
import sys
import time

from pipeline.afbakenen import baken_af
from pipeline.berekenen import bereken, schrijf_resultaten
from pipeline.classificeren import classificeer
from pipeline.inlezen import controleer_inlezen, lees_config, lees_spend, pad_uit_config
from pipeline.leveranciers import verwerk_leveranciers
from pipeline.opschonen import schoon_op


def kop(tekst):
    print(f"\n=== {tekst} " + "=" * (60 - len(tekst)))


def main():
    parser = argparse.ArgumentParser(description="Scope 3-pipeline: alle stappen")
    parser.add_argument("--config", default="pipeline/config.json")
    args = parser.parse_args()

    start = time.time()
    config = lees_config(args.config)
    output = pad_uit_config(config, "output")
    output.mkdir(parents=True, exist_ok=True)
    print(f"Config: {args.config} | jaar {config['jaar']} | output: {output}")

    kop("1. Inlezen")
    spend = lees_spend(config)
    controleer_inlezen(spend, config)
    spend.to_parquet(output / "01_ingelezen.parquet", index=False)

    kop("2. Opschonen")
    spend = schoon_op(spend, config)
    spend.to_parquet(output / "02_opgeschoond.parquet", index=False)

    kop("3. Afbakenen")
    spend = baken_af(spend, config)
    spend.to_parquet(output / "03_afgebakend.parquet", index=False)

    kop("4. Classificeren")
    spend = classificeer(spend, config)
    spend.to_parquet(output / "04_geclassificeerd.parquet", index=False)

    kop("5. Berekenen")
    spend, overzichten = bereken(spend, config)
    spend.to_parquet(output / "05_berekend.parquet", index=False)
    schrijf_resultaten(overzichten, config)

    kop("6. Leveranciers")
    try:
        spend, master = verwerk_leveranciers(spend, config)
        master.to_csv(output / "leverancier_master.csv", index=False, **config["csv"])
        spend.to_parquet(output / "06_leveranciers.parquet", index=False)
    except Exception as fout:
        print(f"FOUT in stap 6: {fout}")
        print("De uitkomst van stap 1 t/m 5 (05_berekend.parquet, resultaten_<jaar>.xlsx) is wel weggeschreven.")
        sys.exit(1)

    kop("Klaar")
    print(f"Alle stappen OK in {time.time() - start:.0f} seconden. Uitkomst in {output}")


if __name__ == "__main__":
    main()