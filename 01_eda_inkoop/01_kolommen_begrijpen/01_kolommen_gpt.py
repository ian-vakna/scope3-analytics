"""Block 1 of 4: load, clean and profile the SAP spend export (dataset 3).

Later blocks: booking date + DocSrt profiling (2), bounding via cost type (3),
lab-list overlap (4). Source labels stay verbatim; derived names are English.
"""
from __future__ import annotations

import argparse
import io, logging, os, sys
from dataclasses import dataclass
from pathlib import Path

import msoffcrypto
import pandas as pd
from dotenv import load_dotenv
load_dotenv()

LOGGER = logging.getLogger("spend.eda")

# --- source column labels, verbatim from the SAP export -------------------
COL_AMOUNT = "Wrd./versl.val."
COL_BOOKING_DATE = "Boek.datum"
COL_DOC_TYPE = "DocSrt"
COL_SUPPLIER = "Lev naam"
COL_ARTICLE = "Artikel"
COL_QUANTITY = "Totl. ingev. hoevh."

REQUIRED_COLUMNS = (COL_AMOUNT, COL_BOOKING_DATE, COL_DOC_TYPE)

PADEN = Path(r"C:\Users\ian_a\Projects\UMCG-scope3\01_eda_inkoop\paden.py")

OUTPUT_DIR = Path(r"C:\Users\ian_a\Projects\UMCG-scope3\01_eda_inkoop\01_kolommen_begrijpen\output")

import hashlib
import json
from datetime import datetime, timezone

CSV_OUT = {"sep": ";", "encoding": "utf-8-sig", "index": False}


@dataclass(frozen=True)
class Settings:
    """Runtime settings. Nothing that changes per year lives in the code."""

    input_path: Path
    password_env: str
    sheet_name: int | str = 0
    reporting_year: int = 2025


def default_input_path() -> Path:
    """Resolve the encrypted export through the project config module."""
    sys.path.insert(0, str(PADEN.parent))
    from paden import INKOOP_RUW  # noqa: PLC0415  (config lives outside the package)

    return Path(INKOOP_RUW)


def load_spend_export(path: Path, password: str, sheet_name: int | str = 0) -> pd.DataFrame:
    """Decrypt an msoffcrypto-protected workbook and return it as a DataFrame."""
    buffer = io.BytesIO()
    with path.open("rb") as handle:
        office_file = msoffcrypto.OfficeFile(handle)
        office_file.load_key(password=password)
        office_file.decrypt(buffer)
    buffer.seek(0)  # openpyxl reads from the current stream position
    df = pd.read_excel(buffer, engine="openpyxl", sheet_name=sheet_name)
    LOGGER.info("Loaded %s: %d rows x %d columns", path.name, df.shape[0], df.shape[1])
    return df


def clean_column_labels(df: pd.DataFrame) -> pd.DataFrame:
    """Strip padding, collapse whitespace and reject duplicate labels."""
    renamed: list[tuple[str, str]] = []
    cleaned: list[str] = []
    for label in df.columns:
        new_label = " ".join(str(label).replace("\xa0", " ").split())
        cleaned.append(new_label)
        if new_label != str(label):
            renamed.append((str(label), new_label))

    out = df.copy()
    out.columns = cleaned
    for old, new in renamed:
        LOGGER.info("Column renamed: %r -> %r", old, new)

    duplicates = out.columns[out.columns.duplicated()].unique().tolist()
    if duplicates:
        raise ValueError(f"Duplicate column labels after cleaning: {duplicates}")
    LOGGER.info("Columns before/after cleaning: %d / %d", len(df.columns), len(out.columns))
    return out


def validate_schema(df: pd.DataFrame) -> None:
    """Fail fast on missing columns and report non-numeric amounts."""
    missing = [name for name in REQUIRED_COLUMNS if name not in df.columns]
    if missing:
        raise KeyError(f"Required columns absent from the export: {missing}")

    amount = pd.to_numeric(df[COL_AMOUNT], errors="coerce")
    non_numeric = int(amount.isna().sum() - df[COL_AMOUNT].isna().sum())
    LOGGER.info(
        "Amount column: %d non-numeric values, %d missing values of %d rows",
        non_numeric,
        int(df[COL_AMOUNT].isna().sum()),
        len(df),
    )

def normalise_amount(df: pd.DataFrame) -> pd.DataFrame:
    """Coerce the amount to float and flag (never drop) missing values."""
    raw = df[COL_AMOUNT]
    amount = pd.to_numeric(raw, errors="coerce")
    broken = amount.isna() & raw.notna()
    if broken.any():
        raise ValueError(f"{int(broken.sum())} amount values are not numeric; fix the source first")

    out = df.copy()
    out[COL_AMOUNT] = amount
    out["amount_missing"] = raw.isna()
    LOGGER.info(
        "Amount: %d rows, %d missing (flagged, not dropped)", len(out), int(raw.isna().sum())
    )
    return out


