BEGIN;

CREATE TABLE crawl_target (
    id uuid DEFAULT uuidv7() NOT NULL,
    url text NOT NULL,
    interval_seconds integer NOT NULL,
    enabled boolean DEFAULT true NOT NULL,
    crawl_mode varchar(16) NOT NULL,
    auth_profile varchar(128),
    crawl_options jsonb DEFAULT '{}'::jsonb NOT NULL,
    created_at timestamptz DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at timestamptz DEFAULT CURRENT_TIMESTAMP NOT NULL,
    last_crawled_at timestamptz,
    next_crawl_at timestamptz,
    failure_count integer DEFAULT 0 NOT NULL,
    last_error text,
    last_failed_at timestamptz,
    next_retry_at timestamptz,
    lease_owner varchar(128),
    lease_expires_at timestamptz,
    discovery_watermark_at timestamptz,
    discovery_lag_seconds integer DEFAULT 30 NOT NULL,
    discovery_overlap_seconds integer DEFAULT 300 NOT NULL,
    CONSTRAINT pk_crawl_target PRIMARY KEY (id),
    CONSTRAINT uq_crawl_target_url UNIQUE (url),
    CONSTRAINT ck_crawl_target_interval_positive CHECK (interval_seconds >= 10),
    CONSTRAINT ck_crawl_target_discovery_lag_non_negative CHECK (discovery_lag_seconds >= 0),
    CONSTRAINT ck_crawl_target_discovery_overlap_non_negative CHECK (discovery_overlap_seconds >= 0)
);

CREATE INDEX ix_crawl_target_due ON crawl_target (enabled, next_retry_at, next_crawl_at);

COMMIT;
