"""Builds the PaddleOCR-based master dataset, writing to separate *_paddle
output paths so it never overwrites the Vision-based reference dataset.

Default mode calls the hosted PaddleOCR-VL API (see paddleocr_vl_api.py):
one job submission processes a whole PDF (all its pages) server-side and
returns each page already parsed into markdown - with tables embedded as
raw HTML <table> markup, not pipe syntax - so this does NOT reuse
extract_pdf_table.py's per-page-image OpenCV grid detection. Instead, known
unit-name rows are matched directly out of each page's parsed HTML table.
Requires the PADDLEOCR_API_TOKEN environment variable (an AI Studio access
token).

`--engine local` instead runs the original path: the paddleocr Python
library locally, per page, through extract_pdf_table.py's grid-detection
pipeline (same as before this API was added).
"""
from pathlib import Path

import os

import pandas as pd
from bs4 import BeautifulSoup

from extract_pdf_table import COLUMNS, TITLE_RE, UNITS
from paddleocr_vl_api import run_ocr_pdf
from pipeline import DATA_DIR, PDF_DIR, download_pdf, infer_caption, run, slugify_title
from schema import triage_page
from scrape_listing import fetch_all_listings

CSV_DIR_PADDLE = DATA_DIR / "monthly_csv_paddle"
MASTER_PATH_PADDLE = DATA_DIR / "bd_crime_monthly_master_paddle.csv"
BLANKS_PATH_PADDLE = DATA_DIR / "blanks_review_paddle.csv"
REJECTED_PATH = DATA_DIR / "rejected_rows.csv"


def build_page_dataframe(markdown_text):
    """Matches known unit-name rows (order-independent) out of the page's
    parsed HTML table and maps their cells onto our standard COLUMNS layout
    positionally. Header cells (with rowspan/colspan, e.g. "Recovery Cases"
    spanning 5 sub-columns) aren't reliable enough to key off of, but the
    unit names and column order are a fixed government template across the
    whole dataset - the same assumption the local OCR+grid pipeline relies
    on, and header rows simply won't match any unit name so they're skipped.
    """
    unit_lookup = {u.lower(): u for u in UNITS}
    # The source scans occasionally have "Ralway Range" (a genuine typo in
    # the government template, confirmed by inspecting the raw parsed table)
    # instead of "Railway Range" - without this alias the row reads fine but
    # fails our unit match and silently looks like a dropped/missing row.
    unit_lookup["ralway range"] = "Railway Range"
    n_numeric_cols = len(COLUMNS) - 1
    matched = {}

    soup = BeautifulSoup(markdown_text, "html.parser")
    for table in soup.find_all("table"):
        for tr in table.find_all("tr"):
            cells = [td.get_text(strip=True) for td in tr.find_all("td")]
            if not cells:
                continue
            unit = unit_lookup.get(cells[0].strip().lower())
            if unit is None:
                continue
            values = cells[1:1 + n_numeric_cols]
            values += [""] * (n_numeric_cols - len(values))
            matched[unit] = values

    if not matched:
        return None
    # Any unit the layout parser dropped/merged entirely (not just a blank
    # cell within a matched row) gets a fully-blank row here, so it still
    # shows up as reported blanks below rather than silently vanishing, and
    # every page has the same fixed 18-row shape as the rest of the dataset.
    rows_out = [[unit] + matched.get(unit, [""] * n_numeric_cols) for unit in UNITS]
    df = pd.DataFrame(rows_out, columns=COLUMNS)
    numeric_cols = [c for c in COLUMNS if c != "unit_name"]
    df[numeric_cols] = df[numeric_cols].apply(lambda s: pd.to_numeric(s, errors="coerce"))
    return df


def parse_caption(markdown_text):
    m = TITLE_RE.search(markdown_text)
    if not m:
        return None, None, False
    start_month, end_month, year = m.groups()
    is_range = end_month is not None
    label = f"{start_month}-{end_month}" if is_range else start_month
    return label, int(year), is_range


def write_job_summary(pages_ok, pages_rejected, rejected):
    """Appends a short report to the GitHub Actions job summary, if running there."""
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    lines = ["### Data validation", f"- Pages published: **{pages_ok}**", f"- Pages rejected: **{pages_rejected}**"]
    for r in rejected[:10]:
        lines.append(f"  - {r['month']} {r['year']} / {r['unit']}: {r['error'][:200]}")
    with open(path, "a") as f:
        f.write("\n".join(lines) + "\n")


