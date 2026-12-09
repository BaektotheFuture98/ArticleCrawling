BEGIN;

DO $$
DECLARE
    target_table regclass := COALESCE(
        NULLIF(current_setting('article_crawling.target_table', true), ''), 'crawl_target'
    )::regclass;
BEGIN
    EXECUTE format('LOCK TABLE %s IN ACCESS EXCLUSIVE MODE', target_table);
    EXECUTE format(
        'UPDATE %s SET last_crawled_at = last_failed_at
         WHERE last_failed_at IS NOT NULL
           AND (last_crawled_at IS NULL OR last_failed_at > last_crawled_at)',
        target_table
    );
    EXECUTE format(
        'ALTER TABLE %s DROP COLUMN failure_count, DROP COLUMN last_error,
            DROP COLUMN last_failed_at, DROP COLUMN next_retry_at,
            DROP COLUMN lease_owner, DROP COLUMN lease_expires_at,
            DROP COLUMN discovery_watermark_at, DROP COLUMN discovery_lag_seconds,
            DROP COLUMN discovery_overlap_seconds,
            DROP COLUMN IF EXISTS created_at, DROP COLUMN IF EXISTS updated_at,
            DROP COLUMN IF EXISTS next_crawl_at',
        target_table
    );
    EXECUTE format('CREATE INDEX ON %s (enabled, last_crawled_at)', target_table);
END;
$$;

COMMIT;
