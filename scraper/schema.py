"""Row validation for the crime-statistics dataset.

Every parsed row is checked against CrimeRecord before it can reach the
master dataset. triage_page() decides what happens to a whole page: if any
row is invalid, or the unit rows don't add up to the page's own Total row,
the page is quarantined (written to rejected_rows.csv) instead of published -
a partly wrong month is worse than a missing one.
"""
import json
from datetime import date
from typing import Annotated, Literal, Optional

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from extract_pdf_table import COLUMNS, UNITS

# 2010-2018 annual tables also list ATU.
KNOWN_UNITS = set(UNITS) | {"ATU"}
MONTHS = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]
ANNUAL_LABEL = "January-December"

CRIME_FIELDS = [
    "dacoity", "robbery", "murder", "speedy_trial", "riot", "woman_child_repression",
    "kidnapping", "police_assault", "burglary", "theft", "other_cases",
]
RECOVERY_FIELDS = ["r_arms_act", "r_explosive_act", "r_narcotics", "r_smuggling"]
NUMERIC_FIELDS = CRIME_FIELDS + RECOVERY_FIELDS + ["total_recovery_cases", "total_cases"]

Count = Annotated[int, Field(ge=0)]


class CrimeRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    unit_name: str
    dacoity: Count
    robbery: Count
    murder: Count
    speedy_trial: Count
    riot: Count
    woman_child_repression: Count
    kidnapping: Count
    police_assault: Count
    burglary: Count
    theft: Count
    other_cases: Count
    r_arms_act: Count
    r_explosive_act: Count
    r_narcotics: Count
    r_smuggling: Count
    total_recovery_cases: Count
    total_cases: Count
    month: str
    year: int
    is_annual_total: bool
    source_pdf: str = Field(min_length=1)

    @field_validator("unit_name")
    @classmethod
    def known_unit(cls, v):
        if v not in KNOWN_UNITS:
            raise ValueError(f"unknown unit {v!r}")
        return v

    @field_validator("year")
    @classmethod
    def sane_year(cls, v):
        if not 2010 <= v <= date.today().year + 1:
            raise ValueError(f"year {v} out of range")
        return v

    @model_validator(mode="after")
    def consistent(self):
        if self.month not in MONTHS + [ANNUAL_LABEL]:
            raise ValueError(f"unexpected month label {self.month!r}")
        if self.is_annual_total != (self.month == ANNUAL_LABEL):
            raise ValueError("is_annual_total does not match the month label")
        recovery = sum(getattr(self, f) for f in RECOVERY_FIELDS)
        if recovery != self.total_recovery_cases:
            raise ValueError(f"recovery columns sum to {recovery}, total_recovery_cases is {self.total_recovery_cases}")
        expected = sum(getattr(self, f) for f in CRIME_FIELDS) + self.total_recovery_cases
        if expected != self.total_cases:
            raise ValueError(f"crime columns plus recovery sum to {expected}, total_cases is {self.total_cases}")
        return self


def _records(df: pd.DataFrame):
    clean = df.astype(object).where(df.notna(), None)
    return clean.to_dict(orient="records")


def validate_rows(df: pd.DataFrame):
    """Returns a list of {unit, error, raw} for every row that fails CrimeRecord."""
    bad = []
    for rec in _records(df):
        try:
            CrimeRecord.model_validate(rec)
        except ValidationError as e:
            msg = "; ".join(
                f"{'.'.join(map(str, err['loc'])) or 'row'}: {err['msg']}" for err in e.errors()
            )
            bad.append({"unit": rec.get("unit_name"), "error": msg, "raw": json.dumps(rec, default=str)})
    return bad


def check_total_row(df: pd.DataFrame) -> Optional[str]:
    """Unit rows must add up to the page's own Total row, column by column.
    Catches a digit-swap that each row passes on its own."""
    total = df[df.unit_name == "Total"]
    units = df[df.unit_name != "Total"]
    if total.empty:
        return "no Total row on the page"
    diffs = []
    for col in NUMERIC_FIELDS:
        got, want = units[col].sum(), total[col].iloc[0]
        if got != want:
            diffs.append(f"{col}: units sum to {got:g}, Total row says {want:g}")
    return "; ".join(diffs) or None


def triage_page(df: pd.DataFrame):
    """Returns (ok, rejected_records). A page is published only if every row
    validates and the Total row reconciles."""
    rejected = validate_rows(df)
    if rejected:
        return False, rejected
    problem = check_total_row(df)
    if problem:
        return False, [{"unit": "PAGE", "error": f"unit rows do not add up to Total - {problem}", "raw": ""}]
    return True, []
