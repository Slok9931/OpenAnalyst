# What is kept, and for how long

| Data | Where | Kept until |
|---|---|---|
| Uploaded files, as Parquet | `UPLOAD_STORAGE_DIR` | The dataset or the account is deleted |
| Conversations, with up to 200 rows of each result | Database | The conversation, dataset or account is deleted, or `CONVERSATION_RETENTION_DAYS` after its last message |
| Dashboards, with the rows behind their charts | Database | The dashboard, dataset or account is deleted |
| Share links | Database, as a hash | They are revoked or expire |
| The log of model calls: model, tokens, cost and time, no text | Database | `USAGE_RETENTION_DAYS` (400), or the account is deleted |
| Model keys | The browser. In the database, encrypted, with `KEY_STORAGE_MODE=server` | Sign-out, or the provider or account is deleted |
| Payments: amount, dates and Razorpay's ids | Database | Never deleted. When the account goes, the link to it goes too |
| Backups | `backups/` on the server | Seven newer ones exist |

`0` days means forever, which is the default for conversations.

## Deleting an account

Users do this themselves in **Settings → Account → Delete account**, with their password. Files and
records are gone at once. Copies stay in the backups until those are replaced, seven days with a
nightly backup.

An email that you listed in `PRO_EMAILS` still gives Pro to whoever registers it next, so take it out
of the list when its account is deleted.

## The daily cleanup

A server with `ENVIRONMENT=production` cleans up five minutes after it starts and then once a day. It
removes expired sessions and share links, the accounts of [demo](demo.md) visitors after their day, whatever is past the days above, conversations whose
dataset no longer exists, and stored files that no dataset has used for a day. Elsewhere, run it by hand:

```bash
cd backend && python -m app.cleanup
```

## Backups

`deploy/backup.sh` saves the database and the files to `backups/`, and keeps the newest seven.
`deploy/restore.sh <date-time>` puts one back. CI makes and restores a backup on every change.

- The Oracle setup makes one every night. On another server, add it to cron:
  `15 3 * * * /path/to/openanalyst/deploy/backup.sh`
- Backups are on the same disk as the data. Copy them to another machine as well, and keep `.env`
  with them: it holds the only copy of the secrets.
- Restoring brings back what was deleted since. If someone deleted their account after the backup was
  made, delete it again.
