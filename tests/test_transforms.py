import pandas as pd

from transforms import dedupe_annual_vs_monthly


def frame(rows):
    return pd.DataFrame(rows, columns=["unit_name", "year", "month", "is_annual_total", "theft"])


def test_monthly_rows_win_over_annual_for_the_same_year():
    df = frame([
        ("DMP", 2020, "January", False, 1),
        ("DMP", 2020, "February", False, 2),
        ("DMP", 2020, "January-December", True, 3),
    ])
    out = dedupe_annual_vs_monthly(df)
    assert out["theft"].sum() == 3
    assert not out["is_annual_total"].any()


def test_annual_row_kept_when_year_has_no_monthly_rows():
    df = frame([
        ("DMP", 2012, "January-December", True, 50),
        ("DMP", 2020, "January", False, 1),
    ])
    out = dedupe_annual_vs_monthly(df)
    assert sorted(out["year"]) == [2012, 2020]


def test_coverage_is_per_unit_and_year():
    df = frame([
        ("DMP", 2020, "January", False, 1),
        ("CMP", 2020, "January-December", True, 9),
    ])
    assert len(dedupe_annual_vs_monthly(df)) == 2
