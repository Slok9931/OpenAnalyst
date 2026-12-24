"use client"
import { CheckIcon, ChevronDownIcon } from "lucide-react"
import { useEffect, useId, useRef, useState } from "react"
import { cn } from "@/lib/utils"

type Option = { value: string; label: string; hint?: string }
type Props = { value: string; options: Option[]; onChange: (value: string) => void; label: string; placeholder?: string; className?: string; up?: boolean; quiet?: boolean; input?: React.ComponentProps<"input"> }

/** A listbox dropdown. `quiet` leaves out the box, for use inside another control. With `input`, a combobox that also accepts typed text. */
export function Dropdown({ value, options, onChange, label, placeholder = "Select", className, up, quiet, input }: Props) {
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(-1)
  const [typed, setTyped] = useState(false)
  const root = useRef<HTMLDivElement>(null)
  const id = useId()
  const shown = input && typed ? options.filter((o) => o.label.toLowerCase().includes(value.toLowerCase())) : options
  const current = options.find((o) => o.value === value)
  const show = () => { setTyped(false); setActive(options.findIndex((o) => o.value === value)); setOpen(true) }
  const pick = (next: string) => { onChange(next); setOpen(false) }
  useEffect(() => { if (open) document.getElementById(`${id}-${active}`)?.scrollIntoView({ block: "nearest" }) }, [open, active, id])

  function onKeyDown(e: React.KeyboardEvent) {
    if (e.key === "Escape" || e.key === "Tab") return setOpen(false)
    if (!open) { if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); show() } return }
    const last = shown.length - 1
    const next = { ArrowDown: Math.min(last, active + 1), ArrowUp: Math.max(0, active - 1), Home: 0, End: last }[e.key]
    if (next !== undefined) { e.preventDefault(); setActive(next) }
    else if ((e.key === "Enter" || (!input && e.key === " ")) && shown[active]) { e.preventDefault(); pick(shown[active].value) }
  }
  const aria = { role: "combobox", "aria-label": label, "aria-expanded": open, "aria-controls": id, "aria-activedescendant": open && active >= 0 ? `${id}-${active}` : undefined, onKeyDown }
  const box = "border-input bg-card focus-visible:ring-ring/50 flex h-10 w-full items-center gap-2 rounded-lg border px-3 text-sm outline-none focus-visible:ring-3"

  return (
    <div ref={root} className={cn("relative min-w-0", className)} onBlur={(e) => { if (!root.current?.contains(e.relatedTarget as Node)) setOpen(false) }}>
      {input ? (
        <input {...input} {...aria} autoComplete="off" className={box} value={value} onClick={show}
          onChange={(e) => { onChange(e.target.value); setTyped(true); setActive(-1); setOpen(true) }} />
      ) : (
        <button type="button" {...aria} className={cn(box, "justify-between", quiet && "h-8 border-transparent bg-transparent px-2 text-muted-foreground hover:bg-muted hover:text-foreground")} onClick={() => (open ? setOpen(false) : show())}>
          <span className={cn("truncate", !current && "text-muted-foreground")}>{current?.label ?? placeholder}</span>
          <ChevronDownIcon className={cn("text-muted-foreground size-4 shrink-0 transition-transform", open && "rotate-180")} />
        </button>
      )}
      {open && shown.length > 0 && (
        <ul id={id} role="listbox" aria-label={label} className={cn("bg-popover absolute z-50 max-h-64 w-max max-w-80 min-w-full overflow-auto rounded-xl border p-1 shadow-xl", up ? "bottom-full mb-2" : "top-full mt-2")}>
          {shown.map((o, i) => (
            <li key={o.value} id={`${id}-${i}`} role="option" aria-selected={o.value === value} onMouseDown={(e) => e.preventDefault()} onMouseEnter={() => setActive(i)} onClick={() => pick(o.value)}
              className={cn("flex cursor-pointer items-center gap-3 rounded-lg px-3 py-2 text-sm", i === active && "bg-accent text-accent-foreground")}>
              <span className="min-w-0 flex-1"><span className="block truncate">{o.label}</span>{o.hint && <span className="text-muted-foreground block truncate text-xs">{o.hint}</span>}</span>
              {o.value === value && <CheckIcon className="size-4 shrink-0" />}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
