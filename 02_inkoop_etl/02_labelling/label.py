"""Bound the SAP spend export by cost type, exception and flag (block 2 of 4).

Nothing is filtered here: rows and amount totals must stay identical, checked
against an explicit baseline taken before any merge. Labels resolve as
exception > cost type; the LLM key mapping (step 3c) hooks into resolve_labels()
in block 3 without touching the labels stored here.

Input  : cleaned parquet from block 1
Mapping: cost type -> theme, GHG category, method, certainty (semicolon CSV)
Output : bounded parquet, overview CSVs, exceptions report, integrity JSON
"""
from __future__ import annotations

import argparse, hashlib, json, logging, math, os, sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from dotenv import load_dotenv
load_dotenv()

import pandas as pd

LOGGER = logging.getLogger("spend.bound")

# --- source column labels, verbatim from the SAP export -------------------
COL_AMOUNT = "Wrd./versl.val."
COL_COST_TYPE = "Kost.soort"
COL_COST_TYPE_DESC = "Kostensoortomschr."
COL_DOC_TYPE = "DocSrt"
COL_SUPPLIER = "Lev naam"
COL_SUPPLIER_NO = "Leveranciersnr"
COL_COUNTER_ACCOUNT = "Tegenrek."
COL_WBS = "Kpl of WBS"
COL_DESCRIPTION = "Omschrijving"
COL_QUANTITY = "Totl. ingev. hoevh."

METHODS = {"spend-based", "activity-based", "supplier-specific", "uitsluiten"}
LABELS = ("thema", "ghg_categorie", "methode", "zekerheid_categorie")
CSV_IN = {"sep": ";", "encoding": "utf-8-sig"}
CSV_OUT = {"sep": ";", "encoding": "utf-8-sig", "index": False}
EXCEPTION_KEYS = ("kost_soort", "selectie_kolom", "selectie_waarde",
                  "ghg_categorie", "methode", "zekerheid_categorie")

PADEN = Path(r"C:\Users\ian_a\Projects\UMCG-scope3\02_inkoop_etl\paden.py")
KOSTENSOORT_CATEGORIE = Path(r"C:\Users\ian_a\Projects\UMCG-scope3\02_inkoop_etl\02_labelling\input\kostensoort_naar_categorie.csv")
UITZONDERINGEN_MAPPING = Path(r"C:\Users\ian_a\Projects\UMCG-scope3\02_inkoop_etl\02_labelling\input\uitzonderingen_regel.csv")

INPUT_PARQUET = Path(r"C:\Users\ian_a\Projects\UMCG-scope3\01_eda_inkoop\01_kolommen_begrijpen\output") / f"spend_{os.getenv("REPORTING_YEAR")}.parquet"
OUTPUT_DIR = Path(r"C:\Users\ian_a\Projects\UMCG-scope3\02_inkoop_etl\02_labelling\output")

# --- small value objects --------------------------------------------------
@dataclass(frozen=True)
class Totals:
    """Row count and amount totals used as the integrity baseline."""

    rows: int
    net: float
    absolute: float

    @classmethod
    def of(cls, df: pd.DataFrame) -> "Totals":
        amount = pd.to_numeric(df[COL_AMOUNT], errors="coerce")
        return cls(
            rows=len(df),
            net=float(amount.sum()),
            absolute=float(amount.abs().sum()),
        )

    def as_dict(self) -> dict[str, float | int]:
        return {
            "rows": self.rows,
            "net_eur": round(self.net, 2),
            "absolute_eur": round(self.absolute, 2),
        }


@dataclass(frozen=True)
class Settings:
    """Paths and year. Nothing that changes per year lives in the code."""

    input_path: Path
    mapping_path: Path
    exceptions_path: Path | None
    out_dir: Path
    year: int


# --- helpers --------------------------------------------------------------
def normalise_text(values: pd.Series) -> pd.Series:
    """Upper-case, collapse whitespace, strip; missing stays missing (never 'NAN')."""
    text = (
        values.astype("string")
        .str.replace(r"\s+", " ", regex=True)
        .str.strip()
        .str.upper()
    )
    return text.where(values.notna(), pd.NA)


