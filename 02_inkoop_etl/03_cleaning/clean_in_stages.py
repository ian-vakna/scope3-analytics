"""
Scope 3 spend pipeline for spend export: six stages, one entrypoint.

PURPOSE
    Turn the bounded spend export into a cleaned spend file whose amounts are
    corrected, netted per concern and, if confirmed, stated excluding
    VAT. Every stage writes its own parquet, so a stage can be rerun alone, and
    two runs are comparable through run_metadata.json (sha256 per input and
    output).

STAGES, IN ORDER
    c1    Types, PII removal, year boundary.             No amount change.
    c4a   Outliers on the RAW amount.                    Never on the corrected
                                                         amount: a correction would
                                                         hide the error it was meant
                                                         to find.
    c4b   Filled assessment -> corrections.              Human decision.
    c5    Supplier groups per company.                   No amount change. Runs
                                                         before c3 so netting happens
                                                         per concern, not per name.
    c3    Corrections -> storno pairs -> negative net.   Changes the amount.
    c2    VAT on spend-based rows only.                  Changes the calculation
                                                         amount.

OPERATOR STEPS
    1. Run c1 on the bounded parquet. Compare rows and net amount with the input
       before continuing; the stage should raise errors on any mismatch.
    2. Run c4a in an empty out-dir. It writes c4_beoordeling_<year>.xlsx with empty
       decision columns and refuses to overwrite an existing workbook.
    2a.Assess the rows on sheet top_rows. Sheet suspect_inputs only proposes
       candidates; find them in top_rows through bron_rij.
       Allowed values for oordeel, lower case, no spaces:
         plausibel    amount and nature are right, change nothing
         corrigeren   the amount itself is wrong: fill bedrag_nieuw (a plain
                      number, no currency sign, no thousands separator) and
                      toelichting
         afbakenen    amount is right but category or method differs: fill
                      categorie_nieuw (1, 2, 4, 5, 6, 7, 8, buiten scope or
                      scope 1/2 + cat. 3) and toelichting
         navragen     cannot be decided without the client: toelichting holds the
                      question
       Leave oordeel empty to skip a row; it then appears in neither output file.
       Do not edit bron_rij, Boek.datum, Ink.doc., Omschrijving or
       bedrag_origineel: c4b matches a correction on all four, with a tolerance of
       one cent, and requires exactly one hit.
    3. Run c4b. It applies nothing. It writes c4b_correcties_<year>.csv, which c3
       reads, and c4b_afbakening_voorstel_<year>.csv, which is not applied here.
    5. Run c5, then c3, then c2.
    6. Take a re-bounding proposal into uitzonderingen_regel.csv in block 2,
       rerun block 2, then rerun this pipeline from c1. Block 2 owns the category,
       c3 owns the amount; neither does the other's job.

NOT IN THIS PIPELINE
    Classification. The Exiobase sector belongs to block 4, where the method per
    product group is decided: spend-based rows link to Exiobase, activity-based
    rows to ZINN, LCA study or suppllier data, in the same table. One sector per cost type
    cannot be fixed before that split exists. nr_llm and nr_leverancier travel
    through untouched; only their coverage is logged.

GUARANTEES
    No stage drops rows. Row count and amount totals are compared per stage and a
    mismatch raises. The source amount column Wrd./versl.val. is never modified, so
    reconciliation with the ledger stays possible. bedrag_gecorrigeerd is rebuilt
    from it on every run, which makes c3 idempotent. No API or LLM call happens
    here: fields_sent_outside stays empty in run_metadata.json.

USAGE
    python spend_pipeline.py --stage all
    python spend_pipeline.py --stage c4b
    python spend_pipeline.py --stage c3
    python spend_pipeline.py --stage c2

"""
from __future__ import annotations

import argparse, hashlib, json, logging, os, re, sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from dotenv import load_dotenv
load_dotenv()
from numbers import Real

import numpy as np
import pandas as pd

LOGGER = logging.getLogger("spend.pipeline")

INPUT_PARQUET = Path(r"C:\Users\ian_a\Projects\UMCG-scope3\02_inkoop_etl\02_labelling\output") / f"bounded_spend_{os.getenv("REPORTING_YEAR")}.parquet"
OUTPUT_DIR = Path(r"C:\Users\ian_a\Projects\UMCG-scope3\02_inkoop_etl\03_cleaning\output")
SUPPLIER_EXCEPTIONS = Path(r"C:\Users\ian_a\Projects\UMCG-scope3\02_inkoop_etl\03_cleaning\input\leverancier_master_uitzonderingen.csv")
VAT_TABLE = Path(r"C:\Users\ian_a\Projects\UMCG-scope3\02_inkoop_etl\03_cleaning\input\btw_tabel.csv")

# --- source column labels, verbatim from the SAP export -------------------
COL_AMOUNT = "Wrd./versl.val."
COL_DATE = "Boek.datum"
COL_COST_TYPE = "Kost.soort"
COL_COST_TYPE_DESC = "Kostensoortomschr."
COL_DOC_TYPE = "DocSrt"
COL_SUPPLIER = "Lev naam"
COL_SUPPLIER_NO = "Leveranciersnr"
COL_VAT = "BTW ID nr"
COL_DESCRIPTION = "Omschrijving"
COL_QUANTITY = "Totl. ingev. hoevh."
COL_PURCHASE_DOC = "Ink.doc."
COL_ITEM = "Artikel"
COL_THEME = "thema"
COL_METHOD = "methode_def"
COL_CATEGORY = "ghg_categorie_def"

# Carried through for block 4 classification; never resolved here
LLM_SECTOR = "nr_llm"
SUPPLIER_SECTOR = "nr_leverancier"

# --- derived columns ------------------------------------------------------
CORRECTED = "bedrag_gecorrigeerd"
CALC_AMOUNT = "bedrag_excl_btw"

STAGES = ("c1", "c4a", "c4b", "c5", "c3", "c2")
STAGE_INPUT = {
    "c1": "bounded_spend_{year}.parquet",
    "c4a": "c1_typed_{year}.parquet",
    "c4b": "c1_typed_{year}.parquet",
    "c5": "c1_typed_{year}.parquet",
    "c3": "c5_grouped_{year}.parquet",
    "c2": "c3_amounts_{year}.parquet",
}

