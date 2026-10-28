-- Coarse Sentinel-2 screening. Isolated from human-reviewed rooftop/solar observations.

CREATE TABLE IF NOT EXISTS coarse_screening_manifest (
    building_id TEXT PRIMARY KEY CHECK (building_id ~ '^CBE-ROOF-[0-9]{3,}$'),
    manifest_id TEXT NOT NULL,
    canonical_building_id TEXT NOT NULL,
    source TEXT NOT NULL,
    original_source_id TEXT NOT NULL,
    entry JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (manifest_id, canonical_building_id)
);

CREATE TABLE IF NOT EXISTS coarse_screening_results (
    id BIGSERIAL PRIMARY KEY,
    building_id TEXT NOT NULL UNIQUE
        REFERENCES coarse_screening_manifest (building_id) ON DELETE RESTRICT,
    data_source_type TEXT NOT NULL DEFAULT 'SENTINEL_2_COARSE'
        CHECK (data_source_type = 'SENTINEL_2_COARSE'),
    material_guess TEXT,
    structural_suitability TEXT NOT NULL
        CHECK (structural_suitability IN ('HIGH', 'MODERATE', 'LOW')),
    raw_model_response TEXT NOT NULL,
    analyzed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS gee_nova_request_logs (
    id BIGSERIAL PRIMARY KEY,
    building_id TEXT NOT NULL
        REFERENCES coarse_screening_manifest (building_id) ON DELETE RESTRICT,
    step TEXT NOT NULL CHECK (step IN ('GEE_EXTRACTION', 'NOVA_INFERENCE')),
    status TEXT NOT NULL CHECK (status IN ('PENDING', 'SUCCESS', 'FAILED')),
    payload_metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    error_details TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- One billable Nova attempt per building; a failed attempt is never retried.
CREATE UNIQUE INDEX IF NOT EXISTS gee_nova_request_logs_one_nova_attempt_idx
    ON gee_nova_request_logs (building_id)
    WHERE step = 'NOVA_INFERENCE';
CREATE INDEX IF NOT EXISTS gee_nova_request_logs_status_idx
    ON gee_nova_request_logs (status, step);

-- Ledger rules: no deletes; a row may only move once from PENDING to SUCCESS/FAILED.
CREATE OR REPLACE FUNCTION gee_nova_request_logs_guard() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'gee_nova_request_logs is an immutable audit ledger';
    END IF;
    IF OLD.status <> 'PENDING'
       OR NEW.status = 'PENDING'
       OR NEW.building_id <> OLD.building_id
       OR NEW.step <> OLD.step
       OR NEW.created_at <> OLD.created_at THEN
        RAISE EXCEPTION 'gee_nova_request_logs rows may only finalise once';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS gee_nova_request_logs_guard_trg ON gee_nova_request_logs;
CREATE TRIGGER gee_nova_request_logs_guard_trg
    BEFORE UPDATE OR DELETE ON gee_nova_request_logs
    FOR EACH ROW EXECUTE FUNCTION gee_nova_request_logs_guard();
