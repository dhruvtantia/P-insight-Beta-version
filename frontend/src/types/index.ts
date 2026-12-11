// ─── Risk Analytics ──────────────────────────────────────────────────────────

/**
 * RiskProfile — rule-based portfolio classification.
 * Evaluated in priority order inside computeRiskSnapshot().
 */
export type RiskProfile =
  | 'highly_concentrated'  // max holding ≥ 40% OR HHI ≥ 0.30
  | 'sector_concentrated'  // max sector ≥ 60%
  | 'aggressive'           // top-3 ≥ 60% OR ≤ 2 sectors
  | 'conservative'         // ≥ 5 sectors AND HHI ≤ 0.12
  | 'moderate'             // default / balanced

/**
 * RiskSnapshot — all concentration + diversification metrics derived purely
 * from holdings[] and sectors[]. No historical prices required.
 */
export interface RiskSnapshot {
  // ── Concentration ──────────────────────────────────────────────────────────
  max_holding_weight: number       // % — largest single position
  top3_weight: number              // % — top 3 positions combined
  top5_weight: number              // % — top 5 positions combined
  max_sector_weight: number        // % — largest sector
  max_sector_name: string          // name of largest sector

  // ── Breadth ────────────────────────────────────────────────────────────────
  num_holdings: number
  num_sectors: number

  // ── Diversification ────────────────────────────────────────────────────────
  hhi: number                      // Herfindahl–Hirschman Index (0–1, lower = more diversified)
  effective_n: number              // 1/HHI — equivalent number of equal-weight positions
  diversification_score: number    // 0–100 composite (weight diversity 70% + sector breadth 30%)

  // ── Profile ────────────────────────────────────────────────────────────────
  risk_profile: RiskProfile
  risk_profile_reason: string      // human-readable explanation of classification

  // ── Flags ──────────────────────────────────────────────────────────────────
  single_stock_flag: boolean       // any holding ≥ 30%
  sector_concentration_flag: boolean  // any sector ≥ 50%

  // ── Top holdings (for ConcentrationBreakdown chart) ────────────────────────
  top_holdings_by_weight: Array<{
    ticker: string
    name: string
    weight: number    // %
    sector: string
  }>
}

// ─── Data Mode ────────────────────────────────────────────────────────────────

export type DataMode = 'uploaded' | 'live' | 'broker'

export interface DataModeConfig {
  value: DataMode
  label: string
  description: string
  enabled: boolean
  badge?: string
}

// ─── Portfolio ────────────────────────────────────────────────────────────────

export interface Holding {
  quantity_exact?: string | null
  average_cost_exact?: string | null
  cost_basis?: number | null
  cost_basis_exact?: string | null
  market_value_exact?: string | null
  pnl_exact?: string | null
  pnl_pct_exact?: string | null
  available_weight_pct?: number | null
  provenance?: import('@/generated/api-types').components['schemas']['ReadProvenance'] | null
  price_observation?: import('@/generated/api-types').components['schemas']['Observation'] | null
  id?: number
  ticker: string
  name: string
  quantity: number
  average_cost: number
  current_price: number | null
  sector: string | null
  asset_class?: string
  currency?: string
  // Provenance — which provider sourced current_price (null = default/mock)
  // 'live'        — yfinance returned a valid price
  // 'db_only'     — yfinance unavailable, using DB-stored price
  // 'unavailable' — yfinance failed and no DB price; using average_cost as fallback
  // 'mock_fallback' — deprecated, kept for legacy mock-mode support
  // 'uploaded'    — price came from uploaded file
  // 'broker'      — price reported by a connected broker
  data_source?: 'live' | 'db_only' | 'unavailable' | 'mock_fallback' | 'uploaded' | 'broker' | 'synthetic' | null
  price_status?: 'live' | 'stale' | 'missing' | 'fallback_average_cost' | 'uploaded_current_price' | 'broker_reported' | 'provider_failed' | 'pending' | 'unknown' | 'available' | 'unsupported' | 'synthetic' | null
  price_source?: 'yfinance' | 'uploaded_csv' | 'db_only' | 'average_cost' | 'unknown' | string | null
  price_timestamp?: string | null
  price_failure_reason?: string | null
  // Enrichment provenance — set after upload enrichment pipeline (Phase 3)
  sector_status?:       'from_file' | 'yfinance' | 'fmp' | 'static_map' | 'unknown' | 'legacy_unverified' | 'synthetic' | null
  fundamentals_status?: 'fetched' | 'unavailable' | 'pending' | null
  enrichment_status?:   'enriched' | 'partial' | 'failed' | 'pending' | null
  // Derived (computed on frontend)
  market_value?: number | null
  market_value_uses_fallback?: boolean
  pnl?: number | null
  pnl_pct?: number | null
  weight?: number | null
}

export interface PortfolioSummary {
  total_value_exact?: string | null
  total_cost_exact?: string | null
  total_pnl_exact?: string | null
  total_pnl_pct_exact?: string | null
  provenance?: import('@/generated/api-types').components['schemas']['ReadProvenance'] | null
  total_value: number | null
  total_cost: number | null
  total_pnl: number | null
  total_pnl_pct: number | null
  num_holdings: number
  top_sector: string | null
  data_source: DataMode
  valuation_complete?: boolean
  priced_holdings?: number
  missing_holdings?: number
  coverage_pct?: number
  currency?: string
  valuation_basis?: string
  unsupported_currency_holdings?: number
  allocation_available?: boolean
}

