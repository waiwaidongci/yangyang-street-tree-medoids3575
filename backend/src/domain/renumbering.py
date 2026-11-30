"""Resolve late plate renumbering into the physical tree basin behind each ID.

A basin may change plates several times and the change records may arrive late.
Events are append-only; this module rebuilds the *canonical* identifier of every
plate by following previous -> current links in effective-time order. The fit /
holdout split is then made on canonical basins, so every reading of one physical
basin stays on a single side.
"""
from collections import Counter


class RenumberingError(ValueError):
    """Raised when the renumbering ledger cannot describe a consistent basin."""


class _Components:
    """Union-find whose canonical name is the lexicographically smallest plate."""

    def __init__(self):
        self.parent = {}

    def find(self, node):
        self.parent.setdefault(node, node)
        root = node
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[node] != node:
            self.parent[node], node = root, self.parent[node]
        return root

    def knows(self, node):
        return node in self.parent

    def union(self, left, right):
        root_left = self.find(left)
        root_right = self.find(right)
        if root_left != root_right:
            # Keep the lexicographically smallest plate as the component root/name.
            if root_left <= root_right:
                self.parent[root_right] = root_left
            else:
                self.parent[root_left] = root_right

    def alias_map(self):
        groups = {}
        for node in self.parent:
            groups.setdefault(self.find(node), []).append(node)
        canonical = {}
        for members in groups.values():
            name = min(members)
            for member in members:
                canonical[member] = name
        return canonical


def build_alias_map(events):
    """Return ``{plate: canonical_plate}`` for every plate seen in ``events``.

    Records are applied in effective-time, then recorded-at, order so a late
    record still threads into the existing chain. Each ``current_identifier``
    may be introduced only once; merging two basins onto one plate is rejected.
    """
    ordered = sorted(
        events,
        key=lambda event: (
            event["effective_at"], event.get("recorded_at", event["effective_at"]), str(event.get("id", "")),
        ),
    )
    components = _Components()
    for event in ordered:
        previous = event["previous_identifier"]
        current = event["current_identifier"]
        if previous == current:
            raise RenumberingError("A plate cannot be renumbered onto itself.")
        current_known = components.knows(current)
        root_previous = components.find(previous)
        if current_known and components.find(current) != root_previous:
            raise RenumberingError(
                f"Plate {current} already identifies a different basin than {previous}."
            )
        # The two plates name one physical basin: merge their components.
        components.union(previous, current)
    return components.alias_map()


def canonical_identifiers(rows, alias_map):
    """Map each observation id to its physical basin id under ``alias_map``."""
    return [alias_map.get(row["id"], row["id"]) for row in rows]


def detect_cycles(events):
    """Guard against a plate chain that loops back onto itself."""
    outgoing = {}
    for event in events:
        outgoing.setdefault(event["previous_identifier"], event["current_identifier"])
    for start in outgoing:
        seen = set()
        node = start
        while node in outgoing:
            if node in seen:
                raise RenumberingError(f"Renumbering chain starting at {start} contains a cycle.")
            seen.add(node)
            node = outgoing[node]


def validate_events(events):
    detect_cycles(events)
    duplicates = [plate for plate, count in Counter(e["current_identifier"] for e in events).items() if count > 1]
    if duplicates:
        raise RenumberingError(f"Plates introduced more than once: {sorted(duplicates)}.")
    return build_alias_map(events)


def basin_groups(canonical_ids):
    """Stable list of distinct physical basins, in first-seen order."""
    ordered = []
    seen = set()
    for basin in canonical_ids:
        if basin not in seen:
            seen.add(basin)
            ordered.append(basin)
    return ordered


def split_membership(canonical_ids):
    """Return the fit/holdout side of every observation, grouped by basin.

    Distinct basins are split one-in-five in first-seen (deterministic) order, so
    every reading of one physical basin lands on exactly one side.
    """
    holdout_basins = set(basin_groups(canonical_ids)[::5])
    sides = ["holdout" if basin in holdout_basins else "fit" for basin in canonical_ids]
    return sides, holdout_basins


def cross_group_basins(canonical_ids, sides):
    """Canonical basins whose readings appear on both split sides."""
    memberships = {}
    for basin, side in zip(canonical_ids, sides):
        memberships.setdefault(basin, set()).add(side)
    return sorted(basin for basin, seen_sides in memberships.items() if len(seen_sides) > 1)


def reconcile_stored_split(rows, stored_sides, alias_map):
    """Decide whether a previously stored split leaks under a newer mapping.

    A released batch stored one side per observation. After a late renumbering,
    two observations can resolve to the same physical basin; if their stored
    sides differ, that basin crosses the fit/holdout boundary and the batch must
    be held pending a recalculation.
    """
    canonical_ids = canonical_identifiers(rows, alias_map)
    return canonical_ids, cross_group_basins(canonical_ids, stored_sides)
