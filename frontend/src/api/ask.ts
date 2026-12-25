/* eslint-disable @typescript-eslint/no-explicit-any -- event payloads and ECharts options are untyped JSON */
import type { Schemas } from './client';
import { authFetch } from './authFetch';
import { API_URL } from './config';

export interface Result {
  columns: { name: string; dtype: string }[];
  rows: unknown[][];
}
export interface Chart {
  kind: 'bar' | 'line' | 'scatter' | 'pie' | 'kpi' | 'table';
  option: Record<string, any> | null;
  kpi: { label: string; value: number } | null;
  note: string | null;
}
export interface Assumption {
  kind: 'filter' | 'dates' | 'missing' | 'conversion' | 'rows';
  text: string;
}
export interface Turn {
  question: string;
  stage?: string;
  sql?: string | null;
  /** The other datasets the query reads, by the name it uses for them. */
  tables?: Record<string, string>;
  result?: Result;
  code?: string;
  python?: {
    tables: { columns: string[]; rows: unknown[][] }[];
    charts: Record<string, any>[];
    texts: string[];
  };
  chart?: Chart;
  assumptions?: Assumption[];
  answer?: string;
  followUps?: string[];
  error?: string;
  warning?: string;
  messageId?: string;
  feedback?: Schemas['FeedbackItem'] | null;
  usage?: { total_tokens: number; cost_usd: number | null };
}

export async function request(path: string, body?: unknown, signal?: AbortSignal) {
  return authFetch(
    new Request(`${API_URL}/api/v1/${path}`, {
      method: body ? 'POST' : 'GET',
      headers: body ? { 'Content-Type': 'application/json' } : {},
      body: body ? JSON.stringify(body) : undefined,
      signal,
    }),
  );
}

export function toPatch(event: string, data: any): Partial<Turn> {
  if (event === 'stage') return { stage: data.stage };
  if (event === 'warning') return { warning: data.message };
  if (event === 'sql') return { sql: data.sql, tables: data.tables };
  if (event === 'code') return { code: data.code };
  if (event === 'python') return { python: data };
  if (event === 'result') return { result: data };
  if (event === 'chart') return { chart: data };
  if (event === 'assumptions') return { assumptions: data.items };
  if (event === 'answer') return { answer: data.text, followUps: data.follow_ups };
  if (event === 'error') return { error: data.message, sql: data.sql, tables: data.tables, stage: undefined };
  if (event === 'done') return { usage: data, messageId: data.message_id ?? undefined, stage: undefined };
  return {};
}

/** Read a server-sent event stream, calling `onEvent` for each complete event. */
export async function readEvents(response: Response, onEvent: (name: string, data: any) => void) {
  const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = '';
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    buffer += value;
    const blocks = buffer.split('\n\n');
    buffer = blocks.pop()!;
    for (const block of blocks) {
      const name = /^event: (.*)$/m.exec(block)?.[1];
      const data = /^data: (.*)$/m.exec(block)?.[1];
      if (name && data) onEvent(name, JSON.parse(data));
    }
  }
}
