/**
 * Sample portfolio for the landing preview. Entirely fictional: invented company
 * names, invented amounts. Metrics come from the same functions the dashboard uses,
 * by cost, so the preview shows how the real numbers are computed.
 */
import type { Holding } from '@/types'
import { costSectorAllocation, costWeightedHoldings } from '@/lib/costAllocation'
import { computeRiskSnapshot } from '@/lib/risk'

const rows: Array<[string, string, string, number]> = [
  ['SMPLBANK', 'Sample Bank Ltd', 'Financials', 310000],
  ['DEMOTECH', 'Demo Technologies Ltd', 'Information Technology', 240000],
  ['EXAMPWR', 'Example Power Ltd', 'Utilities', 170000],
  ['MOCKFMCG', 'Mock Consumer Goods Ltd', 'Consumer Staples', 140000],
  ['TESTPHRM', 'Test Pharma Ltd', 'Health Care', 110000],
  ['FAKEAUTO', 'Fake Motors Ltd', 'Consumer Discretionary', 80000],
  ['DUMMYINF', 'Dummy Infra Ltd', 'Industrials', 50000],
]

export const SAMPLE_HOLDINGS: Holding[] = rows.map(([ticker, name, sector, cost]) => ({
  ticker, name, sector, quantity: 1, average_cost: cost, cost_basis: cost, current_price: null,
}))

export function sampleHealth() {
  const holdings = costWeightedHoldings(SAMPLE_HOLDINGS)
  const sectors = costSectorAllocation(SAMPLE_HOLDINGS)
  const snapshot = computeRiskSnapshot(holdings, sectors, null)
  if (!snapshot) throw new Error('sample portfolio must produce a snapshot')
  return { snapshot, top5: holdings.slice(0, 5) }
}
