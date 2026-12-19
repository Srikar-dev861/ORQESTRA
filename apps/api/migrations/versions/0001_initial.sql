-- =====================================================================
-- Schemas and the tenant context function
-- =====================================================================
CREATE SCHEMA app;
CREATE SCHEMA lg AUTHORIZATION lg_rw;   -- LangGraph checkpoints, created by AsyncPostgresSaver.setup()
REVOKE ALL ON SCHEMA app FROM PUBLIC;
GRANT USAGE ON SCHEMA app TO app_rw, platform_rw, auth_lookup, purger;

-- NULL when no tenant is set, so every tenant policy matches nothing (fail safe).
CREATE FUNCTION app.current_tenant() RETURNS uuid
  LANGUAGE sql STABLE AS $$ SELECT nullif(current_setting('app.tenant_id', true), '')::uuid $$;

-- =====================================================================
-- Platform tables (no tenant_id)
-- =====================================================================
CREATE TABLE app.platform_admins (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  email text NOT NULL,
  password_hash text NOT NULL,
  is_active boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX ON app.platform_admins (lower(email));

CREATE TABLE app.tenants (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name text NOT NULL,
  slug text NOT NULL UNIQUE CHECK (slug ~ '^[a-z0-9-]{3,40}$'),
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','suspended','deleting','deleted')),
  rate_limit_per_min int NOT NULL DEFAULT 60 CHECK (rate_limit_per_min > 0),
  purge_lease_until timestamptz,
  status_changed_at timestamptz,
  status_changed_by uuid REFERENCES app.platform_admins(id),
  deleted_at timestamptz,
  deleted_by uuid REFERENCES app.platform_admins(id),
  created_at timestamptz NOT NULL DEFAULT now()
);

-- =====================================================================
-- Tenant tables. Every one: tenant_id NOT NULL, UNIQUE (tenant_id, id),
-- composite child FKs, RLS enabled and forced.
-- =====================================================================
CREATE TABLE app.tenant_settings (
  tenant_id uuid PRIMARY KEY REFERENCES app.tenants(id),
  timezone text NOT NULL DEFAULT 'UTC',
  updated_at timestamptz,
  updated_by uuid
);

CREATE TABLE app.tenant_secrets (
  id uuid NOT NULL DEFAULT gen_random_uuid() PRIMARY KEY,
  tenant_id uuid NOT NULL REFERENCES app.tenants(id),
  purpose text NOT NULL CHECK (purpose IN ('inbound_signing','outbound_signing','credential')),
  name text NOT NULL CHECK (name ~ '^[a-z][a-z0-9_]{1,40}$'),
  value_enc bytea,
  previous_value_enc bytea,
  previous_valid_until timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  rotated_at timestamptz,
  revoked_at timestamptz,
  rotated_by uuid,
  UNIQUE (tenant_id, id),
  UNIQUE (tenant_id, name)
);
CREATE UNIQUE INDEX ON app.tenant_secrets (tenant_id, purpose) WHERE purpose <> 'credential';

CREATE TABLE app.users (
  id uuid NOT NULL DEFAULT gen_random_uuid() PRIMARY KEY,
  tenant_id uuid NOT NULL REFERENCES app.tenants(id),
  email text NOT NULL,
  display_name text NOT NULL,
  password_hash text NOT NULL,
  role text NOT NULL CHECK (role IN ('org_admin','org_user')),
  is_active boolean NOT NULL DEFAULT true,
  created_by_type text NOT NULL CHECK (created_by_type IN ('platform','user')),
  created_by uuid NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  deactivated_at timestamptz,
  deactivated_by uuid,
  UNIQUE (tenant_id, id),
  CHECK (is_active OR deactivated_at IS NOT NULL)
);
CREATE UNIQUE INDEX ON app.users (tenant_id, lower(email));

CREATE TABLE app.audit_log (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  tenant_id uuid NOT NULL REFERENCES app.tenants(id),
  actor_type text NOT NULL CHECK (actor_type IN ('user','platform','trigger','system')),
  actor_id uuid,
  action text NOT NULL,
  entity_type text NOT NULL,
  entity_id uuid,
  changes jsonb NOT NULL DEFAULT '{}',
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON app.audit_log (tenant_id, created_at DESC);
CREATE INDEX ON app.audit_log (tenant_id, entity_type, entity_id);

CREATE TABLE app.task_types (
  id uuid NOT NULL DEFAULT gen_random_uuid() PRIMARY KEY,
  tenant_id uuid NOT NULL REFERENCES app.tenants(id),
  name text NOT NULL,
  field_schema jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  archived_at timestamptz,
  UNIQUE (tenant_id, id),
  UNIQUE (tenant_id, name)
);

CREATE TABLE app.workflows (
  id uuid NOT NULL DEFAULT gen_random_uuid() PRIMARY KEY,
  tenant_id uuid NOT NULL REFERENCES app.tenants(id),
  name text NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
  status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','active','archived')),
  draft_definition jsonb NOT NULL,
  draft_updated_at timestamptz,
  live_version_id uuid,
  trigger_token text NOT NULL UNIQUE,
  created_by uuid NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  deleted_at timestamptz,
  UNIQUE (tenant_id, id)
);
CREATE UNIQUE INDEX ON app.workflows (tenant_id, name) WHERE deleted_at IS NULL;

CREATE TABLE app.workflow_versions (
  id uuid NOT NULL DEFAULT gen_random_uuid() PRIMARY KEY,
  tenant_id uuid NOT NULL,
  workflow_id uuid NOT NULL,
  version_number int NOT NULL,
  definition jsonb NOT NULL,
  definition_hash text NOT NULL,
  schema_version int NOT NULL,
  published_by uuid NOT NULL,
  published_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, id),
  UNIQUE (workflow_id, version_number),
  FOREIGN KEY (tenant_id, workflow_id) REFERENCES app.workflows (tenant_id, id)
);
ALTER TABLE app.workflows ADD FOREIGN KEY (tenant_id, live_version_id)
  REFERENCES app.workflow_versions (tenant_id, id) DEFERRABLE INITIALLY DEFERRED;

CREATE TABLE app.workflow_runs (
  id uuid NOT NULL DEFAULT gen_random_uuid() PRIMARY KEY,
  tenant_id uuid NOT NULL,
  workflow_id uuid NOT NULL,
  workflow_version_id uuid NOT NULL,
  status text NOT NULL DEFAULT 'queued'
    CHECK (status IN ('queued','running','paused','suspended','succeeded','failed','cancelled')),
  mode text NOT NULL CHECK (mode IN ('sync','async')),
  source_ip inet NOT NULL,
  user_agent text,
  signed_with text NOT NULL CHECK (signed_with IN ('current','previous','seed')),
  idempotency_key text CHECK (length(idempotency_key) <= 128),
  request_hash text,
  trigger_payload jsonb NOT NULL,
  output jsonb,
  error jsonb,
  lg_thread_id text NOT NULL UNIQUE,
  heartbeat_at timestamptz,
  claim_epoch int NOT NULL DEFAULT 0,
  created_at timestamptz NOT NULL DEFAULT now(),
  started_at timestamptz,
  finished_at timestamptz,
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, id),
  FOREIGN KEY (tenant_id, workflow_id) REFERENCES app.workflows (tenant_id, id),
  FOREIGN KEY (tenant_id, workflow_version_id) REFERENCES app.workflow_versions (tenant_id, id)
);
CREATE INDEX ON app.workflow_runs (tenant_id, workflow_id, created_at DESC);
CREATE INDEX ON app.workflow_runs (tenant_id, created_at DESC);
CREATE INDEX ON app.workflow_runs (tenant_id, status) WHERE status IN ('queued','running','paused','suspended');
CREATE INDEX ON app.workflow_runs (heartbeat_at) WHERE status = 'running';
CREATE UNIQUE INDEX ON app.workflow_runs (tenant_id, workflow_id, idempotency_key) WHERE idempotency_key IS NOT NULL;

