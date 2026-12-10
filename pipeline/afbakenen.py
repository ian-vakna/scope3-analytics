"""
Stap 3: afbakenen. Per regel vastleggen óf hij meetelt, in welke GHG-categorie en met welke methode.

Volgorde (de eerste bron met een label wint):
    1. uitzondering   uitzonderingen_regel.csv   (kostensoort + leveranciersnaam)
    2. regel-label    regel_labels.csv           (kostensoort + leveranciersnaam + omschrijving; LLM of handmatig)
    3. kostensoort    kostensoort_naar_categorie.csv  (elke kostensoort heeft een label)

De methode komt van dezelfde bron als de categorie:
    uitzondering → methode uit uitzonderingen_regel.csv
    regel-label  → standaardmethode per categorie uit categorie_naar_methode.csv
    kostensoort  → methode uit kostensoort_naar_categorie.csv

Nieuwe kolommen: ghg_categorie_def, methode_def, bron_categorie, spend_meetellen,
plus exiobase_nr_regel_label (gebruikt in stap 4, classificeren).

Los te draaien (leest output/02_opgeschoond.parquet, schrijft output/03_afgebakend.parquet):
    python -m pipeline.afbakenen --config config.json
"""

import argparse

import pandas as pd

from pipeline.inlezen import lees_config, lees_koppeltabel, pad_uit_config

BEDRAG = "Wrd./versl.val."


def normaliseer_tekst(kolom):
    """Hoofdletters, witruimte samengevoegd tot één spatie, geen spaties aan de randen. Leeg wordt ''."""
    return (kolom.fillna("").astype(str)
            .str.replace(r"\s+", " ", regex=True).str.strip().str.upper())


def controleer_unieke_sleutel(tabel, sleutel, naam):
    """Een koppeltabel mag elke sleutel maar één keer bevatten."""
    dubbel = tabel.duplicated(sleutel, keep=False)
    if dubbel.any():
        raise ValueError(f"{naam}: {dubbel.sum()} regels met een dubbele sleutel {sleutel}")


# ---------------------------------------------------------------------------
# De drie bronnen koppelen
# ---------------------------------------------------------------------------

def koppel_kostensoort(df, tabel):
    """Label per kostensoort. Elke regel moet een label krijgen."""
    controleer_unieke_sleutel(tabel, ["kost_soort"], "kostensoort_naar_categorie")

    labels = tabel[["kost_soort", "thema", "ghg_categorie", "methode", "bron_activiteitsdata",
                    "terugval_spend_based", "zekerheid_categorie", "heterogeen"]].rename(columns={
        "kost_soort": "Kost.soort",
        "ghg_categorie": "categorie_kostensoort",
        "methode": "methode_kostensoort",
    })
    df = df.merge(labels, on="Kost.soort", how="left", validate="many_to_one")

    zonder = df["categorie_kostensoort"].isna()
    if zonder.any():
        raise ValueError(f"Kostensoorten zonder label: {sorted(df.loc[zonder, 'Kost.soort'].dropna().unique())}")
    return df


def koppel_uitzonderingen(df, tabel):
    """Afwijkend label voor een deel van een kostensoort, geselecteerd op leveranciersnaam."""
    andere_kolom = tabel["selectie_kolom"] != "Lev naam"
    if andere_kolom.any():
        raise ValueError("uitzonderingen_regel: alleen selectie_kolom 'Lev naam' wordt ondersteund")

    tabel = tabel.assign(lev_sleutel=normaliseer_tekst(tabel["selectie_waarde"]))
    controleer_unieke_sleutel(tabel, ["kost_soort", "lev_sleutel"], "uitzonderingen_regel")

    labels = tabel[["kost_soort", "lev_sleutel", "ghg_categorie", "methode"]].rename(columns={
        "kost_soort": "Kost.soort",
        "ghg_categorie": "categorie_uitzondering",
        "methode": "methode_uitzondering",
    })
    df = df.merge(labels, on=["Kost.soort", "lev_sleutel"], how="left", validate="many_to_one")

    # Uitzonderingen die op geen enkele regel passen: waarschijnlijk een tikfout in de naam
    gevonden = set(df.loc[df["categorie_uitzondering"].notna(), "lev_sleutel"])
    niet_gevonden = tabel.loc[~tabel["lev_sleutel"].isin(gevonden), "selectie_waarde"]
    if len(niet_gevonden) > 0:
        print(f"Let op, uitzonderingen zonder treffer: {list(niet_gevonden)}")
    return df