export interface SectorAllocation {
  value_exact?: string | null
  weight_basis?: 'available_prices'
  price_sources?: Record<string, number>
  price_qualities?: Record<string, number>
  price_as_of_min?: string | null
  price_as_of_max?: string | null
  classification_sources?: Record<string, number>
  allocation_available?: boolean
  valuation_complete?: boolean
  priced_holdings?: number
  missing_holdings?: number
  coverage_pct?: number
  provenance?: import('@/generated/api-types').components['schemas']['ReadProvenance'] | null
  sector: string
  value: number
  weight_pct: number
  num_holdings: number
}

// ─── Modular Feature Registry ───────────────────────────────────────────────

export type FeatureStatus = 'enabled' | 'disabled' | 'degraded' | 'unavailable'

export type FeatureId =
  | 'portfolio_core'
  | 'upload_import'
  | 'watchlist'
  | 'risk_quant'
  | 'fundamentals'
  | 'history'
  | 'market_data'
  | 'news'
  | 'advisor'
  | 'broker_sync'
  | 'ai_chat'
  | 'screener'
  | 'legacy_frontier'

export interface FeatureDependencyHealth {
  name: string
  status: FeatureStatus
  reason?: string | null
}

export interface FeatureHealth {
  feature_id: FeatureId
  label: string
  status: FeatureStatus
  route_prefix: string
  reason?: string | null
  dependencies: FeatureDependencyHealth[]
  side_effects: string[]
  failure_behavior: string
  frontend_owner_hook?: string | null
  disable_behavior: string
}

export interface FeatureRegistryResponse {
  features: FeatureHealth[]
}

// ─── Portfolio History ────────────────────────────────────────────────────────

/** One daily data point from the portfolio_history table. */
export interface PortfolioHistoryPoint {
  date:        string    // YYYY-MM-DD
  total_value: number
}

/** One daily benchmark data point from the benchmark_history table. */
export interface BenchmarkPoint {
  date:        string
  close_price: number
}

/** Full response from GET /portfolios/{id}/history */
export interface PortfolioHistoryResponse {
  portfolio_id:  number
  points:        PortfolioHistoryPoint[]
  count:         number
  has_data:      boolean
  note:          string | null
  earliest_date: string | null
  latest_date:   string | null
  /** In-process build status — lets the frontend show a building banner. */
  build_status:  'pending' | 'building' | 'done' | 'failed' | 'unknown' | null
  build_note:    string | null
}

/** Response from GET /portfolios/{id}/history/build-status (lightweight polling). */
export interface HistoryBuildStatusResponse {
  portfolio_id:   number
  status:         'pending' | 'building' | 'done' | 'failed' | 'unknown'
  rows_written:   number
  benchmark_rows: number
  error:          string | null
  note:           string | null
  started_at:     string | null
  finished_at:    string | null
  is_building:    boolean
}

// ─── Since-Purchase P&L ───────────────────────────────────────────────────────

/** Per-holding P&L vs average purchase price. */
export interface SincePurchaseHolding {
  quantity_exact?: string | null
  average_cost_exact?: string | null
  invested_exact?: string | null
  current_value_exact?: string | null
  pnl_exact?: string | null
  pnl_pct_exact?: string | null
  price_observation?: import('@/generated/api-types').components['schemas']['Observation'] | null
  provenance?: import('@/generated/api-types').components['schemas']['ReadProvenance'] | null
  ticker:        string
  name:          string
  sector:        string | null
  quantity:      number
  average_cost:  number
  current_price: number | null
  invested:      number
  current_value: number | null
  pnl:           number | null
  pnl_pct:       number | null
  price_source:  NonNullable<Holding['price_status']>
}

export interface SincePurchaseSummary {
  total_invested_exact?: string | null
  total_current_value_exact?: string | null
  total_pnl_exact?: string | null
  total_pnl_pct_exact?: string | null
  priced_holdings?: number
  missing_holdings?: number
  coverage_pct?: number
  valuation_complete?: boolean
  provenance?: import('@/generated/api-types').components['schemas']['ReadProvenance'] | null
  total_invested:       number
  total_current_value:  number | null
  total_pnl:            number | null
  total_pnl_pct:        number | null
  winners:              number
  losers:               number
  flat:                 number
  price_freshness_note: string
}

export interface SincePurchaseResponse {
  revision_id?: number | null
  provenance?: import('@/generated/api-types').components['schemas']['ReadProvenance'] | null
  portfolio_id: number
  holdings:     SincePurchaseHolding[]
  summary:      SincePurchaseSummary
}

// ─── Holdings Enrichment Status ───────────────────────────────────────────────

/** Per-holding enrichment and data-availability status. */
export interface HoldingStatus {
  id:                  number
  ticker:              string
  name:                string
  normalized_ticker:   string | null
  enrichment_status:   'enriched' | 'partial' | 'failed' | 'pending' | null
  sector_status:       'from_file' | 'yfinance' | 'fmp' | 'static_map' | 'unknown' | 'legacy_unverified' | 'synthetic' | null
  fundamentals_status: 'fetched' | 'unavailable' | 'pending' | null
  peers_status:        'found' | 'none' | 'pending' | null
  last_enriched_at:    string | null   // ISO datetime
  failure_reason:      string | null
}

export interface HoldingsStatusSummary {
  total:           number
  enriched:        number
  partial:         number
  failed:          number
  sector_unknown:  number
  no_fundamentals: number
  no_peers:        number
}

export interface HoldingsStatusResponse {
  portfolio_id: number
  holdings:     HoldingStatus[]
  summary:      HoldingsStatusSummary
}

// ─── Analytics ────────────────────────────────────────────────────────────────

