const BARS = [["West", 92], ["North", 74], ["South", 58], ["East", 41]] as const

/** An illustration of one answer. The figures are examples, not real data. */
export function Preview() {
  return (
    <figure className="w-full rounded-2xl bg-card p-5 text-left text-card-foreground shadow-2xl shadow-black/40">
      <p className="ms-auto w-fit rounded-xl bg-primary px-4 py-2 text-sm text-primary-foreground">Which region sold the most?</p>
      <p className="mt-4 text-sm font-semibold">West leads, followed by North.</p>
      <div className="mt-4 space-y-2.5">
        {BARS.map(([name, width]) => (
          <div key={name} className="flex items-center gap-3 text-xs">
            <span className="w-10 text-muted-foreground">{name}</span>
            <span className="h-5 rounded-e-md bg-primary" style={{ width: `${width * 0.8}%` }} />
          </div>
        ))}
      </div>
      <pre className="mt-4 overflow-x-auto rounded-lg bg-muted p-3 font-mono text-xs">{"SELECT region, SUM(sales) AS total\nFROM data GROUP BY region\nORDER BY total DESC"}</pre>
      <figcaption className="mt-3 text-xs text-muted-foreground">Example answer</figcaption>
    </figure>
  )
}
