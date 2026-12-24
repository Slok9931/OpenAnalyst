import type { Metadata } from "next"
import { SharedPage } from "@/src/views/SharedPage"

export const metadata: Metadata = {
  title: "Shared dashboard | OpenAnalyst",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
}

export default function Page() {
  return <SharedPage />
}
