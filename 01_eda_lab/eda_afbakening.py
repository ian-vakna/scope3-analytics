"""
01_eda – Stap 2: analyses voor de afbakening (A4 productscope, A6 GHG-categorie).

Deze analyses beschrijven alleen. Ze tellen regels en tonen omschrijvingen en prijzen,
maar berekenen bewust géén spend: de spendformule wordt pas in stap 4 gekozen.
"""

from __future__ import annotations

import pandas as pd

# Pas kolomnamen hier aan als ze anders heten.
KOL = {
    "categorie": "categorie",
    "is_included": "is_included",
    "type_verpakking": "type_verpakking",
    "omschrijving": "omschrijving",
    "artikelnummer": "artikelnummer",
    "leverancier": "leverancier",
    "prijs_per_verpakking": "prijs_per_verpakking",
}

SEED = 42  # vaste seed: dezelfde steekproef bij elke run (herhaalbaar)


def _schoon_tekst(s: pd.Series) -> pd.Series:
    """Spaties aan de rand weg (omschrijvingen zijn aangevuld tot 50 tekens)."""
    return s.astype("string").str.strip()


def _schoon_artikelnummer(s: pd.Series) -> pd.Series:
    """Gemengde typen gelijktrekken: 20024908 / '20024908' / 20024908.0 -> '20024908'."""
    return s.astype("string").str.strip().str.replace(r"^(\d+)\.0+$", r"\1", regex=True)


# ---------------------------------------------------------------------------
# 1. categorie × is_included
# ---------------------------------------------------------------------------
def verdeling_categorie_included(df: pd.DataFrame) -> pd.DataFrame:
    """
    Aantal regels per categorie, gesplitst naar is_included.
    Laat zien welke categorieën (deels) buiten de afbakening van de dataleverancier vallen.
    """
    cat, inc = KOL["categorie"], KOL["is_included"]
    tabel = pd.crosstab(df[cat], df[inc], margins=True, margins_name="Totaal")
    tabel.columns = [f"is_included={c}" if c != "Totaal" else c for c in tabel.columns]
    tabel["pct_van_alle_regels"] = tabel["Totaal"] / len(df) * 100
    if "is_included=True" in tabel.columns:
        tabel["pct_included_binnen_categorie"] = tabel["is_included=True"] / tabel["Totaal"] * 100
    # Categorieën met een mix van True/False zijn interessant: waarom deels uitgesloten?
    if {"is_included=True", "is_included=False"} <= set(tabel.columns):
        tabel["gemengd"] = (tabel["is_included=True"] > 0) & (tabel["is_included=False"] > 0)
    return tabel.sort_values("Totaal", ascending=False).round(2)


# ---------------------------------------------------------------------------
# 2. type_verpakking × categorie
# ---------------------------------------------------------------------------
def verdeling_type_verpakking(df: pd.DataFrame, top_categorieen: int | None = 20) -> pd.DataFrame:
    """
    Aantal regels per type besteleenheid (STU, DOO, KIT, …) per categorie.
    top_categorieen: alleen de N grootste categorieën (op aantal regels) tonen; None = alle.
    """
    cat, typ = KOL["categorie"], KOL["type_verpakking"]
    data = df
    if top_categorieen:
        grootste = df[cat].value_counts().head(top_categorieen).index
        data = df[df[cat].isin(grootste)]
    tabel = pd.crosstab(data[cat], data[typ], margins=True, margins_name="Totaal")
    kolommen = tabel.drop(columns="Totaal").sum().sort_values(ascending=False).index.tolist()
    return tabel[kolommen + ["Totaal"]].sort_values("Totaal", ascending=False)


