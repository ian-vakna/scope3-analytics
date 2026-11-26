"""
01_eda – Stap 1: kolomprofielen.

Beschrijft per kolom wat er in de data staat, zonder iets aan te nemen of te wijzigen.
De uitkomst vult de kolom "Waargenomen" van de data dictionary en is input voor de
verificatie (stap 1) van betekenis en herkomst.

Gebruik in het notebook:

    import pandas as pd
    from eda_profiel import profileer, exporteer_profiel

    ruw = pd.read_excel("00_raw/Output_LabDisposables_final_060826_UMCG2024.xlsx")
    profiel, topwaarden = profileer(ruw)
    display(profiel)
    exporteer_profiel(profiel, topwaarden, "01_eda/01_output/kolomprofielen.xlsx")
"""

from __future__ import annotations

import pandas as pd

# Tekstwaarden die vaak "leeg" betekenen. Ze worden apart geteld, niet als NaN behandeld.
PLACEHOLDERS = {"", "0", "-", "--", ".", "nan", "none", "null", "na", "n/a",
                "nvt", "n.v.t.", "onbekend", "unknown", "geen", "x", "xx", "xxx", "[]", "{}"}

N_TOP = 10  # aantal meest voorkomende waarden per kolom


def _typen_in_kolom(s: pd.Series) -> str:
    """Welke Python-typen staan er in de kolom (bij object-kolommen vaak gemengd)."""
    telling = s.dropna().map(lambda x: type(x).__name__).value_counts()
    return ", ".join(f"{t}: {n}" for t, n in telling.items())


def _numeriek_profiel(s: pd.Series) -> dict:
    x = pd.to_numeric(s, errors="coerce").dropna()
    if x.empty:
        return {}
    return {
        "min": x.min(),
        "p25": x.quantile(0.25),
        "mediaan": x.median(),
        "gemiddelde": x.mean(),
        "p75": x.quantile(0.75),
        "max": x.max(),
        "pct_nul": (x == 0).mean() * 100,
        "pct_negatief": (x < 0).mean() * 100,
        "pct_geheel_getal": (x == x.round()).mean() * 100,
        "pct_meer_dan_2_decimalen": (x.round(2) != x).mean() * 100,
    }


def _tekst_profiel(s: pd.Series) -> dict:
    t = s.dropna().astype(str)
    if t.empty:
        return {}
    lengte = t.str.len()
    gestript = t.str.strip()
    return {
        "lengte_min": int(lengte.min()),
        "lengte_max": int(lengte.max()),
        "pct_spaties_rand": (t != gestript).mean() * 100,
        "pct_placeholder": gestript.str.lower().isin(PLACEHOLDERS).mean() * 100,
        "pct_lijkt_lijst_of_dict": gestript.str.match(r"^[\[\{].*[\]\}]$").mean() * 100,
        "pct_alleen_cijfers": gestript.str.fullmatch(r"\d+(\.0+)?").mean() * 100,
        "uniek_na_strip_lower": gestript.str.lower().nunique(),
    }


def profileer(df: pd.DataFrame, n_top: int = N_TOP) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Geeft (profiel, topwaarden) terug.

    profiel    – één rij per kolom: algemene kenmerken + numerieke of tekstkenmerken.
    topwaarden – per kolom de n_top meest voorkomende waarden met aantal en %.
    """
    n = len(df)
    rijen, top = [], []

    for volgorde, kol in enumerate(df.columns, start=1):
        s = df[kol]
        aanwezig = s.notna()
        rij = {
            "nr": volgorde,
            "kolom": kol,
            "dtype": str(s.dtype),
            "python_typen": _typen_in_kolom(s),
            "n_rijen": n,
            "n_leeg": int((~aanwezig).sum()),
            "pct_leeg": (~aanwezig).mean() * 100,
            "n_uniek": s.nunique(dropna=True),
            "pct_uniek": s.nunique(dropna=True) / aanwezig.sum() * 100 if aanwezig.any() else 0,
            "constant": s.nunique(dropna=True) <= 1,
            "voorbeelden": " | ".join(map(str, s.dropna().unique()[:3])),
        }

        if pd.api.types.is_bool_dtype(s):
            rij["pct_true"] = s.mean() * 100
        elif pd.api.types.is_numeric_dtype(s):
            rij.update(_numeriek_profiel(s))
        else:
            rij.update(_tekst_profiel(s))

        rijen.append(rij)

        vc = s.astype("string").value_counts(dropna=False).head(n_top)
        for rang, (waarde, aantal) in enumerate(vc.items(), start=1):
            top.append({
                "kolom": kol,
                "rang": rang,
                "waarde": "<leeg>" if pd.isna(waarde) else waarde,
                "aantal": int(aantal),
                "pct": aantal / n * 100,
            })

    profiel = pd.DataFrame(rijen)
    afronden = profiel.select_dtypes("float").columns
    profiel[afronden] = profiel[afronden].round(4)
    return profiel, pd.DataFrame(top)


def exporteer_profiel(profiel: pd.DataFrame, topwaarden: pd.DataFrame, pad: str) -> None:
    """Schrijft profiel en topwaarden naar één Excel-bestand. Bevat geen volledige datarijen."""
    from pathlib import Path
    Path(pad).parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(pad) as writer:
        profiel.to_excel(writer, sheet_name="profiel", index=False)
        topwaarden.to_excel(writer, sheet_name="topwaarden", index=False)
