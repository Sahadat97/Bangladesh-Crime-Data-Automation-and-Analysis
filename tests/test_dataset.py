"""Invariants the real master dataset must always satisfy."""
import pandas as pd
import pytest

from conftest import MASTER_PATH
from extract_pdf_table import UNITS

CRIME = [
    "dacoity", "robbery", "murder", "speedy_trial", "riot", "woman_child_repression",
    "kidnapping", "police_assault", "burglary", "theft", "other_cases",
]
RECOVERY = ["r_arms_act", "r_explosive_act", "r_narcotics", "r_smuggling"]
NUMERIC = CRIME + RECOVERY + ["total_recovery_cases", "total_cases"]
PERIOD = ["year", "month", "is_annual_total"]


@pytest.fixture(scope="module")
def master():
    return pd.read_csv(MASTER_PATH)


def test_no_blank_cells(master):
    assert master.isna().sum().sum() == 0


def test_no_negative_values(master):
    assert (master[NUMERIC] < 0).sum().sum() == 0


def test_numeric_values_are_whole_numbers(master):
    assert ((master[NUMERIC] % 1) == 0).all().all()


def test_source_pdf_always_present(master):
    assert master["source_pdf"].astype(str).str.len().gt(0).all()


def test_no_duplicate_unit_period_rows(master):
    assert not master.duplicated(["unit_name", *PERIOD]).any()


def test_every_period_has_the_standard_units_and_total(master):
    expected = set(UNITS)
    for key, g in master.groupby(PERIOD):
        got = set(g["unit_name"])
        # 2010-2018 annual tables also carry an ATU row.
        assert expected <= got <= expected | {"ATU"}, key


def test_each_monthly_year_has_12_months_plus_one_annual_row(master):
    monthly = master[~master.is_annual_total].groupby("year")["month"].nunique()
    assert (monthly <= 12).all()
    annual = master[master.is_annual_total].groupby("year")["month"].unique()
    assert all(list(v) == ["January-December"] for v in annual)


def test_recovery_total_equals_sum_of_recovery_columns(master):
    assert (master[RECOVERY].sum(axis=1) == master["total_recovery_cases"]).all()


def test_total_cases_equals_crimes_plus_recovery(master):
    expected = master[CRIME].sum(axis=1) + master["total_recovery_cases"]
    assert (expected == master["total_cases"]).all()


def test_units_sum_to_total_row_for_every_period(master):
    cols = CRIME + RECOVERY + ["total_recovery_cases", "total_cases"]
    bad = []
    for key, g in master.groupby(PERIOD):
        units = g[g.unit_name != "Total"][cols].sum()
        total = g[g.unit_name == "Total"][cols].iloc[0]
        if (units != total).any():
            bad.append(key)
    assert not bad, f"unit rows do not add up to the Total row in: {bad}"
