"use client"
import { SidebarMenu, SidebarMenuButton, SidebarMenuItem } from "@/components/ui/sidebar"
import { Link } from "../framework"
import type { Workspace } from "./types"

export function WorkspaceSwitcher({ workspaces }: { workspaces: Workspace[]; labels?: { group: string; add: string } }) {
  const { name, description, logo: Mark } = workspaces[0]
  return (
    <SidebarMenu>
      <SidebarMenuItem>
        <SidebarMenuButton size="lg" render={<Link href="/datasets" />}>
          <Mark className="h-6! w-10! shrink-0 group-data-[collapsible=icon]:w-8!" />
          <span className="grid leading-tight">
            <span className="font-semibold">{name}</span>
            <span className="text-xs opacity-70">{description}</span>
          </span>
        </SidebarMenuButton>
      </SidebarMenuItem>
    </SidebarMenu>
  )
}