def file_digest(path: Path) -> str:
    """SHA-256 of a file, recorded so a run can be reproduced."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def check_integrity(before: Totals, after: Totals) -> None:
    """Raise when bounding changed the row count or the amount (no silent loss)."""
    problems: list[str] = []
    if after.rows != before.rows:
        problems.append(f"rows {before.rows} -> {after.rows}")
    if not math.isclose(after.net, before.net, abs_tol=0.01):
        problems.append(f"net {before.net:.2f} -> {after.net:.2f}")
    if not math.isclose(after.absolute, before.absolute, abs_tol=0.01):
        problems.append(f"absolute {before.absolute:.2f} -> {after.absolute:.2f}")
    if problems:
        raise ValueError("Integrity check failed: " + "; ".join(problems))
    LOGGER.info(
        "Integrity OK: %d rows, net %.2f, absolute %.2f (unchanged)",
        after.rows, after.net, after.absolute,
    )


# --- reading and validating the mapping tables ----------------------------
def read_mapping(path: Path) -> pd.DataFrame:
    """Load the cost-type mapping and reject anything ambiguous."""
    mapping = pd.read_csv(path, **CSV_IN) #type: ignore
    mapping.columns = [str(column).strip() for column in mapping.columns]

    missing_columns = set(["kost_soort", *LABELS]) - set(mapping.columns)
    if missing_columns:
        raise ValueError(f"Mapping lacks columns: {sorted(missing_columns)}")

    mapping["kost_soort"] = pd.to_numeric(mapping["kost_soort"], errors="coerce").astype("Int64")
    if mapping["kost_soort"].isna().any():
        raise ValueError("Mapping contains a non-numeric kost_soort")

    duplicates = mapping.loc[mapping["kost_soort"].duplicated(keep=False), "kost_soort"].unique()
    if len(duplicates):
        raise ValueError(f"Cost type labelled more than once: {sorted(duplicates.tolist())}")

    incomplete = mapping[list(LABELS)].isna().any(axis=1)
    if incomplete.any():
        raise ValueError(f"{int(incomplete.sum())} mapping rows miss a required label")

    unknown_methods = sorted(set(mapping["methode"]) - METHODS)
    if unknown_methods:
        raise ValueError(f"Unknown methods in mapping: {unknown_methods}")

    LOGGER.info(
        "Mapping: %d cost types, %d themes, %d categories, methods %s",
        len(mapping),
        mapping["thema"].nunique(dropna=True),
        mapping["ghg_categorie"].nunique(dropna=True),
        sorted(set(mapping["methode"])),
    )
    return mapping


def read_exceptions(path: Path) -> pd.DataFrame:
    """Load rule-level exceptions and reject duplicate or unusable rules."""
    rules = pd.read_csv(path, **CSV_IN, dtype=str) #type: ignore
    rules.columns = [str(column).strip() for column in rules.columns]

    missing_columns = set(EXCEPTION_KEYS) - set(rules.columns)
    if missing_columns:
        raise ValueError(f"Exceptions file lacks columns: {sorted(missing_columns)}")

    rules["kost_soort"] = pd.to_numeric(rules["kost_soort"], errors="coerce").astype("Int64")
    if rules["kost_soort"].isna().any():
        raise ValueError("Exceptions file contains a non-numeric kost_soort")

    unknown_methods = sorted(set(rules["methode"]) - METHODS)
    if unknown_methods:
        raise ValueError(f"Unknown methods in exceptions: {unknown_methods}")

    duplicate = rules.duplicated(subset=["kost_soort", "selectie_kolom", "selectie_waarde"])
    if duplicate.any():
        raise ValueError("The same selection appears twice in the exceptions file; merge them first")

    LOGGER.info("Exceptions: %d rules", len(rules))
    return rules


# --- bounding steps -------------------------------------------------------
def load_cleaned(path: Path) -> pd.DataFrame:
    """Read the block-1 output and make the amount and cost type numeric."""
    df = pd.read_parquet(path)
    LOGGER.info("Loaded %s: %d rows x %d columns", path.name, df.shape[0], df.shape[1])

    raw_amount = df[COL_AMOUNT]
    amount = pd.to_numeric(raw_amount, errors="coerce")
    broken = amount.isna() & raw_amount.notna()
    if broken.any():
        raise ValueError(f"{int(broken.sum())} amount values are not numeric; fix the source first")

    df[COL_AMOUNT] = amount
    df["amount_missing"] = raw_amount.isna()
    LOGGER.info(
        "Amount: %d rows, %d missing (flagged, never dropped)",
        len(df), int(df["amount_missing"].sum()),
    )

    df[COL_COST_TYPE] = pd.to_numeric(df[COL_COST_TYPE], errors="coerce").astype("Int64")
    if df[COL_COST_TYPE].isna().any():
        raise ValueError("Cost type is missing or non-numeric; the mapping cannot be applied")
    return df


def apply_cost_type_labels(df: pd.DataFrame, mapping: pd.DataFrame) -> pd.DataFrame:
    """Join one label set per cost type; unmapped cost types are a hard error."""
    label_columns = [
        column for column in
        ["kost_soort", *LABELS, "bron_activiteitsdata", "terugval_spend_based", "heterogeen"]
        if column in mapping.columns
    ]
    labels = mapping[label_columns].rename(columns={"kost_soort": COL_COST_TYPE})

    merged = df.merge(
        labels,
        on=COL_COST_TYPE,
        how="left",
        validate="many_to_one",
        indicator=True,
    )
    unmatched = merged["_merge"].ne("both")
    if unmatched.any():
        missing_types = sorted(merged.loc[unmatched, COL_COST_TYPE].dropna().unique().tolist())
        raise KeyError(
            f"{int(unmatched.sum())} rows have no cost-type label; unmapped cost types: {missing_types}"
        )

    merged = merged.drop(columns="_merge").rename(columns={
        "ghg_categorie": "cat_kostensoort",
        "methode": "methode_kostensoort",
        "zekerheid_categorie": "zekerheid_kostensoort",
    })
    LOGGER.info("Rows with a cost-type label: %d of %d", len(merged), len(df))
    LOGGER.info(
        "Cost types without rows in this export: %d",
        len(set(mapping["kost_soort"]) - set(merged[COL_COST_TYPE].unique())),
    )
    return merged


def apply_exceptions(df: pd.DataFrame, rules: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Override the label for a selected subset of one cost type.

    Every rule is evaluated on its own selection column, so a rule that selects on
    supplier number or document type works without touching this function.
    """
    out = df.copy()
    for column in ("uitzondering_id", "cat_uitzondering",
                   "methode_uitzondering", "zekerheid_uitzondering"):
        out[column] = pd.NA

    cost_type = out[COL_COST_TYPE]
    report: list[dict[str, object]] = []

    for rule_id, rule in rules.iterrows():
        column = str(rule["selectie_kolom"]).strip()
        if column not in out.columns:
            raise KeyError(f"Exception {rule_id} selects on unknown column {column!r}")
        if column == COL_AMOUNT:
            raise ValueError(f"Exception {rule_id} selects on the amount column; that is not reproducible")

        selection = normalise_text(out[column]).eq(str(rule["selectie_waarde"]).strip().upper())
        mask = cost_type.eq(rule["kost_soort"]).fillna(False) & selection.fillna(False)

        matched = int(mask.sum())
        if matched == 0:
            raise ValueError(
                f"Exception {rule_id} matched no rows: "
                f"{COL_COST_TYPE} {int(rule['kost_soort'])} and {column} = {rule['selectie_waarde']!r}"
            )

        amount = float(out.loc[mask, COL_AMOUNT].sum())
        out.loc[mask, "uitzondering_id"] = str(rule_id)
        out.loc[mask, "cat_uitzondering"] = str(rule["ghg_categorie"]).strip()
        out.loc[mask, "methode_uitzondering"] = str(rule["methode"]).strip()
        out.loc[mask, "zekerheid_uitzondering"] = str(rule["zekerheid_categorie"]).strip()

        report.append({
            "rule": rule_id,
            "cost_type": int(rule["kost_soort"]),
            "selectie_kolom": column,
            "selectie_waarde": str(rule["selectie_waarde"]),
            "matched_rows": matched,
            "matched_mln": round(amount / 1_000_000, 4),
            "new_category": str(rule["ghg_categorie"]).strip(),
        })

    LOGGER.info(
        "Exceptions applied: %d rules, %d rows",
        len(report), int(out["uitzondering_id"].notna().sum()),
    )
    return out, pd.DataFrame(report)


