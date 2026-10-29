ALTER TABLE solar_potential_observations
    ADD COLUMN IF NOT EXISTS roof_segment_count INTEGER NOT NULL DEFAULT 0
        CHECK (roof_segment_count >= 0),
    ADD COLUMN IF NOT EXISTS roof_area_m2 DOUBLE PRECISION NOT NULL DEFAULT 0
        CHECK (roof_area_m2 >= 0),
    ADD COLUMN IF NOT EXISTS roof_segments JSONB NOT NULL DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(roof_segments) = 'array');

ALTER TABLE solar_potential_scans
    ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ;

UPDATE solar_potential_scans
SET expires_at = completed_at + INTERVAL '30 days'
WHERE expires_at IS NULL;

ALTER TABLE solar_potential_scans
    ALTER COLUMN expires_at SET DEFAULT (NOW() + INTERVAL '30 days');
