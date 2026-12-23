import { ChartPieIcon, DatabaseIcon, MessagesSquareIcon, SettingsIcon, SparklesIcon } from "lucide-react"
import type { NavGroup, NavLink } from "@/kit/shell/types"

export const NAV: NavGroup[] = [
  { label: "Analyze", items: [
    { title: "Datasets", href: "/datasets", icon: DatabaseIcon, shortcut: "d" },
    { title: "Chat", href: "/chat", icon: MessagesSquareIcon, shortcut: "c" },
  ] },
  { label: "Workspace", items: [
    { title: "Usage", href: "/usage", icon: ChartPieIcon, shortcut: "u" },
    { title: "Coming soon", href: "/roadmap", icon: SparklesIcon },
  ] },
]
export const SECONDARY_NAV: NavLink[] = [{ title: "Settings", href: "/settings", icon: SettingsIcon, shortcut: "s" }]
