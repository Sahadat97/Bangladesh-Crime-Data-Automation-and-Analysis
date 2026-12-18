import pandas as pd
import pytest
from fastapi.testclient import TestClient

from api.main import app
from conftest import MASTER_PATH
from schema import CrimeRecord

client = TestClient(app)


@pytest.fixture(scope="module")
def master():
    return pd.read_csv(MASTER_PATH)


def test_health_reports_dataset_size_and_latest_period(master):
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["rows"] == len(master)
    assert body["first_year"] == 2010
    assert body["latest_period"].split()[1].isdigit()


def test_units_lists_every_unit_including_total(master):
    units = client.get("/units").json()
    assert units == sorted(master.unit_name.unique())
    assert "Total" in units and "DMP" in units


def test_records_filter_by_unit_year_month(master):
    r = client.get("/records", params={"unit": "DMP", "year": 2023, "month": "June"}).json()
    assert r["total"] == 1
    expected = master[(master.unit_name == "DMP") & (master.year == 2023) & (master.month == "June")].iloc[0]
    assert r["items"][0]["theft"] == expected["theft"]
    CrimeRecord.model_validate(r["items"][0])


def test_records_annual_filter(master):
    r = client.get("/records", params={"year": 2015, "annual": True, "limit": 1000}).json()
    assert r["total"] == len(master[(master.year == 2015) & master.is_annual_total])
    assert all(i["is_annual_total"] for i in r["items"])


def test_records_pagination():
    first = client.get("/records", params={"limit": 5}).json()
    nxt = client.get("/records", params={"limit": 5, "offset": 5}).json()
    assert len(first["items"]) == 5 and first["total"] == nxt["total"]
    assert first["items"] != nxt["items"]


@pytest.mark.parametrize("params, status", [
    ({"month": "Junee"}, 422),
    ({"year": 1999}, 422),
    ({"limit": 0}, 422),
    ({"limit": 5000}, 422),
    ({"unit": "Nowhere"}, 404),
])
def test_records_rejects_bad_input(params, status):
    assert client.get("/records", params=params).status_code == status


def test_summary_matches_sum_of_monthly_total_rows(master):
    body = client.get("/summary", params={"year": 2023}).json()
    monthly = master[(master.unit_name == "Total") & (master.year == 2023) & ~master.is_annual_total]
    assert body["periods"] == 12
    assert body["totals"]["total_cases"] == monthly.total_cases.sum()
    assert body["totals"]["theft"] == monthly.theft.sum()


def test_summary_uses_annual_row_for_years_without_monthly_data(master):
    body = client.get("/summary", params={"year": 2015}).json()
    annual = master[(master.unit_name == "Total") & (master.year == 2015)]
    assert body["periods"] == 1
    assert body["totals"]["total_cases"] == annual.total_cases.iloc[0]


def test_summary_for_one_unit(master):
    body = client.get("/summary", params={"unit": "CMP", "year": 2023}).json()
    expected = master[(master.unit_name == "CMP") & (master.year == 2023) & ~master.is_annual_total]
    assert body["unit"] == "CMP"
    assert body["totals"]["robbery"] == expected.robbery.sum()


def test_summary_errors():
    assert client.get("/summary", params={"unit": "Nowhere"}).status_code == 404
    assert client.get("/summary", params={"year": 2099}).status_code == 404
