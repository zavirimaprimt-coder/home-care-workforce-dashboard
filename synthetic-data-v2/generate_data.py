"""Generate the synthetic home care workforce dataset (all of 2026).

Everything here is invented. No real client, caregiver or agency data is used.
The same seed always writes the same four CSV files.

    python generate_data.py                  # writes to ./data with seed 2026
    python generate_data.py --seed 7 --out other_folder

The year is simulated one Monday-Sunday week at a time:
  1. caregivers may leave, depending on tenure, recent hours and overtime
  2. each client's regular weekly visits are assigned to caregivers
  3. caregivers may call off, and a replacement may be found
  4. visits are clocked in and out, sometimes late
"""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

# ---------------------------------------------------------------- settings
# Every number in this block is a guess chosen to look plausible, not a
# measured agency figure. Change them here and rerun.
YEAR_START, YEAR_END = pd.Timestamp("2026-01-01"), pd.Timestamp("2026-12-31")
N_START, N_HIRED = 80, 40          # caregivers on staff Jan 1, hired during 2026
N_CLIENTS = 200
N_GO_TO = 24                       # full-timers who get called for everything
FAR_SHARE = 0.14                   # caregivers the office tends to send far away

# Approximate zip centres (lat, lon), used only to work out distances.
ZIPS = {75039: ("Irving", 32.886, -96.940), 75040: ("Garland", 32.930, -96.620),
        75050: ("Grand Prairie", 32.765, -97.000), 75075: ("Plano", 33.025, -96.740),
        75080: ("Richardson", 32.966, -96.745), 75252: ("Dallas", 32.997, -96.790)}
ROAD_FACTOR = 1.25                 # driving miles per straight-line mile

# Chance a visit never finds a caregiver
UNFILLED_WEEKDAY, UNFILLED_WEEKEND, UNFILLED_NIGHT_EXTRA = 0.025, 0.085, 0.02
UNFILLED_LATE_DECEMBER_EXTRA = 0.04
CLIENT_CANCEL = 0.02

# Chance a caregiver calls off, and what multiplies it
CALL_OFF_BASE = 0.055
CALL_OFF_MILES_10_20, CALL_OFF_MILES_20_PLUS = 1.3, 2.3
CALL_OFF_OVERTIME, CALL_OFF_WEEKEND = 1.8, 1.2
CALL_OFF_NEW, CALL_OFF_WINTER = 1.25, 1.2

# Chance of a late clock-in, and what multiplies it
LATE_BASE, LATE_MILES_20_PLUS, LATE_OVERTIME = 0.11, 1.7, 1.3

# Weekly chance of leaving, and what multiplies it
EXIT_BASE = 0.0050
EXIT_FIRST_90_DAYS, EXIT_DAYS_90_180 = 4.0, 1.6
EXIT_LOW_HOURS, LOW_HOURS = 2.3, 15        # under 15 h/week over last 4 weeks
EXIT_OVERTIME = 3.5                        # 2+ of last 4 weeks over 40 h
EXIT_LONG_DISTANCE, LONG_DISTANCE = 1.4, 18  # average miles over last 4 weeks

OVERTIME_HOURS = 40
POST_DAYS = 14                     # visits are posted 14 days ahead
MAX_NOTICE = 72                    # hours
DAY = pd.Timedelta(days=1)


def pick(rng, options, probs, size=None):
    return rng.choice(np.array(options), p=np.array(probs) / np.sum(probs), size=size)


def place(rng, zips):
    """Fixed made-up point near each zip centre, in miles east/north."""
    lat = np.array([ZIPS[z][1] for z in zips])
    lon = np.array([ZIPS[z][2] for z in zips])
    x = (lon + 96.8) * 58.1 + rng.normal(0, 2.0, len(zips))
    y = (lat - 32.9) * 69.0 + rng.normal(0, 2.0, len(zips))
    return np.column_stack([x, y])


