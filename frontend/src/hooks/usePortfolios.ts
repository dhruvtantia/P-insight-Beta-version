'use client'

import { createContext, createElement, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { portfolioMgmtApi, ApiError } from '@/services/api'
import { usePortfolioStore } from '@/store/portfolioStore'
import { useFilterStore } from '@/store/filterStore'
import type { PortfolioMeta } from '@/types'

export interface UsePortfoliosReturn {
  portfolios: PortfolioMeta[]
  activePortfolioId: number | null
  loading: boolean
  loaded: boolean
  busy: boolean
  version: number
  error: string | null
  refetch: () => Promise<void>
  activate: (portfolioId: number) => Promise<void>
  rename: (portfolioId: number, name: string) => Promise<void>
  remove: (portfolioId: number) => Promise<void>
  create: (name: string, description?: string) => Promise<PortfolioMeta>
  updatePortfolio: (updated: PortfolioMeta) => void
}

const PortfoliosContext = createContext<UsePortfoliosReturn | null>(null)

export function PortfoliosProvider({ children }: { children: ReactNode }) {
  const { portfolios, activePortfolioId, loaded } = usePortfolioStore()
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [version, setVersion] = useState(0)
  const [error, setError] = useState<string | null>(null)
  const generation = useRef(0)
  const alive = useRef(true)
  const acting = useRef(false)
  const invalidate = useCallback(() => { generation.current++ }, [])

  const refetch = useCallback(async () => {
    if (!alive.current) return
    const request = ++generation.current
    setLoading(true)
    setError(null)
    usePortfolioStore.setState({ loaded: false })
    try {
      const response = await portfolioMgmtApi.list()
      if (!alive.current || request !== generation.current) return
      usePortfolioStore.setState({ portfolios: response.portfolios, activePortfolioId: response.active_id, loaded: true })
      setVersion(value => value + 1)
    } catch (failure) {
      if (!alive.current || request !== generation.current) return
      setError(failure instanceof ApiError ? failure.friendlyMessage : 'Could not load saved portfolios. Try again.')
    } finally {
      if (alive.current && request === generation.current) setLoading(false)
    }
  }, [])

  useEffect(() => {
    alive.current = true
    void refetch()
    return () => { alive.current = false; invalidate() }
  }, [refetch, invalidate])

  const command = useCallback(async <T,>(operation: () => Promise<T>): Promise<T> => {
    if (acting.current) throw new Error('Another portfolio action is in progress.')
    acting.current = true
    generation.current++
    setBusy(true)
    setLoading(true)
    usePortfolioStore.setState({ loaded: false })
    useFilterStore.getState().clearFilters()
    try {
      const result = await operation()
      if (alive.current) await refetch()
      return result
    } catch (failure) {
      // The server may have committed before a reply was lost. Reconcile its selection.
      if (alive.current) await refetch()
      throw failure
    } finally {
      if (alive.current) { acting.current = false; setBusy(false) }
    }
  }, [refetch])

  const activate = useCallback(async (id: number) => { await command(() => portfolioMgmtApi.activate(id)) }, [command])
  const rename = useCallback(async (id: number, name: string) => { await command(() => portfolioMgmtApi.rename(id, name)) }, [command])
  const remove = useCallback(async (id: number) => { await command(() => portfolioMgmtApi.delete(id)) }, [command])
  const create = useCallback((name: string, description?: string) => command(() => portfolioMgmtApi.create(name, description)), [command])
  const updatePortfolio = useCallback((_updated: PortfolioMeta) => { void refetch() }, [refetch])

  return createElement(PortfoliosContext.Provider, { value: { portfolios, activePortfolioId, loaded, loading, busy,
    version, error, refetch, activate, rename, remove, create, updatePortfolio } }, children)
}

export function usePortfolios(): UsePortfoliosReturn {
  const context = useContext(PortfoliosContext)
  if (!context) throw new Error('usePortfolios must be used within PortfoliosProvider')
  return context
}
