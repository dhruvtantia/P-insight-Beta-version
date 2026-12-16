'use client'

import { useState } from 'react'
import { ChevronDown } from 'lucide-react'
import { usePortfolios } from '@/hooks/usePortfolios'
import { Menu, MenuItem } from '@/components/ui/Menu'
import { Skeleton } from '@/components/ui/Skeleton'

export function PortfolioSwitcher() {
  const { portfolios, activePortfolioId, loading, busy, error, activate, refetch } = usePortfolios()
  const [actionError, setActionError] = useState<string | null>(null)
  const select = async (value: number) => {
    setActionError(null)
    try { await activate(value) }
    catch { setActionError('The switch could not be confirmed. The saved selection was reloaded.') }
  }
  const active = portfolios.find(portfolio => portfolio.id === activePortfolioId)
  if (loading && portfolios.length === 0) return <div role="status" className="min-w-0 max-w-[220px] flex-1">
    <span className="sr-only">Loading portfolios…</span><Skeleton className="h-[38px] w-full rounded-lg" />
  </div>
  return <div className="relative min-w-0 max-w-[220px] flex-1">
    <Menu label="Active portfolio" align="start" width={260} trigger={(props, open) =>
      <button type="button" {...props} aria-label={'Active portfolio: ' + (active?.name ?? 'none')} aria-expanded={open} data-portfolio-id={activePortfolioId ?? ''}
        disabled={loading || busy || portfolios.length === 0}
        className="flex w-full min-w-0 items-center justify-between gap-2 rounded-lg border border-slate-300 bg-white px-2 py-2 text-sm text-slate-800 disabled:bg-slate-50">
        <span className="truncate">{active?.name ?? (portfolios.length === 0 ? 'No portfolio' : 'Select portfolio')}</span>
        <ChevronDown aria-hidden="true" className="h-4 w-4 shrink-0 text-slate-500" />
      </button>}>
      {portfolios.map(portfolio => <MenuItem key={portfolio.id} data-portfolio-id={portfolio.id} checked={portfolio.id === activePortfolioId} onSelect={() => void select(portfolio.id)}>{portfolio.name}</MenuItem>)}
    </Menu>
    {(actionError || error) && <div role="alert" className="absolute right-0 top-full z-40 mt-2 w-64 max-w-[calc(100vw-2rem)] rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900">
      {actionError ?? error} <button type="button" onClick={() => { setActionError(null); void refetch() }} className="underline">Reload portfolios</button>
    </div>}
  </div>
}
