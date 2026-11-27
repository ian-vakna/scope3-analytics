from pathlib import Path

def vind_projectmap(start: Path = Path.cwd(), kenmerk: str = "00_raw") -> Path:
    for map_ in [start.resolve(), *start.resolve().parents]:
        if (map_ / kenmerk).is_dir():
            return map_
    raise FileNotFoundError(f"Geen map '{kenmerk}' gevonden boven {start.resolve()}")

ROOT       = vind_projectmap()
RAW        = ROOT / "00_raw"
EDA        = ROOT / "01_eda_inkoop"
INKOOP_RUW    = RAW / "Totaalbestand spend 2025 - beveiligd.xlsx"
AFBAKENEN  = EDA / "02_afbakenen"
SPEND_AFGEBAKEND = AFBAKENEN / "spend_afgebakend_2025.parquet"
CLEANING = EDA / "03_cleaning"