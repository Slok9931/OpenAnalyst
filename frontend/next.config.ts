import type { NextConfig } from "next"

/**
 * Three builds:
 * - `pnpm build`: a regular Next.js app. This is what you deploy.
 * - `STATIC_EXPORT=1 pnpm build`: a static site in `out/` (set BASE_PATH if it lives under a path).
 * - `pnpm build:demo` (DEMO_BUILD=1): the public demo at demo.shadcnstore.com/chronicle, a static
 *   export plus the demo-only pages (`*.demo.tsx`) and the bar that links back to ShadcnStore.
 *
 * `*.further.tsx` (the "Go further" page about the paid templates) is in the demo and in
 * `pnpm dev`, never in `pnpm build`, so the people who use your app never see it.
 */
const isDemoBuild = process.env.DEMO_BUILD === "1"
const isDev = process.env.NODE_ENV === "development"
const isStatic = isDemoBuild || process.env.STATIC_EXPORT === "1"
const basePath = isDemoBuild ? "/chronicle" : (process.env.BASE_PATH ?? "")

// The API's address, when it is not the one the page comes from.
const apiOrigin = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/^(https?:\/\/[^/]+).*$/, "$1")

/** What a page may load. It limits the damage if someone ever gets a script into one. */
const contentSecurityPolicy = [
  "default-src 'self'",
  // Next.js starts each page with inline scripts. Razorpay is used on the Plan page only.
  "script-src 'self' 'unsafe-inline' https://checkout.razorpay.com",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self' data:",
  `connect-src 'self' ${apiOrigin} https://api.razorpay.com https://lumberjack.razorpay.com`,
  "frame-src 'self' https://api.razorpay.com https://checkout.razorpay.com",
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self' https://api.razorpay.com",
  "frame-ancestors 'self'",
].join("; ")

const nextConfig: NextConfig = {
  devIndicators: false,
  turbopack: { root: __dirname },
  // next build type-checks with tsconfig.build.json, which leaves the tests out:
  // vitest is a devDependency, and installs that skip those must still build.
  // Keep `next dev` from writing its own AGENTS.md; docs/ already covers the project.
  agentRules: false,
  pageExtensions: ["tsx", "ts", ...(isDemoBuild ? ["demo.tsx"] : []), ...(isDemoBuild || isDev ? ["further.tsx"] : [])],
  ...(isStatic
    ? {
        output: "export",
        ...(basePath ? { basePath } : {}),
        env: { NEXT_PUBLIC_BASE_PATH: basePath, ...(isDemoBuild ? { NEXT_PUBLIC_DEMO: "1" } : {}) },
        images: { unoptimized: true },
      }
    : {}),
  ...(isStatic || isDev
    ? {}
    : { headers: async () => [{ source: "/:path*", headers: [{ key: "Content-Security-Policy", value: contentSecurityPolicy }] }] }),
  // A small server with only the files it needs, for the Docker image.
  ...(process.env.STANDALONE === "1" ? { output: "standalone" as const } : {}),
}

export default nextConfig