export interface RiskMetrics {
  beta: number | null
  sharpe_ratio: number | null
  volatility_annualised: number | null
  max_drawdown: number | null
  var_95: number | null
  note: string
}

/** Full fundamentals response matching FinancialRatioResponse on the backend. */
export interface FinancialRatio {
  ticker: string
  name: string
  sector: string | null
  industry: string | null
  source: string
  /** Set when source === 'unavailable'; describes why data could not be fetched. */
  error?: string | null
  /** Unix timestamp (seconds) when the data was fetched from the provider. */
  fetched_at?: number | null
  /** Seconds since the cached value was populated (injected by backend cache layer). */
  cache_age_seconds?: number | null

  // Valuation
  pe_ratio: number | null
  forward_pe: number | null
  pb_ratio: number | null
  ev_ebitda: number | null
  peg_ratio: number | null

  // Income
  dividend_yield: number | null

  // Quality
  roe: number | null
  roa: number | null
  operating_margin: number | null
  profit_margin: number | null

  // Growth
  revenue_growth: number | null
  earnings_growth: number | null

  // Balance sheet
  debt_to_equity: number | null
  market_cap: number | null
}

/**
 * A holding enriched with its per-ticker fundamentals.
 * Produced by lib/fundamentals.ts → mergeWithFundamentals().
 */
export interface HoldingWithFundamentals extends Holding {
  fundamentals: FinancialRatio | null
}

/**
 * Trust and freshness metadata for the fundamentals response.
 * Surfaces data quality so the UI never silently presents partial data
 * as if it were complete.
 */
export interface FundamentalsMeta {
  source:              string
  as_of:               string | null    // ISO-8601 UTC datetime
  incomplete:          boolean          // true when any holding has no fundamentals
  total_holdings:      number
  available_holdings:  number
  unavailable_tickers: string[]
  coverage_pct:        number | null    // % of holdings with fundamentals data
  /**
   * Per-ticker exclusion reasons — mirrors /quant/full meta.excluded_reason.
   * Maps ticker → human-readable reason string for each unavailable holding.
   */
  excluded_reason:     Record<string, string>
}

/**
 * Backend-owned threshold constants shipped in every /analytics/ratios response.
 * The frontend reads these for traffic-light coloring and insight rules.
 * It never hardcodes them — canonical source of truth is:
 *   backend/app/services/fundamentals_view_service.py
 */
export interface FundamentalsThresholds {
  // P/E ratio
  pe_cheap:        number   // below        → good (Cheap)
  pe_fair_max:     number   // cheap..this  → neutral (Fair)
  pe_elevated_max: number   // above fair_max → warning; above this → danger

  // PEG ratio
  peg_undervalued: number
  peg_fair_max:    number
  peg_premium_max: number

  // P/B ratio
  pb_below_book:  number
  pb_fair_max:    number
  pb_premium_max: number

  // ROE (%)
  roe_excellent: number
  roe_good:      number
  roe_moderate:  number   // below → danger (Weak)

  // ROA (%)
  roa_excellent: number
  roa_good:      number
  roa_moderate:  number

  // Margin — operating & net (%)
  margin_strong:   number
  margin_moderate: number
  margin_thin:     number  // below → danger (Very Thin)

  // Growth — revenue & earnings (%)
  growth_high:    number
  growth_healthy: number
  growth_slow:    number  // below → danger (Declining)

  // D/E ratio
  dte_conservative: number
  dte_moderate:     number
  dte_leveraged:    number // above → danger (High Debt)

  // Dividend yield (%)
  div_yield_high:     number
  div_yield_moderate: number

  // Portfolio-level insight thresholds (used by insight engine rules)
  insight_pe_expensive:    number
  insight_pe_cheap:        number
  insight_peg_expensive:   number
  insight_roe_strong:      number
  insight_roe_weak:        number
  insight_margin_thin:     number
  insight_div_yield_solid: number
  insight_div_yield_low:   number
}

/**
 * Bundled fundamentals response from GET /api/v1/analytics/ratios.
 * Replaces the previous FinancialRatio[] flat array.
 * Holdings with unavailable fundamentals are included with source='unavailable'
 * rather than being silently dropped.
 * `thresholds` ships the backend-canonical threshold constants — frontend
 * never hardcodes these values.
 */
export interface FinancialRatiosResponse {
  holdings:   FinancialRatio[]
  weighted:   WeightedFundamentals
  meta:       FundamentalsMeta
  thresholds: FundamentalsThresholds
}

/**
 * Portfolio-level weighted-average fundamentals.
 * Each metric is weighted by the holding's share of total portfolio value.
 * Null means no holdings had a non-null value for that metric.
 */
export interface WeightedFundamentals {
  // Valuation
  wtd_pe: number | null
  wtd_forward_pe: number | null
  wtd_pb: number | null
  wtd_ev_ebitda: number | null
  wtd_peg: number | null

  // Income
  wtd_div_yield: number | null

  // Quality
  wtd_roe: number | null
  wtd_roa: number | null
  wtd_operating_margin: number | null
  wtd_profit_margin: number | null

  // Growth
  wtd_revenue_growth: number | null
  wtd_earnings_growth: number | null

  // Leverage
  wtd_debt_to_equity: number | null

  // Coverage counts (how many holdings contributed to each metric)
  coverage: Record<string, number>
}

export interface PortfolioInsight {
  type: 'performance' | 'concentration' | 'diversification' | 'risk'
  title: string
  message: string
  severity: 'info' | 'warning' | 'positive' | 'neutral'
}

