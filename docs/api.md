# UniformQ API

The UniformQ API lets other programs, such as the UniformQ Flutter app, use the queue through JSON instead of HTML pages. It is in [api.py](../api.py).

- **Base URL (development):** `http://127.0.0.1:5000/api/v1`
- **Format:** requests and responses are JSON. Send `Content-Type: application/json` with every body.
- **Times:** ISO 8601 in UTC, for example `2026-12-02T23:15:04.161266+00:00` (7:15 AM in Manila).
- **Keys:** snake_case. A ticket's `id` is its queue number.
- **Login:** none yet. Staff login comes in Week 11 (FR-15).

## Endpoints

| Method and path | Purpose | Success | Errors | Requirement |
| --- | --- | --- | --- | --- |
| `GET /items` | List active items | 200 | 405 | FR-01, FR-19 |
| `GET /tickets` | List tickets by status, in queue order, with paging | 200 | 400 | FR-04, FR-19 |
| `POST /tickets` | Join the queue | 201 | 400, 409, 422 | FR-01, FR-03, FR-10, FR-19 |
| `GET /tickets/{id}` | One ticket with its position in line | 200 | 404 | FR-02, FR-19 |
| `PATCH /tickets/{id}` | Change a ticket's status | 200 | 400, 404, 409, 422 | FR-05, FR-07, FR-11, FR-19 |
| `DELETE /tickets/{id}` | Delete a mistaken ticket | 204 | 404 | FR-14, FR-19 |
| `POST /items/{id}/call-next` | Call the next waiting student who ordered this item | 200 | 404, 409 | FR-05, NFR-02, FR-19 |
| `GET /tickets/{id}/items` | The items and sizes on a ticket | 200 | 404 | FR-18, FR-19 |
| `PATCH /tickets/{id}/items/{position}` | Correct the size of item 1 or 2 | 200 | 400, 404, 409, 422 | FR-20, FR-19 |

## Errors

Every error has the same shape. `errors` is only there when specific fields are wrong.

```json
{
  "errors": {
    "name": "Enter your name (up to 80 characters).",
    "size1": "Choose a size."
  },
  "status": 422,
  "title": "Invalid ticket"
}
```

| Code | Meaning in UniformQ |
| --- | --- |
| 400 | The request itself is broken: the body is not a JSON object, or a query parameter is wrong |
| 404 | No ticket or item with that id, or no such path |
| 405 | That method is not allowed on this path, for example `PUT /items` |
| 409 | The request is valid but clashes with the current state: the device already has a ticket, a status change is not allowed, or no one is waiting |
| 422 | The JSON is readable but a field is invalid |
| 500 | Something went wrong on the server. The real error is logged, not sent |

Pages outside `/api/` still show the normal HTML error pages.

## Ticket object

```json
{
  "called_at": null,
  "id": 1,
  "in_line": 1,
  "items": [
    {"item_id": 1, "item_name": "PE shirt", "position": 1, "size": "M"}
  ],
  "joined_at": "2026-12-02T23:15:04.161266+00:00",
  "name": "Ana Ramos",
  "position": 1,
  "section": "BSCS 1A",
  "status": "waiting"
}
```

`status` is one of `waiting`, `called`, `served`, `no-show`, `left`. `position` and `in_line` come from the window function in `queries.queue_position`. They are only filled in for a single waiting ticket, otherwise `null`. The browser `session_id` is never sent.

---

## GET /items

Lists the items students can choose now (active only), sorted by name.

**Parameters:** none.

**200 OK**

```json
{
  "data": [
    {"active": true, "id": 2, "name": "PE pants"},
    {"active": true, "id": 1, "name": "PE shirt"}
  ]
}
```

**405 Method Not Allowed** (`PUT /items`)

```json
{"status": 405, "title": "Method Not Allowed"}
```

## GET /tickets

Lists tickets with one status, oldest first (`joined_at`, then `id`), so pages never overlap or skip.

**Query parameters**

| Name | Default | Rules |
| --- | --- | --- |
| `status` | `waiting` | One of the five statuses |
| `item_id` | none | Only tickets that include this item |
| `limit` | 20 | 1 to 100 |
| `offset` | 0 | 0 or more |

**200 OK** (`GET /tickets?status=waiting&limit=20&offset=0`)

```json
{
  "data": [
    {
      "called_at": null,
      "id": 1,
      "in_line": null,
      "items": [{"item_id": 1, "item_name": "PE shirt", "position": 1, "size": "M"}],
      "joined_at": "2026-12-02T23:15:04.161266+00:00",
      "name": "Ana Ramos",
      "position": null,
      "section": "BSCS 1A",
      "status": "waiting"
    }
  ],
  "limit": 20,
  "offset": 0,
  "total": 1
}
```

`total` is the number of matching tickets on all pages.

**400 Bad Request** (`GET /tickets?status=banana&limit=500`)

