/**
 * API Service Layer
 * ------------------
 * All HTTP calls to the FastAPI backend go through this file.
 * Components and hooks never call fetch() directly.
 *
 * To add a new endpoint:
 *   1. Add a function to the appropriate namespace below
 *   2. Import and use it in the relevant hook or component
 */

import type { DataMode, PortfolioSummary, Holding, SectorAllocation, PortfolioFullResponse, RiskMetrics, FinancialRatio, FinancialRatiosResponse, PortfolioInsight, NewsResponse, EventsResponse, WatchlistItem, WatchlistItemInput, UploadResponse, PeerComparisonData, NewsEventType, LiveQuotesResponse, LiveProviderStatus, IndicesResponse, QuantFullResponse, OptimizationFullResponse, PortfolioMeta, PortfolioListResponse, SnapshotSummary, SnapshotDetail, PortfolioDelta, BrokerListResponse, BrokerConnection, BrokerConnectResponse, BrokerSyncResponse, AdvisorStatus, AIAdvisorResponse, AdvisorQueryRequest, PortfolioContextPayload, ConversationTurn, PortfolioHistoryResponse, BenchmarkPoint, HoldingsStatusResponse, HistoryBuildStatusResponse, SincePurchaseResponse, MarketOverviewResponse, FeatureId, FeatureRegistryResponse } from '@/types'
import type { ApiDurableJobStatus, ApiFeatureRegistryResponse, ApiParseResponse, ApiRefreshResponse, ApiV2ConfirmResponse, ApiV2StatusResponse } from '@/generated/api-contracts'

import { getAccessToken, supabase, isSupabaseConfigured } from '@/lib/supabaseClient'
import { sessionBoundary, expireSession } from '@/lib/sessionBoundary'
import type { AuthChangeEvent, Session } from '@supabase/supabase-js'

const BASE_URL = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000'
const MARKET_OVERVIEW_CLIENT_CACHE_MS = 5_000

// Attaches the current Supabase access token, if any. Returns {} in
// placeholder/legacy mode (no session) — the backend's AUTH_ENABLED=False
// default accepts unauthenticated requests, so this never blocks local dev.
async function buildAuthHeaders(): Promise<Record<string, string>> {
  const token = await getAccessToken()
  return token ? { Authorization: `Bearer ${token}` } : {}
}

// ─── Typed API Error ──────────────────────────────────────────────────────────
// Distinguishes error categories so the UI can show specific messages
// and decide whether to retry / preserve stale data / etc.

export type ApiErrorType =
  | 'network_unreachable'   // backend is down or unreachable (TypeError: Failed to fetch)
  | 'timeout'               // request exceeded the 15-second hard timeout
  | 'not_found'             // 404 — resource doesn't exist
  | 'server_error'          // 5xx — backend threw an unhandled exception
  | 'client_error'          // 4xx (other than 404) — bad request
  | 'parse_error'           // response arrived but wasn't valid JSON
  | 'unknown'               // none of the above
  | 'session_expired'
  | 'session_changed'

export class ApiError extends Error {
  constructor(
    message: string,
    public readonly errorType: ApiErrorType,
    public readonly statusCode?: number,
  ) {
    super(message)
    this.name = 'ApiError'
  }

  /** Short human-readable description suitable for a UI banner. */
  get friendlyMessage(): string {
    switch (this.errorType) {
      case 'network_unreachable':
        return 'The service is unavailable. Check your connection and try again.'
      case 'timeout':
        return 'The request timed out. Check your connection and try again.'
      case 'session_expired':
        return 'Your session has ended. Sign in again to continue.'
      case 'session_changed':
        return 'This request belongs to an earlier session.'
      case 'not_found':
        return `Resource not found (404).`
      case 'server_error':
        return `Backend error (${this.statusCode ?? '5xx'}) — ${this.message}`
      case 'client_error':
        return `Request error (${this.statusCode ?? '4xx'}) — ${this.message}`
      case 'parse_error':
        return 'Unexpected response format from backend.'
      default:
        return this.message
    }
  }
}

