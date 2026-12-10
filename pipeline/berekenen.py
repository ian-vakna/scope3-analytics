"""
Stap 5: berekenen. Spend-based uitstoot per regel: bedrag x emissiefactor van de Exiobase-code.

Per regel:
    bedrag_exiobase = bedrag_gecorrigeerd / (1 + btw) / prijsfactor
    kg_co2e         = bedrag_exiobase x ef_kg_co2e_per_eur

    prijsfactor = CPI(jaar van de spend) / CPI(prijsjaar van EXIOBASE)
    Exiobase rekent in euro's van zijn eigen jaar; zonder deze correctie overschat je de uitstoot.

Alleen regels met spend_meetellen (methode spend-based) worden berekend. De overige krijgen een status:
    spend-based          berekend
    apart berekenen      activity-based (energie, afval, WPM): uitstoot komt uit activiteitsdata
    uitgesloten          buiten scope 3
    geen code            spend-based, maar zonder Exiobase-code (telt niet mee; zie dekking)

Uitvoer: kolommen status_berekening, bedrag_exiobase, ef_kg_co2e_per_eur, kg_co2e,
plus output/resultaten_<jaar>.xlsx met overzichten per categorie, per Exiobase-product en per bron.

Los te draaien (leest output/04_geclassificeerd.parquet, schrijft output/05_berekend.parquet):
    python -m pipeline.berekenen --config pipeline/config.json
"""

import argparse

import pandas as pd

from pipeline.inlezen import lees_config, lees_koppeltabel, pad_uit_config

BEDRAG = "bedrag_gecorrigeerd"


# ---------------------------------------------------------------------------
# Factoren en prijscorrectie
# ---------------------------------------------------------------------------

def lees_emissiefactoren(config):
    """Emissiefactor per Exiobase-code (kg CO2e per euro, prijsniveau van het EXIOBASE-jaar)."""
    tabel = lees_koppeltabel(config, "emissiefactoren")
    tabel["ef_kg_co2e_per_eur"] = pd.to_numeric(tabel["ef_kg_co2e_per_eur"])
    if tabel["exiobase_code"].duplicated().any():
        raise ValueError("emissiefactoren: een Exiobase-code komt dubbel voor")
    return tabel.set_index("exiobase_code")


def bepaal_prijsfactor(config):
    """Prijsniveau van het spendjaar ten opzichte van het EXIOBASE-jaar (CBS-CPI)."""
    index = lees_koppeltabel(config, "prijsindex").set_index("jaar")["cpi_2015_100"].astype(float)
    spendjaar = str(config["jaar"])
    exiobase_jaar = str(config["berekening"]["exiobase_prijsjaar"])

    ontbreekt = [j for j in (spendjaar, exiobase_jaar) if j not in index.index]
    if ontbreekt:
        raise ValueError(f"prijsindex_cbs.csv mist het jaar {ontbreekt}")

    prijsfactor = index[spendjaar] / index[exiobase_jaar]
    print(f"Prijsfactor {spendjaar}/{exiobase_jaar}: {prijsfactor:.4f}")
    return prijsfactor


# ---------------------------------------------------------------------------
# Berekening per regel
# ---------------------------------------------------------------------------

def bepaal_status(df, config):
    """Waarom een regel wel of niet spend-based wordt berekend."""
    status = pd.Series("spend-based", index=df.index)
    status[df["methode_def"] == "activity-based"] = "apart berekenen"
    status[df["methode_def"] == "uitsluiten"] = "uitgesloten"
    status[df["spend_meetellen"] & df["exiobase_code_def"].isna()] = "geen code"
    return status


def bereken_uitstoot(df, factoren, prijsfactor, config):
    """Uitstoot per regel; alleen voor status 'spend-based'."""
    btw = config["berekening"]["btw_in_bedrag"]
    df["status_berekening"] = bepaal_status(df, config)
    rekenen = df["status_berekening"] == "spend-based"

    # Elke gebruikte code moet een factor hebben
    zonder_factor = set(df.loc[rekenen, "exiobase_code_def"]) - set(factoren.index)
    if zonder_factor:
        raise ValueError(f"Exiobase-codes zonder emissiefactor: {sorted(zonder_factor)}")

    df["bedrag_exiobase"] = (df[BEDRAG] / (1 + btw) / prijsfactor).where(rekenen)
    df["ef_kg_co2e_per_eur"] = df["exiobase_code_def"].map(factoren["ef_kg_co2e_per_eur"]).where(rekenen)
    df["kg_co2e"] = (df["bedrag_exiobase"] * df["ef_kg_co2e_per_eur"]).fillna(0.0)
    return df


