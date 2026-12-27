# MySQL scripts: home care workforce dashboard

All data is synthetic. No real client, caregiver or agency results.

## Run order
Needs MySQL 8.0+. Start in `synthetic-data-v2/data`, the folder with the corrected CSVs. `01_schema.sql` drops and recreates the `home_care` database.

    mysql -u root -p -e "SET GLOBAL local_infile = 1"
    mysql -u root -p --local-infile=1 < ../../sql/01_schema.sql
    mysql -u root -p --local-infile=1 < ../../sql/02_load.sql
    mysql -u root -p -t < ../../sql/03_checks.sql
    mysql -u root -p    < ../../sql/04_views.sql
    mysql -u root -p -t < ../../sql/05_operations_kpis.sql
    mysql -u root -p -t < ../../sql/06_caregiver_kpis.sql
    bash ../../sql/07_export_for_tableau.sh ../../sql/tableau_exports -u root -p

The last step writes the CSVs in `tableau_exports`, ready for Tableau Public.

The load script expects the corrected files.

## Results on the corrected CSVs (run 2026-12-27, MySQL 8.0.46)
All checks in `03_checks.sql` return 0 problems. Headline figures were recomputed separately in Pandas and matched. They describe invented data, not a real agency.

| KPI | Result |
|---|---|
| Fill rate (completed / scheduled visits) | 88.0% (13,424 of 15,248) |
| Unfilled shifts | 763 |
| Call-off rate, of shifts with a caregiver | 8.2% (1,226) |
| Late arrival rate, over 5 minutes | 10.8% of completed |
| Average time to fill, first posting | 22.1 hours |
| Average time to fill, replacement after a call-off | 5.1 hours |
| Average notice before call-off | 11.9 hours |
| Delivered vs authorized hours | 79.7% |
| Turnover, 2026 | 59.7% (46 exits, average headcount 77) |
| Median tenure | 422.5 days (active 484.5, left 182.5) |
| Reliability score, active caregivers | 80.5% average |
| Hours per week, active caregivers | 20.9 |
| Overtime hours (over 40 a week) | 1,382 |
| Average distance, active caregivers | 11.6 miles |
| At-risk caregivers | 7 of 74 active |

## How things are counted
- A covered call-off has two rows, the call-off and its replacement. Scheduled visits count the original row only.
- Reliability divides by all shifts assigned to the caregiver. Unfilled shifts have no caregiver, so they do not count.
- Turnover is exits in the period divided by the average of opening and closing headcount.
- Averages across caregivers give each caregiver equal weight.
- Overtime uses the scheduled hours of completed shifts, to match `overtime_flag`.
- Authorized hours count from each client's start date.

## Guesses to confirm (change them in `kpi_settings`, created by `01_schema.sql`)
- Late means more than 5 minutes after the scheduled start.
- Overtime is hours over 40 in a Monday to Sunday week.
- Low hours is under half of the caregiver's weekly maximum over the last 4 weeks, or since hire if shorter.
- Recent call-offs is 2 or more in the last 4 weeks.
- At risk means at least 2 of the 4 reasons. 40 of 74 have at least one.
- "Today" is the last scheduled date in the data, 2026-12-31.
