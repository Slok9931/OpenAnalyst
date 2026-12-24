const SCRIPT = 'https://checkout.razorpay.com/v1/checkout.js';

export interface PaidOrder {
  razorpay_payment_id: string;
  razorpay_order_id: string;
  razorpay_signature: string;
}
interface Options {
  key: string;
  amount: number;
  currency: string;
  order_id: string;
  name: string;
  description: string;
  handler: (paid: PaidOrder) => void;
  modal: { ondismiss: () => void };
}
type Checkout = new (options: Options) => { open: () => void };
const loaded = () => (window as { Razorpay?: Checkout }).Razorpay;

// Loaded only when someone pays, so other pages never contact Razorpay.
async function loadCheckout(): Promise<Checkout> {
  if (!loaded()) {
    await new Promise<void>((resolve, reject) => {
      const script = document.createElement('script');
      script.src = SCRIPT;
      script.onload = () => resolve();
      script.onerror = () => {
        script.remove();
        reject(new Error('blocked'));
      };
      document.head.append(script);
    }).catch(() => undefined);
  }
  const checkout = loaded();
  if (!checkout) throw new CheckoutBlocked();
  return checkout;
}

export class CheckoutBlocked extends Error {
  constructor() {
    super('The Razorpay payment window did not load. Check your connection or ad blocker, then try again.');
  }
}

/** Open Razorpay's payment window. Resolves to null when it is closed without paying. */
export async function pay(options: Omit<Options, 'handler' | 'modal'>): Promise<PaidOrder | null> {
  const Razorpay = await loadCheckout();
  return new Promise((resolve) => {
    new Razorpay({ ...options, handler: resolve, modal: { ondismiss: () => resolve(null) } }).open();
  });
}