/**
 * Lightweight fundamentals availability metadata included in /portfolio/full.
 * Derived from DB-stored fundamentals_status flags — no live API call.
 * Full weighted metrics are on GET /analytics/ratios.
 */
export interface FundamentalsSummary {
  available:          boolean
  total_holdings:     number
  holdings_with_data: number
  coverage_pct:       number | null
}

/**
 * Provenance and freshness metadata included in /portfolio/full.
 * Single authoritative source for portfolio identity — eliminates frontend
 * store-stitching between usePortfolioStore and useDataModeStore.
 */
export interface PortfolioBundleMeta {
  revision_id?: number | null
  provenance?: import('@/generated/api-types').components['schemas']['ReadProvenance'] | null
  deferred_features?: string[]
  mode:                string
  portfolio_id:        number | null
  portfolio_name:      string | null
  data_classification: DataClassification
  as_of:               string    // ISO-8601 UTC datetime
  enrichment_complete: boolean
  partial_data:        boolean
  price_coverage?:     Record<string, number>
  /**
   * Unified incomplete flag — aligned with /analytics/ratios, /quant/full,
   * and /peers/{ticker} meta.incomplete.
   * True when enrichment is still running OR any holding is missing a price.
   */
  incomplete:          boolean
  /**
   * Single discriminated lifecycle label — backend-authoritative.
   * 'empty'     → no holdings; portfolio has no data yet.
   * 'enriching' → holdings exist but background enrichment is still running.
   * 'degraded'  → enrichment complete but some holdings are missing a price.
   * 'ready'     → enrichment complete and all holdings have prices.
   */
  lifecycle_state:     'empty' | 'enriching' | 'degraded' | 'ready'
}

/**
 * Bundled portfolio response from GET /api/v1/portfolio/full.
 * Holdings include pre-computed market_value, pnl, pnl_pct, and weight —
 * no client-side financial math needed after receiving this response.
 *
 * Extended in Portfolio Aggregation Isolation:
 *   risk_snapshot        — concentration metrics (was computed client-side in 2 pages)
 *   fundamentals_summary — availability metadata for dashboard quick-status
 *   meta                 — provenance, enrichment state, as_of timestamp
 */
export interface PortfolioFullResponse {
  consistency?: import('@/generated/api-types').components['schemas']['PortfolioConsistency'] | null
  holdings:              Holding[]
  summary:               PortfolioSummary
  sectors:               SectorAllocation[]
  risk_snapshot?:        RiskSnapshot | null
  fundamentals_summary?: FundamentalsSummary
  meta?:                 PortfolioBundleMeta
}

// ─── Watchlist ────────────────────────────────────────────────────────────────

/** Conviction/category tags — mirrors backend WATCHLIST_TAGS constant */
export type WatchlistTag =
  | 'General'
  | 'High Conviction'
  | 'Speculative'
  | 'Income'
  | 'Defensive'
  | 'Research'

export interface WatchlistItem {
  id:           number
  ticker:       string
  name:         string | null
  tag:          WatchlistTag | null
  sector:       string | null
  target_price: number | null
  notes:        string | null
  added_at:     string
}

/** Shape of the POST body when adding a new watchlist item */
export interface WatchlistItemInput {
  ticker:       string
  name?:        string
  tag?:         WatchlistTag
  sector?:      string
  target_price?: number
  notes?:       string
}

// ─── Peer Comparison ──────────────────────────────────────────────────────────

/**
 * PeerStock — one stock in the peer comparison response.
 * Same shape as FinancialRatio but name/sector may be null for sparse peer data.
 * source='timeout'     — peer fetch hit the per-peer server timeout
 * source='unavailable' — peer fetch failed (yfinance error, unknown ticker)
 */
export interface PeerStock {
  ticker:   string
  name:     string | null
  sector:   string | null
  industry: string | null
  source:   string
  /** Set when source is 'unavailable' or 'timeout'; describes why data is missing. */
  error?:   string | null
  // Valuation
  pe_ratio:        number | null
  forward_pe:      number | null
  pb_ratio:        number | null
  ev_ebitda:       number | null
  peg_ratio:       number | null
  // Income
  dividend_yield:  number | null
  // Quality
  roe:             number | null
  roa:             number | null
  operating_margin: number | null
  profit_margin:   number | null
  // Growth
  revenue_growth:  number | null
  earnings_growth: number | null
  // Balance sheet
  debt_to_equity:  number | null
  market_cap:      number | null
}

/**
 * Trust and coverage metadata for a peer comparison response.
 * Shipped by the backend on every /peers/{ticker} call so the frontend
 * can render honest incomplete/sparse notices without computing them itself.
 */
