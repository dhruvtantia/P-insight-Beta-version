import type { ReactNode } from 'react'
import { cn } from '@/lib/utils'

/** A single grey placeholder block. Pulses unless the user prefers reduced motion. */
export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden="true" className={cn('rounded bg-slate-200/80 motion-safe:animate-pulse', className)} />
}

export function SkeletonText({ lines = 3, className }: { lines?: number; className?: string }) {
  return <div aria-hidden="true" className={cn('space-y-2', className)}>
    {Array.from({ length: lines }, (_, i) => <Skeleton key={i} className="h-3" />)}
  </div>
}

/** Same chrome as the real `.card` so the hand-off does not shift the layout. */
export function SkeletonCard({ lines = 3, className, title = true }: { lines?: number; className?: string; title?: boolean }) {
  return <div aria-hidden="true" className={cn('card space-y-3 p-4 sm:p-5', className)}>
    {title && <Skeleton className="h-4 w-1/3" />}
    <SkeletonText lines={lines} />
  </div>
}

export function SkeletonStatRow({ count = 4, className }: { count?: number; className?: string }) {
  return <div aria-hidden="true" className={cn('grid grid-cols-2 gap-4 sm:grid-cols-4', className)}>
    {Array.from({ length: count }, (_, i) => <div key={i} className="card space-y-3 p-4">
      <Skeleton className="h-3 w-1/2" /><Skeleton className="h-7 w-2/3" /><Skeleton className="h-3 w-1/3" />
    </div>)}
  </div>
}

export function SkeletonTable({ rows = 6, columns = 5, className }: { rows?: number; columns?: number; className?: string }) {
  return <div aria-hidden="true" className={cn('card overflow-hidden', className)}>
    <div className="flex gap-4 border-b border-slate-100 bg-slate-50 px-4 py-3">
      {Array.from({ length: columns }, (_, i) => <Skeleton key={i} className="h-3 flex-1" />)}
    </div>
    {Array.from({ length: rows }, (_, r) => <div key={r} className="flex gap-4 border-b border-slate-50 px-4 py-3.5 last:border-0">
      {Array.from({ length: columns }, (_, c) => <Skeleton key={c} className={cn('h-3 flex-1', c === 0 && 'max-w-[30%]')} />)}
    </div>)}
  </div>
}

export function SkeletonChart({ className }: { className?: string }) {
  return <div aria-hidden="true" className={cn('card space-y-3 p-4 sm:p-5', className)}>
    <Skeleton className="h-4 w-1/4" /><Skeleton className="h-56 w-full sm:h-64" />
  </div>
}

/**
 * Wrap a page's data region. While `loading`, shows `skeleton` (shaped like the final layout) with
 * aria-busy and a screen-reader status; afterwards the real content fades in (skipped for reduced motion).
 */
export function SkeletonRegion({ loading, skeleton, children, label = 'Loading', className }: {
  loading: boolean; skeleton: ReactNode; children: ReactNode; label?: string; className?: string
}) {
  if (loading) return <div role="status" aria-busy="true" className={className}>
    <span className="sr-only">{label}…</span>{skeleton}
  </div>
  return <div className={cn('motion-safe:animate-fade-in', className)}>{children}</div>
}
