import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { pay } from '../api/checkout';
import { api, type Schemas } from '../api/client';

export type Billing = Schemas['BillingResponse'];
export type Price = Schemas['Price'];
const KEY = ['billing'];

export function useBilling() {
  return useQuery({
    queryKey: KEY,
    // The number of datasets in it changes on other pages.
    refetchOnMount: 'always',
    queryFn: async ({ signal }) => (await api.GET('/api/v1/billing', { signal })).data!,
  });
}

/** What this account may do. Undefined while loading, and the server decides in any case. */
export function useLimits() {
  const billing = useBilling().data;
  return billing && billing[billing.plan];
}

export function useCheckPayments() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async () => (await api.POST('/api/v1/billing/check')).data!,
    onSuccess: (data) => queryClient.setQueryData(KEY, data),
  });
}

export function useBuyPro() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (period: Price['period']) => {
      const order = (await api.POST('/api/v1/billing/orders', { body: { period } })).data!;
      const paid = await pay({
        key: order.key_id, amount: order.amount, currency: order.currency, order_id: order.order_id,
        name: 'OpenAnalyst', description: period === 'yearly' ? 'Pro for a year' : 'Pro for 30 days',
      });
      // A closed window can still have been paid, for example in a UPI app.
      if (!paid) return (await api.POST('/api/v1/billing/check')).data!;
      return (await api.POST('/api/v1/billing/verify', {
        body: { order_id: paid.razorpay_order_id, payment_id: paid.razorpay_payment_id, signature: paid.razorpay_signature },
      })).data!;
    },
    onSuccess: (data) => queryClient.setQueryData(KEY, data),
    onError: () => queryClient.invalidateQueries({ queryKey: KEY }),
  });
}
