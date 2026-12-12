'use client'

import { UploadWizard } from '@/components/upload/UploadWizard'
import type { PortfolioMeta } from '@/types'

export interface PortfolioRefreshPanelProps {
  portfolio: PortfolioMeta
  onSuccess?: (portfolio: PortfolioMeta) => void
  onCancel?: () => void
  className?: string
}

export function PortfolioRefreshPanel({ portfolio, onSuccess, onCancel, className }: PortfolioRefreshPanelProps) {
  return <section aria-label="Refresh portfolio" className={className}>
    <UploadWizard refreshPortfolio={portfolio} onSaved={onSuccess} onCancel={onCancel} />
  </section>
}
