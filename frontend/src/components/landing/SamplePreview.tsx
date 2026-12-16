import { TooltipHelp } from '@/components/common/TooltipHelp'
import { sampleHealth } from '@/lib/sampleHealth'
import { hhiStatus, diversificationScoreStatus } from '@/lib/risk'
import { cn } from '@/lib/utils'

const tone = { good: 'text-emerald-700', warning: 'text-amber-700', danger: 'text-red-700', neutral: 'text-slate-900' } as const

function Metric({ label, tip, value, status }: { label: string; tip: string; value: string; status?: keyof typeof tone }) {
  return <div className="rounded-lg border border-slate-200 p-3">
    <p className="flex items-center gap-1 text-xs font-medium text-slate-600">{label}<TooltipHelp metric={tip} /></p>
    <p className={cn('mt-1 text-2xl font-semibold tabular-nums', tone[status ?? 'neutral'])}>{value}</p>
  </div>
}

export function SamplePreview() {
  const { snapshot, top5 } = sampleHealth()
  return <section aria-labelledby="sample-title" className="rounded-2xl border border-slate-200 bg-white p-5 shadow-card sm:p-6">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 id="sample-title" className="text-lg font-semibold text-slate-900">Portfolio health, at a glance</h2>
      <span className="rounded-full bg-amber-50 px-2.5 py-1 text-xs font-medium text-amber-900">Sample portfolio · invented data</span>
    </div>
    <p className="mt-1 text-sm text-slate-600">Weights are by amount invested, because live prices are not connected yet.</p>
    <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
      <Metric label="Diversification score (0–100)" tip="diversification_score" value={String(snapshot.diversification_score)} status={diversificationScoreStatus(snapshot.diversification_score)} />
      <Metric label="HHI" tip="hhi" value={snapshot.hhi.toFixed(2)} status={hhiStatus(snapshot.hhi)} />
      <Metric label="Effective N" tip="effective_n" value={snapshot.effective_n.toFixed(1)} />
      <Metric label="Top 5 concentration" tip="concentration" value={snapshot.top5_weight.toFixed(1) + '%'} />
    </div>
    <h3 className="mt-5 flex items-center gap-1 text-sm font-semibold text-slate-900">Top 5 holdings<TooltipHelp metric="top_holdings" /></h3>
    <ul className="mt-2 space-y-2">
      {top5.map(h => { const w = h.weight ?? 0; return <li key={h.ticker} className="grid grid-cols-[1fr_auto] items-center gap-x-3 text-sm">
        <span className="truncate text-slate-800">{h.name}<span className="ml-2 text-xs text-slate-500">{h.sector}</span></span>
        <span className="flex items-center gap-1 tabular-nums text-slate-800">{w.toFixed(1)}%<TooltipHelp metric="portfolio_weight" /></span>
        <span className="col-span-2 h-1.5 overflow-hidden rounded bg-slate-100" aria-hidden><span className="block h-full rounded bg-indigo-600" style={{ width: w + '%' }} /></span>
      </li> })}
    </ul>
  </section>
}
