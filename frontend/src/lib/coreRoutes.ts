import type { FeatureId } from '@/types'

export const CORE_ROUTES: Array<{ href: string; label: string; feature: FeatureId }> = [
  { href: '/dashboard', label: 'Dashboard', feature: 'portfolio_core' },
  { href: '/holdings', label: 'Holdings', feature: 'portfolio_core' },
  { href: '/sectors', label: 'Allocation', feature: 'portfolio_core' },
  { href: '/portfolios', label: 'My Portfolios', feature: 'portfolio_core' },
  { href: '/upload', label: 'Upload', feature: 'upload_import' },
]

export function coreRoute(pathname: string) { return CORE_ROUTES.find(route => route.href === pathname) }