export interface PeerComparisonMeta {
  ticker:               string
  /** Number of peers the data provider returned as candidates. */
  peer_count_requested: number
  /** Number of those peers that returned usable fundamentals data. */
  peer_count_available: number
  /** Peers that failed to return data (yfinance error, unknown ticker, etc.). */
  unavailable_peers:    string[]
  /** Peers abandoned because they hit the per-peer server timeout. */
  timed_out_peers:      string[]
  /** True when any peer timed out or returned an error. */
  incomplete:           boolean
  /**
   * True when fewer than 2 peers returned usable data.
   * A comparison with 0–1 peers is not statistically meaningful — surface this.
   */
  sparse_set:           boolean
  /** Dominant fundamentals source for the selected stock and returned peers. */
  source:               string
  /** Alias for source, provided to make data provenance explicit. */
  data_source?:         string
  /** Data provider mode used for this request: uploaded, live, broker, etc. */
  provider_mode?:       string
  /** Peer universe discovery source, e.g. static_curated_map, provider_fmp, none. */
  peer_source?:         string
  /** Human-readable peer universe source label. */
  peer_source_label?:   string
  /** Discovery result: found, not_found, error, or unknown. */
  peer_discovery_status?: string
  /** Backend-provided explanation for the discovery outcome. */
  peer_discovery_reason?: string | null
  /** True when peers came from a curated static map rather than provider discovery. */
  peer_universe_static?: boolean | null
  /** False when the selected ticker fundamentals are unavailable. */
  selected_fundamentals_available?: boolean
  /** Backend/provider error for the selected ticker, if any. */
  selected_fundamentals_error?: string | null
  /**
   * ISO-8601 UTC timestamp of when this response was assembled.
   * Aligned with as_of fields in /analytics/ratios and /quant/full meta.
   */
  as_of:                string | null
  /** @deprecated Use as_of — kept for backward compatibility. */
  fetched_at:           string | null
  /**
   * % of requested peers that returned usable fundamentals data.
   * Mirrors /analytics/ratios and /quant/full meta.coverage_pct.
   */
  coverage_pct:         number | null
}

/**
 * Server-computed rank data for one metric across all stocks in the comparison.
 * ranks[0] = selected stock, ranks[1..n] = peers in response order.
 * null means that stock had no data for this metric.
 * Rank 1 = best (lowest if lower_is_better, highest otherwise).
 */
export interface PeerRankEntry {
  ranks:           (number | null)[]
  total_with_data: number
  lower_is_better: boolean
}

/**
 * Server-computed rankings for all numeric comparison metrics.
 * Keyed by metric name (e.g. "pe_ratio", "roe", "revenue_growth", …).
 * The frontend reads these directly instead of recomputing locally.
 */
export type PeerRankings = Record<string, PeerRankEntry>

/** Full response from GET /api/v1/peers/{ticker} */
export interface PeerComparisonData {
  ticker:     string
  selected:   PeerStock
  peers:      PeerStock[]
  source:     string
  data_source?: string
  provider_mode?: string
  peer_source?: string
  peer_count: number
  /** Trust/coverage metadata — undefined only on legacy cached responses. */
  meta?:      PeerComparisonMeta
  /** Server-side rankings — undefined only on legacy cached responses. */
  rankings?:  PeerRankings
}

// ─── News & Events ────────────────────────────────────────────────────────────

/**
 * event_type values — must match backend EVENT_TYPES list in endpoints/news.py
 * and the NEWS_EVENT_TYPES constant in frontend/src/constants/index.ts.
 */
export type NewsEventType =
  | 'earnings'
  | 'dividend'
  | 'deal'
  | 'rating'
  | 'company_update'
  | 'market_event'
  | 'regulatory'
  | 'management'

export type NewsSentiment = 'positive' | 'negative' | 'neutral'

/** News article normalized from the backend news provider. */
export interface NewsArticle {
  title:        string
  summary:      string
  url:          string
  published_at: string
  source:       string
  tickers:      string[]
  event_type:   NewsEventType
  sentiment:    NewsSentiment
}

/** API response envelope from GET /api/v1/news/ */
export interface NewsResponse {
  articles:        NewsArticle[]
  total:           number
  source:          string
  event_types:     string[]
  /** True when backend says news is unavailable, not merely empty. */
  live_unavailable: boolean
  news_unavailable: boolean
  news_key_configured: boolean
  news_status:     'ok' | 'empty' | 'unavailable'
  news_reason:     string | null
  scaffolded:      boolean
}

/** API response envelope from GET /api/v1/news/events */
export interface EventsResponse {
  events:          CorporateEvent[]
  total:           number
  source:          string
  events_status?:  'ok' | 'empty' | 'unavailable'
  events_reason?:  string | null
  live_unavailable: boolean
  news_unavailable: boolean
  scaffolded:      boolean
}

/** Upcoming corporate event — earnings date, dividend record date, AGM, etc. */
export interface CorporateEvent {
  ticker:     string
  name:       string | null
  event_type: 'earnings' | 'dividend' | 'agm' | 'bonus' | 'split'
  title:      string
  date:       string     // ISO date string
  details:    string | null
}

// ─── Efficient Frontier ───────────────────────────────────────────────────────

export interface FrontierPoint {
  risk: number
  return: number
  weights?: Record<string, number>
}

export interface EfficientFrontierData {
  status: string
  note: string
  frontier_points: FrontierPoint[]
  min_variance_portfolio: FrontierPoint | null
  max_sharpe_portfolio: FrontierPoint | null
}

// ─── Standalone Chat ─────────────────────────────────────────────────────────

export interface ChatMessage {
  role: 'user' | 'assistant'
  content: string
  timestamp: string
}

export interface ChatResponse {
  reply: string
  source: string
  enabled: boolean
}

// ─── Quantitative Analytics (Phase 2) ────────────────────────────────────────

export interface PortfolioRiskMetrics {
  annualized_volatility: number | null
  annualized_return:     number | null
  sharpe_ratio:          number | null
  sortino_ratio:         number | null
  max_drawdown:          number | null
  downside_deviation:    number | null
  var_95:                number | null
  beta:                  number | null
  tracking_error:        number | null
  information_ratio:     number | null
  alpha:                 number | null
  error?:                string | null
}

export interface BenchmarkMetrics {
  name:                  string
  ticker:                string
  annualized_return:     number | null
  annualized_volatility: number | null
  sharpe_ratio:          number | null
  max_drawdown:          number | null
  source:                string
}

