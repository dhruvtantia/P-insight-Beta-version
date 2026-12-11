/** Exact INR display/aggregation. Never convert authoritative paise to Number. */
const MONEY = /^(-?)(\d{1,30})\.(\d{2})$/

function paise(value: string | null | undefined): bigint | null {
  if (value == null) return null
  const match = MONEY.exec(value)
  if (!match) return null
  return (BigInt(match[2]) * BigInt(100) + BigInt(match[3])) * (match[1] ? -BigInt(1) : BigInt(1))
}

export function formatExactMoney(value: string | null | undefined): string {
  const amount = paise(value)
  if (amount == null) return '—'
  const absolute = amount < BigInt(0) ? -amount : amount
  return `${amount < BigInt(0) ? '-' : ''}₹${new Intl.NumberFormat('en-IN').format(absolute / BigInt(100))}.${String(absolute % BigInt(100)).padStart(2, '0')}`
}

export function formatPositionMoney(value: string | null | undefined, legacy?: number | null): string {
  if (value !== undefined) return formatExactMoney(value)
  return legacy == null || !Number.isFinite(legacy) ? '—' : new Intl.NumberFormat('en-IN', {
    style: 'currency', currency: 'INR', minimumFractionDigits: 2, maximumFractionDigits: 2,
  }).format(legacy)
}

export function compareExactMoney(a: string | null | undefined, b: string | null | undefined): number {
  const left = paise(a)
  const right = paise(b)
  if (left == null) return right == null ? 0 : -1
  if (right == null) return 1
  return left < right ? -1 : left > right ? 1 : 0
}

export function formatPositionPercent(value: string | null | undefined, legacy?: number | null): string {
  if (value === undefined) return legacy == null || !Number.isFinite(legacy) ? '—' : `${legacy >= 0 ? '+' : ''}${legacy.toFixed(4)}%`
  if (value == null) return '—'
  const match = /^(-?)(\d{1,30})\.(\d{4})$/.exec(value)
  if (!match) return '—'
  return `${match[1] || '+'}${new Intl.NumberFormat('en-IN').format(BigInt(match[2]))}.${match[3]}%`
}

export function sumExactMoney(values: (string | null | undefined)[], requireComplete = false): string | null {
  let total = BigInt(0)
  let known = 0
  for (const value of values) {
    const amount = paise(value)
    if (amount == null) {
      if (requireComplete || value != null) return null
    } else {
      known++
      total += amount
    }
  }
  if (!known) return null
  const absolute = total < BigInt(0) ? -total : total
  return `${total < BigInt(0) ? '-' : ''}${absolute / BigInt(100)}.${String(absolute % BigInt(100)).padStart(2, '0')}`
}
