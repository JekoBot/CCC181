"""SQL queries for UniformQ.

Each query uses text() with named parameters like :item_id instead of f-strings,
so what the user types is sent as data and cannot change the SQL.
"""
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, text, update

from models import Ticket, TicketItem, db

PH_TIME = timezone(timedelta(hours=8))


def change_status(ticket_id, expected, new_status):
    """Update a ticket only if it still has an expected status. True if it changed.

    The WHERE on status means two people changing the same ticket at once cannot
    both win: the second UPDATE finds the status already changed and updates 0 rows.
    """
    values = {"status": new_status}
    if new_status == "called":
        values["called_at"] = func.now()
    result = db.session.execute(
        update(Ticket).where(Ticket.id == ticket_id, Ticket.status.in_(expected)).values(**values))
    db.session.commit()
    return result.rowcount == 1


def start_of_today():
    """Midnight today in Philippine time. Reports count tickets that joined after this."""
    return datetime.now(PH_TIME).replace(hour=0, minute=0, second=0, microsecond=0)


# Join of three tables: tickets, ticket_items and items.
# A ticket with two items comes back as two rows (position 1 and 2).
# CAST tells PostgreSQL that :item_id is a number even when it is empty (None).
WAITING_LIST_SQL = text("""
    SELECT t.id, t.name, t.section, t.status, t.joined_at,
           ti.position, ti.size, i.name AS item_name,
           -- Subquery: is this student waiting longer than today's average wait?
           -- If nobody has been called today the average is NULL, so this is not true.
           (t.status = 'waiting'
            AND now() - t.joined_at > (SELECT avg(called_at - joined_at)
                                       FROM tickets
                                       WHERE called_at IS NOT NULL
                                         AND joined_at >= :today_start)) AS waiting_long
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
    params = {"item_id": item_id, "today_start": start_of_today()}
    return db.session.execute(WAITING_LIST_SQL, params).mappings().all()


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


# Position in line for one ticket, using window functions.
# The CTE numbers every waiting ticket in join order (ROW_NUMBER) and counts
# how many are waiting (COUNT ... OVER ()), then we pick out this ticket's row.
# id breaks the tie if two students joined at the same moment.
# Everyone is in one line, because the shop has one counter for all items.
QUEUE_POSITION_SQL = text("""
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
""")


def queue_position(ticket_id):
    """Returns (position, in_line), or (None, None) if the ticket is not waiting."""
    row = db.session.execute(QUEUE_POSITION_SQL, {"ticket_id": ticket_id}).mappings().first()
    if row is None:
        return None, None
    return row["position"], row["in_line"]


# Report: one row per day for the last 7 days (Philippine dates).
# FILTER counts only the rows that match, so one pass gives all four counts.
# The CTE does the counting first, then the outer query works out the percent.
# 100.0 (not 100) avoids integer division, and NULLIF avoids dividing by zero.
DAILY_SUMMARY_SQL = text("""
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
""")


def daily_summary():
    since = start_of_today() - timedelta(days=6)  # today and the 6 days before it
    return db.session.execute(DAILY_SUMMARY_SQL, {"since": since}).mappings().all()


# Report: today's tickets for every item, including items with no tickets today.
# LEFT JOIN starts from items, so every item gets a row.
# The "today" condition is in ON, not WHERE: in WHERE it would remove the items
# that have no tickets today. count(t.id) counts only real tickets, so those items get 0.
TODAY_BY_ITEM_SQL = text("""
    SELECT i.name,
           count(t.id) AS tickets,
           round(extract(epoch FROM avg(t.called_at - t.joined_at)) / 60, 1) AS avg_wait_minutes
    FROM items i
    LEFT JOIN ticket_items ti ON ti.item_id = i.id
    LEFT JOIN tickets t ON t.id = ti.ticket_id AND t.joined_at >= :today_start
    GROUP BY i.id, i.name
    ORDER BY i.name
""")


def today_by_item():
    return db.session.execute(TODAY_BY_ITEM_SQL, {"today_start": start_of_today()}).mappings().all()


# Rey's report: which items and sizes the waiting and called students need,
# so he can get the stock ready before they reach the counter.
# array_position sorts sizes as XS, S, M, L, XL, 2XL instead of alphabetically.
SIZES_TO_PREPARE_SQL = text("""
    SELECT i.name AS item_name, ti.size, count(*) AS students
    FROM tickets t
    JOIN ticket_items ti ON ti.ticket_id = t.id
    JOIN items i ON i.id = ti.item_id
    WHERE t.status IN ('waiting', 'called')
    GROUP BY i.name, ti.size
    ORDER BY i.name, array_position(ARRAY['XS', 'S', 'M', 'L', 'XL', '2XL'], ti.size::text)
""")


def sizes_to_prepare():
    return db.session.execute(SIZES_TO_PREPARE_SQL).mappings().all()


def call_next(item_id=None):
    """Call the next waiting student, safely even if two staff press Call next at once.

    FOR UPDATE locks the ticket row until we commit, so nobody else can call it.
    SKIP LOCKED makes a second staff member skip a row that is already locked and
    take the next student instead of waiting or calling the same one.
    Returns the called ticket, or None if no one is waiting.
    """
    stmt = (db.select(Ticket).where(Ticket.status == "waiting")
            .order_by(Ticket.joined_at, Ticket.id).limit(1)
            .with_for_update(skip_locked=True))
    if item_id:
        stmt = stmt.where(Ticket.items.any(TicketItem.item_id == item_id))
    ticket = db.session.scalar(stmt)
    if ticket is None:
        db.session.rollback()  # ends the transaction
        return None
    ticket.status = "called"
    ticket.called_at = func.now()
    db.session.commit()  # saves the change and releases the lock right away
    return ticket
