"""
01_eda – §5 Overige controles op het totaal (lab-disposables).

Gebruik in het notebook:

    import pandas as pd
    from eda_controles import laad_en_typeer, voer_controles_uit, exporteer_controles

    ruw = pd.read_excel("00_raw/Output_LabDisposables_final_060826_UMCG2024.xlsx")
    df, typering = laad_en_typeer(ruw)
    resultaten = voer_controles_uit(df)
    display(typering)
    display(resultaten["samenvatting"])
    exporteer_controles(resultaten, typering, "01_eda/output/controles_overig.xlsx")

Principe: deze module verandert of verwijdert géén regels. Ze typeert, zet vlaggen
en rapporteert. Besluiten (salderen, uitsluiten, ontdubbelen) nemen we in 02_cleaning
en leggen we vast in het besluitlog.
"""

from __future__ import annotations

import pandas as pd

# ---------------------------------------------------------------------------
# Configuratie: pas kolomnamen hier aan als ze in de data anders heten.
# Zet een kolom op None als die niet bestaat (bijv. geen datum).
# ---------------------------------------------------------------------------
KOLOMMEN = {
    "leverancier": "leverancier",
    "artikelnummer": "artikelnummer",
    "categorie": "categorie",
    "prijs_per_stuk": "prijs_per_stuk",
    "stuks_totaal": "stuks_totaal",
    "stuks_per_verpakking": "stuks_per_verpakking_final",
    "prijs_per_verpakking": "prijs_per_verpakking",
    "prijs_per_stuk_median": "prijs_per_stuk_median",
}

NUMERIEK = [
    "prijs_per_stuk",
    "stuks_totaal",
    "stuks_per_verpakking",
    "prijs_per_verpakking",
    "prijs_per_stuk_median",
]

PLACEHOLDERS = {"", "0", "-", "--", ".", "nan", "none", "null", "na", "n/a",
                "nvt", "n.v.t.", "onbekend", "unknown", "geen", "x", "xx", "xxx"}


def _k(sleutel: str) -> str | None:
    """Echte kolomnaam bij een logische sleutel uit KOLOMMEN."""
    return KOLOMMEN.get(sleutel)


# ---------------------------------------------------------------------------
# Typeren
# ---------------------------------------------------------------------------
def _naar_numeriek(reeks: pd.Series) -> pd.Series:
    """Zet om naar float. Strings met een decimale komma ('1,25') worden ook herkend."""
    if pd.api.types.is_numeric_dtype(reeks):
        return reeks.astype(float)
    tekst = (reeks.astype("string").str.strip()
             .str.replace("€", "", regex=False)
             .str.replace(" ", "", regex=False))
    # '1.234,56' -> '1234.56'; '1,25' -> '1.25'
    heeft_komma = tekst.str.contains(",", na=False)
    tekst = tekst.where(~heeft_komma,
                        tekst.str.replace(".", "", regex=False).str.replace(",", ".", regex=False))
    return pd.to_numeric(tekst, errors="coerce")


def _normaliseer_artikelnummer(reeks: pd.Series) -> pd.Series:
    """Alles naar str; '20024908.0' -> '20024908'; spaties weg."""
    tekst = reeks.astype("string").str.strip()
    return tekst.str.replace(r"^(\d+)\.0+$", r"\1", regex=True)


