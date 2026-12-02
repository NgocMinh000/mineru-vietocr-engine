CREATE TABLE ocr_jobs (
    id uuid PRIMARY KEY,
    document_id varchar(200) NOT NULL,
    idempotency_key varchar(255) NOT NULL UNIQUE,
    request_hash char(64) NOT NULL,
    source_bucket varchar(63) NOT NULL,
    source_object_key text NOT NULL,
    source_version_id text,
    source_etag varchar(128) NOT NULL,
    source_size_bytes bigint NOT NULL CHECK (source_size_bytes >= 0),
    source_content_type text,
    parse_method varchar(8) NOT NULL CHECK (parse_method IN ('auto', 'ocr')),
    detected_format varchar(32),
    processor varchar(32),
    status varchar(16) NOT NULL CHECK (
        status IN ('queued', 'processing', 'storing', 'completed', 'retrying', 'failed', 'canceled')
    ),
    attempt_count integer NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    max_attempts integer NOT NULL DEFAULT 4 CHECK (max_attempts > 0),
    oom_count integer NOT NULL DEFAULT 0 CHECK (oom_count >= 0),
    lease_owner varchar(255),
    lease_expires_at timestamptz,
    heartbeat_at timestamptz,
    result_manifest_key text,
    result_summary jsonb,
    error_code varchar(128),
    error_message text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    completed_at timestamptz
);

CREATE INDEX ocr_jobs_status_idx ON ocr_jobs (status, updated_at);
CREATE INDEX ocr_jobs_lease_idx ON ocr_jobs (lease_expires_at)
    WHERE status IN ('processing', 'storing');
CREATE INDEX ocr_jobs_document_idx ON ocr_jobs (document_id, created_at DESC);

CREATE TABLE ocr_attempts (
    job_id uuid NOT NULL REFERENCES ocr_jobs(id) ON DELETE CASCADE,
    attempt_number integer NOT NULL,
    worker_id varchar(255) NOT NULL,
    status varchar(16) NOT NULL DEFAULT 'processing',
    error_code varchar(128),
    error_message text,
    metrics jsonb,
    started_at timestamptz NOT NULL,
    completed_at timestamptz,
    PRIMARY KEY (job_id, attempt_number)
);

CREATE TABLE outbox_events (
    id uuid PRIMARY KEY,
    aggregate_id uuid NOT NULL,
    event_type varchar(128) NOT NULL,
    exchange_name varchar(128) NOT NULL,
    routing_key varchar(128) NOT NULL,
    payload jsonb NOT NULL,
    available_at timestamptz NOT NULL DEFAULT now(),
    published_at timestamptz,
    publish_attempts integer NOT NULL DEFAULT 0,
    locked_by varchar(255),
    locked_until timestamptz,
    last_error text,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX outbox_pending_idx ON outbox_events (available_at, created_at)
    WHERE published_at IS NULL;
