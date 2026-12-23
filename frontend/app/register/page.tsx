"use client"
import { useRouter } from "next/navigation"
import { useEffect } from "react"
import { RegisterPage } from "@/src/views/AuthPages"
import { useAuthStore } from "@/src/store/authStore"

export default function Page() {
  const signedIn = useAuthStore((state) => state.tokens !== null)
  const router = useRouter()
  useEffect(() => { if (signedIn) router.replace("/datasets") }, [signedIn, router])
  return <RegisterPage />
}
