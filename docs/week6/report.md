# UniformQ: Week 6 report

## Title details

- **App name:** UniformQ
- **Setting:** Claiming PE uniforms at the MSU-IIT Langkit University Shop
- **Full name:** Jeric I. Balos
- **Student ID:** 2024-0322
- **Section:** BSC3
- **Date:** December 6, 2026
- **Pull request:** [#3 Week 6: queries, reports and REST API for UniformQ](https://github.com/JekoBot/CCC181/pull/3)

## Plan

My [plan](plan.md) lists seven questions the database must answer, who asks each one (Ana the student or Rey the staff member), the requirement it serves and the kind of query. It also lists the nine API endpoints with their success and error codes. The course template is written for a general queue with users and services, so the plan starts with how I adapted it: services are my items (PE shirt, PE pants), there are no user accounts, everyone is in one line because the shop has one counter, and my own API resource is the item lines on a ticket, so staff can correct a size. The full API is documented in [api.md](../api.md).

New requirements this week: FR-17 Reports page, FR-18 ★ sizes to prepare, FR-19 REST API, FR-20 ★ correct a size, FR-21 waiting-long flag and NFR-08 performance. FR-13 (students who left, per day) moved from Later to built. See [requirements.md](../requirements.md).

## Queries

All the SQL is in [queries.py](../../queries.py), written with `text()` and named parameters. The checks are in [queries.md](queries.md).

| Query | Kind | Requirement | Where it shows |
| --- | --- | --- | --- |
| Waiting list with items and sizes | JOIN of `tickets`, `ticket_items`, `items` | FR-04 | Staff dashboard |
| "You are number X of Y" | Window functions `ROW_NUMBER()` and `COUNT() OVER ()` in a CTE | FR-02 | My place, `status.json`, `GET /api/v1/tickets/{id}` |
| Last 7 days | `count(*) FILTER (...)` in a CTE | FR-13, FR-17 | Reports |
| Today by item | `LEFT JOIN` from `items` with `GROUP BY` | FR-17 | Reports |
| Waiting longer than average | Scalar subquery | FR-12, FR-21 | "Waiting long" badge on the dashboard |
| Sizes to prepare (Rey's report) | `GROUP BY` item and size | FR-18 | Reports |

**Join.** One query for the whole queue replaced the N+1 pattern: one dashboard load went from 10 queries to 3.

```sql
SELECT t.id, t.name, t.section, t.status, t.joined_at,
       ti.position, ti.size, i.name AS item_name
FROM tickets t
JOIN ticket_items ti ON ti.ticket_id = t.id
JOIN items i ON i.id = ti.item_id
WHERE t.status IN ('waiting', 'called')
ORDER BY t.joined_at, t.id, ti.position
```

**Window function.** `id` is the tiebreaker when two students join at the same moment.

```sql
WITH line AS (
    SELECT id,
           ROW_NUMBER() OVER (ORDER BY joined_at, id) AS position,
           COUNT(*) OVER () AS in_line
    FROM tickets
    WHERE status = 'waiting'
)
SELECT position, in_line FROM line WHERE id = :ticket_id
```

![My place showing the position in line](screenshots/my_place_position.png)

**Reports.** The daily summary counts four statuses in one pass with `FILTER`, and works out the served percent with `100.0` so it is not integer division. Today by item puts the date condition in `ON`, not `WHERE`, so PE Jacket still shows with 0 tickets. Sizes to prepare is the report Rey needs so he never hands out the wrong size.

```sql
SELECT i.name AS item_name, ti.size, count(*) AS students
FROM tickets t
JOIN ticket_items ti ON ti.ticket_id = t.id
JOIN items i ON i.id = ti.item_id
WHERE t.status IN ('waiting', 'called')
GROUP BY i.name, ti.size
ORDER BY i.name, array_position(ARRAY['XS', 'S', 'M', 'L', 'XL', '2XL'], ti.size::text)
```

![Reports page](screenshots/reports.png)

**Subquery.** Each waiting student is compared with today's average wait before being called:

```sql
now() - t.joined_at > (SELECT avg(called_at - joined_at)
                       FROM tickets
                       WHERE called_at IS NOT NULL AND joined_at >= :today_start)
```

![Dashboard with the Waiting long badge](screenshots/dashboard_waiting_long.png)

## Correctness

I reset the database, added PE Jacket, and made five tickets today: A and B served, C and D waiting, E left.

| Check | Expected | Actual | Match |
| --- | --- | --- | --- |
| Last 7 days, today: joined / served / no-show / left | 5 / 2 / 0 / 1 | 5 / 2 / 0 / 1 | ✓ |
| Last 7 days, today: served % | 40.0% | 40.0% | ✓ |
| Today by item: PE Jacket | 0 tickets, wait "-" | 0 tickets, wait "-" | ✓ |
| Today by item: PE pants | 3 tickets (B, C, E) | 3 tickets, 10.0 min | ✓ |
| Today by item: PE shirt | 3 tickets (A, B, D) | 3 tickets, 10.3 min | ✓ |
| Sizes to prepare | PE pants M: 1, PE shirt S: 1 | PE pants M: 1, PE shirt S: 1 | ✓ |
| Dashboard rows | 2 (C and D) | 2 | ✓ |
| Waiting long | C and D, once past the average | C at 05:59, D after it passed 10.3 minutes | ✓ |

Full details in [queries.md](queries.md).

## Concurrency

With two psql terminals, `SELECT ... FOR UPDATE` made the second terminal wait until the first ended its transaction, and both got ticket #3. With `FOR UPDATE SKIP LOCKED`, the second terminal got #4 straight away. `call_next` in `queries.py` uses `with_for_update(skip_locked=True)` and commits right away, so two staff pressing Call next never call the same student.

My own races: a student double-tapping Join is stopped by the partial UNIQUE index `one_active_ticket_per_session`, and a student pressing Leave while staff press Serve is stopped by `UPDATE ... WHERE status IN (...)`, which only one of them can win. Full test output in [concurrency.md](concurrency.md).

## Performance

I added 200,000 test tickets over 90 days in my development database and measured three queries with `EXPLAIN (ANALYZE, BUFFERS)`, before and after the migration `517e001e297c_add_ticket_indexes`.

| Query | Before | After | Change in the plan |
| --- | --- | --- | --- |
| Position in line | 0.334 ms | 0.311 ms | Index Scan + Incremental Sort → Index Only Scan on `ix_tickets_waiting (joined_at, id)` |
| Today by item | 221.041 ms | 118.005 ms | Seq Scan on tickets → Index Scan on `ix_tickets_joined_at` |
| Does an item have tickets? | 12.629 ms | 0.052 ms | Seq Scan on ticket_items → Index Only Scan on `ix_ticket_items_item_id` |

Then I reset the database and rebuilt it from the three migrations. Full plans in [performance.md](performance.md).

## API

The API is a blueprint in [api.py](../../api.py) under `/api/v1`. Every error uses one format, `{"title", "status", "errors"}`, and API paths return JSON for 400, 404, 405, 409, 422 and 500 while the HTML pages keep their normal error pages. The Join form and `POST /tickets` share the same rules in `validation.py`.

| Method and path | Success | Errors |
| --- | --- | --- |
| `GET /items` | 200 | 405 |
| `GET /tickets?status=&item_id=&limit=&offset=` | 200 | 400 |
| `POST /tickets` | 201 + `Location` | 400, 409, 422 |
| `GET /tickets/{id}` | 200 | 404 |
| `PATCH /tickets/{id}` | 200 | 400, 404, 409, 422 |
| `DELETE /tickets/{id}` | 204 | 404 |
| `POST /items/{id}/call-next` | 200 | 404, 409 |
| `GET /tickets/{id}/items` | 200 | 404 |
| `PATCH /tickets/{id}/items/{position}` | 200 | 400, 404, 409, 422 |

Success: creating a ticket returns 201 Created.

![POST /api/v1/tickets returns 201](screenshots/api_success_201.png)

Error: serving a ticket that was never called returns 409 (sent from the browser with `fetch`).

![PATCH /api/v1/tickets/{id} returns 409](screenshots/api_error_409.png)

## Tests

The Postman collection [uniformq.postman_collection.json](uniformq.postman_collection.json) has 25 requests with a success and a failure for every endpoint. The tests check status codes and body fields, and the requests pass the new ticket's id along in a collection variable: create, read, correct a size, call next, serve, delete, then 404. On a freshly reset database, all 55 tests passed ([test-output.txt](test-output.txt)).

![Collection Runner: 55 of 55 passed](screenshots/collection_runner.png)

## Reflection

I had not used Postman before, and one run failed with a 500 that turned out to be an old Flask server still running after I reset the database, not a bug in my code.

Before building the Flutter app, I would add a way for a phone to find its own active ticket again, for example `GET /api/v1/tickets?device_id=...`. Right now the app has to remember the ticket id itself, so if the student closes the app or clears its data, they lose their place in the line even though the ticket still exists.

## Declaration

I used Claude (Anthropic) as my main coding assistant this week. It helped explain the concepts when I asked. 
