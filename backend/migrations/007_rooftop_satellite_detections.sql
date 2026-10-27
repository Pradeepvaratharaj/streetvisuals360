ALTER TABLE solar_potential_observations
    ADD COLUMN IF NOT EXISTS roof_segment_count INTEGER NOT NULL DEFAULT 0
        CHECK (roof_segment_count >= 0),
    ADD COLUMN IF NOT EXISTS roof_area_m2 DOUBLE PRECISION NOT NULL DEFAULT 0
        CHECK (roof_area_m2 >= 0),
    ADD COLUMN IF NOT EXISTS roof_segments JSONB NOT NULL DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(roof_segments) = 'array');