# ---------------------------------------------------------------------------
# 3. Steekproef omschrijvingen in Other
# ---------------------------------------------------------------------------
def steekproef_other(df: pd.DataFrame, n: int = 100, categorie: str = "Other",
                     uniek: bool = True, seed: int = SEED) -> pd.DataFrame:
    """
    Willekeurige steekproef van omschrijvingen in een categorie (standaard 'Other').

    uniek=True: steekproef uit unieke combinaties van omschrijving + leverancier,
    zodat veelvoorkomende artikelen de steekproef niet domineren.
    Met een kolom 'soort_product' om handmatig in te vullen (bijv. apparatuur,
    reagens/kit, disposable, dienst, overig).
    """
    cat, oms, lev, art, typ = (KOL["categorie"], KOL["omschrijving"], KOL["leverancier"],
                               KOL["artikelnummer"], KOL["type_verpakking"])
    sel = df.loc[df[cat] == categorie, [oms, lev, art, typ]].copy()
    sel[oms] = _schoon_tekst(sel[oms])
    sel[lev] = _schoon_tekst(sel[lev])
    sel[art] = _schoon_artikelnummer(sel[art])

    if uniek:
        sel = (sel.groupby([oms, lev], dropna=False)
                  .agg(artikelnummer=(art, "first"), type_verpakking=(typ, "first"),
                       aantal_regels=(typ, "size"))
                  .reset_index())
    n = min(n, len(sel))
    steekproef = sel.sample(n=n, random_state=seed).reset_index(drop=True)
    steekproef["soort_product"] = ""   # handmatig invullen
    steekproef["toelichting"] = ""
    return steekproef


# ---------------------------------------------------------------------------
# 4. Artikelen met hoge prijs per besteleenheid (kandidaten kapitaalgoederen)
# ---------------------------------------------------------------------------
def hoge_prijs_per_besteleenheid(df: pd.DataFrame, drempel: float = 2000) -> pd.DataFrame:
    """
    Artikelen waarvan de prijs per besteleenheid (prijs_per_verpakking) ooit boven de drempel ligt.
    Gegroepeerd per artikel (artikelnummer + leverancier), met prijsbereik en aantal regels.

    Let op: dit is een PRIJS, geen spend. De drempel is een hulpmiddel om kandidaten te vinden;
    de echte grens volgt uit het activeringsbeleid (A6). Dure verbruikskits blijven cat. 1.
    Met kolommen 'kapitaalgoed' en 'toelichting' om handmatig in te vullen.
    """
    oms, lev, art, typ, cat, prijs = (KOL["omschrijving"], KOL["leverancier"],
                                      KOL["artikelnummer"], KOL["type_verpakking"],
                                      KOL["categorie"], KOL["prijs_per_verpakking"])
    data = df[[oms, lev, art, typ, cat, prijs]].copy()
    data[oms] = _schoon_tekst(data[oms])
    data[lev] = _schoon_tekst(data[lev])
    data[art] = _schoon_artikelnummer(data[art]).fillna("<leeg>")
    data[prijs] = pd.to_numeric(data[prijs], errors="coerce")

    boven = data.loc[data[prijs] > drempel]
    resultaat = (boven.groupby([art, lev], dropna=False)
                      .agg(omschrijving=(oms, "first"),
                           categorie=(cat, lambda s: ", ".join(sorted(s.dropna().unique()))),
                           type_verpakking=(typ, lambda s: ", ".join(sorted(s.dropna().unique()))),
                           regels_boven_drempel=(prijs, "size"),
                           prijs_min=(prijs, "min"),
                           prijs_mediaan=(prijs, "median"),
                           prijs_max=(prijs, "max"))
                      .reset_index())

    # Hoe vaak komt het artikel in totaal voor (ook onder de drempel)?
    totaal = data.groupby([art, lev], dropna=False).size().rename("regels_totaal")
    resultaat = resultaat.merge(totaal, left_on=[art, lev], right_index=True, how="left")

    resultaat["kapitaalgoed"] = ""   # handmatig: ja / nee / twijfel
    resultaat["toelichting"] = ""
    return resultaat.sort_values("prijs_max", ascending=False).reset_index(drop=True)


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------
def exporteer_afbakening(tabellen: dict[str, pd.DataFrame], pad: str) -> None:
    """Schrijft de tabellen naar één Excel-bestand (één tabblad per tabel)."""
    from pathlib import Path
    Path(pad).parent.mkdir(parents=True, exist_ok=True)
    met_index = {"categorie_x_included", "type_verpakking_x_cat"}
    with pd.ExcelWriter(pad) as writer:
        for naam, tabel in tabellen.items():
            tabel.to_excel(writer, sheet_name=naam[:31], index=naam in met_index)