def resolve_labels(df: pd.DataFrame) -> pd.DataFrame:
    """Resolve the final label: exception overrides cost type.

    Block 3 inserts the LLM key mapping between the two, using the immutable
    cat_kostensoort column as the fallback, so reruns stay idempotent.
    """
    out = df.copy()
    cost_type_cat = out["cat_kostensoort"].astype("string")
    cost_type_method = out["methode_kostensoort"].astype("string")
    cost_type_certainty = out["zekerheid_kostensoort"].astype("string")

    exception_cat = out["cat_uitzondering"].astype("string")
    exception_method = out["methode_uitzondering"].astype("string")
    exception_certainty = out["zekerheid_uitzondering"].astype("string")

    out["ghg_categorie_def"] = exception_cat.fillna(cost_type_cat)
    out["methode_def"] = exception_method.fillna(cost_type_method)
    out["zekerheid_def"] = exception_certainty.fillna(cost_type_certainty)

    has_exception = out["uitzondering_id"].notna()
    out["bron_label"] = "kostensoort"
    out.loc[has_exception, "bron_label"] = "uitzondering"

    unlabelled = out["ghg_categorie_def"].isna() | out["methode_def"].isna()
    if unlabelled.any():
        raise ValueError(f"{int(unlabelled.sum())} rows resolved without a category or method")

    out["spend_meetellen"] = out["methode_def"].eq("spend-based")
    LOGGER.info(
        "Labels resolved: %s",
        out["bron_label"].value_counts().to_dict(),
    )
    return out


