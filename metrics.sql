-- Moments metrics. Run with: sqlite3 moments.db < metrics.sql
-- No query here reads message text: none is stored.
--
-- "Delivered" is inferred, because the bot can't read DMs (no im:history):
-- a check-in whose send time has passed and that wasn't cancelled or paused first
-- (status 'scheduled' = delivered but never tapped, 'answered' = delivered and tapped).
-- Deleting a moment deletes its check-ins, so deleted moments drop out of 1 and 2.
-- Moments and events are purged after 90 days, so every metric covers roughly the last 90 days.
-- In 3, "first moment" therefore means the first one still on record.


-- 1. Engagement: % of delivered check-ins that got any button tap
SELECT
    COUNT(*) AS delivered,
    SUM(status = 'answered') AS tapped,
    ROUND(100.0 * SUM(status = 'answered') / NULLIF(COUNT(*), 0), 1) AS pct_tapped
FROM checkins
WHERE status IN ('scheduled', 'answered')
  AND post_at <= CAST(strftime('%s', 'now') AS INTEGER);


-- 2. Push-back: % of answered check-ins that were "Not now" or "Stop", with pauses counted separately
SELECT
    COUNT(*) AS answered,
    SUM(answer IN ('not_now', 'stop')) AS not_now_or_stop,
    ROUND(100.0 * SUM(answer IN ('not_now', 'stop')) / NULLIF(COUNT(*), 0), 1) AS pct_not_now_or_stop,
    (SELECT COUNT(*) FROM events WHERE name = 'paused') AS manual_pauses,
    (SELECT COUNT(*) FROM events WHERE name = 'auto_paused') AS auto_pauses
FROM checkins
WHERE status = 'answered';


-- 3. Return: % of users who added a second moment within 7 days of their first.
-- Only users whose first moment was at least 7 days ago count, so new users don't drag it down.
WITH firsts AS (
    SELECT user_id, MIN(ts) AS first_ts FROM events WHERE name = 'moment_added' GROUP BY user_id
)
SELECT
    COUNT(*) AS eligible_users,
    SUM(EXISTS (
        SELECT 1 FROM events e
        WHERE e.user_id = f.user_id AND e.name = 'moment_added'
          AND e.ts > f.first_ts AND e.ts <= f.first_ts + 7 * 86400
    )) AS returned,
    ROUND(100.0 * SUM(EXISTS (
        SELECT 1 FROM events e
        WHERE e.user_id = f.user_id AND e.name = 'moment_added'
          AND e.ts > f.first_ts AND e.ts <= f.first_ts + 7 * 86400
    )) / NULLIF(COUNT(*), 0), 1) AS pct_returned
FROM firsts f
WHERE f.first_ts <= CAST(strftime('%s', 'now') AS INTEGER) - 7 * 86400;
