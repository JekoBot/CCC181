# Week 6 queries

The SQL for each query is in [queries.py](../../queries.py). This file records how I checked each one.

## Q1. Staff dashboard: join of three tables (FR-04)

```sql
SELECT t.id, t.name, t.section, t.status, t.joined_at,
       ti.position, ti.size, i.name AS item_name
FROM tickets t
JOIN ticket_items ti ON ti.ticket_id = t.id
JOIN items i ON i.id = ti.item_id
WHERE t.status IN ('waiting', 'called')
  AND (CAST(:item_id AS integer) IS NULL
       OR t.id IN (SELECT ticket_id FROM ticket_items WHERE item_id = :item_id))
ORDER BY t.joined_at, t.id, ti.position
```

A ticket with two items comes back as two rows, so the route adds item 2 to the row that item 1 started. `t.id` after `t.joined_at` keeps the order stable if two students join at the same moment.

### Query count for one dashboard load

I turned on `SQLALCHEMY_ECHO=1` and opened `/staff` once with 2 tickets waiting (#3 with one item, #4 with two items) and 3 items in the database.

| | Queries | Why |
| --- | --- | --- |
| Before | 10 | 1 for the tickets, then 1 per ticket for its items (2), 1 per item name (3), 1 for the item list and 1 waiting count per item (3). This is the N+1 problem: every new student adds more queries. |
| After | 3 | 1 join for the whole queue, 1 for the item list (filter dropdown), 1 `GROUP BY` for the waiting counts. The count stays at 3 no matter how many students are waiting. |

The per-item counts now come from one query:

```sql
SELECT ti.item_id, count(*) AS waiting
FROM tickets t
JOIN ticket_items ti ON ti.ticket_id = t.id
WHERE t.status = 'waiting'
GROUP BY ti.item_id
```

### Row-count check

```
docker exec -it uniformq-db psql -U uniformq -d uniformq -c "SELECT count(*) FROM tickets WHERE status IN ('waiting','called');"
```

count 
-------
     2
(1 row)

The dashboard showed 2 rows (#3 and #4), the same as the database.

## Q2. Position in line: window functions (FR-02)

```sql
WITH line AS (
    SELECT id,
           ROW_NUMBER() OVER (ORDER BY joined_at, id) AS position,
           COUNT(*) OVER () AS in_line
    FROM tickets
    WHERE status = 'waiting'
)
SELECT position, in_line
FROM line
WHERE id = :ticket_id
```

`ROW_NUMBER()` numbers the waiting tickets in join order and `COUNT(*) OVER ()` puts the total on every row. Only waiting tickets are in the CTE, so called, served, no-show and left tickets are not counted. `id` is the tiebreaker if two students join at the same moment.

I did not partition by item. The shop has one counter and one physical line, and a student with two items would otherwise be counted in two lines. This replaces the Week 4 `people_ahead` helper. My place shows "You are number X of Y", or "You're next!" at position 1, and `/queue/<id>/status.json` returns `position` and `in_line`.

**Test:** I opened two browser windows, joined in both, and kept the second one on My place. It showed "You are number 2 of 2". When staff called the first student, the second window changed to "You're next!" within 10 seconds without a refresh.

## Q3. Last 7 days: FILTER inside a CTE (FR-13, FR-17)

```sql
WITH daily AS (
    SELECT (joined_at AT TIME ZONE 'Asia/Manila')::date AS day,
           count(*) AS joined,
           count(*) FILTER (WHERE status = 'served') AS served,
           count(*) FILTER (WHERE status = 'no-show') AS no_show,
           count(*) FILTER (WHERE status = 'left') AS left_queue
    FROM tickets
    WHERE joined_at >= :since
    GROUP BY day
)
SELECT day, joined, served, no_show, left_queue,
       round(100.0 * served / NULLIF(joined, 0), 1) AS served_percent
FROM daily
ORDER BY day DESC
```

Days are grouped by Philippine date, not UTC, so a student who joins at 7 AM is counted on the right day. `:since` is midnight six days ago in Philippine time, worked out in Python. `100.0` avoids integer division (2 / 5 would be 0), and `NULLIF` avoids dividing by zero.

## Q4. Today by item: LEFT JOIN with GROUP BY (FR-17)

```sql
SELECT i.name,
       count(t.id) AS tickets,
       round(extract(epoch FROM avg(t.called_at - t.joined_at)) / 60, 1) AS avg_wait_minutes
FROM items i
LEFT JOIN ticket_items ti ON ti.item_id = i.id
LEFT JOIN tickets t ON t.id = ti.ticket_id AND t.joined_at >= :today_start
GROUP BY i.id, i.name
ORDER BY i.name
```

The query starts from `items`, so every item gets a row. The "today" condition is in `ON`: in `WHERE` it would throw away the items with no tickets today. `count(t.id)` gives 0 for those items, where `count(*)` would give 1. The average only uses tickets that were called, and the page shows "-" when there is none.

## Q5. Waited longer than average: scalar subquery (FR-12, FR-21)

Added as a column of the dashboard query (Q1):

```sql
(t.status = 'waiting'
 AND now() - t.joined_at > (SELECT avg(called_at - joined_at)
                            FROM tickets
                            WHERE called_at IS NOT NULL
                              AND joined_at >= :today_start)) AS waiting_long
```

The subquery returns one value, today's average wait before being called. A waiting student who has waited longer than that gets a "Waiting long" badge on the dashboard. If nobody has been called today, the average is NULL and nobody is flagged.

## Q6. Sizes to prepare: Rey's report (FR-18)

```sql
SELECT i.name AS item_name, ti.size, count(*) AS students
FROM tickets t
JOIN ticket_items ti ON ti.ticket_id = t.id
JOIN items i ON i.id = ti.item_id
WHERE t.status IN ('waiting', 'called')
GROUP BY i.name, ti.size
ORDER BY i.name, array_position(ARRAY['XS', 'S', 'M', 'L', 'XL', '2XL'], ti.size::text)
```

Rey must not hand out the wrong size (persona), so this tells him how many of each item and size the students in line need. `array_position` sorts sizes from XS to 2XL instead of alphabetically.

## Checking the reports by hand

I reset the database, added an item "PE Jacket" that nobody ordered, and made five tickets today, each in a new private window:

| Ticket | Items | What happened |
| --- | --- | --- |
| A | PE shirt M | called, served |
| B | PE shirt L, PE pants L | called, served |
| C | PE pants M | still waiting |
| D | PE shirt S | still waiting |
| E | PE pants XL | left the queue |

| Check | Expected | Actual | Match |
| --- | --- | --- | --- |
| Last 7 days, today: joined | 5 | 5 | ✓ |
| Last 7 days, today: served | 2 | 2 | ✓ |
| Last 7 days, today: no-show | 0 | 0 | ✓ |
| Last 7 days, today: left | 1 | 1 | ✓ |
| Last 7 days, today: served % | 40.0% | 40.0% | ✓ |
| Today by item: PE Jacket | 0 tickets, wait "-" | 0 tickets, wait "-" | ✓ |
| Today by item: PE pants | 3 tickets (B, C, E) | 3 tickets, average wait 10.0 min (only B was called) | ✓ |
| Today by item: PE shirt | 3 tickets (A, B, D) | 3 tickets, average wait 10.3 min (A and B) | ✓ |
| Sizes to prepare | PE pants M: 1, PE shirt S: 1 | PE pants M: 1, PE shirt S: 1 | ✓ |
| Dashboard rows | 2 (C and D) | 2 (#3 C and #4 D) | ✓ |
| Waiting long | C and D, once they have waited longer than A and B's average wait | At 05:59, C (joined 05:48) had the badge. D (joined 05:49) had waited about 10 minutes, just under the 10.3 minute average, so it did not have it yet. | ✓ |

![Dashboard with the Waiting long badge](screenshots/dashboard_waiting_long.png)

![Reports page after the five test tickets](screenshots/reports.png)
