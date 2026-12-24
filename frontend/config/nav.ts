import { ChartPieIcon, DatabaseIcon, GitCompareArrowsIcon, HouseIcon, LayoutDashboardIcon, SettingsIcon, SigmaIcon } from "lucide-react"
import type { NavGroup, NavLink } from "@/kit/shell/types"

export const NAV: NavGroup[] = [
  { items: [
    { title: "Home", href: "/home", icon: HouseIcon, shortcut: "h" },
    { title: "Datasets", href: "/datasets", icon: DatabaseIcon, shortcut: "d" },
    { title: "Dashboards", href: "/dashboards", icon: LayoutDashboardIcon, shortcut: "b" },
  ] },
  { label: "Tools", items: [
    { title: "Metrics", href: "/metrics", icon: SigmaIcon, shortcut: "e" },
    { title: "Compare models", href: "/compare", icon: GitCompareArrowsIcon, shortcut: "m" },
    { title: "Usage", href: "/usage", icon: ChartPieIcon, shortcut: "u" },
  ] },
]
export const SECONDARY_NAV: NavLink[] = [{ title: "Settings", href: "/settings", icon: SettingsIcon, shortcut: "s" }]