def koppel_regel_labels(df, tabel):
    """Label per kostensoort + leverancier + omschrijving (LLM, beoordeeld of handmatig)."""
    sleutel = ["kost_soort", "lev_sleutel", "omschrijving_norm"]
    controleer_unieke_sleutel(tabel, sleutel, "regel_labels")

    labels = tabel[sleutel + ["ghg_categorie", "exiobase_nr_1", "methode_koppeling"]].rename(columns={
        "kost_soort": "Kost.soort",
        "ghg_categorie": "categorie_regel_label",
        "exiobase_nr_1": "exiobase_nr_regel_label",
        "methode_koppeling": "methode_koppeling_regel_label",
    })
    # Lege tekst in de tabel betekent 'geen Exiobase-nummer' (bijv. bij buiten scope)
    labels["exiobase_nr_regel_label"] = labels["exiobase_nr_regel_label"].replace("", pd.NA)

    return df.merge(labels, on=["Kost.soort", "lev_sleutel", "omschrijving_norm"],
                    how="left", validate="many_to_one")


# ---------------------------------------------------------------------------
# Definitieve categorie en methode
# ---------------------------------------------------------------------------

def bepaal_categorie_en_methode(df, categorie_naar_methode):
    """Kies per regel de eerste bron met een label, en neem de methode van diezelfde bron."""
    controleer_unieke_sleutel(categorie_naar_methode, ["ghg_categorie"], "categorie_naar_methode")
    standaardmethode = categorie_naar_methode.set_index("ghg_categorie")["methode"]

    heeft_uitzondering = df["categorie_uitzondering"].notna()
    heeft_regel_label = df["categorie_regel_label"].notna() & ~heeft_uitzondering

    # Standaard: het label van de kostensoort
    df["ghg_categorie_def"] = df["categorie_kostensoort"]
    df["methode_def"] = df["methode_kostensoort"]
    df["bron_categorie"] = "kostensoort"

    # Regel-label: categorie uit het label, methode uit categorie_naar_methode
    df.loc[heeft_regel_label, "ghg_categorie_def"] = df.loc[heeft_regel_label, "categorie_regel_label"]
    df.loc[heeft_regel_label, "methode_def"] = df.loc[heeft_regel_label, "categorie_regel_label"].map(standaardmethode)
    df.loc[heeft_regel_label, "bron_categorie"] = "regel-label"

    # Uitzondering gaat voor alles
    df.loc[heeft_uitzondering, "ghg_categorie_def"] = df.loc[heeft_uitzondering, "categorie_uitzondering"]
    df.loc[heeft_uitzondering, "methode_def"] = df.loc[heeft_uitzondering, "methode_uitzondering"]
    df.loc[heeft_uitzondering, "bron_categorie"] = "uitzondering"

    zonder_methode = df["methode_def"].isna()
    if zonder_methode.any():
        onbekend = sorted(df.loc[zonder_methode, "ghg_categorie_def"].unique())
        raise ValueError(f"Geen methode voor categorie(ën) {onbekend}: aanvullen in categorie_naar_methode.csv")

    # Alleen spend-based telt mee als spend; bij activity-based vervangt de activiteitsdata de spend (U4)
    df["spend_meetellen"] = df["methode_def"] == "spend-based"
    return df


# ---------------------------------------------------------------------------
# Hele stap
# ---------------------------------------------------------------------------

def baken_af(df, config):
    """Voer stap 3 uit en controleer de uitkomst."""
    regels_voor = len(df)
    totaal_voor = df[BEDRAG].sum()

    df["lev_sleutel"] = normaliseer_tekst(df["Lev naam"])
    df["omschrijving_norm"] = normaliseer_tekst(df["Omschrijving"])

    df = koppel_kostensoort(df, lees_koppeltabel(config, "kostensoort_naar_categorie"))
    df = koppel_uitzonderingen(df, lees_koppeltabel(config, "uitzonderingen_regel"))
    df = koppel_regel_labels(df, lees_koppeltabel(config, "regel_labels"))
    df = bepaal_categorie_en_methode(df, lees_koppeltabel(config, "categorie_naar_methode"))

    if len(df) != regels_voor or abs(df[BEDRAG].sum() - totaal_voor) > 0.01:
        raise ValueError("Afbakenen heeft regels of het bronbedrag veranderd")

    overzicht = df.pivot_table(index="ghg_categorie_def", columns="methode_def",
                               values="bedrag_gecorrigeerd", aggfunc="sum", margins=True)
    print("Bedrag (gecorrigeerd, € mln) per categorie en methode:")
    print((overzicht / 1_000_000).round(1).fillna("").to_string())
    print(f"\nBron van de categorie (regels): {df['bron_categorie'].value_counts().to_dict()}")
    return df


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Stap 3: afbakenen")
    parser.add_argument("--config", default="config.json")
    args = parser.parse_args()

    config = lees_config(args.config)
    output = pad_uit_config(config, "output")

    spend = pd.read_parquet(output / "02_opgeschoond.parquet")
    spend = baken_af(spend, config)

    spend.to_parquet(output / "03_afgebakend.parquet", index=False)
    print(f"Weggeschreven: {output / '03_afgebakend.parquet'}")