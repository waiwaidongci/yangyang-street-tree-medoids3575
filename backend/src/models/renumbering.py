from uuid import uuid4


def insert(conn, previous, current, actor_id, note, effective_at=None):
    event_id = uuid4()
    conn.execute(
        """INSERT INTO renumbering_events
        (id, previous_identifier, current_identifier, effective_at, created_by, note)
        VALUES (%s,%s,%s,COALESCE(%s, now()),%s,%s)""",
        (event_id, previous, current, effective_at, actor_id, note),
    )
    return retrieve(conn, event_id)


def retrieve(conn, event_id):
    return conn.execute("SELECT * FROM renumbering_events WHERE id=%s", (event_id,)).fetchone()


def list_events(conn, limit=500):
    return conn.execute(
        "SELECT * FROM renumbering_events ORDER BY effective_at, id LIMIT %s", (limit,),
    ).fetchall()


def latest_version(conn):
    """Monotonic version of the current mapping; bumps whenever an event is added."""
    row = conn.execute("SELECT count(*) AS version FROM renumbering_events").fetchone()
    return int(row["version"])
