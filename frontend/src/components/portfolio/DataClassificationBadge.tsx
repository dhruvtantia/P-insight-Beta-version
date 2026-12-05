import type { DataClassification } from '@/types'
import { cn } from '@/lib/utils'

const LABELS: Record<DataClassification, { label: string; title: string; className: string }> = {
  synthetic: {
    label: 'Demo data', title: 'Synthetic portfolio positions, not real holdings',
    className: 'bg-amber-50 text-amber-800 border-amber-200',
  },
  user_supplied: {
    label: 'User supplied', title: 'Entered or uploaded by a user; not independently verified',
    className: 'bg-sky-50 text-sky-800 border-sky-200',
  },
  broker_reported: {
    label: 'Broker reported', title: 'Received from a broker connection; not independently verified',
    className: 'bg-emerald-50 text-emerald-800 border-emerald-200',
  },
  unknown: {
    label: 'Origin unknown', title: 'The origin of these portfolio positions has not been classified',
    className: 'bg-slate-100 text-slate-700 border-slate-300',
  },
}

export function DataClassificationBadge({
  classification,
  className,
}: {
  classification: DataClassification | string | null | undefined
  className?: string
}) {
  const config = LABELS[classification as DataClassification] ?? LABELS.unknown
  return (
    <span title={config.title} className={cn(
      'inline-flex items-center rounded border px-1.5 py-0.5 text-[10px] font-semibold leading-none',
      config.className, className,
    )}>
      {config.label}
    </span>
  )
}
