Copied unchanged from Arkaa-Digital/arkaa-platform at commit
54aac3b8fa8101ca3b9e56807acd923c2f8f92f6 (the audit migration as of DEP-021):

- `platform-starter/src/main/resources/db/migration/platform/V202612060000__create_tenant_rls_helper.sql`
- `services/audit/src/main/resources/db/migration/audit_service/V202612060010__create_audit_log.sql`

The platform's Flyway run applies both with `audit_service` as the default schema;
`tests/audit-partitions.sh` does the same. `SHA256SUMS` guards against local edits.
To move the pin, copy both files from the new commit and regenerate the checksums.
