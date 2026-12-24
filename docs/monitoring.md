# Monitoring

Nothing is sent to anyone unless you turn it on here.

## Is it up?

| Address | Answers `200` when |
|---|---|
| `/api/v1/health` | The API runs. Docker uses it |
| `/api/v1/health/ready` | The database answers too, and at least 500 MB of disk is free. Otherwise `503` |

GitHub can check the site every 15 minutes: under **Settings → Secrets and variables → Actions →
Variables**, add `SITE_URL`, such as `https://example.com`. When the site is down, the **Uptime**
workflow opens an issue, which GitHub mails to you, and it closes the issue when the site is back.
GitHub can run it late, and pauses it after 60 days without a commit. Any other uptime service can use
the second address.

## Logs

Every line of the API is JSON. Each request gets an id, which is on all of its lines and in the
`X-Request-ID` header of the answer, so one failed request can be followed from start to end.

```bash
docker compose logs backend | grep '"level":"ERROR"'
docker compose logs backend | grep <request id>
```

Keys, passwords and tokens are replaced with `[REDACTED]` before a line is written. Questions, answers,
rows and the search part of addresses are not logged at all.

### Search them in a browser

One more container (about 15 MB of memory) keeps the logs of all containers for 30 days:

```bash
docker compose -f docker-compose.yml -f docker-compose.logs.yml up -d
```

Open http://localhost:9428/select/vmui. It is reachable from the server only, because it has no
password. From your own computer, open a tunnel first: `ssh -L 9428:localhost:9428 user@server`.

| To find | Query |
|---|---|
| Errors of the API | `app_name:backend \| unpack_json \| level:ERROR` |
| Failed requests | `Request \| unpack_json \| status:>=500` |
| Slow requests | `Request \| unpack_json \| duration_ms:>5000` |
| Pages that crashed in a browser | `"A page crashed" \| unpack_json` |

## Errors

Unexpected errors are always in the logs, and so are pages that crash in someone's browser. To be told
about them, set `SENTRY_DSN` to a project of [Sentry](https://sentry.io), or of a server you run
yourself that speaks its protocol, such as [GlitchTip](https://glitchtip.com).

What is sent: the kind of error, its message with keys removed, where in the code it happened, and the
request id. What is never sent: the values of variables, request bodies, addresses, headers, cookies or
who the user is.
