import type { Schemas } from '../api/client';

type Limits = Schemas['Limits'];

/** Amounts come in paise. */
export function money(amount: number, currency: string): string {
  const digits = amount % 100 ? 2 : 0;
  return new Intl.NumberFormat('en-IN', { style: 'currency', currency, minimumFractionDigits: digits, maximumFractionDigits: digits }).format(amount / 100);
}

/** One line for each thing that differs between the plans on this server. */
export function planRows(free: Limits, pro: Limits): [label: string, free: string, pro: string][] {
  const count = (value: number | null) => (value === null ? 'Unlimited' : String(value));
  const has = (value: boolean) => (value ? 'Yes' : 'No');
  const rows: [string, string, string][] = [
    ['Datasets', count(free.max_datasets), count(pro.max_datasets)],
    ['Dashboards', count(free.max_dashboards), count(pro.max_dashboards)],
    ['Largest file', `${free.max_upload_mb} MB`, `${pro.max_upload_mb} MB`],
    ['Share dashboards by link', has(free.sharing), has(pro.sharing)],
    ['Compare models', has(free.compare_models), has(pro.compare_models)],
    ['Import from a database', has(free.database_import), has(pro.database_import)],
  ];
  return rows.filter(([, a, b]) => a !== b);
}
