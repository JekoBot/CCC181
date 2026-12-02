"""UniformQ JSON REST API, version 1. Every path starts with /api/v1.

The Flutter app will use these endpoints. They return JSON only, never HTML,
and every error has the same shape: {"title": ..., "status": ..., "errors": {...}}
"""
import secrets

from flask import Blueprint, abort, current_app, request, url_for
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from werkzeug.exceptions import HTTPException

import queries
from models import Item, Ticket, TicketItem, db
from validation import SIZES, validate_ticket

api = Blueprint("api", __name__, url_prefix="/api/v1")

STATUSES = ["waiting", "called", "served", "no-show", "left"]

# Which status changes are allowed. Served, no-show and left are final.
# called -> waiting lets staff put a student back if they called the wrong one.
TRANSITIONS = {
    "waiting": ["called", "left"],
    "called": ["served", "no-show", "waiting"],
    "served": [],
    "no-show": [],
    "left": [],
}
DEFAULT_LIMIT = 20
MAX_LIMIT = 100


# ---------- Errors ----------

def error_response(status, title, errors=None):
    """The one error format for the whole API."""
    body = {"title": title, "status": status}
    if errors:
        body["errors"] = errors  # field name -> what is wrong with it
    return body, status


def is_api_request():
    return request.path.startswith("/api/")


# app_errorhandler runs for the whole app, not just this blueprint. That is needed
# because a wrong URL like /api/v1/nothing never reaches the blueprint at all.
# Pages outside /api/ get the normal HTML error page, as before.
@api.app_errorhandler(HTTPException)
def handle_http_error(e):
    if not is_api_request():
        return e
    return error_response(e.code, e.name)  # e.g. 404 "Not Found", 405 "Method Not Allowed"


@api.app_errorhandler(500)
def handle_server_error(e):
    # Log the real error for us, undo the half-finished database work,
    # and give the client a short message without the details.
    current_app.logger.exception("Unexpected error")
    db.session.rollback()
    if not is_api_request():
        return e
    return error_response(500, "Internal Server Error")


# ---------- Serializers: turn a model into a plain dict ----------
# Only the fields a client needs. session_id stays private.

def item_json(item):
    return {"id": item.id, "name": item.name, "active": item.active}


def iso(value):
    """ISO 8601 time like 2026-12-03T04:41:00+00:00, or None."""
    return value.isoformat() if value else None


def item_line_json(ti):
    """One item on a ticket, with its size."""
    return {"position": ti.position, "item_id": ti.item_id,
            "item_name": ti.item.name, "size": ti.size}


def ticket_json(t, position=None, in_line=None):
    return {
        "id": t.id,  # the queue number
        "name": t.name,
        "section": t.section,
        "status": t.status,
        "joined_at": iso(t.joined_at),
        "called_at": iso(t.called_at),
        "items": [item_line_json(ti) for ti in t.items],
        "position": position,  # only for a single waiting ticket
        "in_line": in_line,
    }


# ---------- Read endpoints ----------

@api.get("/items")
def list_items():
    stmt = db.select(Item).filter_by(active=True).order_by(Item.name)
    return {"data": [item_json(i) for i in db.session.scalars(stmt).all()]}


def read_int(name, default):
    """A whole number from the query string. Returns (value, error message)."""
    raw = request.args.get(name)
    if raw is None or raw == "":
        return default, None
    if not raw.isdigit():
        return None, "Must be a whole number."
    return int(raw), None


@api.get("/tickets")
def list_tickets():
    status = request.args.get("status", "waiting")
    item_id, item_error = read_int("item_id", None)
    limit, limit_error = read_int("limit", DEFAULT_LIMIT)
    offset, offset_error = read_int("offset", 0)

    errors = {}
    if status not in STATUSES:
        errors["status"] = "Must be one of: " + ", ".join(STATUSES) + "."
    if item_error:
        errors["item_id"] = item_error
    if limit_error:
        errors["limit"] = limit_error
    elif not 1 <= limit <= MAX_LIMIT:
        errors["limit"] = f"Must be from 1 to {MAX_LIMIT}."
    if offset_error:
        errors["offset"] = offset_error
    if errors:
        return error_response(400, "Invalid query parameters", errors)

    stmt = db.select(Ticket).where(Ticket.status == status)
    if item_id is not None:
        stmt = stmt.where(Ticket.items.any(TicketItem.item_id == item_id))

    total = db.session.scalar(db.select(func.count()).select_from(stmt.subquery()))

    # Queue order, with id as the tiebreaker so every page is stable.
    # selectinload gets all the items in one extra query instead of one per ticket.
    stmt = (stmt.order_by(Ticket.joined_at, Ticket.id).limit(limit).offset(offset)
            .options(selectinload(Ticket.items).selectinload(TicketItem.item)))
    tickets = db.session.scalars(stmt).all()

    return {"data": [ticket_json(t) for t in tickets],
            "total": total, "limit": limit, "offset": offset}