function formatApiErrorDetail(detail: unknown, fallback: string): string {
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    const messages = detail.slice(0, 5).flatMap((error: unknown) => {
      if (!error || typeof error !== 'object') return []
      const item = error as { loc?: unknown; msg?: unknown }
      if (typeof item.msg !== 'string') return []
      const field = Array.isArray(item.loc) ? item.loc.filter(part => typeof part === 'string').join('.').slice(0, 100) : ''
      return [field ? `${field}: ${item.msg.slice(0, 200)}` : item.msg.slice(0, 200)]
    })
    return messages.join('; ') || fallback
  }
  if (detail && typeof detail === 'object') {
    const record = detail as Record<string, unknown>
    const feature = typeof record.feature_id === 'string' ? record.feature_id : null
    const status = typeof record.status === 'string' ? record.status : null
    const reason = typeof record.reason === 'string' ? record.reason : null
    const message = typeof record.message === 'string' ? record.message : null
    const disableBehavior = typeof record.disable_behavior === 'string' ? record.disable_behavior : null

    const parts = [
      feature && status ? `${feature} is ${status}` : null,
      reason ?? message,
      disableBehavior,
    ].filter(Boolean)

    if (parts.length > 0) return parts.join(' — ')
  }
  return fallback
}

// ─── Base Fetch Utility ───────────────────────────────────────────────────────
// All API calls are given a 15-second hard timeout so that a slow or blocked
// backend endpoint never leaves the UI in an indefinite loading state.
// Errors are classified into ApiErrorType so callers can react appropriately.

const API_TIMEOUT_MS = 15_000

export const identityApi = {
  startLocal: (account: 'first' | 'second') => apiFetch<import('@/generated/api-contracts').ApiLocalSessionResponse>(
    '/local/session', { method: 'POST', body: JSON.stringify({ account }) }),
  current: () => apiFetch<import('@/generated/api-contracts').ApiSessionUserResponse>('/api/v1/account/session'),
  providerSession: () => supabase.auth.getSession(),
  subscribe: (callback: (event: AuthChangeEvent, session: Session | null) => void) => supabase.auth.onAuthStateChange(callback),
  signIn: (email: string, password: string) => supabase.auth.signInWithPassword({ email, password }),
  recover: async (email: string) => {
    if (!isSupabaseConfigured) throw new Error('Recovery provider unavailable')
    return supabase.auth.resetPasswordForEmail(email)
  },
  updatePassword: async (password: string) => {
    if (!isSupabaseConfigured) throw new Error('Recovery provider unavailable')
    return supabase.auth.updateUser({ password })
  },
  async revokeSession(token: string, provider: 'local' | 'provider') {
    const outcomes = await Promise.allSettled([
      request<void>('/api/v1/account/logout', { method: 'POST', headers: { Authorization: 'Bearer ' + token } }, false, false)
        .catch(error => { if (!(error instanceof ApiError && error.statusCode === 401)) throw error }),
      provider === 'provider' && isSupabaseConfigured
        ? supabase.auth.signOut({ scope: 'local' }).then(({ error }) => { if (error) throw error })
        : Promise.resolve(),
    ])
    if (outcomes.some(result => result.status === 'rejected')) throw new Error('Session revocation could not be confirmed')
  },
}

