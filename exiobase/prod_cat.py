"""
Schrijft alle productcategorieën uit EXIOBASE naar CSV, als hulpmiddel om je
inkoopdata te koppelen (mappen) aan EXIOBASE.

Uitvoer:
  exiobase_categorieen.csv  - alle producten, met hoeveel de NL-zorg ervan inkoopt
  exiobase_regio's.csv      - alle landen/regio's
  mapping_template.csv      - leeg sjabloon: jouw inkoopcategorie -> EXIOBASE-product

De CSV's gebruiken ';' als scheidingsteken, zodat ze in Nederlandse Excel
direct goed openen.

Gebruik:  python exiobase_categorieen.py
"""

import re
import pandas as pd
import pymrio

# ======================= INSTELLINGEN =======================
EXIOBASE_ZIP = r"IOT_2024_pxp.zip"
LAND = "NL"
KOPER_ZOEKWOORD = "Health"
# ============================================================


def main():
    print("EXIOBASE inladen (kan een paar minuten duren)...")
    exio = pymrio.parse_exiobase3(path=EXIOBASE_ZIP)

    producten = list(exio.get_sectors())
    print('PRODUCTEN:', producten)

    # Hoeveel koopt de Nederlandse zorg van elk product? (helpt bij prioriteren)
    zorg_kol = [c for c in exio.Z.columns
                if c[0] == LAND and KOPER_ZOEKWOORD.lower() in str(c[1]).lower()]
    inkoop = exio.Z[zorg_kol].sum(axis=1).groupby(level=1).sum() if zorg_kol else None

    rijen = []
    for nr, p in enumerate(producten, start=1):
        code = re.search(r"\(([^()]*)\)\s*$", p)       # bijv. "(25)" achter de naam
        rij = {
            "nr": nr,
            "exiobase_product": p,
            "code": code.group(1) if code else "",
        }
        if inkoop is not None:
            rij["inkoop_zorg_NL_MEUR"] = round(float(inkoop.get(p, 0)), 2)
        rijen.append(rij)

    df = pd.DataFrame(rijen)
    if inkoop is not None:
        totaal = df["inkoop_zorg_NL_MEUR"].sum()
        df["aandeel_zorginkoop_%"] = (100 * df["inkoop_zorg_NL_MEUR"] / totaal).round(2)

    df.to_csv("exiobase_categorieen.csv", sep=";", decimal=",",
              index=False, encoding="utf-8-sig")
    pd.DataFrame(columns=["inkoopcategorie", "exiobase_product", "opmerking"]).to_csv(
        "mapping_template.csv", sep=";", index=False, encoding="utf-8-sig")

    if zorg_kol:
        print("Inkoopvolume gebaseerd op:", [c[1] for c in zorg_kol])
        print("\nTop 15 producten die de NL-zorg inkoopt:")
        print(df.sort_values("inkoop_zorg_NL_MEUR", ascending=False)
                .head(15)[["exiobase_product", "inkoop_zorg_NL_MEUR",
                           "aandeel_zorginkoop_%"]].to_string(index=False))


if __name__ == "__main__":
    main()