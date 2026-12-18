"""Parser tests on fixture HTML - no network, no OCR API."""
import pandas as pd
import pytest

from extract_pdf_table import COLUMNS, UNITS
from pipeline import infer_caption, slugify_title
from pipeline_paddle import build_page_dataframe, parse_caption

N_NUMERIC = len(COLUMNS) - 1


def row(name, values=None):
    values = list(range(1, N_NUMERIC + 1)) if values is None else values
    cells = "".join(f"<td>{v}</td>" for v in values)
    return f"<tr><td>{name}</td>{cells}</tr>"


def table(*rows):
    header = "<tr><th rowspan='2'>Names of Unit</th><th colspan='5'>Recovery Cases</th></tr>"
    return f"<table>{header}{''.join(rows)}</table>"


def test_full_page_has_all_units_in_template_order():
    df = build_page_dataframe(table(*[row(u) for u in UNITS]))
    assert list(df["unit_name"]) == UNITS
    assert list(df.columns) == COLUMNS
    assert df.drop(columns="unit_name").notna().all().all()


def test_unit_order_in_source_does_not_matter():
    df = build_page_dataframe(table(*[row(u) for u in reversed(UNITS)]))
    assert list(df["unit_name"]) == UNITS


def test_ralway_range_typo_is_aliased():
    rows = [row(u) for u in UNITS if u != "Railway Range"] + [row("Ralway Range", [9] * N_NUMERIC)]
    df = build_page_dataframe(table(*rows))
    assert (df.loc[df.unit_name == "Railway Range", "dacoity"] == 9).all()


def test_missing_unit_becomes_all_nan_row():
    df = build_page_dataframe(table(*[row(u) for u in UNITS if u != "SMP"]))
    smp = df[df.unit_name == "SMP"].drop(columns="unit_name")
    assert len(df) == len(UNITS)
    assert smp.isna().all().all()


def test_short_row_is_padded_with_nan():
    df = build_page_dataframe(table(row("DMP", [1, 2, 3])))
    dmp = df[df.unit_name == "DMP"].iloc[0]
    assert dmp["murder"] == 3
    assert pd.isna(dmp["total_cases"])


def test_non_numeric_and_empty_cells_become_nan():
    values = [1, "1O", "", 4] + [0] * (N_NUMERIC - 4)
    df = build_page_dataframe(table(row("DMP", values)))
    dmp = df[df.unit_name == "DMP"].iloc[0]
    assert dmp["dacoity"] == 1 and dmp["speedy_trial"] == 4
    assert pd.isna(dmp["robbery"]) and pd.isna(dmp["murder"])


def test_header_rows_are_ignored_and_no_match_returns_none():
    assert build_page_dataframe(table()) is None
    assert build_page_dataframe("<p>no table here</p>") is None


@pytest.mark.parametrize("text, expected", [
    ("Crime Statistics in June 2023", ("June", 2023, False)),
    ("Crime Statistics in January-December 2019", ("January-December", 2019, True)),
    ("crime statistic in March 2021", ("March", 2021, False)),
    ("no caption on this page", (None, None, False)),
])
def test_parse_caption(text, expected):
    assert parse_caption(text) == expected


def test_infer_caption_keeps_parsed_values():
    assert infer_caption({}, None, 0, 1, "May", 2024, False) == ("May", 2024, False)


class _Pdf:
    stem = "crime-statistics-2021"


@pytest.mark.parametrize("page, expected", [
    (0, ("January", 2021, False)),
    (11, ("December", 2021, False)),
    (12, ("January-December", 2021, True)),
])
def test_infer_caption_for_13_page_annual_pdf(page, expected):
    assert infer_caption({}, _Pdf, page, 13, None, None, False) == expected


def test_infer_caption_single_pdf_falls_back_to_listing_entry():
    entry = {"month": "August", "year": 2025}
    assert infer_caption(entry, _Pdf, 0, 1, None, None, False) == ("August", 2025, False)


def test_slugify_title():
    assert slugify_title("Crime Statistics, July-2025") == "crime-statistics-july-2025"
