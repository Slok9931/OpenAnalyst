"use client"
import { useQuery } from "@tanstack/react-query"

import { Logo } from "@/components/brand"
import { NAV, SECONDARY_NAV } from "@/config/nav"
import { CommandMenuProvider } from "@/kit/command/command-menu"
import { AppShell } from "@/kit/shell/app-shell"
import { ShortcutsProvider } from "@/kit/shortcuts/shortcuts"
import { api } from "@/src/api/client"

const LINKS = [...NAV.flatMap((group) => group.items), ...SECONDARY_NAV]

export function Shell({ children }: { children: React.ReactNode }) {
  const me = useQuery({ queryKey: ["me"], queryFn: async () => (await api.GET("/api/v1/auth/me")).data! })
  const email = me.data?.email ?? "Account"
  const config = {
    brand: { name: "OpenAnalyst", logo: Logo },
    nav: NAV,
    secondary: SECONDARY_NAV,
    workspaces: [{ id: "oa", name: "OpenAnalyst", description: "AI data analyst", logo: Logo }],
    user: { name: email.split("@")[0], email },
  }
  return (
    <ShortcutsProvider links={LINKS} extra={[{ keys: ["⌘", "K"], label: "Search and actions" }]}>
      <CommandMenuProvider links={LINKS} actions={[]} description="Jump to a page.">
        <AppShell config={config} badges={{}} home="Datasets">{children}</AppShell>
      </CommandMenuProvider>
    </ShortcutsProvider>
  )
}
