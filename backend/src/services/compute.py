import json
import logging

from src.database import pool
from src.domain import algorithm, decision, renumbering
from src.domain.contract import Parameters
from src.domain.renumbering import RenumberingError
from src.models import audit, datasets, runs
from src.models.renumbering import latest_version, list_events


logger = logging.getLogger(__name__)


def process_one():
    with pool.connection() as conn:
        job = runs.claim(conn)
        if job is None:
            return False
        dataset = datasets.retrieve(conn, job["dataset_id"])
        try:
            alias_map = renumbering.validate_events(
                [dict(event) for event in list_events(conn)]
            )
        except RenumberingError as error:
            alias_map = None
            mapping_error = str(error)
        else:
            mapping_error = None
        mapping_version = latest_version(conn)
    report = None
    failure = None
    try:
        parameters = Parameters.model_validate(job["parameters"])
        if mapping_error:
            raise ValueError(f"Renumbering ledger is inconsistent: {mapping_error}")
        result = algorithm.evaluate(dataset["rows"], parameters, alias_map)
        records = result["records"]
        if not records or any(set(record) != set(records[0]) for record in records):
            raise ValueError("Calculation returned inconsistent output rows.")
        report = {
            "dataset_sha256": dataset["checksum"],
            "observations": dataset["row_count"],
            "mapping_version": mapping_version,
            "metrics": result["metrics"],
            "diagnostics": result["diagnostics"],
            "handoff": decision.handoff(result),
            "artifact": {"columns": list(records[0]), "records": records},
        }
        json.dumps(report, allow_nan=False)
    except ValueError as error:
        failure = str(error)[:300]
        report = None
    except Exception:
        logger.exception("Run %s failed", job["id"])
        failure = "Calculation failed. Review the runtime log and submit a new run."
        report = None
    with pool.connection() as conn:
        saved = runs.finish(conn, job["id"], job["claim_token"], report, failure)
        if saved:
            audit.record(conn, job["created_by"], "run.failed" if failure else "run.succeeded", job["id"], {"attempt": job["attempts"]})
    return True
