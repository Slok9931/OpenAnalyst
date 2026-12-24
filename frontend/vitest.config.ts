import { fileURLToPath } from "node:url"
import { configDefaults, defineConfig } from "vitest/config"

export default defineConfig({
  test: { exclude: [...configDefaults.exclude, "e2e/**"] }, // Playwright runs those.
  resolve: { alias: { "@": fileURLToPath(new URL("./", import.meta.url)) } },
})
