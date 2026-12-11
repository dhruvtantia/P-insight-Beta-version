'use client'

import { createContext, useContext, useState, useEffect, useCallback, useRef, type ReactNode } from 'react'
import { portfolioApi, ApiError } from '@/services/api'
import { useDataModeStore } from '@/store/dataModeStore'
import { usePortfolios } from '@/hooks/usePortfolios'
import type { Holding, PortfolioSummary, SectorAllocation, PortfolioInsight, RiskSnapshot,
  FundamentalsSummary, PortfolioBundleMeta, PortfolioFullResponse } from '@/types'

export interface PortfolioContextValue {
  holdings: Holding[]
  summary: PortfolioSummary | null
  sectors: SectorAllocation[]
  riskSnapshot: RiskSnapshot | null
  fundamentalsSummary: FundamentalsSummary | null
  meta: PortfolioBundleMeta | null
  insights: PortfolioInsight[]
  loading: boolean
  error: string | null
  stale: boolean
  refetch: () => void
}

const PortfolioContext = createContext<PortfolioContextValue | null>(null)

export function PortfolioProvider({ children }: { children: ReactNode }) {
  const { mode } = useDataModeStore()
  const selection = usePortfolios()
  const refreshSelection = selection.refetch
  const active = selection.portfolios.find(item => item.id === selection.activePortfolioId)
  const portfolioId = selection.activePortfolioId
  const revisionId = active?.active_revision_id ?? null
  const scope = [mode, portfolioId, revisionId].join(':')
  const [result, setResult] = useState<{ scope: string; data: PortfolioFullResponse } | null>(null)
  const [status, setStatus] = useState<{ scope: string; loading: boolean; error: string | null } | null>(null)
  const requestId = useRef(0)

  useEffect(() => {
    const request = ++requestId.current
    if (!selection.loaded || selection.loading || selection.busy) return
    let disposed = false
    setStatus({ scope, loading: true, error: null })
    const read = async () => {
      try {
        const data = await portfolioApi.getPortfolioFull(mode, mode === 'uploaded' && portfolioId !== null
          ? { portfolioId, ...(revisionId !== null ? { revisionId } : {}) } : undefined)
        if (disposed || request !== requestId.current) return
        if (mode === 'uploaded' && portfolioId !== null && (data.meta?.portfolio_id !== portfolioId
          || (revisionId !== null && data.meta?.revision_id !== revisionId))) throw new Error('Saved selection changed')
        setResult({ scope, data })
        setStatus({ scope, loading: false, error: null })
      } catch (failure) {
        if (disposed || request !== requestId.current) return
        setStatus({ scope, loading: false, error: failure instanceof ApiError ? failure.friendlyMessage
          : 'The saved portfolio changed. Reload your portfolios and try again.' })
      }
    }
    void read()
    return () => { disposed = true }
  }, [mode, portfolioId, revisionId, scope, selection.loaded, selection.loading, selection.busy, selection.version])

  const loading = selection.loading || selection.busy
    || (!selection.error && (status?.scope !== scope || status.loading))
  const snapshot = !selection.loading && !selection.busy && selection.loaded && result?.scope === scope ? result.data : null
  const error = selection.error ?? (status?.scope === scope ? status.error : null)
  const refetch = useCallback(() => { void refreshSelection() }, [refreshSelection])

  return <PortfolioContext.Provider value={{
    holdings: snapshot?.holdings ?? [], summary: snapshot?.summary ?? null, sectors: snapshot?.sectors ?? [],
    riskSnapshot: snapshot?.risk_snapshot ?? null, fundamentalsSummary: snapshot?.fundamentals_summary ?? null,
    meta: snapshot?.meta ?? null, insights: [], loading, error, stale: Boolean(snapshot && error), refetch,
  }}>{children}</PortfolioContext.Provider>
}

export function usePortfolioContext(): PortfolioContextValue {
  const context = useContext(PortfolioContext)
  if (!context) throw new Error('usePortfolioContext must be used within PortfolioProvider')
  return context
}
