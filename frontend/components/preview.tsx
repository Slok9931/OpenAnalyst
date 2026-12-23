const BARS = [["West", 92], ["North", 74], ["South", 58], ["East", 41]] as const

/** An illustration of one answer. The figures are examples, not real data. */
export function Preview() {
  return (
    <figure className="w-full rounded-2xl bg-white p-5 text-left text-[#0b1730] shadow-2xl shadow-black/40">
      <p className="ms-auto w-fit rounded-xl bg-[#01183f] px-4 py-2 text-sm text-white">Which region sold the most?</p>
      <p className="mt-4 text-sm font-semibold">West leads, followed by North.</p>
      <div className="mt-4 space-y-2.5">
        {BARS.map(([name, width]) => (
          <div key={name} className="flex items-center gap-3 text-xs">
            <span className="w-10 text-[#55627d]">{name}</span>
            <span className="h-5 rounded-e-md bg-[#2456c7]" style={{ width: `${width * 0.8}%` }} />
          </div>
        ))}
      </div>
      <pre className="mt-4 overflow-x-auto rounded-lg bg-[#f3f5fa] p-3 font-mono text-xs">{"SELECT region, SUM(sales) AS total\nFROM data GROUP BY region\nORDER BY total DESC"}</pre>
      <figcaption className="mt-3 text-xs text-[#55627d]">Example answer</figcaption>
    </figure>
  )
}
