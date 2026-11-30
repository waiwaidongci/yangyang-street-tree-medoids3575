from src.database import pool
from src.domain import renumbering
from src.enums import RunState, Verdict
from src.errors import Problem
from src.models import audit, datasets, holds, reviews, runs
from src.services.renumbering import current_alias_map


def read(run_id):
    with pool.connection() as conn:
        review = reviews.retrieve(conn, run_id)
    if review is None:
        raise Problem(404, "review_missing", "The run has no final review.")
    return review


def decide(run_id, actor_id, data):
    with pool.connection() as conn:
        run = runs.retrieve(conn, run_id, lock=True)
        if run is None:
            raise Problem(404, "run_missing", "Run was not found.")
        existing = reviews.retrieve(conn, run_id)
        if existing is not None:
            if existing["verdict"] == data.verdict and existing["note"] == data.note:
                return existing
            raise Problem(409, "review_finalized", "This run already has a final review.")
        if run["state"] != RunState.SUCCEEDED:
            raise Problem(409, "run_not_complete", "Review requires a successful run.")
        if data.verdict == Verdict.APPROVE and holds.active_for_run(conn, run_id) is not None:
            raise Problem(
                409, "dispatch_held",
                "This batch is under an active dispatch hold; approve its recalculation instead.",
            )
        if data.verdict == Verdict.APPROVE and not run["report"]["handoff"]["eligible"]:
            raise Problem(409, "gate_not_met", "The reported value did not meet the handoff rule.")

        if data.verdict == Verdict.APPROVE:
            if data.replaces_run_id is not None and holds.active_for_run(conn, data.replaces_run_id) is None:
                raise Problem(
                    404, "hold_missing",
                    "replaces_run_id must reference a batch with an active dispatch hold.",
                )
            # Concurrent renumbering wins: verify against the newest mapping at
            # decision time. A still-mixed recalculation must never be releasable.
            alias_map = current_alias_map(conn)
            dataset = datasets.retrieve(conn, run["dataset_id"])
            stored_sides = [record["split_side"] for record in run["report"]["artifact"]["records"]]
            _, mixed = renumbering.reconcile_stored_split(dataset["rows"], stored_sides, alias_map)
            if mixed:
                raise Problem(
                    409, "cross_group_basin",
                    "Basins still cross the fit/holdout split under the latest renumbering; recalculate before release.",
                )

        review = reviews.create(conn, run_id, actor_id, data)
        if data.verdict == Verdict.APPROVE and data.replaces_run_id is not None:
            resolved = holds.resolve_for_run(conn, data.replaces_run_id, run_id)
            if resolved:
                audit.record(conn, actor_id, "dispatch.hold_resolved", data.replaces_run_id, {
                    "recalculated_run_id": str(run_id),
                })
        audit.record(conn, actor_id, "review.finalized", run_id, {"verdict": data.verdict.value})
        return review
