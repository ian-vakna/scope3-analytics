"""
Stap 4: classificeren. Elke regel krijgt een Exiobase-code.

Bronnen, in de volgorde uit config['volgorde_exiobase_bronnen'] (de eerste bron met een code wint):
    leverancier                 leverancier_mapping.csv   (leveranciersnummer)
    regel_label_afbakening      regel_labels.csv          (al gekoppeld in stap 3)
    regel_label_classificatie   llm_mapping.csv           (leverancier + kostensoort + categorie + omschrijving)
    unspsc                      unspsc_mapping.csv        (van commodity naar class, family en segment)
    kostensoort                 kostensoort_mapping.csv   (kostensoort + categorie)

Nieuwe kolommen:
    exiobase_code_<bron>   de code die elke bron zou geven (ook als een eerdere bron al won)
    unspsc_sleutel         welke UNSPSC-code uit de mapping matchte
    exiobase_code_def      de definitieve code
    bron_exiobase          de bron van de definitieve code

Los te draaien (leest output/03_afgebakend.parquet, schrijft output/04_geclassificeerd.parquet):
    python -m pipeline.classificeren --config config.json
"""

import argparse

import pandas as pd

from pipeline.afbakenen import controleer_unieke_sleutel
from pipeline.inlezen import lees_config, lees_koppeltabel, pad_uit_config


def als_code(reeks):
    """Code als tekst: spaties weg, '.0' weg, lege tekst wordt een lege waarde."""
    tekst = reeks.astype("string").str.strip().str.replace(r"\.0$", "", regex=True)
    return tekst.replace("", pd.NA)


# ---------------------------------------------------------------------------
# Eén functie per bron. Elke functie geeft per regel een code terug, of een lege waarde.
# ---------------------------------------------------------------------------

def code_leverancier(df, config):
    """Vaste code per leverancier (bijv. een leverancier die maar één soort product levert)."""
    tabel = lees_koppeltabel(config, "leverancier_mapping")
    tabel["leveranciersnr"] = als_code(tabel["leveranciersnr"]).str.lstrip("0")
    tabel = tabel[als_code(tabel["exiobase_nr_1"]).notna()]
    controleer_unieke_sleutel(tabel, ["leveranciersnr"], "leverancier_mapping")

    code_per_leverancier = tabel.set_index("leveranciersnr")["exiobase_nr_1"]
    return als_code(df["Leveranciersnr"].map(code_per_leverancier))


def code_regel_label_afbakening(df, config):
    """Code uit regel_labels.csv; die is in stap 3 al aan elke regel gekoppeld."""
    return als_code(df["exiobase_nr_regel_label"])


def code_regel_label_classificatie(df, config):
    """
    Code uit llm_mapping.csv: de eenmalige LLM-classificatie van het restant, deels handmatig gecorrigeerd.
    De sleutel is opgebouwd zoals in de notebook: tekst, '.0' aan het eind weg, spaties aan de randen weg.
    """
    sleutel = ["Leveranciersnr", "Kost.soort", "ghg_categorie_def", "Omschrijving"]

    def als_sleuteltekst(reeks):
        return reeks.astype("string").str.replace(r"\.0$", "", regex=True).fillna("").str.strip()

    tabel = lees_koppeltabel(config, "llm_mapping")
    for kolom in sleutel:
        tabel[kolom] = als_sleuteltekst(tabel[kolom])
    controleer_unieke_sleutel(tabel, sleutel, "llm_mapping")

    regels = pd.DataFrame({kolom: als_sleuteltekst(df[kolom]) for kolom in sleutel})
    gekoppeld = regels.merge(tabel[sleutel + ["exiobase_code"]], on=sleutel, how="left", validate="many_to_one")
    return als_code(gekoppeld["exiobase_code"]).set_axis(df.index)


def vind_unspsc_sleutel(unspsc, bekende_codes):
    """
    Zoek per UNSPSC-code de meest specifieke code die in de mapping staat:
    eerst commodity (8 cijfers), dan class (6 + 00), family (4 + 0000) en segment (2 + 000000).
    """
    kandidaten = [
        unspsc,
        unspsc.str[:6] + "00",
        unspsc.str[:4] + "0000",
        unspsc.str[:2] + "000000",
    ]
    sleutel = pd.Series(pd.NA, index=unspsc.index, dtype="string")
    for kandidaat in kandidaten:
        sleutel = sleutel.fillna(kandidaat.where(kandidaat.isin(bekende_codes)))
    return sleutel


def code_unspsc(df, config):
    """Code via UNSPSC. Schrijft ook de kolom unspsc_sleutel, zodat zichtbaar is welk niveau matchte."""
    tabel = lees_koppeltabel(config, "unspsc_mapping")

    # Alleen regels mét een code. Een lege commodity mag de terugval naar class, family
    # of segment niet blokkeren (bevinding H1).
    tabel = tabel[als_code(tabel["exiobase_code"]).notna()]
    controleer_unieke_sleutel(tabel, ["unspsc"], "unspsc_mapping")

    code_per_unspsc = tabel.set_index("unspsc")["exiobase_code"]
    df["unspsc_sleutel"] = vind_unspsc_sleutel(df["UNSPSC"], set(code_per_unspsc.index))
    return als_code(df["unspsc_sleutel"].map(code_per_unspsc))


