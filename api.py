"""UniformQ JSON REST API, version 1. Every path starts with /api/v1.

The Flutter app will use these endpoints. They return JSON only, never HTML,
and every error has the same shape: {"title": ..., "status": ..., "errors": {...}}
"""
from flask import Blueprint, current_app, request
from sqlalchemy import func
from sqlalchemy.orm import selectinload
from werkzeug.exceptions import HTTPException

import queries
from models import Item, Ticket, TicketItem, db

api = Blueprint("api", __name__, url_prefix="/api/v1")

STATUSES = ["waiting", "called", "served", "no-show", "left"]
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


def ticket_json(t, position=None, in_line=None):
    return {
        "id": t.id,  # the queue number
        "name": t.name,
        "section": t.section,
        "status": t.status,
        "joined_at": iso(t.joined_at),
        "called_at": iso(t.called_at),
        "items": [{"position": ti.position, "item_id": ti.item_id,
                   "item_name": ti.item.name, "size": ti.size} for ti in t.items],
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
