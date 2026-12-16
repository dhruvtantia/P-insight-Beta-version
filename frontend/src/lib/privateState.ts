import { usePortfolioStore } from '@/store/portfolioStore'
import { useFilterStore } from '@/store/filterStore'
import { useSimulationStore } from '@/store/simulationStore'
import { useDataModeStore } from '@/store/dataModeStore'
import { resetFeatureCache } from '@/hooks/useFeatureRegistry'
import { clearConfirmPrefs } from '@/lib/confirmPolicy'

/** `clearPreferences` is true only for a real sign-out: a page reload also restores the session through here. */
export function clearPrivateState(clearProgress = true, clearPreferences = false) {
  resetFeatureCache()
  usePortfolioStore.setState({ portfolios: [], activePortfolioId: null, loaded: false })
  useFilterStore.getState().clearFilters()
  useSimulationStore.getState().clearSimulation()
  useDataModeStore.setState({ mode: 'uploaded' })
  if (clearPreferences) clearConfirmPrefs()
  if (!clearProgress || typeof window === 'undefined') return
  try {
    for (const key of Object.keys(sessionStorage)) {
      if (key.startsWith('p-insight-progress:') || key.startsWith('p-insight-pending:')
        || key.startsWith('p-insight-job-retry:') || key.startsWith('p-insight-account-command:')
        || key === 'p-insight-local-session') sessionStorage.removeItem(key)
    }
  } catch { /* In-memory data is still cleared when storage is unavailable. */ }
}
