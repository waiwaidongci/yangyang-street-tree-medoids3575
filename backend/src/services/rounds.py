"""Patrol round dispatch, claim-time snapshots and readback validation.

New rounds cannot be created while a released batch is under an active dispatch
hold. Rounds already claimed keep working: each claim freezes the plan item and
the renumbering mapping version at claim time, and readbacks are checked against
that frozen basis rather than any later plate change.
"""
from src.database import pool
from src.domain import handoff
from src.enums import Verdict
from src.errors import Problem
from src.models import holds, reviews, rounds as rounds_model, runs
from src.models.renumbering import latest_version


def create_round(run_id, capacity, actor_id):
    with pool.connection() as conn:
        run = runs.retrieve(conn, run_id)
        if run is None:
            raise Problem(404, "run_missing", "Run was not found.")
        review = reviews.retrieve(conn, run_id)
        if review is None or review["verdict"] != Verdict.APPROVE:
            raise Problem(409, "release_not_approved", "Rounds require reviewer approval.")
        if holds.active_for_run(conn, run_id) is not None:
            raise Problem(
                409, "dispatch_held",
                "New patrol rounds are paused until the recalculated batch is approved under the latest renumbering.",
            )
        plan = handoff.plan(run["report"]["artifact"]["records"], capacity)
        mapping_version = latest_version(conn)
        round_row = rounds_model.create_round(
            conn, run_id, capacity, plan, mapping_version, run["report"]["dataset_sha256"], actor_id,
        )
    return {**plan, "round_id": round_row["id"], "mapping_version": round_row["mapping_version"]}


def list_rounds(run_id):
    with pool.connection() as conn:
        return rounds_model.list_rounds(conn, run_id)


def claim(round_id, observation_id, actor_id):
    with pool.connection() as conn:
        round_row = rounds_model.retrieve_round(conn, round_id)
        if round_row is None:
            raise Problem(404, "round_missing", "Patrol round was not found.")
        items = {item["id"]: item for item in round_row["plan_snapshot"]["items"]}
        if observation_id not in items:
            raise Problem(404, "stop_not_in_round", "That basin is not part of this round.")
        # Claiming is idempotent: a repeat claim returns the existing frozen basis.
        claim_row = rounds_model.add_claim(conn, round_id, observation_id, items[observation_id], actor_id)
        if claim_row is None:
            claim_row = rounds_model.retrieve_claim(conn, round_id, observation_id)
        # A hold raised after the round was created never invalidates an existing
        # claim: the snapshot remains the crew's working basis.
        return {
            "claim_id": claim_row["id"],
            "round_id": round_id,
            "observation_id": observation_id,
            "frozen_basis": items[observation_id],
            "mapping_version_at_claim": round_row["mapping_version"],
            "status": claim_row["status"],
        }


def readback(round_id, observation_id, payload, actor_id):
    with pool.connection() as conn:
        claim_row = rounds_model.retrieve_claim(conn, round_id, observation_id)
        if claim_row is None:
            raise Problem(404, "claim_missing", "Claim the stop before recording a readback.")
        round_row = rounds_model.retrieve_round(conn, round_id)
        # Validate against the frozen claim basis, not the current mapping: a plate
        # change after the claim does not invalidate the crew's working record.
        basis = claim_row["item_snapshot"]
        if payload.reference_basin_id != basis["reference_basin_id"]:
            raise Problem(
                422, "readback_basis_mismatch",
                "Readback reference must match the reference basin frozen when the stop was claimed.",
            )
        saved = rounds_model.record_readback(conn, round_id, observation_id, payload.model_dump())
        return {
            "claim_id": saved["id"],
            "round_id": round_id,
            "observation_id": observation_id,
            "status": saved["status"],
            "validated_against_mapping_version": round_row["mapping_version"],
        }


def claims(round_id):
    with pool.connection() as conn:
        if rounds_model.retrieve_round(conn, round_id) is None:
            raise Problem(404, "round_missing", "Patrol round was not found.")
        return rounds_model.list_claims(conn, round_id)


def holds_for_run(run_id):
    with pool.connection() as conn:
        if runs.retrieve(conn, run_id) is None:
            raise Problem(404, "run_missing", "Run was not found.")
        return holds.list_for_run(conn, run_id)
