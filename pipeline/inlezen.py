"""
Stap 1: het spendbestand inlezen.

Wat deze stap doet:
1. Het versleutelde Excelbestand openen (wachtwoord uit .env).
2. Alle kolommen als tekst inlezen. Zo worden codes niet als getal gelezen:
   geen '.0' achter een code en geen weggevallen voorloopnullen.
3. Kolomnamen opschonen (harde spaties en spaties aan de randen weg).
4. Per regel het rijnummer in het bronbestand vastleggen (bron_rij).
5. Bedrag, hoeveelheid en boekdatum omzetten naar getal en datum.
6. Codekolommen gelijk maken: tekst, zonder '.0', lege waarde = leeg.
   Kostensoort en leveranciersnummer ook zonder voorloopnullen. Tekst in het
   leveranciersnummer (bijv. 'Corr boeking B') gaat naar de kolom leveranciersnr_tekst.
7. Persoonsgegevens verwijderen.
8. Controleren: aantal regels, totaalbedrag en boekjaar.

Los te draaien als controle (schrijft output/01_ingelezen.parquet):
    python -m pipeline.inlezen --config config.json
"""

import argparse
import io
import json
import os
from pathlib import Path

import msoffcrypto
import pandas as pd
from dotenv import find_dotenv, load_dotenv


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

def lees_config(config_pad):
    """Lees config.json. Paden in de config zijn relatief aan de map van de config."""
    config_pad = Path(config_pad).resolve()
    with open(config_pad, encoding="utf-8") as f:
        config = json.load(f)
    config["basismap"] = config_pad.parent
    return config


def pad_uit_config(config, naam):
    """Volledig pad voor een sleutel uit config['paden'], bijv. 'spend_ruw'."""
    return config["basismap"] / config["paden"][naam]

def lees_koppeltabel(config, naam):
    """
    Lees een koppeltabel uit config['koppeltabellen'].
    Alles als tekst: codes houden hun vorm, en lege cellen worden een lege waarde.
    """
    pad = pad_uit_config(config, "koppeltabellen") / config["koppeltabellen"][naam]
    return pd.read_csv(pad, dtype=str, **config["csv"])

# ---------------------------------------------------------------------------
# Inlezen
# ---------------------------------------------------------------------------

def open_versleuteld_excel(pad, wachtwoord):
    """Ontsleutel het Excelbestand in het geheugen; er komt geen onversleutelde kopie op schijf."""
    buffer = io.BytesIO()
    with open(pad, "rb") as f:
        bestand = msoffcrypto.OfficeFile(f)
        bestand.load_key(password=wachtwoord)
        bestand.decrypt(buffer)
    buffer.seek(0)
    return buffer


def schoon_kolomnamen(df):
    """Harde spaties (\\xa0) vervangen door gewone spaties, en spaties aan de randen weg."""
    df.columns = df.columns.str.replace("\xa0", " ").str.strip()
    return df


def maak_code_gelijk(kolom):
    """Code als tekst: spaties weg, '.0' aan het eind weg, lege tekst wordt een lege waarde."""
    tekst = kolom.astype("string").str.strip().str.replace(r"\.0$", "", regex=True)
    return tekst.replace("", pd.NA)


def controleer_kolommen_aanwezig(df, config):
    """Stop direct als een kolom uit de config niet in het bestand staat."""
    k = config["kolommen"]
    nodig = [k["bedrag"], k["hoeveelheid"], k["boekdatum"]] + k["codes"] + k["persoonsgegevens"]
    ontbreekt = [kolom for kolom in nodig if kolom not in df.columns]
    if ontbreekt:
        raise ValueError(f"Kolommen niet gevonden in het spendbestand: {ontbreekt}")


def lees_spend(config):
    """Lees het spendbestand in en geef een opgeschoond DataFrame terug."""
    load_dotenv(find_dotenv(usecwd=True))
    wachtwoord = os.environ[config["wachtwoord_variabele"]]
    k = config["kolommen"]

    buffer = open_versleuteld_excel(pad_uit_config(config, "spend_ruw"), wachtwoord)
    df = pd.read_excel(buffer, engine="openpyxl", dtype=str)

    df = schoon_kolomnamen(df)
    controleer_kolommen_aanwezig(df, config)

    # Rijnummer in Excel: rij 1 is de kopregel, dus de eerste dataregel is rij 2
    df["bron_rij"] = df.index + 2

    # Getallen en datum: een waarde die niet om te zetten is, geeft hier een fout
    df[k["bedrag"]] = pd.to_numeric(df[k["bedrag"]])
    df[k["hoeveelheid"]] = pd.to_numeric(df[k["hoeveelheid"]])
    df[k["boekdatum"]] = pd.to_datetime(df[k["boekdatum"]], format="%d.%m.%Y")

    for kolom in k["codes"]:
        df[kolom] = maak_code_gelijk(df[kolom])

    # Zonder voorloopnullen ('0141100' → '141100', '0001765' → '1765').
    # Dit is de vorm waarin deze codes in de koppeltabellen staan.
    for kolom in k["codes_zonder_voorloopnullen"]:
        df[kolom] = df[kolom].str.lstrip("0").replace("", pd.NA)

    # Leveranciersnr bevat soms tekst in plaats van een nummer (bijv. 'Corr boeking B').
    # Die tekst bewaren we in een eigen kolom; in Leveranciersnr blijven alleen nummers over.
    is_nummer = df["Leveranciersnr"].str.fullmatch(r"\d+").fillna(False).astype(bool)
    df["leveranciersnr_tekst"] = df["Leveranciersnr"].where(~is_nummer)
    df["Leveranciersnr"] = df["Leveranciersnr"].where(is_nummer)

    df = df.drop(columns=k["persoonsgegevens"])
    return df


# ---------------------------------------------------------------------------
# Controles
# ---------------------------------------------------------------------------

def controleer_inlezen(df, config):
    """Vergelijk het ingelezen bestand met de verwachte waarden uit de config."""
    verwacht = config["controle_inlezen"]
    bedrag = config["kolommen"]["bedrag"]
    boekdatum = config["kolommen"]["boekdatum"]

    if len(df) != verwacht["aantal_regels"]:
        raise ValueError(f"Aantal regels is {len(df):,}, verwacht {verwacht['aantal_regels']:,}")

    totaal = df[bedrag].sum()
    if abs(totaal - verwacht["totaal_bedrag"]) > verwacht["tolerantie_bedrag"]:
        raise ValueError(f"Totaalbedrag is € {totaal:,.2f}, verwacht € {verwacht['totaal_bedrag']:,.2f}")

    buiten_jaar = (df[boekdatum].dt.year != config["jaar"]).sum()
    if buiten_jaar > 0:
        raise ValueError(f"{buiten_jaar} regels met een boekdatum buiten {config['jaar']}")

    print(f"Inlezen OK: {len(df):,} regels, € {totaal:,.2f}, alle boekdatums in {config['jaar']}")


# ---------------------------------------------------------------------------
# Los draaien
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Stap 1: spendbestand inlezen en controleren")
    parser.add_argument("--config", default="03_ink_etl_2/config.json")
    args = parser.parse_args()

    config = lees_config(args.config)
    spend = lees_spend(config)
    controleer_inlezen(spend, config)

    uitvoer = pad_uit_config(config, "output") / "01_ingelezen.parquet"
    uitvoer.parent.mkdir(parents=True, exist_ok=True)
    spend.to_parquet(uitvoer, index=False)
    print(f"Weggeschreven: {uitvoer}")