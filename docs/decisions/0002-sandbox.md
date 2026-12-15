# ADR 0002: Analysis sandbox

- Status: Accepted
- Decision: DuckDB SQL in read-only mode is the default analysis path. Future arbitrary Python execution must run in Docker with strict resource limits and no network access.
- Rationale: SQL covers the first product slice and has a smaller attack surface than arbitrary code execution.
- Consequences: Do not execute generated Python in the API process. Docker hardening and isolation must be verified before enabling Python analysis.
