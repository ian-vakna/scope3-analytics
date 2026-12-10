"""
Stap 5: leveranciers samenvoegen en netto-negatieve combinaties vlaggen.

Wat deze stap doet:
1. Eén groep per bedrijf (leverancier_master): leveranciersnummers met hetzelfde geldige
   btw-nummer horen bij elkaar; zonder bruikbaar btw-nummer groeperen we op genormaliseerde naam.
   Handmatige keuzes staan in leverancier_master_uitzonderingen.csv:
       negeer_btw  dit btw-nummer niet gebruiken (bijv. een concern- of plaatsvervangend nummer)
       apart       dit leveranciersnummer niet via btw groeperen
       koppel      dit leveranciersnummer aan een opgegeven groep (doel = master_sleutel) koppelen
   → kolommen master_sleutel en master_naam; de lijst gaat ook naar output/leverancier_master.csv
2. Vlag netto_negatief: leverancier × kostensoort met een negatief netto bedrag (besluit C3.6).

Geen invloed op totalen of categorieën; nodig voor hotspots en de leveranciersuitvraag.

Los te draaien (leest output/04_geclassificeerd.parquet, schrijft output/05_leveranciers.parquet):
    python -m pipeline.leveranciers --config config.json
"""

import argparse

import pandas as pd

from pipeline.afbakenen import normaliseer_tekst
from pipeline.inlezen import lees_config, lees_koppeltabel, pad_uit_config

BEDRAG = "bedrag_gecorrigeerd"
RECHTSVORMEN = r"\b(B\.?V\.?|N\.?V\.?|V\.?O\.?F\.?|GMBH|LTD|LLC|S\.?A\.?|AG|INC|CO)\b"
SOORTEN_UITZONDERING = {"negeer_btw", "apart", "koppel"}


# ---------------------------------------------------------------------------
# 1. Leverancier_master
# ---------------------------------------------------------------------------

def maak_leverancierslijst(df):
    """Eén regel per leveranciersnummer, met naam, btw-nummer en bedrag."""
    lev = (df[df["Leveranciersnr"].notna()]
           .groupby("Leveranciersnr")
           .agg(naam=("Lev naam", "first"), btw=("BTW ID nr", "first"), bedrag=(BEDRAG, "sum"))
           .reset_index())

    # Btw-nummer: hoofdletters, zonder spaties, punten en streepjes; geldig = 2 letters + 8 tot 12 tekens
    lev["btw_norm"] = lev["btw"].astype("string").str.upper().str.replace(r"[\s\.\-]", "", regex=True)
    lev["btw_geldig"] = lev["btw_norm"].str.fullmatch(r"[A-Z]{2}[0-9A-Z]{8,12}").fillna(False).astype(bool)

    # Naam zonder rechtsvorm (B.V., GmbH, ...) en zonder leestekens
    lev["naam_norm"] = (normaliseer_tekst(lev["naam"])
                        .str.replace(RECHTSVORMEN, "", regex=True)
                        .str.replace(r"[^\w\s]", " ", regex=True)
                        .str.replace(r"\s+", " ", regex=True).str.strip())
    return lev


def bepaal_master_sleutel(lev, uitzonderingen):
    """Groepssleutel: 'BTW:<nummer>' als het btw-nummer bruikbaar is, anders 'NAAM:<naam>'."""
    onbekend = set(uitzonderingen["soort"]) - SOORTEN_UITZONDERING
    if onbekend:
        raise ValueError(f"leverancier_master_uitzonderingen: onbekende soort {onbekend}")

    def waarden(soort):
        return set(uitzonderingen.loc[uitzonderingen["soort"] == soort, "waarde"].str.strip())

    koppel = (uitzonderingen[uitzonderingen["soort"] == "koppel"]
              .assign(waarde=lambda t: t["waarde"].str.strip())
              .set_index("waarde")["doel"])

    btw_bruikbaar = (lev["btw_geldig"]
                     & ~lev["btw_norm"].isin(waarden("negeer_btw"))
                     & ~lev["Leveranciersnr"].isin(waarden("apart")))
    lev["master_sleutel"] = ("BTW:" + lev["btw_norm"]).where(btw_bruikbaar, "NAAM:" + lev["naam_norm"])

    # Handmatige koppelingen gaan voor
    handmatig = lev["Leveranciersnr"].isin(koppel.index)
    lev.loc[handmatig, "master_sleutel"] = lev.loc[handmatig, "Leveranciersnr"].map(koppel)
    return lev


