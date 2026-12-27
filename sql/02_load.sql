-- 02_load.sql : load the four CSVs in synthetic-data-v2/data. Run from that folder, with
--   mysql --local-infile=1 ...        (server also needs: SET GLOBAL local_infile = 1;)
-- Lines end at \n and a trailing \r is trimmed, so Windows and Linux files both load.
USE home_care;

LOAD DATA LOCAL INFILE 'caregivers.csv' INTO TABLE caregivers
FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '"' LINES TERMINATED BY '\n' IGNORE 1 LINES
(caregiver_id, hire_date, status, @exit_date, pay_rate, home_zip, skills, languages, @max_hours)
SET exit_date      = NULLIF(@exit_date, ''),
    max_hours_week = TRIM(TRAILING '\r' FROM @max_hours);

LOAD DATA LOCAL INFILE 'clients.csv' INTO TABLE clients
FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '"' LINES TERMINATED BY '\n' IGNORE 1 LINES
(client_id, start_date, status, city, zip, care_level, @auth_hours)
SET authorized_hours_week = TRIM(TRAILING '\r' FROM @auth_hours);

-- Blank caregiver, distance, clock and filled_at values load as NULL.
LOAD DATA LOCAL INFILE 'shifts.csv' INTO TABLE shifts
FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '"' LINES TERMINATED BY '\n' IGNORE 1 LINES
(shift_id, client_id, @caregiver_id, scheduled_date, scheduled_start, scheduled_end, scheduled_hours,
 status, @clock_in, @clock_out, @delivered, @distance, overtime_flag, @posted_at, @filled_at, @replaces)
SET caregiver_id      = NULLIF(@caregiver_id, ''),
    clock_in_time     = NULLIF(@clock_in, ''),
    clock_out_time    = NULLIF(@clock_out, ''),
    delivered_hours   = COALESCE(NULLIF(@delivered, ''), 0),
    distance_miles    = NULLIF(@distance, ''),
    posted_at         = NULLIF(@posted_at, ''),
    filled_at         = NULLIF(@filled_at, ''),
    replaces_shift_id = NULLIF(TRIM(TRAILING '\r' FROM @replaces), '');

LOAD DATA LOCAL INFILE 'call_offs.csv' INTO TABLE call_offs
FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '"' LINES TERMINATED BY '\n' IGNORE 1 LINES
(call_off_id, shift_id, caregiver_id, reason, notice_hours_before_shift, @replaced)
SET replacement_found_flag = TRIM(TRAILING '\r' FROM @replaced);

INSERT INTO kpi_settings (period_start, period_end)
SELECT MIN(scheduled_date), MAX(scheduled_date) FROM shifts;

ANALYZE TABLE caregivers, clients, shifts, call_offs;
