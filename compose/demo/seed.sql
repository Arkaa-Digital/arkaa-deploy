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

    -- DEP-004: the tenant admin (organisation only) and front office have local accounts at Demo
    -- Hospital, so auth opens their sessions. Front office registers patients at Demo Hospital only. The patient codes follow the
    -- Phase 1 spec; no other role, and never the tenant admin, gets them here.
    PERFORM pg_catalog.set_config('app.tenant_id', demo_tenant::text, true);
    IF to_regclass('auth_service.user_master') IS NOT NULL THEN
        INSERT INTO auth_service.user_master (id, tenant_id, identity_subject, enabled, created_by, updated_by)
        VALUES ('0190a000-0000-7000-8000-0000000002f1', demo_tenant, '0190a000-0000-7000-8000-0000000000f1', true, demo_user, demo_user),
               ('0190a000-0000-7000-8000-0000000002f0', demo_tenant, '0190a000-0000-7000-8000-0000000000d1', true, demo_user, demo_user)
        ON CONFLICT DO NOTHING;
        RAISE NOTICE 'seeded user_master';
    ELSE
        RAISE NOTICE 'skipped user_master: not in this platform build yet';
    END IF;

    -- CORE-043: facility names for the session bootstrap; in a running system the organisation
    -- facility events keep this table, but the seed writes the facilities directly.
    IF to_regclass('auth_service.facility_label') IS NOT NULL THEN
        INSERT INTO auth_service.facility_label
            (id, tenant_id, facility_id, code, name, active, source_event_at, created_by, updated_by)
        VALUES ('0190a000-0000-7000-8000-000000000001', demo_tenant, '0190a000-0000-7000-8000-000000000001', 'DH', 'Demo Hospital', true, now(), demo_user, demo_user),
               ('0190a000-0000-7000-8000-000000000002', demo_tenant, '0190a000-0000-7000-8000-000000000002', 'DC', 'Demo Clinic', true, now(), demo_user, demo_user)
        ON CONFLICT DO NOTHING;
        RAISE NOTICE 'seeded facility_label';
    ELSE
        RAISE NOTICE 'skipped facility_label: not in this platform build yet';
    END IF;

    -- CORE-037: registration needs a UHID series per facility, provisioned by an administrator.
    -- Synthetic prefixes for the two demo facilities; the series starts at 1 and only advances.
    IF to_regclass('patient_service.patient_uhid_series') IS NOT NULL THEN
        INSERT INTO patient_service.patient_uhid_series
            (id, tenant_id, facility_id, prefix, created_by, updated_by)
        VALUES ('0190a000-0000-7000-8000-0000000003a1', demo_tenant, '0190a000-0000-7000-8000-000000000001', 'DH', demo_user, demo_user),
               ('0190a000-0000-7000-8000-0000000003a2', demo_tenant, '0190a000-0000-7000-8000-000000000002', 'DC', demo_user, demo_user)
        ON CONFLICT DO NOTHING;
        RAISE NOTICE 'seeded patient_uhid_series';
    ELSE
        RAISE NOTICE 'skipped patient_uhid_series: not in this platform build yet';
    END IF;

    IF to_regclass('auth_service.role_master') IS NOT NULL THEN
        INSERT INTO auth_service.role_master (id, tenant_id, code, created_by, updated_by)
        VALUES ('0190a000-0000-7000-8000-0000000002a1', demo_tenant, 'FRONT_OFFICE', demo_user, demo_user),
               ('0190a000-0000-7000-8000-0000000002a0', demo_tenant, 'TENANT_ADMIN', demo_user, demo_user)
        ON CONFLICT DO NOTHING;
        RAISE NOTICE 'seeded role_master';
    ELSE
        RAISE NOTICE 'skipped role_master: not in this platform build yet';
    END IF;

    IF to_regclass('auth_service.permission_master') IS NOT NULL THEN
        INSERT INTO auth_service.permission_master (id, tenant_id, code, created_by, updated_by)
        VALUES
            ('0190a000-0000-7000-8000-0000000002b1', demo_tenant, 'PAT.PATIENT.READ', demo_user, demo_user),
            ('0190a000-0000-7000-8000-0000000002b2', demo_tenant, 'PAT.PATIENT.CREATE', demo_user, demo_user),
            ('0190a000-0000-7000-8000-0000000002b3', demo_tenant, 'PAT.PATIENT.EDIT', demo_user, demo_user),
            ('0190a000-0000-7000-8000-0000000002b4', demo_tenant, 'PAT.CARD.PRINT', demo_user, demo_user),
            ('0190a000-0000-7000-8000-0000000002b5', demo_tenant, 'TEN.FACILITY.MANAGE', demo_user, demo_user),
            ('0190a000-0000-7000-8000-0000000002b6', demo_tenant, 'TEN.PROFILE.EDIT', demo_user, demo_user),
            ('0190a000-0000-7000-8000-0000000002b7', demo_tenant, 'TEN.ORG.VIEW', demo_user, demo_user),
            ('0190a000-0000-7000-8000-000000000300', demo_tenant, 'TEN.S03.VIEW', demo_user, demo_user),
            ('0190a000-0000-7000-8000-000000000301', demo_tenant, 'TEN.S04.VIEW', demo_user, demo_user),
            ('0190a000-0000-7000-8000-000000000302', demo_tenant, 'IAM.USER.VIEW', demo_user, demo_user),
            ('0190a000-0000-7000-8000-000000000303', demo_tenant, 'IAM.USER.CREATE', demo_user, demo_user),
            ('0190a000-0000-7000-8000-000000000304', demo_tenant, 'IAM.USER.EDIT', demo_user, demo_user),
            ('0190a000-0000-7000-8000-000000000305', demo_tenant, 'IAM.ROLE.VIEW', demo_user, demo_user),
            ('0190a000-0000-7000-8000-000000000306', demo_tenant, 'IAM.ROLE.EDIT', demo_user, demo_user),
            ('0190a000-0000-7000-8000-000000000307', demo_tenant, 'CFG.SETTINGS.VIEW', demo_user, demo_user),
            ('0190a000-0000-7000-8000-000000000308', demo_tenant, 'CFG.SETTINGS.EDIT', demo_user, demo_user),
            ('0190a000-0000-7000-8000-000000000309', demo_tenant, 'CFG.NUM.VIEW', demo_user, demo_user),
            ('0190a000-0000-7000-8000-00000000030a', demo_tenant, 'CFG.NUM.EDIT', demo_user, demo_user),
            ('0190a000-0000-7000-8000-00000000030b', demo_tenant, 'MDM.MASTER.VIEW', demo_user, demo_user),
            ('0190a000-0000-7000-8000-00000000030c', demo_tenant, 'MDM.MASTER.EDIT', demo_user, demo_user),
            ('0190a000-0000-7000-8000-00000000030d', demo_tenant, 'HUB.WORKFLOW.VIEW', demo_user, demo_user),
            ('0190a000-0000-7000-8000-00000000030e', demo_tenant, 'HUB.EDITOR.EDIT', demo_user, demo_user),
            ('0190a000-0000-7000-8000-00000000030f', demo_tenant, 'HUB.PIPELINE.PUBLISH', demo_user, demo_user),
            ('0190a000-0000-7000-8000-000000000310', demo_tenant, 'HUB.PIPELINE.RUN', demo_user, demo_user),
            ('0190a000-0000-7000-8000-000000000311', demo_tenant, 'HUB.S03.VIEW', demo_user, demo_user),
            ('0190a000-0000-7000-8000-000000000312', demo_tenant, 'HUB.S04.VIEW', demo_user, demo_user),
            ('0190a000-0000-7000-8000-000000000313', demo_tenant, 'ADMIN.IDENTITY.READ', demo_user, demo_user),
            ('0190a000-0000-7000-8000-000000000314', demo_tenant, 'ADMIN.IDENTITY.MANAGE', demo_user, demo_user)
        ON CONFLICT DO NOTHING;
        RAISE NOTICE 'seeded permission_master';
    ELSE
        RAISE NOTICE 'skipped permission_master: not in this platform build yet';
    END IF;

    IF to_regclass('auth_service.role_permission_map') IS NOT NULL THEN
        INSERT INTO auth_service.role_permission_map (id, tenant_id, role_id, permission_id, created_by, updated_by)
        SELECT gen_random_uuid(), demo_tenant, r.id, p.id, demo_user, demo_user
        FROM auth_service.role_master r
        JOIN auth_service.permission_master p ON p.tenant_id = r.tenant_id
        -- Front office registers and exports patients; the tenant admin holds the administration
        -- permissions built so far (audit log and exports included), listed one by one, and no
        -- patient permission. A permission added later
        -- reaches nobody until it is listed here and in the realm (tests/realm.py checks both).
        WHERE r.tenant_id = demo_tenant
          AND ((r.code = 'FRONT_OFFICE'
                AND p.code IN ('PAT.PATIENT.READ', 'PAT.PATIENT.CREATE', 'PAT.PATIENT.EDIT', 'PAT.CARD.PRINT',
                               'PAT.PATIENT.EXPORT'))
            OR (r.code = 'TENANT_ADMIN'
                AND p.code IN (
                    'TEN.ORG.VIEW', 'TEN.FACILITY.MANAGE', 'TEN.PROFILE.EDIT', 'TEN.S03.VIEW',
                    'TEN.S04.VIEW', 'IAM.USER.VIEW', 'IAM.USER.CREATE', 'IAM.USER.EDIT',
                    'IAM.ROLE.VIEW', 'IAM.ROLE.EDIT', 'CFG.SETTINGS.VIEW', 'CFG.SETTINGS.EDIT',
                    'CFG.NUM.VIEW', 'CFG.NUM.EDIT', 'MDM.MASTER.VIEW', 'MDM.MASTER.EDIT',
                    'HUB.WORKFLOW.VIEW', 'HUB.EDITOR.EDIT', 'HUB.PIPELINE.PUBLISH', 'HUB.PIPELINE.RUN',
                    'HUB.S03.VIEW', 'HUB.S04.VIEW', 'ADMIN.IDENTITY.READ', 'ADMIN.IDENTITY.MANAGE',
                    'AUD.LOG.VIEW', 'AUD.LOG.EXPORT', 'TEN.ORG.EXPORT', 'IAM.USER.EXPORT',
                    'CFG.SETTINGS.EXPORT', 'CFG.NUM.EXPORT', 'MDM.MASTER.EXPORT', 'HUB.S03.EXPORT')))
        ON CONFLICT DO NOTHING;
        RAISE NOTICE 'seeded role_permission_map';
    ELSE
        RAISE NOTICE 'skipped role_permission_map: not in this platform build yet';
    END IF;

    IF to_regclass('auth_service.user_role_map') IS NOT NULL THEN
        INSERT INTO auth_service.user_role_map (id, tenant_id, facility_id, user_id, role_id, created_by, updated_by)
        SELECT g.id, demo_tenant, '0190a000-0000-7000-8000-000000000001', u.id, r.id, demo_user, demo_user
        FROM (VALUES ('0190a000-0000-7000-8000-0000000002d1'::uuid, '0190a000-0000-7000-8000-0000000000f1', 'FRONT_OFFICE'),
                     ('0190a000-0000-7000-8000-0000000002d0'::uuid, '0190a000-0000-7000-8000-0000000000d1', 'TENANT_ADMIN'))
             AS g (id, subject, role_code)
        JOIN auth_service.user_master u ON u.tenant_id = demo_tenant AND u.identity_subject::text = g.subject
        JOIN auth_service.role_master r ON r.tenant_id = u.tenant_id AND r.code = g.role_code
        ON CONFLICT DO NOTHING;
        RAISE NOTICE 'seeded user_role_map';
    ELSE
        RAISE NOTICE 'skipped user_role_map: not in this platform build yet';
    END IF;
END
$seed$;
