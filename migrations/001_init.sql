-- Portable SQL (SQLite for tests, PostgreSQL in docker). Timestamps are ISO-8601 UTC text.
CREATE TABLE tenants (
  id TEXT PRIMARY KEY,
  email TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  api_key_hash TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL
);

CREATE TABLE widgets (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  type TEXT NOT NULL,
  title TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  button_text TEXT NOT NULL DEFAULT 'Submit',
  success_message TEXT NOT NULL DEFAULT 'Thanks!',
  fields TEXT NOT NULL DEFAULT '[]',
  display TEXT NOT NULL DEFAULT '{}',
  allowed_origins TEXT NOT NULL DEFAULT '[]',
  notify_email TEXT,
  webhook_url TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX idx_widgets_tenant_created ON widgets (tenant_id, created_at);

CREATE TABLE submissions (
  id TEXT PRIMARY KEY,
  widget_id TEXT NOT NULL REFERENCES widgets(id) ON DELETE CASCADE,
  tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  data TEXT NOT NULL,
  ip TEXT,
  country TEXT,
  country_code TEXT,
  city TEXT,
  geo_provider TEXT,
  page_url TEXT,
  idempotency_key TEXT,
  created_at TEXT NOT NULL,
  CONSTRAINT uq_submission_idem UNIQUE (widget_id, idempotency_key)
);
CREATE INDEX idx_submissions_tenant_created ON submissions (tenant_id, created_at);
CREATE INDEX idx_submissions_widget_created ON submissions (widget_id, created_at);
CREATE INDEX idx_submissions_tenant_country ON submissions (tenant_id, country);

CREATE TABLE jobs (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  payload TEXT NOT NULL,
  status TEXT NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0,
  max_attempts INTEGER NOT NULL DEFAULT 5,
  run_at TEXT NOT NULL,
  last_error TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX idx_jobs_status_run_at ON jobs (status, run_at);