# ---------------------------------------------------------------- people
def make_caregivers(rng):
    # Staff on Jan 1 were hired over the previous two years, more of them recently.
    ago = np.clip(rng.exponential(300, N_START), 6, 760).astype(int)
    before = [YEAR_START - DAY * int(d) for d in ago]
    during = [YEAR_START + DAY * int(d) for d in rng.integers(4, 325, N_HIRED)]
    hire = pd.to_datetime(sorted(before + during))
    n = len(hire)
    max_h = pick(rng, [20, 30, 40], [30, 35, 35], n)

    # Hours the office tends to give each person: some are under-used, and some
    # full-timers are the ones called for everything.
    share = pick(rng, [0, 1], [32, 68], n)
    target = np.where(share == 0, max_h * rng.uniform(0.25, 0.50, n),
                      max_h * rng.uniform(0.70, 1.0, n))
    go_to = np.zeros(n, dtype=bool)
    go_to[rng.permutation(np.flatnonzero(max_h == 40))[:N_GO_TO]] = True
    target = np.where(go_to, rng.uniform(43, 52, n), target)

    df = pd.DataFrame({
        "caregiver_id": [f"CG{i:03d}" for i in range(1, n + 1)],
        "hire_date": hire, "status": "active", "exit_date": pd.NaT,
        "pay_rate": np.round(rng.uniform(14, 18, n) + np.clip(
            (YEAR_END - hire).days / 365 * 0.4, 0, 1), 2),
        "home_zip": pick(rng, list(ZIPS), [13, 17, 24, 25, 22, 19], n),
        "skills": pick(rng, ["dementia", "meal_prep", "mobility",
                             "medication_reminder", "companionship"], [30, 28, 27, 19, 16], n),
        "languages": pick(rng, ["English/Shona", "English", "English/Spanish"], [43, 42, 35], n),
        "max_hours_week": max_h})
    hidden = {"target": target, "xy": place(rng, df.home_zip),
              "miles_pull": np.where(rng.random(n) < FAR_SHARE, 1 / 7, -1 / 9),
              "weekend_ok": rng.random(n) < 0.65, "night_ok": rng.random(n) < 0.55,
              "call_off": rng.lognormal(-0.05, 0.3, n), "late": rng.lognormal(-0.12, 0.5, n)}
    return df, hidden


def make_clients(rng):
    zips = pick(rng, list(ZIPS), [28, 39, 39, 27, 29, 38], N_CLIENTS)
    care = pick(rng, ["high", "medium", "low"], [77, 63, 60], N_CLIENTS)
    start = pd.to_datetime([
        (YEAR_START + DAY * int(rng.integers(10, 300))) if rng.random() < 0.12
        else (YEAR_START - DAY * int(rng.integers(5, 365))) for _ in range(N_CLIENTS)])
    visits, authorized = [], []
    for c in range(N_CLIENTS):
        n = {"low": pick(rng, [1, 2], [80, 20]), "medium": pick(rng, [1, 2], [50, 50]),
             "high": pick(rng, [1, 2, 3], [30, 45, 25])}[care[c]]
        days = np.sort(rng.choice(7, size=n, replace=False))
        begin = int(pick(rng, [7, 8, 9, 14, 15, 22],
                         [20, 20, 18, 15, 15, 12 if care[c] != "low" else 0]))
        total = 0
        for d in days:
            if begin == 22:
                hours = int(pick(rng, [8, 12], [65, 35]))
            elif care[c] == "high":
                hours = int(pick(rng, [4, 6, 8, 12] if begin < 10 else [4, 6, 8],
                                 [15, 30, 35, 20] if begin < 10 else [20, 40, 40]))
            else:
                hours = int(pick(rng, [4, 6, 8], [40, 35, 25]))
            visits.append((c, int(d), begin, hours))
            total += hours
        # Authorized hours cover the regular visits; some clients have unused hours.
        authorized.append(total + int(pick(rng, [0, 2, 4], [60, 25, 15])))
    df = pd.DataFrame({"client_id": [f"CL{i:03d}" for i in range(1, N_CLIENTS + 1)],
                       "start_date": start, "status": "active",
                       "city": [ZIPS[z][0] for z in zips], "zip": zips,
                       "care_level": care, "authorized_hours_week": authorized})
    return df, visits, place(rng, zips)


