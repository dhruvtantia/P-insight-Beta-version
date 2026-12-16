'use client'

import { usesPersonalFeed, PERSONAL_FEED_NOTICE } from '@/lib/personalFeed'
import { PriceObservation } from '@/components/portfolio/PriceObservation'
import { formatPositionMoney, formatPositionPercent } from '@/lib/valuation'

import { usePortfolio }         from '@/hooks/usePortfolio'
import { HoldingsSkeleton }     from '@/components/ui/PageSkeletons'
import { TooltipHelp }          from '@/components/common/TooltipHelp'
import { SECTOR_COLORS, DEFAULT_SECTOR_COLOR } from '@/constants'
import { cn }                   from '@/lib/utils'
import { buildDashboardView }   from '@/lib/dashboardView'

export default function HoldingsPage() {
  const { holdings, sectors, summary, meta, loading, error, refetch } = usePortfolio()
  const view = buildDashboardView({ holdings, sectors, summary })
  const costWeights = new Map(view.tableHoldings.map(h => [h.ticker, h.weight]))

  if (loading) return <HoldingsSkeleton />
  if (error) return <section role="alert" className="space-y-3 text-sm text-red-800"><p>{error}</p><button type="button" onClick={refetch} className="underline">Retry holdings</button></section>

  return (
    <div className="min-w-0 space-y-6">
      <header><h1 className="text-xl font-bold text-slate-900">Holdings</h1><p className="mt-1 text-sm text-slate-600">{meta?.portfolio_name} · Revision {meta?.revision_id ?? "—"}</p></header>
      {summary?.valuation_complete === false && <p role="status" className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">Partial price coverage: {summary.priced_holdings ?? 0} of {summary.num_holdings} holdings have usable prices. Available value covers only that subset; whole-portfolio P&amp;L is unavailable.</p>}
      {usesPersonalFeed(holdings) && <p role="note" className="rounded-lg bg-sky-50 px-4 py-2 text-sm text-sky-900">{PERSONAL_FEED_NOTICE}</p>}
      {view.note && <p role="status" className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">{view.note}. Weights below are shares of cost, not market value.</p>}
      {holdings.length === 0 && <p className="text-sm text-slate-600">No saved holdings. Upload a portfolio to begin.</p>}
      {/* Summary strip */}
      {summary && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
          {[
            { label: summary.valuation_complete === false ? 'Available value' : 'Total Value', value: formatPositionMoney(summary.total_value_exact, summary.total_value) },
            { label: 'Total Cost',  value: formatPositionMoney(summary.total_cost_exact, summary.total_cost) },
            { label: 'Total P&L',   value: formatPositionMoney(summary.total_pnl_exact, summary.total_pnl), colored: true, positive: summary.total_pnl != null && summary.total_pnl >= 0 },
            { label: 'P&L %',       value: formatPositionPercent(summary.total_pnl_pct_exact, summary.total_pnl_pct), colored: true, positive: summary.total_pnl_pct != null && summary.total_pnl_pct >= 0 },
          ].map(({ label, value, colored, positive }) => (
            <div key={label} className="card p-4">
              <p className="text-xs text-slate-500 mb-1">{label}</p>
              <p className={cn('text-lg font-bold', colored ? (positive ? 'text-gain' : 'text-loss') : 'text-slate-900')}>
                {value}
              </p>
            </div>
          ))}
        </div>
      )}

      {/* Holdings table */}
      <div className="card overflow-hidden">
        <div className="flex items-center justify-between px-5 py-4 border-b border-slate-100">
          <h3 className="text-sm font-semibold text-slate-800">
            All Holdings · {holdings.length} stocks
          </h3>
        </div>
        <div role="region" aria-label="Scrollable saved holdings" tabIndex={0} className="overflow-x-auto">
          <table aria-label="Saved holdings" className="w-full text-sm">
            <thead>
              <tr className="bg-slate-50 border-b border-slate-100">
                {[
                  { label: 'Ticker' },
                  { label: 'Name' },
                  { label: 'Sector' },
                  { label: 'Qty' },
                  { label: 'Avg Cost' },
                  { label: 'CMP' },
                  { label: 'Market Value' },
                  { label: 'P&L' },
                  { label: 'P&L %' },
                  { label: view.basis === 'cost' ? 'Weight % (by cost)' : 'Weight %', tooltip: view.basis === 'cost' ? 'Share of total cost basis. Market prices are not available yet, so this is not a market weight.' : 'The percentage of total portfolio value this holding represents.' },
                ].map(({ label, tooltip }) => (
                  <th key={label} className="px-4 py-3 text-left text-xs font-semibold text-slate-500 whitespace-nowrap">
                    <span className="flex items-center gap-1">
                      {label}
                      {tooltip && <TooltipHelp text={tooltip} />}
                    </span>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-50">
              {holdings.map((h) => (
                <tr key={h.ticker} className="hover:bg-slate-50 transition-colors">
                  <td className="px-4 py-3 font-mono text-xs font-bold text-indigo-700 whitespace-nowrap">{h.ticker}</td>
                  <td className="px-4 py-3 text-xs text-slate-700 max-w-[160px] truncate">{h.name}</td>
                  <td className="px-4 py-3">
                    <span
                      className="inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-medium bg-slate-100 text-slate-800"
                      style={{ borderLeft: '3px solid ' + (SECTOR_COLORS[h.sector ?? ''] ?? DEFAULT_SECTOR_COLOR) }}
                    >
                      {h.sector ?? 'Unknown'}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-600 text-right">{h.quantity_exact ?? h.quantity}</td>
                  <td className="px-4 py-3 text-xs text-slate-600 text-right">{h.currency === 'INR' ? new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', minimumFractionDigits: 2, maximumFractionDigits: 4 }).format(h.average_cost) : 'Unsupported currency'}</td>
                  <td className="px-4 py-3 text-xs font-medium text-slate-700 text-right">
                    <PriceObservation observation={h.price_observation} />
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-700 text-right font-medium">
                    {formatPositionMoney(h.market_value_exact, h.market_value)}
                  </td>
                  <td className={cn('px-4 py-3 text-xs font-semibold text-right', (h.pnl ?? 0) >= 0 ? 'text-gain' : 'text-loss')}>
                    {formatPositionMoney(h.pnl_exact, h.pnl)}
                  </td>
                  <td className={cn('px-4 py-3 text-xs font-bold text-right', (h.pnl_pct ?? 0) >= 0 ? 'text-gain' : 'text-loss')}>
                    {h.pnl_pct != null ? formatPositionPercent(h.pnl_pct_exact, h.pnl_pct) : '—'}
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-500 text-right">
                    {(() => { const w = view.basis === 'cost' ? costWeights.get(h.ticker) : h.weight; return w != null ? `${w.toFixed(4)}%` : '—' })()}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
