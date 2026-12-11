'use client'

import Link from 'next/link'
import { useEffect, useRef, useState } from 'react'
import { usePortfolios } from '@/hooks/usePortfolios'
import { DataClassificationBadge } from '@/components/portfolio/DataClassificationBadge'
import { PortfolioRefreshPanel } from '@/components/portfolio/PortfolioRefreshPanel'
import { DurableJobPanel } from '@/components/upload/DurableJobPanel'
import type { PortfolioMeta } from '@/types'
import { useAuth } from '@/context/AuthContext'

export default function PortfoliosPage() {
  const { user } = useAuth()
  const { portfolios, activePortfolioId, loading, busy, error, refetch, activate, rename, remove, create, updatePortfolio } = usePortfolios()
  const [newName, setNewName] = useState('')
  const [editing, setEditing] = useState<number | null>(null)
  const [editedName, setEditedName] = useState('')
  const [refreshing, setRefreshing] = useState<number | null>(null)
  const [viewingJob, setViewingJob] = useState<number | null>(null)
  const [pendingDelete, setPendingDelete] = useState<PortfolioMeta | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const dialog = useRef<HTMLDialogElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const disabled = busy || loading

  useEffect(() => {
    if (pendingDelete && !dialog.current?.open) dialog.current?.showModal()
    else if (!pendingDelete && dialog.current?.open) dialog.current.close()
  }, [pendingDelete])

  const action = async (operation: () => Promise<unknown>, done?: () => void) => {
    setActionError(null)
    try { await operation(); done?.() }
    catch (failure) { setActionError(failure instanceof Error ? failure.message : 'The action could not be confirmed. Reload your saved portfolios.') }
  }

  return <div className="mx-auto max-w-5xl space-y-6">
    <header className="flex flex-wrap items-start justify-between gap-3">
      <div><h1 ref={heading} tabIndex={-1} className="text-xl font-bold text-slate-900">My Portfolios</h1>
        <p className="mt-1 text-sm text-slate-600">Manage saved portfolios, accepted revisions and import progress.</p></div>
      <Link href="/upload?new=1" className="rounded-lg bg-indigo-700 px-4 py-2 text-sm font-semibold text-white">Upload portfolio</Link>
    </header>
    {(error || actionError) && <div role="alert" className="space-y-2 rounded-lg bg-amber-50 p-4 text-sm text-amber-900">
      <p>{actionError ?? error}</p><button type="button" onClick={() => { setActionError(null); void refetch() }} className="underline">Reload saved portfolios</button>
    </div>}
    <form aria-label="Create portfolio" className="card flex flex-wrap items-end gap-3 p-4" onSubmit={event => {
      event.preventDefault()
      void action(() => create(newName), () => setNewName(''))
    }}>
      <div className="min-w-0 flex-1"><label htmlFor="new-portfolio-name" className="mb-1 block text-sm font-medium text-slate-700">New portfolio name</label>
        <input id="new-portfolio-name" value={newName} onChange={event => setNewName(event.target.value)} required maxLength={100}
          className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm" /></div>
      <button type="submit" disabled={disabled} className="rounded-md border border-slate-300 px-4 py-2 text-sm font-semibold text-slate-800 disabled:opacity-50">Create empty portfolio</button>
    </form>
    {loading && <p role="status" className="text-sm text-slate-600">Loading saved portfolios…</p>}
    {!loading && portfolios.length === 0 && <p className="text-sm text-slate-600">No saved portfolios. Create one or upload your holdings.</p>}
    <div className="space-y-4">{portfolios.map(portfolio => <article key={portfolio.id} aria-label={portfolio.name} className="card space-y-4 p-4 sm:p-5">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0"><h2 className="break-words text-lg font-semibold text-slate-900">{portfolio.name}</h2>
          <p className="mt-1 text-sm text-slate-600">{portfolio.num_holdings} holdings · {portfolio.source}
            {portfolio.active_revision_id != null && ' · Revision ' + portfolio.active_revision_id}</p></div>
        {portfolio.id === activePortfolioId && <span className="rounded-full bg-indigo-50 px-3 py-1 text-xs font-semibold text-indigo-800">Active portfolio</span>}
      </header>
      <DataClassificationBadge classification={portfolio.data_classification} />
      {portfolio.upload_filename && <p className="break-all text-xs text-slate-600">Source: {portfolio.upload_filename}</p>}
      {editing === portfolio.id && <form aria-label={'Rename ' + portfolio.name} className="flex flex-wrap gap-3" onSubmit={event => {
        event.preventDefault(); void action(() => rename(portfolio.id, editedName), () => setEditing(null))
      }}>
        <label htmlFor={'rename-' + portfolio.id} className="sr-only">Portfolio name</label>
        <input id={'rename-' + portfolio.id} value={editedName} onChange={event => setEditedName(event.target.value)} required maxLength={100}
          className="min-w-0 flex-1 rounded-md border border-slate-300 px-3 py-2 text-sm" />
        <button type="submit" disabled={disabled} className="rounded-md bg-indigo-700 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">Save name</button>
        <button type="button" onClick={() => setEditing(null)} disabled={disabled} className="text-sm text-slate-700 underline">Cancel rename</button>
      </form>}
      <div className="flex flex-wrap gap-3 text-sm">
        {portfolio.id !== activePortfolioId && <button type="button" disabled={disabled} onClick={() => void action(() => activate(portfolio.id))}
          className="rounded-md border border-slate-300 px-3 py-2 text-slate-800 disabled:opacity-50">Make active</button>}
        <button type="button" disabled={disabled} onClick={() => { setEditedName(portfolio.name); setEditing(portfolio.id) }} className="rounded-md border border-slate-300 px-3 py-2 text-slate-800 disabled:opacity-50">Rename</button>
        {portfolio.is_refreshable && <button type="button" disabled={disabled} onClick={() => setRefreshing(value => value === portfolio.id ? null : portfolio.id)}
          className="rounded-md border border-slate-300 px-3 py-2 text-slate-800 disabled:opacity-50">Refresh from file</button>}
        {portfolio.active_revision_id != null && <button type="button" disabled={disabled} onClick={() => setViewingJob(value => value === portfolio.id ? null : portfolio.id)}
          className="rounded-md border border-slate-300 px-3 py-2 text-slate-800 disabled:opacity-50">View import progress</button>}
        <button type="button" disabled={disabled} onClick={() => { setActionError(null); setPendingDelete(portfolio) }}
          className="rounded-md border border-red-300 px-3 py-2 text-red-800 disabled:opacity-50">Delete</button>
      </div>
      {viewingJob === portfolio.id && <section aria-label="Saved import progress" className="space-y-3">
        <DurableJobPanel ownerId={user?.id ?? ''} portfolioId={portfolio.id} revisionId={portfolio.active_revision_id} />
        <Link href={'/upload?portfolio_id=' + portfolio.id + '&revision_id=' + portfolio.active_revision_id} className="text-sm text-indigo-700 underline">Open saved progress</Link>
      </section>}
      {refreshing === portfolio.id && <PortfolioRefreshPanel portfolio={portfolio} onCancel={() => setRefreshing(null)}
        onSuccess={updated => { updatePortfolio(updated); setRefreshing(null) }} />}
    </article>)}</div>
    <dialog ref={dialog} aria-labelledby="delete-title" onCancel={() => setPendingDelete(null)} onClose={() => setPendingDelete(null)}
      className="w-full max-w-md rounded-xl border border-slate-300 p-5 backdrop:bg-slate-950/50">
      {pendingDelete && <div className="space-y-4">
        <h2 id="delete-title" className="text-lg font-semibold text-slate-900">Delete portfolio?</h2>
        <p className="break-words text-sm text-slate-700">Delete {pendingDelete.name} and its private import records? This cannot be undone.</p>
        {actionError && <p role="alert" className="text-sm text-red-800">{actionError}</p>}
        <div className="flex flex-wrap gap-3">
          <button type="button" disabled={disabled} onClick={() => setPendingDelete(null)} className="rounded-md border px-4 py-2 text-sm">Keep portfolio</button>
          <button type="button" disabled={disabled} onClick={() => void action(() => remove(pendingDelete.id), () => {
            setPendingDelete(null); heading.current?.focus()
          })} className="rounded-md bg-red-700 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">Delete portfolio</button>
        </div>
      </div>}
    </dialog>
  </div>
}
