/**
 * Frontend module contract (docs/architecture.md "Frontend-Modulvertrag").
 *
 * A feature module is `src/modules/<id>/index.ts(x)` with `export default defineModule({...})`.
 * Core areas use the same contract in `src/core/<area>/module.ts(x)`. Folders starting with `_` are ignored.
 * Nothing in the shell has to be edited to add a module.
 */
import type { ComponentType } from 'react'
import type { RouteObject } from 'react-router-dom'
import type { IconName } from '@/core/ui/Icon'

/** Left navigation groups in display order. */
export const NAV_GROUPS = ['overview', 'record', 'measurements', 'medication', 'imaging', 'admin'] as const
export type NavGroup = (typeof NAV_GROUPS)[number]

export interface NavItem {
  id: string
  /** Absolute path, e.g. `/labs` */
  to: string
  /** i18n key with namespace, e.g. `labs:nav.title` */
  label: string
  icon: IconName
  group: NavGroup
  /** Ascending within the group (default 100) */
  order?: number
  /** Match only the exact path (NavLink `end`) */
  end?: boolean
  /** Additional route prefixes which belong to this navigation entry. */
  matchPaths?: string[]
  adminOnly?: boolean
  /** Optional hook for the `.nav-count` badge (e.g. open review items). Must follow the rules of hooks. */
  useCount?: () => { count: number; alert?: boolean } | null
}

export interface QuickCaptureSheetProps {
  personId: string
  onClose: () => void
}

/** Tile on the quick capture screen ("Schnellerfassung", phone PWA). Either navigates or opens a sheet. */
export interface QuickCaptureTile {
  id: string
  label: string // i18n key
  description?: string // i18n key
  icon: IconName
  order?: number
  to?: string
  sheet?: ComponentType<QuickCaptureSheetProps>
  /**
   * Optional hook for a second line under the label (e.g. the last value: "128/82 mmHg · 02.12."). Called once per
   * rendered tile with the active person (`null` = family); must follow the rules of hooks.
   */
  useSubtitle?: (personId: string | null) => string | null
}

/** Props of a review component of one capture kind (review queue in `src/core/capture`). */
export interface CaptureReviewerProps {
  captureId: string
  kind: string
  payload: Record<string, unknown>
  checks: Array<{ item?: string | null; rule: string; status: 'ok' | 'warn' | 'fail'; message: string }>
  onChange: (payload: Record<string, unknown>) => void
  /** JSON pointer of the field that has the focus (Thea `field`, evidence highlight in the source pane) */
  focusedPointer?: string | null
  /** Tell the review page which field the user is looking at (`/items/3/value`) */
  onFocusPointer?: (pointer: string) => void
  /** JSON pointers the human has confirmed so far (stored server-side with the capture) */
  confirmed?: string[]
  /** Applied/discarded captures are shown read-only */
  readOnly?: boolean
}

export interface CaptureReviewer {
  /** Backend CaptureSchema.kind, e.g. `labs.lab_report` */
  kind: string
  component: ComponentType<CaptureReviewerProps>
}

export interface SettingsPanel {
  id: string
  label: string // i18n key
  order?: number
  adminOnly?: boolean
  component: ComponentType
}

export interface DashboardWidgetProps {
  /** Active person, `null` = family view */
  personId: string | null
}

export interface DashboardWidget {
  id: string
  label?: string // i18n key (panel title)
  order?: number
  size?: 'sm' | 'md' | 'lg'
  component: ComponentType<DashboardWidgetProps>
}

/**
 * A way to record something new about one body part, offered on the body page while that part is selected
 * ("Hörtest erfassen" at the ear). Lists stay free of such special entries; the body is where they belong.
 */
export interface BodyAction {
  id: string
  /** Area IDs of the body catalogue (`ear`, `eye` …); an area group (`ent`) counts with its members. */
  areas: string[]
  label: string // i18n key
  icon: IconName
  /** Absolute path of the capture step, e.g. `/procedures?new=hearing` */
  to: string
  order?: number
}

export interface FrontendModule {
  /** Equals the backend plugin name where one exists (`labs`, `vitals` ...) */
  id: string
  nav?: NavItem[]
  /** Contextual navigation while viewing these paths or any of their subpages. */
  areaNav?: {
    path: string
    paths?: string[]
    /** Keep a compact main-navigation rail alongside the area navigation on wide frames. */
    persistent?: boolean
    label: string
    component: ComponentType<{ onNavigate: () => void }>
  }
  /** Children of the app shell; paths relative to `/` (e.g. `labs`, `labs/:code`). Prefer `lazy` routes. */
  routes?: RouteObject[]
  quickCapture?: QuickCaptureTile[]
  captureReviewers?: CaptureReviewer[]
  settingsPanels?: SettingsPanel[]
  dashboardWidgets?: DashboardWidget[]
  bodyActions?: BodyAction[]
}

/** Identity helper for type checking: `export default defineModule({ id: 'labs', ... })` */
export function defineModule(module: FrontendModule): FrontendModule {
  return module
}
