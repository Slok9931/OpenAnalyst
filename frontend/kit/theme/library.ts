import type { ThemePreset } from "../customizer/presets"
import { GENERATED_PRESETS } from "./library-generated"

/**
 * Eight tweakcn themes (Apache-2.0) that restyle every surface, contrast-fixed
 * by `bin/build-theme-presets.mjs`. A template offers them after its own
 * default: `presets: [myDefault, ...LIBRARY_PRESETS]`. See docs/theming.md.
 */
const panel = (primary: string) => `color-mix(in oklab, ${primary} 38%, black)`

export const LIBRARY_PRESETS: ThemePreset[] = GENERATED_PRESETS.map((preset) => ({
  id: preset.id,
  name: preset.name,
  swatches: preset.swatches,
  radius: preset.radius,
  // The sign-in and landing panel follows the theme too: a deep shade of its primary.
  light: { ...preset.light, "auth-panel": panel(preset.light.primary) },
  dark: { ...preset.dark, "auth-panel": panel(preset.dark.primary) },
}))
