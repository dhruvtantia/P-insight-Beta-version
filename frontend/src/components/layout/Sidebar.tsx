'use client'

import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { BarChart3 } from 'lucide-react'
import { useFeatureRegistry } from '@/hooks/useFeatureRegistry'
import { CORE_ROUTES } from '@/lib/coreRoutes'

export function Sidebar({ width = 240, mobile = false, onNavigate }: {
  width?: number; mobile?: boolean; onNavigate?: () => void
}) {
  const pathname = usePathname()
  const { byId } = useFeatureRegistry()
  return <aside id={mobile ? 'mobile-sidebar' : 'primary-sidebar'} style={mobile ? undefined : { width }}
    className={(mobile ? 'relative h-full w-full ' : 'fixed left-0 top-0 z-30 h-screen ') + 'flex flex-col border-r border-slate-800 bg-slate-900 text-slate-200'}>
    <div className="flex h-[72px] shrink-0 items-center gap-3 border-b border-slate-700 px-5">
      <BarChart3 aria-hidden="true" className="h-6 w-6 text-indigo-300" />
      <div><p className="font-semibold text-white">P-Insight</p><p className="text-xs text-slate-300">Portfolio core</p></div>
    </div>
    <nav aria-label="Primary navigation" className="flex-1 space-y-2 overflow-y-auto p-3">
      {CORE_ROUTES.filter(route => {
        const feature = byId.get(route.feature)
        return feature && !['disabled', 'unavailable'].includes(feature.status)
      }).map(route => <Link key={route.href} href={route.href} onClick={onNavigate} aria-current={pathname === route.href ? 'page' : undefined}
        className={'block rounded-lg px-3 py-3 text-sm font-medium ' + (pathname === route.href ? 'bg-indigo-700 text-white' : 'text-slate-200 hover:bg-slate-800')}>
        {route.label}
      </Link>)}
      <Link href="/account" onClick={onNavigate} className="block rounded-lg px-3 py-3 text-sm font-medium text-slate-200 hover:bg-slate-800">Account and privacy</Link>
    </nav>
    <p className="border-t border-slate-700 p-4 text-xs text-slate-300">INR uploaded portfolios</p>
  </aside>
}
