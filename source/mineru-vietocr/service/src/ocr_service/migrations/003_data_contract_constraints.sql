-- Older V1 builds preserved the previous attempt error when a retrying job was
-- canceled. The attempt history remains authoritative, so normalize the job
-- snapshot before enforcing the terminal event contract.
UPDATE ocr_jobs
SET error_code = NULL, error_message = NULL
WHERE status = 'canceled';

ALTER TABLE ocr_jobs
    ADD CONSTRAINT ocr_jobs_request_hash_format
        CHECK (request_hash ~ '^[0-9a-f]{64}$'),
    ADD CONSTRAINT ocr_jobs_source_fields
        CHECK (
            char_length(source_object_key) BETWEEN 1 AND 1024
            AND char_length(source_etag) BETWEEN 1 AND 128
        ),
    ADD CONSTRAINT ocr_jobs_processor_values
        CHECK (
            processor IS NULL
            OR processor IN ('mineru_pipeline', 'office_native', 'text_passthrough')
        ),
    ADD CONSTRAINT ocr_jobs_terminal_error_shape
        CHECK (
            (status = 'failed' AND error_code IS NOT NULL)
            OR (status IN ('completed', 'canceled') AND error_code IS NULL)
            OR status NOT IN ('completed', 'failed', 'canceled')
        );

ALTER TABLE ocr_attempts
    ADD CONSTRAINT ocr_attempts_number_positive
        CHECK (attempt_number > 0),
    ADD CONSTRAINT ocr_attempts_status_values
        CHECK (status IN ('processing', 'completed', 'retrying', 'failed')),
    ADD CONSTRAINT ocr_attempts_terminal_shape
        CHECK (
            (status = 'processing' AND completed_at IS NULL)
            OR (status <> 'processing' AND completed_at IS NOT NULL)
        );

ALTER TABLE outbox_events
    ADD CONSTRAINT outbox_publish_attempts_nonnegative
        CHECK (publish_attempts >= 0),
    ADD CONSTRAINT outbox_payload_object
        CHECK (jsonb_typeof(payload) = 'object'),
    ADD CONSTRAINT outbox_lock_shape
        CHECK (
            (locked_by IS NULL AND locked_until IS NULL)
            OR (locked_by IS NOT NULL AND locked_until IS NOT NULL)
        ),
    ADD CONSTRAINT outbox_published_unlocked
        CHECK (
            published_at IS NULL
            OR (locked_by IS NULL AND locked_until IS NULL)
        );
