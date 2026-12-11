import type { components } from '@/generated/api-types'

type Observation = components['schemas']['Observation']

export function PriceObservation({ observation }: { observation?: Observation | null }) {
  const state = observation?.quality ?? 'unknown'
  const value = observation?.value
  const amount = typeof value === 'number' && observation?.currency === 'INR' ? new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', minimumFractionDigits: 2, maximumFractionDigits: 4 }).format(value) : '—'
  return <div className="text-right text-xs" aria-label={`Price ${state}`}>
    <span className="font-medium tabular-nums">{amount}</span>
    <span className="ml-1 rounded border border-slate-200 px-1 text-[10px]">{state.replaceAll('_', ' ')}</span>
    <p className="mt-1 text-[10px] text-slate-500">{observation?.source ?? 'unverified'} · {observation?.currency ?? 'currency unknown'} · {observation?.unit ?? 'unit unknown'}</p>
    <p className="text-[10px] text-slate-500">{observation?.as_of
      ? `${observation.timestamp_kind === 'recorded' ? 'Recorded' : 'As of'} ${new Date(observation.as_of).toISOString()}`
      : 'Timestamp unavailable'}</p>
  </div>
}