def cast_text_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Parquet rejects mixed object columns; cast every non-numeric column explicitly."""
    out = df.copy()
    numeric = set(out.select_dtypes(include=["number", "bool"]).columns)
    for column in out.columns:
        if column in numeric or pd.api.types.is_datetime64_any_dtype(out[column]):
            continue
        out[column] = out[column].astype("string")
    return out


def file_digest(path: Path) -> str:
    """SHA-256 of a file, recorded so a rerun can be compared."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_parquet(df: pd.DataFrame, path: Path, compression: str = "snappy") -> Path:
    """Write atomically: temp file next to the target, then replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    df.to_parquet(temp, index=False, engine="pyarrow", compression=compression) #type: ignore
    temp.replace(path)
    size_mb = path.stat().st_size / 1_000_000
    LOGGER.info(
        "Parquet: %s | %d rows x %d columns | %.1f MB",
        path.name, df.shape[0], df.shape[1], size_mb
    )
    return path


def write_run_metadata(
    df: pd.DataFrame, parquet_path: Path, source_path: Path, year: int, out_path: Path
) -> Path:
    """Sidecar JSON: what went in and what came out, so a rerun can be compared."""
    metadata = {
        "reporting_year": year,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": {"name": source_path.name, "sha256": file_digest(source_path)},
        "output": {"name": parquet_path.name, "sha256": file_digest(parquet_path)},
        "rows": int(len(df)),
        "columns": int(df.shape[1]),
        "dtypes": {str(column): str(dtype) for column, dtype in df.dtypes.items()},
        "amount_total_eur": round(float(df[COL_AMOUNT].sum()), 2),
        "amount_missing": int(df["amount_missing"].sum()),
    }
    out_path.write_text(json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8")
    LOGGER.info("Metadata: %s", out_path.name)
    return out_path



def profile_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Per column: dtype, completeness and cardinality."""
    profile = pd.DataFrame(
        {
            "dtype": df.dtypes.astype(str),
            "non_null": df.notna().sum(),
            "missing": df.isna().sum(),
            "missing_pct": (df.isna().mean() * 100).round(1),
            "unique": df.nunique(dropna=True),
        }
    )
    profile.index.name = "column"
    return profile


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Clean and profile the SAP spend export (block 1 of 4).")
    parser.add_argument("--input", type=Path, default=default_input_path(), help="encrypted export (.xlsx)")
    parser.add_argument("--out-dir", type=Path, default=OUTPUT_DIR, help="output folder for parquet, profile, metadata")
    parser.add_argument(
        "--year",
        type=int,
        default=int(os.getenv("REPORTING_YEAR", "2025")),
        help="reporting year, used in file names only",
    )
    parser.add_argument("--describe", action="store_true", help="also log describe(include='all')")
    parser.add_argument("--log-level", default="INFO", choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=args.log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    password = os.getenv("SPEND_WW")
    if not password:
        raise RuntimeError("SPEND_WW is not set; export it in the shell or load it from .env")

    settings = Settings(input_path=args.input or default_input_path(), password_env=password, reporting_year=args.year)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    LOGGER.info("Reporting year %d | input %s | out %s", settings.reporting_year, settings.input_path, args.out_dir)

    df = load_spend_export(settings.input_path, password, settings.sheet_name)
    df = clean_column_labels(df)
    validate_schema(df)
    df = normalise_amount(df)
    df = cast_text_columns(df)

    profile = profile_columns(df)
    profile.to_csv(args.out_dir / f"profile_columns_{settings.reporting_year}.csv", **CSV_OUT)
    LOGGER.info("Column profile:\n%s", profile.to_string())
    LOGGER.info(
        "Missing-value policy: amount -> numeric, flagged in amount_missing; "
        "booking date/quantity/article/supplier/order -> kept and flagged downstream, never dropped"
    )
    if args.describe:
        LOGGER.info("Describe:\n%s", df.describe(include="all").T.to_string())

    parquet_path = write_parquet(df, args.out_dir / f"spend_{settings.reporting_year}.parquet")
    write_run_metadata(df, parquet_path, settings.input_path, settings.reporting_year,
                       args.out_dir / f"metadata_{settings.reporting_year}.json")

    LOGGER.info("Rows out: %d (no filtering in this block)", len(df))
    return 0


if __name__ == "__main__":
    sys.exit(main())
