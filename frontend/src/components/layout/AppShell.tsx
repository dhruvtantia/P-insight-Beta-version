'use client'

import { SessionSkeleton } from '@/components/ui/PageSkeletons'
import { useState, useEffect, useCallback, useRef, type CSSProperties, type ReactNode } from 'react'
import { usePathname, useRouter } from 'next/navigation'
import { Sidebar } from './Sidebar'
import { Topbar } from './Topbar'
import { CoreFeatureGate } from './CoreFeatureGate'
import { PortfolioProvider } from '@/context/PortfolioContext'
import { AuthProvider, useAuth } from '@/context/AuthContext'
import { PortfoliosProvider } from '@/hooks/usePortfolios'
import { isPublicPath } from '@/lib/publicRoutes'

const DEFAULT_WIDTH = 240
const MIN_WIDTH = 180
const MAX_WIDTH = 340
const WIDTH_KEY = 'p-insight-sidebar-width'

export function AppShell({ children }: { children: ReactNode }) {
  return <AuthProvider><SessionGate>{children}</SessionGate></AuthProvider>
}

function SessionGate({ children }: { children: ReactNode }) {
  const pathname = usePathname()
  const router = useRouter()
  const { user, loading } = useAuth()
  const publicPage = isPublicPath(pathname)
  useEffect(() => { if (!publicPage && !loading && !user) router.replace('/login') }, [publicPage, loading, user, router])
  if (publicPage) return <>{children}</>
  if (loading || !user) return <SessionSkeleton />
  if (pathname === '/account') return <main key={user.id} className="min-h-screen bg-slate-50 px-4 py-8">{children}</main>
  return <CoreFeatureGate key={user.id}>
    <PortfoliosProvider><PortfolioProvider><AuthenticatedCore>{children}</AuthenticatedCore></PortfolioProvider></PortfoliosProvider>
  </CoreFeatureGate>
}

function AuthenticatedCore({ children }: { children: ReactNode }) {
  const pathname = usePathname()
  const [width, setWidth] = useState(DEFAULT_WIDTH)
  const [dragging, setDragging] = useState(false)
  const [navigationOpen, setNavigationOpen] = useState(false)
  const drag = useRef({ x: 0, width: DEFAULT_WIDTH })
  const currentWidth = useRef(width)
  const dialog = useRef<HTMLDialogElement>(null)
  const main = useRef<HTMLElement>(null)
  currentWidth.current = width
  const resize = useCallback((next: number) => {
    const bounded = Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, next))
    setWidth(bounded)
    try { localStorage.setItem(WIDTH_KEY, String(bounded)) } catch { /* optional preference */ }
  }, [])
  useEffect(() => {
    try {
      const saved = Number(localStorage.getItem(WIDTH_KEY))
      if (Number.isFinite(saved) && saved >= MIN_WIDTH && saved <= MAX_WIDTH) setWidth(saved)
    } catch { /* optional preference */ }
  }, [])
  useEffect(() => {
    if (!dragging) return
    const move = (event: MouseEvent) => setWidth(Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, drag.current.width + event.clientX - drag.current.x)))
    const up = () => { setDragging(false); resize(currentWidth.current) }
    window.addEventListener('mousemove', move)
    window.addEventListener('mouseup', up)
    return () => { window.removeEventListener('mousemove', move); window.removeEventListener('mouseup', up) }
  }, [dragging, resize])
  useEffect(() => {
    if (navigationOpen && !dialog.current?.open) dialog.current?.showModal()
    else if (!navigationOpen && dialog.current?.open) dialog.current.close()
  }, [navigationOpen])
  useEffect(() => {
    const frame = requestAnimationFrame(() => main.current?.focus())
    return () => cancelAnimationFrame(frame)
  }, [pathname])

  return <div style={{ '--sidebar-width': width + 'px' } as CSSProperties} className="min-h-screen bg-slate-50">
    <a href="#core-content" className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-2 focus:z-50 focus:rounded focus:bg-white focus:p-3 focus:text-indigo-800">Skip to content</a>
    <div className="hidden md:block"><Sidebar width={width} /></div>
    <div role="separator" aria-label="Resize navigation" aria-orientation="vertical" aria-valuemin={MIN_WIDTH}
      aria-valuemax={MAX_WIDTH} aria-valuenow={width} tabIndex={0}
      onKeyDown={event => { if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') { event.preventDefault(); resize(width + (event.key === 'ArrowLeft' ? -10 : 10)) } }}
      onMouseDown={event => { event.preventDefault(); drag.current = { x: event.clientX, width }; setDragging(true) }}
      style={{ left: width - 3 }} className="fixed top-0 z-40 hidden h-screen w-1.5 cursor-col-resize hover:bg-indigo-300 focus:bg-indigo-400 md:block" />
    <dialog ref={dialog} aria-label="Navigation" onClose={() => setNavigationOpen(false)} onCancel={() => setNavigationOpen(false)}
      className="fixed bottom-0 left-0 top-0 m-0 h-dvh max-h-none w-72 max-w-[85vw] border-0 bg-slate-900 p-0 text-white backdrop:bg-slate-950/50">
      <button type="button" onClick={() => setNavigationOpen(false)} className="m-3 rounded-md border border-slate-400 px-3 py-2 text-sm">Close navigation</button>
      <Sidebar mobile onNavigate={() => setNavigationOpen(false)} />
    </dialog>
    <div className="app-content min-w-0">
      <Topbar onOpenNavigation={() => setNavigationOpen(true)} />
      <main ref={main} id="core-content" tabIndex={-1} className="core-content min-h-screen min-w-0 pt-[72px] outline-none">
        <div className="min-w-0 p-4 sm:p-6">{children}</div>
      </main>
    </div>
  </div>
}
