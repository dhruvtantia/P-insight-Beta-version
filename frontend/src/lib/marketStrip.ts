/**
 * Market strip model for the landing page.
 *
 * No approved price feed exists yet (backend/app/core/provider_policy.py), so the
 * strip shows every instrument as unavailable. When a feed is approved, pass a
 * MarketSnapshot to buildMarketStrip and the same layout shows real values.
 * Nothing here ever invents a number.
 */
export type StripGroup = 'Indices' | 'Commodities' | 'Currencies'

export interface StripInstrument {
  id: string
  label: string
  group: StripGroup
  /** Key into METRIC_TOOLTIPS. */
  tooltip: string
  unit: 'points' | 'inr' | 'usd'
}

export const STRIP_INSTRUMENTS: StripInstrument[] = [
  { id: 'nifty50', label: 'Nifty 50', group: 'Indices', tooltip: 'strip_nifty50', unit: 'points' },
  { id: 'sensex', label: 'Sensex', group: 'Indices', tooltip: 'strip_sensex', unit: 'points' },
  { id: 'banknifty', label: 'Bank Nifty', group: 'Indices', tooltip: 'strip_banknifty', unit: 'points' },
  { id: 'gold', label: 'Gold', group: 'Commodities', tooltip: 'strip_gold', unit: 'inr' },
  { id: 'silver', label: 'Silver', group: 'Commodities', tooltip: 'strip_silver', unit: 'inr' },
  { id: 'crude', label: 'Crude oil', group: 'Commodities', tooltip: 'strip_crude', unit: 'usd' },
  { id: 'usdinr', label: 'USD/INR', group: 'Currencies', tooltip: 'strip_usdinr', unit: 'inr' },
  { id: 'eurinr', label: 'EUR/INR', group: 'Currencies', tooltip: 'strip_eurinr', unit: 'inr' },
]

export interface MarketQuote {
  value: number
  /** Day change in percent, e.g. 0.42 means +0.42%. */
  changePct: number
  /** ISO timestamp of the observation. */
  asOf: string
}
export type MarketSnapshot = Record<string, MarketQuote | undefined>

export type StripItem =
  | (StripInstrument & { state: 'unavailable' })
  | (StripInstrument & { state: 'ready'; value: string; changeText: string; direction: 'up' | 'down' | 'flat'; asOf: string })

export interface MarketStrip {
  /** 'unavailable' when no instrument has a usable quote. */
  status: 'unavailable' | 'partial' | 'ready'
  items: StripItem[]
  /** One honest line to show beside the strip. */
  notice: string
}

const NO_FEED_NOTICE = 'Live market prices are not connected yet. Nothing here is a quote.'

function usable(q: MarketQuote | undefined): q is MarketQuote {
  return !!q && Number.isFinite(q.value) && Number.isFinite(q.changePct) && !Number.isNaN(Date.parse(q.asOf))
}

export function formatQuoteValue(value: number, unit: StripInstrument['unit']): string {
  const digits = unit === 'points' ? 2 : 2
  const n = new Intl.NumberFormat('en-IN', { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(value)
  return unit === 'inr' ? '₹' + n : unit === 'usd' ? '$' + n : n
}

export function formatChangePct(changePct: number): { text: string; direction: 'up' | 'down' | 'flat' } {
  const rounded = Math.round(changePct * 100) / 100
  if (rounded === 0) return { text: '0.00%', direction: 'flat' }
  return { text: (rounded > 0 ? '+' : '−') + Math.abs(rounded).toFixed(2) + '%', direction: rounded > 0 ? 'up' : 'down' }
}

export function buildMarketStrip(snapshot: MarketSnapshot | null | undefined): MarketStrip {
  const items: StripItem[] = STRIP_INSTRUMENTS.map(inst => {
    const q = snapshot?.[inst.id]
    if (!usable(q)) return { ...inst, state: 'unavailable' as const }
    const change = formatChangePct(q.changePct)
    return { ...inst, state: 'ready' as const, value: formatQuoteValue(q.value, inst.unit),
      changeText: change.text, direction: change.direction, asOf: q.asOf }
  })
  const ready = items.filter(i => i.state === 'ready').length
  if (ready === 0) return { status: 'unavailable', items, notice: NO_FEED_NOTICE }
  if (ready < items.length) return { status: 'partial', items, notice: 'Some instruments are unavailable right now.' }
  return { status: 'ready', items, notice: 'Prices may be delayed. Shown for information only.' }
}
