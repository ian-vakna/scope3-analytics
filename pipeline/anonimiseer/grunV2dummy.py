#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pbi_anonimiseer_parquet.py
==========================
Pseudonimiseert één parquet-bestand (inkoop/spend-dataset), zodat je in een KOPIE van
het Power BI-rapport (bijv. samen met AI) visuals kunt bouwen zonder gevoelige data.
Kolomregels conform kolom_anonimisatie_v4.xlsx.

Hoe het werkt
-------------
* Invoer en uitvoer zijn parquet. Het schema (kolomnamen, volgorde, datatypes en de
  pandas-metadata) blijft exact gelijk, dus measures en types in Power BI blijven werken.
  Na het schrijven leest het script het schema terug en controleert dat.
* Pseudoniemen: HMAC-SHA256 met een geheime sleutel. Zelfde waarde + zelfde domein ->
  in alle rijen hetzelfde pseudoniem (bijv. alle rijen met dezelfde master_naam krijgen
  dezelfde 'MasterNaam 7KQ2MX3P'). Tekstkolommen krijgen een tekstpseudoniem,
  gehele-getalkolommen een getal van 15+ cijfers.
* De sleutel is bij elke run willekeurig, bestaat alleen in het geheugen en wordt
  NERGENS opgeslagen of getoond. Na de run is niets meer terug te rekenen; een nieuwe
  run geeft dus andere pseudoniemen.
* Er wordt GEEN mapping (pseudoniem -> origineel) weggeschreven. De koppeling bestaat
  alleen tijdelijk in het geheugen, om dubbele pseudoniemen te detecteren.
* AFRONDEN: eerst delen door een geheime, willekeurige factor (per run gekozen tussen
  FACTOR_MIN en FACTOR_MAX, nergens opgeslagen of getoond), daarna afronden op
  SIGNIFICANTE_CIJFERS significante cijfers. Verhoudingen, aandelen en trends blijven
  (bij benadering) kloppen; absolute waarden niet.
* DECIMALEN(n): alleen afronden op n decimalen, zonder te delen
  (voor factoren zoals ef_kg_co2e_per_eur: 0,3329 -> 0,33).
* SIGNIFICANT(n): alleen afronden op n significante cijfers, zonder te delen.
* LEEG: de kolom wordt helemaal null (type blijft gelijk).
* Elke kolom moet een regel hebben in KOLOM_REGELS, en het type in KOLOM_REGELS moet
  passen bij het type in het bestand; anders stopt het script met een foutmelding.
* Naast de uitvoer komt een dummy_<naam>_anonimisatie_rapport.txt met per kolom wat er
  gebeurd is (bevat geen data).

Gebruik
-------
    python pbi_anonimiseer_parquet.py "C:\\export\\spend.parquet" --controle   # alleen controleren
    python pbi_anonimiseer_parquet.py "C:\\export\\spend.parquet"              # -> dummy_spend.parquet
    python pbi_anonimiseer_parquet.py "C:\\export\\spend.parquet" -o "D:\\anoniem\\dummy_spend.parquet"