async function request<T>(endpoint: string, options: RequestInit = {}, multipart = false, invalidateOn401 = true, binary = false): Promise<T> {
  const scope = sessionBoundary.request()
  const timer = setTimeout(() => scope.controller.abort(), API_TIMEOUT_MS)
  const assertCurrent = () => {
    if (!scope.current()) throw new ApiError('Session changed', 'session_changed')
  }
  try {
    const authHeaders = await buildAuthHeaders()
    assertCurrent()
    const headers = new Headers(options.headers)
    if (!multipart && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json')
    for (const [key, value] of Object.entries(authHeaders)) {
      if (!headers.has(key)) headers.set(key, value)
    }
    const response = await fetch(BASE_URL + endpoint, { ...options, headers, signal: scope.controller.signal })
    assertCurrent()
    if (!response.ok) {
      const body = await response.json().catch(() => null)
      assertCurrent()
      if (response.status === 401 && headers.has('Authorization') && invalidateOn401) {
        const credential = headers.get('Authorization')?.replace(/^Bearer /, '') ?? null
        if (!expireSession(scope.version, credential)) throw new ApiError('Credential changed', 'session_changed', 401)
        throw new ApiError('Session ended', 'session_expired', 401)
      }
      const detail = formatApiErrorDetail(body?.detail, 'Request could not be completed')
      throw new ApiError(detail, response.status === 404 ? 'not_found'
        : response.status >= 500 ? 'server_error' : 'client_error', response.status)
    }
    if (response.status === 204) return undefined as T
    let result: T
    try { result = binary ? await response.blob() : await response.json() }
    catch { assertCurrent(); throw new ApiError('Response was not valid JSON', 'parse_error') }
    assertCurrent()
    return result
  } catch (error) {
    if (error instanceof ApiError) throw error
    assertCurrent()
    if (error instanceof Error && error.name === 'AbortError') throw new ApiError('Request timed out', 'timeout')
    if (error instanceof TypeError) throw new ApiError('Service unavailable', 'network_unreachable')
    throw new ApiError('Request could not be completed', 'unknown')
  } finally {
    clearTimeout(timer)
    scope.release()
  }
}

function apiFetch<T>(endpoint: string, options?: RequestInit): Promise<T> {
  return request<T>(endpoint, options)
}

function formFetch<T>(endpoint: string, formData: FormData): Promise<T> {
  return request<T>(endpoint, { method: 'POST', body: formData }, true)
}

function withMode(endpoint: string, mode: DataMode): string {
  return `${endpoint}?mode=${mode}`
}

let marketOverviewCache: {
  scope: number
  data: MarketOverviewResponse | null
  fetchedAt: number
  inflight: Promise<MarketOverviewResponse> | null
} = {
  scope: sessionBoundary.version,
  data: null,
  fetchedAt: 0,
  inflight: null,
}

function toFeatureRegistryResponse(response: ApiFeatureRegistryResponse): FeatureRegistryResponse {
  return {
    features: response.features.map((feature) => ({
      ...feature,
      feature_id: feature.feature_id as FeatureId,
      dependencies: feature.dependencies ?? [],
      side_effects: feature.side_effects ?? [],
    })),
  }
}

// ─── Portfolio API ────────────────────────────────────────────────────────────

export interface PortfolioReadSelection {
  portfolioId?: number
  revisionId?: number
  expectedReadToken?: string
}

function withPortfolioRead(endpoint: string, mode: DataMode, selection?: PortfolioReadSelection): string {
  const params = new URLSearchParams({ mode })
  if (selection?.portfolioId !== undefined) params.set('portfolio_id', String(selection.portfolioId))
  if (selection?.revisionId !== undefined) params.set('revision_id', String(selection.revisionId))
  if (selection?.expectedReadToken !== undefined) params.set('expected_read_token', selection.expectedReadToken)
  return `${endpoint}?${params}`
}

export const portfolioApi = {
  /**
   * Bundled portfolio endpoint — holdings (with pre-computed metrics),
   * summary, and sector allocation in one round trip.
   * Use this in preference to the three separate calls below.
   */
  getPortfolioFull: (mode: DataMode, selection?: PortfolioReadSelection) =>
    apiFetch<PortfolioFullResponse>(withPortfolioRead('/api/v1/portfolio/full', mode, selection)),

  // ── Legacy single-resource endpoints (kept for backward compatibility) ────
  getHoldings: (mode: DataMode, selection?: PortfolioReadSelection) =>
    apiFetch<Holding[]>(withPortfolioRead('/api/v1/portfolio/', mode, selection)),

  getSummary: (mode: DataMode, selection?: PortfolioReadSelection) =>
    apiFetch<PortfolioSummary>(withPortfolioRead('/api/v1/portfolio/summary', mode, selection)),

  getSectorAllocation: (mode: DataMode, selection?: PortfolioReadSelection) =>
    apiFetch<SectorAllocation[]>(withPortfolioRead('/api/v1/portfolio/sectors', mode, selection)),

  uploadPortfolio: async (file: File, sourceDigest: string, importCommandId: string): Promise<UploadResponse> => {
    const formData = new FormData()
    formData.append('file', file)
    formData.append('source_digest', sourceDigest)
    formData.append('import_command_id', importCommandId)
    return formFetch<UploadResponse>('/api/v1/portfolio/upload', formData)
  },
}

// ─── Upload Workflow API ─────────────────────────────────────────────────────

export const uploadApi = {
  job: (jobId: number) => apiFetch<ApiDurableJobStatus>(`/api/v1/upload/jobs/${jobId}`),
  cancelJob: (jobId: number) => apiFetch<ApiDurableJobStatus>(`/api/v1/upload/jobs/${jobId}/cancel`, { method: 'POST' }),
  retryJob: (jobId: number, commandId: string) => apiFetch<ApiDurableJobStatus>(`/api/v1/upload/jobs/${jobId}/retry`, {
    method: 'POST', body: JSON.stringify({ command_id: commandId }),
  }),
  parse: <T = ApiParseResponse>(file: File, columnMapping?: Record<string, string | null>) => {
    const form = new FormData()
    form.append('file', file)
    if (columnMapping) form.append('column_mapping', JSON.stringify(columnMapping))
    return formFetch<T>('/api/v1/upload/parse', form)
  },

  confirmV2: <T = ApiV2ConfirmResponse>(file: File, columnMapping: Record<string, string | null>, sourceDigest: string, importCommandId: string) => {
    const form = new FormData()
    form.append('file', file)
    form.append('column_mapping', JSON.stringify(columnMapping))
    form.append('source_digest', sourceDigest)
    form.append('import_command_id', importCommandId)
    return formFetch<T>('/api/v1/upload/v2/confirm', form)
  },

  statusV2: (portfolioId: number) =>
    apiFetch<ApiV2StatusResponse>(`/api/v1/upload/v2/status/${portfolioId}`),

  status: (portfolioId: number) =>
    apiFetch<ApiV2StatusResponse>(`/api/v1/upload/status?portfolio_id=${portfolioId}`),
}

// ─── Market API ──────────────────────────────────────────────────────────────

export const marketApi = {
  getOverview: async () => {
    const scope = sessionBoundary.version
    if (marketOverviewCache.scope !== scope) marketOverviewCache = { scope, data: null, fetchedAt: 0, inflight: null }
    const now = Date.now()
    if (
      marketOverviewCache.data &&
      now - marketOverviewCache.fetchedAt < MARKET_OVERVIEW_CLIENT_CACHE_MS
    ) {
      return marketOverviewCache.data
    }

    if (marketOverviewCache.inflight) {
      return marketOverviewCache.inflight
    }

    const request = apiFetch<MarketOverviewResponse>('/api/v1/market/overview')
      .then((data) => {
        if (scope !== sessionBoundary.version) throw new ApiError('Session changed', 'session_changed')
        marketOverviewCache = {
          scope,
          data,
          fetchedAt: Date.now(),
          inflight: null,
        }
        return data
      })
      .catch((error) => {
        if (marketOverviewCache.scope === scope && marketOverviewCache.inflight === request) marketOverviewCache.inflight = null
        throw error
      })

    marketOverviewCache.inflight = request
    return request
  },
}

// ─── Analytics API ────────────────────────────────────────────────────────────

export const analyticsApi = {
  getRiskMetrics: (mode: DataMode) =>
    apiFetch<RiskMetrics>(withMode('/api/v1/analytics/risk', mode)),

  /**
   * Bundled fundamentals endpoint.
   * Returns per-holding ratios, portfolio-weighted metrics, and trust metadata.
   * Response shape: { holdings: FinancialRatio[], weighted: WeightedFundamentals, meta: FundamentalsMeta }
   */
  getFinancialRatios: (mode: DataMode) =>
    apiFetch<FinancialRatiosResponse>(withMode('/api/v1/analytics/ratios', mode)),

  getCommentary: (mode: DataMode) =>
    apiFetch<{ insights: PortfolioInsight[]; total: number }>(
      withMode('/api/v1/analytics/commentary', mode)
    ),
}

// ─── Watchlist API ────────────────────────────────────────────────────────────

export const watchlistApi = {
  getWatchlist: () =>
    apiFetch<WatchlistItem[]>('/api/v1/watchlist/'),

  addToWatchlist: (payload: WatchlistItemInput) =>
    apiFetch<WatchlistItem>('/api/v1/watchlist/', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  updateWatchlistItem: (ticker: string, updates: Partial<Pick<WatchlistItemInput, 'name' | 'tag' | 'sector' | 'target_price' | 'notes'>>) =>
    apiFetch<WatchlistItem>(`/api/v1/watchlist/${ticker}`, {
      method: 'PATCH',
      body: JSON.stringify(updates),
    }),

  removeFromWatchlist: (ticker: string) =>
    apiFetch<{ success: boolean }>(`/api/v1/watchlist/${ticker}`, {
      method: 'DELETE',
    }),
}

// ─── Peers API ────────────────────────────────────────────────────────────────

export const peersApi = {
  getPeers: (ticker: string, mode: DataMode) =>
    apiFetch<PeerComparisonData>(
      withMode(`/api/v1/peers/${ticker}`, mode)
    ),
}

// ─── News API ─────────────────────────────────────────────────────────────────

export const newsApi = {
  getNews: (
    mode: DataMode,
    options?: { tickers?: string[]; eventType?: NewsEventType }
  ) => {
    const params = new URLSearchParams({ mode })
    if (options?.tickers?.length)  params.set('tickers', options.tickers.join(','))
    if (options?.eventType)        params.set('event_type', options.eventType)
    return apiFetch<NewsResponse>(`/api/v1/news/?${params.toString()}`)
  },

  getEvents: (
    mode: DataMode,
    options?: { tickers?: string[]; eventType?: string }
  ) => {
    const params = new URLSearchParams({ mode })
    if (options?.tickers?.length) params.set('tickers', options.tickers.join(','))
    if (options?.eventType)       params.set('event_type', options.eventType)
    return apiFetch<EventsResponse>(`/api/v1/news/events?${params.toString()}`)
  },
}

// ─── Quantitative Analytics API ──────────────────────────────────────────────

export const quantApi = {
  /**
   * Full quantitative analytics bundle: risk metrics, cumulative performance,
   * drawdown series, correlation matrix, per-holding contributions.
   *
   * Results are cached server-side (24h mock / 10min live).
   * One call fetches everything — use `useQuantAnalytics()` hook.
   */
  getFull: (mode: DataMode, period: '1y' | '6mo' | '3mo' = '1y') =>
    apiFetch<QuantFullResponse>(
      `/api/v1/quant/full?mode=${mode}&period=${period}`
    ),

  /** Meta only — provider status, valid tickers, date range. No heavy computation. */
  getStatus: (mode: DataMode, period: '1y' | '6mo' | '3mo' = '1y') =>
    apiFetch<QuantFullResponse['meta']>(
      `/api/v1/quant/status?mode=${mode}&period=${period}`
    ),
}

// ─── Live Data API ────────────────────────────────────────────────────────────

export const liveApi = {
  /**
   * Fetch live closing prices for one or more tickers.
   * @param tickers  Array of ticker symbols, e.g. ["TCS.NS", "INFY.NS"]
   */
  getQuotes: (tickers: string[]) =>
    apiFetch<LiveQuotesResponse>(
      `/api/v1/live/quotes?tickers=${tickers.map(encodeURIComponent).join(',')}`
    ),

  /**
   * Fetch full fundamental data for a single ticker from Yahoo Finance.
   * Includes P/E, P/B, ROE, margins, growth rates, etc.
   */
  getFundamentals: (ticker: string) =>
    apiFetch<FinancialRatio & { from_cache: boolean; source: string }>(
      `/api/v1/live/fundamentals?ticker=${encodeURIComponent(ticker)}`
    ),

  /**
   * Fetch the live provider status: yfinance availability + cache health.
   * Safe to call frequently — makes no external requests.
   */
  getProviderStatus: () =>
    apiFetch<LiveProviderStatus>('/api/v1/live/status'),

  /**
   * Fetch live price + change for NIFTY 50 and SENSEX.
   * Returns { indices: IndexQuote[], live_api_enabled, yfinance_available }
   * Each IndexQuote has: symbol, name, value?, change?, change_pct?, unavailable, reason?
   */
  getIndices: () =>
    apiFetch<IndicesResponse>('/api/v1/live/indices'),
}

// ─── Optimization API ─────────────────────────────────────────────────────────

export type OptPeriod     = '1y' | '6mo' | '3mo'
export type ErMethod      = 'historical_mean' | 'ema_mean'
export type CovMethod     = 'auto' | 'sample' | 'ledoit_wolf'

export const optimizationApi = {
  /**
   * Full optimization result: efficient frontier, min-variance, max-Sharpe,
   * current portfolio point, rebalance deltas, and debug inputs.
   *
   * Cached server-side (24h mock / 10min live).
   */
  getFull: (
    mode:      DataMode,
    period:    OptPeriod  = '1y',
    erMethod:  ErMethod   = 'historical_mean',
    covMethod: CovMethod  = 'auto',
    nPoints:   number     = 40,
  ) => {
    const params = new URLSearchParams({
      mode, period,
      er_method:  erMethod,
      cov_method: covMethod,
      n_points:   String(nPoints),
    })
    return apiFetch<OptimizationFullResponse>(`/api/v1/optimization/full?${params}`)
  },

  /** Meta only — quick status for the debug panel. */
  getStatus: (mode: DataMode, period: OptPeriod = '1y') =>
    apiFetch<OptimizationFullResponse['meta']>(
      `/api/v1/optimization/status?mode=${mode}&period=${period}`
    ),
}

// ─── Portfolio Management API ─────────────────────────────────────────────────

export const portfolioMgmtApi = {
  /** List all portfolios + active_id */
  list: () =>
    apiFetch<PortfolioListResponse>('/api/v1/portfolios/'),

  /** Get the currently active portfolio metadata */
  getActive: () =>
    apiFetch<PortfolioMeta>('/api/v1/portfolios/active'),

  /** Set a portfolio as active */
  activate: (portfolioId: number) =>
    apiFetch<{ success: boolean; activated_id: number; activated_name: string; previously_active: number | null }>(
      `/api/v1/portfolios/${portfolioId}/activate`,
      { method: 'POST' }
    ),

  /** Rename a portfolio */
  rename: (portfolioId: number, name: string) =>
    apiFetch<PortfolioMeta>(`/api/v1/portfolios/${portfolioId}/rename`, {
      method: 'PATCH',
      body: JSON.stringify({ name }),
    }),

  /** Delete a portfolio */
  delete: (portfolioId: number) =>
    apiFetch<{ success: boolean; deleted_id: number; message: string }>(
      `/api/v1/portfolios/${portfolioId}`,
      { method: 'DELETE' }
    ),

  /** Create an empty manual portfolio */
  create: (name: string, description?: string) =>
    apiFetch<PortfolioMeta>('/api/v1/portfolios/', {
      method: 'POST',
      body: JSON.stringify({ name, description }),
    }),

  /** Get a specific portfolio's metadata */
  getById: (portfolioId: number) =>
    apiFetch<PortfolioMeta>(`/api/v1/portfolios/${portfolioId}`),

  /**
   * Re-import a new file into an existing portfolio (refresh / re-upload).
   * Creates pre- and post-refresh snapshots automatically.
   * Uses FormData — does NOT go through apiFetch (no Content-Type: application/json).
   */
  refresh: async (
    portfolioId: number,
    file: File,
    columnMapping: Record<string, string | null>,
    sourceDigest: string,
    importCommandId: string,
    expectedRevisionId?: number,
  ): Promise<ApiRefreshResponse> => {
    const form = new FormData()
    form.append('file', file)
    form.append('column_mapping', JSON.stringify(columnMapping))
    form.append('source_digest', sourceDigest)
    form.append('import_command_id', importCommandId)
    if (expectedRevisionId !== undefined) form.append('expected_revision_id', String(expectedRevisionId))
    return formFetch<ApiRefreshResponse>(`/api/v1/portfolios/${portfolioId}/refresh`, form)
  },
}

// ─── Snapshot API ─────────────────────────────────────────────────────────────

export const snapshotApi = {
  /** List all snapshots for a portfolio */
  list: (portfolioId: number) =>
    apiFetch<SnapshotSummary[]>(`/api/v1/portfolios/${portfolioId}/snapshots`),

  /** Create a snapshot for a portfolio */
  create: (portfolioId: number, label?: string) =>
    apiFetch<SnapshotSummary>(`/api/v1/portfolios/${portfolioId}/snapshot`, {
      method: 'POST',
      body: JSON.stringify(label ? { label } : {}),
    }),

  /** Get full snapshot detail */
  getDetail: (snapshotId: number) =>
    apiFetch<SnapshotDetail>(`/api/v1/snapshots/${snapshotId}`),

  /** Compute delta between two snapshots */
  getDelta: (snapshotAId: number, snapshotBId: number) =>
    apiFetch<PortfolioDelta>(`/api/v1/snapshots/${snapshotAId}/delta/${snapshotBId}`),

  /** Delete a snapshot */
  delete: (snapshotId: number) =>
    apiFetch<{ success: boolean; deleted_id: number }>(
      `/api/v1/snapshots/${snapshotId}`,
      { method: 'DELETE' }
    ),
}

// ─── Broker API ───────────────────────────────────────────────────────────────

export const brokerApi = {
  /** List all registered broker connectors with their metadata. */
  listConnectors: () =>
    apiFetch<BrokerListResponse>('/api/v1/brokers/'),

  /** Get the broker connection state for a specific portfolio. */
  getConnection: (portfolioId: number) =>
    apiFetch<BrokerConnection>(`/api/v1/brokers/${portfolioId}/connection`),

  /**
   * Connect a broker to a portfolio.
   * For scaffolded connectors returns `scaffolded: true` instead of erroring.
   */
  connect: (portfolioId: number, brokerName: string, accountId?: string, config?: Record<string, string>) =>
    apiFetch<BrokerConnectResponse>(`/api/v1/brokers/${portfolioId}/connect`, {
      method: 'POST',
      body: JSON.stringify({
        broker_name: brokerName,
        account_id:  accountId ?? null,
        config:      config    ?? {},
      }),
    }),

  /**
   * Trigger a broker sync — pulls holdings from the connected broker
   * and replaces the portfolio's holdings (with pre/post snapshots).
   */
  sync: (portfolioId: number) =>
    apiFetch<BrokerSyncResponse>(`/api/v1/brokers/${portfolioId}/sync`, {
      method: 'POST',
    }),

  /** Disconnect the broker from a portfolio. */
  disconnect: (portfolioId: number) =>
    apiFetch<{ success: boolean; portfolio_id: number; broker_name: string | null; message: string }>(
      `/api/v1/brokers/${portfolioId}/connection`,
      { method: 'DELETE' }
    ),
}

// ─── AI Advisor API ───────────────────────────────────────────────────────────

export const advisorApi = {
  /**
   * Check which AI provider is configured and whether AI is available.
   * Frontend calls this once on mount to decide Claude vs rule-based mode.
   */
  status: () =>
    apiFetch<AdvisorStatus>('/api/v1/advisor/status'),

  /**
   * Ask the AI Portfolio Copilot a question about the active portfolio.
   * When fallback_used=true in the response, the frontend should use
   * the local rule-based routeQuery() instead.
   */
  ask: (
    query:                string,
    portfolioId?:         number | null,
    includeSnapshots?:    boolean,
    includeOptimization?: boolean,
    conversationHistory?: ConversationTurn[],
  ) =>
    apiFetch<AIAdvisorResponse>('/api/v1/advisor/ask', {
      method: 'POST',
      body: JSON.stringify({
        query,
        portfolio_id:         portfolioId  ?? null,
        include_snapshots:    includeSnapshots    ?? true,
        include_optimization: includeOptimization ?? false,
        // Send last 6 turns only to keep token count bounded
        conversation_history: (conversationHistory ?? []).slice(-6),
      } satisfies AdvisorQueryRequest),
    }),

  /**
   * Fetch the raw portfolio context that would be sent to the AI.
   * Used by /debug to inspect context payload.
   */
  getContext: (portfolioId: number) =>
    apiFetch<PortfolioContextPayload>(`/api/v1/advisor/context/${portfolioId}`),
}

// ─── Portfolio History + Holdings Status ──────────────────────────────────────

// HistoryStatusResponse — new canonical shape from GET /history/{id}/status
export interface HistoryStatusResponse {
  portfolio_id:   number
  status:         'building' | 'complete' | 'failed' | 'unknown' | 'not_started'
  rows:           number          // DB row count (0 if not built)
  earliest_date:  string | null
  latest_date:    string | null
  error:          string | null
  note:           string | null
  is_building:    boolean
  has_data:       boolean
  /** ISO-8601 UTC timestamp of when this response was assembled. */
  as_of:          string | null
}

// HistoryDailyResponse — new canonical shape from GET /history/{id}/daily
export interface HistoryDailyResponse {
  portfolio_id:   number
  state:          'complete' | 'building' | 'failed' | 'not_started'
  points:         { date: string; total_value: number }[]
  count:          number
  has_data:       boolean
  earliest_date:  string | null
  latest_date:    string | null
  note:           string | null
  build_status:   string | null
  /** ISO-8601 UTC timestamp of when this response was assembled. */
  as_of:          string | null
}

export const historyApi = {
  // ── NEW canonical endpoints (Stage B) ──────────────────────────────────────

  /**
   * GET /history/{id}/status  (canonical)
   * Comprehensive status — checks both in-memory build state AND the DB row count.
   * After a server restart, returns status="complete" if DB rows exist, rather
   * than "unknown".  Safe to poll frequently — no heavy computation.
   */
  getStatus: (portfolioId: number) =>
    apiFetch<HistoryStatusResponse>(`/api/v1/history/${portfolioId}/status`),

  /**
   * GET /history/{id}/daily  (canonical)
   * Returns a discriminated response with state: complete | building | failed | not_started.
   * Never returns a fake empty series that looks like a real empty portfolio.
   */
  getDaily: (portfolioId: number) =>
    apiFetch<HistoryDailyResponse>(`/api/v1/history/${portfolioId}/daily`),

  // ── Legacy endpoints (kept for backward compatibility) ─────────────────────

  /**
   * GET /portfolios/{id}/history
   * @deprecated Use historyApi.getDaily() instead.
   */
  getPortfolioHistory: (portfolioId: number) =>
    apiFetch<PortfolioHistoryResponse>(`/api/v1/portfolios/${portfolioId}/history`),

  /**
   * GET /portfolios/{id}/history/benchmark?ticker=^NSEI
   * Daily close prices for a benchmark index.
   */
  getBenchmarkHistory: (portfolioId: number, ticker = '^NSEI') =>
    apiFetch<BenchmarkPoint[]>(
      `/api/v1/portfolios/${portfolioId}/history/benchmark?ticker=${encodeURIComponent(ticker)}`
    ),

  /**
   * GET /portfolios/{id}/history/build-status
   * @deprecated Use historyApi.getStatus() instead.
   */
  getHistoryBuildStatus: (portfolioId: number) =>
    apiFetch<HistoryBuildStatusResponse>(
      `/api/v1/portfolios/${portfolioId}/history/build-status`
    ),

  /**
   * GET /portfolios/{id}/holdings/status
   * Per-holding enrichment + data availability status.
   * These fields are written to DB during upload enrichment and survive restarts.
   */
  getHoldingsStatus: (portfolioId: number) =>
    apiFetch<HoldingsStatusResponse>(`/api/v1/portfolios/${portfolioId}/holdings/status`),

  /**
   * GET /portfolios/{id}/holdings/since-purchase
   * Per-holding P&L vs average purchase price.
   * Computed from avg_cost × quantity vs current_price × quantity (DB only, no re-fetch).
   * Powers the "Since Purchase" panel on the Changes page.
   */
  getSincePurchase: (portfolioId: number, selection?: Omit<PortfolioReadSelection, 'portfolioId'>) => {
    const params = new URLSearchParams()
    if (selection?.revisionId !== undefined) params.set('revision_id', String(selection.revisionId))
    if (selection?.expectedReadToken !== undefined) params.set('expected_read_token', selection.expectedReadToken)
    const query = params.size ? `?${params}` : ''
    return apiFetch<SincePurchaseResponse>(`/api/v1/portfolios/${portfolioId}/holdings/since-purchase${query}`)
  },
}

// ─── Health Check ─────────────────────────────────────────────────────────────

export const systemApi = {
  health: () => apiFetch<{ status: string }>('/health'),

  diagnostics: () => apiFetch<{
    status:   string
    app:      string
    version:  string
    env:      string
    features: Record<string, boolean>
    api_keys: Record<string, boolean>
  }>('/api/v1/system/diagnostics'),

  getFeatures: async () =>
    toFeatureRegistryResponse(await apiFetch<ApiFeatureRegistryResponse>('/api/v1/system/features')),
}


export type AccountRequest = import('@/generated/api-types').components['schemas']['AccountRequestResponse']
export const accountApi = {
  capabilities: () => apiFetch<Record<string, boolean>>('/api/v1/account/capabilities'),
  list: () => apiFetch<AccountRequest[]>('/api/v1/account/requests'),
  create: (kind: 'export' | 'delete', key: string) => apiFetch<AccountRequest>('/api/v1/account/requests/' + kind,
    { method: 'POST', headers: { 'Idempotency-Key': key } }),
  retry: (id: number, key: string) => apiFetch<AccountRequest>(`/api/v1/account/requests/${id}/retry`,
    { method: 'POST', headers: { 'Idempotency-Key': key } }),
  download: (id: number) => request<Blob>(`/api/v1/account/requests/${id}/download`, {}, false, true, true),
}
