'use client'

import { usePathname } from 'next/navigation'
import { Menu as MenuIcon, LogOut, RefreshCw } from 'lucide-react'
import { useAuth } from '@/context/AuthContext'
import { PortfolioSwitcher } from '@/components/portfolio/PortfolioSwitcher'
import { findNavItem } from '@/lib/navCatalog'
import { Menu, MenuItem } from '@/components/ui/Menu'

export function Topbar({ onRefresh, onOpenNavigation }: {
  sidebarWidth?: number; onRefresh?: () => void; onOpenNavigation?: () => void
}) {
  const pathname = usePathname()
  const { user, signOut } = useAuth()
  return <header className="app-topbar fixed right-0 top-0 z-20 flex h-[72px] items-center gap-3 border-b border-slate-200 bg-white px-3 sm:px-5">
    <button type="button" onClick={onOpenNavigation} aria-label="Open navigation" className="shrink-0 rounded-lg p-2 text-slate-700 md:hidden">
      <MenuIcon aria-hidden="true" className="h-5 w-5" />
    </button>
    <p className="hidden min-w-0 truncate font-semibold text-slate-900 sm:block">{findNavItem(pathname)?.label ?? 'P-Insight'}</p>
    <div className="ml-auto flex min-w-0 flex-1 items-center justify-end gap-2">
      <span className="hidden text-xs text-slate-600 lg:block">Uploaded INR</span>
      <PortfolioSwitcher />
      {onRefresh && <button type="button" onClick={onRefresh} aria-label="Reload portfolio" className="rounded-md p-2 text-slate-700"><RefreshCw aria-hidden="true" className="h-4 w-4" /></button>}
      <Menu label="Account" align="end" width={240} trigger={(props, open) =>
        <button type="button" {...props} aria-label="Open account menu" aria-expanded={open}
          className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-indigo-100 text-xs font-bold text-indigo-800">
          {user?.email?.slice(0,2).toUpperCase() ?? 'ME'}
        </button>}>
        <p className="break-all px-3 py-2 text-xs text-slate-600">{user?.email}</p>
        <MenuItem onSelect={() => void signOut()}><span className="flex items-center gap-2"><LogOut aria-hidden="true" className="h-4 w-4" />Log out</span></MenuItem>
      </Menu>
    </div>
  </header>
}
