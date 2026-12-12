'use client'

import { useEffect, useState, type FormEvent } from 'react'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { useAuth } from '@/context/AuthContext'

export default function LoginPage() {
  const router = useRouter()
  const { user, loading, configured, localEnabled, notice, canRetrySession, retrySession, signIn, signInLocal } = useAuth()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const localUi = process.env.NODE_ENV === 'development' && process.env.NEXT_PUBLIC_LOCAL_IDENTITY_ENABLED === 'true'
  useEffect(() => { if (!loading && user) router.replace('/dashboard') }, [loading, user, router])

  const submit = async (action: () => Promise<{ error: string | null }>) => {
    if (submitting) return
    setSubmitting(true)
    setError(null)
    try { const result = await action(); setError(result.error); if (!result.error) router.replace('/dashboard') }
    finally { setSubmitting(false) }
  }
  const handleSubmit = (event: FormEvent) => { event.preventDefault(); void submit(() => signIn(email, password)) }

  return <main className="flex min-h-screen items-center justify-center bg-slate-50 px-4 py-8">
    <div className="w-full max-w-sm rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
      <p className="mb-2 text-sm font-semibold text-indigo-700">P-Insight</p>
      <h1 className="text-xl font-semibold text-slate-900">Log in to your portfolio</h1>
      {notice && <p role="status" className="mt-4 rounded-md bg-amber-50 p-3 text-sm text-amber-900">{notice}</p>}
      {canRetrySession && <button type="button" onClick={retrySession} disabled={loading} className="mt-3 text-sm font-semibold text-indigo-700 underline">Retry saved session</button>}
      {error && <p role="alert" className="mt-4 rounded-md bg-red-50 p-3 text-sm text-red-800">{error}</p>}
      {loading ? <p role="status" className="mt-4 text-sm text-slate-600">Checking your session…</p>
        : localUi && localEnabled ? <section aria-label="Local synthetic sign-in" className="mt-5 space-y-3">
          <p className="rounded-md bg-amber-50 p-3 text-sm text-amber-900">Local synthetic test accounts. Use synthetic files only.</p>
          {(['first', 'second'] as const).map((account, index) => <button key={account} type="button" disabled={submitting}
            onClick={() => void submit(() => signInLocal(account))}
            className="w-full rounded-lg bg-indigo-700 px-4 py-3 text-sm font-semibold text-white hover:bg-indigo-800 disabled:opacity-60">
            Sign in as synthetic user {index + 1}
          </button>)}
        </section> : configured ? <form onSubmit={handleSubmit} className="mt-5 space-y-4">
          <div><label htmlFor="email" className="mb-1 block text-sm text-slate-700">Email</label>
            <input id="email" type="email" autoComplete="email" required value={email} onChange={event => setEmail(event.target.value)}
              className="w-full rounded-md border border-slate-400 px-3 py-2" /></div>
          <div><label htmlFor="password" className="mb-1 block text-sm text-slate-700">Password</label>
            <input id="password" type="password" autoComplete="current-password" required value={password} onChange={event => setPassword(event.target.value)}
              className="w-full rounded-md border border-slate-400 px-3 py-2" /></div>
          <button type="submit" disabled={submitting} className="w-full rounded-md bg-indigo-700 px-4 py-3 text-sm font-semibold text-white disabled:opacity-60">
            {submitting ? 'Logging in…' : 'Log in'}
          </button>
        </form> : <p role="status" className="mt-5 text-sm text-slate-600">Sign-in is unavailable. Contact the person who invited you.</p>}
      <Link href="/recover" className="mt-4 block text-sm font-semibold text-indigo-700 underline">Account recovery</Link>
    </div>
  </main>
}
