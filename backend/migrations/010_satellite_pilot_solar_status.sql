-- Per-building outcomes for the approved 25-building Solar API pilot.
-- Solar API content is time-bounded; source footprint and manifest rows are retained.

CREATE TABLE IF NOT EXISTS satellite_pilot_solar_potential_status (
    building_id TEXT PRIMARY KEY,
    scan_id TEXT NOT NULL,
    status TEXT NOT NULL
        CHECK (status IN ('modeled', 'unavailable', 'api_error')),
    checked_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL,
    details JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(details) = 'object')
);

CREATE INDEX IF NOT EXISTS satellite_pilot_solar_status_expiry_idx
ON satellite_pilot_solar_potential_status(expires_at);

CREATE TABLE IF NOT EXISTS satellite_pilot_solar_detection_status (
    building_id TEXT PRIMARY KEY,
    status TEXT NOT NULL
        CHECK (status IN ('coverage_unavailable')),
    checked_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    details JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(details) = 'object')
);
