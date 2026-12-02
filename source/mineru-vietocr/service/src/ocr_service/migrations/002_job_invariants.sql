ALTER TABLE ocr_jobs
    ADD CONSTRAINT ocr_jobs_attempt_bounds
        CHECK (attempt_count <= max_attempts),
    ADD CONSTRAINT ocr_jobs_lease_state
        CHECK (
            (
                status IN ('processing', 'storing')
                AND lease_owner IS NOT NULL
                AND lease_expires_at IS NOT NULL
            ) OR (
                status NOT IN ('processing', 'storing')
                AND lease_owner IS NULL
                AND lease_expires_at IS NULL
            )
        ),
    ADD CONSTRAINT ocr_jobs_terminal_state
        CHECK (
            (
                status IN ('completed', 'failed', 'canceled')
                AND completed_at IS NOT NULL
            ) OR (
                status NOT IN ('completed', 'failed', 'canceled')
                AND completed_at IS NULL
            )
        ),
    ADD CONSTRAINT ocr_jobs_completed_result
        CHECK (
            status <> 'completed'
            OR (result_manifest_key IS NOT NULL AND result_summary IS NOT NULL)
        );
