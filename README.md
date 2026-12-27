# Home Care Workforce Dashboard

Shift reliability and caregiver retention, by Primrose Tinovimba Zavirima.

**[Open the live dashboard on Tableau Public](https://public.tableau.com/app/profile/primrose.zavirima/viz/HomeCareDashboardv3/3Recommendations)**

> **All data in this project is synthetic.** The caregivers, clients and shifts were generated in Python, and the main patterns were built in on purpose. Nothing here describes a real agency, client or caregiver.

![Operations overview page](images/1-operations-overview.png)

## Business problem

Home care agencies lose revenue and client trust when shifts go unfilled, caregivers call off or arrive late, and good caregivers quit. Managers need one view that answers three questions:

1. Are shifts being filled reliably?
2. Which caregivers are reliable, overloaded, or at risk of leaving?
3. What should management do next week?

## Data

One year (2026) of invented activity for a home care agency in the Dallas area.

| Table | Rows | What it holds |
|---|---|---|
| `caregivers` | 120 | Hire and exit dates, pay rate, skills, maximum weekly hours |
| `clients` | 200 | Start date, city, care level, authorized weekly hours |
| `shifts` | 15,691 | Schedule, status, clock times, distance, overtime flag |
| `call_offs` | 1,226 | Reason, notice given, whether a replacement was found |

The 15,691 shift rows cover 15,248 client visits. When a caregiver calls off and someone else covers, the visit has two rows: the call-off and the replacement.

Every rate used to generate the data is an assumption, listed at the top of `synthetic-data-v2/generate_data.py`.

## Tools

- **Python (Pandas):** data generation, cleaning, and validation
- **MySQL 8:** data model and KPI queries
- **Tableau Public:** three-page dashboard

## KPIs

| KPI | Result | How it is counted |
|---|---|---|
| Fill rate | 88.0% | Completed shifts / client visits (13,424 of 15,248) |
| Unfilled shifts | 763 | Visits with no caregiver assigned |
| Call-off rate | 8.2% | Call-offs / shifts with a caregiver assigned |
| Late arrivals | 10.8% | Completed shifts that started more than 5 minutes late |
| Average time to fill | 22.1 hours; 5.1 hours | First posting; replacement after a call-off |
| Average notice before a call-off | 11.9 hours | |
| Delivered vs authorized hours | 79.7% | |
| Turnover, 2026 | 59.7% | 46 exits / average headcount of 77 |
| Median tenure, active caregivers | 484.5 days | |
| Active caregivers at risk | 7 of 74 | At least two of: low hours, long distance, recent call-offs, short tenure |

Reliability score is the share of a caregiver's assigned shifts that were completed on time.

## Insights

- **Weekends are the weak spot.** 9.6% of weekend visits went unfilled, against 2.9% on weekdays. Weekends held 31% of visits but 60% of unfilled shifts. Sunday was the worst day, with 266.
- **Long trips go with more call-offs.** Caregivers called off 14.0% of shifts over 20 miles away, against 6.5% of shorter ones.
- **New caregivers leave most often in their second and third months.** There were 22.9 exits per 100 caregiver-months at 30 to 59 days employed and 17.4 at 60 to 89 days, against 3.3 after 180 days.
- **Turnover is high at both ends of the workload.** 53.8% of caregivers averaging under 15 hours a week left, as did 48.6% of those at 25 hours and over. In between, 15.9% left.

Distance is linked to call-offs here. The data does not clearly show that it is linked to caregivers leaving.

![Caregiver reliability and retention page](images/2-caregivers.png)

## Recommendations

1. **Offer more hours to reliable caregivers.** 22 active caregivers have a reliability score of at least 80% and at least 8 spare hours a week. Together they have about 310 spare hours a week.
2. **Cut assignments over 20 miles.** They are 22% of assigned shifts but 38% of call-offs.
3. **Build a weekend backup pool,** starting with Sundays.
4. **Check in with new caregivers at 30, 60 and 90 days.**
5. **Plan to hire 4 caregivers next month.** That matches average monthly exits in 2026, rounded up, and holds headcount steady.

![Recommendations page](images/3-recommendations.png)

## Limitations

- **The patterns were planted.** Finding them shows that the analysis works. It does not show that they hold at a real agency.
- **These are links, not causes.** For example, the data cannot prove that cutting travel would cut call-offs.
- **Some groups are small.** Turnover rests on 46 exits, so rates for smaller groups are rough.
- **Thresholds are assumptions.** These include 5 minutes for late, 20 miles for long distance, 80% for reliable, and two reasons for at risk. An agency would set its own.
- **The hiring number is a simple average,** not a forecast model.

## Repository contents

| Folder | Contents |
|---|---|
| `synthetic-data-v2/` | Data generator, data checks, and the four CSV files |
| `sql/` | Schema, loading, checks, views, KPI queries, and the Tableau export |
| `validation/` | Validation and cleaning notebook, with its results |
| `tableau/` | Packaged Tableau workbook and the scripts that build it |
| `images/` | Dashboard screenshots |

## Run it yourself

    cd synthetic-data-v2
    pip install pandas numpy
    python generate_data.py
    python check_data.py

Then follow `sql/README.md` to load MySQL and run the KPI queries. To run the notebook, install `scipy`, `matplotlib` and `jupyter`, then open it from the `validation` folder. To see the dashboard without running anything, use the Tableau Public link at the top.
