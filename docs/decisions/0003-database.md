# ADR 0003: Application database

- Status: Accepted
- Decision: PostgreSQL is the production database; SQLite is supported for local development.
- Rationale: SQLite keeps setup lightweight while PostgreSQL supports concurrent, multi-user deployments.
- Consequences: Data access must remain portable and schema changes must use migrations.
