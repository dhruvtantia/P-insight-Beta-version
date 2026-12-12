/**
 * HoldingsTable
 * --------------
 * Sortable, fully typed table of all portfolio holdings.
 *
 * Features:
 *   - Click any column header to sort ascending; click again to reverse
 *   - Default sort: Market Value descending (largest holding first)
 *   - Colour-coded P&L columns (green gain / red loss)
 *   - Sector shown as a colour-coded badge
 *   - Weight % shown with an inline mini-bar
 *   - Handles null current_price gracefully (shows em-dash)
 *   - Loading: renders skeleton rows
 *
 * Extension points (Phase 2):
 *   - Add onClick row handler to open holding detail drawer
 *   - Add column visibility toggle
 *   - Add CSV/Excel export button
 */

'use client'

import { PriceObservation } from '@/components/portfolio/PriceObservation'
import { useState, useMemo }              from 'react'
import { useRouter }                       from 'next/navigation'
import { ArrowUp, ArrowDown, ArrowUpDown,
         X, GitCompareArrows }            from 'lucide-react'
import { TooltipHelp }                    from '@/components/common/TooltipHelp'
import { formatPositionMoney, formatExactMoney, sumExactMoney, compareExactMoney, formatPositionPercent } from '@/lib/valuation'
import { SECTOR_COLORS,
         DEFAULT_SECTOR_COLOR }           from '@/constants'
import { cn }                             from '@/lib/utils'
import type { Holding }                   from '@/types'

// ─── Types ────────────────────────────────────────────────────────────────────

type SortKey =
  | 'ticker'
  | 'quantity'
  | 'average_cost'
  | 'current_price'
  | 'market_value'
  | 'pnl'
  | 'pnl_pct'
  | 'weight'

type SortDir = 'asc' | 'desc'

interface ColumnDef {
  key: SortKey | 'name' | 'sector'
  label: string
  sortable: boolean
  align: 'left' | 'right'
  tooltipMetric?: string
  tooltipText?: string
}

interface HoldingsTableProps {
  holdings:      Holding[]
  loading?:      boolean
  /** Max rows to display. Defaults to all. */
  limit?:        number
  /** Show a "View all →" link when limit is applied */
  showViewAll?:  boolean
  /** Filter rows to only show holdings in this sector */
  sectorFilter?: string | null
  /** Called when sector filter badge ✕ is clicked */
  onClearSectorFilter?: () => void
}

// ─── Column definitions ───────────────────────────────────────────────────────

const COLUMNS: ColumnDef[] = [
  { key: 'ticker',        label: 'Ticker',        sortable: true,  align: 'left'  },
  { key: 'name',          label: 'Name',          sortable: false, align: 'left'  },
  { key: 'sector',        label: 'Sector',        sortable: false, align: 'left'  },
  { key: 'quantity',      label: 'Qty',           sortable: true,  align: 'right' },
  { key: 'average_cost',  label: 'Avg Cost',      sortable: true,  align: 'right',
    tooltipText: 'The average price at which you purchased this holding.' },
  { key: 'current_price', label: 'Price',           sortable: true,  align: 'right',
    tooltipText: 'Reported or provider price with source, time, currency and quality. Unavailable values are not replaced by cost.' },
  { key: 'market_value',  label: 'Mkt Value',     sortable: true,  align: 'right',
    tooltipText: 'Current Market Price × Quantity held.' },
  { key: 'pnl',           label: 'P&L (₹)',       sortable: true,  align: 'right',
    tooltipText: 'Profit or loss in absolute rupee terms — (Current Price − Avg Cost) × Quantity.' },
  { key: 'pnl_pct',       label: 'P&L %',         sortable: true,  align: 'right',
    tooltipText: 'Percentage return — (Current Price − Avg Cost) ÷ Avg Cost × 100.' },
  { key: 'weight',        label: 'Wt %',          sortable: true,  align: 'right',
    tooltipText: 'This holding\'s share of the total portfolio value.' },
]

// ─── Skeleton ─────────────────────────────────────────────────────────────────

function TableSkeleton({ rows = 8 }: { rows?: number }) {
  return (
    <>
      {Array.from({ length: rows }).map((_, i) => (
        <tr key={i} className="animate-pulse border-b border-slate-50">
          {COLUMNS.map((col) => (
            <td key={col.key} className="px-4 py-3">
              <div
                className="h-3 rounded bg-slate-100"
                style={{ width: col.align === 'right' ? '70%' : '85%', marginLeft: col.align === 'right' ? 'auto' : undefined }}
              />
            </td>
          ))}
        </tr>
      ))}
    </>
  )
}