def laad_en_typeer(ruw: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Geeft (df, typering) terug.
    - df: kopie met numerieke kolommen als float, artikelnummer als str,
      vlaggen en de spendvarianten V1/V3 (nodig om de impact van elke controle te wegen).
    - typering: per kolom hoeveel waarden níet naar een getal om te zetten waren.
    """
    ontbrekend = [v for v in KOLOMMEN.values() if v is not None and v not in ruw.columns]
    if ontbrekend:
        raise KeyError(f"Kolommen niet gevonden, pas KOLOMMEN aan: {ontbrekend}")

    df = ruw.copy()
    rapport = []

    for sleutel in NUMERIEK:
        kol = _k(sleutel)
        origineel = df[kol]
        omgezet = _naar_numeriek(origineel)
        mislukt = origineel.notna() & omgezet.isna()
        rapport.append({
            "kolom": kol,
            "dtype_origineel": str(origineel.dtype),
            "niet_omzetbaar": int(mislukt.sum()),
            "voorbeelden": ", ".join(map(str, origineel[mislukt].unique()[:5])),
        })
        df[kol] = omgezet

    art = _k("artikelnummer")
    df["artikelnummer_origineel"] = df[art]
    df[art] = _normaliseer_artikelnummer(df[art])
    df["artikelnummer_placeholder"] = (
        df[art].isna() | df[art].str.lower().isin(PLACEHOLDERS)
    )

    # Spendvarianten (alleen om controles te wegen; de keuze volgt in §4)
    p, st, spv = _k("prijs_per_stuk"), _k("stuks_totaal"), _k("stuks_per_verpakking")
    df["spend_v1"] = df[p] * df[st]
    df["spend_v3"] = df[p] * (df[st] / df[spv].where(df[spv] > 0))

    return df, pd.DataFrame(rapport)


# ---------------------------------------------------------------------------
# Hulpfunctie voor een uniforme samenvattingsregel
# ---------------------------------------------------------------------------
def _regel(df: pd.DataFrame, masker: pd.Series, controle: str, advies: str) -> dict:
    totaal_v1 = df["spend_v1"].sum()
    totaal_v3 = df["spend_v3"].sum()
    s1 = df.loc[masker, "spend_v1"].sum()
    s3 = df.loc[masker, "spend_v3"].sum()
    return {
        "controle": controle,
        "regels": int(masker.sum()),
        "pct_regels": masker.mean() * 100,
        "spend_v1": s1,
        "pct_spend_v1": s1 / totaal_v1 * 100 if totaal_v1 else float("nan"),
        "spend_v3": s3,
        "pct_spend_v3": s3 / totaal_v3 * 100 if totaal_v3 else float("nan"),
        "advies": advies,
    }


# ---------------------------------------------------------------------------
# 5a. Ontbrekende en nul-waarden
# ---------------------------------------------------------------------------
def controle_ontbrekend(df: pd.DataFrame) -> tuple[pd.DataFrame, list[dict]]:
    detail, samenvatting = [], []
    for sleutel in NUMERIEK:
        kol = _k(sleutel)
        leeg, nul = df[kol].isna(), df[kol].eq(0)
        detail.append({"kolom": kol,
                       "ontbrekend": int(leeg.sum()), "pct_ontbrekend": leeg.mean() * 100,
                       "nul": int(nul.sum()), "pct_nul": nul.mean() * 100})

    p, st, spv = _k("prijs_per_stuk"), _k("stuks_totaal"), _k("stuks_per_verpakking")
    geen_spend = df[p].isna() | df[st].isna()
    samenvatting.append(_regel(df, geen_spend, "5a. Prijs of aantal ontbreekt (geen spend)",
                               "Spend valt weg. Herstel via mediaanprijs (V5) of uitsluiten + vastleggen."))
    nul_spend = (df[p].eq(0) | df[st].eq(0)) & ~geen_spend
    samenvatting.append(_regel(df, nul_spend, "5a. Prijs of aantal = 0",
                               "Controleren: gratis levering/monster of fout? Meestal laten staan."))
    geen_spv = df[spv].isna() | df[spv].le(0)
    samenvatting.append(_regel(df, geen_spv, "5a. stuks_per_verpakking ontbreekt of ≤ 0",
                               "V3/I0/I3 niet te berekenen voor deze regels."))
    return pd.DataFrame(detail), samenvatting


# ---------------------------------------------------------------------------
# 5b. Negatieve waarden (creditnota's, retouren)
# ---------------------------------------------------------------------------
def controle_negatief(df: pd.DataFrame) -> tuple[pd.DataFrame, list[dict]]:
    num = [_k(s) for s in NUMERIEK]
    negatief = (df[num] < 0).any(axis=1)

    # Heeft een negatieve regel een positieve tegenhanger (zelfde leverancier,
    # artikel en absoluut aantal)? Dan is het waarschijnlijk een retour/correctie.
    lev, art, st = _k("leverancier"), _k("artikelnummer"), _k("stuks_totaal")
    pos = df.loc[~negatief & df[st].gt(0), [lev, art, st]].drop_duplicates()
    neg = df.loc[negatief, [lev, art, st]].copy()
    neg["_abs"] = neg[st].abs()
    match = neg.merge(pos.rename(columns={st: "_abs"}), on=[lev, art, "_abs"],
                      how="left", indicator=True)
    neg_detail = df.loc[negatief].copy()
    neg_detail["heeft_tegenboeking"] = (match["_merge"] == "both").to_numpy()

    met = negatief.copy()
    met.loc[negatief] = neg_detail["heeft_tegenboeking"].to_numpy()
    zonder = negatief & ~met

    samenvatting = [
        _regel(df, negatief, "5b. Negatieve waarde (totaal)",
               "Besluit: salderen (aanbevolen bij retouren) of uitsluiten."),
        _regel(df, met, "5b. …waarvan met positieve tegenboeking",
               "Waarschijnlijk retour/correctie: salderen."),
        _regel(df, zonder, "5b. …waarvan zonder tegenboeking",
               "Handmatig bekijken (creditnota op ander artikel/jaar?)."),
    ]
    return neg_detail, samenvatting


# ---------------------------------------------------------------------------
# 5c. Dubbele regels
# ---------------------------------------------------------------------------
def controle_duplicaten(df: pd.DataFrame, ruwe_kolommen: list[str]) -> tuple[pd.DataFrame, list[dict]]:
    volledig = df.duplicated(subset=ruwe_kolommen, keep="first")

    sleutel = [_k("leverancier"), _k("artikelnummer"), _k("stuks_totaal"), _k("prijs_per_stuk")]
    advies = ("ZONDER datum is dit zwak bewijs: dezelfde bestelling kan legitiem vaker voorkomen. "
                  "Alleen informatief. Mogelijk dubbel ingelezen. Steekproef met inkoop; daarna ontdubbelen in 02_cleaning.")
    op_sleutel = df.duplicated(subset=sleutel, keep="first") & ~volledig

    alle_dubbel = df.duplicated(subset=sleutel, keep=False)
    detail = df.loc[alle_dubbel].sort_values(sleutel)

    samenvatting = [
        _regel(df, volledig, "5c. Volledig identieke regels (extra exemplaren)",
               "Vrijwel zeker dubbel: ontdubbelen in 02_cleaning."),
        _regel(df, op_sleutel, f"5c. Dubbel op sleutel ({', '.join(sleutel)})", advies),
    ]
    return detail, samenvatting


# ---------------------------------------------------------------------------
# 5d. Placeholders in artikelnummer
# ---------------------------------------------------------------------------
def controle_placeholders(df: pd.DataFrame) -> tuple[pd.DataFrame, list[dict]]:
    m = df["artikelnummer_placeholder"]
    lev = _k("leverancier")
    per_lev = (df.loc[m].groupby(lev, dropna=False)
                 .agg(regels=("spend_v1", "size"), spend_v1=("spend_v1", "sum"))
                 .sort_values("spend_v1", ascending=False))
    per_waarde = df.loc[m, "artikelnummer_origineel"].astype("string").value_counts(dropna=False)
    samenvatting = [_regel(df, m, "5d. Artikelnummer is placeholder/leeg",
                           "Niet groeperen op artikel; I6 (mediaan) onbetrouwbaar. "
                           "Classificeren op omschrijving + leverancier.")]
    per_lev.attrs["per_waarde"] = per_waarde
    return per_lev, samenvatting


# ---------------------------------------------------------------------------
# 5e. Gemengde types artikelnummer
# ---------------------------------------------------------------------------
def controle_artikeltypes(df: pd.DataFrame) -> tuple[pd.DataFrame, list[dict]]:
    art = _k("artikelnummer")
    orig = df["artikelnummer_origineel"]
    types = orig.map(lambda x: type(x).__name__).value_counts().rename("aantal").to_frame()

    # Type meenemen: pandas groepeert int 20024908 en str '20024908' apart
    ruw_sleutel = orig.map(lambda x: f"{type(x).__name__}:{x}")
    uniek_ruw = ruw_sleutel.nunique()
    uniek_norm = df[art].nunique()
    # Groepen die na normaliseren samenvallen (bijv. 20024908 en '20024908')
    samengevoegd = ruw_sleutel.groupby(df[art]).nunique()
    samengevoegd = samengevoegd[samengevoegd > 1]
    m = df[art].isin(samengevoegd.index)

    types.attrs["uniek_ruw"] = uniek_ruw
    types.attrs["uniek_genormaliseerd"] = uniek_norm
    samenvatting = [_regel(df, m, "5e. Artikelnummers die pas na normaliseren samenvallen",
                           f"Uniek ruw: {uniek_ruw}, na normaliseren: {uniek_norm}. "
                           "Altijd de genormaliseerde kolom gebruiken.")]
    return types, samenvatting


# ---------------------------------------------------------------------------
# Alles samen
# ---------------------------------------------------------------------------
def voer_controles_uit(df: pd.DataFrame) -> dict[str, pd.DataFrame]:
    hulpkolommen = {"artikelnummer_origineel", "artikelnummer_placeholder", "spend_v1", "spend_v3"}
    ruwe_kolommen = [c for c in df.columns if c not in hulpkolommen]

    ontbr_detail, s_a = controle_ontbrekend(df)
    neg_detail, s_b = controle_negatief(df)
    dup_detail, s_c = controle_duplicaten(df, ruwe_kolommen)
    ph_detail, s_d = controle_placeholders(df)
    type_detail, s_e = controle_artikeltypes(df)

    samenvatting = pd.DataFrame(s_a + s_b + s_c + s_d + s_e)
    totaal = pd.DataFrame([{
        "controle": "TOTAAL dataset", "regels": len(df), "pct_regels": 100.0,
        "spend_v1": df["spend_v1"].sum(), "pct_spend_v1": 100.0,
        "spend_v3": df["spend_v3"].sum(), "pct_spend_v3": 100.0, "advies": "",
    }])
    samenvatting = pd.concat([totaal, samenvatting], ignore_index=True)

    return {
        "samenvatting": samenvatting,
        "ontbrekend_per_kolom": ontbr_detail,
        "negatieve_regels": neg_detail,
        "dubbele_regels": dup_detail,
        "placeholders_per_leverancier": ph_detail,
        "placeholder_waarden": ph_detail.attrs["per_waarde"].rename("aantal").to_frame(),
        "types_artikelnummer": type_detail,
    }


def exporteer_controles(resultaten: dict[str, pd.DataFrame], typering: pd.DataFrame, pad: str) -> None:
    """Schrijft alle resultaten naar één Excel voor review en het besluitlog."""
    from pathlib import Path
    Path(pad).parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(pad) as writer:
        typering.to_excel(writer, sheet_name="typering", index=False)
        for naam, tabel in resultaten.items():
            tabel.to_excel(writer, sheet_name=naam[:31],
                           index=naam in {"placeholders_per_leverancier", "placeholder_waarden",
                                          "types_artikelnummer"})
