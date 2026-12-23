'use client';
import { Page, PANEL } from '../components/Page';

const GROUPS = [
  ['Analysis', [['Auto-insights', 'Key findings as soon as you upload.'], ['Data cleaning assistant', 'Suggested fixes that you approve.'], ['Forecasting and statistical tests', 'With plain explanations.'], ['Model comparison', 'One question, side by side.']]],
  ['Sharing', [['Notebook and Python export', 'Take an analysis with you.'], ['Dashboards and report export', 'Pin and arrange charts.'], ['Shareable links', 'Read-only, with expiry.']]],
  ['Data and privacy', [['Database and Google Sheets connectors', 'Read-only sources.'], ['PII masking', 'Hide personal data from models.']]],
] as const;

export function RoadmapPage() {
  return (
    <Page title="Coming soon" description="These features are not available yet.">
      {GROUPS.map(([group, items]) => (
        <section key={group} className="grid gap-3 md:grid-cols-[14rem_1fr]">
          <h2 className="pt-3 font-semibold">{group}</h2>
          <ul className={`${PANEL} divide-y`}>
            {items.map(([name, text]) => (
              <li key={name} className="px-5 py-3.5"><h3 className="font-semibold">{name}</h3><p className="text-muted-foreground text-sm">{text}</p></li>
            ))}
          </ul>
        </section>
      ))}
    </Page>
  );
}
