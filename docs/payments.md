# Selling Pro with Razorpay

Without Razorpay keys, OpenAnalyst has no plans and nobody is limited. With them, every account
starts on Free and can buy Pro under **Settings → Plan**.

| | Free | Pro |
|---|---|---|
| Datasets | 5 | Unlimited |
| Dashboards | 3 | Unlimited |
| Largest file | 10 MB | The server's `MAX_UPLOAD_MB` |
| Share dashboards by link | No | Yes |
| Compare models | No | Yes |
| Import from a database | No | Yes, if the server allows it |

On both plans, the server's own quotas apply too, such as `STORAGE_MB_PER_USER`. The README lists them.

Everything else is in both plans, including the SQL behind each answer. The server enforces the
limits; the numbers are in `backend/app/billing/plans.py`.

A buyer pays once for 30 or 365 days. Nothing renews by itself. Paying early adds to the time that
is left. When Pro ends, all data stays, share links work until their own end date, and only adding
more is limited.

## Set it up

1. In the Razorpay dashboard, switch to **Test mode** and create an API key.
2. Add it to `.env` (`backend/.env` without Docker). Never commit it or paste it into a chat.

   ```
   RAZORPAY_KEY_ID=rzp_test_...
   RAZORPAY_KEY_SECRET=...
   PRO_EMAILS=you@example.com
   ```

   Emails are not verified, so create an account before you list it in `PRO_EMAILS`.
3. Apply the new database tables and restart. Docker does both with
   `docker compose up -d --build`. Without Docker, run `alembic upgrade head` first.
4. Buy Pro with one of [Razorpay's test payment methods](https://razorpay.com/docs/payments/payments/test-card-details/).
5. When that works, repeat steps 1 and 2 in Live mode, with the live key.

## Webhook

Without a webhook, a payment is confirmed when the buyer returns to the app. If they closed the tab
too early, it is found the next time they open the Plan page, for up to four days. **Refunds are
only noticed through the webhook**, so set it up before selling for real.

1. Create a webhook in Razorpay for `https://<your address>/api/v1/billing/webhook`.
2. Choose the events `payment.captured` and `refund.processed`.
3. Put the secret you typed there into `RAZORPAY_WEBHOOK_SECRET` and restart.

The address must stay the same. A temporary Cloudflare link changes when it restarts, and Razorpay
turns off a webhook that keeps failing for 24 hours. Test and live mode each need their own webhook.

A full refund takes back the days it paid for. A partial refund changes nothing.

## How a payment is checked

- The server sets the price. The browser only names the period.
- Pro starts when the signature is right **and** Razorpay reports the money as captured, with the
  same amount and currency as the order.
- The browser, the webhook and a later check can report the same payment. The days are added once.
- Card and UPI details go to Razorpay and never reach OpenAnalyst.

Not included: invoices, GST and emailed receipts from the app. Ask an accountant what you must
provide.