CREATE TABLE app.node_runs (
  id uuid NOT NULL DEFAULT gen_random_uuid() PRIMARY KEY,
  tenant_id uuid NOT NULL,
  run_id uuid NOT NULL,
  node_id text NOT NULL,
  node_type text NOT NULL CHECK (node_type IN ('trigger','condition','webhook','task')),
  attempt int NOT NULL DEFAULT 1,
  status text NOT NULL CHECK (status IN ('running','waiting','succeeded','failed')),
  input jsonb,
  output jsonb,
  error jsonb,
  started_at timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz,
  UNIQUE (tenant_id, id),
  UNIQUE (run_id, node_id, attempt),
  FOREIGN KEY (tenant_id, run_id) REFERENCES app.workflow_runs (tenant_id, id)
);
CREATE INDEX ON app.node_runs (run_id, started_at);

CREATE TABLE app.human_tasks (
  id uuid NOT NULL DEFAULT gen_random_uuid() PRIMARY KEY,
  tenant_id uuid NOT NULL,
  run_id uuid NOT NULL,
  node_id text NOT NULL,
  task_type_id uuid NOT NULL,
  assignee_user_id uuid,
  title text NOT NULL,
  field_schema_snapshot jsonb NOT NULL,
  comment text CHECK (length(comment) <= 2000),
  status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','completed','rejected','cancelled')),
  lg_interrupt_id text NOT NULL,
  form_data jsonb,
  completed_by uuid,
  completed_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, id),
  UNIQUE (run_id, node_id),
  CHECK ((status IN ('completed','rejected')) = (completed_by IS NOT NULL)),
  FOREIGN KEY (tenant_id, run_id) REFERENCES app.workflow_runs (tenant_id, id),
  FOREIGN KEY (tenant_id, task_type_id) REFERENCES app.task_types (tenant_id, id),
  FOREIGN KEY (tenant_id, assignee_user_id) REFERENCES app.users (tenant_id, id)
);
CREATE INDEX ON app.human_tasks (tenant_id, assignee_user_id) WHERE status = 'open';
CREATE INDEX ON app.human_tasks (tenant_id) WHERE status = 'open' AND assignee_user_id IS NULL;

