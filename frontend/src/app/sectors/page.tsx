'use client'

import { useFilterStore } from '@/store/filterStore'
import { usePortfolio }            from '@/hooks/usePortfolio'
import { AllocationSkeleton }      from '@/components/ui/PageSkeletons'
import { TooltipHelp }             from '@/components/common/TooltipHelp'
import { SectorAllocationChart }   from '@/components/charts/SectorAllocationChart'
import { SECTOR_COLORS, DEFAULT_SECTOR_COLOR } from '@/constants'
import { formatPositionMoney } from '@/lib/valuation'
import { cn }                      from '@/lib/utils'
import { buildDashboardView }      from '@/lib/dashboardView'

export default function SectorsPage() {
  const { holdings, sectors: marketSectors, summary, loading, error, refetch } = usePortfolio()
  const view = buildDashboardView({ holdings, sectors: marketSectors, summary })
  const sectors = view.sectors
  const byCost = view.basis === 'cost'
  const { selectedSector, toggleSector, clearFilters } = useFilterStore()

  if (loading) return <AllocationSkeleton />
  if (error) return <section role="alert" className="space-y-3 text-sm text-red-800"><p>{error}</p><button type="button" onClick={refetch} className="underline">Retry allocation</button></section>

  function handleSectorClick(sector: string) {
    toggleSector(sector)
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-900">Sector Allocation</h1>
        <p className="text-sm text-slate-500 mt-1">
          {byCost ? 'Shares of cost basis, grouped by sector. Prices are not available yet.' : 'Shares of available priced value, grouped by sector. Holdings without usable prices are excluded.'}
        </p>
      </div>

      {view.note && <p role="status" className="text-sm text-amber-900">{view.note}. Shares below are of cost basis.</p>}
      {byCost && !view.note && <p role="status" className="text-sm text-amber-900">Allocation is unavailable: no prices and no usable cost basis.</p>}
      {/* Donut chart */}
      <SectorAllocationChart
        sectors={sectors}
        loading={loading}
        selectedSector={selectedSector}
        onSectorClick={handleSectorClick}
      />

      {/* Sector breakdown table */}
      <div className="card overflow-hidden">
        <div className="flex items-center gap-2 px-5 py-4 border-b border-slate-100">
          <h3 className="text-sm font-semibold text-slate-800">Sector Breakdown</h3>
          <TooltipHelp metric="sector_concentration" />
          {selectedSector && (
            <button
              onClick={clearFilters}
              className="ml-auto text-xs text-indigo-600 hover:text-indigo-800 font-medium"
            >
              Clear filter ✕
            </button>
          )}
        </div>
        <div role="region" aria-label="Scrollable allocation" tabIndex={0} className="overflow-x-auto">
          <table aria-label={byCost ? 'Allocation of cost basis' : 'Allocation of available priced value'} className="w-full text-sm">
            <thead>
              <tr className="bg-slate-50 border-b border-slate-100">
                {['Sector', 'Holdings', byCost ? 'Cost (₹)' : 'Value (₹)', byCost ? 'Weight % (by cost)' : 'Weight %', 'Bar'].map((h) => (
                  <th key={h} className="px-4 py-3 text-left text-xs font-semibold text-slate-500">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-50">
              {sectors
                .slice()
                .sort((a, b) => b.weight_pct - a.weight_pct)
                .map((s) => {
                  const isSelected = selectedSector === s.sector
                  const isFaded    = !!selectedSector && !isSelected
                  return (
                    <tr
                      key={s.sector}
                      className={cn(
                        'cursor-pointer transition-colors',
                        isSelected ? 'bg-indigo-50' : 'hover:bg-slate-50',
                        isFaded && 'opacity-40',
                      )}
                    >
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2">
                          <div
                            className="h-3 w-3 rounded-full shrink-0"
                            style={{ backgroundColor: SECTOR_COLORS[s.sector] ?? DEFAULT_SECTOR_COLOR }}
                          />
                          <span className={cn(
                            'text-xs font-medium',
                            isSelected ? 'text-indigo-800 font-semibold' : 'text-slate-800',
                          )}>
                            <button type="button" aria-pressed={isSelected} onClick={() => handleSectorClick(s.sector)}>{s.sector}</button>
                          </span>
                        </div>
                      </td>
                      <td className="px-4 py-3 text-xs text-slate-500">{s.num_holdings}</td>
                      <td className="px-4 py-3 text-xs text-slate-700 font-medium tabular-nums">
                        {formatPositionMoney(s.value_exact, s.value)}
                      </td>
                      <td className="px-4 py-3 text-xs font-bold text-slate-800 tabular-nums">
                        {s.weight_pct.toFixed(4)}%
                      </td>
                      <td className="px-4 py-3 w-48">
                        <div className="h-2 w-full rounded-full bg-slate-100">
                          <div
                            className="h-full rounded-full transition-all duration-500"
                            style={{
                              width: `${s.weight_pct}%`,
                              backgroundColor: SECTOR_COLORS[s.sector] ?? DEFAULT_SECTOR_COLOR,
                            }}
                          />
                        </div>
                      </td>
                    </tr>
                  )
                })}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
