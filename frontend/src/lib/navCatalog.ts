/**
 * Navigation catalogue. Every page the app ships appears here with the backend
 * feature that gates it; whether it is shown or reachable comes from the feature
 * registry, not from a hard-coded "core" list. Features hidden by design
 * (broker_sync, screener, ai_chat, legacy_frontier) and /debug have no entry.
 */
import type { FeatureHealth, FeatureId } from '@/types'

export interface NavItem {
  href: string
  label: string
  feature: FeatureId
  /** Key resolved to an icon by the Sidebar. */
  icon: string
}

export const NAV_GROUPS: Array<{ label: 'Core' | 'Secondary'; items: NavItem[] }> = [
  {
    label: 'Core',
    items: [
      { href: '/market', label: 'Market', feature: 'market_data', icon: 'globe' },
      { href: '/dashboard', label: 'Dashboard', feature: 'portfolio_core', icon: 'dashboard' },
      { href: '/holdings', label: 'Holdings', feature: 'portfolio_core', icon: 'table' },
      { href: '/sectors', label: 'Allocation', feature: 'portfolio_core', icon: 'pie' },
      { href: '/fundamentals', label: 'Fundamentals', feature: 'fundamentals', icon: 'book' },
      { href: '/risk', label: 'Risk', feature: 'risk_quant', icon: 'shield' },
      { href: '/changes', label: 'Changes', feature: 'history', icon: 'history' },
    ],
  },
  {
    label: 'Secondary',
    items: [
      { href: '/simulate', label: 'Simulate', feature: 'portfolio_core', icon: 'sliders' },
      { href: '/optimize', label: 'Optimize', feature: 'risk_quant', icon: 'target' },
      { href: '/peers', label: 'Peers', feature: 'fundamentals', icon: 'users' },
      { href: '/news', label: 'News', feature: 'news', icon: 'news' },
      { href: '/watchlist', label: 'Watchlist', feature: 'watchlist', icon: 'eye' },
      { href: '/portfolios', label: 'My Portfolios', feature: 'portfolio_core', icon: 'briefcase' },
      { href: '/upload', label: 'Upload', feature: 'upload_import', icon: 'upload' },
      { href: '/advisor', label: 'Advisor', feature: 'advisor', icon: 'sparkles' },
    ],
  },
]

export const UTILITY_ROUTES: NavItem[] = [
  { href: '/account', label: 'Account and privacy', feature: 'portfolio_core', icon: 'user' },
]

export type RouteAvailability = { state: 'available' } | { state: 'unavailable'; reason: string }
type FeatureMap = Map<FeatureId, Pick<FeatureHealth, 'status' | 'reason'>>

const BLOCKED = ['disabled', 'unavailable']

export function findNavItem(pathname: string): NavItem | undefined {
  return [...NAV_GROUPS.flatMap(g => g.items), ...UTILITY_ROUTES]
    .find(item => pathname === item.href || pathname.startsWith(item.href + '/'))
}

export function routeAvailability(
  pathname: string,
  byId: FeatureMap,
  registry: { loading: boolean; error: string | null; stale: boolean },
): RouteAvailability {
  const item = findNavItem(pathname)
  if (!item) return { state: 'unavailable', reason: 'This page is not available in this version.' }
  if (registry.loading) return { state: 'unavailable', reason: 'Checking availability' }
  if (registry.error || registry.stale) {
    return { state: 'unavailable', reason: 'Feature availability could not be verified. Retry before continuing.' }
  }
  const feature = byId.get(item.feature)
  if (!feature) return { state: 'unavailable', reason: 'This feature is not reported by the server.' }
  if (BLOCKED.includes(feature.status)) {
    return { state: 'unavailable', reason: feature.reason ?? 'This feature is currently disabled.' }
  }
  return { state: 'available' }
}

export function visibleNavGroups(byId: FeatureMap): typeof NAV_GROUPS {
  return NAV_GROUPS
    .map(group => ({
      ...group,
      items: group.items.filter(item => {
        const feature = byId.get(item.feature)
        return feature !== undefined && !BLOCKED.includes(feature.status)
      }),
    }))
    .filter(group => group.items.length > 0)
}
