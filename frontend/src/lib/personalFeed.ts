/** Flags prices that came from the owner's personal-use yfinance feed (local dev only). */
import type { Holding } from '@/types'

export const PERSONAL_FEED_NOTICE =
  'Prices come from Yahoo Finance via yfinance, for personal use only. Unverified; not for redistribution.'

export function usesPersonalFeed(holdings: Pick<Holding, 'price_observation'>[]): boolean {
  return holdings.some(h => {
    const source = (h.price_observation?.source ?? '').toLowerCase()
    return source.includes('yfinance') || source === 'personal_feed'
  })
}
