import type { ReactNode } from 'react'
import { Skeleton, SkeletonCard, SkeletonChart, SkeletonStatRow, SkeletonTable } from '@/components/ui/Skeleton'

/** Page-shaped placeholders. They keep the real <h1> so the heading does not move when data arrives. */
function Frame({ title, label, children }: { title: string; label: string; children: ReactNode }) {
  return <div role="status" aria-busy="true" className="min-w-0 space-y-6">
    <span className="sr-only">{label}…</span>
    <header><h1 className="text-xl font-bold text-slate-900">{title}</h1><Skeleton className="mt-2 h-3.5 w-56 max-w-full" /></header>
    {children}
  </div>
}

export const HoldingsSkeleton = () => <Frame title="Holdings" label="Loading holdings"><SkeletonStatRow /><SkeletonTable rows={8} columns={6} /></Frame>

export const AllocationSkeleton = () => <Frame title="Sector Allocation" label="Loading allocation">
  <div className="grid grid-cols-1 gap-5 lg:grid-cols-2"><SkeletonChart /><SkeletonTable rows={7} columns={3} /></div>
</Frame>

export const ChangesSkeleton = () => <div role="status" aria-busy="true" className="space-y-4">
  <span className="sr-only">Loading portfolio data…</span><SkeletonChart /><SkeletonCard lines={4} />
</div>

export const SessionSkeleton = () => <main role="status" aria-busy="true" className="p-6">
  <span className="sr-only">Checking your session…</span>
  <Skeleton className="mb-6 h-6 w-48" /><SkeletonStatRow /><SkeletonTable className="mt-6" rows={5} />
</main>
