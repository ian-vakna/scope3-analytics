"""
Spend-based emissiefactoren (kg CO2e per EUR) uit EXIOBASE 3
==============================================================

Wat doet dit script?
  1. Laadt de EXIOBASE-zip in.
  2. Zoekt zelf de broeikasgasrijen op (GWP100-totaal, of anders CO2/CH4/N2O los).
  3. Rekent voor elk product uit hoeveel kg CO2e er in de HELE keten vrijkomt
     per euro (cradle-to-gate).
  4. Schrijft één Excel-bestand met:
       - Emissiefactoren : één rij per product, met drie varianten (zie onder)
       - Per_regio       : factor per product x land van herkomst
       - Gebruikte_rijen : welke emissierijen zijn meegeteld (ter controle)
       - Aannames        : alle instellingen hieronder

De drie varianten in het tabblad "Emissiefactoren":
  EF_mix_zorg_NL   -> AANBEVOLEN. Gewogen naar waar de Nederlandse zorgsector
                      dit product vandaan haalt (NL + import).
  EF_mix_NL_totaal -> Gewogen naar de herkomstmix van alle Nederlandse finale vraag.
  EF_alleen_NL     -> Alleen als het product in Nederland gemaakt is.

Gebruik:  pas het blok INSTELLINGEN aan en draai:  python emissiefactoren_exiobase.py
Nodig:    pip install pymrio openpyxl
"""

import re
import pandas as pd
import pymrio

# =============================================================================
# INSTELLINGEN  (alleen dit blok hoef je aan te passen)
# =============================================================================
EXIOBASE_ZIP = r"IOT_2024_pxp.zip"
OUTPUT_XLSX = r"EF_zorg_NL.xlsx"

LAND = "NL"                       # regiocode in EXIOBASE
KOPER_ZOEKWOORD = "Health"        # sector(en) waarvan we de inkoopmix gebruiken

# Optioneel: forceer een specifieke emissierij (exacte naam), anders automatisch.
GHG_RIJ = None

# GWP100-waarden (IPCC AR6), alleen gebruikt als er geen kant-en-klaar
# GWP100-totaal in de dataset zit.
GWP = {"CO2": 1.0, "CH4": 29.8, "N2O": 273.0}
BIOGEEN_CO2_MEETELLEN = False     # GHG Protocol: biogeen CO2 apart rapporteren

# Omrekening van EXIOBASE-euro's (basisprijzen, jaar van de zip) naar jouw
# inkoopeuro's. EF_inkoop = EF / (1 + BTW) / INFLATIE_FACTOR
BTW = 0.0                         # bijv. 0.21 als je spend INCLUSIEF 21% btw is
INFLATIE_FACTOR = 1.0             # prijsniveau inkoopjaar / prijsniveau EXIOBASE-jaar
                                  # (bijv. CBS PPI/CPI 2025 / 2022)
# =============================================================================


def rijnaam(r):
    return " - ".join(map(str, r)) if isinstance(r, tuple) else str(r)


def naar_kg(eenheid):
    e = str(eenheid).lower().replace(" ", "")
    if e.startswith("gg"):
        return 1e6
    if e.startswith("mt") or e.startswith("mega"):
        return 1e9
    if e.startswith("t") and not e.startswith("tj"):
        return 1e3
    if e.startswith("kg"):
        return 1.0
    raise ValueError(f"Onbekende massa-eenheid: {eenheid!r}")


def eenheid_van(ext, r):
    u = ext.unit.loc[r]
    return u.iloc[0] if hasattr(u, "iloc") else u


def zoek_ghg(exio):
    """Geeft (M_ghg in kg CO2e per M.EUR, tabel met gebruikte rijen)."""
    exts = {n: getattr(exio, n) for n in exio.get_extensions()}

    # 1. Handmatig opgegeven rij
    if GHG_RIJ is not None:
        for n, ext in exts.items():
            for r in ext.M.index:
                if rijnaam(r) == GHG_RIJ or r == GHG_RIJ:
                    f = naar_kg(eenheid_van(ext, r))
                    log = pd.DataFrame([[n, rijnaam(r), eenheid_van(ext, r), 1.0]],
                                       columns=["extensie", "rij", "eenheid", "factor"])
                    return ext.M.loc[r] * f, log
        raise ValueError(f"GHG_RIJ {GHG_RIJ!r} niet gevonden")

    # 2. Kant-en-klaar GWP100-totaal
    kandidaten = [(n, r) for n, ext in exts.items() for r in ext.M.index
                  if "GWP100" in rijnaam(r)]
    if kandidaten:
        print("Gevonden GWP100-rijen:")
        for n, r in kandidaten:
            print(f"   [{n}] {rijnaam(r)}")
        # voorkeur voor de meest recente IPCC-versie
        for pref in ("AR6", "AR5", "2021", "2013", "2010", ""):
            keuze = [k for k in kandidaten if pref in rijnaam(k[1])]
            if keuze:
                n, r = keuze[0]
                break
        ext = exts[n]
        print(f"-> Gekozen: [{n}] {rijnaam(r)}  (wijzig via GHG_RIJ)")
        log = pd.DataFrame([[n, rijnaam(r), eenheid_van(ext, r), 1.0]],
                           columns=["extensie", "rij", "eenheid", "factor"])
        return ext.M.loc[r] * naar_kg(eenheid_van(ext, r)), log

    # 3. Losse gassen optellen met GWP-factoren
    beste = None
    for n, ext in exts.items():
        rijen = []
        for r in ext.M.index:
            naam = rijnaam(r)
            m = re.match(r"^\s*(CO2|CH4|N2O)\b", naam)
            if not m:
                continue
            if "water" in naam.lower() or "soil" in naam.lower():
                continue
            if m.group(1) == "CO2" and "biogenic" in naam.lower() and not BIOGEEN_CO2_MEETELLEN:
                continue
            rijen.append((r, GWP[m.group(1)]))
        if rijen and (beste is None or len(rijen) > len(beste[1])):
            beste = (n, rijen)

    if beste is None:
        raise RuntimeError("Geen broeikasgasrijen gevonden. Stuur de uitvoer van "
                           "list(exio.get_extensions()) en de rijnamen door.")

    n, rijen = beste
    ext = exts[n]
    M_ghg, log = 0, []
    for r, gwp in rijen:
        u = eenheid_van(ext, r)
        M_ghg = M_ghg + ext.M.loc[r] * gwp * naar_kg(u)
        log.append([n, rijnaam(r), u, gwp])
    log = pd.DataFrame(log, columns=["extensie", "rij", "eenheid", "factor"])
    print(f"Geen GWP100-totaal gevonden; {len(rijen)} losse gasrijen uit '{n}' opgeteld.")
    return M_ghg, log