CREATE TABLE app.task_files (
  id uuid NOT NULL DEFAULT gen_random_uuid() PRIMARY KEY,
  tenant_id uuid NOT NULL,
  task_id uuid NOT NULL,
  filename text NOT NULL,
  content_type text NOT NULL,
  size_bytes int NOT NULL CHECK (size_bytes BETWEEN 1 AND 5242880),
  content bytea NOT NULL,
  uploaded_by uuid NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, id),
  FOREIGN KEY (tenant_id, task_id) REFERENCES app.human_tasks (tenant_id, id)
);
CREATE INDEX ON app.task_files (task_id);

CREATE TABLE app.notifications (
  id uuid NOT NULL DEFAULT gen_random_uuid() PRIMARY KEY,
  tenant_id uuid NOT NULL,
  user_id uuid NOT NULL,
  kind text NOT NULL,
  dedupe_key text NOT NULL,
  payload jsonb NOT NULL,
  read_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, id),
  UNIQUE (tenant_id, dedupe_key),
  FOREIGN KEY (tenant_id, user_id) REFERENCES app.users (tenant_id, id)
);
CREATE INDEX ON app.notifications (tenant_id, user_id, created_at DESC);

CREATE TABLE app.ai_sessions (
  id uuid NOT NULL DEFAULT gen_random_uuid() PRIMARY KEY,
  tenant_id uuid NOT NULL,
  user_id uuid NOT NULL,
  messages jsonb NOT NULL DEFAULT '[]',
  draft_definition jsonb,
  status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','accepted','discarded')),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, id),
  FOREIGN KEY (tenant_id, user_id) REFERENCES app.users (tenant_id, id)
);

