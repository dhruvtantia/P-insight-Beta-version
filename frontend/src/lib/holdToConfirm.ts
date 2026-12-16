/** How long the user must press and hold to confirm an irreversible action. */
export const HOLD_MS = 1500

/** 0..1 progress of a hold that started at `start`, clamped. */
export function holdProgress(start: number, now: number, duration: number = HOLD_MS): number {
  if (duration <= 0) return 1
  return Math.min(Math.max((now - start) / duration, 0), 1)
}
