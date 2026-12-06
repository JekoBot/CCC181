# Week 6 concurrency: a safe "Call next"

On a busy claiming day, two staff members at two tables can press **Call next** at the same moment. Without a lock, both read the same first waiting student and both call them, while the next student is skipped. This breaks NFR-02 and FR-05.

## The two-terminal test

I opened two terminals, each running:

```
docker exec -it uniformq-db psql -U uniformq -d uniformq
```

Two students were waiting: #3 (C) and #4 (D).

### 1. `FOR UPDATE`: the second terminal waits

| Step | Terminal 1 | Terminal 2 |
| --- | --- | --- |
| 1 | `BEGIN;` | |
| 2 | `SELECT id, name FROM tickets WHERE status = 'waiting' ORDER BY joined_at, id LIMIT 1 FOR UPDATE;` returns #3 | |
| 3 | | `BEGIN;` |
| 4 | | same `SELECT ... FOR UPDATE;` **hangs**, waiting for the lock |
| 5 | `ROLLBACK;` | the query finishes and returns #3 |
| 6 | | `ROLLBACK;` |

Terminal 1 output:

```
uniformq=# BEGIN;
BEGIN
uniformq=*# SELECT id, name FROM tickets WHERE status = 'waiting' ORDER BY joined_at, id LIMIT 1 FOR UPDATE;
 id | name 
----+------
  3 | C
(1 row)

uniformq=*#     ROLLBACK;
ROLLBACK

```

Terminal 2 output:

```
uniformq=# BEGIN;
BEGIN
uniformq=*# SELECT id, name FROM tickets WHERE status = 'waiting' ORDER BY joined_at, id LIMIT 1 FOR UPDATE;
 id | name 
----+------
  3 | C
(1 row)

uniformq=*#     ROLLBACK;
ROLLBACK
uniformq=# 

```

Terminal 2's SELECT did not return anything until I typed `ROLLBACK;` in Terminal 1, and then it returned #3.

The lock stops two people from changing the same row at once, but the second staff member is stuck until the first one finishes.

### 2. `FOR UPDATE SKIP LOCKED`: the second terminal gets the next student

| Step | Terminal 1 | Terminal 2 |
| --- | --- | --- |
| 1 | `BEGIN;` | |
| 2 | `SELECT id, name FROM tickets WHERE status = 'waiting' ORDER BY joined_at, id LIMIT 1 FOR UPDATE SKIP LOCKED;` returns #3 | |
| 3 | | `BEGIN;` |
| 4 | | same `SELECT ... SKIP LOCKED;` returns **#4 at once** |
| 5 | `ROLLBACK;` | `ROLLBACK;` |

Terminal 1 output:

```
uniformq=# BEGIN;
BEGIN
uniformq=*# SELECT id, name FROM tickets WHERE status = 'waiting' ORDER BY joined_at, id LIMIT 1 FOR UPDATE SKIP LOCKED;
 id | name 
----+------
  3 | C
(1 row)

uniformq=*# ROLLBACK;
ROLLBACK

```

Terminal 2 output:

```
uniformq=*# BEGIN;
WARNING:  there is already a transaction in progress
BEGIN
uniformq=*# SELECT id, name FROM tickets WHERE status = 'waiting' ORDER BY joined_at, id LIMIT 1 FOR UPDATE SKIP LOCKED;
 id | name 
----+------
  4 | D
(1 row)

uniformq=*# ROLLBACK;
ROLLBACK

```

The warning in Terminal 2 only means I had already typed `BEGIN;` once in that terminal, so a transaction was already open. It does not change the result.

With `SKIP LOCKED` nobody waits and nobody is called twice: each staff member gets a different student.

## In the app

`call_next(item_id)` in [queries.py](../../queries.py) does the same thing with SQLAlchemy:

```python
stmt = (db.select(Ticket).where(Ticket.status == "waiting")
        .order_by(Ticket.joined_at, Ticket.id).limit(1)
        .with_for_update(skip_locked=True))
```

It sets `status = 'called'` and `called_at = now()`, then commits straight away so the lock is held for as short a time as possible. The **Call next** button calls anyone. When no filter is picked, there is also one **Call next for (item)** button per item, which sends the item id in a hidden `service_id` field.

![Call next buttons per item](screenshots/call_next_buttons.png)

## My own races

| Race in UniformQ | What could go wrong | What prevents it |
| --- | --- | --- |
| A student taps **Get your Queue Number** twice quickly on slow mobile data | Two tickets for one student, holding two places in line | **UNIQUE constraint**: the partial unique index `one_active_ticket_per_session` (Week 4) allows only one waiting or called ticket per browser. The second insert fails and the app sends the student back to their first ticket. |
| A student presses **Leave queue** at the same moment Rey presses **Serve** | The ticket ends up "left" after the uniform was handed over, or "served" after the student left | **Row lock**: `change_status` runs `UPDATE ... WHERE id = :id AND status IN (expected)`. The UPDATE locks the row, so the second update waits, then sees the status has already changed, updates nothing, and the app shows a message instead. |
