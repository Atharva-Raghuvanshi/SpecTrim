-- WP22: speech-to-spec input mode. 'idea' (the default) keeps every existing session unchanged.
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS input_type TEXT NOT NULL DEFAULT 'idea';
