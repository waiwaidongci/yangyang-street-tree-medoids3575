from uuid import uuid4

from psycopg.types.json import Jsonb


def create_round(conn, run_id, capacity, plan_snapshot, mapping_version, checksum, actor_id):
    round_id = uuid4()
    conn.execute(
        """INSERT INTO patrol_rounds
        (id, run_id, capacity, plan_snapshot, mapping_version, dataset_sha256, created_by)
        VALUES (%s,%s,%s,%s,%s,%s,%s)""",
        (round_id, run_id, capacity, Jsonb(plan_snapshot), mapping_version, checksum, actor_id),
    )
    return retrieve_round(conn, round_id)


def retrieve_round(conn, round_id):
    return conn.execute("SELECT * FROM patrol_rounds WHERE id=%s", (round_id,)).fetchone()


def list_rounds(conn, run_id=None, limit=100):
    if run_id is None:
        return conn.execute(
            "SELECT * FROM patrol_rounds ORDER BY created_at DESC LIMIT %s", (limit,),
        ).fetchall()
    return conn.execute(
        "SELECT * FROM patrol_rounds WHERE run_id=%s ORDER BY created_at DESC LIMIT %s",
        (run_id, limit),
    ).fetchall()


def add_claim(conn, round_id, observation_id, item_snapshot, actor_id):
    claim_id = uuid4()
    conn.execute(
        """INSERT INTO patrol_claims
        (id, round_id, observation_id, item_snapshot, claimed_by)
        VALUES (%s,%s,%s,%s,%s)
        ON CONFLICT (round_id, observation_id) DO NOTHING RETURNING *""",
        (claim_id, round_id, observation_id, Jsonb(item_snapshot), actor_id),
    )
    return retrieve_claim(conn, round_id, observation_id)


def retrieve_claim(conn, round_id, observation_id):
    return conn.execute(
        "SELECT * FROM patrol_claims WHERE round_id=%s AND observation_id=%s",
        (round_id, observation_id),
    ).fetchone()


def list_claims(conn, round_id):
    return conn.execute(
        "SELECT * FROM patrol_claims WHERE round_id=%s ORDER BY claimed_at, id", (round_id,),
    ).fetchall()


def record_readback(conn, round_id, observation_id, payload):
    return conn.execute(
        """UPDATE patrol_claims SET status='read_back', read_back_at=now(), read_back=%s
        WHERE round_id=%s AND observation_id=%s RETURNING *""",
        (Jsonb(payload), round_id, observation_id),
    ).fetchone()
