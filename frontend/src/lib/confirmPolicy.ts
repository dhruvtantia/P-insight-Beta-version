/**
 * Which destructive actions need which kind of confirmation.
 *   hold    - cannot be restored: press-and-hold (or type the name). Never offers "don't ask again".
 *   confirm - recoverable by the user (re-add, re-upload): "Are you sure?" dialog, skippable per user.
 * Keep docs/UX_CONFIRMATION_TIERS.md in step with this table.
 */
export type ConfirmTier = 'hold' | 'confirm'

export const ACTION_TIERS = {
  'portfolio.delete': 'hold',
  'account.delete': 'hold',
  'watchlist.remove': 'confirm',
} as const satisfies Record<string, ConfirmTier>

export type DestructiveAction = keyof typeof ACTION_TIERS

export const tierFor = (action: DestructiveAction): ConfirmTier => ACTION_TIERS[action]
export const canSkipConfirm = (action: DestructiveAction) => tierFor(action) === 'confirm'

export type PrefStorage = Pick<Storage, 'getItem' | 'setItem' | 'removeItem' | 'key' | 'length'>

const PREFIX = 'p-insight-pref:skip-delete-confirm:'
const browserStorage = (): PrefStorage | null => {
  try { return typeof window === 'undefined' ? null : window.localStorage } catch { return null }
}

export function getSkipConfirm(userId: string | null | undefined, storage: PrefStorage | null = browserStorage()): boolean {
  if (!userId || !storage) return false
  try { return storage.getItem(PREFIX + userId) === '1' } catch { return false }
}

export function setSkipConfirm(userId: string | null | undefined, skip: boolean, storage: PrefStorage | null = browserStorage()): void {
  if (!userId || !storage) return
  try { if (skip) storage.setItem(PREFIX + userId, '1'); else storage.removeItem(PREFIX + userId) } catch { /* preference simply stays unset */ }
}

/** True when the user must be asked. Hold-tier actions are always asked. */
export function shouldAsk(action: DestructiveAction, userId: string | null | undefined, storage: PrefStorage | null = browserStorage()): boolean {
  return !canSkipConfirm(action) || !getSkipConfirm(userId, storage)
}

export function clearConfirmPrefs(storage: PrefStorage | null = browserStorage()): void {
  if (!storage) return
  try {
    const keys: string[] = []
    for (let i = 0; i < storage.length; i++) { const key = storage.key(i); if (key?.startsWith(PREFIX)) keys.push(key) }
    keys.forEach(key => storage.removeItem(key))
  } catch { /* nothing to clear */ }
}
