"""Group observed street basins around actual reference stops."""
import numpy as np
from scipy.spatial.distance import cdist
from sklearn.preprocessing import RobustScaler

from src.domain import renumbering
from src.domain.numeric import matrix, number


READINGS = ("initial_water_mm", "water_10min_mm", "water_30min_mm", "grate_cover_pct")
RADIUS_FIELDS = ("initial_water_mm", "grate_cover_pct", "drained_10min_fraction", "drained_30min_fraction")
REFERENCE_LIMIT = 220
SPLIT_SEED = 14603


def build_medoids(distances, count):
    """Build greedily, then exchange one reference point at a time."""
    medoids = [int(distances.sum(axis=0).argmin())]
    nearest = distances[:, medoids[0]]
    while len(medoids) < count:
        trial_costs = np.minimum(nearest[:, None], distances).sum(axis=0)
        trial_costs[medoids] = np.inf
        best = int(trial_costs.argmin())
        medoids.append(best)
        nearest = np.minimum(nearest, distances[:, best])

    swaps = 0
    for _ in range(40):
        best_cost = float(distances[:, medoids].min(axis=1).sum()) - 1e-8
        replacement = None
        for position in range(count):
            unchanged = [index for i, index in enumerate(medoids) if i != position]
            nearest_unchanged = distances[:, unchanged].min(axis=1)
            trial_costs = np.minimum(nearest_unchanged[:, None], distances).sum(axis=0)
            trial_costs[medoids] = np.inf
            candidate = int(trial_costs.argmin())
            if trial_costs[candidate] < best_cost:
                best_cost = float(trial_costs[candidate])
                replacement = position, candidate
        if replacement is None:
            break
        position, candidate = replacement
        medoids[position] = candidate
        swaps += 1
    return medoids, swaps


def _basin_split(rows, alias_map):
    """Group rows by physical basin, then assign whole basins to fit/holdout."""
    canonical_ids = renumbering.canonical_identifiers(rows, alias_map or {})
    basins = renumbering.basin_groups(canonical_ids)
    # A fixed seed keeps the partition reproducible while the unit of splitting is
    # the physical basin rather than the individual reading.
    shuffled = np.random.default_rng(SPLIT_SEED).permutation(np.array(sorted(basins)))
    holdout_basins = set(shuffled[::5].tolist())
    sides = ["holdout" if basin in holdout_basins else "fit" for basin in canonical_ids]
    return canonical_ids, sides, holdout_basins


def evaluate(rows, params, alias_map=None):
    readings = matrix(rows, READINGS)
    initial, after_ten, after_thirty, cover = readings.T
    if np.any(after_thirty > after_ten) or np.any(after_ten > initial):
        raise ValueError("Water depth increased during an observation; check rain-free readings and measurement order.")
    positive = initial > 0
    drained_ten = np.divide(initial - after_ten, initial, out=np.ones_like(initial), where=positive)
    drained_thirty = np.divide(initial - after_thirty, initial, out=np.ones_like(initial), where=positive)
    features = np.column_stack((initial, cover, drained_ten, drained_thirty))

    canonical_ids, sides, holdout_basins = _basin_split(rows, alias_map)
    # Contract: every reading of one physical basin must stay on one side.
    mixed = renumbering.cross_group_basins(canonical_ids, sides)
    if mixed:
        raise ValueError(f"Physical basins split across fit and holdout: {mixed}.")
    holdout = np.array([i for i, side in enumerate(sides) if side == "holdout"])
    fit = np.array([i for i, side in enumerate(sides) if side == "fit"])
    if holdout.size == 0:
        raise ValueError("No holdout basins available; import more distinct tree basins.")
    reference = fit[:REFERENCE_LIMIT]
    if len(np.unique(features[reference], axis=0)) < params.profile_count:
        raise ValueError("Fewer distinct tree-pool readings than requested profiles; sample additional conditions.")
    scaled = RobustScaler().fit(features[reference]).transform(features)
    distances = cdist(scaled[reference], scaled[reference])
    local_medoids, swaps = build_medoids(distances, params.profile_count)
    medoids = sorted(reference[local_medoids].tolist(), key=lambda i: (after_thirty[i], rows[i]["id"]))
    assigned_distances = cdist(scaled, scaled[medoids])
    assignment = assigned_distances.argmin(axis=1)
    closest = assigned_distances.min(axis=1)
    review_cutoff = max(0.32, float(1.8 * np.quantile(closest[reference], 0.90)))
    labels = [f"P{ordinal + 1}" for ordinal in range(len(medoids))]
    records = []
    for i, row in enumerate(rows):
        group = int(assignment[i])
        representative = medoids[group]
        records.append({
            "id": row["id"], "canonical_basin_id": canonical_ids[i], "split_side": sides[i],
            "basin_profile": labels[group], "reference_basin_id": rows[representative]["id"],
            "street_segment": row["street_segment"], "chainage_m": row["chainage_m"],
            "water_30min_mm": row["water_30min_mm"], "drained_30min_pct": number(drained_thirty[i] * 100),
            "profile_distance": number(closest[i]), "is_reference": i == representative,
            "review": bool(closest[i] > review_cutoff),
        })
    return {
        "metrics": {
            "holdout_p90_profile_distance": number(np.quantile(closest[holdout], 0.90)),
            "holdout_off_profile_share": number(np.mean(closest[holdout] > review_cutoff)),
            "reference_profile_count": len(medoids),
        },
        "diagnostics": {
            "fit_rows": len(reference), "holdout_rows": int(holdout.size), "swap_count": swaps,
            "resampling_seed": SPLIT_SEED, "scaled_fields": list(RADIUS_FIELDS),
            "off_profile_cutoff": number(review_cutoff),
            "split_unit": "physical_basin",
            "canonical_basin_count": len(renumbering.basin_groups(canonical_ids)),
            "holdout_basin_count": len(holdout_basins),
            "cross_group_basins": mixed,
            "medoids": [
                {"basin_profile": label, "id": rows[i]["id"], "retained_depth_30min_mm": number(after_thirty[i])}
                for label, i in zip(labels, medoids)
            ],
        },
        "records": records,
    }
