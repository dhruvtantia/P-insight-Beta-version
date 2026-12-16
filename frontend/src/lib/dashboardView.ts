/**
 * Picks which allocation data the dashboard shows.
 * Market data passes through untouched; when the backend has no usable prices the
 * view is rebuilt by cost and labelled, so cost and market values are never mixed.
 */
import type { Holding, PortfolioSummary, RiskSnapshot, SectorAllocation } from '@/types'
import { computeRiskSnapshot } from '@/lib/risk'
import {
  allocationBasis,
  costSectorAllocation,
  costWeightedHoldings,
  COST_BASIS_LABEL,
  type AllocationBasis,
} from '@/lib/costAllocation'

export interface DashboardView {
  basis: AllocationBasis
  holdings: Holding[]
  /** Every holding, for the table: cost weights where a cost exists, blank sectors labelled to match the chart. */
  tableHoldings: Holding[]
  sectors: SectorAllocation[]
  riskSnapshot: RiskSnapshot | null
  note: string | null
}

export function buildDashboardView(input: {
  holdings: Holding[]
  sectors: SectorAllocation[]
  summary: PortfolioSummary | null
}): DashboardView {
  const basis = allocationBasis(input.summary)
  const holdings = basis === 'cost' ? costWeightedHoldings(input.holdings) : input.holdings
  const sectors = basis === 'cost' ? costSectorAllocation(input.holdings) : input.sectors
  let tableHoldings = input.holdings
  if (basis === 'cost') {
    const weighted = new Map(holdings.map(h => [h.ticker, h]))
    tableHoldings = input.holdings.map(h => ({
      ...(weighted.get(h.ticker) ?? h),
      sector: h.sector?.trim() || 'Unclassified',
    }))
  }
  return {
    basis,
    holdings,
    tableHoldings,
    sectors,
    riskSnapshot: computeRiskSnapshot(holdings, sectors, input.summary),
    note: basis === 'cost' && holdings.length > 0 ? COST_BASIS_LABEL : null,
  }
}