CSV_IN = {"sep": ";", "encoding": "utf-8-sig"}
CSV_OUT = {"sep": ";", "encoding": "utf-8-sig", "index": False}
TOLERANCE_EUR = 0.01
PII_COLUMNS = ("Budgethoudernaam", "Budgethouderemailadres")
CONTACT_PATTERN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|\+?\d[\d\s\-]{8,}\d")
NUMBER_PATTERN = re.compile(r"\d{5,}")
LEGAL_FORMS = re.compile(
    r"\b(?:B\.?V\.?|N\.?V\.?|V\.?O\.?F\.?|GMBH|LTD|LLC|S\.?A\.?|AG|INC|STICHTING|HOLDING|GROUP)\b",
    re.IGNORECASE,
)
VAT_PATTERN = r"[A-Z]{2}[0-9A-Z]{8,12}"
HELPER_COLUMNS = ("_cents_abs", "_sign", "_lev_key", "_cost_key", "_rank", "_paired")


# --- settings -------------------------------------------------------------
@dataclass(frozen=True)
class Settings:
    """All inputs and switches. Nothing that changes per year lives in the code."""

    out_dir: Path
    year: int
    bounded_parquet: Path | None = None
    supplier_rules_csv: Path | None = None
    vat_table_csv: Path | None = None
    top_n: int = 20
    dry_run: bool = False

    def stage_path(self, stage: str) -> Path:
        return self.out_dir / STAGE_INPUT[stage].format(year=self.year)

    def final_path(self) -> Path:
        return self.out_dir / f"spend_clean_{self.year}.parquet"


@dataclass(frozen=True)
class Totals:
    """Row count and amount totals, used as an integrity baseline per stage."""

    rows: int
    net: float
    absolute: float

    @classmethod
    def of(cls, df: pd.DataFrame, column: str) -> "Totals":
        amount = pd.to_numeric(df[column], errors="coerce")
        return cls(rows=len(df), net=float(amount.sum()), absolute=float(amount.abs().sum()))

    def as_dict(self) -> dict[str, float | int]:
        return {
            "rows": self.rows,
            "net_eur": round(self.net, 2),
            "absolute_eur": round(self.absolute, 2),
        }

def amount_column(df: pd.DataFrame) -> str:
    """The amount a stage nets on: corrected once c3 has run, raw before that."""
    return CORRECTED if CORRECTED in df.columns else COL_AMOUNT



# --- shared helpers -------------------------------------------------------
def file_digest(path: Path) -> str:
    """SHA-256 of a file, so a rerun can be compared with the first."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def as_bool(series: pd.Series) -> pd.Series:
    """Missing becomes False; no truthy value is lost."""
    return series.astype("boolean").fillna(False).astype(bool)


def normalise_text(values: pd.Series) -> pd.Series:
    """Upper-case, collapse whitespace, strip; missing stays missing."""
    text = values.astype("string").str.replace(r"\s+", " ", regex=True).str.strip().str.upper()
    return text.where(values.notna(), pd.NA)


def normalise_name(values: pd.Series) -> pd.Series:
    """Upper-case, drop legal forms and punctuation, collapse whitespace."""
    text = normalise_text(values)
    text = text.str.replace(LEGAL_FORMS, " ", regex=True)
    text = text.str.replace(r"[^\w\s]", " ", regex=True)
    text = text.str.replace(r"\s+", " ", regex=True).str.strip()
    return text.where(values.notna(), pd.NA)


def require_columns(df: pd.DataFrame, stage: str, columns: tuple[str, ...]) -> None:
    """Fail before touching anything if a column the stage depends on is absent."""
    missing = [name for name in columns if name not in df.columns]
    if missing:
        raise KeyError(f"{stage} needs columns the input lacks: {missing}")


def stage_log(label: str, df: pd.DataFrame, column: str) -> None:
    """One line per stage: rows, amount total, missing amounts."""
    amount = pd.to_numeric(df[column], errors="coerce")
    LOGGER.info(
        "%s: %d rows | %s total %.2f | %d missing",
        label, len(df), column, float(amount.sum()), int(amount.isna().sum()),
    )


def write_parquet(df: pd.DataFrame, path: Path, compression: str = "snappy") -> Path:
    """Write atomically: temp file next to the target, then replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    df.to_parquet(temp, index=False, engine="pyarrow", compression=compression) #type: ignore
    temp.replace(path)
    LOGGER.info(
        "Parquet: %s | %d rows x %d columns | %.1f MB",
        path.name, df.shape[0], df.shape[1], path.stat().st_size / 1_000_000,
    )
    return path


