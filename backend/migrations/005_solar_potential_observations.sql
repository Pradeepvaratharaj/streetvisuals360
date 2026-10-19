CREATE TABLE IF NOT EXISTS solar_potential_scans (
    profile_key TEXT PRIMARY KEY,
    scan_id TEXT NOT NULL UNIQUE,
    study_area_key TEXT NOT NULL,
    sampling_strategy TEXT NOT NULL,
    sample_limit INTEGER NOT NULL CHECK (sample_limit > 0),
    available_buildings INTEGER NOT NULL DEFAULT 0 CHECK (available_buildings >= 0),
    total_buildings INTEGER NOT NULL DEFAULT 0 CHECK (total_buildings >= 0),
    completed_buildings INTEGER NOT NULL DEFAULT 0 CHECK (completed_buildings >= 0),
    potential_buildings INTEGER NOT NULL DEFAULT 0 CHECK (potential_buildings >= 0),
    unavailable_buildings INTEGER NOT NULL DEFAULT 0 CHECK (unavailable_buildings >= 0),
    failed_buildings INTEGER NOT NULL DEFAULT 0 CHECK (failed_buildings >= 0),
    failure_reasons JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(failure_reasons) = 'object'),
    error TEXT,
    status TEXT NOT NULL CHECK (status IN ('completed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS solar_potential_observations (
    scan_id TEXT NOT NULL REFERENCES solar_potential_scans(scan_id)
        ON DELETE CASCADE ON UPDATE CASCADE,
    building_id TEXT NOT NULL,
    latitude DOUBLE PRECISION NOT NULL CHECK (latitude BETWEEN -90 AND 90),
    longitude DOUBLE PRECISION NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    building_type TEXT NOT NULL
        CHECK (building_type IN ('residential', 'commercial', 'unknown')),
    panels_count INTEGER NOT NULL CHECK (panels_count > 0),
    estimated_capacity_kw DOUBLE PRECISION NOT NULL CHECK (estimated_capacity_kw > 0),
    estimated_monthly_generation_kwh DOUBLE PRECISION NOT NULL
        CHECK (estimated_monthly_generation_kwh > 0),
    imagery_quality TEXT NOT NULL,
    solar_status TEXT NOT NULL DEFAULT 'potential'
        CHECK (solar_status = 'potential'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (scan_id, building_id)
);

CREATE INDEX IF NOT EXISTS solar_potential_observations_location_idx
ON solar_potential_observations (latitude, longitude);
