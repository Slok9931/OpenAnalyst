"use client"
import { useRouter } from "next/navigation"
import { useEffect } from "react"
import { Shell } from "@/features/shell"
import { useAuthStore } from "@/src/store/authStore"

export default function Layout({ children }: { children: React.ReactNode }) {
  const signedIn = useAuthStore((state) => state.tokens !== null)
  const router = useRouter()
  useEffect(() => { if (!signedIn) router.replace("/login") }, [signedIn, router])
  return signedIn ? <Shell>{children}</Shell> : null
}