def code_kostensoort(df, config):
    """Code per kostensoort + GHG-categorie. Te brede kostensoorten hebben geen code."""
    tabel = lees_koppeltabel(config, "kostensoort_mapping")
    sleutel = ["Kost.soort", "ghg_categorie_def"]
    tabel = tabel[als_code(tabel["exiobase_code"]).notna()]
    controleer_unieke_sleutel(tabel, sleutel, "kostensoort_mapping")

    gekoppeld = df[sleutel].merge(tabel[sleutel + ["exiobase_code"]], on=sleutel, how="left", validate="many_to_one")
    return als_code(gekoppeld["exiobase_code"]).set_axis(df.index)


BRONNEN = {
    "leverancier": code_leverancier,
    "regel_label_afbakening": code_regel_label_afbakening,
    "regel_label_classificatie": code_regel_label_classificatie,
    "unspsc": code_unspsc,
    "kostensoort": code_kostensoort,
}


# ---------------------------------------------------------------------------
# Definitieve code
# ---------------------------------------------------------------------------

def kies_code(df, config):
    """Loop de bronnen af in de volgorde uit de config; de eerste bron met een code wint."""
    df["exiobase_code_def"] = pd.Series(pd.NA, index=df.index, dtype="string")
    df["bron_exiobase"] = pd.Series(pd.NA, index=df.index, dtype="string")

    for bron in config["volgorde_exiobase_bronnen"]:
        code = BRONNEN[bron](df, config)
        df[f"exiobase_code_{bron}"] = code

        invullen = df["exiobase_code_def"].isna() & code.notna()
        df.loc[invullen, "exiobase_code_def"] = code[invullen]
        df.loc[invullen, "bron_exiobase"] = bron
    return df


# ---------------------------------------------------------------------------
# Controles
# ---------------------------------------------------------------------------

def controleer_geldige_codes(df, config):
    """Elke toegekende code moet in de Exiobase-lijst staan."""
    geldig = set(lees_koppeltabel(config, "exiobase_categorieen")["nr"].str.strip())
    toegekend = df["exiobase_code_def"].dropna()
    ongeldig = sorted(set(toegekend) - geldig)
    if ongeldig:
        raise ValueError(f"Exiobase-codes die niet in de lijst staan: {ongeldig}")


def controleer_vaste_codes(df, config):
    """Afspraken uit besluiten, bijv. dat kortingen dezelfde code krijgen als de inkoop."""
    for regel in config.get("controle_vaste_codes", []):
        selectie = (df["Kost.soort"].isin(regel["kost_soort"])
                    & df["Lev naam"].str.contains(regel["lev_naam_bevat"], case=False, na=False))
        afwijkend = selectie & (df["exiobase_code_def"] != regel["exiobase_code"]).fillna(True)
        if afwijkend.any():
            codes = df.loc[afwijkend, "exiobase_code_def"].value_counts(dropna=False).to_dict()
            raise ValueError(f"{regel['omschrijving']}: {afwijkend.sum()} regels met een andere code {codes}")


def print_dekking(df, config):
    """Aandeel van het absolute bedrag per bron, binnen scope 3."""
    binnen_scope = ~df["ghg_categorie_def"].isin(config["uitgesloten_categorieen"])
    bedrag_abs = df.loc[binnen_scope, "bedrag_gecorrigeerd"].abs()
    bron = df.loc[binnen_scope, "bron_exiobase"].fillna("geen code")

    dekking = bedrag_abs.groupby(bron).agg(regels="size", bedrag_abs="sum")
    dekking["aandeel_%"] = (dekking["bedrag_abs"] / dekking["bedrag_abs"].sum() * 100).round(1)
    print("Dekking binnen scope 3 (absoluut bedrag):")
    print(dekking.sort_values("bedrag_abs", ascending=False).round(0).to_string())


# ---------------------------------------------------------------------------
# Hele stap
# ---------------------------------------------------------------------------

def classificeer(df, config):
    """Voer stap 4 uit en controleer de uitkomst."""
    regels_voor = len(df)

    df = kies_code(df, config)
    controleer_geldige_codes(df, config)
    controleer_vaste_codes(df, config)

    if len(df) != regels_voor:
        raise ValueError("Classificeren heeft het aantal regels veranderd")

    print_dekking(df, config)
    return df


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Stap 4: classificeren naar Exiobase")
    parser.add_argument("--config", default="config.json")
    args = parser.parse_args()

    config = lees_config(args.config)
    output = pad_uit_config(config, "output")

    spend = pd.read_parquet(output / "03_afgebakend.parquet")
    spend = classificeer(spend, config)

    spend.to_parquet(output / "04_geclassificeerd.parquet", index=False)
    print(f"Weggeschreven: {output / '04_geclassificeerd.parquet'}")