-- =====================================================================
-- Grants. No role gets DELETE except purger. No role has BYPASSRLS.
-- =====================================================================
GRANT SELECT ON app.platform_admins TO platform_rw;
GRANT SELECT ON app.tenants TO app_rw, auth_lookup, purger;
GRANT SELECT, INSERT, UPDATE ON app.tenants TO platform_rw;

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['tenant_settings','tenant_secrets','users','audit_log','task_types','workflows',
                           'workflow_versions','workflow_runs','node_runs','human_tasks','task_files',
                           'notifications','ai_sessions']
  LOOP
    EXECUTE format('ALTER TABLE app.%I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE app.%I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY tenant_isolation ON app.%I TO app_rw, platform_rw '
                   'USING (tenant_id = app.current_tenant()) WITH CHECK (tenant_id = app.current_tenant())', t);
    EXECUTE format('CREATE POLICY purge_deleting ON app.%I TO purger '
                   'USING (tenant_id IN (SELECT id FROM app.tenants WHERE status = ''deleting''))', t);
    EXECUTE format('GRANT SELECT, INSERT, UPDATE ON app.%I TO app_rw, platform_rw', t);
    EXECUTE format('GRANT SELECT, DELETE ON app.%I TO purger', t);
  END LOOP;
END $$;

-- Append-only for runtime roles.
REVOKE UPDATE ON app.audit_log, app.workflow_versions FROM app_rw, platform_rw;
GRANT UPDATE (status, error, finished_at, updated_at) ON app.workflow_runs TO purger;
GRANT UPDATE (status, updated_at) ON app.human_tasks TO purger;

ALTER TABLE app.tenants ENABLE ROW LEVEL SECURITY;
ALTER TABLE app.tenants FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_self ON app.tenants FOR SELECT TO app_rw USING (id = app.current_tenant());
CREATE POLICY platform_all ON app.tenants TO platform_rw USING (true) WITH CHECK (true);
CREATE POLICY lookup_read ON app.tenants FOR SELECT TO auth_lookup USING (true);
CREATE POLICY purger_read ON app.tenants FOR SELECT TO purger USING (status = 'deleting');

-- Narrow cross-tenant reads used only by the definer functions below.
CREATE POLICY lookup_read ON app.users FOR SELECT TO auth_lookup USING (true);
CREATE POLICY lookup_read ON app.workflows FOR SELECT TO auth_lookup USING (true);
CREATE POLICY lookup_read ON app.workflow_runs FOR SELECT TO auth_lookup USING (true);
CREATE POLICY lookup_read ON app.human_tasks FOR SELECT TO auth_lookup USING (true);
GRANT SELECT ON app.users, app.workflows, app.workflow_runs, app.human_tasks TO auth_lookup;