@api.get("/tickets/<int:ticket_id>")
def get_ticket(ticket_id):
    t = db.get_or_404(Ticket, ticket_id)  # a missing ticket becomes a JSON 404 above
    position, in_line = queries.queue_position(t.id)
    return ticket_json(t, position, in_line)


# ---------- Write endpoints ----------

def read_json():
    """The request body as a dict, or None if it is missing or not a JSON object."""
    data = request.get_json(silent=True)  # silent: return None instead of raising
    if not isinstance(data, dict):
        return None
    return data


def text_field(data, name):
    value = data.get(name)
    return value.strip() if isinstance(value, str) else ""


def int_field(data, name):
    value = data.get(name)
    # bool is a kind of int in Python, so true/false are refused separately
    return value if isinstance(value, int) and not isinstance(value, bool) else None


@api.post("/tickets")
def create_ticket():
    data = read_json()
    if data is None:
        return error_response(400, "Request body must be a JSON object")

    name = text_field(data, "name")
    section = text_field(data, "section")
    item1 = int_field(data, "item1")
    size1 = text_field(data, "size1")
    item2 = int_field(data, "item2")
    size2 = text_field(data, "size2")
    device_id = text_field(data, "device_id")
    valid_items = {i.id for i in db.session.scalars(db.select(Item).filter_by(active=True))}

    errors = validate_ticket(name, section, item1, size1, item2, size2, valid_items)
    if len(device_id) > 64:
        errors["device_id"] = "Must be up to 64 characters."
    if errors:
        return error_response(422, "Invalid ticket", errors)

    # The phone sends its own device_id, so the Week 4 unique index allows one
    # active ticket per phone, the same way the session cookie does for a browser.
    session_id = device_id or "api-" + secrets.token_urlsafe(16)
    ticket = Ticket(name=name, section=section, session_id=session_id)
    ticket.items.append(TicketItem(item_id=item1, size=size1, position=1))
    if item2 is not None:
        ticket.items.append(TicketItem(item_id=item2, size=size2, position=2))
    db.session.add(ticket)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return error_response(409, "This device already has an active ticket")

    position, in_line = queries.queue_position(ticket.id)
    location = url_for("api.get_ticket", ticket_id=ticket.id)
    return ticket_json(ticket, position, in_line), 201, {"Location": location}


@api.patch("/tickets/<int:ticket_id>")
def update_ticket(ticket_id):
    data = read_json()
    if data is None:
        return error_response(400, "Request body must be a JSON object")
    t = db.get_or_404(Ticket, ticket_id)

    new_status = data.get("status")
    if new_status not in STATUSES:
        return error_response(422, "Invalid status",
                              {"status": "Must be one of: " + ", ".join(STATUSES) + "."})

    old_status = t.status
    if new_status not in TRANSITIONS[old_status]:
        return error_response(409, f"Cannot change a {old_status} ticket to {new_status}")

    # Only changes the row if it still has old_status, in case someone else changed it first
    if not queries.change_status(t.id, (old_status,), new_status):
        return error_response(409, "This ticket was just changed by someone else")

    position, in_line = queries.queue_position(t.id)
    return ticket_json(t, position, in_line)  # t reloads its new values after the commit


@api.delete("/tickets/<int:ticket_id>")
def delete_ticket(ticket_id):
    t = db.get_or_404(Ticket, ticket_id)
    db.session.delete(t)  # its item lines go too (ON DELETE CASCADE)
    db.session.commit()
    return "", 204  # 204 No Content: done, nothing to send back


@api.post("/items/<int:item_id>/call-next")
def call_next_for_item(item_id):
    item = db.get_or_404(Item, item_id)
    t = queries.call_next(item.id)  # the same locked call next as the dashboard
    if t is None:
        return error_response(409, f"No one is waiting for {item.name}")
    return ticket_json(t)


# ---------- UniformQ's own resource: the item lines on a ticket ----------
# Staff can fix a size at the counter if the student picked the wrong one.

@api.get("/tickets/<int:ticket_id>/items")
def list_ticket_items(ticket_id):
    t = db.get_or_404(Ticket, ticket_id)
    return {"data": [item_line_json(ti) for ti in t.items]}


@api.patch("/tickets/<int:ticket_id>/items/<int:position>")
def update_ticket_item(ticket_id, position):
    data = read_json()
    if data is None:
        return error_response(400, "Request body must be a JSON object")
    t = db.get_or_404(Ticket, ticket_id)

    line = None
    for ti in t.items:
        if ti.position == position:
            line = ti
    if line is None:
        abort(404)  # this ticket has no item at that position

    size = data.get("size")
    if size not in SIZES:
        return error_response(422, "Invalid size",
                              {"size": "Must be one of: " + ", ".join(SIZES) + "."})
    if t.status not in ("waiting", "called"):
        return error_response(409, f"Cannot change the size on a {t.status} ticket")

    line.size = size
    db.session.commit()
    return item_line_json(line)
