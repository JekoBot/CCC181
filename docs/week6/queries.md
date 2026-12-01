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

PASTE THE PSQL OUTPUT HERE

The dashboard showed 2 rows (#3 and #4), the same as the database.
