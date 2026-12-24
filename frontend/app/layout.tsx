import type { Metadata } from "next"
import "./globals.css"
import { ThemeProvider } from "@/components/theme-provider"
import { Toaster } from "@/components/ui/toast"
import { TooltipProvider } from "@/components/ui/tooltip"
import { THEME } from "@/config/theme"
import { CustomizerProvider } from "@/kit/customizer/customizer-provider"
import { CustomizerScript } from "@/kit/customizer/customizer-script"
import { QueryProvider } from "@/kit/data/query-provider"
import { ClientGate } from "@/src/providers"

export const metadata: Metadata = { title: { default: "OpenAnalyst", template: "%s | OpenAnalyst" } }

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning className="antialiased font-sans">
      <head><CustomizerScript theme={THEME} /></head>
      <body>
        <ThemeProvider defaultTheme="system">
          <QueryProvider>
            <CustomizerProvider theme={THEME}>
              <TooltipProvider>
                <Toaster><ClientGate>{children}</ClientGate></Toaster>
              </TooltipProvider>
            </CustomizerProvider>
          </QueryProvider>
        </ThemeProvider>
      </body>
    </html>
  )
}
