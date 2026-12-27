"""Build two small helper tables for the Tableau workbook.

The main tables are the SQL exports in sql/tableau_exports. These two hold
calculations that are awkward in Tableau. Synthetic data only.
Run: python build_tableau_files.py
"""
from pathlib import Path
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "sql" / "tableau_exports"

c = pd.read_csv(SRC / "tableau_caregivers.csv", parse_dates=["hire_date", "exit_date"])
dates = pd.read_csv(SRC / "tableau_shifts.csv", usecols=["scheduled_date"], parse_dates=["scheduled_date"]).scheduled_date
start, end = dates.min(), dates.max()
last = c.exit_date.fillna(end)
left_in_period = c.exit_date.between(start, end)

# Exits per 100 caregiver-months worked in each tenure band
rows = []
for name, lo, hi in [("0-29", 0, 29), ("30-59", 30, 59), ("60-89", 60, 89), ("90-179", 90, 179), ("180+", 180, 100000)]:
    first_day = (c.hire_date + pd.Timedelta(days=lo)).clip(lower=start)
    last_day = np.minimum(last, c.hire_date + pd.Timedelta(days=hi))
    months = ((last_day - first_day).dt.days + 1).clip(lower=0).sum() / 30.4
    exits = int((left_in_period & c.tenure_days.between(lo, hi)).sum())
    rows.append((len(rows) + 1, name, exits, round(months, 1), round(100 * exits / months, 1)))
pd.DataFrame(rows, columns=["band_order", "tenure_band_days", "exits", "caregiver_months", "exits_per_100_months"]
             ).to_csv(HERE / "tableau_tenure_bands.csv", index=False)

# Headcount, exits and hires by month
m = pd.DataFrame({"month_end": pd.date_range(start, end, freq="ME")})
m["headcount"] = [int(((c.hire_date <= d) & ~(c.exit_date <= d)).sum()) for d in m.month_end]
for col, src in [("exits", c.exit_date), ("hires", c.hire_date)]:
    m[col] = [int(src.dt.to_period("M").eq(d.to_period("M")).sum()) for d in m.month_end]
m.to_csv(HERE / "tableau_months.csv", index=False)
