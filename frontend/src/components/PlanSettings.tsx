'use client';
import { LoaderCircle, Sparkles } from 'lucide-react';
import { useEffect, useRef } from 'react';

import { Alert, AlertDescription } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';

import { CheckoutBlocked } from '../api/checkout';
import { errorMessage } from '../api/errors';
import { type Billing, useBilling, useBuyPro, useCheckPayments } from '../hooks/useBilling';
import { ErrorAlert, PANEL } from './Page';
import { money, planRows } from './planText';

const date = (value: string) => new Date(value).toLocaleDateString(undefined, { dateStyle: 'long' });

function status(billing: Billing): string {
  if (billing.plan === 'free') {
    const { usage, free } = billing;
    return `You use ${usage.datasets} of ${free.max_datasets} datasets and ${usage.dashboards} of ${free.max_dashboards} dashboards.`;
  }
  // Accounts the owner listed have no end date.
  const ends = billing.pro_until && new Date(billing.pro_until) > new Date() ? billing.pro_until : null;
  return ends ? `Active until ${date(ends)}. It does not renew by itself.` : 'Active, with no end date.';
}

export function PlanSettings() {
  const query = useBilling();
  const buy = useBuyPro();
  const check = useCheckPayments();
  const billing = query.data;

  // Once per visit, find a payment that finished after its tab was closed.
  const checked = useRef(false);
  const open = billing?.has_open_payment;
  const { mutate } = check;
  useEffect(() => {
    if (!open || checked.current) return;
    checked.current = true;
    mutate();
  }, [open, mutate]);

  if (query.isError) return <ErrorAlert message={errorMessage(query.error)} />;
  if (!billing) return <Skeleton role="status" aria-label="Loading your plan" className="h-60" />;
  if (!billing.enabled) return <p className={`${PANEL} text-muted-foreground p-6 text-sm`}>This server has no paid plans. Every feature is included.</p>;

  const pro = billing.plan === 'pro';
  const failure = buy.error ?? check.error;
  return (
    <div className="space-y-6">
      {billing.test_mode && <Alert><AlertDescription>Payments are in test mode. No real money is taken.</AlertDescription></Alert>}
      {failure && <ErrorAlert message={failure instanceof CheckoutBlocked ? failure.message : errorMessage(failure)} />}
      <section className={`${PANEL} space-y-1 p-6`}>
        <h2 className="flex items-center gap-2 font-semibold">Your plan <Badge variant={pro ? 'default' : 'secondary'}>{pro ? 'Pro' : 'Free'}</Badge></h2>
        <p role="status" className="text-muted-foreground text-sm">{status(billing)}</p>
        {billing.has_open_payment && (
          <p className="flex flex-wrap items-center gap-2 pt-2 text-sm">Paid, but not on Pro yet?
            <Button size="sm" variant="outline" disabled={check.isPending} onClick={() => mutate()}>{check.isPending ? 'Checking…' : 'Check my payment'}</Button>
          </p>
        )}
      </section>
      <section className={`${PANEL} overflow-hidden`}>
        <Table>
          <TableHeader><TableRow><TableHead className="pl-6">What you get</TableHead><TableHead>Free</TableHead><TableHead>Pro</TableHead></TableRow></TableHeader>
          <TableBody>
            {planRows(billing.free, billing.pro).map(([label, free, paid]) => (
              <TableRow key={label}><TableCell className="pl-6 whitespace-normal">{label}</TableCell><TableCell className="text-muted-foreground">{free}</TableCell><TableCell className="font-medium">{paid}</TableCell></TableRow>
            ))}
          </TableBody>
        </Table>
        <p className="text-muted-foreground border-t px-6 py-3 text-sm">Chat, insights, forecasts, cleaning and exports are in both plans.</p>
      </section>
      <section className="space-y-3">
        <h2 className="font-semibold">{pro ? 'Add more time' : 'Upgrade to Pro'}</h2>
        <div className="grid gap-4 sm:grid-cols-2">
          {billing.prices.map((price) => (
            <div key={price.period} className={`${PANEL} space-y-4 p-6`}>
              <div>
                <p className="text-muted-foreground text-sm">{price.days} days</p>
                <p className="text-2xl font-bold tabular-nums">{money(price.amount, price.currency)}</p>
              </div>
              <Button size="lg" className="w-full" disabled={buy.isPending} onClick={() => buy.mutate(price.period)}>
                {buy.isPending && buy.variables === price.period ? <LoaderCircle className="animate-spin" /> : <Sparkles />} Pay {money(price.amount, price.currency)}
              </Button>
            </div>
          ))}
        </div>
        <p className="text-muted-foreground text-sm">You pay once, through Razorpay. When Pro ends, everything you made stays, and you can still open it.</p>
      </section>
      {billing.payments.length > 0 && (
        <section className="space-y-3">
          <h2 className="font-semibold">Payments</h2>
          <ul className={`${PANEL} divide-y`}>
            {billing.payments.map((payment) => (
              <li key={payment.id} className="flex flex-wrap items-center justify-between gap-2 px-6 py-3 text-sm">
                <span>{payment.paid_at ? date(payment.paid_at) : 'Pro'} <span className="text-muted-foreground">{payment.payment_id}</span></span>
                <span className="flex items-center gap-2 tabular-nums">{money(payment.amount, payment.currency)}{payment.status === 'refunded' && <Badge variant="outline">Refunded</Badge>}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