def gewogen(M_per_eur, gewicht):
    """Gewogen gemiddelde per product over de herkomstregio's."""
    g = gewicht.reindex(M_per_eur.index).fillna(0)
    som = g.groupby(level=1).sum()
    return (M_per_eur * g).groupby(level=1).sum() / som.where(som > 0)


def main():
    print("EXIOBASE inladen (kan enkele minuten duren)...")
    exio = pymrio.parse_exiobase3(path=EXIOBASE_ZIP)
    print("Berekenen van de Leontief-inverse en multipliers...")
    exio.calc_all()

    M_ghg, log = zoek_ghg(exio)
    M_per_eur = M_ghg / 1e6                       # kg CO2e per M.EUR -> per EUR

    # Inkoop door de zorgsector in NL (kolom(men) van Z)
    zorg_kolommen = [c for c in exio.Z.columns
                     if c[0] == LAND and KOPER_ZOEKWOORD.lower() in str(c[1]).lower()]
    if not zorg_kolommen:
        raise ValueError(f"Geen sector met '{KOPER_ZOEKWOORD}' gevonden voor {LAND}")
    print("Inkoopmix van:", [c[1] for c in zorg_kolommen])
    inkoop_zorg = exio.Z[zorg_kolommen].sum(axis=1)

    # Alle Nederlandse finale vraag (huishoudens, overheid, investeringen)
    fv_nl = exio.Y.loc[:, exio.Y.columns.get_level_values(0) == LAND].sum(axis=1)

    regio_lvl = M_per_eur.index.get_level_values(0)
    ef_nl = M_per_eur[regio_lvl == LAND].droplevel(0)

    volume_zorg = inkoop_zorg.groupby(level=1).sum()
    import_zorg = inkoop_zorg[inkoop_zorg.index.get_level_values(0) != LAND].groupby(level=1).sum()

    correctie = 1 / (1 + BTW) / INFLATIE_FACTOR
    tabel = pd.DataFrame({
        "EF_mix_zorg_NL": gewogen(M_per_eur, inkoop_zorg),
        "EF_mix_NL_totaal": gewogen(M_per_eur, fv_nl),
        "EF_alleen_NL": ef_nl,
    })
    tabel["EF_inkoop_zorg (na btw/inflatie)"] = tabel["EF_mix_zorg_NL"] * correctie
    tabel["inkoop_zorg_NL_MEUR"] = volume_zorg
    tabel["aandeel_import_zorg"] = (import_zorg / volume_zorg.where(volume_zorg > 0)).fillna(0)
    tabel.index.name = "product"
    tabel = tabel.sort_values("inkoop_zorg_NL_MEUR", ascending=False)

    per_regio = M_per_eur.unstack(level=0)
    per_regio.index.name = "product"

    aannames = pd.DataFrame({
        "instelling": ["bestand", "pymrio-versie", "land", "inkoopmix van sector(en)",
                       "eenheid", "prijsbasis", "btw-correctie", "inflatiefactor",
                       "biogeen CO2 meegeteld", "afbakening"],
        "waarde": [EXIOBASE_ZIP, pymrio.__version__, LAND,
                   "; ".join(c[1] for c in zorg_kolommen),
                   "kg CO2e per EUR",
                   "basisprijzen, prijsniveau van het EXIOBASE-jaar",
                   BTW, INFLATIE_FACTOR, BIOGEEN_CO2_MEETELLEN,
                   "cradle-to-gate (hele toeleveringsketen), excl. handels-/transportmarges"],
    })

    with pd.ExcelWriter(OUTPUT_XLSX) as xl:
        tabel.to_excel(xl, sheet_name="Emissiefactoren")
        per_regio.to_excel(xl, sheet_name="Per_regio")
        log.to_excel(xl, sheet_name="Gebruikte_rijen", index=False)
        aannames.to_excel(xl, sheet_name="Aannames", index=False)

    print(f"\nKlaar: {OUTPUT_XLSX}")
    print(tabel.head(15).round(3).to_string())


if __name__ == "__main__":
    main()