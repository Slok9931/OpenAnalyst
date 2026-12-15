# ADR 0001: Provider key storage

- Status: Accepted
- Decision: Browser-only, per-request key passing is the default. The architecture may later support opt-in server-side storage encrypted at rest; plaintext persistence is prohibited.
- Rationale: Minimize custody of sensitive credentials while leaving room for a deliberate convenience option.
- Consequences: Provider credentials must be sent over HTTPS and excluded from logs, traces, and responses. Server-side mode requires envelope encryption and key rotation design before implementation.