export interface HoldingContribution {
  ticker:            string
  weight:            number           // %
  annualized_return: number | null    // %
  volatility:        number | null    // %
  beta:              number | null
  error?:            string | null
}

export interface TimeSeriesPoint {
  date:  string   // ISO date
  value: number   // cumulative return in %
}

export interface PairwisePair {
  tickers: [string, string]
  value:   number
}

export interface CorrelationResult {
  tickers:          string[]
  matrix:           number[][]
  average_pairwise: number | null
  min_pair:         PairwisePair | null
  max_pair:         PairwisePair | null
  interpretation:   'low' | 'moderate' | 'high' | 'very_high' | null
}

export interface QuantDateRange {
  start: string
  end:   string
}

export interface QuantMeta {
  provider_mode:       string | null
  period:              string
  valid_tickers:       string[]
  /**
   * Canonical Phase-3 field: tickers excluded from analytics because they had
   * no usable price history. Same data as invalid_tickers.
   */
  excluded_tickers:    string[]
  /** Kept for backward compat — same list as excluded_tickers. */
  invalid_tickers:     string[]
  /** Per-ticker data source, e.g. {"TCS.NS": "yfinance", "WIPRO.NS": "unavailable"} */
  ticker_status:       Record<string, string>
  data_points:         number
  date_range:          QuantDateRange | null
  benchmark_ticker:    string
  benchmark_name:      string
  benchmark_source:    string | null
  /** False when benchmark fetch failed in live mode — beta/alpha/IR will be null */
  benchmark_available: boolean
  benchmark_error:     string | null
  risk_free_rate:      number
  methodology:         string
  weighting_status:    string
  cached:              boolean
  /** Seconds since the cached result was originally computed. null = freshly computed. */
  cache_age_seconds:   number | null
  /** True when any holdings were excluded from analytics due to missing price data */
  incomplete:          boolean
  /** True when ≥2 valid tickers exist and analytics are meaningful */
  portfolio_usable:    boolean
  /** Ticker → human-readable exclusion reason for all holdings excluded from analytics */
  excluded_reason:     Record<string, string>
  /**
   * % of portfolio holdings with sufficient price history for analytics.
   * Mirrors /analytics/ratios meta.coverage_pct. null when no holdings exist.
   */
  coverage_pct:        number | null
  /** ISO-8601 UTC timestamp of when this computation ran */
  as_of:               string | null
  error?:              string | null
}

export interface QuantFullResponse {
  metrics: {
    portfolio: PortfolioRiskMetrics | null
    benchmark: BenchmarkMetrics | null
  }
  performance: {
    portfolio: TimeSeriesPoint[]
    benchmark: TimeSeriesPoint[]
  }
  drawdown:      TimeSeriesPoint[]
  correlation:   CorrelationResult
  contributions: HoldingContribution[]
  meta:          QuantMeta
}

// ─── Live Data ───────────────────────────────────────────────────────────────

/** Response from GET /api/v1/live/quotes */
export interface LiveQuotesResponse {
  prices: Record<string, number>    // ticker → last close price
  requested: string[]
  found: string[]
  missing: string[]
  yfinance_available: boolean
  source: string
  timed_out?: boolean
  status_by_ticker?: Record<string, Holding['price_status']>
  price_timestamps?: Record<string, string>
  note?: string
}

/** Cache entry in the live status response */
export interface CachedPriceTicker {
  ticker: string
  price: number
  age_seconds: number
  fresh: boolean
}

/** Response from GET /api/v1/live/status */
export interface LiveProviderStatus {
  live_api_enabled: boolean
  yfinance_available: boolean
  provider: string
  note: string | null
  cache: {
    yfinance_available: boolean
    price_cache_size: number
    fund_cache_size: number
    price_ttl_seconds: number
    fund_ttl_seconds: number
    cached_price_tickers: CachedPriceTicker[]
  } | null
}

// ─── Live Index Types ─────────────────────────────────────────────────────────

/** A single market index quote — now sourced from GET /api/v1/market/overview */
export interface IndexQuote {
  symbol:      string
  name:        string
  /** Present when unavailable is false */
  value?:      number
  change?:     number
  change_pct?: number
  unavailable: boolean
  /** Reason code when unavailable */
  reason?: string
  // Fields added by the hardened market/overview endpoint
  /** 'live' = within NSE trading hours, 'last_close' = most recent session, 'unavailable' = no data */
  status?: 'live' | 'last_close' | 'unavailable'
  /** Date (YYYY-MM-DD) of the yfinance bar that produced this value */
  data_date?: string
  /** ISO-8601 UTC timestamp of the fetch that produced this value */
  last_updated?: string
}

export interface IndicesResponse {
  indices:            IndexQuote[]
  live_api_enabled:   boolean
  yfinance_available?: boolean
  source?:            string
}

export interface MarketTickerEntry {
  ticker:     string
  symbol:     string
  price:      number
  change_pct: number
}

export interface MarketStatus {
  open:           boolean
  note:           string
  next_open?:     string
  checked_at_ist: string
  reason?:        string
}

export interface MarketOverviewResponse {
  available:       boolean
  market_status?:  MarketStatus
  main_indices:    IndexQuote[]
  sector_indices:  IndexQuote[]
  top_gainers:     MarketTickerEntry[]
  top_losers:      MarketTickerEntry[]
  movers_status?:  { status: 'ok' | 'unavailable'; reason: string | null; source: string }
  fetched_at?:     string
  source:          string
}

// ─── API Response Wrappers ────────────────────────────────────────────────────

export interface ApiResponse<T> {
  data: T | null
  error: string | null
  loading: boolean
}

