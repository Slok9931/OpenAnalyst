# ADR 0004: Analysis strategy

- Status: Accepted
- Decision: Use text-to-SQL on DuckDB first. Consider Python only for analyses that SQL cannot reasonably express, and only inside the approved sandbox.
- Rationale: Deterministic query execution makes answers auditable and supports the principle that the LLM never computes results.
- Consequences: Display executed SQL with answers and validate queries before execution.