def bepaal_master_naam(lev):
    """Naam van de groep: de naam van het leveranciersnummer met het hoogste bedrag."""
    hoofdnaam = (lev.sort_values("bedrag", ascending=False)
                    .drop_duplicates("master_sleutel")
                    .set_index("master_sleutel")["naam"])
    lev["master_naam"] = lev["master_sleutel"].map(hoofdnaam)
    return lev


def koppel_master(df, lev, config):
    """Master_sleutel en master_naam aan elke regel; regels zonder leveranciersnummer worden 'onbekend'."""
    df = df.merge(lev[["Leveranciersnr", "master_sleutel", "master_naam"]],
                  on="Leveranciersnr", how="left", validate="many_to_one")

    onbekend = df["master_sleutel"].isna()
    df["master_sleutel"] = df["master_sleutel"].fillna("ONBEKEND")
    df["master_naam"] = df["master_naam"].fillna("Onbekend (geen leveranciersnummer)")

    # Controle (M10): op regels zonder leverancier mag weinig bedrag staan
    bedrag_onbekend = df.loc[onbekend, BEDRAG].abs().sum()
    grens = config["controle_leveranciers"]["max_bedrag_zonder_leverancier"]
    if bedrag_onbekend > grens:
        raise ValueError(f"€ {bedrag_onbekend:,.0f} (absoluut) zonder leveranciersnummer, grens is € {grens:,.0f}")

    print(f"Leveranciers OK: {len(lev):,} leveranciersnummers → {lev['master_sleutel'].nunique():,} groepen; "
          f"zonder leverancier {onbekend.sum():,} regels, € {bedrag_onbekend:,.0f} absoluut")
    return df


# ---------------------------------------------------------------------------
# 2. Vlag netto_negatief (besluit C3.6)
# ---------------------------------------------------------------------------

def vlag_netto_negatief(df):
    """
    Leverancier × kostensoort met een negatief netto bedrag. Spend-based geeft daar een
    negatieve uitstoot, wat de hotspots vertekent. De vlag verandert geen bedragen.
    """
    netto = df.groupby(["Lev naam", "Kost.soort"])[BEDRAG].transform("sum")
    df["netto_negatief"] = (netto < 0).fillna(False)

    combinaties = df[df["netto_negatief"]].groupby(["Lev naam", "Kost.soort"])[BEDRAG].sum()
    print(f"Vlag netto_negatief: {len(combinaties)} combinaties, {df['netto_negatief'].sum():,} regels, "
          f"samen € {combinaties.sum():,.0f}")
    return df


# ---------------------------------------------------------------------------
# Hele stap
# ---------------------------------------------------------------------------

def verwerk_leveranciers(df, config):
    """Voer stap 5 uit. Geeft de data en de leverancierslijst terug."""
    regels_voor = len(df)

    uitzonderingen = lees_koppeltabel(config, "leverancier_master_uitzonderingen")
    lev = maak_leverancierslijst(df)
    lev = bepaal_master_sleutel(lev, uitzonderingen)
    lev = bepaal_master_naam(lev)

    df = koppel_master(df, lev, config)
    df = vlag_netto_negatief(df)

    if len(df) != regels_voor:
        raise ValueError("Leveranciers koppelen heeft het aantal regels veranderd")

    master = lev[["Leveranciersnr", "naam", "btw_norm", "master_sleutel", "master_naam"]]
    return df, master


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Stap 5: leveranciers samenvoegen")
    parser.add_argument("--config", default="config.json")
    args = parser.parse_args()

    config = lees_config(args.config)
    output = pad_uit_config(config, "output")

    spend = pd.read_parquet(output / "04_geclassificeerd.parquet")
    spend, master = verwerk_leveranciers(spend, config)

    master.to_csv(output / "leverancier_master.csv", index=False, **config["csv"])
    spend.to_parquet(output / "05_leveranciers.parquet", index=False)
    print(f"Weggeschreven: {output / '05_leveranciers.parquet'} en leverancier_master.csv")