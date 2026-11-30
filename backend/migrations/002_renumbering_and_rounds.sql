-- Append-only ledger of tree-basin number plate changes. A late record is simply
-- inserted with a later effective time; chains (old -> new -> newest) are resolved
-- when the canonical mapping is built.
CREATE TABLE renumbering_events (
    id uuid PRIMARY KEY,
    previous_identifier text NOT NULL,
    current_identifier text NOT NULL,
    effective_at timestamptz NOT NULL DEFAULT now(),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    created_by uuid REFERENCES users(id),
    note text NOT NULL DEFAULT '' CHECK (char_length(note) <= 600),
    CHECK (previous_identifier <> current_identifier)
);

-- The same plate can be renamed repeatedly (multiple rows as previous_identifier),
-- but a given new plate must not be introduced twice by competing records.
CREATE UNIQUE INDEX renumbering_current_once ON renumbering_events (current_identifier);
CREATE INDEX renumbering_effective ON renumbering_events (effective_at, id);

-- Dispatch holds raised when an already released batch is found to mix one physical
-- basin across the fit and holdout sides after a renumbering reconciliation.
CREATE TABLE dispatch_holds (
    id uuid PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES runs(id),
    renumbering_event_id uuid NOT NULL REFERENCES renumbering_events(id),
    reason text NOT NULL CHECK (reason IN ('cross_group_basin')),
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','resolved')),
    mixed_basins jsonb NOT NULL CHECK (jsonb_typeof(mixed_basins) = 'array'),
    created_at timestamptz NOT NULL DEFAULT now(),
    resolved_at timestamptz,
    resolved_by_run_id uuid REFERENCES runs(id),
    CHECK ((status = 'resolved') = (resolved_at IS NOT NULL))
);

CREATE UNIQUE INDEX dispatch_hold_active_once ON dispatch_holds (run_id) WHERE status = 'active';
CREATE INDEX dispatch_hold_status ON dispatch_holds (status, created_at);

-- Patrol rounds handed to crews. Rows claimed before a hold keep working: their
-- snapshot basis is frozen at claim time and readbacks are validated against it.
CREATE TABLE patrol_rounds (
    id uuid PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES runs(id),
    capacity integer NOT NULL CHECK (capacity BETWEEN 0 AND 500),
    plan_snapshot jsonb NOT NULL CHECK (jsonb_typeof(plan_snapshot) = 'object'),
    mapping_version bigint NOT NULL,
    dataset_sha256 char(64) NOT NULL,
    created_by uuid NOT NULL REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE patrol_claims (
    id uuid PRIMARY KEY,
    round_id uuid NOT NULL REFERENCES patrol_rounds(id) ON DELETE CASCADE,
    observation_id text NOT NULL,
    item_snapshot jsonb NOT NULL CHECK (jsonb_typeof(item_snapshot) = 'object'),
    status text NOT NULL DEFAULT 'claimed' CHECK (status IN ('claimed','read_back')),
    claimed_by uuid NOT NULL REFERENCES users(id),
    claimed_at timestamptz NOT NULL DEFAULT now(),
    read_back_at timestamptz,
    read_back jsonb,
    UNIQUE (round_id, observation_id)
);

CREATE INDEX patrol_claim_round ON patrol_claims (round_id, status);
CREATE INDEX patrol_round_run ON patrol_rounds (run_id, created_at);
