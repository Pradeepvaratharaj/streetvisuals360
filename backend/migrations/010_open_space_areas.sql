-- Satellite-derived open-space areas (Google Dynamic World land cover, 10 m).
-- Derived data, isolated from human-reviewed rooftop/solar observations.

CREATE TABLE IF NOT EXISTS open_space_areas (
    id BIGSERIAL PRIMARY KEY,
    run_id TEXT NOT NULL,
    land_cover_class TEXT NOT NULL
        CHECK (land_cover_class IN (
            'trees', 'grass', 'flooded_vegetation', 'crops',
            'shrub_and_scrub', 'bare', 'unclassified_open'
        )),
    area_m2 NUMERIC(12, 1) NOT NULL CHECK (area_m2 >= 500),
    latitude DOUBLE PRECISION NOT NULL,
    longitude DOUBLE PRECISION NOT NULL,
    nearest_building_m NUMERIC(8, 1),
    likely_use TEXT NOT NULL,
    reason TEXT NOT NULL,
    data_source TEXT NOT NULL DEFAULT 'GOOGLE/DYNAMICWORLD/V1',
    imagery_window TEXT NOT NULL,
    geom geometry(Polygon, 4326) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS open_space_areas_run_idx ON open_space_areas (run_id);
CREATE INDEX IF NOT EXISTS open_space_areas_geom_idx ON open_space_areas USING GIST (geom);
