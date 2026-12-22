import { ChartColumn, FileUp, KeyRound, Table2 } from 'lucide-react';
import { Link } from 'react-router';

import { Button } from '@/components/ui/button';

import { Brand } from '../components/Brand';

const FEATURES = [
  { icon: FileUp, title: 'Upload your file', text: 'Add a spreadsheet or delimited file by dragging it in.' },
  { icon: Table2, title: 'Inspect every row', text: 'Page through the data with each column’s type in view.' },
  { icon: ChartColumn, title: 'Read the profile', text: 'Missing values, distributions, top categories and correlations.' },
  { icon: KeyRound, title: 'Bring your own key', text: 'Connect the model provider you already use.' },
];

// Illustrative figures for the preview panel, not real data.
const SAMPLE = [34, 58, 82, 96, 71, 49, 30, 18];

export function LandingPage() {
  return (
    <div className="flex min-h-screen flex-col">
      <header className="bg-card border-b">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-4">
          <Brand />
          <nav className="flex gap-2">
            <Button variant="ghost" asChild><Link to="/login">Sign in</Link></Button>
            <Button asChild><Link to="/register">Create account</Link></Button>
          </nav>
        </div>
      </header>
      <main className="mx-auto w-full max-w-6xl flex-1 px-4">
        <section className="grid items-center gap-10 py-16 lg:grid-cols-2 lg:py-24">
          <div className="space-y-6">
            <h1 className="text-4xl leading-tight font-semibold tracking-tight sm:text-5xl">
              Understand a dataset before you analyse it
            </h1>
            <p className="text-muted-foreground max-w-prose text-lg">
              OpenAnalyst profiles your file and charts what is in it. Asking questions in plain
              language is in development.
            </p>
            <Button size="lg" asChild><Link to="/register">Create account</Link></Button>
          </div>
          <figure className="bg-card rounded-lg border p-6">
            <figcaption className="text-muted-foreground mb-4 text-sm">
              Example: distribution of order value
            </figcaption>
            <div className="flex h-48 items-end gap-1 border-b" aria-hidden="true">
              {SAMPLE.map((height, i) => (
                <div key={i} className="bg-primary flex-1" style={{ height: `${height}%` }} />
              ))}
            </div>
          </figure>
        </section>
        <ul className="grid gap-8 border-t py-12 sm:grid-cols-2 lg:grid-cols-4">
          {FEATURES.map(({ icon: Icon, title, text }) => (
            <li key={title} className="space-y-2">
              <Icon className="text-primary size-6" />
              <h2 className="font-semibold">{title}</h2>
              <p className="text-muted-foreground text-sm">{text}</p>
            </li>
          ))}
        </ul>
      </main>
    </div>
  );
}
