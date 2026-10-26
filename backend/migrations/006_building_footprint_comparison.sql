-- Open Buildings footprints and an OSM snapshot used only for comparison.
-- These tables are new; no existing table is altered.
CREATE TABLE IF NOT EXISTS open_building_footprints (
    id BIGSERIAL PRIMARY KEY,
    source_dataset TEXT NOT NULL,
    plus_code TEXT,
    confidence DOUBLE PRECISION CHECK (confidence BETWEEN 0 AND 1),
    area_in_meters DOUBLE PRECISION CHECK (area_in_meters >= 0),
    geom geometry(Geometry, 4326) NOT NULL,
    imported_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS open_building_footprints_geom_idx
ON open_building_footprints USING GIST (geom);

CREATE TABLE IF NOT EXISTS osm_building_footprint_snapshot (
    osm_id TEXT PRIMARY KEY,
    building_tag TEXT,
    geom geometry(Geometry, 4326) NOT NULL,
    snapshot_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS osm_building_footprint_snapshot_geom_idx
ON osm_building_footprint_snapshot USING GIST (geom);