-- =====================================================================
-- SECURITY DEFINER functions (owned by NOLOGIN roles)
-- =====================================================================
CREATE FUNCTION app.lookup_login(p_slug text, p_email text)
RETURNS TABLE (user_id uuid, tenant_id uuid, password_hash text, role text, is_active boolean, tenant_status text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = app, pg_temp AS $$
  SELECT u.id, u.tenant_id, u.password_hash, u.role, u.is_active, t.status
  FROM app.tenants t JOIN app.users u ON u.tenant_id = t.id
  WHERE t.slug = lower(p_slug) AND lower(u.email) = lower(p_email)
$$;

CREATE FUNCTION app.lookup_trigger(p_token text)
RETURNS TABLE (workflow_id uuid, tenant_id uuid, workflow_status text, is_deleted boolean,
               live_version_id uuid, tenant_status text, rate_limit_per_min int)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = app, pg_temp AS $$
  SELECT w.id, w.tenant_id, w.status, w.deleted_at IS NOT NULL, w.live_version_id, t.status, t.rate_limit_per_min
  FROM app.workflows w JOIN app.tenants t ON t.id = w.tenant_id
  WHERE w.trigger_token = p_token
$$;

-- Runs the sweeper must look at: stale running, stuck queued, suspended in an active tenant,
-- paused with an already-decided task (the paused-before-decided race backstop).
CREATE FUNCTION app.list_stale_runs(p_stale_seconds int)
RETURNS TABLE (tenant_id uuid, run_id uuid, status text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = app, pg_temp AS $$
  SELECT r.tenant_id, r.id, r.status FROM app.workflow_runs r JOIN app.tenants t ON t.id = r.tenant_id
  WHERE t.status = 'active' AND (
       (r.status = 'running' AND coalesce(r.heartbeat_at, r.started_at, r.created_at) < now() - make_interval(secs => p_stale_seconds))
    OR (r.status = 'queued' AND r.created_at < now() - make_interval(secs => p_stale_seconds))
    OR (r.status = 'suspended')
    OR (r.status = 'paused' AND EXISTS (
          SELECT 1 FROM app.human_tasks h WHERE h.run_id = r.id AND h.status IN ('completed','rejected')
          AND h.updated_at < now() - make_interval(secs => p_stale_seconds))))
  LIMIT 200
$$;

-- Cancels unfinished runs and open tasks of a tenant being deleted. Returns lg thread ids of all its runs.
CREATE FUNCTION app.purge_drain(p_tenant uuid)
RETURNS TABLE (lg_thread_id text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = app, pg_temp AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM app.tenants WHERE id = p_tenant AND status = 'deleting') THEN
    RAISE EXCEPTION 'tenant % is not deleting', p_tenant;
  END IF;
  UPDATE app.human_tasks SET status = 'cancelled', updated_at = now() WHERE tenant_id = p_tenant AND status = 'open';
  UPDATE app.workflow_runs SET status = 'cancelled', error = '{"code":"tenant_deleted"}', finished_at = now(), updated_at = now()
    WHERE tenant_id = p_tenant AND status IN ('queued','running','paused','suspended');
  RETURN QUERY SELECT r.lg_thread_id FROM app.workflow_runs r WHERE r.tenant_id = p_tenant;
END $$;

-- Deletes every tenant row, children first. Idempotent; only works on a tenant in 'deleting'.
CREATE FUNCTION app.purge_tenant_rows(p_tenant uuid)
RETURNS int
LANGUAGE plpgsql SECURITY DEFINER SET search_path = app, pg_temp AS $$
DECLARE n int := 0; c int; t text;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM app.tenants WHERE id = p_tenant AND status = 'deleting') THEN
    RAISE EXCEPTION 'tenant % is not deleting', p_tenant;
  END IF;
  SET CONSTRAINTS ALL DEFERRED;
  FOREACH t IN ARRAY ARRAY['task_files','notifications','human_tasks','node_runs','workflow_runs','ai_sessions',
                           'workflow_versions','workflows','task_types','tenant_secrets','tenant_settings',
                           'users','audit_log']
  LOOP
    EXECUTE format('DELETE FROM app.%I WHERE tenant_id = $1', t) USING p_tenant;
    GET DIAGNOSTICS c = ROW_COUNT; n := n + c;
  END LOOP;
  RETURN n;
END $$;

-- New owners need CREATE on the schema only for the ownership change.
GRANT CREATE ON SCHEMA app TO auth_lookup, purger;
ALTER FUNCTION app.lookup_login(text, text) OWNER TO auth_lookup;
ALTER FUNCTION app.lookup_trigger(text) OWNER TO auth_lookup;
ALTER FUNCTION app.list_stale_runs(int) OWNER TO auth_lookup;
ALTER FUNCTION app.purge_drain(uuid) OWNER TO purger;
ALTER FUNCTION app.purge_tenant_rows(uuid) OWNER TO purger;
REVOKE CREATE ON SCHEMA app FROM auth_lookup, purger;
REVOKE ALL ON FUNCTION app.lookup_login(text, text), app.lookup_trigger(text), app.list_stale_runs(int),
                       app.purge_drain(uuid), app.purge_tenant_rows(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app.lookup_login(text, text), app.lookup_trigger(text) TO app_rw;
GRANT EXECUTE ON FUNCTION app.list_stale_runs(int), app.purge_drain(uuid), app.purge_tenant_rows(uuid) TO platform_rw;
GRANT EXECUTE ON FUNCTION app.current_tenant() TO app_rw, platform_rw, auth_lookup, purger;
