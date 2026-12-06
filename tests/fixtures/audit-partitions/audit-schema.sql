-- Minimal audit schema for the partition step test.
-- create_month is copied from arkaa-platform services/audit/src/main/resources/db/migration/auditservice/V001__audit_log.sql at 373496f.
CREATE SCHEMA auditservice;
CREATE FUNCTION auditservice.enable_tenant_rls(target regclass) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', target);
END;
$$;
CREATE TABLE auditservice.audit_log (id uuid NOT NULL, tenant_id uuid NOT NULL, occurred_at timestamptz NOT NULL,
    PRIMARY KEY (occurred_at, tenant_id, id)) PARTITION BY RANGE (occurred_at);

CREATE FUNCTION auditservice.reject_mutation() RETURNS trigger
LANGUAGE plpgsql SET timezone = 'UTC' AS $$
BEGIN
    RAISE EXCEPTION 'Audit records are immutable';
END;
$$;

CREATE TRIGGER audit_log_immutable BEFORE UPDATE OR DELETE ON auditservice.audit_log
FOR EACH ROW EXECUTE FUNCTION auditservice.reject_mutation();
CREATE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON auditservice.audit_log
FOR EACH STATEMENT EXECUTE FUNCTION auditservice.reject_mutation();

CREATE PROCEDURE auditservice.create_month(month_start date)
LANGUAGE plpgsql SET timezone = 'UTC' AS $$
DECLARE
    partition_name text := 'audit_log_' || to_char(month_start, 'YYYY_MM');
BEGIN
    IF extract(day FROM month_start) <> 1 THEN
        RAISE EXCEPTION 'Expected the first day of a month';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('audit-partition:' || partition_name, 0));
    IF to_regclass(format('auditservice.%I', partition_name)) IS NULL THEN
        EXECUTE format('CREATE TABLE auditservice.%I PARTITION OF auditservice.audit_log
                        FOR VALUES FROM (%L) TO (%L)', partition_name,
                       month_start, (month_start + interval '1 month')::date);
        PERFORM auditservice.enable_tenant_rls(format('auditservice.%I', partition_name)::regclass);
        EXECUTE format('CREATE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON auditservice.%I
                        FOR EACH STATEMENT EXECUTE FUNCTION auditservice.reject_mutation()', partition_name);
    END IF;
END;
$$;
REVOKE EXECUTE ON PROCEDURE auditservice.create_month(date) FROM PUBLIC;
