# Let people try it

With `DEMO_MODE=true`, the sign-in page has a **Try the demo** button. It needs no account and no key.

Every visitor gets an account of their own with three made-up datasets, two dashboards and a few metrics.
Nobody sees what another visitor does. The account and everything in it is removed after 24 hours.

## Turn it on

With Docker, add this to `.env` and run `docker compose up -d`:

```bash
DEMO_MODE=true
```

For a copy started by hand, set it in `backend/.env` and restart the backend.

The demo works even if `REGISTRATION_ENABLED=false` closes the server to new accounts.

## Where the answers come from

The demo has no language model. Simple rules pick a query for each question, and the app runs that query on
the data. So the numbers are right, but a question the rules do not know gets a simple count or total that
may not answer it. A notice in the demo says so.

Good questions to try:

| Dataset | Question |
| --- | --- |
| `store_orders` | Which region brings in the most revenue? |
| `store_orders` | Show revenue by month |
| `customers` | Do customers who call support more often leave? |
| `marketing_spend` | Which channel has the lowest cost per conversion? |

For real answers, visitors can add a model with their own key in **Settings**. The key stays in their
browser. The demo therefore does not start with `KEY_STORAGE_MODE=server`.

## What visitors cannot do

- Upload files or import data
- Share a dashboard
- Buy Pro

One address can start 10 demos an hour, and a server holds 300 at a time. The usual
[limits for each user](security.md) apply too.
