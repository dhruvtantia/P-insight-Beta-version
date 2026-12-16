'use client'

import Link from 'next/link'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useAuth } from '@/context/AuthContext'
import { accountApi, ApiError, type AccountRequest } from '@/services/api'
import { accountCommand, acknowledgeAccountCommand } from '@/lib/accountCommands'
import { getSkipConfirm, setSkipConfirm } from '@/lib/confirmPolicy'
import { HoldToConfirmButton } from '@/components/ui/HoldToConfirmButton'

const button = 'rounded-md bg-indigo-700 px-4 py-2 font-semibold text-white disabled:opacity-60'
export default function AccountPage() {
  const { user, signOut } = useAuth()
  const [rows, setRows] = useState<AccountRequest[]>([])
  const [enabled, setEnabled] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [confirmed, setConfirmed] = useState(false)
  const [poll, setPoll] = useState(0)
  const [skipDeleteConfirm, setSkipDeleteConfirm] = useState(false)
  useEffect(() => { setSkipDeleteConfirm(getSkipConfirm(user?.id)) }, [user?.id])
  const [loaded, setLoaded] = useState(false)
  const active = useRef(true)
  useEffect(() => { active.current = true; return () => { active.current = false } }, [])
  const failure = (error: unknown) => error instanceof ApiError ? error.friendlyMessage : 'The command could not be saved. Enable session storage and retry.'
  useEffect(() => {
    let disposed = false
    let timer: ReturnType<typeof setTimeout> | undefined
    let attempts = 0
    const load = async () => {
      try {
        const [capabilities, requests] = await Promise.all([accountApi.capabilities(), accountApi.list()])
        if (disposed) return
        setEnabled(capabilities.fulfillment_enabled === true)
        setRows(requests); setLoaded(true); setError(null)
        if (requests.some(row => ['pending', 'processing'].includes(row.status))) {
          if (++attempts >= 80) { setError('Requests are still pending. Check again to resume status checks.'); return }
          timer = setTimeout(() => void load(), Math.min(30_000, 1000 * 1.5 ** Math.min(attempts, 9)))
        }
      } catch (error) { if (!disposed) setError(failure(error)) }
    }
    void load()
    return () => { disposed = true; clearTimeout(timer) }
  }, [poll])
  const submit = useCallback(async (kind: 'export' | 'delete', retryId?: number) => {
    if (!user || busy || !enabled) return
    setBusy(true); setError(null)
    const operation = retryId ? 'retry:' + retryId : 'create:' + kind
    try {
      const command = accountCommand(user.id, operation)
      const result = retryId ? await accountApi.retry(retryId, command) : await accountApi.create(kind, command)
      if (!active.current) return
      acknowledgeAccountCommand(user.id, operation, command)
      setRows(previous => [...previous.filter(row => row.id !== result.id), result])
      if (kind === 'delete') await signOut()
      else setPoll(value => value + 1)
    } catch (error) { if (active.current) setError(failure(error)) }
    finally { if (active.current) setBusy(false) }
  }, [user, busy, enabled, signOut])
  const download = async (id: number) => {
    if (busy) return
    setBusy(true); setError(null)
    try {
      const blob = await accountApi.download(id)
      if (!active.current) return
      const url = URL.createObjectURL(blob)
      const anchor = document.createElement('a'); anchor.href = url; anchor.download = 'account-export.zip'
      anchor.click(); setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (error) { if (active.current) setError(failure(error)) }
    finally { if (active.current) setBusy(false) }
  }
  return <div className="mx-auto max-w-2xl space-y-6 text-slate-900">
    <header className="flex flex-wrap items-center justify-between gap-4"><h1 className="text-2xl font-semibold">Account and privacy</h1>
      <Link href="/dashboard" className="font-semibold text-indigo-700 underline">Dashboard</Link>
      <button type="button" onClick={() => void signOut()} className="text-indigo-700 underline">Log out</button></header>
    <p className="text-sm">Signed in as {user?.email ?? 'your invited account'}. These controls remain available when portfolio features are unavailable.</p>
    {error && <p role="alert" className="rounded-md bg-red-50 p-3 text-red-800">{error} Unconfirmed commands keep the same request key when retried.</p>}
    {!loaded && !error && <p role="status">Loading account requests…</p>}
    {loaded && !enabled && <p role="status">Account fulfillment is unavailable in this environment. No export or deletion will be claimed as complete.</p>}
    <section className="space-y-3 rounded-lg border border-slate-300 bg-white p-4"><h2 className="text-lg font-semibold">Export your data</h2>
      <p className="text-sm">Create a private ZIP containing your portfolio records and available original files. Downloads expire after 24 hours.</p>
      <button type="button" disabled={busy || !enabled} onClick={() => void submit('export')} className={button}>Request export</button>
    </section>
    <section className="space-y-3 rounded-lg border border-slate-300 bg-white p-4"><h2 className="text-lg font-semibold">Delete your account data</h2>
      <p className="text-sm">This cannot be undone. A request signs you out; the worker removes your data. A minimal disabled identity and erasure record remain to prevent restoration. Acceptance is not confirmation of completed deletion.</p>
      <label className="flex items-start gap-2 text-sm"><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} className="mt-1" />I understand deletion is irreversible.</label>
      <HoldToConfirmButton label="Request deletion and sign out" disabled={busy || !enabled || !confirmed} onConfirm={() => void submit('delete')} />
      <p className="text-xs text-slate-600">Keyboard: hold Space or Enter on the button. Turn on the checkbox first.</p>
    </section>
    <section className="space-y-3 rounded-lg border border-slate-300 bg-white p-4"><h2 className="text-lg font-semibold">Confirmations</h2>
      <label className="flex items-start gap-2 text-sm"><input type="checkbox" checked={!skipDeleteConfirm} onChange={event => { setSkipDeleteConfirm(!event.target.checked); setSkipConfirm(user?.id, !event.target.checked) }} className="mt-1" />
        Ask &quot;Are you sure?&quot; before removing items such as watchlist stocks.</label>
      <p className="text-xs text-slate-600">Deleting a portfolio or your account data always needs press-and-hold, whatever this is set to. This choice is stored in this browser and cleared when you sign out.</p>
    </section>
    <section className="space-y-3"><h2 className="text-lg font-semibold">Requests</h2>
      <button type="button" disabled={busy} onClick={() => setPoll(value => value + 1)} className="font-semibold text-indigo-700 underline">Check request status</button>
      {loaded && rows.length === 0 && <p>No account requests.</p>}
      <ul className="space-y-3">{rows.map(row => <li key={row.id} className="rounded-lg border border-slate-300 bg-white p-4">
        <p>Request {row.id}: {row.kind} — <strong>{row.status}</strong></p>
        <p className="text-sm">Attempts: {row.attempts}{row.reason ? ` · ${row.reason.replaceAll('_', ' ')}` : ''}</p>
        {row.kind === 'export' && row.status === 'complete' && <button type="button" disabled={busy} onClick={() => void download(row.id)} className="mt-2 font-semibold text-indigo-700 underline">Download export {row.id}</button>}
        {row.status === 'failed' && row.kind !== 'recovery' && <button type="button" disabled={busy || !enabled || (row.kind === 'delete' && !confirmed)} onClick={() => void submit(row.kind as 'export' | 'delete', row.id)} className="mt-2 font-semibold text-indigo-700 underline">Retry request {row.id}</button>}
      </li>)}</ul>
    </section>
    <Link href="/recover" className="block font-semibold text-indigo-700 underline">Account recovery</Link>
  </div>
}
