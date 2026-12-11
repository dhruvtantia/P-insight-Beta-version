'use client'

import { useState } from 'react'
import { ChevronDown, Info } from 'lucide-react'
import { PriceObservation } from '@/components/portfolio/PriceObservation'
import { formatPositionMoney, formatPositionPercent } from '@/lib/valuation'
import { cn } from '@/lib/utils'
import type { SincePurchaseResponse, SincePurchaseHolding } from '@/types'

export function SincePurchasePanel({ data }: { data: SincePurchaseResponse }) {
  const [expanded, setExpanded] = useState(false)
  const { summary, holdings } = data

  const hasPnl        = summary.total_pnl !== null
  const totalPnl      = summary.total_pnl ?? 0
  const isPositive    = totalPnl >= 0

  return (
    <div className="card overflow-hidden">
      {/* ── Header ── */}
      <div className="flex items-center justify-between px-5 py-4 border-b border-slate-100">
        <div>
          <h3 className="text-sm font-semibold text-slate-800">Since Purchase</h3>
          <p className="text-xs text-slate-500 mt-0.5">
            Position price change vs reported average cost
          </p>
        </div>
        {hasPnl && (
          <div className={cn(
            'text-right',
            isPositive ? 'text-emerald-600' : 'text-red-500',
          )}>
            <p className="text-base font-bold tabular-nums">
              {isPositive ? '+' : ''}{formatPositionMoney(summary.total_pnl_exact, summary.total_pnl)}
            </p>
            <p className="text-xs font-medium tabular-nums">
              {formatPositionPercent(summary.total_pnl_pct_exact, summary.total_pnl_pct)}
            </p>
          </div>
        )}
      </div>

      <p className="px-5 py-2 text-xs text-slate-500">{summary.priced_holdings ?? 0}/{holdings.length} holdings priced · {summary.coverage_pct ?? 0}% coverage</p>
      {/* ── Summary strip ── */}
      <div className="grid grid-cols-3 divide-x divide-slate-100 border-b border-slate-100">
        <div className="px-4 py-3 text-center">
          <p className="text-[10px] text-slate-400 uppercase tracking-wide mb-0.5">Position cost</p>
          <p className="text-sm font-semibold text-slate-800 tabular-nums">
            {formatPositionMoney(summary.total_invested_exact, summary.total_invested)}
          </p>
        </div>
        <div className="px-4 py-3 text-center">
          <p className="text-[10px] text-slate-400 uppercase tracking-wide mb-0.5">{summary.valuation_complete === false ? 'Available value (partial)' : 'Current value'}</p>
          <p className="text-sm font-semibold text-slate-800 tabular-nums">
            {formatPositionMoney(summary.total_current_value_exact, summary.total_current_value)}
          </p>
        </div>
        <div className="px-4 py-3 text-center">
          <p className="text-[10px] text-slate-400 uppercase tracking-wide mb-0.5">Winners / Losers</p>
          <p className="text-sm font-semibold tabular-nums">
            <span className="text-emerald-600">{summary.winners}↑</span>
            {' / '}
            <span className="text-red-500">{summary.losers}↓</span>
            {summary.flat > 0 && (
              <span className="text-slate-400 ml-1">·{summary.flat}—</span>
            )}
          </p>
        </div>
      </div>

      {/* ── Per-holding table (top 5 + expand) ── */}
      <div>
        {holdings.slice(0, expanded ? holdings.length : 5).map((h: SincePurchaseHolding) => {
          const positive = (h.pnl ?? 0) >= 0
          const hasPrice = h.pnl !== null
          return (
            <div
              key={h.ticker}
              className="flex items-center gap-3 px-5 py-2.5 border-b border-slate-50 last:border-0 hover:bg-slate-50/50"
            >
              <div className="flex-1 min-w-0">
                <div className="flex items-center gap-2">
                  <span className="text-xs font-semibold text-slate-800 font-mono">{h.ticker}</span>
                  {h.sector && (
                    <span className="text-[10px] text-slate-400 truncate max-w-[80px]">{h.sector}</span>
                  )}
                </div>
                <p className="text-[10px] text-slate-400 mt-0.5">
                  {h.quantity_exact ?? h.quantity.toLocaleString('en-IN', { maximumFractionDigits: 6 })} × ₹{h.average_cost.toLocaleString('en-IN', { maximumFractionDigits: 4 })}
                  
                </p>
                <PriceObservation observation={h.price_observation} />
              </div>

              <div className="shrink-0 text-right">
                {hasPrice ? (
                  <>
                    <p className={cn(
                      'text-xs font-semibold tabular-nums',
                      positive ? 'text-emerald-600' : 'text-red-500',
                    )}>
                      {positive ? '+' : ''}{formatPositionMoney(h.pnl_exact, h.pnl)}
                    </p>
                    <p className={cn(
                      'text-[10px] tabular-nums',
                      positive ? 'text-emerald-500' : 'text-red-400',
                    )}>
                      {formatPositionPercent(h.pnl_pct_exact, h.pnl_pct)}
                    </p>
                  </>
                ) : (
                  <p className="text-[10px] text-slate-400">No price</p>
                )}
              </div>
            </div>
          )
        })}

        {/* Expand / collapse */}
        {holdings.length > 5 && (
          <button
            onClick={() => setExpanded(e => !e)}
            className="w-full flex items-center justify-center gap-1.5 py-2.5 text-xs text-indigo-600 hover:text-indigo-800 hover:bg-indigo-50/50 transition-colors"
          >
            <ChevronDown className={cn('h-3.5 w-3.5 transition-transform', expanded ? 'rotate-180' : '')} />
            {expanded ? 'Show less' : `Show all ${holdings.length} holdings`}
          </button>
        )}
      </div>

      {/* ── Price freshness note ── */}
      <div className="px-5 py-2.5 border-t border-slate-100 bg-slate-50/50 flex items-start gap-1.5">
        <Info className="h-3 w-3 shrink-0 text-slate-400 mt-0.5" />
        <p className="text-[10px] text-slate-400">{summary.price_freshness_note}</p>
      </div>
    </div>
  )
}