def apply_flags(df: pd.DataFrame) -> pd.DataFrame:
    """Calculation flags that keep the label but change how a row is counted."""
    out = df.copy()

    doc_type = out[COL_DOC_TYPE].astype("string").str.strip().str.upper()
    amount = pd.to_numeric(out[COL_AMOUNT], errors="coerce")
    quantity_only = doc_type.eq("WL").fillna(False) & amount.eq(0).fillna(False)
    out["alleen_hoeveelheid"] = quantity_only.astype(bool)

    wbs = out[COL_WBS].astype("string").str.strip()
    numeric_wbs = wbs.str.fullmatch(r"\d+").fillna(False)
    out["is_wbs"] = (wbs.notna() & ~numeric_wbs).astype(bool)

    LOGGER.info(
        "Flag alleen_hoeveelheid: %d rows, amount %.2f, quantity %.0f",
        int(out["alleen_hoeveelheid"].sum()),
        float(out.loc[out["alleen_hoeveelheid"], COL_AMOUNT].sum()),
        float(pd.to_numeric(out.loc[out["alleen_hoeveelheid"], COL_QUANTITY], errors="coerce").sum()),
    )
    LOGGER.info(
        "Flag is_wbs: %d rows, %d missing WBS values not counted as project",
        int(out["is_wbs"].sum()), int(wbs.isna().sum()),
    )
    return out


