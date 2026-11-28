CREATE TABLE IF NOT EXISTS assistant_spatial_analyses (
    analysis_id UUID PRIMARY KEY,
    query_id UUID NOT NULL UNIQUE,
    conversation_id UUID NOT NULL REFERENCES assistant_conversations(conversation_id)
        ON DELETE CASCADE,
    user_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'completed'
        CHECK (status IN ('pending', 'running', 'completed', 'partial', 'failed', 'cancelled')),
    operation TEXT NOT NULL,
    request JSONB NOT NULL DEFAULT '{}'::jsonb,
    response JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS assistant_spatial_analyses_conversation_idx
    ON assistant_spatial_analyses (conversation_id, created_at DESC);

CREATE TABLE IF NOT EXISTS assistant_review_tasks (
    review_task_id BIGSERIAL PRIMARY KEY,
    task_type TEXT NOT NULL CHECK (task_type IN ('building_floor_prediction')),
    observation_id BIGINT NOT NULL REFERENCES ai_observations(observation_id)
        ON DELETE CASCADE,
    source_analysis_id UUID REFERENCES assistant_spatial_analyses(analysis_id)
        ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected', 'corrected')),
    predicted_value JSONB NOT NULL DEFAULT '{}'::jsonb,
    confidence DOUBLE PRECISION CHECK (confidence BETWEEN 0 AND 1),
    evidence JSONB NOT NULL DEFAULT '{}'::jsonb,
    decision JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by TEXT NOT NULL,
    reviewed_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    reviewed_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (task_type, observation_id)
);

CREATE INDEX IF NOT EXISTS assistant_review_tasks_status_idx
    ON assistant_review_tasks (task_type, status, created_at DESC);
