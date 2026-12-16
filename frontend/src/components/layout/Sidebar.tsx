'use client'

import Link from 'next/link'
import { usePathname } from 'next/navigation'
import {
  BarChart3, BookOpen, Briefcase, Eye, Globe, History, LayoutDashboard, Newspaper, PieChart,
  ShieldAlert, SlidersHorizontal, Sparkles, Table2, Target, Upload, UserCircle, Users,
  type LucideIcon,
} from 'lucide-react'
import { useFeatureRegistry } from '@/hooks/useFeatureRegistry'
import { UTILITY_ROUTES, visibleNavGroups, type NavItem } from '@/lib/navCatalog'

const ICONS: Record<string, LucideIcon> = {
  globe: Globe, dashboard: LayoutDashboard, table: Table2, pie: PieChart, book: BookOpen,
  shield: ShieldAlert, history: History, sliders: SlidersHorizontal, target: Target, users: Users,
  news: Newspaper, eye: Eye, briefcase: Briefcase, upload: Upload, sparkles: Sparkles, user: UserCircle,
}

export function Sidebar({ width = 240, mobile = false, onNavigate }: {
  width?: number; mobile?: boolean; onNavigate?: () => void
}) {
  const pathname = usePathname()
  const { byId } = useFeatureRegistry()
  const link = (item: NavItem) => {
    const Icon = ICONS[item.icon] ?? BarChart3
    const active = pathname === item.href || pathname.startsWith(item.href + '/')
    return <Link key={item.href} href={item.href} onClick={onNavigate} aria-current={active ? 'page' : undefined}
      className={'flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium ' + (active ? 'bg-indigo-700 text-white' : 'text-slate-200 hover:bg-slate-800')}>
      <Icon aria-hidden="true" className="h-4 w-4 shrink-0" />{item.label}
    </Link>
  }
  return <aside id={mobile ? 'mobile-sidebar' : 'primary-sidebar'} style={mobile ? undefined : { width }}
    className={(mobile ? 'relative h-full w-full ' : 'fixed left-0 top-0 z-30 h-screen ') + 'flex flex-col border-r border-slate-800 bg-slate-900 text-slate-200'}>
    <div className="flex h-[72px] shrink-0 items-center gap-3 border-b border-slate-700 px-5">
      <BarChart3 aria-hidden="true" className="h-6 w-6 text-indigo-300" />
      <div><p className="font-semibold text-white">P-Insight</p><p className="text-xs text-slate-300">Portfolio analytics</p></div>
    </div>
    <nav aria-label="Primary navigation" className="flex-1 space-y-4 overflow-y-auto p-3">
      {visibleNavGroups(byId).map(group => <div key={group.label} className="space-y-1">
        <p className="px-3 text-[11px] font-semibold uppercase tracking-wider text-slate-400">{group.label}</p>
        {group.items.map(link)}
      </div>)}
      <div className="space-y-1 border-t border-slate-700 pt-3">{UTILITY_ROUTES.map(link)}</div>
    </nav>
    <p className="border-t border-slate-700 p-4 text-xs text-slate-300">INR uploaded portfolios</p>
  </aside>
}
