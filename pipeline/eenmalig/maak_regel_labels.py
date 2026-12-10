"""
Eenmalig: zet llm_labels_spend.csv (uit 02_afbakenen) om naar koppeltabellen/afbakening/regel_labels.csv.

Wat er verandert:
1. Lege leverancier of omschrijving stond als 'NAN' in de sleutel; dat wordt een lege tekst ('').
2. Kolom 'Kost.soort' heet 'kost_soort', net als in de andere koppeltabellen.
3. Exiobase-nummers zonder '.0' (122.0 → 122).
4. Datum in één vorm: jjjj-mm-dd (de tabel had zowel 26-11-2026 als 2026-11-27).
5. Vaste herkomstkolommen: methode_koppeling, onderbouwing, zekerheid, bron, datum, beoordeeld_door.

Het oorspronkelijke bestand blijft ongewijzigd.

    python eenmalig/maak_regel_labels.py --oud "pad/naar/02_afbakenen/llm_labels_spend.csv" --nieuw koppeltabellen/afbakening/regel_labels.csv
"""

import argparse
from pathlib import Path

import pandas as pd

parser = argparse.ArgumentParser()
parser.add_argument("--oud", required=True)
parser.add_argument("--nieuw", default="pipeline/koppeltabellen/afbakening/regel_labels.csv")
args = parser.parse_args()

CSV = {"sep": ";", "encoding": "utf-8-sig"}

# keep_default_na=False: 'NAN' en lege cellen blijven tekst, zodat we ze zelf kunnen omzetten
oud = pd.read_csv(args.oud, dtype=str, keep_default_na=False, **CSV)
nieuw = oud.rename(columns={"Kost.soort": "kost_soort"})

# 1. 'NAN' in de sleutel → lege tekst
for kolom in ["lev_sleutel", "omschrijving_norm"]:
    aantal = (nieuw[kolom] == "NAN").sum()
    nieuw[kolom] = nieuw[kolom].replace("NAN", "")
    print(f"{kolom}: {aantal} keer 'NAN' vervangen door ''")

# 3. Exiobase-nummers zonder '.0'
for kolom in ["exiobase_nr_1", "exiobase_nr_2", "llm_exiobase_nr_1", "llm_exiobase_nr_2"]:
    nieuw[kolom] = nieuw[kolom].str.replace(r"\.0$", "", regex=True)

# 4. Datum: eerst dd-mm-jjjj proberen, anders jjjj-mm-dd
datum = pd.to_datetime(nieuw["datum"], format="%d-%m-%Y", errors="coerce")
datum = datum.fillna(pd.to_datetime(nieuw["datum"], format="%Y-%m-%d", errors="coerce"))
if datum.isna().any():
    raise ValueError(f"Onbekende datumvorm: {nieuw.loc[datum.isna(), 'datum'].unique()}")
nieuw["datum"] = datum.dt.strftime("%Y-%m-%d")

# 5. Herkomstkolommen
methode_per_herkomst = {
    "llm, akkoord na beoordeling": "llm, beoordeeld",
    "handmatig gecorrigeerd": "handmatig",
    "llm, niet beoordeeld": "llm",
}
onbekend = set(nieuw["herkomst"]) - set(methode_per_herkomst)
if onbekend:
    raise ValueError(f"Onbekende waarde in 'herkomst': {onbekend}")
nieuw["methode_koppeling"] = nieuw["herkomst"].map(methode_per_herkomst)

# Onderbouwing: de toelichting van de beoordelaar als die er is, anders de reden van het model
nieuw["onderbouwing"] = nieuw["toelichting_beoordelaar"].where(
    nieuw["toelichting_beoordelaar"] != "", nieuw["korte_reden"])

# Zekerheid volgens een vaste regel: beoordeeld of handmatig = aannemelijk, niet beoordeeld = nader bekijken
nieuw["zekerheid"] = "aannemelijk"
nieuw.loc[nieuw["methode_koppeling"] == "llm", "zekerheid"] = "nader bekijken"

nieuw["bron"] = nieuw["model"] + ", prompt " + nieuw["promptversie"]
nieuw["beoordeeld_door"] = ""
nieuw = nieuw.rename(columns={"reden": "reden_beoordeling"})

kolommen = [
    # sleutel
    "kost_soort", "lev_sleutel", "omschrijving_norm",
    # leesbaarheid
    "kostensoort_omschrijving", "leverancier", "omschrijving",
    # label
    "ghg_categorie", "exiobase_nr_1", "exiobase_nr_2",
    # herkomst
    "methode_koppeling", "onderbouwing", "zekerheid", "bron", "datum", "beoordeeld_door",
    # oorspronkelijk voorstel van het model en de beoordeling
    "llm_ghg_categorie", "llm_exiobase_nr_1", "llm_exiobase_nr_2", "betrouwbaarheid",
    "korte_reden", "reden_beoordeling", "toelichting_beoordelaar",
]
nieuw = nieuw[kolommen]

# Controle: de sleutel moet uniek blijven
sleutel = ["kost_soort", "lev_sleutel", "omschrijving_norm"]
dubbel = nieuw.duplicated(sleutel, keep=False)
if dubbel.any():
    print(nieuw.loc[dubbel, sleutel])
    raise ValueError(f"{dubbel.sum()} regels met een dubbele sleutel")

Path(args.nieuw).parent.mkdir(parents=True, exist_ok=True)
nieuw.to_csv(args.nieuw, index=False, **CSV)
print(f"Weggeschreven: {args.nieuw} ({len(nieuw):,} labels)")
print(nieuw["methode_koppeling"].value_counts().to_string())