"""Block 3, steps C3 and C2: amount corrections, storno flags and VAT.

Run order is enforced because it changes the outcome:
  1. apply_corrections   -> bedrag_gecorrigeerd  (Wrd./versl.val. stays untouched)
  2. flag_storno_pairs   -> storno_paar          (on the corrected amount)
  3. flag_negative_net   -> netto_negatief       (on the corrected amount)
  4. apply_vat           -> bedrag_excl_btw      (only where the table confirms it)

No rows are added or removed. Every stage logs rows and amount in and out, and a
metadata sidecar records hashes so two runs can be compared. No API or LLM call
happens here: nothing leaves the premises in this step.
"""
from __future__ import annotations

import argparse, hashlib, json, logging, os, sys
from numbers import Real
from datetime import datetime, timezone
from pathlib import Path
from dotenv import load_dotenv
load_dotenv()

import numpy as np
import pandas as pd

LOGGER = logging.getLogger("spend.clean.amounts")

COL_AMOUNT = "Wrd./versl.val."
COL_BOOKING_DATE = "Boek.datum"
COL_COST_TYPE = "Kost.soort"
COL_SUPPLIER = "Lev naam"
COL_DESCRIPTION = "Omschrijving"
COL_PURCHASE_DOC = "Ink.doc."
COL_THEME = "thema"

CORRECTED = "bedrag_gecorrigeerd"
CALC_AMOUNT = "bedrag_excl_btw"

CORRECTION_COLUMNS = (
    "ink_doc", "omschrijving", "boek_datum",
    "bedrag_origineel", "bedrag_gecorrigeerd", "reden",
)
VAT_COLUMNS = ("thema", "btw_tarief", "status", "toepassen", "bron")
CSV_IN = {"sep": ";", "encoding": "utf-8-sig"}
CSV_OUT = {"sep": ";", "encoding": "utf-8-sig", "index": False}
TOLERANCE_EUR = 0.01
PAIR_COLUMNS = ("storno_paar", "netto_negatief")
HELPER_COLUMNS = ("_cents_abs", "_sign", "_lev_key", "_cost_key", "_rank", "_paired")

INPUT_PARQUET = Path(r"C:\Users\ian_a\Projects\UMCG-scope3\01_eda_inkoop\03_cleaning\output") / f"c1_typed_{os.getenv("REPORTING_YEAR")}.parquet"
OUTPUT_DIR = Path(r"C:\Users\ian_a\Projects\UMCG-scope3\01_eda_inkoop\03_cleaning\output")

CORRECTION_MAPPING = Path(r"C:\Users\ian_a\Projects\UMCG-scope3\01_eda_inkoop\03_cleaning\correcties_bedrag.csv")
VAT_TABLE = Path(r"C:\Users\ian_a\Projects\UMCG-scope3\01_eda_inkoop\03_cleaning\btw_tabel.csv")


