CREATE FUNCTION enable_tenant_rls(target regclass) RETURNS void
LANGUAGE plpgsql SECURITY INVOKER
AS $$
DECLARE
    relation_name name;
BEGIN
    SELECT relname INTO STRICT relation_name FROM pg_catalog.pg_class WHERE oid = target;
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', target);
    EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', target);
    EXECUTE format(
        'CREATE POLICY %I ON %s
         USING (tenant_id = nullif(pg_catalog.current_setting(''app.tenant_id'', true), '''')::uuid)
         WITH CHECK (tenant_id = nullif(pg_catalog.current_setting(''app.tenant_id'', true), '''')::uuid)',
        'rls_' || relation_name || '__tenant_isolation', target);
END;
$$;
REVOKE EXECUTE ON FUNCTION enable_tenant_rls(regclass) FROM PUBLIC;

CREATE FUNCTION fn_guard_row_audit() RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.created_at IS DISTINCT FROM OLD.created_at
        OR NEW.created_by IS DISTINCT FROM OLD.created_by THEN
        RAISE EXCEPTION 'Creation metadata cannot be changed' USING ERRCODE = '23514';
    END IF;
    IF NEW.version IS NOT DISTINCT FROM OLD.version THEN
        NEW.version := OLD.version + 1;
    ELSIF NEW.version IS DISTINCT FROM OLD.version + 1 THEN
        RAISE EXCEPTION 'Row version must increase by one' USING ERRCODE = '23514';
    END IF;
    IF NEW.updated_at IS NOT DISTINCT FROM OLD.updated_at THEN
        NEW.updated_at := statement_timestamp();
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION install_row_audit_guard(target regclass) RETURNS void
LANGUAGE plpgsql SECURITY INVOKER
AS $$
DECLARE
    relation_name name;
BEGIN
    SELECT relname INTO STRICT relation_name FROM pg_catalog.pg_class WHERE oid = target;
    EXECUTE format(
        'CREATE TRIGGER %I BEFORE UPDATE ON %s FOR EACH ROW EXECUTE FUNCTION fn_guard_row_audit()',
        'tg_' || relation_name || '__guard_audit', target);
END;
$$;
REVOKE EXECUTE ON FUNCTION install_row_audit_guard(regclass) FROM PUBLIC;
