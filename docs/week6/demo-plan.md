# Week 6 demo plan

Initial presentation of UniformQ: the web app and the API, 7 minutes. Rehearse with a timer at least twice.

## Before I present (failure plan)

- [ ] Start Docker Desktop, then `docker compose up -d`, `flask --app app db upgrade`, `flask --app app seed`, `flask --app app run --debug`, at least 10 minutes early.
- [ ] Stop any other Flask server, so only one is using port 5000.
- [ ] Join the queue three times (three private windows), one with two items, so the dashboard and Reports are not empty.
- [ ] Open the tabs I need, in order: Join on a phone-width window (browser dev tools, device toolbar), My place, `/staff`, `/staff/reports`, Postman with the "UniformQ API" collection, the ERD (`docs/week4/ERD.png`), `queries.py`.
- [ ] A psql terminal ready: `docker exec -it uniformq-db psql -U uniformq -d uniformq`.
- [ ] Before running the Postman collection, reset the database (`docker compose down -v`, then the setup steps again), because request 16 expects its own ticket to be the only one waiting for a PE shirt. Or run it once at home and show the saved run.
- [ ] If something breaks live: show the screenshots in `docs/week6/screenshots/` and the saved Collection Runner result, and explain what it would show.

## The 7 minutes

| Time | Part | What I show and say |
| --- | --- | --- |
| 0:00 to 1:00 | Problem | The Langkit University Shop has no queue for claiming PE uniforms, so students like Ana stand in the sun for over an hour, and staff like Rey cannot tell who came first. UniformQ gives each student a queue number on their phone. MVP: join, see your place, staff call and serve in order, nothing lost on restart. |
| 1:00 to 3:00 | User flow (phone width) | Join with name, section and two items. My place: "You are number 2 of 2". Switch to `/staff`: the waiting list in order, Call next, Serve. Back on My place it changes to "You're next!" within 10 seconds without refreshing. |
| 3:00 to 4:00 | Data | The ERD: `tickets`, `ticket_items`, `items`. One row in psql: `SELECT * FROM tickets LIMIT 1;`. The Reports page: Sizes to prepare (Rey's report), Today by item with PE Jacket at 0, Last 7 days. |
| 4:00 to 6:00 | API | In Postman, run the collection: 25 requests, 55 tests passing. Then send one request that fails on purpose: `PATCH /api/v1/tickets/{id}` with `{"status": "served"}` on a waiting ticket gives **409** "Cannot change a waiting ticket to served". |
| 6:00 to 7:00 | Code | `queue_position` in `queries.py`: the CTE numbers waiting tickets with `ROW_NUMBER() OVER (ORDER BY joined_at, id)` and counts them with `COUNT(*) OVER ()`, then picks out my ticket. |

## Practice answers

**Data design and delete behaviour.** A ticket has one or two items with their own sizes, so the items are rows in `ticket_items` instead of a list in one column (first normal form). Leaving the queue is a soft delete: the status becomes `left` and the row stays, so the reports can count students who left (FR-13). Deleting a mistaken ticket is a hard delete, and `ON DELETE CASCADE` removes its item rows. Items use `ON DELETE RESTRICT`, so an item with tickets cannot be deleted; staff switch it off instead.

**Walk through the join and the indexes.** The dashboard joins `tickets` to `ticket_items` to `items` in one query. A ticket with two items comes back as two rows, and the loop adds item 2 to the row item 1 started. Before, one page load ran 10 queries (N+1); now it runs 3. For indexes: the reports find today's tickets with `ix_tickets_joined_at` instead of reading all 200,000 tickets, the waiting line uses the partial index `ix_tickets_waiting` on `(joined_at, id)`, and `ix_ticket_items_item_id` covers the foreign key, which PostgreSQL does not index by itself. EXPLAIN ANALYZE showed the Seq Scans turn into Index Scans (`performance.md`).

**Concurrency.** If two staff press Call next at the same moment, both could read the same first student. `call_next` uses `SELECT ... FOR UPDATE SKIP LOCKED`: the first locks the row, the second skips it and gets the next student. I showed this with two psql terminals. My own races: a double tap on Join is stopped by the partial UNIQUE index, one active ticket per browser; Leave and Serve at the same time are stopped by `UPDATE ... WHERE status = ...`, which only one can win.

**Status codes, and PATCH vs PUT.** 201 with a `Location` header when a ticket is created, 204 with no body after a delete, 404 for a missing ticket, 422 when the JSON is fine but a field is wrong, 400 when the body is not JSON at all, 409 when the request clashes with the ticket's current state. I use PATCH because the client sends only the field that changes (the status, or a size). PUT would mean sending the whole ticket to replace it.

**Validation when the form is bypassed.** The Join form and `POST /api/v1/tickets` both call `validate_ticket` in `validation.py`, so the API accepts nothing the form would refuse. The browser's `required` attributes are only for convenience. Behind that, the database CHECK constraints still refuse a blank name, an unknown status or size, and a third item.

**Issue, branch and PR.** Show the GitHub issue "Week 6: queries, reports and REST API", the branch `feature/week6-api` with one commit per part, and the pull request that closes the issue.

## For December 16

Add 2 to 3 minutes for the Flutter app (joining and watching My place on a real phone through this API), and show the fixes from the December 2 feedback.
