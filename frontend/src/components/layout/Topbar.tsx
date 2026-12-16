'use client'

import { useEffect, useRef, useState } from 'react'
import { usePathname } from 'next/navigation'
import { Menu, LogOut, RefreshCw } from 'lucide-react'
import { useAuth } from '@/context/AuthContext'
import { PortfolioSwitcher } from '@/components/portfolio/PortfolioSwitcher'
import { findNavItem } from '@/lib/navCatalog'

export function Topbar({ onRefresh, onOpenNavigation }: {
  sidebarWidth?: number; onRefresh?: () => void; onOpenNavigation?: () => void
}) {
  const pathname = usePathname()
  const { user, signOut } = useAuth()
  const [menuOpen, setMenuOpen] = useState(false)
  const menu = useRef<HTMLDivElement>(null)
  const button = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    const click = (event: MouseEvent) => { if (!menu.current?.contains(event.target as Node)) setMenuOpen(false) }
    const key = (event: KeyboardEvent) => { if (event.key === 'Escape' && menuOpen) { setMenuOpen(false); button.current?.focus() } }
    document.addEventListener('mousedown', click)
    document.addEventListener('keydown', key)
    return () => { document.removeEventListener('mousedown', click); document.removeEventListener('keydown', key) }
  }, [menuOpen])
  return <header className="app-topbar fixed right-0 top-0 z-20 flex h-[72px] items-center gap-3 border-b border-slate-200 bg-white px-3 sm:px-5">
    <button type="button" onClick={onOpenNavigation} aria-label="Open navigation" className="shrink-0 rounded-lg p-2 text-slate-700 md:hidden">
      <Menu aria-hidden="true" className="h-5 w-5" />
    </button>
    <p className="hidden min-w-0 truncate font-semibold text-slate-900 sm:block">{findNavItem(pathname)?.label ?? 'P-Insight'}</p>
    <div className="ml-auto flex min-w-0 flex-1 items-center justify-end gap-2">
      <span className="hidden text-xs text-slate-600 lg:block">Uploaded INR</span>
      <PortfolioSwitcher />
      {onRefresh && <button type="button" onClick={onRefresh} aria-label="Reload portfolio" className="rounded-md p-2 text-slate-700"><RefreshCw aria-hidden="true" className="h-4 w-4" /></button>}
      <div ref={menu} className="relative shrink-0">
        <button ref={button} type="button" onClick={() => setMenuOpen(value => !value)} aria-label="Open account menu" aria-expanded={menuOpen}
          className="flex h-9 w-9 items-center justify-center rounded-full bg-indigo-100 text-xs font-bold text-indigo-800">
          {user?.email?.slice(0,2).toUpperCase() ?? 'ME'}
        </button>
        {menuOpen && <div className="absolute right-0 top-11 z-40 w-60 max-w-[calc(100vw-2rem)] rounded-lg border border-slate-200 bg-white p-3 shadow-lg">
          <p className="mb-3 break-all text-xs text-slate-600">{user?.email}</p>
          <button type="button" onClick={() => { setMenuOpen(false); void signOut() }} className="flex w-full items-center gap-2 rounded-md p-2 text-sm text-slate-800 hover:bg-slate-50">
            <LogOut aria-hidden="true" className="h-4 w-4" />Log out
          </button>
        </div>}
      </div>
    </div>
  </header>
}
