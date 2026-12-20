-- Per-tenant worker concurrency quota, and checkpoint retention for finished runs.

ALTER TABLE app.tenants ADD COLUMN max_concurrent_runs int NOT NULL DEFAULT 10 CHECK (max_concurrent_runs BETWEEN 1 AND 1000);

-- Of the given LangGraph thread ids, the ones whose run finished more than p_days ago.
-- The retention job lists threads from the lg schema, then deletes the checkpoints of these.
CREATE FUNCTION app.expired_threads(p_threads text[], p_days int)
RETURNS TABLE (lg_thread_id text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = app, pg_temp AS $$
  SELECT r.lg_thread_id FROM app.workflow_runs r
  WHERE r.lg_thread_id = ANY(p_threads)
    AND r.status IN ('succeeded','failed','cancelled')
    AND r.finished_at < now() - make_interval(days => p_days)
$$;
ALTER FUNCTION app.expired_threads(text[], int) OWNER TO auth_lookup;
REVOKE ALL ON FUNCTION app.expired_threads(text[], int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app.expired_threads(text[], int) TO platform_rw;
