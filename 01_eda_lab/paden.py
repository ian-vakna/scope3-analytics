from pathlib import Path

def vind_projectmap(start: Path = Path.cwd(), kenmerk: str = "00_raw") -> Path:
    for map_ in [start.resolve(), *start.resolve().parents]:
        if (map_ / kenmerk).is_dir():
            return map_
    raise FileNotFoundError(f"Geen map '{kenmerk}' gevonden boven {start.resolve()}")

ROOT       = vind_projectmap()
RAW        = ROOT / "00_raw"
EDA        = ROOT / "01_eda_lab"
LAB_RUW    = RAW / "Output_LabDisposables_final_060826_UMCG2024.xlsx"
AFBAKENEN  = EDA / "02_afbakenen"
CLEANING = EDA / "03_cleaning"