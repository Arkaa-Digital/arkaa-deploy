-- Demo seed data (DEP-015). Synthetic only: no real people, facilities or registrations.
-- Run by scripts/demo.sh up, scripts/demo.ps1 up and make demo after the platform is healthy, so the
-- platform's own migrations have created the tables. Safe to run again: existing rows are kept.
-- Each block seeds a table only when the compact app ships it; later platform stories add the rest.
-- reset (down --volumes) deletes the data; the next up seeds it again.
-- Users and roles (tenant-admin, doctor, front-office, ...) live in compose/keycloak/arkaa-dev-realm.json.
\set ON_ERROR_STOP on

DO $seed$
DECLARE
    demo_tenant constant uuid := '00000000-0000-4000-8000-000000000001';
    demo_user constant uuid := '0190a000-0000-7000-8000-0000000000d1';
BEGIN
    IF to_regclass('organisation_service.tenant_master') IS NOT NULL THEN
        INSERT INTO organisation_service.tenant_master
            (id, code, legal_name, display_name, slug, tenant_type, country_code, currency_code,
             default_timezone, plan_tier, deployment_profile, data_region, contract_start,
             primary_contact, status, created_by, updated_by)
        VALUES (demo_tenant, 'DEMO', 'Demo Health Private Limited', 'Demo Tenant', 'demo', 'GROUP',
                'IN', 'INR', 'Asia/Kolkata', 'GROWTH', 'COMPACT', 'in-west', DATE '2026-01-01',
                '{"name":"Demo Administrator","email":"admin@demo.invalid","phone":"0000000000"}',
                'ACTIVE', demo_user, demo_user)
        ON CONFLICT DO NOTHING;
        RAISE NOTICE 'seeded tenant_master';
    ELSE
        RAISE NOTICE 'skipped tenant_master: not in this platform build yet';
    END IF;

    IF to_regclass('organisation_service.facility_master') IS NOT NULL THEN
        INSERT INTO organisation_service.facility_master
            (id, tenant_id, code, name, facility_type, bed_capacity, address, state_code, timezone,
             nabh_status, created_by, updated_by, request_key, request_hash)
        VALUES
            ('0190a000-0000-7000-8000-000000000001', demo_tenant, 'DH', 'Demo Hospital', 'HOSPITAL', 120,
             '{"line1":"1 Sample Road","city":"Pune","pincode":"411001"}', 'MH', 'Asia/Kolkata',
             'NONE', demo_user, demo_user, 'demo-seed-facility-dh', encode(sha256('demo-seed-facility-dh'), 'hex')),
            ('0190a000-0000-7000-8000-000000000002', demo_tenant, 'DC', 'Demo Clinic', 'CLINIC', 10,
             '{"line1":"2 Sample Lane","city":"Pune","pincode":"411002"}', 'MH', 'Asia/Kolkata',
             'NONE', demo_user, demo_user, 'demo-seed-facility-dc', encode(sha256('demo-seed-facility-dc'), 'hex'))
        ON CONFLICT DO NOTHING;
        RAISE NOTICE 'seeded facility_master';
    ELSE
        RAISE NOTICE 'skipped facility_master: not in this platform build yet';
    END IF;

    IF to_regclass('configuration_service.number_series_master') IS NOT NULL THEN
        INSERT INTO configuration_service.number_series_master
            (id, tenant_id, facility_id, series_code, pattern, reset_rule, created_by, updated_by)
        VALUES
            ('0190a000-0000-7000-8000-000000000101', demo_tenant, NULL, 'UHID', 'UH-{FAC}-{SEQ:6}', 'NEVER', demo_user, demo_user),
            ('0190a000-0000-7000-8000-000000000102', demo_tenant, '0190a000-0000-7000-8000-000000000001', 'OP_VISIT', 'OP-{FAC}-{SEQ:5}', 'YEARLY', demo_user, demo_user),
            ('0190a000-0000-7000-8000-000000000103', demo_tenant, '0190a000-0000-7000-8000-000000000002', 'OP_VISIT', 'OP-{FAC}-{SEQ:5}', 'YEARLY', demo_user, demo_user)
        ON CONFLICT DO NOTHING;
        RAISE NOTICE 'seeded number_series_master';
    ELSE
        RAISE NOTICE 'skipped number_series_master: not in this platform build yet';
    END IF;
END
$seed$;
