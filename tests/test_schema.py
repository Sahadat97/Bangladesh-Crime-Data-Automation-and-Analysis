import pandas as pd
import pytest

import pipeline_paddle
from conftest import MASTER_PATH
from extract_pdf_table import COLUMNS
from schema import CrimeRecord, check_total_row, triage_page, validate_rows


@pytest.fixture(scope="module")
def master():
    return pd.read_csv(MASTER_PATH)


@pytest.fixture
def page(master):
    """One real, valid monthly page (June 2023)."""
    p = master[(master.year == 2023) & (master.month == "June")]
    return p.reset_index(drop=True).copy()


def test_whole_master_validates(master):
    assert validate_rows(master) == []


def test_valid_page_passes_triage(page):
    assert triage_page(page) == (True, [])


def test_negative_value_is_rejected(page):
    page.loc[1, "robbery"] = -1
    ok, rejected = triage_page(page)
    assert not ok and rejected[0]["unit"] == page.loc[1, "unit_name"]
    assert "robbery" in rejected[0]["error"]


def test_blank_cell_is_rejected(page):
    page["theft"] = page["theft"].astype(float)
    page.loc[2, "theft"] = float("nan")
    ok, rejected = triage_page(page)
    assert not ok and "theft" in rejected[0]["error"]


def test_fractional_value_is_rejected(page):
    page["murder"] = page["murder"].astype(float)
    page.loc[0, "murder"] = 2.5
    assert not triage_page(page)[0]


def test_unknown_unit_and_bad_month_are_rejected(page):
    page.loc[0, "unit_name"] = "DMPP"
    assert "unknown unit" in triage_page(page)[1][0]["error"]
    page.loc[0, "unit_name"] = "DMP"
    page["month"] = "Junee"
    assert not triage_page(page)[0]


def test_annual_flag_must_match_month_label(page):
    page["is_annual_total"] = True
    assert "is_annual_total" in triage_page(page)[1][0]["error"]


def test_total_cases_mismatch_is_rejected(page):
    page.loc[3, "total_cases"] += 10
    assert "total_cases" in triage_page(page)[1][0]["error"]


def test_digit_swap_that_passes_every_row_is_caught_by_total_row_check(page):
    # Move one case between two columns of the same row, keeping the row
    # internally consistent - only the page-level Total row can expose it.
    page.loc[0, "theft"] += 1
    page.loc[0, "total_cases"] += 1
    assert validate_rows(page) == []
    ok, rejected = triage_page(page)
    assert not ok and rejected[0]["unit"] == "PAGE"
    assert "theft" in check_total_row(page)


def test_missing_total_row_is_reported(page):
    assert check_total_row(page[page.unit_name != "Total"]) == "no Total row on the page"


# --- run_api: a bad page is quarantined, a good one is published ----------

def _html(page):
    rows = "".join(
        "<tr><td>{}</td>{}</tr>".format(r.unit_name, "".join(f"<td>{r[c]}</td>" for c in COLUMNS[1:]))
        for _, r in page.iterrows()
    )
    return f"Crime Statistics in June 2023 <table>{rows}</table>"


def test_run_api_publishes_good_page_and_quarantines_bad_one(tmp_path, monkeypatch, page):
    bad = page.copy()
    bad.loc[0, "robbery"] += 1  # unit rows no longer add up to Total, row still valid
    bad.loc[0, "total_cases"] += 1

    pages = [{"markdown": {"text": _html(page)}}]
    monkeypatch.setattr(pipeline_paddle, "PDF_DIR", tmp_path / "pdfs")
    monkeypatch.setattr(pipeline_paddle, "CSV_DIR_PADDLE", tmp_path / "csv")
    monkeypatch.setattr(pipeline_paddle, "MASTER_PATH_PADDLE", tmp_path / "master.csv")
    monkeypatch.setattr(pipeline_paddle, "BLANKS_PATH_PADDLE", tmp_path / "blanks.csv")
    monkeypatch.setattr(pipeline_paddle, "REJECTED_PATH", tmp_path / "rejected.csv")
    monkeypatch.setattr(pipeline_paddle, "download_pdf", lambda url, dest, **k: None)
    monkeypatch.setattr(pipeline_paddle, "fetch_all_listings", lambda: [
        {"title": "Crime Statistics, June-2023", "month": "June", "year": 2023, "pdf_url": "x"},
    ])

    monkeypatch.setattr(pipeline_paddle, "run_ocr_pdf", lambda p: [{"markdown": {"text": _html(bad)}}])
    pipeline_paddle.run_api()
    assert not (tmp_path / "master.csv").exists()
    rejected = pd.read_csv(tmp_path / "rejected.csv")
    assert rejected.iloc[0]["unit"] == "PAGE" and "robbery" in rejected.iloc[0]["error"]

    monkeypatch.setattr(pipeline_paddle, "run_ocr_pdf", lambda p: pages)
    pipeline_paddle.run_api()
    published = pd.read_csv(tmp_path / "master.csv")
    assert len(published) == 18 and published["month"].eq("June").all()
    assert validate_rows(published) == []


def test_crime_record_rejects_unexpected_fields():
    with pytest.raises(Exception):
        CrimeRecord.model_validate({"unit_name": "DMP", "bogus": 1})
