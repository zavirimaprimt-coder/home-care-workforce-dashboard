#!/bin/bash
# 07_export_for_tableau.sh : write CSVs for Tableau Public, which does not list MySQL as a source.
# Run after 04_views.sql:   bash 07_export_for_tableau.sh OUTPUT_FOLDER -u root -p
# Everything after the folder is passed to mysql. With -p it asks for the password once per file.
# NULL becomes an empty cell. Assumes no commas or tabs inside values, which holds for this data.
set -euo pipefail
out="${1:?Give an output folder}"; shift
mkdir -p "$out"

export_csv() {   # file name, query, mysql options
  local file="$1" query="$2"; shift 2
  mysql "$@" --batch home_care -e "$query" |
    awk 'BEGIN { FS = "\t"; OFS = "," } { for (i = 1; i <= NF; i++) if ($i == "NULL") $i = ""; $1 = $1; print }' > "$out/$file"
  echo "$file: $(($(wc -l < "$out/$file") - 1)) rows"
}

# One row per shift. Fill rate = SUM(fill_flag) / SUM(visit_flag). Late = 1 - on_time_flag, completed shifts only.
export_csv tableau_shifts.csv "
  SELECT v.*, c.city, c.care_level, o.reason AS call_off_reason, o.notice_hours_before_shift,
         ROUND(TIMESTAMPDIFF(MINUTE, v.posted_at, v.filled_at) / 60, 2) AS hours_to_fill
  FROM v_shifts v JOIN clients c USING (client_id) LEFT JOIN call_offs o USING (shift_id)
  ORDER BY v.shift_id" "$@"

# One row per caregiver. The risk columns are blank for caregivers who left.
export_csv tableau_caregivers.csv "
  SELECT q.*, r.low_hours, r.long_distance, r.recent_call_offs, r.short_tenure,
         r.reason_count, r.at_risk_flag, REPLACE(r.reasons, ', ', ' + ') AS reasons
  FROM v_caregiver_kpis q LEFT JOIN v_at_risk r USING (caregiver_id)
  ORDER BY q.caregiver_id" "$@"

# One row per client, with authorized hours for the data period.
export_csv tableau_clients.csv "
  SELECT c.*, ROUND(c.authorized_hours_week * GREATEST(DATEDIFF(k.period_end,
           GREATEST(c.start_date, k.period_start)) + 1, 0) / 7, 2) AS authorized_hours_period
  FROM clients c CROSS JOIN kpi_settings k ORDER BY c.client_id" "$@"
