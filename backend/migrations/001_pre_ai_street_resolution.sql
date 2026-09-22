CREATE TABLE IF NOT EXISTS resolved_streets (
    street_id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    normalized_name TEXT NOT NULL,
    entity_type TEXT NOT NULL DEFAULT 'street'
        CHECK (entity_type IN ('street', 'road', 'place')),
    resolution_source TEXT NOT NULL
        CHECK (resolution_source IN ('osm', 'google_geocoding')),
    provider_place_id TEXT,
    resolved_point geometry(Point, 4326),
    provider_bounds JSONB,
    within_study_area BOOLEAN NOT NULL DEFAULT TRUE,
    resolution_confidence DOUBLE PRECISION NOT NULL
        CHECK (resolution_confidence BETWEEN 0 AND 1),
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    cache_expires_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS resolved_streets_normalized_name_idx
ON resolved_streets (normalized_name);

CREATE INDEX IF NOT EXISTS resolved_streets_point_gix
ON resolved_streets USING GIST (resolved_point);

CREATE TABLE IF NOT EXISTS resolved_street_roads (
    street_id TEXT NOT NULL REFERENCES resolved_streets(street_id) ON DELETE CASCADE,
    road_id INTEGER NOT NULL REFERENCES roads(id) ON DELETE RESTRICT,
    match_method TEXT NOT NULL
        CHECK (match_method IN ('osm_name', 'geocoded_route', 'spatial_nearest')),
    match_score DOUBLE PRECISION NOT NULL CHECK (match_score BETWEEN 0 AND 1),
    review_required BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (street_id, road_id)
);

CREATE INDEX IF NOT EXISTS resolved_street_roads_road_idx
ON resolved_street_roads (road_id);

CREATE TABLE IF NOT EXISTS location_resolution_cache (
    query_key TEXT PRIMARY KEY,
    original_query TEXT NOT NULL,
    normalized_query TEXT NOT NULL,
    status TEXT NOT NULL CHECK (
        status IN (
            'resolved', 'ambiguous', 'unresolved', 'outside_study_area',
            'no_road_match', 'api_error'
        )
    ),
    street_id TEXT REFERENCES resolved_streets(street_id) ON DELETE SET NULL,
    candidates JSONB NOT NULL DEFAULT '[]'::jsonb,
    error_code TEXT,
    cache_expires_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS location_resolution_cache_normalized_idx
ON location_resolution_cache (normalized_query);
