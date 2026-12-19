-- WP26: BYOK tenant_id isolation (sessions, proxy_requests, proxy_cache, daily_spend)
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT 'default';
CREATE INDEX IF NOT EXISTS sessions_tenant_created_idx ON sessions (tenant_id, created_at DESC);

-- Scope idempotency_key per tenant instead of globally
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'sessions'::regclass AND conname = 'sessions_idempotency_key_key'
    ) THEN
        ALTER TABLE sessions DROP CONSTRAINT sessions_idempotency_key_key;
    END IF;
END $$;
CREATE UNIQUE INDEX IF NOT EXISTS sessions_tenant_idempotency_idx
    ON sessions (tenant_id, idempotency_key);

ALTER TABLE proxy_requests ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT 'default';
CREATE INDEX IF NOT EXISTS proxy_requests_tenant_created_idx ON proxy_requests (tenant_id, created_at DESC);

ALTER TABLE proxy_cache ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT 'default';
CREATE INDEX IF NOT EXISTS proxy_cache_tenant_idx
    ON proxy_cache (tenant_id, model, key_hash, cache_version);

ALTER TABLE daily_spend ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT 'default';
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'daily_spend'::regclass AND contype = 'p'
          AND array_length(conkey, 1) = 1
    ) THEN
        ALTER TABLE daily_spend DROP CONSTRAINT daily_spend_pkey;
        ALTER TABLE daily_spend ADD PRIMARY KEY (day, tenant_id);
    END IF;
END $$;
