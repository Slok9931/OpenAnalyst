# ADR 0005: Server-side key encryption and rotation

- Status: Accepted
- Decision: When `KEY_STORAGE_MODE=server`, provider API keys are stored using envelope encryption. Each key is encrypted with AES-256-GCM under its own random data key. The data key is wrapped with a master key from `ENCRYPTION_KEY`. The stored value is `oa1.<key id>.<wrapped data key>.<ciphertext>`. The owner id and configuration id are bound to both layers as authenticated data, so ciphertext copied to another row or user cannot be decrypted.
- Rotation: the key id is a hash of the master key. Retired master keys are listed in `ENCRYPTION_KEY_PREVIOUS` (comma-separated, decrypt-only). Rotating re-wraps only the data keys under the new master key and never re-encrypts or exposes the API keys themselves. After every record is re-wrapped, the retired key can be removed.
- Rationale: Envelope encryption makes rotation cheap and keeps each secret under a unique key, and the context binding limits the damage of a database leak or row tampering.
- Consequences: The API never returns a stored key, only `has_api_key`. Losing the master key makes stored keys unrecoverable and users must save them again. Browser mode remains the default and stores no keys. Startup fails with a clear message when server mode has no valid master key.
