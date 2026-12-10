"""Block 3, step C1 of C1-C5: read the bounded spend file, fix dtypes, drop PII.

Writes a step parquet so C2-C5 never depend on notebook state. No rows are
filtered: row count and amount are checked against the input before writing.
"""
from __future__ import annotations

import argparse, hashlib, json, logging, os, sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from dotenv import load_dotenv
load_dotenv()
import pandas as pd

LOGGER = logging.getLogger("spend.clean.c1")

COL_AMOUNT = "Wrd./versl.val."
COL_BOOKING_DATE = "Boek.datum"
COL_COST_TYPE = "Kost.soort"
COL_COUNTER_ACCOUNT = "Tegenrek."
COL_ARTICLE = "Artikel"
COL_POSITION = "Pos"
COL_UNSPSC = "UNSPSC"
COL_PURCHASE_DOC = "Ink.doc."

# Source label -> English derived code column (the source column stays untouched)
CODE_COLUMNS = {
    COL_COUNTER_ACCOUNT: "counter_account_code",
    COL_ARTICLE: "article_code",
    COL_POSITION: "position_code",
    COL_UNSPSC: "unspsc_code",
}

PII_COLUMNS = ("Budgethoudernaam", "Budgethouderemailadres")
CONTACT_PATTERN = r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|\+?\d[\d\s\-]{8,}\d"
CSV_OUT = {"sep": ";", "encoding": "utf-8-sig", "index": False}
HEADER_ROWS = 1  # Excel row 1 is the header, so data row n sits at sheet row n+1

INPUT_PARQUET = Path(r"C:\Users\ian_a\Projects\UMCG-scope3\01_eda_inkoop\02_afbakenen\output") / f"bounded_spend_{os.getenv("REPORTING_YEAR")}.parquet"
OUTPUT_DIR = Path(r"C:\Users\ian_a\Projects\UMCG-scope3\01_eda_inkoop\03_cleaning\output")


@dataclass(frozen=True)
class Totals:
    """Row count and net amount, used as the integrity baseline."""

    rows: int
    net: float

    @classmethod
    def of(cls, df: pd.DataFrame) -> "Totals":
        amount = pd.to_numeric(df[COL_AMOUNT], errors="coerce")
        return cls(rows=len(df), net=float(amount.sum()))

    def as_dict(self) -> dict[str, float | int]:
        return {"rows": self.rows, "net_eur": round(self.net, 2)}