```json
{
  "errors": {
    "limit": "Must be from 1 to 100.",
    "status": "Must be one of: waiting, called, served, no-show, left."
  },
  "status": 400,
  "title": "Invalid query parameters"
}
```

## POST /tickets

Joins the queue. Uses the same rules as the Join form (`validation.py`).

**Body**

| Field | Required | Rules |
| --- | --- | --- |
| `name` | yes | 1 to 80 characters |
| `section` | yes | 1 to 30 characters |
| `item1` | yes | id of an active item (a number) |
| `size1` | yes | `XS`, `S`, `M`, `L`, `XL` or `2XL` |
| `item2` | no | id of a different active item |
| `size2` | with `item2` | as `size1` |
| `device_id` | no | up to 64 characters. One active ticket per device |

```json
{"name": "Ana Ramos", "section": "BSCS 1A", "item1": 1, "size1": "M", "device_id": "ana-phone"}
```

**201 Created**, with header `Location: /api/v1/tickets/1` and the new ticket in the body (see [Ticket object](#ticket-object)).

**400 Bad Request** (body is not JSON)

```json
{"status": 400, "title": "Request body must be a JSON object"}
```

**422 Unprocessable Entity** (see [Errors](#errors) for the example).

**409 Conflict** (the same `device_id` already has a waiting or called ticket)

```json
{"status": 409, "title": "This device already has an active ticket"}
```

## GET /tickets/{id}

One ticket, with `position` ("you are number X") and `in_line` ("of Y") when it is waiting.

**200 OK**: the [Ticket object](#ticket-object).

**404 Not Found** (`GET /tickets/999999`)

```json
{"status": 404, "title": "Not Found"}
```

## PATCH /tickets/{id}

Changes the status. Used to call, serve, mark no-show, leave, or put a called student back to waiting.

**Body:** `{"status": "called"}`

**Allowed changes**

| From | To |
| --- | --- |
| waiting | called, left |
| called | served, no-show, waiting |
| served, no-show, left | nothing (final) |

Calling sets `called_at`. The change uses `UPDATE ... WHERE status = <old status>`, so if two people change the same ticket at once, only one wins and the other gets a 409.

**200 OK**: the updated ticket.

**409 Conflict** (`{"status": "served"}` on a waiting ticket)

```json
{"status": 409, "title": "Cannot change a waiting ticket to served"}
```

**422 Unprocessable Entity** (`{"status": "banana"}`)

```json
{
  "errors": {"status": "Must be one of: waiting, called, served, no-show, left."},
  "status": 422,
  "title": "Invalid status"
}
```

**404 Not Found**: no ticket with that id.

## DELETE /tickets/{id}

Deletes a mistaken ticket and its item lines for good (FR-14). Students who leave use `PATCH` with `left` instead, so they still count in the reports.

**204 No Content**: empty body.

**404 Not Found**: no ticket with that id, including one already deleted.

## POST /items/{id}/call-next

Calls the oldest waiting student whose ticket includes this item. Uses `SELECT ... FOR UPDATE SKIP LOCKED`, the same as the dashboard's Call next, so two staff never call the same student ([concurrency.md](week6/concurrency.md)).

**Body:** none.

**200 OK**: the called ticket, with `"status": "called"` and `called_at` set.

**409 Conflict**

```json
{"status": 409, "title": "No one is waiting for PE shirt"}
```

**404 Not Found**: no item with that id.

## GET /tickets/{id}/items

The items and sizes on one ticket. This is UniformQ's own resource: what Rey hands over at the counter.

**200 OK**

```json
{
  "data": [
    {"item_id": 1, "item_name": "PE shirt", "position": 1, "size": "M"},
    {"item_id": 2, "item_name": "PE pants", "position": 2, "size": "L"}
  ]
}
```

**404 Not Found**: no ticket with that id.

## PATCH /tickets/{id}/items/{position}

Corrects the size of item 1 or item 2, for example when a student picked the wrong size and staff fix it at the counter (FR-20).

**Body:** `{"size": "XL"}`

**200 OK**

```json
{"item_id": 1, "item_name": "PE shirt", "position": 1, "size": "XL"}
```

**422 Unprocessable Entity** (`{"size": "XXL"}`)

```json
{
  "errors": {"size": "Must be one of: XS, S, M, L, XL, 2XL."},
  "status": 422,
  "title": "Invalid size"
}
```

**409 Conflict** (the ticket is served, no-show or left)

```json
{"status": 409, "title": "Cannot change the size on a served ticket"}
```

**404 Not Found**: no ticket with that id, or no item at that position.

## Testing

The Postman collection [uniformq.postman_collection.json](week6/uniformq.postman_collection.json) has a success and a failure request for every endpoint, with tests on the status code and the body. Run it with the Collection Runner on a freshly reset and seeded database.
