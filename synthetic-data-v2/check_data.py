"""Check the generated CSVs and measure how strongly each seeded pattern shows.

    python check_data.py [folder]      # default ./data; exits 1 if a check fails
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd


def load(folder):
    f = Path(folder)
    cg = pd.read_csv(f / "caregivers.csv", parse_dates=["hire_date", "exit_date"])
    cl = pd.read_csv(f / "clients.csv", parse_dates=["start_date"])
    sh = pd.read_csv(f / "shifts.csv", parse_dates=[
        "scheduled_date", "clock_in_time", "clock_out_time", "posted_at", "filled_at", "scheduled_end"])
    co = pd.read_csv(f / "call_offs.csv")
    sh["start"] = sh.scheduled_date + pd.to_timedelta(sh.scheduled_start + ":00")
    sh["end"] = sh.scheduled_end
    sh["week"] = sh.scheduled_date - pd.to_timedelta(sh.scheduled_date.dt.dayofweek, unit="D")
    return cg, cl, sh, co


def problems(cg, cl, sh, co):
    """Name of each check -> number of rows that break it."""
    m = sh.merge(cg[["caregiver_id", "hire_date", "exit_date"]], on="caregiver_id", how="left")
    done = sh[sh.status == "completed"]
    has = sh[sh.caregiver_id.notna()]
    live = sh[sh.status.isin(["completed", "cancelled_client"])].sort_values(["caregiver_id", "start"])
    d = done.sort_values(["caregiver_id", "clock_in_time"])
    order = done.sort_values(["caregiver_id", "start"])
    running = order.groupby(["caregiver_id", "week"]).scheduled_hours.cumsum()
    unf = sh.status == "unfilled"
    off = sh[sh.status == "call_off"]
    rep = sh[sh.replaces_shift_id.notna()].merge(
        sh[["shift_id", "client_id", "caregiver_id", "start", "end", "status"]],
        left_on="replaces_shift_id", right_on="shift_id", how="left", suffixes=("", "_old"))
    c = co.merge(sh, on="shift_id", how="left", suffixes=("", "_s"))
    per_day = done.groupby(["caregiver_id", "scheduled_date"]).scheduled_hours.sum()
    return {
        "shift after caregiver's exit date": (m.scheduled_date >= m.exit_date).sum(),
        "shift before caregiver's hire date": (m.scheduled_date < m.hire_date).sum(),
        "shift before client's start date":
            (sh.merge(cl, on="client_id").eval("scheduled_date < start_date")).sum(),
        "overtime_flag differs from weekly hours over 40":
            ((running > 40).astype(int) != order.overtime_flag).sum()
            + sh.loc[sh.status != "completed", "overtime_flag"].sum(),
        "worked shifts overlap (clock times)":
            (d.clock_in_time < d.groupby("caregiver_id").clock_out_time.shift()).sum(),
        "assigned shifts overlap (scheduled times)":
            (live.start < live.groupby("caregiver_id").end.shift()).sum(),
        "more than 12 hours started in one day": (per_day > 12).sum(),
        "distance changes for same caregiver and client":
            (has.groupby(["caregiver_id", "client_id"]).distance_miles.nunique() != 1).sum(),
        "unfilled shift has caregiver, distance or fill time":
            sh.loc[unf, ["caregiver_id", "distance_miles", "filled_at"]].notna().any(axis=1).sum(),
        "other shift lacks caregiver, distance or fill time":
            sh.loc[~unf, ["caregiver_id", "distance_miles", "filled_at"]].isna().any(axis=1).sum(),
        "scheduled_end missing or not start + hours":
            ((sh.end - sh.start).dt.total_seconds() / 3600 != sh.scheduled_hours).sum(),
        "posted, filled, start out of order":
            (sh.posted_at.isna() | (sh.filled_at < sh.posted_at) | (sh.filled_at > sh.start)).sum(),
        "filled before caregiver was hired": (m.filled_at < m.hire_date).sum(),
        "clock times or hours wrong for status":
            (done.clock_in_time.isna() | done.clock_out_time.isna() | (done.delivered_hours <= 0)).sum()
            + (sh.loc[sh.status != "completed", "delivered_hours"] != 0).sum()
            + sh.loc[sh.status != "completed", "clock_in_time"].notna().sum(),
        "call-off shifts and call_offs rows do not match":
            len(set(off.shift_id) ^ set(co.shift_id)) + (c.caregiver_id != c.caregiver_id_s).sum(),
        "called off before the shift was filled":
            (c.start - pd.to_timedelta(c.notice_hours_before_shift, unit="h") < c.filled_at).sum(),
        "replacement flag and replacement row do not match":
            len(set(co[co.replacement_found_flag == 1].shift_id) ^ set(rep.replaces_shift_id)),
        "replacement row does not match the shift it covers":
            ((rep.client_id != rep.client_id_old) | (rep.start != rep.start_old)
             | (rep.end != rep.end_old) | (rep.status_old != "call_off")
             | (rep.caregiver_id == rep.caregiver_id_old)).sum(),
        "duplicate keys": sum(t.iloc[:, 0].duplicated().sum() for t in (cg, cl, sh, co)),
        "status and exit_date disagree": ((cg.status == "left") != cg.exit_date.notna()).sum(),
    }


def person_weeks(cg, sh):
    """One row per caregiver per full week on staff, with trailing four-week history."""
    done = sh[sh.status == "completed"]
    hours = done.groupby(["caregiver_id", "week"]).scheduled_hours.sum()
    weeks = pd.date_range("2026-01-05", "2026-12-28", freq="7D")
    out = []
    for p in cg.itertuples():
        w = weeks[(weeks >= p.hire_date) & (pd.isna(p.exit_date) | (weeks <= p.exit_date))]
        h = pd.Series([hours.get((p.caregiver_id, x), 0.0) for x in w], index=w, dtype=float)
        out.append(pd.DataFrame({
            "caregiver_id": p.caregiver_id, "week": w, "hours": h.values,
            "tenure": (w - p.hire_date).days,
            "avg4": h.shift().rolling(4, min_periods=3).mean().values,
            "ot4": (h.shift() > 40).rolling(4, min_periods=1).sum().values,
            "left": [bool(pd.notna(p.exit_date) and x <= p.exit_date < x + pd.Timedelta(days=7))
                     for x in w]}))
    return pd.concat(out, ignore_index=True)


def patterns(cg, cl, sh, co):
    """Headline numbers and each pattern's groups: name -> (value, rows behind it)."""
    need = sh[sh.replaces_shift_id.isna()]          # one row per visit a client needed
    has = sh[sh.caregiver_id.notna()]
    done = sh[sh.status == "completed"]
    late = (done.clock_in_time - done.start).dt.total_seconds() / 60 > 5
    off, wkend = has.status == "call_off", need.scheduled_date.dt.dayofweek >= 5
    fill_h = (sh.filled_at - sh.posted_at).dt.total_seconds() / 3600
    pw = person_weeks(cg, sh)
    # annualised: exits per caregiver-year on staff
    rate = lambda q: (round(q.left.mean() * 5200, 1), f"{int(q.left.sum())} exits")
    pct = lambda q: (round(q.mean() * 100, 1), f"{len(q):,}")
    known = pw[pw.avg4.notna()]
    est = known[known.tenure >= 90]
    burnt = has.merge(pw[["caregiver_id", "week", "ot4"]], on=["caregiver_id", "week"])
    b_off = burnt.status == "call_off"
    near = burnt.distance_miles <= 20
    avg_miles = has.groupby("caregiver_id").distance_miles.mean()
    active = avg_miles.index.isin(cg.caregiver_id[cg.status == "active"])
    # authorized hours only count from each client's start date
    served = (pd.Timestamp("2027-01-01") - cl.start_date.clip(lower=pd.Timestamp("2026-01-01"))).dt.days
    authorized = (served / 7 * cl.authorized_hours_week).sum()
    head = {
        "rows": len(sh), "client visits needed": len(need),
        "fill rate %": round(len(done) / len(need) * 100, 1),
        "unfilled visits": int((need.status == "unfilled").sum()),
        "call-off rate %": round(off.mean() * 100, 1), "late %": round(late.mean() * 100, 1),
        "avg hours to fill, first posting": round(fill_h[sh.replaces_shift_id.isna()].mean(), 1),
        "avg hours to fill, after a call-off": round(fill_h[sh.replaces_shift_id.notna()].mean(), 1),
        "avg notice hours": round(co.notice_hours_before_shift.mean(), 1),
        "replacement found %": round(co.replacement_found_flag.mean() * 100, 1),
        "caregivers left": int((cg.status == "left").sum()),
        "active at year end": int((cg.status == "active").sum()),
        "avg weekly hours": round(pw.hours.mean(), 1),
        "overtime weeks %": round((pw.hours > 40).mean() * 100, 1),
        "caregivers averaging over 20 miles": int((avg_miles > 20).sum()),
        "active caregivers averaging over 20 miles": int((avg_miles[active] > 20).sum()),
        "active caregivers under 90 days tenure at year end": int(
            ((pd.Timestamp("2026-12-31") - cg.hire_date).dt.days[cg.status == "active"] < 90).sum()),
        "scheduled vs authorized hours %": round(need.scheduled_hours.sum() / authorized * 100, 1),
        "delivered vs authorized hours %": round(sh.delivered_hours.sum() / authorized * 100, 1),
        "shifts over 20 miles %": round((has.distance_miles > 20).mean() * 100, 1),
    }
    groups = {
        "Call-off % by distance": {
            "10 mi or less": pct(off[has.distance_miles <= 10]),
            "10 to 20 mi": pct(off[(has.distance_miles > 10) & (has.distance_miles <= 20)]),
            "over 20 mi": pct(off[has.distance_miles > 20])},
        "Exits per 100 caregiver-years by avg hours, prior 4 weeks": {
            "under 15 h": rate(known[known.avg4 < 15]),
            "15 to 40 h": rate(known[(known.avg4 >= 15) & (known.avg4 <= 40)]),
            "over 40 h": rate(known[known.avg4 > 40])},
        "Same, only caregivers past 90 days": {
            "under 15 h": rate(est[est.avg4 < 15]),
            "15 to 40 h": rate(est[(est.avg4 >= 15) & (est.avg4 <= 40)]),
            "over 40 h": rate(est[est.avg4 > 40])},
        "Exits per 100 caregiver-years by overtime weeks in prior 4": {
            "none": rate(pw[pw.ot4 == 0]), "2 or more": rate(pw[pw.ot4 >= 2])},
        "Call-off % by overtime weeks in prior 4": {
            "none": pct(b_off[burnt.ot4 == 0]), "2 or more": pct(b_off[burnt.ot4 >= 2])},
        "Exits per 100 caregiver-years by tenure": {
            "first 90 days": rate(pw[pw.tenure < 90]),
            "90 to 180 days": rate(pw[(pw.tenure >= 90) & (pw.tenure < 180)]),
            "over 180 days": rate(pw[pw.tenure >= 180])},
        "Unfilled % by day": {
            "weekday": pct(need.status[~wkend] == "unfilled"),
            "weekend": pct(need.status[wkend] == "unfilled")},
    }
    return head, groups


if __name__ == "__main__":
    folder = sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent / "data"
    tables = load(folder)
    found = problems(*tables)
    print("CHECKS (rows that break each rule)")
    for name, k in found.items():
        print(f"  {'ok  ' if k == 0 else 'FAIL'} {name}: {k}")
    head, groups = patterns(*tables)
    print("\nHEADLINE NUMBERS")
    for name, v in head.items():
        print(f"  {name}: {v:,}")
    print("\nPATTERNS (value, sample behind it)")
    for name, g in groups.items():
        print(f"  {name}")
        for k, (v, size) in g.items():
            print(f"    {k}: {v}  ({size})")
    sys.exit(any(found.values()))
