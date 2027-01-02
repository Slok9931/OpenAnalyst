"use client"
import Link from "next/link"
import { useRouter } from "next/navigation"
import { useEffect } from "react"
import { useQuery } from "@tanstack/react-query"
import { DatabaseIcon, KeyRoundIcon, MessagesSquareIcon } from "lucide-react"
import { Logo } from "@/components/brand"
import { Preview } from "@/components/preview"
import { api } from "@/src/api/client"
import { useAuthStore } from "@/src/store/authStore"

const STEPS = [
  [DatabaseIcon, "Upload a file", "Add CSV, TSV, Excel, JSON or Parquet. Column types and missing values are profiled for you."],
  [KeyRoundIcon, "Connect your model", "Use a key from the provider you already pay for, or a local model."],
  [MessagesSquareIcon, "Ask and check", "Read the answer, then inspect, edit and re-run the SQL."],
] as const

export default function Landing() {
  const signedIn = useAuthStore((state) => state.tokens !== null)
  const router = useRouter()
  useEffect(() => { if (signedIn) router.replace("/home") }, [signedIn, router])
  const options = useQuery({
    queryKey: ['sign-in-options'],
    queryFn: async ({ signal }) => (await api.GET('/api/v1/auth/options', { signal })).data!,
  }).data
  const registrationOpen = options?.registration !== false
  return (
    <div className="min-h-svh bg-background">
      <main>
      <div className="relative overflow-hidden bg-auth-panel text-auth-panel-foreground">
        <Logo className="pointer-events-none absolute inset-e-40 -bottom-32 w-4xl text-white/4" />
        <header className="relative mx-auto flex h-20 max-w-6xl items-center justify-between px-5">
          <span className="flex items-center gap-2.5 text-lg font-bold"><Logo className="w-11" />OpenAnalyst</span>
          <nav className="flex items-center gap-5 text-sm font-medium">
            <Link href="/login" className="hover:underline">Sign in</Link>
            {registrationOpen && <Link href="/register" className="rounded-lg bg-auth-panel-foreground px-4 py-2 text-auth-panel hover:opacity-90">Create account</Link>}
          </nav>
        </header>
        <section className="relative mx-auto grid max-w-6xl items-center gap-12 px-5 py-14 lg:grid-cols-[1.1fr_1fr] lg:py-24">
          <div>
            <h1 className="text-5xl leading-[1.05] font-bold sm:text-6xl">Ask your spreadsheet a question.</h1>
            <p className="mt-6 max-w-md text-lg opacity-75">Get an answer, a chart and the query behind it, using your own model key.</p>
            <Link href={registrationOpen ? "/register" : "/login"} className="mt-8 inline-block rounded-xl bg-auth-panel-foreground px-6 py-3.5 font-semibold text-auth-panel hover:opacity-90">{registrationOpen ? "Upload your first file" : "Sign in"}</Link>
          </div>
          <Preview />
        </section>
      </div>
      <section className="mx-auto max-w-6xl px-5 py-20">
        <h2 className="text-3xl font-bold tracking-tight">From file to answer</h2>
        <ol className="mt-10 grid gap-10 md:grid-cols-3">
          {STEPS.map(([Icon, title, text], i) => (
            <li key={title} className="border-t-2 border-primary pt-5">
              <div className="flex items-center justify-between"><Icon className="size-6 text-primary" /><span className="text-sm text-muted-foreground">Step {i + 1}</span></div>
              <h3 className="mt-4 text-lg font-semibold">{title}</h3>
              <p className="mt-2 text-muted-foreground">{text}</p>
            </li>
          ))}
        </ol>
      </section>
      </main>
      <footer className="border-t py-8 text-center text-sm text-muted-foreground">OpenAnalyst, your AI data analyst.</footer>
    </div>
  )
}
