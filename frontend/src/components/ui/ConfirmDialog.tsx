'use client'

import { useCallback, useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { useAuth } from '@/context/AuthContext'
import { canSkipConfirm, setSkipConfirm, shouldAsk, tierFor, type DestructiveAction } from '@/lib/confirmPolicy'
import { HoldToConfirmButton } from '@/components/ui/HoldToConfirmButton'

export interface ConfirmRequest {
  action: DestructiveAction
  title: string
  message: ReactNode
  confirmLabel: string
  /** Hold tier only: the keyboard / no-hold alternative. The user types this text to confirm. */
  phrase?: string
  run: () => Promise<unknown> | void
  onDone?: () => void
}

/**
 * "Are you sure?" for destructive actions.
 *  - confirm tier: dialog with a "Don't ask again for deletions" checkbox (stored per user in this browser).
 *  - hold tier: press-and-hold button plus a type-to-confirm alternative; never offers "don't ask again".
 * Render `dialog` once in the page and call `request(...)` from the delete button.
 */
export function useDestructiveConfirm() {
  const { user } = useAuth()
  const [pending, setPending] = useState<ConfirmRequest | null>(null)
  const [skip, setSkip] = useState(false)
  const [typed, setTyped] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const ref = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  const userId = user?.id

  const execute = useCallback(async (req: ConfirmRequest) => {
    setBusy(true); setError(null)
    try { await req.run(); setPending(null); req.onDone?.() }
    catch (failure) { setError(failure instanceof Error ? failure.message : 'The action could not be confirmed.') }
    finally { setBusy(false) }
  }, [])

  const request = useCallback((req: ConfirmRequest) => {
    if (!shouldAsk(req.action, userId)) { void execute(req); return }
    setSkip(false); setTyped(''); setError(null); setPending(req)
  }, [userId, execute])

  useEffect(() => {
    const el = ref.current
    if (pending && !el?.open) el?.showModal()
    else if (!pending && el?.open) el.close()
  }, [pending])

  const tier = pending ? tierFor(pending.action) : null
  const typedOk = !!pending?.phrase && typed.trim().toLowerCase() === pending.phrase.trim().toLowerCase()
  const confirmNow = () => {
    if (!pending || busy) return
    if (tier === 'confirm' && skip && canSkipConfirm(pending.action)) setSkipConfirm(userId, true)
    void execute(pending)
  }
  const cancel = () => { if (!busy) setPending(null) }

  const dialog = <dialog ref={ref} aria-labelledby={titleId} onCancel={event => { event.preventDefault(); cancel() }} onClose={() => setPending(null)}
    className="w-[calc(100%-2rem)] max-w-md rounded-xl border border-slate-300 p-5 backdrop:bg-slate-950/50">
    {pending && <div className="space-y-4">
      <h2 id={titleId} className="text-lg font-semibold text-slate-900">{pending.title}</h2>
      <div className="break-words text-sm text-slate-700">{pending.message}</div>
      {tier === 'confirm' && <label className="flex items-start gap-2 text-sm text-slate-800">
        <input type="checkbox" checked={skip} onChange={event => setSkip(event.target.checked)} className="mt-0.5" />
        Don&apos;t ask again for deletions
      </label>}
      {tier === 'hold' && pending.phrase && <div className="space-y-2 rounded-lg bg-slate-50 p-3">
        <label htmlFor={titleId + '-phrase'} className="block text-sm text-slate-800">Can&apos;t hold a button? Type <strong className="break-all">{pending.phrase}</strong> to confirm instead.</label>
        <input id={titleId + '-phrase'} value={typed} onChange={event => setTyped(event.target.value)} autoComplete="off"
          className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm" />
        <button type="button" disabled={!typedOk || busy} onClick={confirmNow}
          className="rounded-md border border-red-700 px-3 py-2 text-sm font-semibold text-red-800 disabled:opacity-40">{pending.confirmLabel} (typed)</button>
      </div>}
      {error && <p role="alert" className="text-sm text-red-800">{error}</p>}
      <div className="flex flex-wrap items-start gap-3">
        <button type="button" onClick={cancel} disabled={busy} autoFocus className="rounded-md border border-slate-300 px-4 py-2 text-sm">Cancel</button>
        {tier === 'hold'
          ? <HoldToConfirmButton label={pending.confirmLabel} disabled={busy} onConfirm={confirmNow} />
          : <button type="button" onClick={confirmNow} disabled={busy} className="rounded-md bg-red-700 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">{pending.confirmLabel}</button>}
      </div>
    </div>}
  </dialog>
  return { request, dialog, busy }
}
