CREATE SEQUENCE audit_service.sq_audit_log__chain_position;
CREATE TABLE audit_service.audit_log (
    id uuid NOT NULL,
    tenant_id uuid NOT NULL,
    facility_id uuid,
    occurred_at timestamptz NOT NULL,
    actor_user_id uuid,
    actor_type varchar(10) NOT NULL CONSTRAINT ck_audit_log__actor_type CHECK (actor_type IN ('USER','SYSTEM','SERVICE','SUPPORT','AGENT')),
    action varchar(20) NOT NULL CONSTRAINT ck_audit_log__action CHECK (action IN
        ('CREATE','UPDATE','DELETE','VIEW','PRINT','EXPORT','SIGN','LOGIN','LOGIN_FAILED','LOGOUT','BREAK_GLASS')),
    module_code varchar(10) NOT NULL,
    entity_type varchar(60) NOT NULL,
    entity_id uuid,
    patient_id uuid,
    before_json jsonb,
    after_json jsonb,
    ip_address inet,
    user_agent varchar(300),
    trace_id varchar(32),
    reason text,
    chain_position bigint NOT NULL,
    prev_hash varchar(64) NOT NULL,
    row_hash varchar(64) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    created_by uuid NOT NULL,
    CONSTRAINT pk_audit_log PRIMARY KEY (occurred_at, tenant_id, id)
) PARTITION BY RANGE (occurred_at);
SELECT audit_service.enable_tenant_rls('audit_service.audit_log');
REVOKE UPDATE, DELETE, TRUNCATE ON audit_service.audit_log FROM PUBLIC;
CREATE INDEX ix_audit_log__tenant_id_chain_position ON audit_service.audit_log (tenant_id, chain_position DESC);
CREATE INDEX ix_audit_log__tenant_id_id ON audit_service.audit_log (tenant_id, id);

CREATE FUNCTION audit_service.reject_mutation() RETURNS trigger
LANGUAGE plpgsql SET timezone = 'UTC' AS $$
BEGIN
    RAISE EXCEPTION 'Audit records are immutable';
END;
$$;

CREATE TRIGGER audit_log_immutable BEFORE UPDATE OR DELETE ON audit_service.audit_log
FOR EACH ROW EXECUTE FUNCTION audit_service.reject_mutation();
CREATE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON audit_service.audit_log
FOR EACH STATEMENT EXECUTE FUNCTION audit_service.reject_mutation();

CREATE PROCEDURE audit_service.create_month(month_start date)
LANGUAGE plpgsql SET timezone = 'UTC' AS $$
DECLARE
    partition_name text := 'audit_log_' || to_char(month_start, 'YYYY_MM');
BEGIN
    IF extract(day FROM month_start) <> 1 THEN
        RAISE EXCEPTION 'Expected the first day of a month';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('audit-partition:' || partition_name, 0));
    IF to_regclass(format('audit_service.%I', partition_name)) IS NULL THEN
        EXECUTE format('CREATE TABLE audit_service.%I PARTITION OF audit_service.audit_log
                        FOR VALUES FROM (%L) TO (%L)', partition_name,
                       month_start, (month_start + interval '1 month')::date);
        PERFORM audit_service.enable_tenant_rls(format('audit_service.%I', partition_name)::regclass);
        EXECUTE format('CREATE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON audit_service.%I
                        FOR EACH STATEMENT EXECUTE FUNCTION audit_service.reject_mutation()', partition_name);
    END IF;
END;
$$;
REVOKE EXECUTE ON PROCEDURE audit_service.create_month(date) FROM PUBLIC;

DO $$
DECLARE month_offset integer;
BEGIN
    FOR month_offset IN -1..12 LOOP
        CALL audit_service.create_month((date_trunc('month', now() AT TIME ZONE 'UTC')::date
             + make_interval(months => month_offset))::date);
    END LOOP;
END;
$$;

CREATE FUNCTION audit_service.audit_hash(entry jsonb) RETURNS text
LANGUAGE sql STABLE SET timezone = 'UTC' AS $$
    SELECT encode(sha256(convert_to((entry ->> 'prev_hash') ||
        (entry - 'prev_hash' - 'row_hash')::text, 'UTF8')), 'hex');
$$;

CREATE FUNCTION audit_service.chain_entry() RETURNS trigger
LANGUAGE plpgsql SET timezone = 'UTC' AS $$
BEGIN
    IF current_setting('transaction_isolation') NOT IN ('read committed', 'read uncommitted') THEN
        RAISE EXCEPTION 'Audit appends require read committed isolation';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('audit:' || NEW.tenant_id::text, 0));
    IF EXISTS (SELECT 1 FROM audit_service.audit_log WHERE tenant_id = NEW.tenant_id AND id = NEW.id) THEN
        RETURN NULL;
    END IF;
    NEW.chain_position := nextval('audit_service.sq_audit_log__chain_position');
    NEW.prev_hash := coalesce((SELECT row_hash FROM audit_service.audit_log
        WHERE tenant_id = NEW.tenant_id ORDER BY chain_position DESC LIMIT 1), repeat('0', 64));
    NEW.row_hash := audit_service.audit_hash(to_jsonb(NEW));
    RETURN NEW;
END;
$$;

CREATE TRIGGER audit_log_chain BEFORE INSERT ON audit_service.audit_log
FOR EACH ROW EXECUTE FUNCTION audit_service.chain_entry();

CREATE FUNCTION audit_service.broken_rows(tenant uuid) RETURNS TABLE (id uuid)
LANGUAGE sql STABLE SET timezone = 'UTC' AS $$
    SELECT verified.id FROM (
        SELECT entry.id, entry.row_hash, entry.prev_hash, audit_service.audit_hash(to_jsonb(entry)) AS expected_hash,
               lag(entry.row_hash, 1, repeat('0', 64)::varchar) OVER (ORDER BY entry.chain_position) AS expected_prev
        FROM audit_service.audit_log entry WHERE entry.tenant_id = tenant
    ) verified
    WHERE row_hash IS DISTINCT FROM expected_hash OR prev_hash IS DISTINCT FROM expected_prev;
$$;

COMMENT ON TABLE audit_service.audit_log IS 'Immutable tenant audit events linked by a hash chain.';