export interface UploadResponse {
  success: boolean
  filename: string
  holdings_parsed: number
  message: string
}

// ─── Portfolio Optimization ───────────────────────────────────────────────────

/**
 * A single portfolio plotted on the efficient frontier (risk × return plane).
 * Used for current, min_variance, max_sharpe, and frontier[] points.
 */
export interface PortfolioPoint {
  label:           string
  expected_return: number          // annualised % (e.g. 14.5 = 14.5%)
  volatility:      number          // annualised % (e.g. 18.2 = 18.2%)
  sharpe_ratio:    number
  weights:         Record<string, number>  // ticker → allocation (0–1 scale)
}

/**
 * A single buy/sell recommendation to move from current → max Sharpe.
 */
export interface RebalanceDelta {
  ticker:         string
  current_weight: number   // %
  target_weight:  number   // %
  delta_pct:      number   // positive = buy, negative = sell
  action:         'buy' | 'sell'
}

export interface OptimizationMeta {
  provider_mode:           string | null
  period:                  string
  valid_tickers:           string[]
  invalid_tickers:         string[]
  /** Per-ticker price-history source: "yfinance" | "mock" | "unavailable" */
  ticker_status:           Record<string, string>
  n_observations:          number
  expected_returns_method: string | null
  covariance_method:       string | null
  optimizer_method:        string | null
  n_frontier_points:       number
  risk_free_rate:          number
  constraints:             string[]
  scipy_available:         boolean | null
  sklearn_available:       boolean | null
  cached:                  boolean
  error:                   string | null
}

export interface OptimizationInputsSummary {
  expected_returns:    Record<string, number>  // ticker → annualised %
  covariance_diagonal: Record<string, number> // ticker → variance
}

/**
 * Full response from GET /api/v1/optimization/full
 */
export interface OptimizationFullResponse {
  current:      PortfolioPoint | null
  min_variance: PortfolioPoint | null
  max_sharpe:   PortfolioPoint | null
  frontier:     PortfolioPoint[]
  rebalance:    RebalanceDelta[]
  inputs:       OptimizationInputsSummary
  meta:         OptimizationMeta
}

// ─── Portfolio Management (Phase 5) ──────────────────────────────────────────

/** Source-specific metadata stored as JSON on the backend. */
export interface PortfolioSourceMeta {
  filename?:     string | null
  row_count?:    number | null
  import_time?:  string | null   // ISO datetime of last import
  broker_name?:  string | null   // e.g. "zerodha" (future)
  account_id?:   string | null   // broker account (future)
  sync_frequency?: string | null // e.g. "daily" (future)
}

export interface PortfolioMeta {
  id:               number
  name:             string
  source:           'mock' | 'uploaded' | 'manual' | 'broker' | 'live'
  data_classification: DataClassification
  is_active:        boolean
  active_revision_id?: number | null
  description:      string | null
  upload_filename:  string | null
  num_holdings:     number
  last_synced_at:   string | null   // ISO datetime, null for mock/manual
  source_metadata:  string | null   // JSON string — parse with parseSourceMeta()
  is_refreshable:   boolean         // computed by backend
  created_at:       string   // ISO datetime
  updated_at:       string   // ISO datetime
}

export type DataClassification = 'synthetic' | 'user_supplied' | 'broker_reported' | 'unknown'

export interface PortfolioListResponse {
  portfolios: PortfolioMeta[]
  active_id:  number | null
}

/** Convenience helper — parses source_metadata JSON safely. */
export function parseSourceMeta(p: PortfolioMeta): PortfolioSourceMeta {
  if (!p.source_metadata) return {}
  try { return JSON.parse(p.source_metadata) as PortfolioSourceMeta }
  catch { return {} }
}

// ─── Snapshots ────────────────────────────────────────────────────────────────

export interface SnapshotHoldingRow {
  ticker:       string
  name:         string | null
  quantity:     number | null
  average_cost: number | null
  market_value: number | null
  weight_pct:   number | null
  sector:       string | null
}

export interface SnapshotSummary {
  id:            number
  portfolio_id:  number
  label:         string | null
  captured_at:   string   // ISO datetime
  total_value:   number | null
  total_cost:    number | null
  total_pnl:     number | null
  total_pnl_pct: number | null
  num_holdings:  number | null
  top_sector:    string | null
}

export interface SnapshotDetail extends SnapshotSummary {
  holdings:       SnapshotHoldingRow[]
  sector_weights: Record<string, number>
  risk_metrics:   Record<string, number>
  top_holdings:   Array<{ ticker: string; weight: number; sector: string }>
}

// ─── Delta ────────────────────────────────────────────────────────────────────

export interface HoldingDelta {
  ticker:        string
  name:          string | null
  sector:        string | null
  weight_before: number | null
  weight_after:  number | null
  weight_delta:  number | null
  value_before:  number | null
  value_after:   number | null
  value_delta:   number | null
  qty_before:    number | null
  qty_after:     number | null
  status:        'added' | 'removed' | 'increased' | 'decreased' | 'unchanged'
}

export interface SectorDelta {
  sector:        string
  weight_before: number | null
  weight_after:  number | null
  weight_delta:  number | null
}

export interface PortfolioDelta {
  snapshot_a_id:         number
  snapshot_b_id:         number
  captured_at_a:         string
  captured_at_b:         string
  days_apart:            number
  total_value_delta:     number | null
  total_value_delta_pct: number | null
  total_pnl_delta:       number | null
  holding_deltas:        HoldingDelta[]
  sector_deltas:         SectorDelta[]
  added_tickers:         string[]
  removed_tickers:       string[]
  increased_tickers:     string[]
  decreased_tickers:     string[]
  unchanged_tickers:     string[]
  has_changes:           boolean
}

