'use client'

import { useId, useState } from 'react'
import { usePortfolios } from '@/hooks/usePortfolios'

export function PortfolioSwitcher() {
  const { portfolios, activePortfolioId, loading, busy, error, activate, refetch } = usePortfolios()
  const [actionError, setActionError] = useState<string | null>(null)
  const id = useId()
  const select = async (value: string) => {
    setActionError(null)
    try { await activate(Number(value)) }
    catch { setActionError('The switch could not be confirmed. The saved selection was reloaded.') }
  }
  return <div className="relative min-w-0 max-w-[220px] flex-1">
    <label htmlFor={id} className="sr-only">Active portfolio</label>
    <select id={id} value={activePortfolioId ?? ''} disabled={loading || busy || portfolios.length === 0}
      onChange={event => void select(event.target.value)}
      className="w-full min-w-0 truncate rounded-lg border border-slate-300 bg-white px-2 py-2 text-sm text-slate-800 disabled:bg-slate-50">
      {loading ? <option value={activePortfolioId ?? ''}>Loading portfolios…</option> : portfolios.length === 0
        ? <option value="">No portfolio</option> : portfolios.map(portfolio => <option key={portfolio.id} value={portfolio.id}>{portfolio.name}</option>)}
    </select>
    {(actionError || error) && <div role="alert" className="absolute right-0 top-full z-40 mt-2 w-64 max-w-[calc(100vw-2rem)] rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900">
      {actionError ?? error} <button type="button" onClick={() => { setActionError(null); void refetch() }} className="underline">Reload portfolios</button>
    </div>}
  </div>
}
