"use client"
import { useQuery } from "@tanstack/react-query"
import { FileSpreadsheetIcon, InfoIcon, LayoutDashboardIcon, MessagesSquareIcon, SparklesIcon } from "lucide-react"
import Link from "next/link"
import { useEffect, useRef } from "react"

import { Logo } from "@/components/brand"
import { NAV, SECONDARY_NAV } from "@/config/nav"
import { CommandMenuProvider, type CommandSearchResult } from "@/kit/command/command-menu"
import { AppShell } from "@/kit/shell/app-shell"
import { ShortcutsProvider } from "@/kit/shortcuts/shortcuts"
import { api } from "@/src/api/client"
import { PLAN_PATH } from "@/src/components/UpgradeNotice"
import { useBilling } from "@/src/hooks/useBilling"
import { useConversations } from "@/src/hooks/useConversations"
import { useDashboards } from "@/src/hooks/useDashboards"
import { useDatasets } from "@/src/hooks/useDatasets"

const LINKS = [...NAV.flatMap((group) => group.items), ...SECONDARY_NAV]
const RECENT = 5

function DemoNotice({ until }: { until: string }) {
  const box = useRef<HTMLElement>(null)
  // The chat fills the window, so it has to know how much of it this takes.
  useEffect(() => {
    const root = document.documentElement.style
    const watch = new ResizeObserver(([entry]) => root.setProperty("--notice", `calc(${entry.borderBoxSize[0].blockSize}px + 1.5rem)`))
    watch.observe(box.current!)
    return () => { watch.disconnect(); root.removeProperty("--notice") }
  }, [])
  const end = new Date(until).toLocaleString(undefined, { weekday: "long", hour: "numeric", minute: "2-digit" })
  return (
    <aside ref={box} aria-label="About this demo" className="mx-auto flex w-full max-w-6xl items-start gap-3 rounded-lg border bg-accent px-4 py-2 text-sm text-accent-foreground">
      <InfoIcon className="mt-0.5 size-4 shrink-0" />
      <p>
        <strong>Demo with made-up data.</strong> Simple rules answer here, not a language model.{" "}
        <Link href="/settings?tab=providers" className="font-medium underline underline-offset-2">Add your own key</Link> for real answers. Ends {end}.
      </p>
    </aside>
  )
}

export function Shell({ children }: { children: React.ReactNode }) {
  const me = useQuery({ queryKey: ["me"], queryFn: async () => (await api.GET("/api/v1/auth/me")).data! })
  const datasets = useDatasets().data?.items ?? []
  const dashboards = useDashboards().data ?? []
  const onFree = useBilling().data?.plan === "free"
  const conversations = useConversations(undefined, 20).data ?? []

  const email = me.data?.email ?? "Account"
  const recent = datasets.slice(0, RECENT).map((d) => ({ title: d.name, href: `/datasets/${d.id}`, icon: FileSpreadsheetIcon }))
  const config = {
    brand: { name: "OpenAnalyst", logo: Logo },
    nav: recent.length ? [NAV[0], { label: "Recent datasets", items: recent }, ...NAV.slice(1)] : NAV,
    secondary: onFree ? [{ title: "Upgrade to Pro", href: PLAN_PATH, icon: SparklesIcon }, ...SECONDARY_NAV] : SECONDARY_NAV,
    workspaces: [{ id: "oa", name: "OpenAnalyst", description: "AI data analyst", logo: Logo }],
    user: { name: email.split("@")[0], email },
  }

  const search = async (text: string): Promise<CommandSearchResult[]> =>
    [
      ...datasets.map((d) => ({ id: d.id, title: d.name, href: `/datasets/${d.id}`, group: "Datasets", icon: FileSpreadsheetIcon })),
      ...dashboards.map((d) => ({ id: d.id, title: d.name, href: `/dashboards/${d.id}`, group: "Dashboards", icon: LayoutDashboardIcon })),
      ...conversations.filter((c) => c.dataset_id).map((c) => ({ id: c.id, title: c.title, href: `/datasets/${c.dataset_id}?c=${c.id}`, group: "Conversations", icon: MessagesSquareIcon })),
    ].filter((item) => item.title.toLowerCase().includes(text.trim().toLowerCase()))

  return (
    <ShortcutsProvider links={LINKS} extra={[{ keys: ["⌘", "K"], label: "Search and actions" }]}>
      <CommandMenuProvider links={LINKS} actions={[]} search={search} description="Find a dataset, dashboard or conversation, or jump to a page.">
        <AppShell config={config} badges={{}} home="Home">{me.data?.expires_at && <DemoNotice until={me.data.expires_at} />}{children}</AppShell>
      </CommandMenuProvider>
    </ShortcutsProvider>
  )
}
