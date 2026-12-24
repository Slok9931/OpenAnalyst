"use client"
import { useQuery } from "@tanstack/react-query"
import { FileSpreadsheetIcon, LayoutDashboardIcon, MessagesSquareIcon, SparklesIcon } from "lucide-react"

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
        <AppShell config={config} badges={{}} home="Home">{children}</AppShell>
      </CommandMenuProvider>
    </ShortcutsProvider>
  )
}
