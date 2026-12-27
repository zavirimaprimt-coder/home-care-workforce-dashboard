-- 04_views.sql : derived fields, shared by the KPI queries and usable from Tableau or Power BI.
USE home_care;

-- One row per shift with late_minutes, fill_flag and on_time_flag.
-- visit_flag is 1 on the original row of each client visit and 0 on a replacement row,
-- so fill rate = SUM(fill_flag) / SUM(visit_flag).
CREATE OR REPLACE VIEW v_shifts AS
SELECT
  s.*,
  s.scheduled_date - INTERVAL WEEKDAY(s.scheduled_date) DAY AS week_start,   -- Monday
  (s.status = 'completed') AS fill_flag,
  (s.replaces_shift_id IS NULL) AS visit_flag,
  CASE WHEN s.status = 'completed' THEN
    GREATEST(TIMESTAMPDIFF(MINUTE, TIMESTAMP(s.scheduled_date, s.scheduled_start), s.clock_in_time), 0)
  END AS late_minutes,
  CASE WHEN s.status = 'completed' THEN
    TIMESTAMPDIFF(MINUTE, TIMESTAMP(s.scheduled_date, s.scheduled_start), s.clock_in_time)
      <= k.late_grace_minutes
  END AS on_time_flag,
  (c.exit_date IS NOT NULL AND s.scheduled_date > c.exit_date) AS after_exit_flag
FROM shifts s
CROSS JOIN kpi_settings k
LEFT JOIN caregivers c ON c.caregiver_id = s.caregiver_id;

-- One row per caregiver and Mon-Sun week with completed work. Overtime counts the scheduled
-- hours of completed shifts, matching overtime_flag, so clocking out late is not overtime.
-- Shifts dated after the caregiver's exit are left out.
CREATE OR REPLACE VIEW v_caregiver_week AS
SELECT v.caregiver_id, v.week_start,
       SUM(v.delivered_hours) AS hours_worked,
       GREATEST(SUM(v.scheduled_hours) - MAX(k.overtime_week_hours), 0) AS overtime_hours
FROM v_shifts v CROSS JOIN kpi_settings k
WHERE v.status = 'completed' AND v.after_exit_flag = 0
GROUP BY v.caregiver_id, v.week_start;

-- One row per caregiver: reliability, workload, distance, tenure.
-- Shifts dated after exit are left out here too.
CREATE OR REPLACE VIEW v_caregiver_kpis AS
WITH base AS (
  SELECT v.caregiver_id,
    COUNT(*)                                                    AS scheduled_shifts,
    SUM(v.status = 'completed')                                 AS completed_shifts,
    SUM(COALESCE(v.on_time_flag, 0))                            AS on_time_shifts,
    SUM(v.status IN ('completed','call_off'))                   AS caregiver_controlled_shifts,
    SUM(v.status = 'call_off')                                  AS call_offs,
    SUM(v.delivered_hours)                                      AS delivered_hours,
    AVG(v.distance_miles)                                       AS avg_distance_miles,
    SUM(CASE WHEN v.scheduled_date > k.period_end - INTERVAL k.recent_days DAY
             THEN v.delivered_hours ELSE 0 END)                 AS hours_last_4_weeks,
    SUM(v.scheduled_date > k.period_end - INTERVAL k.recent_days DAY
        AND v.status = 'call_off')                              AS call_offs_last_4_weeks
  FROM v_shifts v CROSS JOIN kpi_settings k
  WHERE v.caregiver_id IS NOT NULL AND v.after_exit_flag = 0
  GROUP BY v.caregiver_id
),
ot AS (
  SELECT caregiver_id, SUM(overtime_hours) AS overtime_hours
  FROM v_caregiver_week GROUP BY caregiver_id
)
SELECT
  c.caregiver_id, c.status, c.hire_date, c.exit_date, c.max_hours_week,
  DATEDIFF(COALESCE(c.exit_date, k.period_end), c.hire_date)    AS tenure_days,
  COALESCE(b.scheduled_shifts, 0)                               AS scheduled_shifts,
  COALESCE(b.completed_shifts, 0)                               AS completed_shifts,
  COALESCE(b.call_offs, 0)                                      AS call_offs,
  b.on_time_shifts / b.scheduled_shifts                         AS reliability_score,
  b.on_time_shifts / NULLIF(b.caregiver_controlled_shifts, 0)   AS reliability_controlled,
  -- Hours per week over the weeks employed inside the data period.
  b.delivered_hours / NULLIF((DATEDIFF(LEAST(COALESCE(c.exit_date, k.period_end), k.period_end),
                               GREATEST(c.hire_date, k.period_start)) + 1) / 7, 0) AS hours_per_week,
  COALESCE(ot.overtime_hours, 0)                                AS overtime_hours,
  b.avg_distance_miles,
  COALESCE(b.hours_last_4_weeks, 0)                             AS hours_last_4_weeks,
  COALESCE(b.call_offs_last_4_weeks, 0)                         AS call_offs_last_4_weeks
FROM caregivers c
CROSS JOIN kpi_settings k
LEFT JOIN base b ON b.caregiver_id = c.caregiver_id
LEFT JOIN ot     ON ot.caregiver_id = c.caregiver_id;

-- At-risk flag with reasons, active caregivers only.
CREATE OR REPLACE VIEW v_at_risk AS
WITH r AS (
  SELECT q.*, k.at_risk_min_reasons,
    -- Recent hires are judged on the weeks since their hire date.
    (q.hours_last_4_weeks / (LEAST(k.recent_days, q.tenure_days + 1) / 7)
       < k.low_hours_share * q.max_hours_week)                 AS low_hours,
    COALESCE(q.avg_distance_miles > k.long_distance_miles, 0)  AS long_distance,
    (q.call_offs_last_4_weeks >= k.recent_calloffs_min)        AS recent_call_offs,
    (q.tenure_days < k.short_tenure_days)                      AS short_tenure
  FROM v_caregiver_kpis q CROSS JOIN kpi_settings k
  WHERE q.status = 'active'
)
SELECT caregiver_id, tenure_days, max_hours_week, hours_last_4_weeks, avg_distance_miles,
       call_offs_last_4_weeks, reliability_score,
       low_hours, long_distance, recent_call_offs, short_tenure,
       low_hours + long_distance + recent_call_offs + short_tenure AS reason_count,
       (low_hours + long_distance + recent_call_offs + short_tenure) >= at_risk_min_reasons AS at_risk_flag,
       CONCAT_WS(', ', IF(low_hours, 'low hours', NULL), IF(long_distance, 'long distance', NULL),
                 IF(recent_call_offs, 'recent call-offs', NULL),
                 IF(short_tenure, 'short tenure', NULL)) AS reasons
FROM r;
