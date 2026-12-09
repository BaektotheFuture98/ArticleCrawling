DO $$
DECLARE
    target_table regclass := COALESCE(
        NULLIF(current_setting('article_crawling.target_table', true), ''), 'crawl_target'
    )::regclass;
BEGIN
    EXECUTE format('ALTER TABLE %s ADD COLUMN IF NOT EXISTS publisher text', target_table);
END;
$$;
