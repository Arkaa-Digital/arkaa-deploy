Copied unchanged from Arkaa-Digital/arkaa-platform at commit
619bb0568e51d7a84bf293c32c396cfd749ab2d3 (the latest change to the audit migration):

- `platform-starter/src/main/resources/db/migration/platform/V000__tenant_rls_helper.sql`
- `services/audit/src/main/resources/db/migration/auditservice/V001__audit_log.sql`

The platform's Flyway run applies both with `auditservice` as the default schema;
`tests/audit-partitions.sh` does the same. `SHA256SUMS` guards against local edits.
To move the pin, copy both files from the new commit and regenerate the checksums.
