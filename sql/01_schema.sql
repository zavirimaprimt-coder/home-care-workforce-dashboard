-- 01_schema.sql : tables for the synthetic home care dataset (MySQL 8.0+)
-- All data is synthetic. No real client, caregiver or agency information.
-- WARNING: this drops and recreates the home_care database.

DROP DATABASE IF EXISTS home_care;
CREATE DATABASE home_care CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
USE home_care;

CREATE TABLE caregivers (
  caregiver_id   VARCHAR(10)   NOT NULL,
  hire_date      DATE          NOT NULL,
  status         ENUM('active','left') NOT NULL,
  exit_date      DATE          NULL,               -- blank while active
  pay_rate       DECIMAL(6,2)  NOT NULL,
  home_zip       CHAR(5)       NOT NULL,           -- text, so leading zeros survive
  skills         VARCHAR(100)  NOT NULL,
  languages      VARCHAR(100)  NOT NULL,
  max_hours_week TINYINT UNSIGNED NOT NULL,
  PRIMARY KEY (caregiver_id),
  CONSTRAINT ck_cg_exit_order  CHECK (exit_date IS NULL OR exit_date >= hire_date),
  CONSTRAINT ck_cg_exit_status CHECK ((status = 'left') = (exit_date IS NOT NULL))
);

CREATE TABLE clients (
  client_id             VARCHAR(10) NOT NULL,
  start_date            DATE        NOT NULL,
  status                VARCHAR(20) NOT NULL,
  city                  VARCHAR(60) NOT NULL,
  zip                   CHAR(5)     NOT NULL,
  care_level            ENUM('low','medium','high') NOT NULL,
  authorized_hours_week SMALLINT UNSIGNED NOT NULL,
  PRIMARY KEY (client_id)
);

CREATE TABLE shifts (
  shift_id        VARCHAR(12)  NOT NULL,
  client_id       VARCHAR(10)  NOT NULL,
  caregiver_id    VARCHAR(10)  NULL,               -- blank on an unfilled shift
  scheduled_date  DATE         NOT NULL,
  scheduled_start TIME         NOT NULL,
  scheduled_end   DATETIME     NOT NULL,           -- DATETIME: night shifts end the next day
  scheduled_hours DECIMAL(4,2) NOT NULL,
  status          ENUM('completed','unfilled','call_off','cancelled_client') NOT NULL,
  clock_in_time   DATETIME     NULL,
  clock_out_time  DATETIME     NULL,
  delivered_hours DECIMAL(5,2) NOT NULL DEFAULT 0,
  distance_miles  DECIMAL(5,1) NULL,
  overtime_flag   TINYINT      NOT NULL DEFAULT 0,
  posted_at       DATETIME     NULL,               -- opened for filling, or re-opened after a call-off
  filled_at       DATETIME     NULL,               -- caregiver assigned; blank if unfilled
  replaces_shift_id VARCHAR(12) NULL,              -- on a replacement row: the called-off shift it covers
  PRIMARY KEY (shift_id),
  KEY ix_shifts_caregiver_date (caregiver_id, scheduled_date),
  KEY ix_shifts_client_date    (client_id, scheduled_date),
  KEY ix_shifts_date_status    (scheduled_date, status),
  UNIQUE KEY uq_shifts_replaces (replaces_shift_id),   -- at most one replacement per call-off
  CONSTRAINT fk_shifts_replaces  FOREIGN KEY (replaces_shift_id) REFERENCES shifts (shift_id),
  CONSTRAINT fk_shifts_client    FOREIGN KEY (client_id)    REFERENCES clients (client_id),
  CONSTRAINT fk_shifts_caregiver FOREIGN KEY (caregiver_id) REFERENCES caregivers (caregiver_id)
);

CREATE TABLE call_offs (
  call_off_id               VARCHAR(12) NOT NULL,
  shift_id                  VARCHAR(12) NOT NULL,
  caregiver_id              VARCHAR(10) NOT NULL,
  reason                    VARCHAR(40) NOT NULL,
  notice_hours_before_shift DECIMAL(6,2) NOT NULL,
  replacement_found_flag    TINYINT     NOT NULL,
  PRIMARY KEY (call_off_id),
  UNIQUE KEY uq_calloff_shift (shift_id),          -- one call-off per shift
  KEY ix_calloff_caregiver (caregiver_id),
  CONSTRAINT fk_calloff_shift     FOREIGN KEY (shift_id)     REFERENCES shifts (shift_id),
  CONSTRAINT fk_calloff_caregiver FOREIGN KEY (caregiver_id) REFERENCES caregivers (caregiver_id)
);

-- Every threshold the KPI queries use, in one row. Change a value here and rerun.
-- Items marked GUESS are not in the project spec.
CREATE TABLE kpi_settings (
  id                    TINYINT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
  period_start          DATE NOT NULL,             -- first scheduled date in the data
  period_end            DATE NOT NULL,             -- last scheduled date, used as "today"
  late_grace_minutes    INT NOT NULL DEFAULT 5,    -- GUESS: late means more than 5 minutes past start
  overtime_week_hours   INT NOT NULL DEFAULT 40,   -- GUESS: hours over 40 in a Mon-Sun week
  recent_days           INT NOT NULL DEFAULT 28,   -- "last 4 weeks"
  low_hours_share       DECIMAL(3,2) NOT NULL DEFAULT 0.50,  -- GUESS: under half of max_hours_week
  long_distance_miles   DECIMAL(4,1) NOT NULL DEFAULT 20.0,  -- from the spec's 20-mile rule
  recent_calloffs_min   INT NOT NULL DEFAULT 2,    -- GUESS: 2+ call-offs in the recent window
  short_tenure_days     INT NOT NULL DEFAULT 90,   -- from the spec's 30/60/90-day check-ins
  at_risk_min_reasons   INT NOT NULL DEFAULT 2     -- GUESS: 2+ reasons = at risk
);
