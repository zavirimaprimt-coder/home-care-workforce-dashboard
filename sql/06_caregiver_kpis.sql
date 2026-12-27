-- 06_caregiver_kpis.sql : caregiver KPIs (dashboard page 2)
-- Run 03_checks.sql first. If shifts exist after exit dates, treat everything here as unreliable.
USE home_care;

-- 1. Turnover for the data period.
--    turnover_pct = exits in the period / average of opening and closing headcount.
--    share_of_all_hired_left_pct is a different measure and includes earlier exits.
WITH t AS (
  SELECT SUM(c.exit_date BETWEEN k.period_start AND k.period_end)                         AS exits,
         SUM(c.hire_date < k.period_start AND (c.exit_date IS NULL OR c.exit_date >= k.period_start)) AS opening,
         SUM(c.hire_date <= k.period_end AND (c.exit_date IS NULL OR c.exit_date > k.period_end))     AS closing,
         AVG(c.status = 'left') AS share_left
  FROM caregivers c CROSS JOIN kpi_settings k)
SELECT opening AS opening_headcount, COALESCE(exits, 0) AS exits, closing AS closing_headcount,
       ROUND(100 * COALESCE(exits, 0) / NULLIF((opening + closing) / 2, 0), 1) AS turnover_pct,
       ROUND(100 * share_left, 1) AS share_of_all_hired_left_pct
FROM t;

-- 2. Median tenure in days (MySQL has no MEDIAN function).
WITH g AS (
  SELECT 'all' AS grp, tenure_days FROM v_caregiver_kpis
  UNION ALL SELECT status, tenure_days FROM v_caregiver_kpis
), o AS (
  SELECT grp, tenure_days, ROW_NUMBER() OVER (PARTITION BY grp ORDER BY tenure_days) AS rn,
         COUNT(*) OVER (PARTITION BY grp) AS n FROM g)
SELECT grp AS caregivers, MAX(n) AS caregiver_count, ROUND(AVG(tenure_days), 1) AS median_tenure_days
FROM o WHERE rn IN (FLOOR((n + 1) / 2), CEIL((n + 1) / 2)) GROUP BY grp ORDER BY grp;

-- 3. Averages across caregivers, by status.
--    reliability = completed on time / all shifts assigned to the caregiver (the spec's definition).
--    reliability_controlled also leaves out client-cancelled shifts,
--    which are not the caregiver's doing. Unfilled shifts have no caregiver.
SELECT status, COUNT(*) AS caregivers,
       ROUND(100 * AVG(reliability_score), 1)      AS avg_reliability_pct,
       ROUND(100 * AVG(reliability_controlled), 1) AS avg_reliability_controlled_pct,
       ROUND(AVG(hours_per_week), 1)               AS avg_hours_per_week,
       ROUND(SUM(overtime_hours))                  AS overtime_hours,
       ROUND(AVG(avg_distance_miles), 1)           AS avg_distance_miles
FROM v_caregiver_kpis GROUP BY status;

-- 4. Overtime two ways: hours over the weekly limit, and hours on shifts carrying overtime_flag.
SELECT (SELECT ROUND(SUM(overtime_hours)) FROM v_caregiver_week)        AS weekly_overtime_hours,
       (SELECT COUNT(*) FROM v_caregiver_week WHERE overtime_hours > 0) AS caregiver_weeks_with_overtime,
       (SELECT ROUND(SUM(delivered_hours)) FROM v_shifts
         WHERE overtime_flag = 1 AND after_exit_flag = 0)               AS hours_on_flagged_shifts;

-- 5. Turnover by tenure band. A raw exit count favours the bands caregivers spend longest in,
--    so compare exits per 100 caregiver-months worked in that band during the period.
WITH bands AS (
  SELECT '1: 0-29 days' AS tenure_band, 0 AS lo, 29 AS hi UNION ALL SELECT '2: 30-59', 30, 59
  UNION ALL SELECT '3: 60-89', 60, 89 UNION ALL SELECT '4: 90-179', 90, 179
  UNION ALL SELECT '5: 180+', 180, 100000
), x AS (
  SELECT b.tenure_band,
    GREATEST(DATEDIFF(LEAST(COALESCE(c.exit_date, k.period_end), k.period_end, c.hire_date + INTERVAL b.hi DAY),
                      GREATEST(c.hire_date + INTERVAL b.lo DAY, k.period_start)) + 1, 0) AS days_in_band,
    COALESCE(c.exit_date BETWEEN k.period_start AND k.period_end
             AND DATEDIFF(c.exit_date, c.hire_date) BETWEEN b.lo AND b.hi, 0) AS exits
  FROM caregivers c CROSS JOIN bands b CROSS JOIN kpi_settings k)
SELECT tenure_band, SUM(exits) AS exits, ROUND(SUM(days_in_band) / 30.4) AS caregiver_months,
       ROUND(100 * SUM(exits) / NULLIF(SUM(days_in_band) / 30.4, 0), 1) AS exits_per_100_caregiver_months
FROM x GROUP BY tenure_band ORDER BY tenure_band;

-- 5b. Average weekly hours vs leaving. An association only, not proof of cause.
SELECT CASE WHEN hours_per_week < 15 THEN '1: under 15' WHEN hours_per_week < 25 THEN '2: 15-24.9'
            ELSE '3: 25+' END AS hours_per_week_band,
       COUNT(*) AS caregivers, SUM(status = 'left') AS left_count, ROUND(100 * AVG(status = 'left'), 1) AS left_pct
FROM v_caregiver_kpis WHERE hours_per_week IS NOT NULL
GROUP BY hours_per_week_band ORDER BY hours_per_week_band;

-- 6. At-risk summary, active caregivers.
SELECT COUNT(*) AS active_caregivers, SUM(at_risk_flag) AS at_risk, SUM(reason_count >= 1) AS any_reason,
       SUM(low_hours) AS low_hours, SUM(long_distance) AS long_distance,
       SUM(recent_call_offs) AS recent_call_offs, SUM(short_tenure) AS short_tenure
FROM v_at_risk;

-- 7. At-risk table with reasons.
SELECT caregiver_id, reasons, reason_count, hours_last_4_weeks, max_hours_week,
       ROUND(avg_distance_miles, 1) AS avg_distance_miles, call_offs_last_4_weeks, tenure_days,
       ROUND(100 * reliability_score, 1) AS reliability_pct
FROM v_at_risk WHERE at_risk_flag = 1 ORDER BY reason_count DESC, reliability_score, caregiver_id;

-- 8. One row per caregiver, for charts and tables.
SELECT caregiver_id, status, tenure_days, scheduled_shifts, completed_shifts, call_offs,
       ROUND(100 * reliability_score, 1) AS reliability_pct, ROUND(hours_per_week, 1) AS hours_per_week,
       ROUND(overtime_hours, 1) AS overtime_hours, ROUND(avg_distance_miles, 1) AS avg_distance_miles
FROM v_caregiver_kpis ORDER BY reliability_score DESC, caregiver_id;
