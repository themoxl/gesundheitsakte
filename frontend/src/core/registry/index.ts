/**
 * Module registry: collects every FrontendModule via import.meta.glob.
 *   core areas:      src/core/<area>/module.ts(x)
 *   feature modules: src/modules/<id>/index.ts(x)
 * Folders starting with `_` (e.g. `src/modules/_template`) are ignored.
 */
import { NAV_GROUPS, type FrontendModule, type NavItem } from './types'

export * from './types'

type ModuleExports = { default?: FrontendModule }

export function collectModules(globbed: Record<string, ModuleExports>): FrontendModule[] {
  const seen = new Set<string>()
  const modules: FrontendModule[] = []
  for (const [path, exports] of Object.entries(globbed).sort(([a], [b]) => a.localeCompare(b))) {
    const folder = /\/([^/]+)\/(?:index|module)\.tsx?$/.exec(path)?.[1]
    if (!folder || folder.startsWith('_')) continue
    const module = exports.default
    if (!module) {
      console.warn(`[registry] ${path} has no default export (export default defineModule({...}))`)
      continue
    }
    if (seen.has(module.id)) throw new Error(`[registry] duplicate module id "${module.id}" (${path})`)
    seen.add(module.id)
    modules.push(module)
  }
  return modules
}

const coreGlob = import.meta.glob<ModuleExports>('../*/module.{ts,tsx}', { eager: true })
const featureGlob = import.meta.glob<ModuleExports>('../../modules/*/index.{ts,tsx}', { eager: true })

export const modules: FrontendModule[] = [...collectModules(coreGlob), ...collectModules(featureGlob)]

export interface NavSection {
  group: (typeof NAV_GROUPS)[number]
  items: NavItem[]
}

export function navSections(list: FrontendModule[] = modules, isAdmin = false): NavSection[] {
  const items = list.flatMap((m) => m.nav ?? []).filter((item) => isAdmin || !item.adminOnly)
  return NAV_GROUPS.map((group) => ({
    group,
    items: items.filter((i) => i.group === group).sort((a, b) => (a.order ?? 100) - (b.order ?? 100)),
  })).filter((section) => section.items.length > 0)
}

export const allRoutes = (list: FrontendModule[] = modules) => list.flatMap((m) => m.routes ?? [])
export const allQuickCapture = (list: FrontendModule[] = modules) =>
  list.flatMap((m) => m.quickCapture ?? []).sort((a, b) => (a.order ?? 100) - (b.order ?? 100))
export const allSettingsPanels = (list: FrontendModule[] = modules) =>
  list.flatMap((m) => m.settingsPanels ?? []).sort((a, b) => (a.order ?? 100) - (b.order ?? 100))
export const allDashboardWidgets = (list: FrontendModule[] = modules) =>
  list.flatMap((m) => m.dashboardWidgets ?? []).sort((a, b) => (a.order ?? 100) - (b.order ?? 100))
/** Actions of the modules for a selection on the body page that covers these area IDs. */
export const bodyActionsFor = (areas: readonly string[], list: FrontendModule[] = modules) =>
  list
    .flatMap((m) => m.bodyActions ?? [])
    .filter((action) => action.areas.some((area) => areas.includes(area)))
    .sort((a, b) => (a.order ?? 100) - (b.order ?? 100))
export const captureReviewerFor = (kind: string, list: FrontendModule[] = modules) =>
  list.flatMap((m) => m.captureReviewers ?? []).find((r) => r.kind === kind)