def overview(df: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    """Rows, net amount in EUR mln and share per group."""
    table = df.groupby(keys, dropna=False)[COL_AMOUNT].agg(rows="size", net="sum")
    table["net_mln"] = (table["net"] / 1_000_000).round(2)
    table["share_pct"] = (table["net"] / table["net"].sum() * 100).round(1)
    return table.reset_index()


# --- CLI ------------------------------------------------------------------
def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Bound the spend export (block 2 of 4).")
    parser.add_argument("--input", type=Path, default=INPUT_PARQUET, help="cleaned parquet from block 1")
    parser.add_argument("--mapping", type=Path, default=KOSTENSOORT_CATEGORIE, help="kostensoort_naar_categorie.csv")
    parser.add_argument("--exceptions", type=Path, default=UITZONDERINGEN_MAPPING, help="uitzonderingen_regel.csv")
    parser.add_argument("--out-dir", type=Path, default=OUTPUT_DIR, help="output folder for this run")
    parser.add_argument(
        "--year",
        type=int,
        default=int(os.getenv("REPORTING_YEAR", "2025")),
        help="reporting year, used in file names only",
    )
    parser.add_argument("--log-level", default="INFO", choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=args.log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    settings = Settings(
        input_path=args.input,
        mapping_path=args.mapping,
        exceptions_path=args.exceptions,
        out_dir=args.out_dir,
        year=args.year,
    )
    settings.out_dir.mkdir(parents=True, exist_ok=True)
    LOGGER.info("Reporting year %d | input %s", settings.year, settings.input_path)

    df = load_cleaned(settings.input_path)
    baseline = Totals.of(df)

    mapping = read_mapping(settings.mapping_path)
    df = apply_cost_type_labels(df, mapping)

    exceptions_report = pd.DataFrame()
    if settings.exceptions_path is not None:
        rules = read_exceptions(settings.exceptions_path)
        df, exceptions_report = apply_exceptions(df, rules)

    df = resolve_labels(df)
    df = apply_flags(df)

    check_integrity(baseline, Totals.of(df))

    method_category = overview(df, ["methode_def", "ghg_categorie_def"])
    theme = overview(df, ["thema"])
    source = overview(df, ["bron_label", "ghg_categorie_def"])

    method_category.to_csv(settings.out_dir / f"overview_method_category_{settings.year}.csv", **CSV_OUT)
    theme.to_csv(settings.out_dir / f"overview_theme_{settings.year}.csv", **CSV_OUT)
    source.to_csv(settings.out_dir / f"overview_label_source_{settings.year}.csv", **CSV_OUT)
    if not exceptions_report.empty:
        exceptions_report.to_csv(
            settings.out_dir / f"exceptions_applied_{settings.year}.csv", **CSV_OUT
        )

    LOGGER.info("Method x category:\n%s", method_category.to_string(index=False))
    LOGGER.info("Theme:\n%s", theme.to_string(index=False))
    LOGGER.info("Label source:\n%s", source.to_string(index=False))

    df.to_parquet(settings.out_dir / f"bounded_spend_{settings.year}.parquet", index=False)

    report = {
        "reporting_year": settings.year,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "input": {"path": str(settings.input_path), "sha256": file_digest(settings.input_path)},
        "mapping": {"path": str(settings.mapping_path), "sha256": file_digest(settings.mapping_path)},
        "exceptions": (
            {"path": str(settings.exceptions_path), "sha256": file_digest(settings.exceptions_path)}
            if settings.exceptions_path is not None else None
        ),
        "totals_before": baseline.as_dict(),
        "totals_after": Totals.of(df).as_dict(),
        "unmapped_cost_types": 0,
        "rows_without_label": 0,
        "flags": {
            "alleen_hoeveelheid": int(df["alleen_hoeveelheid"].sum()),
            "is_wbs": int(df["is_wbs"].sum()),
            "amount_missing": int(df["amount_missing"].sum()),
        },
    }
    report_path = settings.out_dir / f"integrity_{settings.year}.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    LOGGER.info("Integrity report written to %s", report_path)
    LOGGER.info("Rows out: %d (no rows dropped)", len(df))
    return 0


if __name__ == "__main__":
    sys.exit(main())
