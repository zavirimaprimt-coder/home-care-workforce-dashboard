-- 05_operations_kpis.sql : operations KPIs (dashboard page 1)
USE home_care;

-- One client visit can have two rows: the called-off shift and its replacement.
-- Visits are counted on the original row (visit_flag = 1).

-- 1. Headline KPIs.
--    fill_rate_pct = completed / visits. The other version drops visits the client cancelled.
--    call_off_rate_pct is out of shifts that had a caregiver.
--    late_rate_pct is out of completed shifts, because only they have a clock-in.
SELECT COUNT(*)                                                      AS shift_rows,
       SUM(visit_flag)                                               AS scheduled_visits,
       SUM(fill_flag)                                                AS completed_visits,
       ROUND(100 * SUM(fill_flag) / SUM(visit_flag), 1)              AS fill_rate_pct,
       ROUND(100 * SUM(fill_flag)
             / NULLIF(SUM(visit_flag) - SUM(status = 'cancelled_client'), 0), 1) AS fill_rate_excl_client_cancel_pct,
       SUM(status = 'unfilled')                                      AS unfilled_shifts,
       SUM(status = 'call_off')                                      AS call_off_shifts,
       ROUND(100 * SUM(status = 'call_off') / COUNT(caregiver_id), 1) AS call_off_rate_pct,
       ROUND(100 * AVG(1 - on_time_flag), 1)                         AS late_rate_pct,
       ROUND(100 * AVG(CASE WHEN status = 'completed'
                            THEN late_minutes > 15 END), 1)          AS late_over_15_min_pct
FROM v_shifts;

-- 2. Average time to fill. First postings and replacements run on different clocks,
--    so do not average them together. Unfilled shifts have no filled_at and are left out.
SELECT IF(visit_flag = 1, 'first posting', 'replacement')            AS posting_type,
       COUNT(filled_at)                                              AS shifts_measured,
       ROUND(AVG(TIMESTAMPDIFF(MINUTE, posted_at, filled_at)) / 60, 1) AS avg_hours_to_fill
FROM v_shifts GROUP BY posting_type ORDER BY posting_type;

-- 3. Notice before call-off, and how often a replacement was found.
SELECT COUNT(*)                                       AS call_offs,
       ROUND(AVG(notice_hours_before_shift), 1)       AS avg_notice_hours,
       ROUND(100 * AVG(notice_hours_before_shift < 24), 1) AS under_24h_notice_pct,
       ROUND(100 * AVG(replacement_found_flag), 1)    AS replacement_found_pct
FROM call_offs;

-- 4. Delivered vs authorized hours. Authorized = weekly hours x weeks in the period
--    from the client's start date. Assumes every client stays authorized to the end,
--    because clients have no end date.
WITH auth AS (
  SELECT SUM(c.authorized_hours_week
             * (DATEDIFF(k.period_end, GREATEST(c.start_date, k.period_start)) + 1) / 7) AS authorized_hours
  FROM clients c CROSS JOIN kpi_settings k WHERE c.start_date <= k.period_end
), d AS (SELECT SUM(delivered_hours) AS delivered_hours, SUM(IF(replaces_shift_id IS NULL, scheduled_hours, 0)) AS scheduled_hours FROM shifts)
SELECT ROUND(delivered_hours) AS delivered_hours, ROUND(scheduled_hours) AS scheduled_hours,
       ROUND(authorized_hours) AS authorized_hours,
       ROUND(100 * delivered_hours / authorized_hours, 1) AS delivered_vs_authorized_pct,
       ROUND(100 * scheduled_hours / authorized_hours, 1) AS scheduled_vs_authorized_pct
FROM auth CROSS JOIN d;

-- 5. Fill rate by week (trend chart). First and last weeks can be partial.
SELECT week_start, SUM(visit_flag) AS scheduled_visits,
       ROUND(100 * SUM(fill_flag) / SUM(visit_flag), 1) AS fill_rate_pct, SUM(status = 'unfilled') AS unfilled_shifts
FROM v_shifts GROUP BY week_start ORDER BY week_start;

-- 6. By day of week.
SELECT DAYNAME(MIN(scheduled_date)) AS day_name, SUM(visit_flag) AS scheduled_visits,
       SUM(status = 'unfilled') AS unfilled_shifts,
       ROUND(100 * SUM(status = 'unfilled') / SUM(visit_flag), 1) AS unfilled_rate_pct,
       ROUND(100 * SUM(status = 'call_off') / COUNT(caregiver_id), 1) AS call_off_rate_pct
FROM v_shifts GROUP BY WEEKDAY(scheduled_date) ORDER BY WEEKDAY(scheduled_date);

-- 7. Call-off reasons.
SELECT reason, COUNT(*) AS call_offs, ROUND(100 * COUNT(*) / SUM(COUNT(*)) OVER (), 1) AS share_pct
FROM call_offs GROUP BY reason ORDER BY call_offs DESC;

-- 8. Heatmap: day by start time (0 = Monday). Missed = no completed row for the visit,
--    client cancellations excluded.
SELECT WEEKDAY(scheduled_date) AS day_number, DAYNAME(MIN(scheduled_date)) AS day_name,
       TIME_FORMAT(scheduled_start, '%H:%i') AS start_time, SUM(visit_flag) AS scheduled_visits,
       ROUND(100 * (1 - SUM(fill_flag) / (SUM(visit_flag) - SUM(status = 'cancelled_client'))), 1) AS missed_rate_pct
FROM v_shifts GROUP BY WEEKDAY(scheduled_date), scheduled_start
ORDER BY WEEKDAY(scheduled_date), scheduled_start;

-- 9. Call-off rate by distance.
SELECT IF(s.distance_miles > k.long_distance_miles, 'over limit', 'within limit') AS distance_band,
       COUNT(*) AS scheduled_shifts, ROUND(100 * AVG(s.status = 'call_off'), 1) AS call_off_rate_pct
FROM shifts s CROSS JOIN kpi_settings k WHERE s.distance_miles IS NOT NULL
GROUP BY distance_band ORDER BY distance_band;