def run_api():
    """Incremental: a PDF whose filename already appears in the existing
    master's source_pdf column is skipped entirely (no download, no API
    call) rather than re-submitted. Each PDF is an immutable historical
    record once published, so this is safe, and it's what makes a recurring
    monthly job cheap - only the (typically one) new month actually hits
    the paid API.

    Every page is validated (schema.triage_page) before it is published. A
    page with any invalid cell, or whose unit rows don't add up to its own
    Total row, is quarantined into data/rejected_rows.csv and left out of
    the master. A quarantined single-month PDF is retried on the next run.
    """
    PDF_DIR.mkdir(parents=True, exist_ok=True)
    CSV_DIR_PADDLE.mkdir(parents=True, exist_ok=True)

    existing_master = pd.read_csv(MASTER_PATH_PADDLE) if MASTER_PATH_PADDLE.exists() else None
    existing_blanks = pd.read_csv(BLANKS_PATH_PADDLE) if BLANKS_PATH_PADDLE.exists() else None
    already_processed = set(existing_master["source_pdf"].unique()) if existing_master is not None else set()

    listings = fetch_all_listings()
    print(f"Found {len(listings)} listing entries ({len(already_processed)} already processed)")

    new_blanks = []
    new_frames = []
    new_rejected = []
    pages_ok = 0
    pages_rejected = 0

    for entry in listings:
        pdf_path = PDF_DIR / f"{slugify_title(entry['title'])}.pdf"
        if pdf_path.name in already_processed:
            print(f"Skipping {entry['title']} ({pdf_path.name}) - already in master")
            continue

        try:
            download_pdf(entry["pdf_url"], pdf_path)
        except Exception as e:
            print(f"  [download FAILED] {entry['title']}: {e}")
            continue

        print(f"Processing {entry['title']} ({pdf_path.name}) via PaddleOCR-VL API")
        try:
            pages = run_ocr_pdf(pdf_path)
        except Exception as e:
            print(f"  [API FAILED] {entry['title']}: {e}")
            new_blanks.append({
                "source": entry["title"], "page": None,
                "month": None, "year": None, "unit": "ENTIRE FILE",
                "column": "API call failed", "note": str(e),
            })
            continue

        n_pages = len(pages)
        seen_months = set()
        for page_index, res in enumerate(pages):
            markdown_text = res.get("markdown", {}).get("text", "")
            month, year, is_annual = parse_caption(markdown_text)
            df = build_page_dataframe(markdown_text)
            if df is None:
                print(f"  page {page_index}: FAILED - no unit rows matched in markdown table")
                new_blanks.append({
                    "source": entry["title"], "page": page_index,
                    "month": None, "year": None, "unit": "ENTIRE PAGE",
                    "column": "extraction failed", "note": "no matching unit rows in markdown table",
                })
                continue

            month, year, is_annual = infer_caption(entry, pdf_path, page_index, n_pages, month, year, is_annual)

            # Some source PDFs (e.g. September 2025's) repeat the same month's
            # page twice verbatim - skip re-adding a (month, year) already
            # seen from an earlier page of this same file, rather than
            # double-counting it in the master dataset.
            if (month, year, is_annual) in seen_months:
                print(f"  page {page_index}: {month} {year} - SKIPPED (duplicate of an earlier page in this file)")
                continue
            seen_months.add((month, year, is_annual))

            df["month"] = month
            df["year"] = year
            df["is_annual_total"] = is_annual
            df["source_pdf"] = pdf_path.name

            label = f"{month} {year}"
            ok, rejected = triage_page(df)
            if not ok:
                pages_rejected += 1
                for r in rejected:
                    new_rejected.append({
                        "source": entry["title"], "page": page_index,
                        "month": month, "year": year, "unit": r["unit"],
                        "error": r["error"], "raw": r["raw"],
                    })
                print(f"  page {page_index}: {label} - REJECTED ({len(rejected)} problem(s)); first: {rejected[0]['error'][:140]}")
                continue

            pages_ok += 1
            csv_name = f"{year}-{slugify_title(str(month))}.csv" if year else f"{pdf_path.stem}-p{page_index}.csv"
            csv_path = CSV_DIR_PADDLE / csv_name
            df[COLUMNS + ["month", "year"]].to_csv(csv_path, index=False)
            new_frames.append(df)
            print(f"  page {page_index}: {label} -> {csv_path.name} (valid)")

    if not new_frames and not new_blanks and not new_rejected:
        print("\nNothing new to process.")
        return

    print(f"\nValidation: {pages_ok} page(s) passed, {pages_rejected} rejected")
    write_job_summary(pages_ok, pages_rejected, new_rejected)

    if new_rejected:
        rejected_df = pd.DataFrame(new_rejected)
        if REJECTED_PATH.exists():
            rejected_df = pd.concat([pd.read_csv(REJECTED_PATH), rejected_df], ignore_index=True)
        rejected_df = rejected_df.drop_duplicates(["source", "page", "unit", "error"], keep="last")
        rejected_df.to_csv(REJECTED_PATH, index=False)
        print(f"{len(new_rejected)} rejected row(s) logged -> {REJECTED_PATH}")

    if new_blanks:
        blanks_df = pd.DataFrame(new_blanks)
        combined_blanks = (
            pd.concat([existing_blanks, blanks_df], ignore_index=True)
            if existing_blanks is not None else blanks_df
        )
        combined_blanks.to_csv(BLANKS_PATH_PADDLE, index=False)
        print(f"\n{len(blanks_df)} new blank cells logged ({len(combined_blanks)} total) -> {BLANKS_PATH_PADDLE}")

    if new_frames:
        new_master_rows = pd.concat(new_frames, ignore_index=True)
        combined_master = (
            pd.concat([existing_master, new_master_rows], ignore_index=True)
            if existing_master is not None else new_master_rows
        )
        combined_master.to_csv(MASTER_PATH_PADDLE, index=False)
        print(f"Master table: +{len(new_master_rows)} rows ({len(combined_master)} total) -> {MASTER_PATH_PADDLE}")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--engine", choices=["api", "local"], default="api",
        help="'api' (default) uses the hosted PaddleOCR-VL API; "
             "'local' uses the paddleocr Python library, per page (original behavior).",
    )
    args = parser.parse_args()

    if args.engine == "local":
        run(
            engine="paddleocr",
            csv_dir=CSV_DIR_PADDLE,
            master_path=MASTER_PATH_PADDLE,
            blanks_path=BLANKS_PATH_PADDLE,
        )
    else:
        run_api()
