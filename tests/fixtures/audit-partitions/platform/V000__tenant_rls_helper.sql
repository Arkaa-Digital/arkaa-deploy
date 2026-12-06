CREATE FUNCTION enable_tenant_rls(target regclass) RETURNS void
LANGUAGE plpgsql SECURITY INVOKER
AS $$
BEGIN
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', target);
    EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', target);
    EXECUTE format(
        'CREATE POLICY tenant_isolation ON %s
         USING (tenant_id = nullif(pg_catalog.current_setting(''app.tenant_id'', true), '''')::uuid)
         WITH CHECK (tenant_id = nullif(pg_catalog.current_setting(''app.tenant_id'', true), '''')::uuid)',
        target);
END;
$$;
REVOKE EXECUTE ON FUNCTION enable_tenant_rls(regclass) FROM PUBLIC;
