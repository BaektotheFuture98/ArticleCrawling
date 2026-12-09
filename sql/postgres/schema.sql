BEGIN;

CREATE TABLE crawl_target (
    id bigint GENERATED ALWAYS AS IDENTITY,
    url text NOT NULL,
    publisher text,
    enabled boolean DEFAULT true NOT NULL,
    last_crawled_at timestamptz,
    CONSTRAINT pk_crawl_target PRIMARY KEY (id),
    CONSTRAINT uq_crawl_target_url UNIQUE (url)
);

CREATE INDEX ix_crawl_target_due ON crawl_target (enabled, last_crawled_at);

COMMIT;
