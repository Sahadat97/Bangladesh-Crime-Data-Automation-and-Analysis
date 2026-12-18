"""Read-only JSON API over the validated crime dataset.

Run:  uvicorn api.main:app --reload     (interactive docs at /docs)
Set CRIME_DATA_PATH to point at a different CSV.
"""
import os
import sys
from functools import lru_cache
from pathlib import Path
from typing import List, Literal, Optional

import pandas as pd
from fastapi import Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent
for sub in ("scraper", "app"):
    sys.path.insert(0, str(ROOT / sub))

from schema import ANNUAL_LABEL, CRIME_FIELDS, MONTHS, NUMERIC_FIELDS, CrimeRecord  # noqa: E402
from transforms import dedupe_annual_vs_monthly  # noqa: E402

DEFAULT_DATA_PATH = ROOT / "data" / "bd_crime_monthly_master_paddle.csv"

app = FastAPI(
    title="Bangladesh Crime Statistics API",
    description="Monthly police crime statistics by unit, parsed from scanned reports and validated.",
    version="1.0.0",
)


@lru_cache(maxsize=1)
def _load(path: str) -> pd.DataFrame:
    return pd.read_csv(path)


def get_df() -> pd.DataFrame:
    return _load(os.environ.get("CRIME_DATA_PATH", str(DEFAULT_DATA_PATH)))


class Health(BaseModel):
    status: str
    rows: int
    units: int
    first_year: int
    latest_period: str


class RecordPage(BaseModel):
    total: int
    limit: int
    offset: int
    items: List[CrimeRecord]


class Summary(BaseModel):
    unit: str
    year: Optional[int]
    periods: int
    totals: dict


def _latest_period(df: pd.DataFrame) -> str:
    monthly = df[~df.is_annual_total]
    row = monthly.assign(m=monthly.month.map({m: i for i, m in enumerate(MONTHS)})).sort_values(["year", "m"]).iloc[-1]
    return f"{row.month} {row.year}"


def _check_unit(df: pd.DataFrame, unit: Optional[str]):
    if unit is not None and unit not in set(df.unit_name):
        raise HTTPException(status_code=404, detail=f"Unknown unit {unit!r}. See /units.")


@app.get("/health", response_model=Health)
def health(df: pd.DataFrame = Depends(get_df)):
    return Health(
        status="ok",
        rows=len(df),
        units=int(df.unit_name.nunique()),
        first_year=int(df.year.min()),
        latest_period=_latest_period(df),
    )


@app.get("/units", response_model=List[str])
def units(df: pd.DataFrame = Depends(get_df)):
    return sorted(df.unit_name.unique())


@app.get("/records", response_model=RecordPage)
def records(
    unit: Optional[str] = None,
    year: Optional[int] = Query(None, ge=2010, le=2100),
    month: Optional[Literal[tuple(MONTHS + [ANNUAL_LABEL])]] = None,
    annual: Optional[bool] = Query(None, description="true: only Jan-Dec annual rows; false: only monthly rows"),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    df: pd.DataFrame = Depends(get_df),
):
    _check_unit(df, unit)
    out = df
    if unit is not None:
        out = out[out.unit_name == unit]
    if year is not None:
        out = out[out.year == year]
    if month is not None:
        out = out[out.month == month]
    if annual is not None:
        out = out[out.is_annual_total == annual]
    page = out.iloc[offset: offset + limit]
    items = page.astype(object).to_dict(orient="records")
    return RecordPage(total=len(out), limit=limit, offset=offset, items=items)


@app.get("/summary", response_model=Summary)
def summary(
    unit: str = Query("Total", description="A unit name, or 'Total' for the national figure"),
    year: Optional[int] = Query(None, ge=2010, le=2100),
    df: pd.DataFrame = Depends(get_df),
):
    """Cases per crime type, summed over the selected period. Uses monthly
    rows where they exist and falls back to the annual row (2010-2018), so
    nothing is double-counted."""
    _check_unit(df, unit)
    rows = dedupe_annual_vs_monthly(df[df.unit_name == unit])
    if year is not None:
        rows = rows[rows.year == year]
    if rows.empty:
        raise HTTPException(status_code=404, detail="No data for that unit and year.")
    totals = {c: int(rows[c].sum()) for c in NUMERIC_FIELDS}
    return Summary(unit=unit, year=year, periods=len(rows), totals=totals)
