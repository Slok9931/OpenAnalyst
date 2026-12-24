"use client"
import { useRouter } from "next/navigation"
import { useEffect } from "react"

/** Asking moved into each dataset. This keeps old links working. */
export default function ChatRedirect() {
  const router = useRouter()
  useEffect(() => {
    const dataset = new URLSearchParams(window.location.search).get("dataset")
    router.replace(dataset ? `/datasets/${encodeURIComponent(dataset)}` : "/home")
  }, [router])
  return null
}
