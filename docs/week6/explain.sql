-- EXPLAIN ANALYZE for the Week 6 performance check.
-- Run it with (PowerShell, from the project folder):
--   Get-Content docs\week6\explain.sql | docker exec -i uniformq-db psql -U uniformq -d uniformq

-- Values to use in the queries below, saved as psql variables with \gset
SELECT max(id) AS last_waiting FROM tickets WHERE status = 'waiting' \gset
SELECT id AS jacket FROM items WHERE name ILIKE 'PE jacket' \gset

\echo '=== 1. Position in line (window function, queries.queue_position) ==='
EXPLAIN (ANALYZE, BUFFERS)
WITH line AS (
    SELECT id,
           ROW_NUMBER() OVER (ORDER BY joined_at, id) AS position,
           COUNT(*) OVER () AS in_line
    FROM tickets
    WHERE status = 'waiting'
)
SELECT position, in_line FROM line WHERE id = :last_waiting;

\echo '=== 2. Today by item (report, queries.today_by_item) ==='
EXPLAIN (ANALYZE, BUFFERS)
SELECT i.name,
       count(t.id) AS tickets,
       round(extract(epoch FROM avg(t.called_at - t.joined_at)) / 60, 1) AS avg_wait_minutes
FROM items i
LEFT JOIN ticket_items ti ON ti.item_id = i.id
LEFT JOIN tickets t ON t.id = ti.ticket_id
     AND t.joined_at >= date_trunc('day', now() AT TIME ZONE 'Asia/Manila') AT TIME ZONE 'Asia/Manila'
GROUP BY i.id, i.name
ORDER BY i.name;

\echo '=== 3. Does an item have tickets? (Manage items, before deleting an item) ==='
EXPLAIN (ANALYZE, BUFFERS)
SELECT count(*) FROM ticket_items WHERE item_id = :jacket;
