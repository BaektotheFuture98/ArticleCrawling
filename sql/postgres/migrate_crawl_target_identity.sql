BEGIN;

CREATE TEMP TABLE crawl_target_id_map (
    old_id uuid PRIMARY KEY,
    new_id bigint NOT NULL UNIQUE
) ON COMMIT DROP;

DO $$
DECLARE
    target_table regclass := COALESCE(
        NULLIF(current_setting('article_crawling.target_table', true), ''), 'crawl_target'
    )::regclass;
BEGIN
    EXECUTE format(
        'ALTER TABLE %s ADD COLUMN new_id bigint GENERATED ALWAYS AS IDENTITY', target_table
    );
    EXECUTE format(
        'INSERT INTO pg_temp.crawl_target_id_map SELECT id, new_id FROM %s', target_table
    );
    EXECUTE format(
        'ALTER TABLE %s DROP COLUMN id, DROP COLUMN interval_seconds, DROP COLUMN crawl_options,
            DROP COLUMN crawl_mode, DROP COLUMN auth_profile', target_table
    );
    EXECUTE format('ALTER TABLE %s RENAME COLUMN new_id TO id', target_table);
    EXECUTE format('ALTER TABLE %s ADD PRIMARY KEY (id)', target_table);
END;
$$;

SELECT old_id, new_id FROM pg_temp.crawl_target_id_map ORDER BY new_id;

COMMIT;
