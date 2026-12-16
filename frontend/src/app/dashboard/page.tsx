'use client'

import { usesPersonalFeed, PERSONAL_FEED_NOTICE } from '@/lib/personalFeed'
import Link from 'next/link'
import { usePortfolio } from '@/hooks/usePortfolio'
import { useFilterStore } from '@/store/filterStore'
import { PortfolioSummaryCards } from '@/components/modules/PortfolioSummaryCards'
import { HoldingsTable } from '@/components/modules/HoldingsTable'
import { SectorAllocationChart } from '@/components/charts/SectorAllocationChart'
import { TopHoldingsChart } from '@/components/charts/TopHoldingsChart'
import { RiskSnapshotCard } from '@/components/risk/RiskSnapshotCard'
import { buildDashboardView } from '@/lib/dashboardView'
import { DataClassificationBadge } from '@/components/portfolio/DataClassificationBadge'

export default function DashboardPage() {
  const { holdings, summary, sectors, meta, loading, error, stale, refetch } = usePortfolio()
  const { selectedSector, toggleSector, clearFilters } = useFilterStore()
  const view = buildDashboardView({ holdings, sectors, summary })
  return <div className="mx-auto max-w-[1400px] space-y-6">
    <header className="flex flex-wrap items-start justify-between gap-3">
      <div><h1 className="text-xl font-bold text-slate-900">Dashboard</h1>
        <p className="mt-1 text-sm text-slate-600">{meta?.portfolio_name ?? 'Your saved portfolio'}
          {meta?.revision_id != null && ' · Revision ' + meta.revision_id}</p>
      </div>
      <button type="button" onClick={refetch} disabled={loading} className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm text-slate-800 disabled:opacity-50">Reload portfolio</button>
    </header>
    {meta && <DataClassificationBadge classification={meta.data_classification} />}
    {error && <section role="alert" className="space-y-2 rounded-lg bg-amber-50 p-4 text-sm text-amber-900">
      <h2 className="font-semibold">{stale ? 'Showing stale portfolio data' : 'Portfolio data unavailable'}</h2>
      <p>{error}</p><button type="button" onClick={refetch} className="font-semibold underline">Retry</button>
    </section>}
    {loading && <p role="status" className="text-sm text-slate-600">Loading your saved portfolio…</p>}
    {!loading && !error && holdings.length === 0 && <section className="card space-y-4 p-6">
      <h2 className="text-lg font-semibold text-slate-900">No portfolio uploaded yet</h2>
      <p className="text-sm text-slate-600">Upload your holdings to review saved positions, available values and allocation.</p>
      <Link href="/upload?new=1" className="inline-block rounded-lg bg-indigo-700 px-4 py-3 text-sm font-semibold text-white">Upload portfolio</Link>
    </section>}
    {(!error || stale) && (loading || holdings.length > 0) && <>
      <section aria-label="Portfolio summary"><PortfolioSummaryCards summary={summary} loading={loading} /></section>
      {usesPersonalFeed(holdings) && <p role="note" className="rounded-lg bg-sky-50 px-4 py-2 text-sm text-sky-900">{PERSONAL_FEED_NOTICE}</p>}
      {view.note && <p role="note" className="rounded-lg bg-amber-50 px-4 py-2 text-sm text-amber-900">{view.note}</p>}
      <section aria-label="Allocation overview" className="grid min-w-0 grid-cols-1 gap-5 lg:grid-cols-2">
        <SectorAllocationChart sectors={view.sectors} loading={loading} selectedSector={selectedSector} onSectorClick={toggleSector} />
        <TopHoldingsChart holdings={view.holdings} loading={loading} limit={8} valueLabel={view.basis === 'cost' ? 'by cost' : undefined} />
      </section>
      <section aria-label="Concentration and diversification"><RiskSnapshotCard snapshot={view.riskSnapshot} loading={loading} compact /></section>
      <HoldingsTable holdings={view.tableHoldings} loading={loading} limit={5} showViewAll sectorFilter={selectedSector} onClearSectorFilter={clearFilters} />
    </>}
  </div>
}
