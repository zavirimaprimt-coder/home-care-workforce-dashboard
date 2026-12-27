-- 03_checks.sql : data checks. Read these before trusting any KPI.
USE home_care;

SELECT 'caregivers' AS table_name, COUNT(*) AS row_count FROM caregivers
UNION ALL SELECT 'clients', COUNT(*) FROM clients
UNION ALL SELECT 'shifts', COUNT(*) FROM shifts
UNION ALL SELECT 'call_offs', COUNT(*) FROM call_offs;

-- Each problem count should be 0.
SELECT 'shifts after caregiver exit date' AS problem, COUNT(*) AS n
  FROM shifts s JOIN caregivers c USING (caregiver_id) WHERE s.scheduled_date > c.exit_date
UNION ALL
SELECT 'completed shifts after caregiver exit date', COUNT(*)
  FROM shifts s JOIN caregivers c USING (caregiver_id)
  WHERE s.scheduled_date > c.exit_date AND s.status = 'completed'
UNION ALL
SELECT 'shifts before caregiver hire date', COUNT(*)
  FROM shifts s JOIN caregivers c USING (caregiver_id) WHERE s.scheduled_date < c.hire_date
UNION ALL
SELECT 'shifts before client start date', COUNT(*)
  FROM shifts s JOIN clients c USING (client_id) WHERE s.scheduled_date < c.start_date
UNION ALL
SELECT 'completed shifts starting before the caregiver''s previous one ends', COUNT(*)
  FROM (SELECT TIMESTAMP(scheduled_date, scheduled_start) AS starts_at,
               LAG(scheduled_end) OVER (PARTITION BY caregiver_id
                   ORDER BY scheduled_date, scheduled_start, shift_id) AS prev_end
        FROM shifts WHERE status = 'completed') x
  WHERE starts_at < prev_end
UNION ALL
SELECT 'completed shifts without both clock times', COUNT(*)
  FROM shifts WHERE status = 'completed' AND (clock_in_time IS NULL OR clock_out_time IS NULL)
UNION ALL
SELECT 'call_off shifts with no call_offs row', COUNT(*)
  FROM shifts s LEFT JOIN call_offs o USING (shift_id)
  WHERE s.status = 'call_off' AND o.shift_id IS NULL
UNION ALL
SELECT 'call_offs rows whose shift is not a call_off', COUNT(*)
  FROM call_offs o JOIN shifts s USING (shift_id) WHERE s.status <> 'call_off'
UNION ALL
SELECT 'call_offs caregiver differs from shift caregiver', COUNT(*)
  FROM call_offs o JOIN shifts s USING (shift_id) WHERE NOT (o.caregiver_id <=> s.caregiver_id)
UNION ALL
SELECT 'unfilled shifts that still name a caregiver', COUNT(*)
  FROM shifts WHERE status = 'unfilled' AND caregiver_id IS NOT NULL
UNION ALL
SELECT 'assigned shifts with no caregiver', COUNT(*)
  FROM shifts WHERE status <> 'unfilled' AND caregiver_id IS NULL
UNION ALL
SELECT 'filled before posted', COUNT(*) FROM shifts WHERE filled_at < posted_at
UNION ALL
SELECT 'replacement does not match a called-off shift (client, date, start)', COUNT(*)
  FROM shifts r JOIN shifts o ON o.shift_id = r.replaces_shift_id
  WHERE o.status <> 'call_off' OR o.client_id <> r.client_id
     OR o.scheduled_date <> r.scheduled_date OR o.scheduled_start <> r.scheduled_start
UNION ALL
SELECT 'replacement_found_flag disagrees with the shifts table', COUNT(*)
  FROM call_offs o LEFT JOIN shifts r ON r.replaces_shift_id = o.shift_id
  WHERE o.replacement_found_flag <> (r.shift_id IS NOT NULL);
