# Synthetic home care data, version 2

All people, clients and visits here are invented. City names and zip codes are real places, used only to give plausible distances.

## Run it

    pip install pandas numpy        # built with pandas 3.0.5, numpy 2.5.3
    python generate_data.py         # writes data/ with seed 2026
    python check_data.py            # 20 checks, then the pattern strengths

The same seed gives the same files. A different numpy version could change the random draws.

## Files

`data/caregivers.csv` and `data/clients.csv` keep their original columns, and so does `data/call_offs.csv`. `data/shifts.csv` has four new columns:

| Column | Meaning |
|---|---|
| `scheduled_end` | Full date and time, after `scheduled_start`. Night visits end the next day. |
| `posted_at` | When the visit was opened for filling: 14 days ahead, or the moment of the call-off for a replacement. |
| `filled_at` | When a caregiver was assigned. Blank if unfilled. |
| `replaces_shift_id` | On a replacement row, the called-off shift it covers. Blank on every other row. |

## How to count things

- **One client visit can have two rows.** When a caregiver calls off and a replacement is found, the call-off keeps its row and the replacement gets its own.
- **Fill rate** = completed rows / rows where `replaces_shift_id` is blank. Dividing by all rows understates it.
- **Call-off rate** = `call_off` rows / rows with a caregiver.
- **Time to fill** = `filled_at - posted_at`. Report first postings and replacements separately, because they run on very different clocks.
- **Late** = clocked in more than 5 minutes after the start.
- **Overtime**: `overtime_flag` is 1 on a completed shift that takes the caregiver's completed scheduled hours past 40 for the Monday to Sunday week. The shift that crosses 40 and every later one that week are flagged. A night shift counts in the week it starts.
- **Blank fields**: unfilled shifts have no caregiver, distance or `filled_at`. Load blanks as NULL in MySQL, not as empty text.
- **Exit date**: no shift is dated on or after it.
- **Authorized hours** should only be counted from each client's `start_date`.

## What is a guess

Every rate in the settings block at the top of `generate_data.py` is a guess, not an agency or industry figure. The main ones:

- Unfilled chance: 2.5% on weekdays, 8.5% on weekends.
- Call-off chance: 5.5% base, times 2.3 over 20 miles, times 1.8 after repeated overtime.
- Weekly chance of leaving: 0.5% base, times 4 in the first 90 days, 2.3 under 15 hours a week, 3.5 after repeated overtime, 1.4 when average distance is over 18 miles.
- 80 caregivers on staff on January 1 and 40 hired during 2026.
- Authorized hours are 4 to 32 a week, lower than the original 10 to 40, so that visits cover about 90% of them.
- About 1 in 7 caregivers is regularly sent far away, and up to 24 full-timers pick up most of the overtime.

## Limits

- The patterns were put in on purpose. Finding them shows the analysis works, not that they hold at a real agency.
- Turnover rests on 46 departures, so its rates are rough. The overtime result rests on 8.
- Pay rate, skills and languages have no built-in effect on anything.
- The files cover all of 2026, including days that had not happened when they were made.
