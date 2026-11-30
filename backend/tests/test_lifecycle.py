"""End-to-end domain lifecycle without a database: hold, recalculate, release."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.domain import algorithm, decision, renumbering
from src.domain.contract import Parameters
from src.domain.fixture import sample_rows


def event(previous, current, effective, event_id=None):
    return {
        "previous_identifier": previous,
        "current_identifier": current,
        "effective_at": effective,
        "recorded_at": effective,
        "id": event_id or f"{previous}-{current}",
    }


def _legacy_row_sides(n):
    # The pre-renumbering implementation split individual rows one-in-five.
    return ["holdout" if i % 5 == 0 else "fit" for i in range(n)]


def test_released_batch_held_then_recalculation_restores_release():
    rows = sample_rows()
    params = Parameters()

    # 1. A batch released before the renumbering used the legacy row-level split,
    #    which assigned individual readings rather than whole physical basins.
    first = algorithm.evaluate(rows, params, alias_map=None)
    assert decision.handoff(first)["eligible"] is True
    legacy_sides = _legacy_row_sides(len(rows))

    # 2. A late renumbering joins two plates that the old split put on different sides.
    alias = renumbering.validate_events([event("ql-basin-001", "ql-basin-008", 1)])
    canonical = renumbering.canonical_identifiers(rows, alias)
    mixed = renumbering.cross_group_basins(canonical, legacy_sides)
    assert "ql-basin-001" in mixed  # -> dispatch hold, no new rounds

    # 3. Recalculation under the latest mapping keeps the basin on one side and
    #    still passes the original, unchanged threshold.
    recalculated = algorithm.evaluate(rows, params, alias_map=alias)
    rec_sides = [r["split_side"] for r in recalculated["records"]]
    assert renumbering.cross_group_basins(canonical, rec_sides) == []
    assert decision.handoff(recalculated)["eligible"] is True
    assert decision.RULE["threshold"] == 0.50  # original gate, not a relaxed one
    assert recalculated["diagnostics"]["cross_group_basins"] == []


def test_concurrent_renumbering_that_still_mixes_blocks_release():
    rows = sample_rows()
    params = Parameters()
    # Recalculation is clean under the mapping known at calculation time.
    old_alias = renumbering.validate_events([event("ql-basin-001", "ql-basin-002", 1)])
    recalculated = algorithm.evaluate(rows, params, alias_map=old_alias)
    stored_sides = [r["split_side"] for r in recalculated["records"]]
    stored_side_by_id = {r["id"]: r["split_side"] for r in recalculated["records"]}

    # A newer event arrives before review, linking two plates the stored split put
    # on opposite sides. Under the newest mapping the stored split still mixes a
    # basin, so acceptance (and therefore dispatch) must be refused.
    cross_pair = next(
        (a, b) for a in (row["id"] for row in rows) for b in (row["id"] for row in rows)
        if stored_side_by_id[a] != stored_side_by_id[b]
    )
    newest_events = [event("ql-basin-001", "ql-basin-002", 1), event(*cross_pair, 2)]
    newest_alias = renumbering.validate_events(newest_events)
    canonical = renumbering.canonical_identifiers(rows, newest_alias)
    assert renumbering.cross_group_basins(canonical, stored_sides) != []

    # Re-running under the newest mapping yields a clean, releasable split instead.
    clean = algorithm.evaluate(rows, params, alias_map=newest_alias)
    clean_sides = [r["split_side"] for r in clean["records"]]
    assert renumbering.cross_group_basins(canonical, clean_sides) == []
    assert decision.handoff(clean)["eligible"] is True


def test_unaffected_released_batch_keeps_dispatching():
    rows = sample_rows()
    params = Parameters()
    released = algorithm.evaluate(rows, params, alias_map=None)
    sides = [r["split_side"] for r in released["records"]]
    # Renumbering two plates that already share a side does not create a hold.
    alias = renumbering.validate_events([event("ql-basin-001", "ql-basin-002", 1)])
    canonical = renumbering.canonical_identifiers(rows, alias)
    assert renumbering.cross_group_basins(canonical, sides) == []
