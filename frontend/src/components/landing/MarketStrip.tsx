import { ArrowDownRight, ArrowUpRight, Minus } from 'lucide-react'
import { TooltipHelp } from '@/components/common/TooltipHelp'
import { buildMarketStrip, type MarketSnapshot, type StripItem } from '@/lib/marketStrip'
import { cn } from '@/lib/utils'

function Item({ item }: { item: StripItem }) {
  return <li className="flex min-w-[148px] shrink-0 flex-col gap-0.5 border-r border-slate-200 px-4 py-2.5 last:border-r-0">
    <span className="flex items-center gap-1 text-xs font-medium text-slate-600">
      {item.label}<TooltipHelp metric={item.tooltip} position="bottom" />
    </span>
    {item.state === 'ready' ? <>
      <span className="text-sm font-semibold tabular-nums text-slate-900">{item.value}</span>
      <span className={cn('flex items-center gap-0.5 text-xs font-medium tabular-nums',
        item.direction === 'up' && 'text-emerald-700', item.direction === 'down' && 'text-red-700', item.direction === 'flat' && 'text-slate-600')}>
        {item.direction === 'up' ? <ArrowUpRight className="h-3 w-3" aria-hidden /> : item.direction === 'down' ? <ArrowDownRight className="h-3 w-3" aria-hidden /> : <Minus className="h-3 w-3" aria-hidden />}
        {item.changeText}<TooltipHelp metric="strip_day_change" position="bottom" />
      </span>
    </> : <>
      <span className="text-sm font-semibold text-slate-400" aria-label="No value">—</span>
      <span className="text-xs text-slate-600">Unavailable</span>
    </>}
  </li>
}

/** Pass a snapshot once a market-price feed is approved; with none, every item reads "Unavailable". */
export function MarketStrip({ snapshot = null }: { snapshot?: MarketSnapshot | null }) {
  const strip = buildMarketStrip(snapshot)
  return <section aria-label="Market snapshot" className="border-b border-slate-200 bg-white">
    <div className="mx-auto flex max-w-6xl flex-col lg:flex-row lg:items-center">
      <ul className="flex overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden" tabIndex={0} aria-label="Indices, commodities and currencies">
        {strip.items.map(item => <Item key={item.id} item={item} />)}
      </ul>
      <p role="status" className="px-4 py-2 text-xs text-slate-600 lg:ml-auto lg:max-w-xs lg:text-right">{strip.notice}</p>
    </div>
  </section>
}
