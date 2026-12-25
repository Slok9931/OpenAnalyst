# Security

How OpenAnalyst protects its users, checked against the [OWASP Top 10 (2021)](https://owasp.org/Top10/2021/).
To report a problem, see [SECURITY.md](https://github.com/Slok9931/OpenAnalyst/blob/main/SECURITY.md).

## What is worth protecting

- The data people upload, and what they ask about it.
- Their model provider keys, which cost money when stolen.
- The server itself, because the app runs code that a model wrote.

## OWASP Top 10

| Risk | What the app does | Tests |
|---|---|---|
| **A01 Broken access control** | Every route needs a session, except a short list in `auth_middleware.py`. Each record is looked up with its owner, and someone else's answers `404`, the same as a missing one. | `test_attacks.py`, `test_sharing.py` |
| **A02 Cryptographic failures** | Passwords use bcrypt. Saved provider keys are encrypted with AES-GCM. Share links are stored as hashes. Production refuses a weak `SECRET_KEY`. Caddy gets and renews HTTPS certificates. | `test_encryption.py`, `test_settings.py` |
| **A03 Injection** | SQL is parsed, reduced to one `SELECT` over the chosen datasets with listed functions, and rebuilt from the parse tree. DuckDB then runs it with file and network access off. The app database is only used through SQLAlchemy. Text in cells is never treated as instructions. | `test_sql_validator.py`, `test_adversarial.py` |
| **A04 Insecure design** | The model writes a query and the database computes the figures. Uploads, queries, sandbox time and storage are limited for each user. Python only runs in a locked container and is off by default. | `test_sandbox.py` |
| **A05 Security misconfiguration** | The Docker setup turns off database connections, custom model addresses and Python. Containers run without root and extra rights, and the database has no route to the internet. Pages carry a content security policy. | `deploy/smoke.sh` |
| **A06 Vulnerable components** | CI fails on a known vulnerability in a Python package that users run, or a high one in a JavaScript package. Dependabot proposes updates. | `security` job |
| **A07 Authentication failures** | Failed sign-ins are limited for each account and address. Unknown emails take as long to answer as known ones. The session is a cookie that scripts cannot read and other sites cannot use. It changes with each renewal, the old one works for 30 seconds more, and signing out ends it at once. A disabled account cannot renew. | `test_security_review.py`, `test_auth.py`, `test_session_cookie.py` |
| **A08 Integrity failures** | Payments and webhooks need a valid signature. The sandbox's reply is checked like any other input. | `test_billing.py`, `test_adversarial.py` |
| **A09 Logging failures** | Logs are JSON, carry a request id and hide keys, passwords and tokens. | `test_logging.py`, `test_key_hygiene.py` |
| **A10 Server-side request forgery** | Google Sheets imports only contact Google, also after a redirect. A public server refuses every other address a user could choose. | `test_google_sheets.py`, `test_settings.py` |

## Found and fixed in the review

- Passwords could be guessed at the general request limit. Now ten failures from one address, or a
  hundred from anywhere, make an account wait.
- Signing in answered faster for an email without an account, which showed who has one.
- A disabled account could renew its session.
- A question that asks to delete data crashed the answer instead of being refused.
- A small Excel or Parquet file could unpack to more than the server can hold. Workbooks are now
  limited to 1 GB unpacked and datasets to 50 million rows, and the conversion uses at most 512 MB.
- Pages had no content security policy.
- The session was kept in local storage, where a script could copy it. It is now a cookie.

## Known limits

- **Signing up shows whether an email is taken.** Hiding it needs email delivery, which the app does
  not have.
- **Emails are not verified**, and a forgotten password cannot be reset by its owner.
- **Provider keys saved in the browser are in its local storage**, where a script running in the page
  could read them. The session is not: it is an HTTP-only cookie, and the page only holds an access
  token for a few minutes, in memory. React escapes all data, and the content security policy blocks
  scripts from other addresses, but it has to allow inline ones, because Next.js uses them.
- **Limits are kept in memory**, so they start again with the server and need a single API process.
- **The sandbox shares the kernel of its host.** Docker Desktop also runs it without a system call
  filter, which a Linux server has. For strangers' code, use a separate machine or
  a virtual machine based runtime.
