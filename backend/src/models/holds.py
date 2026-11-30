from uuid import uuid4

from psycopg.types.json import Jsonb


def raise_hold(conn, run_id, event_id, mixed_basins):
    """Create an active hold; idempotent while one is already active."""
    hold_id = uuid4()
    return conn.execute(
        """INSERT INTO dispatch_holds (id, run_id, renumbering_event_id, reason, mixed_basins)
        VALUES (%s,%s,%s,'cross_group_basin',%s)
        ON CONFLICT (run_id) WHERE status = 'active' DO NOTHING
        RETURNING *""",
        (hold_id, run_id, event_id, Jsonb(mixed_basins)),
    ).fetchone()


def active_for_run(conn, run_id, lock=False):
    suffix = " FOR UPDATE" if lock else ""
    return conn.execute(
        f"SELECT * FROM dispatch_holds WHERE run_id=%s AND status='active'{suffix}", (run_id,),
    ).fetchone()


def resolve_for_run(conn, run_id, resolved_by_run_id):
    return conn.execute(
        """UPDATE dispatch_holds SET status='resolved', resolved_at=now(), resolved_by_run_id=%s
        WHERE run_id=%s AND status='active' RETURNING id""",
        (resolved_by_run_id, run_id),
    ).fetchall()


def list_for_run(conn, run_id):
    return conn.execute(
        "SELECT * FROM dispatch_holds WHERE run_id=%s ORDER BY created_at DESC", (run_id,),
    ).fetchall()
