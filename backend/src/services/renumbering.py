"""Register plate changes and reconcile already released batches against them."""
from src.database import pool
from src.domain import renumbering
from src.domain.renumbering import RenumberingError
from src.enums import Verdict
from src.errors import Problem
from src.models import audit, datasets, holds, renumbering as events_model
from src.models.renumbering import insert


def current_alias_map(conn):
    """Canonical mapping built from the whole ledger, applied in event order."""
    events = events_model.list_events(conn)
    try:
        return renumbering.validate_events([dict(event) for event in events])
    except RenumberingError as error:
        raise Problem(409, "renumbering_inconsistent", str(error)) from None


def register(data, actor_id):
    with pool.connection() as conn:
        try:
            # Validate the ledger *as it would look after* inserting this record.
            trial = events_model.list_events(conn) + [{
                "previous_identifier": data.previous_identifier,
                "current_identifier": data.current_identifier,
                "effective_at": data.effective_at,
                "recorded_at": data.effective_at,
                "id": "pending",
            }]
            renumbering.validate_events(trial)
        except RenumberingError as error:
            raise Problem(422, "renumbering_invalid", str(error)) from None

        event = insert(
            conn, data.previous_identifier, data.current_identifier, actor_id, data.note, data.effective_at,
        )
        alias_map = current_alias_map(conn)
        affected = _reconcile_released(conn, alias_map, event["id"])
        audit.record(conn, actor_id, "renumbering.registered", event["id"], {
            "previous_identifier": data.previous_identifier,
            "current_identifier": data.current_identifier,
            "held_runs": [str(item) for item in affected],
        })
    return {"event": event, "held_run_ids": affected}


def _reconcile_released(conn, alias_map, event_id):
    """Re-check every approved run under the latest mapping; hold mixed batches."""
    approved = conn.execute(
        """SELECT r.* FROM runs r JOIN reviews v ON v.run_id = r.id
        WHERE v.verdict = %s AND r.state = 'succeeded'""",
        (Verdict.APPROVE.value,),
    ).fetchall()
    held = []
    for run in approved:
        dataset = datasets.retrieve(conn, run["dataset_id"])
        stored_sides = [record["split_side"] for record in run["report"]["artifact"]["records"]]
        _, mixed = renumbering.reconcile_stored_split(dataset["rows"], stored_sides, alias_map)
        if mixed and holds.active_for_run(conn, run["id"]) is None:
            holds.raise_hold(conn, run["id"], event_id, mixed)
            audit.record(conn, None, "dispatch.hold_raised", run["id"], {
                "renumbering_event_id": str(event_id), "mixed_basins": mixed,
            })
            held.append(run["id"])
    return held


def list_mapping(limit):
    with pool.connection() as conn:
        return events_model.list_events(conn, limit)
