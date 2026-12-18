"""Pure dataframe helpers shared by the dashboard and the tests."""
import pandas as pd


def dedupe_annual_vs_monthly(df: pd.DataFrame) -> pd.DataFrame:
    """For each (unit_name, year), keeps the monthly rows if any exist for
    that year, otherwise keeps the single annual-total row. Without this, a
    year like 2020 - which has both 12 monthly rows and its own Jan-Dec
    annual-total row - would get double-counted in any sum over the full
    dataset; 2010-2018 has no monthly rows at all, so its annual row is the
    only data to keep.
    """
    monthly = df[~df["is_annual_total"]]
    annual_only = df[df["is_annual_total"]]
    covered = set(monthly[["unit_name", "year"]].apply(tuple, axis=1))
    annual_fallback = annual_only[~annual_only[["unit_name", "year"]].apply(tuple, axis=1).isin(covered)]
    return pd.concat([monthly, annual_fallback], ignore_index=True)
