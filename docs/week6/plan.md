# Week 6 plan: queries and API endpoints

This plan lists the questions UniformQ's database must answer and the API endpoints the Flutter app will use. Requirement IDs come from [requirements.md](../requirements.md).

## How the course template maps onto UniformQ

The activity is written for a general queue with users, services and `created_at`. UniformQ is different, so I adapted it:

| Template | UniformQ | Why |
| --- | --- | --- |
| services | items (PE shirt, PE pants) | Students line up to claim items, and the app already calls them items. The API uses `/api/v1/items`. |
| users with email | name and class section on the ticket | Student accounts are out of scope. The receipt from sizing already identifies the student at the counter. |
| `created_at` | `tickets.joined_at` | The column from Week 4. |
| join of tickets, users and services | join of `tickets`, `ticket_items` and `items` | Each ticket has one or two items with sizes in `ticket_items`. |
| position per service | one line for everyone | There is one counter and one physical line. Rey needs one queue order so nobody can cut in (persona). Counting per item would put a student with two items in two lines. |
| reuse a user by email | optional `device_id` from the app | The phone sends a device id, stored in `session_id`, so the Week 4 unique index still allows one active ticket per device (FR-10). |
| my setting's own resource | the item lines on a ticket (sizes) | Rey's biggest worry is giving the wrong size. Staff can fix a size at the counter. |

## 1a. Questions the database must answer

| # | Question | Who asks | Requirement | Query type |
| --- | --- | --- | --- | --- |
| Q1 | Who is waiting or called, in order, with their section, items and sizes? | Rey (staff) | FR-04 | JOIN of three tables (`tickets`, `ticket_items`, `items`) in one query |
| Q2 | What number am I in line, out of how many? | Ana (student) | FR-02 | Window functions `ROW_NUMBER()` and `COUNT()` over waiting tickets, ordered by `joined_at` then `id` |
| Q3 | For each of the last 7 days, how many students joined, were served, were no-shows and left, and what percent were served? | Rey | FR-13, FR-17 | Aggregate with `FILTER`, inside a CTE |
| Q4 | Today, how many tickets did each item get and what was the average wait before being called, including items with no tickets? | Rey | FR-17 | `LEFT JOIN` from `items` with `GROUP BY` |
| Q5 | Who has waited longer than today's average wait? | Rey | FR-12, FR-21 | Scalar subquery |
| Q6 | Which items and sizes do the waiting and called students need right now? | Rey | FR-18 | `GROUP BY` item and size (staff persona report) |
| Q7 | Who is the next waiting student, without two staff calling the same one? | Rey | FR-05, NFR-02 | `SELECT ... FOR UPDATE SKIP LOCKED` in a transaction |

Q6 is the report Rey wants. He works from receipts and must not hand out the wrong size, so seeing "PE shirt M: 4, PE pants L: 2" lets him pull stock before students reach the counter.

## 1b. API endpoints

All paths start with `/api/v1`. Paths are plural nouns, and the action is the HTTP method. Errors use one JSON format: `{"title": "...", "status": 404, "errors": {...}}`.

| Method and path | Purpose | Success | Errors | Requirement |
| --- | --- | --- | --- | --- |
| `GET /items` | List active items, sorted by name | 200 | none | FR-01, FR-19 |
| `GET /tickets?status=&item_id=&limit=&offset=` | List tickets by status (default `waiting`), optionally for one item, in queue order, with paging and a total | 200 | 400 (unknown status, bad limit or offset) | FR-04, FR-19 |
| `POST /tickets` | Join the queue with name, section, one or two items with sizes, and an optional `device_id` | 201 + `Location` | 400 (body is not JSON), 409 (device already has an active ticket), 422 (invalid fields) | FR-01, FR-03, FR-10, FR-19 |
| `GET /tickets/{id}` | One ticket with its items, status, position and line length | 200 | 404 | FR-02, FR-19 |
| `PATCH /tickets/{id}` | Change status: call, serve, no-show, leave, or send back to waiting | 200 | 404, 409 (transition not allowed), 422 (unknown status) | FR-05, FR-07, FR-11, FR-19 |
| `DELETE /tickets/{id}` | Delete a mistaken ticket | 204 | 404 | FR-14, FR-19 |
| `POST /items/{id}/call-next` | Call the next waiting student who ordered this item | 200 | 404 (no such item), 409 (no one waiting) | FR-05, NFR-02, FR-19 |
| `GET /tickets/{id}/items` | The item lines (item and size) on a ticket | 200 | 404 | FR-18, FR-19 |
| `PATCH /tickets/{id}/items/{position}` | Correct the size of item 1 or 2 | 200 | 404, 409 (ticket no longer active), 422 (invalid size) | FR-20, FR-19 |

### Allowed status changes

| From | To |
| --- | --- |
| waiting | called, left |
| called | served, no-show, waiting |

Anything else returns 409. Served, no-show and left are final.