# ---------------------------------------------------------------- the year
def simulate(rng, cg, hid, cl, visits, client_xy):
    n = len(cg)
    diff = hid["xy"][:, None, :] - client_xy[None, :, :]
    miles = np.round(np.clip(np.hypot(diff[..., 0], diff[..., 1]) * ROAD_FACTOR, 1.0, None), 1)
    hire = cg.hire_date.to_numpy()
    start = cl.start_date.to_numpy()
    exit_date = np.full(n, np.datetime64("NaT", "ns"))
    regular = {}                       # visit slot -> usual caregiver
    past_hours = [[] for _ in range(n)]
    past_miles = [[] for _ in range(n)]
    busy = [[] for _ in range(n)]
    rows = []

    first_monday = YEAR_START - DAY * YEAR_START.dayofweek
    for monday in pd.date_range(first_monday, YEAR_END, freq="7D"):
        mon = monday.to_datetime64()
        week_start_row = len(rows)
        tenure = (mon - hire) / np.timedelta64(1, "D")
        on_staff = (tenure > -7) & np.isnat(exit_date)
        recent_h = np.array([np.mean(h[-4:]) if len(h) >= 3 else np.nan for h in past_hours])
        tired = np.array([sum(x > OVERTIME_HOURS for x in h[-4:]) >= 2 for h in past_hours])
        recent_m = np.array([np.mean(sum(m[-4:], [])) if sum(m[-4:], []) else 0
                             for m in past_miles])

        # 1. who leaves this week
        risk = np.full(n, EXIT_BASE)
        risk *= np.where(tenure < 90, EXIT_FIRST_90_DAYS,
                         np.where(tenure < 180, EXIT_DAYS_90_180, 1.0))
        risk *= np.where(recent_h < LOW_HOURS, EXIT_LOW_HOURS, 1.0)
        risk *= np.where(tired, EXIT_OVERTIME, 1.0)
        risk *= np.where(recent_m > LONG_DISTANCE, EXIT_LONG_DISTANCE, 1.0)
        leaves = (rng.random(n) < risk) & on_staff & (tenure >= 7) & (monday > YEAR_START)
        days = rng.integers(0, 7, n)
        for i in np.flatnonzero(leaves):
            day = monday + DAY * int(days[i])
            if day <= YEAR_END:
                exit_date[i] = day.to_datetime64()

        # 2. assign the week's visits, in random order
        target = hid["target"] * np.where(tenure < 21, 0.75, 1.0)
        cap = np.where(target > 42, 56, np.minimum(target * 1.2 + 4, 40))
        booked = np.zeros(n)
        # keep last week's bookings (as negative hours) so a Sunday night visit
        # cannot run into Monday morning
        busy = [[(b - 168, h) for b, h in one if b >= 0] for one in busy]

        def free(day, begin, hours, limit):
            """Caregivers who could take this visit without any clash."""
            d64 = day.to_datetime64()
            ok = (on_staff & (hire + np.timedelta64(5, "D") <= d64)
                  & (np.isnat(exit_date) | (d64 < exit_date)) & (booked + hours <= limit))
            if day.dayofweek >= 5:
                ok &= hid["weekend_ok"]
            if begin == 22:
                ok &= hid["night_ok"]
            s = (day - monday).days * 24 + begin
            for i in np.flatnonzero(ok):
                # one hour between visits, and no more than 12 hours started per day
                if any(s < b + h + 1 and b < s + hours + 1 for b, h in busy[i]) or \
                        sum(h for b, h in busy[i] if b // 24 == s // 24) + hours > 12:
                    ok[i] = False
            return ok, s

        def add(slot, i, day, begin, hours, **extra):
            c = visits[slot][0]
            rows.append(dict(client=c, caregiver=i, day=day, begin=begin, hours=hours,
                             miles=miles[i, c] if i >= 0 else np.nan, status="completed",
                             tired=bool(i >= 0 and tired[i]), replaces=-1, **extra))
            return len(rows) - 1

        week = []
        for slot in rng.permutation(len(visits)):
            c, d, begin, hours = visits[slot]
            day = monday + DAY * d
            if day < YEAR_START or day > YEAR_END or day.to_datetime64() < start[c]:
                continue
            weekend = d >= 5
            p = (UNFILLED_WEEKEND if weekend else UNFILLED_WEEKDAY) \
                + UNFILLED_NIGHT_EXTRA * (begin == 22) \
                + UNFILLED_LATE_DECEMBER_EXTRA * (day >= pd.Timestamp("2026-12-20"))
            ok, s = free(day, begin, hours, cap)
            begins = day + pd.Timedelta(hours=begin)
            posted = day - DAY * POST_DAYS + pd.Timedelta(minutes=int(rng.integers(540, 720)))
            if rng.random() < p or not ok.any():
                week.append(add(slot, -1, day, begin, hours, posted=posted, filled=pd.NaT))
                rows[-1]["status"] = "unfilled"
                continue
            usual = regular.get(slot, -1)
            if usual >= 0 and ok[usual] and rng.random() < 0.93:
                i, wait = usual, rng.exponential(5)
            else:
                score = 2.6 * (target - booked) / target + 1.8 * (target > 42) \
                    + miles[:, c] * hid["miles_pull"] + rng.gumbel(0, 1, n)
                i = int(np.argmax(np.where(ok, score, -np.inf)))
                wait = rng.lognormal(np.log(60 if weekend else 36), 0.7)
                if usual < 0 or not np.isnat(exit_date[usual]) or rng.random() < 0.10:
                    regular[slot] = i
            filled = max(posted, pd.Timestamp(hire[i]) + pd.Timedelta(hours=9)) \
                + pd.Timedelta(minutes=int(wait * 60) + 5)
            filled = min(filled, begins - pd.Timedelta(hours=MAX_NOTICE + 1))
            booked[i] += hours
            busy[i].append((s, hours))
            week.append(add(slot, i, day, begin, hours, posted=posted, filled=filled))
            rows[-1]["slot"] = slot

        # 3. client cancellations, then call-offs in date order
        week = [r for r in week if rows[r]["caregiver"] >= 0]
        week.sort(key=lambda r: (rows[r]["day"], rows[r]["begin"], rows[r]["client"]))
        called_off = []
        for r in week:
            v = rows[r]
            i, weekend = v["caregiver"], v["day"].dayofweek >= 5
            p = CALL_OFF_BASE * hid["call_off"][i]
            p *= (CALL_OFF_MILES_20_PLUS if v["miles"] > 20 else
                  CALL_OFF_MILES_10_20 if v["miles"] > 10 else 1)
            p *= CALL_OFF_OVERTIME if tired[i] else 1
            p *= CALL_OFF_WEEKEND if weekend else 1
            p *= CALL_OFF_NEW if tenure[i] < 90 else 1
            p *= CALL_OFF_WINTER if v["day"].month in (1, 2, 12) else 1
            u = rng.random()
            if u < CLIENT_CANCEL:
                v["status"] = "cancelled_client"
            elif u < CLIENT_CANCEL + min(p, 0.5):
                v["status"] = "call_off"
                called_off.append(r)
            if v["status"] != "completed":
                booked[i] -= v["hours"]
        for r in called_off:
            v = rows[r]
            far = v["miles"] > 20
            v["reason"] = str(pick(rng, ["sick", "transport", "schedule_conflict", "family",
                                         "no_reason"], [30, 38 if far else 14, 20, 20, 12]))
            middle = {"sick": 6, "transport": 4, "schedule_conflict": 22, "family": 12,
                      "no_reason": 4}[v["reason"]]
            v["notice"] = int(np.clip(rng.lognormal(np.log(middle), 0.8), 1, MAX_NOTICE))
            v["replaced"] = 0
            p = 0.25 if v["notice"] < 4 else 0.45 if v["notice"] < 24 else 0.65
            if rng.random() > p * (0.65 if v["day"].dayofweek >= 5 else 1):
                continue
            ok, s = free(v["day"], v["begin"], v["hours"], np.where(target > 42, 60, cap + 4))
            for q in called_off:       # nobody covers on a day they called off
                if rows[q]["day"] == v["day"]:
                    ok[rows[q]["caregiver"]] = False
            if not ok.any():
                continue
            score = 1.5 * (target > 42) + miles[:, v["client"]] * hid["miles_pull"] + rng.gumbel(0, 1, n)
            i = int(np.argmax(np.where(ok, score, -np.inf)))
            v["replaced"] = 1
            booked[i] += v["hours"]
            busy[i].append((s, v["hours"]))
            called = v["day"] + pd.Timedelta(hours=v["begin"] - v["notice"])
            wait = max(1, int(v["notice"] * 60 * rng.beta(1.6, 3)))
            new = add(v["slot"], i, v["day"], v["begin"], v["hours"], posted=called,
                      filled=called + pd.Timedelta(minutes=wait))
            rows[new]["replaces"] = r

        # history used for next week's decisions; part weeks at either end are skipped
        worked = [[] for _ in range(n)]
        for v in rows[week_start_row:]:
            if v["caregiver"] >= 0:
                worked[v["caregiver"]].append(v["miles"])
        for i in np.flatnonzero(on_staff & (tenure >= 5)):
            if monday >= YEAR_START:
                past_hours[i].append(booked[i])
                past_miles[i].append(worked[i])

    # 4. clock in and out
    for v in rows:
        v["clock_in"] = v["clock_out"] = pd.NaT
        v["delivered"] = 0.0
        if v["status"] != "completed":
            continue
        p = LATE_BASE * hid["late"][v["caregiver"]]
        p *= LATE_MILES_20_PLUS if v["miles"] > 20 else 1
        p *= LATE_OVERTIME if v["tired"] else 1
        begins = v["day"] + pd.Timedelta(hours=v["begin"])
        late = rng.random() < min(p, 0.6)
        shift_in = int(np.clip(6 + rng.exponential(14), 6, 75)) if late else int(rng.integers(-8, 6))
        v["clock_in"] = begins + pd.Timedelta(minutes=shift_in)
        v["clock_out"] = begins + pd.Timedelta(minutes=v["hours"] * 60 + int(rng.integers(-6, 9)))
        v["delivered"] = round((v["clock_out"] - v["clock_in"]).total_seconds() / 3600, 2)
    return pd.DataFrame(rows), exit_date


# ---------------------------------------------------------------- tables
def build_tables(seed):
    rng = np.random.default_rng(seed)
    cg, hid = make_caregivers(rng)
    cl, visits, client_xy = make_clients(rng)
    raw, exits = simulate(rng, cg, hid, cl, visits, client_xy)
    cg["exit_date"] = exits
    cg.loc[cg.exit_date.notna(), "status"] = "left"

    raw["old"] = raw.index
    raw["is_replacement"] = raw.replaces >= 0
    raw = raw.sort_values(["day", "begin", "client", "is_replacement"], kind="stable")
    raw = raw.reset_index(drop=True)
    raw["shift_id"] = [f"S{i:05d}" for i in range(1, len(raw) + 1)]
    new_id = raw.set_index("old").shift_id

    # Overtime: completed scheduled hours past 40 in the Monday-Sunday week, in time order.
    raw["week"] = raw.day - pd.to_timedelta(raw.day.dt.dayofweek, unit="D")
    raw["running"] = raw.hours.where(raw.status == "completed", 0).groupby(
        [raw.caregiver, raw.week]).cumsum()
    overtime = (raw.status == "completed") & (raw.running > OVERTIME_HOURS)

    who = np.where(raw.caregiver >= 0, "CG" + (raw.caregiver + 1).astype(str).str.zfill(3), None)
    stamp = "%Y-%m-%d %H:%M:%S"
    shifts = pd.DataFrame({
        "shift_id": raw.shift_id,
        "client_id": "CL" + (raw.client + 1).astype(str).str.zfill(3),
        "caregiver_id": who,
        "scheduled_date": raw.day.dt.strftime("%Y-%m-%d"),
        "scheduled_start": raw.begin.map("{:02d}:00".format),
        "scheduled_end": (raw.day + pd.to_timedelta(raw.begin + raw.hours, unit="h")).dt.strftime(stamp),
        "scheduled_hours": raw.hours, "status": raw.status,
        "clock_in_time": raw.clock_in.dt.strftime(stamp),
        "clock_out_time": raw.clock_out.dt.strftime(stamp),
        "delivered_hours": raw.delivered, "distance_miles": raw.miles,
        "overtime_flag": overtime.astype(int),
        "posted_at": raw.posted.dt.strftime(stamp), "filled_at": raw.filled.dt.strftime(stamp),
        "replaces_shift_id": raw.replaces.map(new_id)})

    off = raw[raw.status == "call_off"]
    call_offs = pd.DataFrame({
        "call_off_id": "CO" + off.shift_id.str[1:], "shift_id": off.shift_id,
        "caregiver_id": "CG" + (off.caregiver + 1).astype(str).str.zfill(3),
        "reason": off.reason, "notice_hours_before_shift": off.notice.astype(int),
        "replacement_found_flag": off.replaced.astype(int)})
    for df, cols in ((cg, ["hire_date", "exit_date"]), (cl, ["start_date"])):
        for col in cols:
            df[col] = pd.to_datetime(df[col]).dt.strftime("%Y-%m-%d")
    return {"caregivers": cg, "clients": cl, "shifts": shifts, "call_offs": call_offs}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parent / "data")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for name, df in build_tables(args.seed).items():
        df.to_csv(args.out / f"{name}.csv", index=False, lineterminator="\n")
        print(f"{name}.csv: {len(df):,} rows")
