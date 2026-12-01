"""SQL queries for UniformQ.

Each query uses text() with named parameters like :item_id instead of f-strings,
so what the user types is sent as data and cannot change the SQL.
"""
from sqlalchemy import text

from models import db


# Join of three tables: tickets, ticket_items and items.
# A ticket with two items comes back as two rows (position 1 and 2).
# CAST tells PostgreSQL that :item_id is a number even when it is empty (None).
WAITING_LIST_SQL = text("""
    SELECT t.id, t.name, t.section, t.status, t.joined_at,
           ti.position, ti.size, i.name AS item_name
    FROM tickets t
    JOIN ticket_items ti ON ti.ticket_id = t.id
    JOIN items i ON i.id = ti.item_id
    WHERE t.status IN ('waiting', 'called')
      AND (CAST(:item_id AS integer) IS NULL
           OR t.id IN (SELECT ticket_id FROM ticket_items WHERE item_id = :item_id))
    ORDER BY t.joined_at, t.id, ti.position
""")


def waiting_list(item_id=None):
    """Waiting and called tickets in queue order, one row per item."""
    return db.session.execute(WAITING_LIST_SQL, {"item_id": item_id}).mappings().all()


# How many waiting students ordered each item, in one query instead of one per item.
WAITING_COUNTS_SQL = text("""
    SELECT ti.item_id, count(*) AS waiting
    FROM tickets t
    JOIN ticket_items ti ON ti.ticket_id = t.id
    WHERE t.status = 'waiting'
    GROUP BY ti.item_id
""")


def waiting_counts():
    return db.session.execute(WAITING_COUNTS_SQL).mappings().all()
