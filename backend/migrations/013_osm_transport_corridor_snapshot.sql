-- Independent OSM transport reference used to prevent roads and railway
-- corridors from being presented as open-space candidates.

CREATE TABLE IF NOT EXISTS osm_transport_corridor_snapshot (
    osm_id BIGINT NOT NULL,
    corridor_type TEXT NOT NULL
        CHECK (corridor_type IN ('highway', 'railway')),
    corridor_class TEXT NOT NULL,
    name TEXT,
    tags JSONB NOT NULL DEFAULT '{}'::jsonb,
    geom geometry(MultiLineString, 4326) NOT NULL,
    snapshot_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (osm_id, corridor_type)
);

CREATE INDEX IF NOT EXISTS osm_transport_corridor_snapshot_geom_idx
    ON osm_transport_corridor_snapshot USING GIST (geom);

CREATE INDEX IF NOT EXISTS osm_transport_corridor_snapshot_type_idx
    ON osm_transport_corridor_snapshot (corridor_type, corridor_class);