def file_digest(path: Path) -> str:
    """SHA-256 of a file, so a rerun can be compared."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def require_columns(df: pd.DataFrame, columns: tuple[str, ...]) -> None:
    """Fail before touching anything if a column the step depends on is absent."""
    missing = [name for name in columns if name not in df.columns]
    if missing:
        raise KeyError(f"Input lacks columns required by C1: {missing}")
    LOGGER.info("Required columns present: %d of %d", len(columns), len(columns))


def add_source_row(df: pd.DataFrame) -> pd.DataFrame:
    """Keep a pointer to the original Excel row for traceability.

    Only valid when the parquet was written in source order; that is checked,
    not assumed. The column is internal: it allows re-identification, so it
    never goes into a shared export.
    """
    if df.index.has_duplicates:
        raise ValueError("Input index has duplicates; bron_rij would be ambiguous")
    if not df.index.is_monotonic_increasing:
        LOGGER.warning("Input index is not increasing; bron_rij may not match the Excel row")

    out = df.copy()
    out.insert(0, "bron_rij", out.index + HEADER_ROWS + 1)
    LOGGER.info("bron_rij: %d .. %d", int(out["bron_rij"].min()), int(out["bron_rij"].max()))
    return out


def parse_booking_date(series: pd.Series, year: int) -> pd.Series:
    """Parse dd.mm.yyyy strictly and flag (never drop) rows outside the year."""
    raw = series.astype("string")
    parsed = pd.to_datetime(raw, format="%d.%m.%Y", errors="coerce")

    broken = parsed.isna() & raw.notna()
    if broken.any():
        sample = raw[broken].head(5).tolist()
        raise ValueError(f"{int(broken.sum())} booking dates do not match dd.mm.yyyy, e.g. {sample}")

    LOGGER.info(
        "Booking dates parsed: %d | %s .. %s",
        int(parsed.notna().sum()), parsed.min().date(), parsed.max().date(),
    )
    outside = parsed.dt.year.ne(year)
    LOGGER.info("Rows outside reporting year %d: %d (flagged, not dropped)", year, int(outside.sum()))
    return parsed


def cast_codes(df: pd.DataFrame) -> pd.DataFrame:
    """Add a numeric code column per source code, keeping the source as text.

    Tegenrek. holds both creditor numbers and cost-type descriptions, so a plain
    astype('Int64') would raise. Non-numeric values are counted, not guessed.
    """
    out = df.copy()
    for source, derived in CODE_COLUMNS.items():
        raw = out[source]
        numeric = pd.to_numeric(raw, errors="coerce")
        non_numeric = numeric.isna() & raw.notna()
        out[derived] = numeric.astype("Int64")
        out[source] = raw.astype("string")
        LOGGER.info(
            "%s: %d filled, %d non-numeric (kept as text), %d empty",
            source,
            int(raw.notna().sum()),
            int(non_numeric.sum()),
            int(raw.isna().sum()),
        )

    purchase_doc = out[COL_PURCHASE_DOC]
    out[COL_PURCHASE_DOC] = (
        purchase_doc.astype("string").str.replace(r"\.0$", "", regex=True).str.strip()
    )
    LOGGER.info("%s: %d filled", COL_PURCHASE_DOC, int(purchase_doc.notna().sum()))
    return out


def drop_pii(df: pd.DataFrame) -> pd.DataFrame:
    """Remove the budget-holder columns and prove nothing contact-like remains."""
    present = [column for column in PII_COLUMNS if column in df.columns]
    absent = [column for column in PII_COLUMNS if column not in df.columns]
    if absent:
        LOGGER.warning("PII columns already absent: %s", absent)

    out = df.drop(columns=present, errors="ignore")
    LOGGER.info("PII columns dropped: %s", present)
    return out


def cast_text(df: pd.DataFrame) -> pd.DataFrame:
    """Cast object columns to string, leaving numbers, dates and flags alone."""
    out = df.copy()
    protected = set(out.select_dtypes(include=["number", "bool"]).columns)
    cast = 0
    for column in out.columns:
        if column in protected or pd.api.types.is_datetime64_any_dtype(out[column]):
            continue
        out[column] = out[column].astype("string")
        cast += 1
    LOGGER.info("Text columns cast to string: %d", cast)
    return out


def scan_free_text(df: pd.DataFrame) -> None:
    """Report how many contact-like values remain per text column (counts only).

    No values are logged: the check must not itself become a leak.
    """
    suspicious: dict[str, int] = {}
    for column in df.columns:
        if df[column].dtype != "string":
            continue
        hits = int(df[column].str.contains(CONTACT_PATTERN, na=False).sum())
        if hits:
            suspicious[str(column)] = hits

    if suspicious:
        LOGGER.warning("Contact-like values still present: %s", suspicious)
    else:
        LOGGER.info("No email or phone patterns found in text columns")


def write_parquet(df: pd.DataFrame, path: Path, compression: str = "snappy") -> Path:
    """Write atomically, so a crash never leaves a half file for the next step."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    df.to_parquet(temp, index=False, engine="pyarrow", compression=compression) #type: ignore
    temp.replace(path)
    LOGGER.info(
        "Parquet: %s | %d rows x %d columns | %.1f MB",
        path.name, df.shape[0], df.shape[1], path.stat().st_size / 1_000_000,
    )
    return path


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Cleaning step C1 of C1-C5.")
    parser.add_argument("--input", type=Path, default=INPUT_PARQUET, help="bounded parquet from block 2")
    parser.add_argument("--out-dir", type=Path, default=OUTPUT_DIR, help="output folder for this step")
    parser.add_argument(
        "--year",
        type=int,
        default=int(os.getenv("REPORTING_YEAR", "2025")),
        help="reporting year, used for the date check and file names only",
    )
    parser.add_argument("--log-level", default="INFO", choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=args.log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    df = pd.read_parquet(args.input)
    LOGGER.info("Loaded %s: %d rows x %d columns", args.input.name, df.shape[0], df.shape[1])
    require_columns(df, (COL_AMOUNT, COL_BOOKING_DATE, COL_COST_TYPE, *CODE_COLUMNS))

    baseline = Totals.of(df)

    df = add_source_row(df)
    df[COL_BOOKING_DATE] = parse_booking_date(df[COL_BOOKING_DATE], args.year)
    df["buiten_rapportagejaar"] = df[COL_BOOKING_DATE].dt.year.ne(args.year).fillna(False)
    df = cast_codes(df)
    df = drop_pii(df)
    df = cast_text(df)
    scan_free_text(df)

    after = Totals.of(df)
    if after.rows != baseline.rows or abs(after.net - baseline.net) > 0.01:
        raise ValueError(f"Integrity broken: {baseline.as_dict()} -> {after.as_dict()}")
    LOGGER.info("Integrity OK: %s (unchanged)", after.as_dict())

    args.out_dir.mkdir(parents=True, exist_ok=True)
    parquet_path = write_parquet(df, args.out_dir / f"c1_typed_{args.year}.parquet")

    dtypes = pd.DataFrame(
        {"column": df.columns.astype(str), "dtype": [str(d) for d in df.dtypes]}
    )
    dtypes.to_csv(args.out_dir / f"c1_dtypes_{args.year}.csv", **CSV_OUT)

    metadata = {
        "step": "C1",
        "reporting_year": args.year,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "input": {"name": args.input.name, "sha256": file_digest(args.input)},
        "output": {"name": parquet_path.name, "sha256": file_digest(parquet_path)},
        "totals": after.as_dict(),
        "rows_outside_year": int(df["buiten_rapportagejaar"].sum()),
        "non_numeric_codes": {
            derived: int(df[derived].isna().sum()) for derived in CODE_COLUMNS.values()
        },
        "fields_sent_outside": [],  # no API or LLM call in this step
    }
    (args.out_dir / f"c1_metadata_{args.year}.json").write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    LOGGER.info("Rows out: %d (none dropped)", len(df))
    return 0


if __name__ == "__main__":
    sys.exit(main())