# --- shared helpers -------------------------------------------------------
def file_digest(path: Path) -> str:
    """SHA-256 of a file, so a rerun can be compared with the first."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def stage_log(label: str, df: pd.DataFrame, column: str) -> None:
    """One line per stage: rows in, rows out, amount total."""
    amount = pd.to_numeric(df[column], errors="coerce")
    LOGGER.info(
        "%s: %d rows | %s total %.2f | %d missing amounts",
        label, len(df), column, float(amount.sum()), int(amount.isna().sum()),
    )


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


# --- C3.1: corrections ----------------------------------------------------
def read_corrections(path: Path) -> pd.DataFrame:
    """Load the correction table and reject anything unusable."""
    corrections = pd.read_csv(path, **CSV_IN, dtype={"ink_doc": "string"}) #type: ignore
    corrections.columns = [str(column).strip() for column in corrections.columns]

    missing = set(CORRECTION_COLUMNS) - set(corrections.columns)
    if missing:
        raise ValueError(f"Corrections file lacks columns: {sorted(missing)}")

    corrections["boek_datum"] = pd.to_datetime(corrections["boek_datum"], errors="coerce")
    if corrections["boek_datum"].isna().any():
        raise ValueError("Corrections file has an unparsable boek_datum")

    for column in ("bedrag_origineel", "bedrag_gecorrigeerd"):
        corrections[column] = pd.to_numeric(corrections[column], errors="coerce")
        if corrections[column].isna().any():
            raise ValueError(f"Corrections file has a non-numeric {column}")

    if corrections["reden"].isna().any():
        raise ValueError("Every correction needs a reden")

    duplicate = corrections.duplicated(subset=["ink_doc", "omschrijving", "boek_datum"])
    if duplicate.any():
        raise ValueError("The same row appears twice in the corrections file")

    effect = float((corrections["bedrag_gecorrigeerd"] - corrections["bedrag_origineel"]).sum())
    LOGGER.info("Corrections: %d rules, total effect %.2f", len(corrections), effect)
    return corrections


def apply_corrections(df: pd.DataFrame, corrections: pd.DataFrame) -> pd.DataFrame:
    """Replace the amount on exactly one matched row per correction.

    The match is compound (document, description, date, original amount) and the
    hit count must be exactly one: zero or several matches raise instead of
    silently skipping or scattering the correction. The source amount column is
    never modified, so reconciliation with the ledger stays possible.
    """
    out = df.copy()
    source_amount = pd.to_numeric(out[COL_AMOUNT], errors="coerce")
    out[CORRECTED] = source_amount
    out["correctie_id"] = pd.NA
    out["correctie_reden"] = pd.NA

    purchase_doc = out[COL_PURCHASE_DOC].astype("string").str.strip()
    description = out[COL_DESCRIPTION].astype("string").str.strip()
    booking_date = pd.to_datetime(out[COL_BOOKING_DATE], errors="coerce")

    for number, rule in enumerate(corrections.itertuples(index=False), start=1):
        original_amount = rule.bedrag_origineel
        if not isinstance(original_amount, Real):
            raise ValueError(
                f"Invalid bedrag_origineel in correction {number}: "
                f"{original_amount!r}"
            )
        mask = (
            purchase_doc.eq(str(rule.ink_doc)).fillna(False)
            & description.eq(str(rule.omschrijving)).fillna(False)
            & booking_date.eq(pd.Timestamp(str(rule.boek_datum))).fillna(False)
            & source_amount.sub(float(original_amount)).abs().lt(TOLERANCE_EUR).fillna(False)
        )
        hits = int(mask.sum())
        if hits != 1:
            raise ValueError(
                f"Correction {number} ({rule.ink_doc} / {rule.omschrijving}) "
                f"matches {hits} rows, expected exactly 1"
            )
        if out.loc[mask, "correctie_id"].notna().any():
            raise ValueError(f"Correction {number} targets a row already corrected earlier")

        correction_id = f"C{number:03d}"
        corrected_amount = rule.bedrag_gecorrigeerd
        if not isinstance(corrected_amount, Real):
            raise ValueError(
                f"Invalid bedrag_origineel in correction {number}: "
                f"{corrected_amount!r}"
            )
        out.loc[mask, CORRECTED] = float(corrected_amount)
        out.loc[mask, "correctie_id"] = correction_id
        out.loc[mask, "correctie_reden"] = str(rule.reden)
        LOGGER.info(
            "Correction %s: %.2f -> %.2f (effect %.2f) | %s",
            correction_id, float(original_amount), float(corrected_amount),
            float(corrected_amount) - float(original_amount), str(rule.reden),
        )

    effect = float(out[CORRECTED].sum() - source_amount.sum())
    LOGGER.info(
        "Corrections total: %d rules | effect %.2f | source %.2f -> corrected %.2f",
        len(corrections), effect, source_amount.sum(), out[CORRECTED].sum(),
    )
    return out


# --- C3.2: storno pairs ---------------------------------------------------
def flag_storno_pairs(df: pd.DataFrame) -> pd.DataFrame:
    """Flag plus/minus rows that cancel out for the same supplier, cost type, amount.

    Amounts are compared in whole cents, so a one-cent difference is never treated
    as a pair. The flag is verified per group: every flagged group must sum to zero,
    which a global total of zero would not prove.
    """
    if not df.index.is_unique:
        raise ValueError("Index must be unique to flag pairs positionally")

    out = df.drop(columns=[c for c in PAIR_COLUMNS if c in df.columns]).copy()

    amount = pd.to_numeric(out[CORRECTED], errors="coerce")
    cents = (amount * 100).round(0)
    out["_cents_abs"] = cents.abs()
    out["_sign"] = np.sign(np.nan_to_num(cents.to_numpy(), nan=0.0)).astype("int8")
    out["_lev_key"] = out[COL_SUPPLIER].astype("string").fillna("<<leeg>>")
    out["_cost_key"] = out[COL_COST_TYPE].astype("string").fillna("<<leeg>>")
    keys = ["_lev_key", "_cost_key", "_cents_abs"]

    usable = out["_cents_abs"].notna() & out["_sign"].ne(0)
    plus = out.loc[usable & out["_sign"].gt(0)].groupby(keys, observed=True).size().rename("plus")
    minus = out.loc[usable & out["_sign"].lt(0)].groupby(keys, observed=True).size().rename("minus")
    pairs = pd.concat([plus, minus], axis=1).fillna(0)
    pairs["pairs"] = pairs[["plus", "minus"]].min(axis=1).astype("int64")

    ordered = out.loc[usable].sort_values(COL_BOOKING_DATE, kind="mergesort")
    ordered["_rank"] = ordered.groupby(keys + ["_sign"], observed=True).cumcount()
    ordered["_paired"] = ordered["_rank"].lt(
        ordered.join(pairs["pairs"], on=keys, how="left")["pairs"].fillna(0)
    )

    out["storno_paar"] = False
    out.loc[ordered.index[ordered["_paired"]], "storno_paar"] = True

    flagged = out.loc[out["storno_paar"]]
    residual = flagged.groupby(keys, observed=True)[CORRECTED].sum()
    broken = residual[residual.abs() > TOLERANCE_EUR]
    if len(broken):
        raise ValueError(
            f"{len(broken)} flagged groups do not offset; first offenders: "
            f"{broken.head(5).round(2).to_dict()}"
        )

    LOGGER.info(
        "Storno pairs: %d rows flagged | sum %.2f | %d groups verified to zero",
        int(out["storno_paar"].sum()), float(flagged[CORRECTED].sum()), len(residual),
    )
    return out.drop(columns=[c for c in HELPER_COLUMNS if c in out.columns])


# --- C3.3: negative net combinations --------------------------------------
def flag_negative_net(df: pd.DataFrame) -> pd.DataFrame:
    """Flag rows whose supplier x cost-type combination is negative after netting.

    Such a combination yields negative emissions once multiplied by a factor and
    distorts the hotspot ranking; the flag makes them findable without removing
    the amount, so the total stays reconciliable.
    """
    out = df.drop(columns=["netto_negatief"] if "netto_negatief" in df.columns else []).copy()
    out["_lev_key"] = out[COL_SUPPLIER].astype("string").fillna("<<leeg>>")
    out["_cost_key"] = out[COL_COST_TYPE].astype("string").fillna("<<leeg>>")
    keys = ["_lev_key", "_cost_key"]

    combination = (
        out.groupby(keys, observed=True)[CORRECTED]
        .agg(rows="size", net="sum")
        .reset_index()
    )
    negative = combination.loc[combination["net"] < 0]
    out["netto_negatief"] = pd.MultiIndex.from_frame(
        out[keys]
    ).isin(pd.MultiIndex.from_frame(negative[keys]))

    share = negative["net"].sum() / out[CORRECTED].sum()
    LOGGER.info(
        "Negative net combinations: %d | %.2f (%.2f%% of total) | %d rows flagged",
        len(negative), negative["net"].sum(), share * 100, int(out["netto_negatief"].sum()),
    )
    LOGGER.info(
        "Largest negative combinations:\n%s",
        negative.sort_values("net").head(10).round(2).to_string(index=False),
    )
    return out.drop(columns=["_lev_key", "_cost_key"])


# --- C2: VAT --------------------------------------------------------------
def read_vat_rates(path: Path) -> pd.DataFrame:
    """Load the VAT table; only rows that are confirmed and switched on apply."""
    rates = pd.read_csv(path, **CSV_IN) #type: ignore
    rates.columns = [str(column).strip() for column in rates.columns]

    missing = set(VAT_COLUMNS) - set(rates.columns)
    if missing:
        raise ValueError(f"VAT table lacks columns: {sorted(missing)}")

    for column in ("thema", "status", "toepassen"):
        rates[column] = rates[column].astype("string").str.strip()
    rates["status"] = rates["status"].str.lower()
    rates["toepassen"] = rates["toepassen"].str.lower()

    rates["btw_tarief"] = pd.to_numeric(rates["btw_tarief"], errors="coerce")
    if rates["btw_tarief"].isna().any():
        raise ValueError("VAT table has a non-numeric btw_tarief")
    if not rates["btw_tarief"].between(0, 0.30).all():
        raise ValueError("VAT rate outside 0-30%; check the table before applying")

    if rates["thema"].duplicated().any():
        raise ValueError("A theme appears twice in the VAT table")
    if set(rates["status"]) - {"bevestigd", "onbevestigd"}:
        raise ValueError("status must be bevestigd or onbevestigd")
    if set(rates["toepassen"]) - {"ja", "nee"}:
        raise ValueError("toepassen must be ja or nee")

    active = rates.loc[(rates["toepassen"] == "ja") & (rates["status"] == "bevestigd")]
    LOGGER.info(
        "VAT table: %d themes, %d active, %d prepared but not applied",
        len(rates), len(active), len(rates) - len(active),
    )
    return rates


def apply_vat(df: pd.DataFrame, rates: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Compute the amount excluding VAT, only for themes the table confirms.

    With no confirmed theme the calculation amount equals the corrected amount,
    so the totals are unchanged and the assumption is explicit rather than silent.
    """
    out = df.copy()
    theme = out[COL_THEME].astype("string").str.strip()
    amount = pd.to_numeric(out[CORRECTED], errors="coerce")

    unlisted = sorted(set(theme.dropna().unique()) - set(rates["thema"].dropna()))
    if unlisted:
        LOGGER.warning("Themes without a VAT row (no correction): %s", unlisted)

    active = rates.loc[(rates["toepassen"] == "ja") & (rates["status"] == "bevestigd")]
    applicable = theme.map(active.set_index("thema")["btw_tarief"])
    mask = applicable.notna().to_numpy()
    rate_values = applicable.to_numpy(dtype="float64", na_value=0.0)

    out["btw_tarief"] = applicable.astype("Float64")
    out["btw_toegepast"] = mask
    out[CALC_AMOUNT] = np.where(mask, amount.to_numpy() / (1 + rate_values), amount.to_numpy())

    report = (
        out.groupby(COL_THEME, dropna=False)
        .agg(
            rows=(COL_AMOUNT, "size"),
            net=(CORRECTED, "sum"),
            net_excl_btw=(CALC_AMOUNT, "sum"),
            rows_corrected=("btw_toegepast", "sum"),
            rate=("btw_tarief", "first"),
        )
        .reset_index()
    )
    report["effect_eur"] = (report["net_excl_btw"] - report["net"]).round(2)

    expected = float(
        (out.loc[mask, CORRECTED] - out.loc[mask, CORRECTED] / (1 + rate_values[mask])).sum()
    )
    actual = float(out[CALC_AMOUNT].sum() - out[CORRECTED].sum())
    if abs(expected - actual) > TOLERANCE_EUR:
        raise ValueError(f"VAT effect does not reconcile: expected {expected:.2f}, got {actual:.2f}")

    LOGGER.info(
        "VAT applied: %d rows in %d themes | effect %.2f | calculation amount %.2f",
        int(mask.sum()), int(report["rows_corrected"].gt(0).sum()), actual, out[CALC_AMOUNT].sum(),
    )
    LOGGER.info("VAT per theme:\n%s", report.round(2).to_string(index=False))
    return out, report


