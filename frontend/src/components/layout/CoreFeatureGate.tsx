'use client'

import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { useFeatureRegistry } from '@/hooks/useFeatureRegistry'
import { useAuth } from '@/context/AuthContext'
import { coreRoute } from '@/lib/coreRoutes'

export function CoreFeatureGate({ children }: { children: React.ReactNode }) {
  const pathname = usePathname()
  const { signOut } = useAuth()
  const registry = useFeatureRegistry()
  const route = coreRoute(pathname)
  const feature = route ? registry.byId.get(route.feature) : null
  const unavailable = !route || registry.error || registry.stale
    || (!registry.loading && (!feature || ['disabled', 'unavailable'].includes(feature.status)))
  if (unavailable || registry.loading) return <main className="mx-auto max-w-xl space-y-4 px-4 py-12">
    <h1 className="text-xl font-semibold text-slate-900">{registry.loading && route ? 'Checking availability' : 'Feature unavailable'}</h1>
    <p role={registry.error ? 'alert' : 'status'} className="text-sm text-slate-700">
      {!route ? 'This page is deferred from the working core. Use your dashboard, holdings or uploads.'
        : registry.error || registry.stale ? 'Feature availability could not be verified. Retry before continuing.'
        : registry.loading ? 'Checking which core features are available…' : feature?.reason ?? 'This core feature is currently disabled.'}
    </p>
    <div className="flex flex-wrap gap-4 text-sm">
      {route && <button type="button" onClick={() => void registry.refetch()} className="font-semibold text-indigo-700 underline">Retry availability</button>}
      <Link href="/account" className="font-semibold text-indigo-700 underline">Account and privacy</Link>
      <Link href="/dashboard" className="font-semibold text-indigo-700 underline">Dashboard</Link>
      <button type="button" onClick={() => void signOut()} className="text-slate-700 underline">Log out</button>
    </div>
  </main>
  return <>{children}</>
}
