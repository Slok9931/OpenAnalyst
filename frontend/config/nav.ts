import { ChartPieIcon, DatabaseIcon, GitCompareArrowsIcon, LayoutDashboardIcon, MessagesSquareIcon, SettingsIcon, SigmaIcon } from "lucide-react"
import type { NavGroup, NavLink } from "@/kit/shell/types"

export const NAV: NavGroup[] = [
  { label: "Analyze", items: [
    { title: "Datasets", href: "/datasets", icon: DatabaseIcon, shortcut: "d" },
    { title: "Chat", href: "/chat", icon: MessagesSquareIcon, shortcut: "c" },
    { title: "Compare models", href: "/compare", icon: GitCompareArrowsIcon, shortcut: "m" },
    { title: "Dashboards", href: "/dashboards", icon: LayoutDashboardIcon, shortcut: "b" },
  ] },
  { label: "Workspace", items: [
    { title: "Metrics", href: "/metrics", icon: SigmaIcon, shortcut: "e" },
    { title: "Usage", href: "/usage", icon: ChartPieIcon, shortcut: "u" },
  ] },
]
export const SECONDARY_NAV: NavLink[] = [{ title: "Settings", href: "/settings", icon: SettingsIcon, shortcut: "s" }]