# --- CLI ------------------------------------------------------------------
def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Amount corrections, storno flags and VAT (C3 + C2).")
    parser.add_argument("--input", type=Path, default=INPUT_PARQUET, help="C1 parquet from block 3")
    parser.add_argument("--corrections", type=Path, default=CORRECTION_MAPPING, help="correcties_bedrag.csv")
    parser.add_argument("--vat-table", type=Path, default=VAT_TABLE, help="btw_tarieven.csv")
    parser.add_argument("--out-dir", type=Path, default=OUTPUT_DIR, help="output folder for this step")
    parser.add_argument(
        "--year",
        type=int,
        default=int(os.getenv("REPORTING_YEAR", "2025")),
        help="reporting year, used in file names only",
    )
    parser.add_argument("--dry-run", action="store_true", help="compute and report, write nothing")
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
    required = (COL_AMOUNT, COL_BOOKING_DATE, COL_COST_TYPE, COL_SUPPLIER,
                COL_DESCRIPTION, COL_PURCHASE_DOC, COL_THEME)
    missing = [name for name in required if name not in df.columns]
    if missing:
        raise KeyError(f"Input lacks columns required by C3/C2: {missing}")

    rows_in = len(df)
    stage_log("Input", df, COL_AMOUNT)

    if args.corrections is not None:
        df = apply_corrections(df, read_corrections(args.corrections))
    else:
        df[CORRECTED] = pd.to_numeric(df[COL_AMOUNT], errors="coerce")
        df["correctie_id"] = pd.NA
        df["correctie_reden"] = pd.NA
        LOGGER.warning("No correction file supplied; %s equals %s", CORRECTED, COL_AMOUNT)
    stage_log("After corrections", df, CORRECTED)

    df = flag_storno_pairs(df)
    stage_log("After storno flags", df, CORRECTED)

    df = flag_negative_net(df)
    stage_log("After negative-net flag", df, CORRECTED)

    vat_report = pd.DataFrame()
    if args.vat_table is not None:
        df, vat_report = apply_vat(df, read_vat_rates(args.vat_table))
    else:
        df["btw_tarief"] = pd.NA
        df["btw_toegepast"] = False
        df[CALC_AMOUNT] = pd.to_numeric(df[CORRECTED], errors="coerce")
        LOGGER.warning("No VAT table supplied; %s equals %s", CALC_AMOUNT, CORRECTED)
    stage_log("Calculation amount", df, CALC_AMOUNT)

    if len(df) != rows_in:
        raise ValueError(f"Row count changed: {rows_in} -> {len(df)}")
    LOGGER.info("Integrity OK: %d rows (none dropped)", len(df))

    if args.dry_run:
        LOGGER.info("Dry run: no files written")
        return 0

    args.out_dir.mkdir(parents=True, exist_ok=True)
    parquet_path = write_parquet(df, args.out_dir / f"c2_c3_amounts_{args.year}.parquet")

    columns = ["bron_rij", COL_BOOKING_DATE, COL_SUPPLIER, COL_COST_TYPE, COL_DESCRIPTION,
               COL_AMOUNT, CORRECTED, "correctie_id", "correctie_reden",
               "storno_paar", "netto_negatief", "btw_tarief", "btw_toegepast", CALC_AMOUNT]
    flags = df.loc[
        df["correctie_id"].notna() | df["storno_paar"] | df["netto_negatief"],
        [c for c in columns if c in df.columns],
    ]
    flags.to_csv(args.out_dir / f"c3_flags_{args.year}.csv", **CSV_OUT)
    if not vat_report.empty:
        vat_report.to_csv(args.out_dir / f"c2_vat_{args.year}.csv", **CSV_OUT)

    metadata = {
        "step": "C3 + C2",
        "reporting_year": args.year,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "input": {"name": args.input.name, "sha256": file_digest(args.input)},
        "output": {"name": parquet_path.name, "sha256": file_digest(parquet_path)},
        "rows": int(len(df)),
        "source_amount_eur": round(float(pd.to_numeric(df[COL_AMOUNT], errors="coerce").sum()), 2),
        "corrected_amount_eur": round(float(df[CORRECTED].sum()), 2),
        "calculation_amount_eur": round(float(df[CALC_AMOUNT].sum()), 2),
        "corrections_applied": int(df["correctie_id"].notna().sum()),
        "storno_pair_rows": int(df["storno_paar"].sum()),
        "negative_net_rows": int(df["netto_negatief"].sum()),
        "vat_rows_corrected": int(df["btw_toegepast"].sum()),
        "vat_status": "not applied (SP09 open)" if args.vat_table is None else "table-driven",
    }
    (args.out_dir / f"c2_c3_metadata_{args.year}.json").write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    LOGGER.info("Rows out: %d | calculation amount %.2f", len(df), df[CALC_AMOUNT].sum())
    return 0


if __name__ == "__main__":
    sys.exit(main())