// ─── Broker Connectors ────────────────────────────────────────────────────────

/** Sync / connection state for a broker-linked portfolio. */
export type BrokerSyncState =
  | 'disconnected'
  | 'pending'
  | 'connected'
  | 'syncing'
  | 'error'

/** Static metadata for one available broker connector. */
export interface BrokerInfo {
  broker_name:             string
  display_name:            string
  description:             string
  auth_method:             string    // "api_key" | "oauth" | "client_portal"
  region:                  string    // "IN" | "US" | "Global"
  asset_classes:           string[]
  is_configured:           boolean   // true = env vars present on server
  is_implemented:          boolean   // false = scaffold, not yet production-ready
  required_config_fields:  string[]
  docs_url:                string | null
  logo_slug:               string | null
}

/** Per-portfolio broker connection state (from BrokerConnection DB row). */
export interface BrokerConnection {
  id:               number | null   // null = no row exists
  portfolio_id:     number
  broker_name:      string | null
  connection_state: BrokerSyncState
  account_id:       string | null
  last_sync_at:     string | null   // ISO datetime
  sync_error:       string | null
  created_at:       string | null
  updated_at:       string | null
}

export interface BrokerListResponse {
  brokers: BrokerInfo[]
  total:   number
}

export interface BrokerConnectResponse {
  success:          boolean
  portfolio_id:     number
  broker_name:      string
  connection_state: BrokerSyncState
  account_id:       string | null
  message:          string
  scaffolded:       boolean
}

export interface BrokerSyncResponse {
  success:         boolean
  portfolio_id:    number
  broker_name:     string
  holdings_synced: number
  rows_skipped:    number
  pre_snap_id:     number | null
  post_snap_id:    number | null
  last_sync_at:    string | null
  message:         string
  scaffolded:      boolean
}

// ─── AI Advisor ──────────────────────────────────────────────────────────────

/** Which LLM provider is powering the advisor */
export type AdvisorProviderName = 'claude' | 'openai' | 'none'

/** Response from GET /advisor/status */
export interface AdvisorStatus {
  available:  boolean
  provider:   AdvisorProviderName
  model:      string | null
  message:    string
  ai_enabled: boolean
}

/** Context metadata included with each AI response */
export interface AdvisorContextSummary {
  holdings_count:     number
  snapshots_count:    number
  sectors_count:      number
  has_recent_changes: boolean
}

/** Response from POST /advisor/ask */
export interface AIAdvisorResponse {
  query:            string
  summary:          string
  insights:         string[]
  recommendations:  string[]
  follow_ups:       string[]
  category:         string

  provider:         AdvisorProviderName | 'fallback'
  model:            string | null
  latency_ms:       number
  fallback_used:    boolean
  error_message:    string | null
  context_summary:  AdvisorContextSummary | null
}

/** A single conversation turn passed to the backend for multi-turn AI context */
export interface ConversationTurn {
  role:    'user' | 'assistant'
  content: string
}

/** Request body for POST /advisor/ask */
export interface AdvisorQueryRequest {
  query:                 string
  portfolio_id?:         number | null
  include_snapshots?:    boolean
  include_optimization?: boolean
  /** Prior conversation turns (oldest first, max 6) for multi-turn awareness */
  conversation_history?: ConversationTurn[]
}

/** Data quality summary returned by GET /advisor/context/{id} */
export interface SourceMetaPayload {
  provider_mode:      string
  live_count:         number
  db_only_count:      number
  unavailable_count:  number
  mock_count:         number
  total_holdings:     number
  data_quality_note:  string
}

// Context payload types (for debug endpoint GET /advisor/context/{id})

export interface HoldingBrief {
  ticker:     string
  name:       string
  weight_pct: number | null
  value:      number | null
  pnl_pct:    number | null
  sector:     string
}

export interface SectorBrief {
  sector:       string
  weight_pct:   number
  num_holdings: number
}

export interface SnapshotBrief {
  id:           number
  label:        string | null
  captured_at:  string
  total_value:  number
  num_holdings: number
}

export interface PortfolioRecentChanges {
  days_apart:      number
  value_delta:     number
  value_delta_pct: number
  added_tickers:   string[]
  removed_tickers: string[]
  increased_count: number
  decreased_count: number
}

export interface PortfolioContextPayload {
  portfolio_id:          number
  portfolio_name:        string
  source:                string
  total_value:           number | null
  total_cost:            number | null
  total_pnl:             number | null
  total_pnl_pct:         number | null
  num_holdings:          number
  top_holdings:          HoldingBrief[]
  sector_allocation:     SectorBrief[]
  risk_profile:          string
  hhi:                   number
  diversification_score: number
  max_holding_ticker:    string
  max_holding_weight:    number
  top3_weight:           number
  num_sectors:           number
  snapshot_count:        number
  snapshots:             SnapshotBrief[]
  recent_changes:        PortfolioRecentChanges | null
  source_metadata:       SourceMetaPayload | null
  built_at:              string
}

// ─── Action Center ────────────────────────────────────────────────────────────

export type ActionType     = 'warning' | 'suggestion' | 'info' | 'success'
export type ActionCategory = 'portfolio' | 'optimizer' | 'upload' | 'watchlist' | 'snapshot' | 'advisor'

export interface Action {
  id:          string
  type:        ActionType
  category:    ActionCategory
  title:       string
  description: string
  href?:       string
  cta?:        string
  priority:    number   // lower = higher priority
  dismissible: boolean
}