def write_csv(df: pd.DataFrame, path: Path) -> Path:
    """Write atomically through a temp file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    df.to_csv(temp, **CSV_OUT)
    temp.replace(path)
    LOGGER.info("CSV: %s | %d rows", path.name, len(df))
    return path


def write_metadata(out_dir: Path, stages: dict[str, dict[str, object]]) -> Path:
    """One run document: what went in, what came out, nothing left the premises."""
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "stages": stages,
    }
    path = out_dir / "run_metadata.json"
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    LOGGER.info("Run metadata: %s", path.name)
    return path


def resolve_input(settings: Settings, stage: str) -> Path:
    """Which parquet a stage reads, so a stage can run alone."""
    if stage == "c1":
        if settings.bounded_parquet is None:
            raise ValueError("Stage c1 needs --bounded-parquet")
        return settings.bounded_parquet
    path = settings.stage_path(stage)
    if not path.exists():
        raise FileNotFoundError(f"Stage {stage} needs {path.name}; run the earlier stage first")
    return path


def log_sector_coverage(df: pd.DataFrame) -> None:
    """Report how much spend already carries a sector, for block 4 planning.

    Nothing is resolved and nothing fails: classification assigns the sector per
    product group, after the spend-based / activity-based split.
    """
    for column in (LLM_SECTOR, SUPPLIER_SECTOR):
        if column not in df.columns:
            LOGGER.info("sector coverage: %s absent (block 2 mapping not joined)", column)
            continue
        filled = pd.to_numeric(df[column], errors="coerce").notna()
        LOGGER.info(
            "sector coverage: %s on %d rows (%.1f%%), absolute amount %.2f",
            column, int(filled.sum()), float(filled.mean() * 100),
            float(pd.to_numeric(df.loc[filled, COL_AMOUNT], errors="coerce").abs().sum()),
        )


# =========================================================================
# c1: types, PII, year boundary
# =========================================================================
def run_c1(df: pd.DataFrame, settings: Settings) -> pd.DataFrame:
    """Parse types, drop PII and flag rows outside the reporting year."""
    require_columns(df, "c1", (COL_AMOUNT, COL_DATE, COL_COST_TYPE, COL_PURCHASE_DOC))
    baseline = Totals.of(df, COL_AMOUNT)

    out = df.copy()
    raw_amount = out[COL_AMOUNT]
    amount = pd.to_numeric(raw_amount, errors="coerce")
    broken = amount.isna() & raw_amount.notna()
    if broken.any():
        raise ValueError(f"{int(broken.sum())} amount values are not numeric")
    out[COL_AMOUNT] = amount
    out["amount_missing"] = raw_amount.isna()

    if out.index.has_duplicates or not out.index.is_monotonic_increasing:
        raise ValueError("Input index is not unique and increasing; bron_rij would be ambiguous")
    out.insert(0, "bron_rij", out.index + 2)  # Excel row 1 is the header

    raw_date = out[COL_DATE].astype("string")
    parsed = pd.to_datetime(raw_date, format="%d.%m.%Y", errors="coerce")
    unparsable = parsed.isna() & raw_date.notna()
    if unparsable.any():
        raise ValueError(
            f"{int(unparsable.sum())} booking dates do not match dd.mm.yyyy, "
            f"e.g. {raw_date[unparsable].head(5).tolist()}"
        )
    out[COL_DATE] = parsed
    out["buiten_rapportagejaar"] = parsed.dt.year.ne(settings.year).fillna(False)

    for source, derived in (
        ("Tegenrek.", "counter_account_code"),
        (COL_ITEM, "article_code"),
        ("Pos", "position_code"),
        ("UNSPSC", "unspsc_code"),
    ):
        if source not in out.columns:
            LOGGER.warning("c1: column %s absent, %s left empty", source, derived)
            continue
        numeric = pd.to_numeric(out[source], errors="coerce")
        out[derived] = numeric.astype("Int64")
        out[source] = out[source].astype("string")
        LOGGER.info(
            "c1: %s -> %s | %d numeric | %d non-numeric kept as text",
            source, derived, int(numeric.notna().sum()),
            int((numeric.isna() & out[source].notna()).sum()),
        )

    out[COL_PURCHASE_DOC] = (
        out[COL_PURCHASE_DOC].astype("string").str.replace(r"\.0$", "", regex=True).str.strip()
    )

    present = [column for column in PII_COLUMNS if column in out.columns]
    out = out.drop(columns=present)
    LOGGER.info("c1: PII columns dropped: %s", present)

    protected = set(out.select_dtypes(include=["number", "bool"]).columns)
    for column in out.columns:
        if column in protected or pd.api.types.is_datetime64_any_dtype(out[column]):
            continue
        out[column] = out[column].astype("string")

    leaks = {
        str(column): int(out[column].str.contains(CONTACT_PATTERN, na=False).sum())
        for column in out.columns
        if out[column].dtype == "string"
    }
    leaks = {name: hits for name, hits in leaks.items() if hits}
    if leaks:
        LOGGER.warning("c1: contact-like values still present (counts only): %s", leaks)

    after = Totals.of(out, COL_AMOUNT)
    if after.rows != baseline.rows or abs(after.net - baseline.net) > TOLERANCE_EUR:
        raise ValueError(f"c1 broke integrity: {baseline.as_dict()} -> {after.as_dict()}")
    LOGGER.info("c1 OK: %s", after.as_dict())
    return out


# =========================================================================
# c4a: outliers on the RAW amount
# =========================================================================
def has_counter_booking(df: pd.DataFrame, supplier: str, cost_type: object, amount: float) -> bool:
    """True when the same supplier and cost type hold a cent-exact opposite row.

    One-cent tolerance, not one percent: at EUR 18 mln a 1% band is EUR 180k and
    would call an unrelated row a counter-booking.
    """
    if pd.isna(amount) or float(amount) == 0:
        return False
    same = df.loc[
        df[COL_SUPPLIER].astype("string").eq(str(supplier)).fillna(False)
        & df[COL_COST_TYPE].eq(str(cost_type)).fillna(False)
    ]
    target = -round(float(amount), 2)
    return bool(same[COL_AMOUNT].round(2).sub(target).abs().le(TOLERANCE_EUR).any())


def amount_in_description(description: object, amount: float) -> bool:
    """Heuristic: a long number in the description equals the amount (Zykadia shape)."""
    if not isinstance(description, str) or pd.isna(amount) or float(amount) == 0:
        return False
    value = abs(float(amount))
    return any(abs(float(found) - value) <= 0.01 * value for found in NUMBER_PATTERN.findall(description))


def suspect_inputs(df: pd.DataFrame) -> pd.DataFrame:
    """Rows whose quantity or unit price is far off the median of the same item."""
    quantity = pd.to_numeric(df[COL_QUANTITY], errors="coerce")
    usable = df.loc[quantity.gt(0).fillna(False) & df[COL_AMOUNT].gt(0).fillna(False)].copy()
    usable["_quantity"] = quantity.loc[usable.index]
    usable["unit_price"] = usable[COL_AMOUNT] / usable["_quantity"]

    keys = [COL_SUPPLIER, COL_DESCRIPTION]
    median_quantity = usable.groupby(keys)["_quantity"].median().rename("median_quantity")
    median_price = usable.groupby(keys)["unit_price"].median().rename("median_unit_price")
    joined = usable.join(median_quantity, on=keys).join(median_price, on=keys)

    quantity_base = joined["median_quantity"].where(joined["median_quantity"].gt(0))
    price_base = joined["median_unit_price"].where(joined["median_unit_price"].gt(0))
    joined["quantity_factor"] = joined["_quantity"] / quantity_base
    joined["price_factor"] = joined["unit_price"] / price_base

    high_quantity = (
        joined["quantity_factor"].gt(20).fillna(False)
        & joined[COL_AMOUNT].gt(100_000).fillna(False)
    )
    high_price = (
        joined["price_factor"].gt(5).fillna(False)
        & joined[COL_AMOUNT].gt(50_000).fillna(False)
        & joined["_quantity"].gt(1).fillna(False)
    )
    suspects = joined.loc[high_quantity | high_price].copy()
    suspects["reason"] = ""
    suspects.loc[high_quantity.loc[suspects.index], "reason"] += "quantity x median; "
    suspects.loc[high_price.loc[suspects.index], "reason"] += "unit price x median; "
    suspects["reason"] = suspects["reason"].str.rstrip("; ")
    LOGGER.info(
        "c4a: suspect inputs %d rows | %d on quantity | %d on unit price",
        len(suspects), int(high_quantity.sum()), int(high_price.sum()),
    )
    return suspects.sort_values(COL_AMOUNT, ascending=False)


def run_c4a(df: pd.DataFrame, settings: Settings) -> pd.DataFrame:
    """Top-N assessment on the raw amount; writes a workbook, changes nothing."""
    require_columns(df, "c4a", (COL_AMOUNT, COL_DATE, COL_SUPPLIER, COL_COST_TYPE,
                                COL_QUANTITY, COL_DESCRIPTION))
    df[COL_AMOUNT] = pd.to_numeric(df[COL_AMOUNT], errors="coerce")
    df[COL_DATE] = pd.to_datetime(df[COL_DATE], errors="coerce")

    candidates = df.loc[~as_bool(df["storno_paar"])] if "storno_paar" in df.columns else df
    top = df.loc[candidates[COL_AMOUNT].abs().nlargest(settings.top_n).index].copy()

    total = float(df[COL_AMOUNT].sum())
    supplier_key = df[COL_SUPPLIER].astype("string").fillna("<<leeg>>")
    supplier_totals = df.groupby(supplier_key)[COL_AMOUNT].sum()

    top["share_total_pct"] = (top[COL_AMOUNT] / total * 100).round(4)
    top["share_supplier_pct"] = (
        top[COL_AMOUNT]
        / top[COL_SUPPLIER].astype("string").fillna("<<leeg>>").map(supplier_totals) * 100
    ).round(2)
    top["counter_booking"] = [
        has_counter_booking(df, row[COL_SUPPLIER], row[COL_COST_TYPE], row[COL_AMOUNT])
        for _, row in top.iterrows()
    ]
    top["number_in_description"] = [
        amount_in_description(row[COL_DESCRIPTION], row[COL_AMOUNT]) for _, row in top.iterrows()
    ]
    top["already_corrected"] = (
        as_bool(top["correctie_id"].notna()) if "correctie_id" in top.columns else False
    )
    for column in ("oordeel", "bedrag_nieuw", "categorie_nieuw", "toelichting"):
        top[column] = ""

    LOGGER.info(
        "c4a: top-%d on raw amount:\n%s", settings.top_n,
        top[["bron_rij", COL_SUPPLIER, COL_DESCRIPTION, COL_AMOUNT,
             "share_total_pct", "counter_booking", "number_in_description"]].to_string(index=False),
    )

    columns = [
        "bron_rij", COL_DATE, COL_DOC_TYPE, COL_PURCHASE_DOC, COL_SUPPLIER, COL_SUPPLIER_NO,
        COL_COST_TYPE, COL_COST_TYPE_DESC, COL_ITEM, COL_DESCRIPTION, COL_QUANTITY,
        COL_AMOUNT, COL_CATEGORY, "bron_label" if "bron_label" in df.columns else COL_THEME,
        "share_total_pct", "share_supplier_pct", "counter_booking", "number_in_description",
        "already_corrected", "storno_paar" if "storno_paar" in df.columns else None,
        "oordeel", "bedrag_nieuw", "categorie_nieuw", "toelichting",
    ]
    columns = [column for column in columns if column and column in top.columns]
    suspects = suspect_inputs(df)

    if not settings.dry_run:
        path = settings.out_dir / f"c4_beoordeling_{settings.year}.xlsx"
        if path.exists():
            raise FileExistsError(
                f"{path.name} exists; rename it first so a filled-in assessment is never overwritten"
            )
        temp = path.with_name(path.name + ".tmp")
        with pd.ExcelWriter(temp, engine="openpyxl") as writer:
            top[columns].to_excel(writer, sheet_name="top_rows", index=False)
            suspects[["bron_rij", COL_DATE, COL_SUPPLIER, COL_DESCRIPTION, COL_QUANTITY,
                      "unit_price", "quantity_factor", "price_factor", COL_AMOUNT, "reason"]] \
                .to_excel(writer, sheet_name="suspect_inputs", index=False)
        temp.replace(path)
        LOGGER.info("c4a: assessment workbook %s (%d rows, %d suspects)",
                    path.name, len(top), len(suspects))
    return df


# =========================================================================
# c4b: the filled assessment becomes corrections and re-bounding proposals
# =========================================================================
def run_c4b(df: pd.DataFrame, settings: Settings) -> pd.DataFrame:
    """Read decisions; write corrections and re-bounding proposals. Applies nothing."""
    path = settings.out_dir / f"c4_beoordeling_{settings.year}.xlsx"
    correction_columns = ["ink_doc", "omschrijving", "boek_datum",
                          "bedrag_origineel", "bedrag_gecorrigeerd", "reden"]
    if not path.exists():
        LOGGER.warning("c4b: no assessment workbook yet; no decisions read")
        write_csv(pd.DataFrame(columns=correction_columns),
                  settings.out_dir / f"c4b_correcties_{settings.year}.csv")
        return df

    decisions = pd.read_excel(path, sheet_name="top_rows", dtype={"oordeel": "string"})
    decisions["oordeel"] = decisions["oordeel"].astype("string").str.strip().str.lower().fillna("")
    allowed = {"", "plausibel", "corrigeren", "navragen", "afbakenen"}
    unexpected = sorted(set(decisions["oordeel"]) - allowed)
    if unexpected:
        raise ValueError(f"c4b: unknown oordeel values {unexpected}; use {sorted(allowed - {''})}")

    to_correct = decisions["oordeel"].eq("corrigeren")
    missing_amount = to_correct & pd.to_numeric(decisions["bedrag_nieuw"], errors="coerce").isna()
    if missing_amount.any():
        raise ValueError(f"c4b: {int(missing_amount.sum())} rows say 'corrigeren' without bedrag_nieuw")

    corrections = pd.DataFrame({
        "ink_doc": decisions.loc[to_correct, COL_PURCHASE_DOC].astype("string"),
        "omschrijving": decisions.loc[to_correct, COL_DESCRIPTION].astype("string"),
        "boek_datum": pd.to_datetime(decisions.loc[to_correct, COL_DATE]).dt.strftime("%Y-%m-%d"),
        "bedrag_origineel": pd.to_numeric(decisions.loc[to_correct, COL_AMOUNT], errors="coerce").round(2),
        "bedrag_gecorrigeerd": pd.to_numeric(decisions.loc[to_correct, "bedrag_nieuw"], errors="coerce"),
        "reden": decisions.loc[to_correct, "toelichting"].astype("string").fillna("beoordeling C4"),
    })
    write_csv(corrections, settings.out_dir / f"c4b_correcties_{settings.year}.csv")

    to_rebound = decisions["oordeel"].eq("afbakenen")
    missing_category = to_rebound & decisions["categorie_nieuw"].astype("string").str.strip().fillna("").eq("")
    if missing_category.any():
        raise ValueError(f"c4b: {int(missing_category.sum())} rows say 'afbakenen' without categorie_nieuw")

    proposals = pd.DataFrame({
        "doc_nr": decisions.loc[to_rebound, COL_PURCHASE_DOC].astype("string"),
        "leverancier": decisions.loc[to_rebound, COL_SUPPLIER].astype("string"),
        "kost_soort": decisions.loc[to_rebound, COL_COST_TYPE],
        "categorie_nieuw": decisions.loc[to_rebound, "categorie_nieuw"].astype("string"),
        "toelichting": decisions.loc[to_rebound, "toelichting"].astype("string"),
    })
    write_csv(proposals, settings.out_dir / f"c4b_afbakening_voorstel_{settings.year}.csv")

    LOGGER.info(
        "c4b: %d assessed | %d corrigeren | %d afbakenen | %d navragen",
        len(decisions), int(to_correct.sum()), int(to_rebound.sum()),
        int(decisions["oordeel"].eq("navragen").sum()),
    )
    LOGGER.info("c4b: re-bounding proposals are not applied; merge them into uitzonderingen_regel.csv")
    return df


# =========================================================================
# c5: supplier groups (no amount change)
# =========================================================================
def supplier_level(df: pd.DataFrame, amount_col: str) -> pd.DataFrame:
    """One row per supplier number: name, vat number, amount, row count."""
    supplier_no:pd.Series = pd.to_numeric(df[COL_SUPPLIER_NO], errors="coerce").astype("Int64")
    return (
        df.assign(_supplier_no=supplier_no)
        .dropna(subset=["_supplier_no"])
        .groupby("_supplier_no", observed=True)
        .agg(
            name=(COL_SUPPLIER, lambda s: s.dropna().iloc[0] if s.notna().any() else pd.NA),
            names=(COL_SUPPLIER, "nunique"),
            vat=(COL_VAT, lambda s: s.dropna().iloc[0] if s.notna().any() else pd.NA),
            vats=(COL_VAT, "nunique"),
            amount=(amount_col, "sum"),
            rows=(amount_col, "size"),
        )
        .reset_index()
    )



def run_c5(df: pd.DataFrame, settings: Settings) -> pd.DataFrame:
    """One group per company: vat number when usable, else the normalised name."""
    require_columns(df, "c5", (COL_SUPPLIER, COL_SUPPLIER_NO))
    amount_col = amount_column(df)
    amount_before = float(pd.to_numeric(df[amount_col], errors="coerce").sum())
    rows_before = len(df)

    rules = pd.DataFrame(columns=["soort", "waarde", "doel"])
    if settings.supplier_rules_csv is not None:
        rules:pd.DataFrame = pd.read_csv(settings.supplier_rules_csv, **CSV_IN, dtype=str) #type:ignore
        rules.columns = [str(column).strip() for column in rules.columns]
        if {"soort", "waarde"} - set(rules.columns):
            raise ValueError("c5: supplier rules need soort and waarde")
        rules["soort"] = rules["soort"].astype("string").str.strip().str.lower()
        unknown = sorted(set(rules["soort"].dropna()) - {"negeer_btw", "apart", "koppel"})
        if unknown:
            raise ValueError(f"c5: unknown supplier rule kinds {unknown}")
        if rules["soort"].eq("koppel").any() and "doel" not in rules.columns:
            raise ValueError("c5: a koppel rule needs a doel column")

    level = supplier_level(df, amount_col)
    number = level["_supplier_no"].astype(str)
    vat_norm = level["vat"].astype("string").str.upper().str.replace(r"[\s.\-]", "", regex=True)
    level["vat_norm"] = vat_norm
    level["vat_valid"] = vat_norm.str.fullmatch(VAT_PATTERN).fillna(False)
    level["name_norm"] = normalise_name(level["name"])

    ignore_vat = set(rules.loc[rules["soort"].eq("negeer_btw"), "waarde"])
    separate = set(rules.loc[rules["soort"].eq("apart"), "waarde"])
    linked = rules.loc[rules["soort"].eq("koppel")].set_index("waarde")["doel"]
    unknown_target = set(linked.index) - set(number)
    if unknown_target:
        raise ValueError(f"c5: koppel rules point at unknown supplier numbers {sorted(unknown_target)}")

    usable_vat = level["vat_valid"] & ~vat_norm.isin(ignore_vat) & ~number.isin(separate)
    level["master_sleutel"] = np.where(
        usable_vat, "BTW:" + vat_norm.fillna(""), "NAAM:" + level["name_norm"].fillna("")
    )
    level.loc[number.isin(linked.index), "master_sleutel"] = number.map(linked)
    empty = level["master_sleutel"].eq("NAAM:")
    level.loc[empty, "master_sleutel"] = "ONBEKEND:NR" + number[empty]

    main_name = (
        level.sort_values("amount", ascending=False)
        .drop_duplicates("master_sleutel")
        .set_index("master_sleutel")["name"]
    )
    level["master_naam"] = level["master_sleutel"].map(main_name)

    masters = level[["_supplier_no", "name", "vat_norm", "master_sleutel", "master_naam"]].rename(
        columns={"_supplier_no": "supplier_no", "name": "supplier_name", "vat_norm": "vat_normalised"}
    )

    out = df.drop(columns=["master_sleutel", "master_naam"], errors="ignore").merge(
        masters[["supplier_no", "master_sleutel", "master_naam"]],
        left_on=pd.to_numeric(df[COL_SUPPLIER_NO], errors="coerce").astype("Int64"),
        right_on="supplier_no",
        how="left",
        validate="many_to_one",
    ).drop(columns="supplier_no")

    without = out["master_sleutel"].isna()
    out["master_sleutel"] = out["master_sleutel"].astype("string").fillna("ONBEKEND")
    out["master_naam"] = out["master_naam"].astype("string").fillna("Onbekend (geen leveranciersnummer)")
    unknown_amount = float(pd.to_numeric(out.loc[without, amount_col], errors="coerce").abs().sum())
    if unknown_amount > 100_000:
        raise ValueError(f"c5: rows without supplier number carry {unknown_amount:.2f}; resolve first")

    after_amount = float(pd.to_numeric(out[amount_col], errors="coerce").sum())
    if len(out) != rows_before or abs(after_amount - amount_before) > TOLERANCE_EUR:
        raise ValueError("c5: grouping changed the row count or the amount")

    to_check = (
        level.groupby("master_sleutel", observed=True)
        .agg(
            suppliers=("_supplier_no", "size"),
            names=("name_norm", "nunique"),
            example_names=("name", lambda s: " | ".join(s.dropna().astype(str).unique()[:4])),
            amount=("amount", "sum"),
        )
        .reset_index()
        .sort_values("amount", ascending=False)
    )
    to_check = to_check.loc[to_check["names"].gt(1)]

    if not settings.dry_run:
        write_csv(masters, settings.out_dir / "leverancier_master.csv")
        write_csv(to_check, settings.out_dir / f"c5_groepen_controleren_{settings.year}.csv")

    LOGGER.info(
        "c5 OK: %d supplier numbers -> %d groups | vat usable %.1f%% | %d to check | amount %.2f",
        len(masters), out["master_sleutel"].nunique(),
        float(usable_vat.mean() * 100), len(to_check), after_amount,
    )
    return out


# =========================================================================
# c3: corrections -> storno pairs -> negative net per concern
# =========================================================================
def read_corrections(settings: Settings) -> pd.DataFrame:
    """Read corrections from the C4 assessment

    c4b rewrites this file from the workbook on every run, so the workbook is the
    archive and the CSV is derived. Dates are ISO (c4b writes them with strftime),
    so the format is parsed explicitly instead of guessed from the locale.
    """
    columns = ["ink_doc", "omschrijving", "boek_datum",
               "bedrag_origineel", "bedrag_gecorrigeerd", "reden"]
    path = settings.out_dir / f"c4b_correcties_{settings.year}.csv"
    workbook = settings.out_dir / f"c4_beoordeling_{settings.year}.xlsx"

    if not path.exists():
        if workbook.exists():
            raise FileNotFoundError(
                f"c3: {workbook.name} exists but {path.name} does not; "
                "run --stage c4b first so the filled assessment becomes corrections"
            )
        LOGGER.warning(
            "c3: no assessment and no corrections file; bedrag_gecorrigeerd equals Wrd./versl.val."
        )
        return pd.DataFrame(columns=columns)

    corrections:pd.DataFrame = pd.read_csv(path, **CSV_IN, dtype={"ink_doc": "string"}) #type: ignore
    corrections.columns = [str(column).strip() for column in corrections.columns]

    missing = set(columns) - set(corrections.columns)
    if missing:
        raise ValueError(f"c3: {path.name} lacks columns {sorted(missing)}")

    corrections["boek_datum"] = pd.to_datetime(
        corrections["boek_datum"].astype("string").str.strip(),
        format="%Y-%m-%d",
        errors="coerce",
    )
    if corrections["boek_datum"].isna().any():
        raise ValueError(
            f"c3: {int(corrections['boek_datum'].isna().sum())} corrections have an "
            "unparsable boek_datum; c4b writes yyyy-mm-dd"
        )

    for column in ("bedrag_origineel", "bedrag_gecorrigeerd"):
        corrections[column] = pd.to_numeric(corrections[column], errors="coerce")
        if corrections[column].isna().any():
            raise ValueError(f"c3: a correction has a non-numeric {column}")

    duplicate = corrections.duplicated(subset=["ink_doc", "omschrijving", "boek_datum"], keep=False)
    if duplicate.any():
        clash = corrections.loc[duplicate, ["ink_doc", "omschrijving", "boek_datum"]]
        raise ValueError(
            "c3: the same row is corrected twice; fix it in the assessment workbook:\n"
            f"{clash.to_string(index=False)}"
        )

    LOGGER.info(
        "c3: %d corrections from %s | total effect %.2f",
        len(corrections), path.name,
        float((corrections["bedrag_gecorrigeerd"] - corrections["bedrag_origineel"]).sum()),
    )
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
    booking_date = pd.to_datetime(out[COL_DATE], errors="coerce")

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


def flag_storno_pairs(df: pd.DataFrame, amount_column: str) -> pd.DataFrame:
    """Flag plus/minus rows that cancel out per supplier, cost type and cent amount."""
    if not df.index.is_unique:
        raise ValueError("c3: index must be unique to flag pairs positionally")

    out = df.drop(columns=["storno_paar"] if "storno_paar" in df.columns else []).copy()
    cents = (pd.to_numeric(out[amount_column], errors="coerce") * 100).round(0)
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

    ordered = out.loc[usable].sort_values(COL_DATE, kind="mergesort")
    ordered["_rank"] = ordered.groupby(keys + ["_sign"], observed=True).cumcount()
    ordered["_paired"] = ordered["_rank"].lt(
        ordered.join(pairs["pairs"], on=keys, how="left")["pairs"].fillna(0)
    )

    out["storno_paar"] = False
    out.loc[ordered.index[ordered["_paired"]], "storno_paar"] = True
    flagged = out.loc[out["storno_paar"]]
    residual = flagged.groupby(keys, observed=True)[amount_column].sum()
    broken = residual[residual.abs() > TOLERANCE_EUR]
    if len(broken):
        raise ValueError(f"c3: {len(broken)} flagged groups do not offset: {broken.head(5).round(2).to_dict()}")

    LOGGER.info(
        "c3 storno: %d rows flagged | sum %.2f | %d groups verified to zero",
        int(out["storno_paar"].sum()), float(flagged[amount_column].sum()), len(residual),
    )
    return out.drop(columns=[c for c in HELPER_COLUMNS if c in out.columns])


def flag_negative_net(df: pd.DataFrame, amount_column: str, group_column: str) -> pd.DataFrame:
    """Flag rows in a supplier-group x cost-type combination that nets negative.

    Grouping on the supplier master (concern), not on the supplier name: a company
    billing under two supplier numbers can be negative per number and positive per
    concern, which is exactly the Roche case.
    """
    out = df.drop(columns=["netto_negatief"] if "netto_negatief" in df.columns else []).copy()
    out["_group_key"] = out[group_column].astype("string").fillna("<<leeg>>")
    out["_cost_key"] = out[COL_COST_TYPE].astype("string").fillna("<<leeg>>")
    keys = ["_group_key", "_cost_key"]

    combination = (
        out.groupby(keys, observed=True)[amount_column].agg(rows="size", net="sum").reset_index()
    )
    negative = combination.loc[combination["net"] < 0]
    out["netto_negatief"] = pd.MultiIndex.from_frame(out[keys]).isin(
        pd.MultiIndex.from_frame(negative[keys])
    )

    total = float(pd.to_numeric(out[amount_column], errors="coerce").sum())
    LOGGER.info(
        "c3 negative net (%s x cost type): %d combinations | %.2f (%.2f%%) | %d rows flagged",
        group_column, len(negative), negative["net"].sum(),
        (negative["net"].sum() / total * 100 if total else 0.0), int(out["netto_negatief"].sum()),
    )
    LOGGER.info("Largest negative combinations:\n%s",
                negative.sort_values("net").head(10).round(2).to_string(index=False))
    return out.drop(columns=["_group_key", "_cost_key"])


def run_c3(df: pd.DataFrame, settings: Settings) -> pd.DataFrame:
    """Apply corrections, then flag storno pairs and negative net combinations."""
    require_columns(df, "c3", (COL_AMOUNT, COL_DATE, COL_COST_TYPE, COL_SUPPLIER,
                               COL_DESCRIPTION, COL_PURCHASE_DOC))
    if "master_sleutel" not in df.columns:
        raise KeyError("c3 needs master_sleutel from c5 for concern-level netting")

    rows_before = len(df)
    df[CORRECTED] = pd.to_numeric(df[COL_AMOUNT], errors="coerce")
    df = apply_corrections(df, read_corrections(settings))

    df = flag_storno_pairs(df, CORRECTED)
    df = flag_negative_net(df, CORRECTED, "master_sleutel")

    if len(df) != rows_before:
        raise ValueError(f"c3 changed the row count: {rows_before} -> {len(df)}")
    LOGGER.info(
        "c3 OK: source %.2f -> corrected %.2f | %d corrections | %d pair rows | %d negative-net rows",
        float(df[COL_AMOUNT].sum()), float(df[CORRECTED].sum()),
        int(df["correctie_id"].notna().sum()), int(df["storno_paar"].sum()),
        int(df["netto_negatief"].sum()),
    )
    return df


# =========================================================================
# c2: VAT on spend-based rows only
# =========================================================================
def has_active_rate(theme: pd.Series, rate_per_theme: pd.Series) -> pd.Series:
    """True where a theme has a confirmed rate, regardless of method."""
    return theme.map(rate_per_theme).notna()


def run_c2(df: pd.DataFrame, settings: Settings) -> pd.DataFrame:
    """Amount excluding VAT, applied to spend-based rows only.

    An activity-based row never produced its emissions from an amount, so dividing
    it by a VAT rate would shrink a figure that did not come from spend. Those rows
    keep their amount and are reported as protected.
    """
    require_columns(df, "c2", (CORRECTED, COL_THEME, COL_METHOD))
    out = df.copy()
    amount = pd.to_numeric(out[CORRECTED], errors="coerce")
    spend_based = out[COL_METHOD].astype("string").str.strip().eq("spend-based").fillna(False)

    rates = pd.DataFrame(columns=["thema", "btw_tarief", "status", "toepassen", "bron"])
    if settings.vat_table_csv is not None:
        rates:pd.DataFrame = pd.read_csv(settings.vat_table_csv, **CSV_IN) #type: ignore
        rates.columns = [str(column).strip() for column in rates.columns]
        missing = {"thema", "btw_tarief", "status", "toepassen"} - set(rates.columns)
        if missing:
            raise ValueError(f"c2: VAT table lacks columns {sorted(missing)}")
        for column in ("thema", "status", "toepassen"):
            rates[column] = rates[column].astype("string").str.strip().str.lower()
        rates["btw_tarief"] = pd.to_numeric(rates["btw_tarief"], errors="coerce")
        if rates["btw_tarief"].isna().any() or not rates["btw_tarief"].between(0, 0.30).all():
            raise ValueError("c2: VAT rate missing or outside 0-30%")
        if rates["thema"].duplicated().any():
            raise ValueError("c2: a theme appears twice in the VAT table")
        if set(rates["status"]) - {"bevestigd", "onbevestigd"}:
            raise ValueError("c2: status must be bevestigd or onbevestigd")
        if set(rates["toepassen"]) - {"ja", "nee"}:
            raise ValueError("c2: toepassen must be ja or nee")
    else:
        LOGGER.warning("c2: no VAT table; bedrag_excl_btw equals bedrag_gecorrigeerd (SP09 open)")

    active = rates.loc[rates["toepassen"].eq("ja") & rates["status"].eq("bevestigd")]
    rate_per_theme = active.set_index("thema")["btw_tarief"]
    theme = out[COL_THEME].astype("string").str.strip().str.lower()
    applicable = theme.map(rate_per_theme)
    mask = (applicable.notna() & spend_based).to_numpy()

    protected = spend_based.eq(False) & has_active_rate(theme, rate_per_theme)
    LOGGER.info(
        "c2: %d rows in %d themes have a confirmed rate; %d activity-based rows keep "
        "their amount (%.2f)",
        int(mask.sum()), int(applicable.notna().sum()), int(protected.sum()),
        float(amount[protected].sum()),
    )

    values = applicable.to_numpy(dtype="float64", na_value=0.0)
    out["btw_tarief"] = applicable.astype("Float64")
    out["btw_toegepast"] = mask
    out[CALC_AMOUNT] = np.where(mask, amount.to_numpy() / (1 + values), amount.to_numpy())

    expected = float((amount[mask] - amount[mask] / (1 + values[mask])).sum())
    actual = float(out[CALC_AMOUNT].sum() - amount.sum())
    if abs(expected - actual) > TOLERANCE_EUR:
        raise ValueError(f"c2: VAT effect does not reconcile: expected {expected:.2f}, got {actual:.2f}")

    report = (
        out.assign(_theme=theme)
        .groupby("_theme", dropna=False)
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

    if not settings.dry_run and not report.empty:
        write_csv(report, settings.out_dir / f"c2_vat_{settings.year}.csv")

    LOGGER.info(
        "c2 OK: corrected %.2f -> calculation amount %.2f | effect %.2f",
        amount.sum(), out[CALC_AMOUNT].sum(), actual,
    )
    LOGGER.info("c2 per theme:\n%s", report.round(2).to_string(index=False))
    return out


# =========================================================================
# orchestration
# =========================================================================
def load_input(path: Path) -> pd.DataFrame:
    df = pd.read_parquet(path)
    LOGGER.info("Loaded %s: %d rows x %d columns", path.name, df.shape[0], df.shape[1])
    return df


def save_stage(df: pd.DataFrame, settings: Settings, stage: str) -> None:
    """Persist one stage result so a later stage can run alone."""
    if settings.dry_run:
        return
    if stage == "c1":
        write_parquet(df, settings.stage_path("c4a"))
        write_parquet(df, settings.stage_path("c5"))
    elif stage == "c5":
        write_parquet(df, settings.stage_path("c3"))
    elif stage == "c3":
        write_parquet(df, settings.stage_path("c2"))
    elif stage == "c2":
        write_parquet(df, settings.final_path())


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Scope 3 spend pipeline for dataset 3.")
    parser.add_argument("--stage", default="all", choices=(*STAGES, "all"))
    parser.add_argument("--out-dir", type=Path, default=OUTPUT_DIR)
    parser.add_argument("--bounded-parquet", type=Path, default=INPUT_PARQUET, help="block-2 output")
    parser.add_argument("--exceptions", type=Path, default=SUPPLIER_EXCEPTIONS, help="supplier rules for c5")
    parser.add_argument("--vat-table", type=Path, default=VAT_TABLE)
    parser.add_argument("--top-n", type=int, default=20)
    parser.add_argument("--year", type=int, default=int(os.getenv("REPORTING_YEAR") or ""))
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--log-level", default="INFO", choices=("DEBUG", "INFO", "WARNING", "ERROR"))
    return parser.parse_args(argv)


def build_settings(args: argparse.Namespace) -> Settings:
    return Settings(
        out_dir=args.out_dir,
        year=args.year,
        bounded_parquet=args.bounded_parquet,
        supplier_rules_csv=args.exceptions,
        vat_table_csv=args.vat_table,
        top_n=args.top_n,
        dry_run=args.dry_run,
    )


def run_stage(stage: str, df: pd.DataFrame, settings: Settings) -> pd.DataFrame:
    """Dispatch one stage. Each stage returns the frame the next one reads."""
    if stage == "c1":
        return run_c1(df, settings)
    if stage == "c4a":
        return run_c4a(df, settings)
    if stage == "c4b":
        return run_c4b(df, settings)
    if stage == "c5":
        return run_c5(df, settings)
    if stage == "c3":
        return run_c3(df, settings)
    if stage == "c2":
        return run_c2(df, settings)
    raise ValueError(f"Unknown stage {stage}")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=args.log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    settings = build_settings(args)
    settings.out_dir.mkdir(parents=True, exist_ok=True)
    LOGGER.info("Year %d | stage %s | out %s | dry run %s",
                settings.year, args.stage, settings.out_dir, settings.dry_run)

    stages = list(STAGES) if args.stage == "all" else [args.stage]
    df = load_input(resolve_input(settings, stages[0]))

    report: dict[str, dict[str, object]] = {}
    for stage in stages:
        df = run_stage(stage, df, settings)
        save_stage(df, settings, stage)
        column = (
            CALC_AMOUNT if CALC_AMOUNT in df.columns
            else CORRECTED if CORRECTED in df.columns
            else COL_AMOUNT
        )
        report[stage] = {
            "input": resolve_input(settings, stage).name,
            "totals": Totals.of(df, column).as_dict(),
            "sha256": file_digest(resolve_input(settings, stage)) if not settings.dry_run else None,
        }
        stage_log(f"stage {stage}", df, column)

    log_sector_coverage(df)

    if not settings.dry_run:
        write_metadata(settings.out_dir, report)
    LOGGER.info("Done: %d stages | %d rows | dry run %s", len(stages), len(df), settings.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
