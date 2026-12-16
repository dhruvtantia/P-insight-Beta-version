'use client'

import Link from 'next/link'
import { useAuth } from '@/context/AuthContext'

export function LandingHeader() {
  const { user, loading } = useAuth()
  return <header className="border-b border-slate-200 bg-white">
    <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-3">
      <Link href="/" className="text-lg font-bold tracking-tight text-slate-900">P-<span className="text-indigo-700">Insight</span></Link>
      <nav aria-label="Account" className="flex items-center gap-2 text-sm font-semibold">
        {loading ? null : user
          ? <Link href="/dashboard" className="rounded-lg bg-slate-900 px-3 py-2 text-white hover:bg-slate-800">Open dashboard</Link>
          : <>
            <Link href="/login" className="rounded-lg px-3 py-2 text-slate-800 hover:bg-slate-100">Sign in</Link>
            <Link href="/signup" className="rounded-lg bg-slate-900 px-3 py-2 text-white hover:bg-slate-800">Create account</Link>
          </>}
      </nav>
    </div>
  </header>
}