Vereist: Python 3.9+, pandas en pyarrow  (pip install pandas pyarrow)
"""

import argparse
import hashlib
import hmac
import re
import secrets
import sys
import time
from collections import defaultdict
from pathlib import Path

try:
    import numpy as np
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
except ImportError:
    sys.exit("pyarrow (en numpy) ontbreken. Installeer met:  pip install pandas pyarrow")

# =====================================================================================
#  CONFIGURATIE: pas hier aan wat er met elke kolom gebeurt
# =====================================================================================

# Domein -> voorvoegsel in de uitvoer. Kolommen met HETZELFDE domein krijgen voor
# dezelfde waarde HETZELFDE pseudoniem.
DOMEINEN = {
    "doc_nr":                "DocNr",
    "kpl_of_wbs":            "KplWBS",
    "sector":                "Sector",
    "afdeling":              "Afdeling",
    "tegenrek":              "Tegenrek",
    "lev_nr":                "LevNr",
    "leveranciersnr_tekst":  "LevNrTekst",
    "btw_id_nr":             "BTW",
    "artikelsoort":          "Artikelsoort",
    "unspsc":                "UNSPSC",
    "unspsc_description":    "UNSPSCOmschr",
    "risicoklasse":          "Risicoklasse",
    "aoc":                   "AOC",
    "aoc_omschrijving":      "AOCOmschr",
    "inkoopgroep":           "Inkoopgroep",
    "bron_activiteitsdata":  "BronActiviteit",
    "master_sleutel":        "MasterSleutel",
    "master_naam":           "MasterNaam",
}


def PSEUDO(domein):
    """Vervang door een HMAC-pseudoniem binnen het opgegeven domein."""
    return {"methode": "pseudo", "domein": domein}


def DECIMALEN(n):
    """Rond af op n decimalen, zonder te delen (0,3329 -> 0,33 bij n=2)."""
    return {"methode": "decimalen", "n": n}


def SIGNIFICANT(n):
    """Rond af op n significante cijfers, zonder te delen (0,004372 -> 0,0044 bij n=2)."""
    return {"methode": "significant", "n": n}


BEHOUD = {"methode": "behoud"}
LEEG = {"methode": "leeg"}
AFRONDEN = {"methode": "afronden"}   # delen door geheime factor + significante cijfers

# AFRONDEN: deel door een willekeurige factor tussen deze grenzen (per run nieuw, niet
# geheel, alleen in het geheugen) en rond daarna af op dit aantal significante cijfers.
# Alle AFRONDEN-kolommen in dezelfde run delen door DEZELFDE factor, zodat onderlinge
# verhoudingen (bijv. kg_co2e t.o.v. bedrag_exiobase) blijven kloppen.
FACTOR_MIN = 105
FACTOR_MAX = 149
SIGNIFICANTE_CIJFERS = 2      # 2 = max. 5% afwijking per waarde; 1 = max. 50%

# Regels per kolomnaam (hoofdletter- en spatie-ongevoelig): (regel, pandas-dtype),
# conform kolom_anonimisatie_v4.xlsx
KOLOM_REGELS = {
    "Doc.nr.":                                (PSEUDO("doc_nr"),                    "string"),
    "Kpl of WBS":                             (PSEUDO("kpl_of_wbs"),                "str"),
    "Kpl of WBS omschrijving":                (LEEG,                                "str"),
    "Sector":                                 (PSEUDO("sector"),                    "str"),
    "Afdeling":                               (PSEUDO("afdeling"),                  "str"),
    "Boek.datum":                             (BEHOUD,                              "datetime64[us]"),
    "DocSrt":                                 (BEHOUD,                              "str"),
    "Doc.srt.status":                         (BEHOUD,                              "str"),
    "Kost.soort":                             (BEHOUD,                              "str"),
    "Kst categorie4":                         (BEHOUD,                              "str"),
    "Kst categorie5":                         (BEHOUD,                              "str"),
    "Kst categorie6":                         (BEHOUD,                              "str"),
    "Tegenrek.":                              (PSEUDO("tegenrek"),                  "string"),
    "Kostensoortomschr.":                     (BEHOUD,                              "str"),
    "Totl. ingev. hoevh.":                    (AFRONDEN,                            "float64"),
    "GeboekEH":                               (BEHOUD,                              "str"),
    "Wrd./versl.val.":                        (LEEG,                                "float64"),
    "Vest":                                   (LEEG,                                "str"),
    "Artikel":                                (LEEG,                                "string"),
    "Artikelomschrijving":                    (LEEG,                                "str"),
    "Omschrijving":                           (LEEG,                                "str"),
    "Ink.doc.":                               (LEEG,                                "string"),
    "Pos":                                    (LEEG,                                "string"),
    "Leveranciersnr":                         (PSEUDO("lev_nr"),                    "string"),
    "Lev naam":                               (LEEG,                                "str"),
    "Straat + huisnummer":                    (LEEG,                                "str"),
    "Postcode":                               (LEEG,                                "str"),
    "Plaats":                                 (LEEG,                                "str"),
    "Landcode":                               (LEEG,                                "str"),
    "BTW ID nr":                              (PSEUDO("btw_id_nr"),                 "str"),
    "Artikelnr.lev.":                         (LEEG,                                "str"),
    "Artikelsoort":                           (PSEUDO("artikelsoort"),              "str"),
    "UNSPSC":                                 (PSEUDO("unspsc"),                    "string"),
    "UNSPSC description":                     (PSEUDO("unspsc_description"),        "str"),
    "Risicoklasse":                           (PSEUDO("risicoklasse"),              "str"),
    "AOC":                                    (PSEUDO("aoc"),                       "str"),
    "AOC Omschrijving":                       (PSEUDO("aoc_omschrijving"),          "str"),
    "Inkoopgroep":                            (PSEUDO("inkoopgroep"),               "str"),
    "bron_rij":                               (BEHOUD,                              "int64"),
    "leveranciersnr_tekst":                   (PSEUDO("leveranciersnr_tekst"),      "string"),
    "bedrag_gecorrigeerd":                    (AFRONDEN,                            "float64"),
    "correctie_reden":                        (LEEG,                                "string"),
    "alleen_hoeveelheid":                     (BEHOUD,                              "bool"),
    "storno_paar":                            (BEHOUD,                              "bool"),
    "lev_sleutel":                            (LEEG,                                "str"),
    "omschrijving_norm":                      (LEEG,                                "str"),
    "thema":                                  (BEHOUD,                              "str"),
    "categorie_kostensoort":                  (BEHOUD,                              "str"),
    "methode_kostensoort":                    (BEHOUD,                              "str"),
    "bron_activiteitsdata":                   (PSEUDO("bron_activiteitsdata"),      "str"),
    "terugval_spend_based":                   (BEHOUD,                              "str"),
    "zekerheid_categorie":                    (BEHOUD,                              "str"),
    "heterogeen":                             (BEHOUD,                              "str"),
    "categorie_uitzondering":                 (BEHOUD,                              "str"),
    "methode_uitzondering":                   (BEHOUD,                              "str"),
    "categorie_regel_label":                  (BEHOUD,                              "str"),
    "exiobase_nr_regel_label":                (BEHOUD,                              "str"),
    "methode_koppeling_regel_label":          (BEHOUD,                              "str"),
    "ghg_categorie_def":                      (BEHOUD,                              "str"),
    "methode_def":                            (BEHOUD,                              "str"),
    "bron_categorie":                         (BEHOUD,                              "str"),
    "spend_meetellen":                        (BEHOUD,                              "bool"),
    "exiobase_code_def":                      (BEHOUD,                              "string"),
    "bron_exiobase":                          (BEHOUD,                              "string"),
    "exiobase_code_leverancier":              (BEHOUD,                              "string"),
    "exiobase_code_regel_label_afbakening":   (BEHOUD,                              "string"),
    "exiobase_code_regel_label_classificatie":(BEHOUD,                              "string"),
    "unspsc_sleutel":                         (BEHOUD,                              "string"),
    "exiobase_code_unspsc":                   (BEHOUD,                              "string"),
    "exiobase_code_kostensoort":              (BEHOUD,                              "string"),
    "status_berekening":                      (BEHOUD,                              "str"),
    "bedrag_exiobase":                        (AFRONDEN,                            "float64"),
    "ef_kg_co2e_per_eur":                     (DECIMALEN(2),                        "double[pyarrow]"),
    "kg_co2e":                                (AFRONDEN,                            "double[pyarrow]"),
    "master_sleutel":                         (PSEUDO("master_sleutel"),            "string"),
    "master_naam":                            (PSEUDO("master_naam"),               "str"),
    "netto_negatief":                         (BEHOUD,                              "bool"),
}

# Tekstwaarden die nooit vervangen worden (bijv. 'onbekend'-leden, waar measures of
# filters soms op leunen). Hoofdletterongevoelig. Null blijft altijd null.
BEWAAR_WAARDEN = {"", "-1", "-2", "-3", "onbekend", "unknown", "n/a", "nvt",
                  "n.v.t.", "null", "none", "nan", "(leeg)", "(blank)"}

TEKSTCODE_LENGTE = 8          # "Sector 7KQ2MX3P" (8 tekens = ~1,1 biljoen mogelijkheden)
GETAL_MIN_CIJFERS = 15        # gehele-getalpseudoniemen: 15 cijfers (past in int64)

# =====================================================================================
#  ENGINE (hieronder hoef je normaal niets aan te passen)
# =====================================================================================

CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"   # geen I, L, O, U -> goed leesbaar

# pandas-dtype (zoals in de xlsx) -> typegroep
PANDAS_GROEP = {
    "str": "tekst", "string": "tekst", "object": "tekst", "category": "tekst",
    "int64": "geheel", "int32": "geheel", "int16": "geheel", "int8": "geheel",
    "uint64": "geheel", "uint32": "geheel", "uint16": "geheel", "uint8": "geheel",
    "float64": "decimaal", "float32": "decimaal",
    "double[pyarrow]": "decimaal", "float[pyarrow]": "decimaal",
    "bool": "bool", "boolean": "bool",
}
TYPE_NAAM = {"tekst": "tekst", "geheel": "geheel getal", "decimaal": "decimaal getal",
             "bool": "waar/onwaar", "datum": "datum/tijd", "anders": "overig"}
TOEGESTAAN = {   # methode -> typegroepen waarop die mag
    "behoud":    {"tekst", "geheel", "decimaal", "bool", "datum", "anders"},
    "leeg":      {"tekst", "geheel", "decimaal", "bool", "datum", "anders"},
    "pseudo":    {"tekst", "geheel"},
    "afronden":    {"decimaal"},        # na delen geen geheel getal meer
    "significant": {"decimaal"},
    "decimalen":   {"decimaal"},
}


def pandas_groep(dtype: str) -> str:
    d = dtype.strip()
    if d.lower().startswith("datetime64"):
        return "datum"
    g = PANDAS_GROEP.get(d) or PANDAS_GROEP.get(d.lower())
    if g is None:
        raise ValueError(f"onbekend type '{d}'")
    return g


def arrow_groep(t) -> str:
    if pa.types.is_dictionary(t):
        return "tekst" if arrow_groep(t.value_type) == "tekst" else "anders"
    if pa.types.is_string(t) or pa.types.is_large_string(t) or \
            (hasattr(pa.types, "is_string_view") and pa.types.is_string_view(t)):
        return "tekst"
    if pa.types.is_integer(t):
        return "geheel"
    if pa.types.is_floating(t):
        return "decimaal"
    if pa.types.is_boolean(t):
        return "bool"
    if pa.types.is_timestamp(t) or pa.types.is_date(t):
        return "datum"
    return "anders"


def norm(naam: str) -> str:
    naam = naam.replace("﻿", "").strip()
    return re.sub(r"\s+", " ", naam).casefold()


def _valideer_config():
    fouten, regels = [], {}
    for kol, waarde in KOLOM_REGELS.items():
        if not (isinstance(waarde, tuple) and len(waarde) == 2):
            fouten.append(f"{kol}: verwacht (regel, type)")
            continue
        regel, dtype = waarde
        try:
            groep = pandas_groep(dtype)
        except ValueError as e:
            fouten.append(f"{kol}: {e}")
            continue
        m = regel["methode"]
        if groep not in TOEGESTAAN[m]:
            fouten.append(f"{kol}: '{m}' kan niet bij type {dtype.strip()}")
        if m == "pseudo" and regel["domein"] not in DOMEINEN:
            fouten.append(f"{kol}: domein '{regel['domein']}' staat niet in DOMEINEN")
        regels[norm(kol)] = (regel, dtype.strip(), groep)
    if fouten:
        sys.exit("FOUT in KOLOM_REGELS:\n   " + "\n   ".join(fouten))
    return regels


KOLOM_REGELS_N = _valideer_config()
BEWAAR_N = {w.casefold() for w in BEWAAR_WAARDEN}


class BotsingFout(Exception):
    pass


class Pseudonimiseerder:
    """Mapping bestaat alleen in het geheugen en wordt nooit weggeschreven."""

    def __init__(self, sleutel: bytes, codelengte: int, min_cijfers: int):
        self._sleutel = sleutel
        self.codelengte = codelengte
        self.min_cijfers = min_cijfers
        self._omgekeerd = defaultdict(dict)     # domein -> {pseudoniem: origineel}

    def _digest(self, *delen: str) -> int:
        msg = "\x1f".join(delen).encode("utf-8")
        return int.from_bytes(hmac.new(self._sleutel, msg, hashlib.sha256).digest(), "big")

    def _registreer(self, domein, uit, origineel):
        vorige = self._omgekeerd[domein].get(uit)
        if vorige is not None and vorige != origineel:
            raise BotsingFout(
                f"Twee verschillende waarden in domein '{domein}' kregen hetzelfde pseudoniem. "
                f"Draai opnieuw (nieuwe willekeurige sleutel) of vergroot --codelengte.")
        self._omgekeerd[domein][uit] = origineel

    def tekst(self, domein: str, waarde: str) -> str:
        if waarde.strip().casefold() in BEWAAR_N:
            return waarde
        v = waarde.strip()
        d = self._digest("tekst", domein, v)
        code = "".join(CROCKFORD[(d >> (5 * i)) & 31] for i in range(self.codelengte))
        uit = f"{DOMEINEN.get(domein, domein)} {code}"
        self._registreer(domein, uit, v)
        return uit

    def geheel(self, domein: str, waarde: int) -> int:
        if waarde in (-1, -2, -3):
            return waarde
        d = self._digest("geheel", domein, str(waarde))
        n = self.min_cijfers
        uit = d % (9 * 10 ** (n - 1)) + 10 ** (n - 1)
        uit = -uit if waarde < 0 else uit
        self._registreer(domein, ("#", uit), waarde)
        return uit

    def aantallen(self):
        return {dom: len(m) for dom, m in self._omgekeerd.items()}

    def wis(self):
        self._omgekeerd.clear()
        self._sleutel = b""


# ------------------------------- bewerkingen per kolom -------------------------------

def _pseudo_kolom(col: pa.ChunkedArray, domein: str, ps: Pseudonimiseerder) -> pa.ChunkedArray:
    """Pseudonimiseer via de unieke waarden (snel, en per waarde altijd hetzelfde)."""
    t = col.type
    arr = col.combine_chunks()
    if pa.types.is_dictionary(t):
        woorden = arr.dictionary.to_pylist()
        nieuw = pa.array([None if w is None else ps.tekst(domein, w) for w in woorden],
                         type=t.value_type)
        return pa.chunked_array([pa.DictionaryArray.from_arrays(arr.indices, nieuw)], type=t)
    enc = arr.dictionary_encode()
    uniek = enc.dictionary.to_pylist()
    if arrow_groep(t) == "geheel":
        nieuw = [ps.geheel(domein, w) for w in uniek]
    else:
        nieuw = [ps.tekst(domein, w) for w in uniek]
    woordenboek = pa.array(nieuw, type=t)
    return pa.chunked_array([woordenboek.take(enc.indices)], type=t)


def _naar_numpy(col: pa.ChunkedArray):
    arr = col.combine_chunks()
    masker = arr.is_null().to_numpy(zero_copy_only=False)
    x = pc.fill_null(arr, 0).to_numpy(zero_copy_only=False).astype("float64")
    return arr, x, masker


def _terug(x, masker, t) -> pa.ChunkedArray:
    if pa.types.is_integer(t):
        x = np.rint(x).astype(t.to_pandas_dtype())
    return pa.chunked_array([pa.array(x, type=t, mask=masker if masker.any() else None)], type=t)


def rond_significant(x, n: int):
    """Rond af op n significante cijfers (half weg van nul). 0, NaN en inf blijven gelijk."""
    a = np.abs(x)
    ok = np.isfinite(x) & (a > 0)
    e = np.zeros(x.shape)
    with np.errstate(divide="ignore", invalid="ignore"):
        e[ok] = np.floor(np.log10(a[ok])) - (n - 1)
        # delen/vermenigvuldigen met een exacte macht van 10 voorkomt 0.30000000000000004
        m = np.where(e < 0, a * 10.0 ** (-e), a / 10.0 ** e)
        m = np.floor(m + 0.5)
        r = np.where(e < 0, m / 10.0 ** (-e), m * 10.0 ** e)
    return np.where(ok, np.sign(x) * r, x) + 0.0     # -0.0 -> 0.0


def _afronden_kolom(col: pa.ChunkedArray, factor: float) -> pa.ChunkedArray:
    _, x, masker = _naar_numpy(col)
    r = rond_significant(x / factor, SIGNIFICANTE_CIJFERS)
    return _terug(r, masker, col.type)


def _decimalen_kolom(col: pa.ChunkedArray, n: int, stats) -> pa.ChunkedArray:
    _, x, masker = _naar_numpy(col)
    with np.errstate(invalid="ignore"):
        r = np.sign(x) * np.floor(np.abs(x) * 10 ** n + 0.5) / 10 ** n
    r = np.where(np.isfinite(x), r, x) + 0.0          # NaN/inf ongemoeid, -0.0 -> 0.0
    stats["naar_nul"] = int(((x != 0) & (r == 0) & ~masker).sum())
    return _terug(r, masker, col.type)


def _significant_kolom(col: pa.ChunkedArray, n: int) -> pa.ChunkedArray:
    _, x, masker = _naar_numpy(col)
    return _terug(rond_significant(x, n), masker, col.type)


def bewerk_kolom(col, regel, ps, factor, stats):
    m = regel["methode"]
    if m == "behoud":
        return col
    if m == "leeg":
        return pa.chunked_array([pa.nulls(len(col), type=col.type)], type=col.type)
    if m == "pseudo":
        return _pseudo_kolom(col, regel["domein"], ps)
    if m == "afronden":
        return _afronden_kolom(col, factor)
    if m == "significant":
        return _significant_kolom(col, regel["n"])
    if m == "decimalen":
        return _decimalen_kolom(col, regel["n"], stats)
    raise ValueError(m)


def beschrijf(regel):
    m = regel["methode"]
    if m == "pseudo":
        return f"pseudoniem [{regel['domein']}]"
    if m == "afronden":
        return f"gedeeld door geheime factor, {SIGNIFICANTE_CIJFERS} sign. cijfers"
    if m == "significant":
        return f"afgerond op {regel['n']} sign. cijfers"
    if m == "decimalen":
        return f"afgerond op {regel['n']} decimalen"
    return "leeggemaakt (null)" if m == "leeg" else "ongewijzigd"


# ------------------------------- hoofdprogramma --------------------------------------

def controleer_schema(schema):
    """Koppel kolommen aan regels en controleer types. Stopt bij fouten."""
    plan, rapport, onbekend, typefout = [], [], [], []
    for veld in schema:
        naam = veld.name
        gevonden = KOLOM_REGELS_N.get(norm(naam))
        if gevonden is None:
            onbekend.append(naam)
            rapport.append(f"    {naam:<42} {str(veld.type):<16} <-- GEEN REGEL")
            continue
        regel, dtype, groep = gevonden
        echt = arrow_groep(veld.type)
        if echt != groep:
            typefout.append(f"{naam}: in KOLOM_REGELS '{dtype}' ({TYPE_NAAM[groep]}), "
                            f"in het bestand {veld.type} ({TYPE_NAAM[echt]})")
        elif regel["methode"] not in ("behoud", "leeg") and echt not in TOEGESTAAN[regel["methode"]]:
            typefout.append(f"{naam}: '{regel['methode']}' kan niet bij {veld.type}")
        plan.append((naam, regel))
        rapport.append(f"    {naam:<42} {dtype:<16} {beschrijf(regel)}")

    ontbrekend = set(KOLOM_REGELS_N) - {norm(v.name) for v in schema}
    if ontbrekend:
        print(f"  ! {len(ontbrekend)} kolom(men) uit KOLOM_REGELS komen niet in het bestand voor:")
        for k in sorted(ontbrekend):
            print(f"      {k}")
    if onbekend or typefout:
        print("\n".join(rapport))
        if onbekend:
            print(f"\nFOUT: {len(onbekend)} kolom(men) zonder regel in KOLOM_REGELS:")
            for k in onbekend:
                print(f"   {k}")
        if typefout:
            print(f"\nFOUT: {len(typefout)} kolom(men) met een ander type dan in KOLOM_REGELS:")
            for k in typefout:
                print(f"   {k}")
        sys.exit("Gestopt: er is niets geschreven. Pas KOLOM_REGELS aan en draai opnieuw.")
    return plan, rapport


def main():
    ap = argparse.ArgumentParser(description="Pseudonimiseer een parquet-bestand voor Power BI.")
    ap.add_argument("invoer", help="Het .parquet-bestand")
    ap.add_argument("-o", "--uitvoer", help="Standaard: dummy_<invoer>.parquet in dezelfde map")
    ap.add_argument("--controle", action="store_true",
                    help="Alleen schema, regels en types controleren; niets schrijven")
    ap.add_argument("--codelengte", type=int, default=TEKSTCODE_LENGTE)
    args = ap.parse_args()

    invoer = Path(args.invoer).expanduser().resolve()
    if not invoer.is_file():
        sys.exit(f"Bestand niet gevonden: {invoer}")
    uitpad = Path(args.uitvoer).expanduser().resolve() if args.uitvoer \
        else invoer.with_name(f"dummy_{invoer.name}")
    if uitpad == invoer:
        sys.exit("Uitvoerbestand mag niet gelijk zijn aan het invoerbestand.")
    rapportpad = uitpad.with_name(f"{uitpad.stem}_anonimisatie_rapport.txt")

    print(f"\nInvoer : {invoer}")
    pf = pq.ParquetFile(invoer)
    schema = pf.schema_arrow
    meta = pf.metadata
    compressie = meta.row_group(0).column(0).compression.lower() if meta.num_row_groups else "snappy"
    print(f"         {meta.num_rows:,}".replace(",", ".") +
          f" rijen, {len(schema)} kolommen, compressie {compressie}")

    plan, rapport = controleer_schema(schema)
    print("Alle kolommen hebben een regel en het juiste type.")
    if args.controle:
        print("\n(controle-modus: er is niets geschreven)\n")
        print("\n".join(rapport))
        return

    print(f"Uitvoer: {uitpad}\n")
    start = time.time()
    tabel = pf.read()

    # Willekeurige sleutel, alleen in het geheugen; wordt nergens opgeslagen of getoond.
    ps = Pseudonimiseerder(secrets.token_bytes(32), args.codelengte, GETAL_MIN_CIJFERS)
    # Willekeurige deelfactor (niet geheel), alleen in het geheugen; nergens opgeslagen of getoond.
    factor = FACTOR_MIN + secrets.randbelow(10 ** 9) / 10 ** 9 * (FACTOR_MAX - FACTOR_MIN)
    kolommen, waarschuwingen = [], []
    try:
        for naam, regel in plan:
            col = tabel.column(naam)
            stats = {}
            nieuw = bewerk_kolom(col, regel, ps, factor, stats)
            if not nieuw.type.equals(col.type) or len(nieuw) != len(col):
                sys.exit(f"Interne fout: type of lengte van '{naam}' veranderd.")
            if stats.get("naar_nul"):
                waarschuwingen.append(f"{naam}: {stats['naar_nul']:,}".replace(",", ".") +
                                      " waarden <> 0 zijn door afronden 0 geworden")
            kolommen.append(nieuw)
            if regel["methode"] != "behoud":
                print(f"  - {naam:<42} {beschrijf(regel)}")
    except BotsingFout as e:
        sys.exit(f"\nFOUT: {e}")

    uit = pa.Table.from_arrays(kolommen, schema=schema)   # zelfde schema + pandas-metadata
    uitpad.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(uit, uitpad, compression=compressie)

    # Controle: schema en aantal rijen exact gelijk aan de invoer
    terug = pq.ParquetFile(uitpad)
    schema_ok = terug.schema_arrow.equals(schema, check_metadata=True)
    rijen_ok = terug.metadata.num_rows == meta.num_rows
    if not (schema_ok and rijen_ok):
        sys.exit("FOUT: schema of aantal rijen van de uitvoer wijkt af van de invoer.")
    duur = time.time() - start

    aantallen = ps.aantallen()
    ps.wis()   # tijdelijke mapping uit het geheugen halen
    del factor
    del tabel, uit, kolommen

    print("\n" + "=" * 78)
    print(f"{meta.num_rows:,} rijen in {duur:.1f}s".replace(",", "."))
    print("Schemacontrole: kolommen, volgorde en datatypes zijn gelijk aan de invoer.")
    for w in waarschuwingen:
        print(f"  ! {w}")

    dom_txt = "\n".join(f"    {d:<24} {n:>10,} unieke waarden".replace(",", ".")
                        for d, n in sorted(aantallen.items())) or "    -"
    rapportpad.write_text(
        "Anonimisatierapport (bevat geen data)\n"
        "=====================================\n"
        f"Bestand           : {uitpad.name}\n"
        f"Gemaakt op        : {time.strftime('%Y-%m-%d %H:%M')}\n"
        f"Rijen             : {meta.num_rows:,}\n".replace(",", ".") +
        f"Kolommen          : {len(schema)}\n"
        "Schemacontrole    : kolommen, volgorde en datatypes gelijk aan de invoer\n"
        "\nMethode\n"
        "  Pseudoniemen: HMAC-SHA256 met een willekeurige sleutel per run; sleutel en mapping\n"
        "  zijn nergens opgeslagen en niet terug te rekenen. Zelfde waarde binnen een domein\n"
        "  = zelfde pseudoniem. Tekst -> 'Voorvoegsel XXXXXXXX', geheel getal -> getal van\n"
        f"  {GETAL_MIN_CIJFERS} cijfers. Null blijft null.\n"
        "  Afronden: eerst gedeeld door een geheime, willekeurige factor (per run gekozen,\n"
        "  nergens opgeslagen; voor alle afgeronde kolommen dezelfde), daarna afgerond op\n"
        f"  {SIGNIFICANTE_CIJFERS} significante cijfers. Absolute waarden kloppen dus niet; verhoudingen,\n"
        "  aandelen en trends wel (bij benadering). Teken blijft, 0 blijft 0.\n"
        "  Afronden op decimalen / significante cijfers: alleen afgerond, niet gedeeld.\n"
        "  Let op: rijen worden los afgerond, dus totalen wijken iets af.\n"
        "  Leeggemaakte kolommen zijn volledig null (type blijft gelijk).\n"
        "\nPer kolom (naam, type, bewerking)\n" + "\n".join(rapport) + "\n"
        "\nPseudoniemdomeinen\n" + dom_txt + "\n"
        + ("\nWaarschuwingen\n" + "\n".join(f"    {w}" for w in waarschuwingen) + "\n"
           if waarschuwingen else ""),
        encoding="utf-8")

    print(f"Rapport : {rapportpad}")
    print(f"Klaar. Geanonimiseerd bestand: {uitpad}\n")


if __name__ == "__main__":
    main()
