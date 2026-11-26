import pandas as pd

PLACEHOLDERS = {"", "0", "-", "--", ".", "nan", "none", "null", "na", "n/a",
                "nvt", "n.v.t.", "onbekend", "unknown", "geen", "x", "xx", "xxx"}


def maak_artikel_sleutel(df: pd.DataFrame, placeholders: set[str] = PLACEHOLDERS) -> pd.DataFrame:
    """Voegt genormaliseerde kolommen en de artikel_sleutel toe aan een kopie van df.

    Sleutel: 'ART|artikelnummer|leverancier'. Is het artikelnummer leeg of een placeholder,
    dan 'OMS|omschrijving (kleine letters)|leverancier'.
    De ruwe kolommen blijven ongewijzigd.
    """
    df = df.copy()

    df["artikelnummer_norm"] = (df["artikelnummer"].astype("string").str.strip()
                                .str.replace(r"^(\d+)\.0+$", r"\1", regex=True))
    df["leverancier_norm"] = df["leverancier"].astype("string").str.strip().str.upper()
    df["omschrijving_norm"] = (df["omschrijving"].astype("string").str.strip()
                               .str.replace(r"\s+", " ", regex=True))

    df["artikelnummer_placeholder"] = (df["artikelnummer_norm"].isna()
                                       | df["artikelnummer_norm"].str.lower().isin(placeholders))

    df["artikel_sleutel"] = ("ART|" + df["artikelnummer_norm"].fillna("")
                             + "|" + df["leverancier_norm"].fillna(""))
    df.loc[df["artikelnummer_placeholder"], "artikel_sleutel"] = (
        "OMS|" + df["omschrijving_norm"].str.lower().fillna("")
        + "|" + df["leverancier_norm"].fillna(""))

    return df


def maak_artikelen(df: pd.DataFrame) -> pd.DataFrame:
    """Eén regel per artikel_sleutel, met aantallen. df moet al een artikel_sleutel hebben
    (zie maak_artikel_sleutel)."""
    g = df.groupby("artikel_sleutel")

    artikelen = g[["artikelnummer_norm", "leverancier_norm", "omschrijving_norm"]].first()
    artikelen["aantal_regels"] = g.size()
    artikelen["aantal_other"] = g["categorie"].agg(lambda s: (s == "Other").sum())
    artikelen["artikelnummer_placeholder"] = g["artikelnummer_placeholder"].first()
    artikelen["n_omschrijvingen"] = g["omschrijving_norm"].nunique()
    artikelen["n_categorieen"] = g["categorie"].nunique()

    return artikelen.reset_index().rename(columns={
        "artikelnummer_norm": "artikelnummer",
        "leverancier_norm": "leverancier",
        "omschrijving_norm": "omschrijving",
    })