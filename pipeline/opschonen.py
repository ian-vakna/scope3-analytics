"""
Stap 2: het spendbestand opschonen.

Opschonen voegt kolommen toe. De oorspronkelijke kolommen blijven ongewijzigd staan,
zodat elke regel aansluit op het bronbestand.

Wat deze stap doet:
1. Bedragcorrecties uit correcties_bedrag.csv toepassen   → bedrag_gecorrigeerd, correctie_reden
2. Vlag: WL-regels met bedrag 0 (besluit B13)              → alleen_hoeveelheid
3. Vlag: storno-paren (plus en min die elkaar opheffen)    → storno_paar

Los te draaien (leest output/01_ingelezen.parquet, schrijft output/02_opgeschoond.parquet):
    python -m pipeline.opschonen --config config.json
"""

import argparse

import numpy as np
import pandas as pd

from pipeline.inlezen import lees_config, lees_koppeltabel, pad_uit_config

BEDRAG = "Wrd./versl.val."
BEDRAG_GECORRIGEERD = "bedrag_gecorrigeerd"


# ---------------------------------------------------------------------------
# 1. Bedragcorrecties
# ---------------------------------------------------------------------------

def pas_correcties_toe(df, correcties):
    """
    Zet per correctie het gecorrigeerde bedrag op precies één regel.
    Een correctie wordt herkend aan inkoopdocument, omschrijving, boekdatum en het oorspronkelijke bedrag.
    Vindt een correctie geen of meer dan één regel, dan stopt het script.
    """
    df[BEDRAG_GECORRIGEERD] = df[BEDRAG]
    df["correctie_reden"] = pd.Series(pd.NA, index=df.index, dtype="string")

    for c in correcties.itertuples():
        treffer = (
            df["Ink.doc."].eq(c.ink_doc).fillna(False)
            & df["Omschrijving"].eq(c.omschrijving).fillna(False)
            & (df["Boek.datum"] == pd.to_datetime(c.boek_datum, format="%Y-%m-%d"))
            & ((df[BEDRAG] - float(c.bedrag_origineel)).abs() < 0.01)
        )
        if treffer.sum() != 1:
            raise ValueError(f"Correctie '{c.omschrijving}' vindt {treffer.sum()} regels in plaats van 1")

        df.loc[treffer, BEDRAG_GECORRIGEERD] = float(c.bedrag_gecorrigeerd)
        df.loc[treffer, "correctie_reden"] = c.reden

    return df


def controleer_correcties(df, correcties):
    """Het totale effect in de data moet gelijk zijn aan het effect volgens de koppeltabel."""
    effect_data = df[BEDRAG_GECORRIGEERD].sum() - df[BEDRAG].sum()
    effect_tabel = (correcties["bedrag_gecorrigeerd"].astype(float)
                    - correcties["bedrag_origineel"].astype(float)).sum()

    if abs(effect_data - effect_tabel) > 0.01:
        raise ValueError(f"Effect correcties € {effect_data:,.2f}, verwacht € {effect_tabel:,.2f}")

    print(f"Correcties OK: {len(correcties)} toegepast, effect € {effect_data:,.2f}")


# ---------------------------------------------------------------------------
# 2. Vlag alleen_hoeveelheid (besluit B13)
# ---------------------------------------------------------------------------

def vlag_alleen_hoeveelheid(df):
    """
    WL-regels met bedrag 0 registreren alleen een hoeveelheid; de kosten staan al bij de ontvangst (WE).
    Bij rekenen op hoeveelheid tellen deze regels niet mee, anders telt de hoeveelheid dubbel.
    """
    df["alleen_hoeveelheid"] = (df["DocSrt"] == "WL") & (df[BEDRAG] == 0)
    return df


# ---------------------------------------------------------------------------
# 3. Vlag storno_paar
# ---------------------------------------------------------------------------

def vlag_storno_paren(df):
    """
    Een storno-paar is een plus- en een minregel met dezelfde leverancier, kostensoort en
    hetzelfde absolute bedrag. Per groep vormen we zoveel paren als het kleinste aantal
    plus- of minregels, in volgorde van boekdatum (en bron_rij bij gelijke datum).

    De vlag verandert geen bedragen. Hij wordt gebruikt om uitschieters en hotspots te
    beoordelen zonder regels die elkaar toch opheffen.
    """
    groep = ["Lev naam", "Kost.soort", "abs_bedrag"]

    hulp = df[["Lev naam", "Kost.soort", "Boek.datum", "bron_rij"]].copy()
    hulp["abs_bedrag"] = df[BEDRAG_GECORRIGEERD].abs().round(2)
    hulp["teken"] = np.sign(df[BEDRAG_GECORRIGEERD])

    # Aantal paren per groep = het kleinste van (aantal plusregels, aantal minregels)
    aantal_plus = hulp[hulp["teken"] > 0].groupby(groep).size()
    aantal_min = hulp[hulp["teken"] < 0].groupby(groep).size()
    paren = pd.concat([aantal_plus, aantal_min], axis=1).fillna(0).min(axis=1).rename("aantal_paren")

    # Nummer de plus- en minregels binnen een groep; vaste volgorde, zodat het herhaalbaar is
    hulp = hulp.sort_values(["Boek.datum", "bron_rij"], kind="stable")
    hulp["volgnr"] = hulp.groupby(groep + ["teken"]).cumcount()
    hulp = hulp.join(paren, on=groep).sort_index()

    df["storno_paar"] = (hulp["teken"] != 0) & (hulp["volgnr"] < hulp["aantal_paren"].fillna(0))
    return df


def controleer_storno_paren(df):
    """Gevlagde paren moeten samen op ± 0 uitkomen."""
    som = df.loc[df["storno_paar"], BEDRAG_GECORRIGEERD].sum()
    if abs(som) >= 1:
        raise ValueError(f"Storno-paren tellen op tot € {som:,.2f} in plaats van ± 0")

    print(f"Storno-paren OK: {df['storno_paar'].sum():,} regels gevlagd, som € {som:,.2f}")


# ---------------------------------------------------------------------------
# Hele stap
# ---------------------------------------------------------------------------

def schoon_op(df, config):
    """Voer stap 2 uit en controleer de uitkomst."""
    regels_voor = len(df)
    totaal_voor = df[BEDRAG].sum()

    correcties = lees_koppeltabel(config, "correcties_bedrag")
    df = pas_correcties_toe(df, correcties)
    controleer_correcties(df, correcties)

    df = vlag_alleen_hoeveelheid(df)
    print(f"Vlag alleen_hoeveelheid: {df['alleen_hoeveelheid'].sum():,} regels, "
          f"€ {df.loc[df['alleen_hoeveelheid'], BEDRAG].sum():,.2f}")

    df = vlag_storno_paren(df)
    controleer_storno_paren(df)

    # Opschonen mag geen regels toevoegen of weghalen, en het bronbedrag niet veranderen
    if len(df) != regels_voor or abs(df[BEDRAG].sum() - totaal_voor) > 0.01:
        raise ValueError("Opschonen heeft regels of het bronbedrag veranderd")

    return df


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Stap 2: spendbestand opschonen")
    parser.add_argument("--config", default="config.json")
    args = parser.parse_args()

    config = lees_config(args.config)
    output = pad_uit_config(config, "output")

    spend = pd.read_parquet(output / "01_ingelezen.parquet")
    spend = schoon_op(spend, config)

    spend.to_parquet(output / "02_opgeschoond.parquet", index=False)
    print(f"Weggeschreven: {output / '02_opgeschoond.parquet'}")