// ─── Sort Icon ────────────────────────────────────────────────────────────────

function SortIcon({ columnKey, sortKey, sortDir }: { columnKey: string; sortKey: string; sortDir: SortDir }) {
  if (columnKey !== sortKey) return <ArrowUpDown className="h-3 w-3 text-slate-600 ml-1 shrink-0" />
  return sortDir === 'asc'
    ? <ArrowUp className="h-3 w-3 text-indigo-700 ml-1 shrink-0" />
    : <ArrowDown className="h-3 w-3 text-indigo-700 ml-1 shrink-0" />
}

// ─── Main Component ───────────────────────────────────────────────────────────

export function HoldingsTable({
  holdings,
  loading = false,
  limit,
  showViewAll = false,
  sectorFilter,
  onClearSectorFilter,
}: HoldingsTableProps) {
  const router                          = useRouter()
  const [sortKey, setSortKey]           = useState<SortKey>('market_value')
  const [sortDir, setSortDir]           = useState<SortDir>('desc')

  // ── Sort handler ───────────────────────────────────────────────────────────
  const handleSort = (key: SortKey) => {
    if (key === sortKey) {
      setSortDir((d) => (d === 'asc' ? 'desc' : 'asc'))
    } else {
      setSortKey(key)
      setSortDir('desc')
    }
  }

  // ── Sector-filtered + sorted + limited rows ────────────────────────────────
  const displayedHoldings = useMemo(() => {
    let list = sectorFilter
      ? holdings.filter((h) => h.sector === sectorFilter)
      : holdings

    const sorted = [...list].sort((a, b) => {
      if (sortKey === 'market_value' || sortKey === 'pnl') {
        const key = sortKey === 'market_value' ? 'market_value_exact' : 'pnl_exact'
        if (a[key] !== undefined && b[key] !== undefined) {
          const comparison = compareExactMoney(a[key], b[key])
          return sortDir === 'asc' ? comparison : -comparison
        }
      }
      const av = a[sortKey] ?? -Infinity
      const bv = b[sortKey] ?? -Infinity
      if (typeof av === 'string' && typeof bv === 'string') {
        return sortDir === 'asc' ? av.localeCompare(bv) : bv.localeCompare(av)
      }
      return sortDir === 'asc'
        ? (av as number) - (bv as number)
        : (bv as number) - (av as number)
    })

    return limit ? sorted.slice(0, limit) : sorted
  }, [holdings, sortKey, sortDir, limit, sectorFilter])

  const isTruncated    = limit !== undefined && holdings.length > limit
  const filteredCount  = sectorFilter ? holdings.filter((h) => h.sector === sectorFilter).length : holdings.length

  return (
    <div className="card overflow-hidden">
      {/* Card header */}
      <div className="flex items-center justify-between px-5 py-4 border-b border-slate-100">
        <div className="flex items-center gap-2 flex-wrap">
          <h3 className="text-sm font-semibold text-slate-800">Holdings</h3>
          {!loading && (
            <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-500">
              {sectorFilter ? filteredCount : holdings.length}
              {sectorFilter && <span className="text-slate-600"> / {holdings.length}</span>}
            </span>
          )}
          {/* Active sector filter chip */}
          {sectorFilter && (
            <span className="inline-flex items-center gap-1 rounded-full border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-[10px] font-semibold text-indigo-700">
              {sectorFilter}
              {onClearSectorFilter && (
                <button
                  onClick={onClearSectorFilter}
                  className="ml-0.5 rounded-full hover:bg-indigo-200 transition-colors p-0.5"
                  title="Clear sector filter"
                >
                  <X className="h-2.5 w-2.5" />
                </button>
              )}
            </span>
          )}
        </div>
        {showViewAll && isTruncated && (
          <a
            href="/holdings"
            className="text-xs font-medium text-indigo-600 hover:text-indigo-800 transition-colors shrink-0"
          >
            View all {holdings.length} →
          </a>
        )}
      </div>

      {/* Table */}
      <div role="region" aria-label="Scrollable holdings preview" tabIndex={0} className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-slate-100 bg-slate-50/80">
              <th className="px-4 py-3 text-left text-[11px] font-semibold text-slate-600 w-8">#</th>
              {COLUMNS.map((col) => (
                <th
                  key={col.key}
                  className={cn(
                    'px-4 py-3 text-[11px] font-semibold text-slate-500 whitespace-nowrap select-none',
                    col.align === 'right' && 'text-right',
                    col.sortable && 'cursor-pointer hover:text-slate-800 hover:bg-slate-100 transition-colors'
                  )}
                  onClick={col.sortable ? () => handleSort(col.key as SortKey) : undefined}
                >
                  <span className={cn('inline-flex items-center gap-0.5', col.align === 'right' && 'justify-end w-full')}>
                    {col.label}
                    {(col.tooltipText || col.tooltipMetric) && (
                      <TooltipHelp text={col.tooltipText} metric={col.tooltipMetric} />
                    )}
                    {col.sortable && (
                      <SortIcon columnKey={col.key} sortKey={sortKey} sortDir={sortDir} />
                    )}
                  </span>
                </th>
              ))}
            </tr>
          </thead>

          <tbody className="divide-y divide-slate-50">
            {loading ? (
              <TableSkeleton rows={8} />
            ) : displayedHoldings.length === 0 ? (
              <tr>
                <td
                  colSpan={COLUMNS.length + 1}
                  className="px-4 py-12 text-center text-sm text-slate-600"
                >
                  No holdings found.
                </td>
              </tr>
            ) : (
              displayedHoldings.map((h, index) => {
                const pnlPositive = (h.pnl ?? 0) >= 0
                const sectorColor = SECTOR_COLORS[h.sector ?? ''] ?? DEFAULT_SECTOR_COLOR

                return (
                  <tr
                    key={h.ticker}
                    className="hover:bg-indigo-50/30 transition-colors group cursor-pointer"
                    onClick={() => router.push(`/peers?ticker=${encodeURIComponent(h.ticker)}`)}
                    title={`Compare ${h.ticker} against peers →`}
                  >
                    {/* Row number */}
                    <td className="px-4 py-3 text-[11px] text-slate-600 tabular-nums font-medium">
                      {index + 1}
                    </td>

                    {/* Ticker + compare hint */}
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-1.5">
                        <span className="font-mono text-xs font-bold text-indigo-700 tracking-wide">
                          {h.ticker}
                        </span>
                        <GitCompareArrows className="h-3 w-3 text-slate-200 group-hover:text-indigo-400 transition-colors shrink-0" />
                      </div>
                    </td>

                    {/* Name */}
                    <td className="px-4 py-3 max-w-[180px]">
                      <span className="text-xs text-slate-700 truncate block" title={h.name}>
                        {h.name}
                      </span>
                    </td>

                    {/* Sector badge — styled by enrichment quality */}
                    <td className="px-4 py-3">
                      {h.sector_status === 'unknown' ? (
                        <span
                          className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium whitespace-nowrap bg-amber-100 text-amber-700 border border-amber-200"
                          title="Sector could not be resolved from any data source"
                        >
                          <span className="h-1.5 w-1.5 rounded-full bg-amber-400 shrink-0" />
                          Unknown
                        </span>
                      ) : h.sector_status === 'static_map' ? (
                        <span
                          className="inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-medium text-white whitespace-nowrap opacity-80"
                          style={{ backgroundColor: sectorColor }}
                          title="Sector resolved from static map (not live data)"
                        >
                          {h.sector ?? 'Unknown'}
                        </span>
                      ) : (
                        <span
                          className="inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-medium text-white whitespace-nowrap"
                          style={{ backgroundColor: sectorColor }}
                        >
                          {h.sector ?? 'Unknown'}
                        </span>
                      )}
                    </td>

                    {/* Quantity */}
                    <td className="px-4 py-3 text-xs text-slate-600 text-right tabular-nums">
                      {h.quantity_exact ?? h.quantity.toLocaleString('en-IN', { maximumFractionDigits: 6 })}
                    </td>

                    {/* Avg Cost */}
                    <td className="px-4 py-3 text-xs text-slate-600 text-right tabular-nums">
                      {h.currency === 'INR' ? new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', minimumFractionDigits: 2, maximumFractionDigits: 4 }).format(h.average_cost) : 'Unsupported currency'}
                    </td>

                    {/* Current Price + data source indicator */}
                    <td className="px-4 py-3 text-right">
                      <PriceObservation observation={h.price_observation} />
                    </td>

                    {/* Market Value */}
                    <td className="px-4 py-3 text-xs text-slate-800 text-right tabular-nums font-semibold">
                      {formatPositionMoney(h.market_value_exact, h.market_value)}
                    </td>

                    {/* P&L ₹ */}
                    <td className={cn(
                      'px-4 py-3 text-xs text-right tabular-nums font-semibold',
                      pnlPositive ? 'text-emerald-700' : 'text-red-700'
                    )}>
                      {h.pnl != null
                        ? (pnlPositive ? '+' : '') + formatPositionMoney(h.pnl_exact, h.pnl)
                        : '—'}
                    </td>

                    {/* P&L % */}
                    <td className={cn(
                      'px-4 py-3 text-xs text-right tabular-nums font-bold',
                      pnlPositive ? 'text-emerald-700' : 'text-red-700'
                    )}>
                      <span className="inline-flex items-center justify-end gap-0.5">
                        {h.pnl_pct != null ? (
                          <>
                            <span>{pnlPositive ? '▲' : '▼'}</span>
                            <span>{formatPositionPercent(h.pnl_pct_exact, h.pnl_pct)}</span>
                          </>
                        ) : '—'}
                      </span>
                    </td>

                    {/* Weight % with mini-bar + enrichment status dot */}
                    <td className="px-4 py-3 text-right">
                      <div className="flex items-center justify-end gap-2">
                        {/* Enrichment quality dot — only shown for uploaded portfolios */}
                        {h.enrichment_status && (
                          <span
                            className={cn(
                              'h-1.5 w-1.5 rounded-full shrink-0',
                              h.enrichment_status === 'enriched' ? 'bg-emerald-400' :
                              h.enrichment_status === 'partial'  ? 'bg-amber-400'   :
                              h.enrichment_status === 'failed'   ? 'bg-red-400'     : 'bg-slate-300'
                            )}
                            title={
                              h.enrichment_status === 'enriched' ? 'Fully enriched (sector + name + fundamentals)' :
                              h.enrichment_status === 'partial'  ? 'Partially enriched — sector or fundamentals unavailable' :
                              h.enrichment_status === 'failed'   ? 'Enrichment failed — sector unresolved' :
                              'Enrichment pending'
                            }
                          />
                        )}
                        <span className="text-xs text-slate-600 tabular-nums w-10 text-right">
                          {h.weight != null ? `${h.weight.toFixed(4)}%` : '—'}
                        </span>
                        <div className="w-10 h-1.5 rounded-full bg-slate-100 overflow-hidden hidden sm:block">
                          <div
                            className="h-full rounded-full bg-indigo-400 transition-all duration-500"
                            style={{ width: `${Math.min(h.weight ?? 0, 100)}%` }}
                          />
                        </div>
                      </div>
                    </td>
                  </tr>
                )
              })
            )}
          </tbody>

          {/* Footer: totals row */}
          {!loading && holdings.length > 0 && (
            <tfoot>
              <tr className="border-t-2 border-slate-200 bg-slate-50/80">
                <td colSpan={4} className="px-4 py-3 text-xs font-bold text-slate-700">
                  Displayed · {displayedHoldings.length} holdings · {displayedHoldings.filter(h => h.market_value_exact != null).length} priced
                </td>
                <td className="px-4 py-3" />
                <td className="px-4 py-3" />
                <td className="px-4 py-3" />
                <td className="px-4 py-3 text-xs font-bold text-slate-800 text-right tabular-nums">
                  {formatExactMoney(sumExactMoney(displayedHoldings.map(h => h.market_value_exact)))}
                </td>
                <td className={cn(
                  'px-4 py-3 text-xs font-bold text-right tabular-nums',
                  'text-slate-700'
                )}>
                  {formatExactMoney(sumExactMoney(displayedHoldings.map(h => h.pnl_exact), true))}
                </td>
                <td className="px-4 py-3" />
                <td className="px-4 py-3 text-xs font-bold text-slate-600 text-right">{displayedHoldings.every(h => h.weight != null) ? displayedHoldings.reduce((sum, h) => sum + (h.weight ?? 0), 0).toFixed(4) + '%' : '—'}</td>
              </tr>
            </tfoot>
          )}
        </table>
      </div>
    </div>
  )
}
