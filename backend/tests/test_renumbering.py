import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.domain import algorithm, renumbering
from src.domain.contract import Parameters
from src.domain.renumbering import RenumberingError
from src.domain.fixture import sample_rows


def event(previous, current, effective, event_id=None):
    return {
        "previous_identifier": previous,
        "current_identifier": current,
        "effective_at": effective,
        "recorded_at": effective,
        "id": event_id or f"{previous}-{current}",
    }


def test_chain_resolves_to_one_canonical_basin():
    # ql-basin-001 -> ql-basin-901 -> ql-basin-991, with the middle record late.
    events = [
        event("ql-basin-001", "ql-basin-901", 1),
        event("ql-basin-901", "ql-basin-991", 3),
        event("ql-basin-002", "ql-basin-902", 2),
    ]
    alias = renumbering.validate_events(events)
    assert alias["ql-basin-001"] == alias["ql-basin-901"] == alias["ql-basin-991"]
    assert alias["ql-basin-002"] == alias["ql-basin-902"]
    assert alias["ql-basin-991"] != alias["ql-basin-902"]


def test_late_event_threads_into_existing_chain():
    events = [
        event("ql-basin-901", "ql-basin-991", 3),
        event("ql-basin-001", "ql-basin-901", 1),  # arrives later but earlier effective time
    ]
    alias = renumbering.validate_events(events)
    assert alias["ql-basin-001"] == alias["ql-basin-991"]


def test_two_basins_merging_onto_one_plate_is_rejected():
    events = [
        event("ql-basin-001", "ql-basin-900", 1),
        event("ql-basin-002", "ql-basin-900", 2),
    ]
    with pytest.raises(RenumberingError):
        renumbering.validate_events(events)


def test_cycle_is_rejected():
    events = [
        event("A", "B", 1),
        event("B", "C", 2),
        event("C", "A", 3),
    ]
    with pytest.raises(RenumberingError):
        renumbering.validate_events(events)


def test_split_keeps_every_reading_of_a_basin_on_one_side():
    rows = sample_rows()
    # Two plates that the ledger says are the same physical basin.
    alias = renumbering.validate_events([event("ql-basin-001", "ql-basin-002", 1)])
    canonical = renumbering.canonical_identifiers(rows, alias)
    sides, holdout_basins = renumbering.split_membership(canonical)
    assert renumbering.cross_group_basins(canonical, sides) == []
    joined = {basin: side for basin, side in zip(canonical, sides)}
    assert joined[alias["ql-basin-001"]] in {"fit", "holdout"}
    # Both original plates inherit the same side.
    side_001 = sides[next(i for i, r in enumerate(rows) if r["id"] == "ql-basin-001")]
    side_002 = sides[next(i for i, r in enumerate(rows) if r["id"] == "ql-basin-002")]
    assert side_001 == side_002


def test_cross_group_detection_flags_legacy_row_level_split():
    # Simulate an old run whose stored sides split one canonical basin.
    rows = sample_rows()
    alias = renumbering.validate_events([event("ql-basin-001", "ql-basin-002", 1)])
    canonical = renumbering.canonical_identifiers(rows, alias)
    legacy_sides = ["holdout" if i % 5 == 0 else "fit" for i in range(len(rows))]
    mixed = renumbering.cross_group_basins(canonical, legacy_sides)
    assert alias["ql-basin-001"] in mixed


def test_algorithm_split_is_basin_grouped_and_emits_diagnostics():
    rows = sample_rows()
    alias = renumbering.validate_events([
        event("ql-basin-001", "ql-basin-002", 1),
        event("ql-basin-003", "ql-basin-903", 2),
    ])
    result = algorithm.evaluate(rows, Parameters(), alias)
    assert result["diagnostics"]["split_unit"] == "physical_basin"
    assert result["diagnostics"]["cross_group_basins"] == []
    sides = {}
    for record in result["records"]:
        sides.setdefault(record["canonical_basin_id"], set()).add(record["split_side"])
    assert all(len(seen) == 1 for seen in sides.values())
    assert result["diagnostics"]["holdout_basin_count"] >= 1


def test_algorithm_without_renumbering_still_succeeds():
    result = algorithm.evaluate(sample_rows(), Parameters())
    assert result["metrics"]["holdout_p90_profile_distance"] >= 0
    assert {"canonical_basin_id", "split_side"}.issubset(result["records"][0])
