-- Separate Sentinel-2/Nova screening for large rooftop solar-array candidates.
-- These rows are coarse candidates, never confirmed installed-solar observations.

CREATE TABLE IF NOT EXISTS large_solar_screening_logs (
    id BIGSERIAL PRIMARY KEY,
    building_id TEXT NOT NULL UNIQUE
        REFERENCES coarse_screening_manifest(building_id) ON DELETE RESTRICT,
    status TEXT NOT NULL CHECK (status IN ('PENDING', 'SUCCESS', 'FAILED')),
    payload_metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    error_category TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS large_solar_screening_results (
    building_id TEXT PRIMARY KEY
        REFERENCES coarse_screening_manifest(building_id) ON DELETE RESTRICT,
    classification TEXT NOT NULL CHECK (classification IN (
        'large_array_candidate', 'no_large_array_evidence', 'indeterminate'
    )),
    confidence DOUBLE PRECISION NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    evidence TEXT NOT NULL CHECK (char_length(evidence) <= 500),
    data_source_type TEXT NOT NULL DEFAULT 'SENTINEL_2_COARSE'
        CHECK (data_source_type = 'SENTINEL_2_COARSE'),
    analyzed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