# ---------------------------------------------------------------------------
# Overzichten
# ---------------------------------------------------------------------------

def overzicht(df, groep):
    """Bedrag (gecorrigeerd) en uitstoot per groep, met aandeel in de uitstoot."""
    tabel = (df.groupby(groep, dropna=False)
               .agg(regels=(BEDRAG, "size"), bedrag_eur=(BEDRAG, "sum"), t_co2e=("kg_co2e", "sum")))
    tabel["t_co2e"] = tabel["t_co2e"] / 1000
    tabel["aandeel_uitstoot_%"] = tabel["t_co2e"] / tabel["t_co2e"].sum() * 100
    return tabel.sort_values("t_co2e", ascending=False)


def maak_overzichten(df, factoren):
    berekend = df[df["status_berekening"] == "spend-based"]
    per_product = overzicht(berekend, ["exiobase_code_def"])
    per_product.insert(0, "exiobase_product", per_product.index.map(factoren["exiobase_product"]))
    per_product.insert(1, "ef_kg_co2e_per_eur", per_product.index.map(factoren["ef_kg_co2e_per_eur"]))

    return {
        "Per_status": overzicht(df, ["status_berekening"]),
        "Per_categorie": overzicht(berekend, ["ghg_categorie_def"]),
        "Per_product": per_product,
        "Per_categorie_product": overzicht(berekend, ["ghg_categorie_def", "exiobase_code_def"]),
        "Per_bron_exiobase": overzicht(berekend, ["bron_exiobase"]),
    }


def print_samenvatting(overzichten):
    print("\nPer status:")
    print(overzichten["Per_status"].round(1).to_string())
    print("\nSpend-based uitstoot per GHG-categorie:")
    print(overzichten["Per_categorie"].round(1).to_string())
    print("\nTop 10 Exiobase-producten:")
    print(overzichten["Per_product"].head(10).round(2).to_string())


# ---------------------------------------------------------------------------
# Hele stap
# ---------------------------------------------------------------------------

def bereken(df, config):
    """Voer stap 5 uit. Geeft de data en de overzichten terug."""
    regels_voor = len(df)

    factoren = lees_emissiefactoren(config)
    prijsfactor = bepaal_prijsfactor(config)
    df = bereken_uitstoot(df, factoren, prijsfactor, config)

    if len(df) != regels_voor:
        raise ValueError("Berekenen heeft het aantal regels veranderd")

    geen_code = df["status_berekening"] == "geen code"
    if geen_code.any():
        print(f"Let op: {geen_code.sum():,} spend-based regels zonder Exiobase-code, "
              f"€ {df.loc[geen_code, BEDRAG].sum():,.0f}; niet berekend")

    overzichten = maak_overzichten(df, factoren)
    print_samenvatting(overzichten)
    return df, overzichten


def schrijf_resultaten(overzichten, config):
    """Overzichten naar één Excelbestand, plus de gebruikte instellingen."""
    pad = pad_uit_config(config, "output") / f"resultaten_{config['jaar']}.xlsx"
    instellingen = pd.DataFrame({
        "instelling": ["jaar", "exiobase_prijsjaar", "btw_in_bedrag", "emissiefactoren", "prijsindex"],
        "waarde": [config["jaar"], config["berekening"]["exiobase_prijsjaar"],
                   config["berekening"]["btw_in_bedrag"],
                   config["koppeltabellen"]["emissiefactoren"], config["koppeltabellen"]["prijsindex"]],
    })
    with pd.ExcelWriter(pad) as excel:
        for naam, tabel in overzichten.items():
            tabel.to_excel(excel, sheet_name=naam)
        instellingen.to_excel(excel, sheet_name="Instellingen", index=False)
    print(f"Weggeschreven: {pad}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Stap 5: uitstoot berekenen")
    parser.add_argument("--config", default="config.json")
    args = parser.parse_args()

    config = lees_config(args.config)
    output = pad_uit_config(config, "output")

    spend = pd.read_parquet(output / "04_geclassificeerd.parquet")
    spend, overzichten = bereken(spend, config)

    spend.to_parquet(output / "05_berekend.parquet", index=False)
    schrijf_resultaten(overzichten, config)