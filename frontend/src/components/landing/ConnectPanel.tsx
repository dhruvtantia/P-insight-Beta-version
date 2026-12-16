'use client'

import Link from 'next/link'
import { CheckCircle2, Circle, Landmark, Upload } from 'lucide-react'
import { useAuth } from '@/context/AuthContext'
import { landingState } from '@/lib/landingState'
import { cn } from '@/lib/utils'

function Status({ ok, label, value }: { ok: boolean; label: string; value: string }) {
  return <li className="flex items-center justify-between gap-3 py-2 text-sm">
    <span className="flex items-center gap-2 text-slate-700">
      {ok ? <CheckCircle2 className="h-4 w-4 text-emerald-600" aria-hidden /> : <Circle className="h-4 w-4 text-slate-400" aria-hidden />}{label}
    </span>
    <span className={cn('font-medium', ok ? 'text-emerald-800' : 'text-slate-700')}>{value}</span>
  </li>
}

const soon = 'cursor-not-allowed opacity-60'

export function ConnectPanel() {
  const { user, loading } = useAuth()
  // Broker linking is a placeholder: no broker flow exists yet, so it is never linked.
  const state = landingState({ authLoading: loading, signedIn: !!user, brokerLinked: false })
  return <section aria-labelledby="connect-title" className="rounded-2xl border border-slate-200 bg-white p-5 shadow-card sm:p-6">
    <h2 id="connect-title" className="text-lg font-semibold text-slate-900">Get your portfolio in</h2>
    <ul className="mt-3 divide-y divide-slate-100 rounded-lg border border-slate-200 px-3" aria-label="Your connection status">
      <Status ok={state.account === 'signed-in'} label="P-Insight account"
        value={state.account === 'checking' ? 'Checking…' : state.account === 'signed-in' ? 'Signed in' : 'Not signed in'} />
      <Status ok={state.broker === 'linked'} label="Broker"
        value={state.broker === 'linked' ? 'Linked' : state.broker === 'not-linked' ? 'Not linked' : 'Sign in to link'} />
    </ul>

    <div className="mt-5 space-y-3">
      <button type="button" disabled aria-disabled="true" aria-describedby="broker-soon"
        className={cn('flex w-full items-center justify-center gap-2 rounded-lg bg-indigo-700 px-4 py-3 text-sm font-semibold text-white', soon)}>
        <Landmark className="h-4 w-4" aria-hidden />Link Zerodha
        <span className="rounded bg-white/20 px-1.5 py-0.5 text-[11px] font-semibold">Coming soon</span>
      </button>
      <p id="broker-soon" className="text-xs text-slate-600">
        Read-only access to your holdings. P-Insight never places orders. Other Indian brokers will follow.
      </p>
      <Link href="/upload" className="flex w-full items-center justify-center gap-2 rounded-lg border border-slate-300 px-4 py-3 text-sm font-semibold text-slate-800 hover:bg-slate-50">
        <Upload className="h-4 w-4" aria-hidden />Upload a CSV or XLSX instead
      </Link>
    </div>

    <div className="mt-5 border-t border-slate-100 pt-4">
      {state.step === 'checking' ? <p role="status" className="text-sm text-slate-600">Checking your session…</p>
        : user ? <Link href="/dashboard" className="block rounded-lg bg-slate-900 px-4 py-3 text-center text-sm font-semibold text-white hover:bg-slate-800">Open your dashboard</Link>
        : <div className="space-y-2">
          <Link href="/login" className="block rounded-lg bg-slate-900 px-4 py-3 text-center text-sm font-semibold text-white hover:bg-slate-800">Sign in</Link>
          <button type="button" disabled aria-disabled="true"
            className={cn('flex w-full items-center justify-center gap-2 rounded-lg border border-slate-300 px-4 py-3 text-sm font-semibold text-slate-800', soon)}>
            <span className="flex h-4 w-4 items-center justify-center rounded-full border border-slate-400 text-[10px] font-bold" aria-hidden>G</span>
            Continue with Google <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px]">Coming soon</span>
          </button>
          <p className="text-center text-xs text-slate-600">New here? <Link href="/signup" className="font-semibold text-indigo-700 underline">Create an account</Link> (invite-only for now)</p>
        </div>}
    </div>
  </section>
}
