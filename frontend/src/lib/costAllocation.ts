/**
 * Cost-based allocation fallback.
 *
 * When the backend has no usable prices (`summary.allocation_available === false`)
 * the market-value charts are empty. These helpers rebuild them from what the
 * investor paid (`cost_basis`) so the dashboard still shows concentration.
 * The result is always labelled with COST_BASIS_LABEL: cost is not a current value.
 */
import type { Holding, SectorAllocation, PortfolioSummary } from '@/types'

export type AllocationBasis = 'market' | 'cost'

export const COST_BASIS_LABEL = 'By cost: prices not available yet'

export function allocationBasis(
  summary: Pick<PortfolioSummary, 'allocation_available'> | null,
): AllocationBasis {
  return summary !== null && summary.allocation_available === false ? 'cost' : 'market'
}

function eligible(holdings: Holding[]): Holding[] {
  return holdings.filter(h => typeof h.cost_basis === 'number' && Number.isFinite(h.cost_basis) && h.cost_basis > 0)
}

/** Shares of `values` in percent, 4 dp, summing to exactly 100 (remainder goes to the largest). */
function shares(values: number[]): number[] {
  const total = values.reduce((s, v) => s + v, 0)
  if (!total) return values.map(() => 0)
  const units = values.map(v => Math.floor((v / total) * 1_000_000))
  const largest = values.indexOf(Math.max(...values))
  units[largest] += 1_000_000 - units.reduce((s, u) => s + u, 0)
  return units.map(u => u / 10_000)
}

export function costWeightedHoldings(holdings: Holding[]): Holding[] {
  const rows = [...eligible(holdings)].sort((a, b) => (b.cost_basis as number) - (a.cost_basis as number))
  const weights = shares(rows.map(r => r.cost_basis as number))
  return rows.map((h, i) => ({
    ...h,
    market_value: h.cost_basis as number,
    market_value_exact: h.cost_basis_exact ?? null,
    weight: weights[i],
    available_weight_pct: weights[i],
    market_value_uses_fallback: true,
  }))
}

export function costSectorAllocation(holdings: Holding[]): SectorAllocation[] {
  const groups = new Map<string, { value: number; count: number }>()
  for (const h of eligible(holdings)) {
    const sector = h.sector?.trim() || 'Unclassified'
    const g = groups.get(sector) ?? { value: 0, count: 0 }
    g.value += h.cost_basis as number
    g.count += 1
    groups.set(sector, g)
  }
  const sorted = [...groups.entries()].sort((a, b) => b[1].value - a[1].value || a[0].localeCompare(b[0]))
  const weights = shares(sorted.map(([, g]) => g.value))
  return sorted.map(([sector, g], i) => ({
    sector,
    value: g.value,
    weight_pct: weights[i],
    num_holdings: g.count,
    priced_holdings: g.count,
    missing_holdings: 0,
    coverage_pct: 100,
    allocation_available: true,
    valuation_complete: true,
  }))
}
